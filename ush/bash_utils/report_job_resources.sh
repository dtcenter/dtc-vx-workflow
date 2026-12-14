#
#-----------------------------------------------------------------------
#
# report_job_resources prints one line with the job's elapsed time and the
# peak memory of the job's cgroup, e.g.
#
#   Job resources: elapsed 1834 s; peak memory 41.27 GiB (limit 86.00 GiB), from cgroup v2 /pbs_jobs.service/...
#
# The job scripts run it on exit (see the trap in ush/set_job_env.sh), so it
# also reports on jobs that fail.  The batch systems (PBS and Slurm) put each
# job in a cgroup, and the kernel keeps track of the peak memory of all the
# processes in it, so this is the combined peak of everything the job ran.
# It includes the file cache (e.g. GRIB files that were read), so it can be
# higher than the memory the processes themselves used; it is what the
# job's memory limit is checked against.
#
# The limit shown is the smallest one on the path from the job's cgroup up
# to the root, since a limit on any of them applies to the job: Slurm, for
# example, sets the job's limit on the job_<id> cgroup, while the batch
# script runs in a cgroup below it (.../job_<id>/step_batch/user/task_0).
# Reading these costs a few reads of small in-memory files.  Outside a batch job, and on systems where the
# cgroup files can't be read, it prints a note instead and does nothing
# else.  It never changes the job's exit status.
#
# For testing, the locations of the cgroup file system and of the
# process's cgroup file can be changed with REPORT_JOB_RESOURCES_CGROUP_ROOT
# and REPORT_JOB_RESOURCES_PROC_CGROUP.
#
#-----------------------------------------------------------------------
#
function report_job_resources() {
  local rc=$?
  if [ -z "${PBS_JOBID:-}${SLURM_JOB_ID:-}" ]; then
    return $rc
  fi
  local cg_root="${REPORT_JOB_RESOURCES_CGROUP_ROOT:-/sys/fs/cgroup}"
  local proc_cg="${REPORT_JOB_RESOURCES_PROC_CGROUP:-/proc/self/cgroup}"
  local cg_path="" cg_dir="" cg_top="" limit_file="" peak="" limit="" version=""

  if [ -r "${proc_cg}" ]; then
    # cgroup v2: one line, "0::<path>"
    cg_path=$( sed -n 's/^0:://p' "${proc_cg}" | head -n 1 )
    cg_dir="${cg_root}${cg_path}"
    if [ -n "${cg_path}" ] && [ -r "${cg_dir}/memory.peak" ]; then
      version=v2
      peak=$( cat "${cg_dir}/memory.peak" )
      cg_top="${cg_root}"
      limit_file=memory.max
    else
      # cgroup v1: a line "<n>:<controllers>:<path>" for each hierarchy; use
      # the one whose controllers include "memory".
      cg_path=$( awk -F: '$2 ~ /(^|,)memory(,|$)/ { print $3; exit }' "${proc_cg}" )
      cg_dir="${cg_root}/memory${cg_path}"
      if [ -n "${cg_path}" ] && [ -r "${cg_dir}/memory.max_usage_in_bytes" ]; then
        version=v1
        peak=$( cat "${cg_dir}/memory.max_usage_in_bytes" )
        cg_top="${cg_root}/memory"
        limit_file=memory.limit_in_bytes
      fi
    fi
  fi

  if [ -z "${version}" ]; then
    echo "Job resources: elapsed ${SECONDS} s; peak memory not available (no readable cgroup memory files)"
    return $rc
  fi
  # The smallest limit from the job's cgroup up to the root.  A limit of
  # "max" (v2) or a huge number (v1, which has no "no limit" value) means
  # there is no limit on that cgroup.
  local dir="${cg_dir}" value=""
  while :; do
    if [ -r "${dir}/${limit_file}" ]; then
      value=$( cat "${dir}/${limit_file}" 2>/dev/null )
      if [[ "${value}" =~ ^[0-9]+$ ]] && (( value < 2 ** 60 )) && \
         { [ -z "${limit}" ] || (( value < limit )); }; then
        limit="${value}"
      fi
    fi
    if [ "${#dir}" -le "${#cg_top}" ] || [ "${dir}" = "${dir%/*}" ]; then
      break
    fi
    dir="${dir%/*}"
  done

  awk -v peak="${peak}" -v limit="${limit}" -v secs="${SECONDS}" \
      -v ver="${version}" -v path="${cg_path}" 'BEGIN {
    gib = 1024 ^ 3
    if (limit != "")
      lim = sprintf("limit %.2f GiB", limit / gib)
    else
      lim = "no memory limit"
    printf "Job resources: elapsed %d s; peak memory %.2f GiB (%s), from cgroup %s %s\n",
           secs, peak / gib, lim, ver, path
  }'
  return $rc
}
