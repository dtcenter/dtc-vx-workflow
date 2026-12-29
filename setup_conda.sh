# DO NOT RUN THIS SCRIPT AS A SHELL SCRIPT: IT MUST BE INVOKED USING THE source BUILTIN
(return 0 2>/dev/null) || {
    echo "ERROR: This script must be sourced, not executed." >&2
    exit 1
}

# Resolve the directory containing this script so that all relative paths
# (conda_loc, conda/, environment.yml) work regardless of the caller's CWD.
SCRIPT_DIR=$(builtin cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# Parse arguments.  This script accepts the following (in any order):
#
# - The name of the conda environment to activate (vx_workflow, vx_diff or
#   vx_docs; default: vx_workflow).
# - The flag --non-interactive.  When sourcing this script from other
#   scripts that run non-interactively (e.g. from a cron job or a batch
#   job), this script should also run non-interactively.  With this flag,
#   instead of prompting the user, this script uses the following answers:
#     - Use existing conda build under "${SCRIPT_DIR}/conda"?  Yes
#     - Use existing system-level conda?  No
#     - Check existing environment for updates?  No
ENV_NAME=""
NON_INTERACTIVE=false
for arg in "$@"; do
  case "${arg}" in
    --non-interactive) NON_INTERACTIVE=true ;;
    *) ENV_NAME="${arg}" ;;
  esac
done
unset arg

# If the conda location file does not exist but a conda installation exists under
# dtc-vx-workflow/ from a previous installation, check if user wants to use it.
# This is a legacy check for environments created with an older version of this script
if [ ! -f "${SCRIPT_DIR}/conda_loc" ] && [ -d "${SCRIPT_DIR}/conda" ] ; then
  echo "Found existing conda installation in conda/ subdirectory"
  if [ "${NON_INTERACTIVE}" = true ] ; then
    REPLY="y"
  else
    read -p "Do you want to use the existing conda build? (y/n) " -r
  fi
  echo
  if [[ $REPLY =~ ^[Yy]$ ]] ; then
    EXISTING_CONDA_BUILD="$(builtin cd "${SCRIPT_DIR}/conda" && pwd)"
    echo "${EXISTING_CONDA_BUILD}" > "${SCRIPT_DIR}/conda_loc"
    echo "Created conda_loc pointing to: ${EXISTING_CONDA_BUILD}"
  fi
fi

# Check if user has an existing system-level conda install
USE_SYSTEM_CONDA=false
if [ ! -f "${SCRIPT_DIR}/conda_loc" ] && command -v conda &> /dev/null ; then
  CONDA_BASE=$(conda info --base)
  echo "Found existing conda installation at: ${CONDA_BASE}"
  if [ "${NON_INTERACTIVE}" = true ] ; then
    REPLY="n"
  else
    read -p "Do you want to use your existing system conda? (y/n) " -r
  fi
  echo
  if [[ $REPLY =~ ^[Yy]$ ]] ; then
    USE_SYSTEM_CONDA=true
    echo "Using system conda installation..."
    # Initialize conda if not already initialized
    . "${CONDA_BASE}/etc/profile.d/conda.sh" 2>/dev/null || true
    echo "${CONDA_BASE}" > "${SCRIPT_DIR}/conda_loc"
  else
    echo "Proceeding with local conda installation..."
  fi
else
  echo "No existing conda installation detected"
fi

if [ "$USE_SYSTEM_CONDA" = false ] ; then
  if [ -f "${SCRIPT_DIR}/conda_loc" ] ; then
    CONDA_BUILD_DIR=$(cat "${SCRIPT_DIR}/conda_loc")
    echo "Using conda from conda_loc: ${CONDA_BUILD_DIR}"
  else
    CONDA_BUILD_DIR="${SCRIPT_DIR}/conda"
    echo "Building local conda install in ${CONDA_BUILD_DIR}/"
  fi
  os=$(uname)
  if [ ! -d "${CONDA_BUILD_DIR}" ] ; then
    test $os == Darwin && os=MacOSX
    hardware=$(uname -m)
    installer=Miniforge3-${os}-${hardware}.sh
    curl -L -O "https://github.com/conda-forge/miniforge/releases/download/23.3.1-1/${installer}"
    bash ./${installer} -bfp "${CONDA_BUILD_DIR}"
    rm -f ${installer}
  fi

  . ${CONDA_BUILD_DIR}/etc/profile.d/conda.sh
  # Put some additional packages in the base environment on MacOS systems
  if [ "${os}" == "MacOSX" ] ; then
    mamba install -y bash coreutils sed
  fi

  CONDA_BUILD_DIR="$(builtin cd "${CONDA_BUILD_DIR}" && pwd)"
  if [ -z "${CONDA_BUILD_DIR}" ] ; then
    echo "ERROR: Could not resolve conda installation path." >&2
    return 1
  fi
  if [ ! -f "${SCRIPT_DIR}/conda_loc" ] ; then
    echo "${CONDA_BUILD_DIR}" > "${SCRIPT_DIR}/conda_loc"
  fi
  echo "Local conda build location: ${CONDA_BUILD_DIR}"

  if [[ ! "$PATH" =~ "$CONDA_BUILD_DIR" ]]; then
    export PATH=${CONDA_BUILD_DIR}/condabin:${CONDA_BUILD_DIR}/bin:${PATH}
  fi
  if [[ -z "${LD_LIBRARY_PATH:-}" ]]; then
    export LD_LIBRARY_PATH=${CONDA_BUILD_DIR}/lib
  elif [[ ! "${LD_LIBRARY_PATH}" =~ "$CONDA_BUILD_DIR" ]]; then
    export LD_LIBRARY_PATH=${CONDA_BUILD_DIR}/lib:${LD_LIBRARY_PATH}
  fi
fi

if ! conda activate ; then
  echo "ERROR: Could not activate the base conda environment" >&2
  return 1
fi

# If the environment name argument is vx_diff or vx_docs, create that
# environment; otherwise create vx_workflow.
ENV_YAML=${SCRIPT_DIR}/environment.yml
if [ "${ENV_NAME}" == vx_diff ]; then
  ENV_YAML=${SCRIPT_DIR}/tests/regression/environment.yml
elif [ "${ENV_NAME}" == vx_docs ]; then
  ENV_YAML=${SCRIPT_DIR}/doc/environment.yml
else
  ENV_NAME=vx_workflow
fi

# Tell a failure of conda itself apart from a missing environment: only create the environment if
# conda works and says it isn't there. Otherwise a passing problem (e.g. with the filesystem) in a
# batch task would start building an environment that other tasks are using.
if ! CONDA_ENV_LIST=$(conda env list 2>&1) ; then
  echo "ERROR: 'conda env list' failed, so can't tell whether the ${ENV_NAME} environment exists:" >&2
  echo "${CONDA_ENV_LIST}" >&2
  unset CONDA_ENV_LIST
  return 1
fi
if ! grep -q "^${ENV_NAME}\s" <<< "${CONDA_ENV_LIST}" ; then
  unset CONDA_ENV_LIST
  echo "Creating ${ENV_NAME} environment..."
  if ! mamba env create -n ${ENV_NAME} --file "${ENV_YAML}" --quiet ; then
    echo "ERROR: Could not create the ${ENV_NAME} environment" >&2
    return 1
  fi
else
  unset CONDA_ENV_LIST
  if [ "${NON_INTERACTIVE}" = true ] ; then
    REPLY="n"
  else
    read -p "${ENV_NAME} environment has already been built. Check for updates using environment.yml? (y/n) " -r
  fi
  echo
  if [[ $REPLY =~ ^[Yy]$ ]] ; then
    echo "Updating ${ENV_NAME} environment..."
    mamba env update -n ${ENV_NAME} --file "${ENV_YAML}" --prune --quiet
  fi
fi

conda activate ${ENV_NAME}
