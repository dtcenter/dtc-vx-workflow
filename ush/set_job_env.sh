# Add ush/ directory to PYTHONPATH so python script can access helper functions
if [ -n "${PYTHONPATH-}" ]; then
  export PYTHONPATH="$PYTHONPATH:$USHdir"
else
  export PYTHONPATH="$USHdir"
fi

# Set variable used for passing "--verbose" flag to python script
VERBOSE_FLAG=""
if [ "${VERBOSE}" = "True" ]; then
  VERBOSE_FLAG="--verbose"
fi

# For tasks that need an accumulation period, set ACCUM_ARG
ACCUM_ARG=""
if [ ! -z "${ACCUM_HH}" ]; then
  ACCUM_ARG="--accum_hh=${ACCUM_HH}"
fi

# Log the git version of the workflow code this job is running, and warn if it is not the
# version recorded when the experiment was generated (user.WFLOW_GIT_HASH in var_defns.yaml),
# e.g. because a different commit was checked out in the clone after the experiment was generated.
# This is only informational, so it never fails the job (e.g. if git is not available).
if [ -n "${HOMEdir-}" ] && command -v git > /dev/null 2>&1; then
  job_wflow_git_hash=$( git -C "${HOMEdir}" rev-parse HEAD 2> /dev/null )
  if [ -n "${job_wflow_git_hash}" ]; then
    job_wflow_git_changes=""
    if [ -n "$( git -C "${HOMEdir}" status --porcelain --untracked-files=no 2> /dev/null )" ]; then
      job_wflow_git_changes=" (with uncommitted changes)"
    fi
    echo "Workflow version: ${job_wflow_git_hash}${job_wflow_git_changes} in ${HOMEdir}"
    if [ -n "${WFLOW_GIT_HASH-}" ] && [ "${job_wflow_git_hash}" != "${WFLOW_GIT_HASH}" ]; then
      echo "WARNING: This job is running workflow version ${job_wflow_git_hash}, but the" \
           "experiment was generated with version ${WFLOW_GIT_HASH} (user.WFLOW_GIT_HASH)." >&2
    fi
  fi
  unset job_wflow_git_hash job_wflow_git_changes
fi

# For tasks that need an ensemble member index, set ENSMEM_INDX
ENSMEM_ARG=""
if [ ! -z "${ENSMEM_INDX}" ]; then
  ENSMEM_ARG="--ensmem_index=${ENSMEM_INDX}"
fi

# On exit, print the job's elapsed time and peak memory (see
# ush/bash_utils/report_job_resources.sh).  Only in batch jobs.
. $USHdir/bash_utils/report_job_resources.sh
trap report_job_resources EXIT
