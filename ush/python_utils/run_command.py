#!/usr/bin/env python3
"""Helpers for running commands, and METplus in particular, in a subprocess."""

import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


def run_command(cmd):
    """Runs system command in a subprocess

    Args:
        cmd (str): Command to execute
    Returns:
        Tuple of (exit code, std_out, std_err)
    """
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=True,
        universal_newlines=True,
    )

    std_out, std_err = proc.communicate()

    # strip trailing newline character
    return (proc.returncode, std_out.rstrip("\n"), std_err.rstrip("\n"))


@dataclass(frozen=True)
class MetplusRunStats:
    """Resource use of one run of METplus (one conf file), as returned by run_metplus.

    elapsed_s is wall-clock time.  user_s and sys_s are the CPU time used by the METplus
    process and everything it ran (e.g. the MET tool).  maxrss_bytes is the peak resident
    memory of the largest single process among them, which in practice is the MET tool; it is
    not the combined memory of all of them."""
    config_fn: str
    elapsed_s: float
    user_s: float
    sys_s: float
    maxrss_bytes: int


def _maxrss_bytes(rusage):
    """ru_maxrss is in kilobytes on Linux but in bytes on macOS."""
    if sys.platform == "darwin":
        return rusage.ru_maxrss
    return rusage.ru_maxrss * 1024


def _gib(nbytes):
    return nbytes / 1024**3


def _describe_exit(returncode):
    """A short description of a nonzero exit code from os.waitstatus_to_exitcode."""
    if returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = f"signal {-returncode}"
        msg = f"was killed by {name}"
        if -returncode == signal.SIGKILL:
            msg += " (often a sign that it ran out of memory)"
        return msg
    return f"exited with code {returncode}"


def _oom_kill_count():
    """The number of processes in this process's cgroup that the kernel has killed because the
    job ran out of memory (the "oom_kill" count that report_job_resources also prints), or None
    if it can't be read.  It reads two small in-memory files.

    When the kernel kills the MET tool, METplus usually just exits with code 1, so this count,
    not the exit code, is what shows that a run failed for lack of memory.  The cgroup file
    system and /proc/self/cgroup can be moved for testing with the same variables as
    report_job_resources: REPORT_JOB_RESOURCES_CGROUP_ROOT and REPORT_JOB_RESOURCES_PROC_CGROUP.
    """
    root = Path(os.environ.get("REPORT_JOB_RESOURCES_CGROUP_ROOT", "/sys/fs/cgroup"))
    proc_cgroup = Path(os.environ.get("REPORT_JOB_RESOURCES_PROC_CGROUP", "/proc/self/cgroup"))
    try:
        lines = proc_cgroup.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    v2_files, v1_files = [], []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        number, controllers, path = parts
        if number == "0" and not controllers:
            v2_files.append(root / path.lstrip("/") / "memory.events")
        elif "memory" in controllers.split(","):
            v1_files.append(root / "memory" / path.lstrip("/") / "memory.oom_control")
    for events in v2_files + v1_files:
        try:
            for event in events.read_text(encoding="utf-8").splitlines():
                key, _, value = event.partition(" ")
                if key == "oom_kill":
                    return int(value)
        except (OSError, ValueError):
            continue
    return None


def run_metplus(common_config,config_fn):
    """Calls the run_metplus script as a subprocess.

    Returns a MetplusRunStats with the elapsed time, CPU time and peak memory of the run, so
    that the caller can log them (see log_metplus_run_stats).  They are returned rather than
    logged here because this function usually runs in a multiprocessing worker, which does not
    share the parent's logging setup.  The numbers come from os.wait4, which returns the
    resource use that the kernel records for every process anyway, so collecting them costs
    nothing measurable.

    Raises subprocess.CalledProcessError if METplus fails, as subprocess.run(check=True) would.
    """
    logger = logging.getLogger(__name__)

    # Run METplus
    metplus_path = os.environ["METPLUS_ROOT"]
    logger.debug(f"{common_config=}")
    logger.debug(f"{config_fn=}")
    logger.debug(f"{metplus_path=}")
    cmd = [
        f"{metplus_path}/ush/run_metplus.py",
        "-c", common_config,
        "-c", config_fn
    ]
    oom_kills_before = _oom_kill_count()
    start = time.monotonic()
    with subprocess.Popen(cmd) as proc:
        try:
            _, status, rusage = os.wait4(proc.pid, 0)
        except BaseException:
            # E.g. KeyboardInterrupt: don't leave METplus running on its own.
            proc.kill()
            raise
        elapsed = time.monotonic() - start
        returncode = os.waitstatus_to_exitcode(status)
        # wait4 reaped the process, so tell the Popen object, or it would try to reap it again
        # (leaving the "with" block waits for it).
        proc.returncode = returncode

    stats = MetplusRunStats(
        config_fn=str(config_fn),
        elapsed_s=elapsed,
        user_s=rusage.ru_utime,
        sys_s=rusage.ru_stime,
        maxrss_bytes=_maxrss_bytes(rusage),
    )
    if returncode != 0:
        # The caller never sees the stats of a failed run, so print them here.  stderr goes to
        # the job's log whichever way multiprocessing started this worker.
        msg = (f"ERROR: METplus with {Path(config_fn).name} {_describe_exit(returncode)} "
               f"after {elapsed:.0f} s; peak RSS {_gib(stats.maxrss_bytes):.2f} GiB")
        oom_kills_after = _oom_kill_count()
        if oom_kills_before is not None and oom_kills_after is not None \
                and oom_kills_after > oom_kills_before:
            # Other METplus runs in the same job may have been the ones killed, but either way
            # the job ran out of memory while this one ran.
            msg += (f". While it ran, the kernel killed {oom_kills_after - oom_kills_before} "
                    "process(es) in this job because the job ran out of memory: increase the "
                    "task's memory, or lower its NPROCS")
        print(msg, file=sys.stderr, flush=True)
        raise subprocess.CalledProcessError(returncode, cmd)
    return stats


def log_metplus_run_stats(logger, stats_list):
    """Logs one line per METplus run in stats_list (a list of MetplusRunStats, e.g. the list
    that Pool.starmap(run_metplus, ...) returns), then a one-line summary."""
    if not stats_list:
        return
    for s in stats_list:
        logger.info(f"{Path(s.config_fn).name}: {s.elapsed_s:.0f} s elapsed, "
                    f"{s.user_s + s.sys_s:.0f} s CPU, peak RSS {_gib(s.maxrss_bytes):.2f} GiB")
    longest = max(stats_list, key=lambda s: s.elapsed_s)
    largest = max(stats_list, key=lambda s: s.maxrss_bytes)
    total_cpu = sum(s.user_s + s.sys_s for s in stats_list)
    total_rss = sum(s.maxrss_bytes for s in stats_list)
    logger.info(
        f"METplus resource summary for {len(stats_list)} process(es): "
        f"longest {longest.elapsed_s:.0f} s ({Path(longest.config_fn).name}); "
        f"total CPU {total_cpu:.0f} s; "
        f"largest peak RSS {_gib(largest.maxrss_bytes):.2f} GiB ({Path(largest.config_fn).name}); "
        f"sum of peak RSS {_gib(total_rss):.2f} GiB (an upper bound on their combined memory)")


def log_output_size(logger, output_dir, name_contains, since):
    """Logs the number and total size of the files in output_dir whose names contain
    name_contains and that were modified at or after `since` (a time.time() value taken before
    the task wrote any output), i.e. the files this task wrote.

    Only the top level of output_dir is listed, and only the matching entries are stat'ed, so
    on a parallel file system this costs one directory listing plus one metadata lookup per
    matching file.  name_contains keeps out files written at the same time by other tasks that
    share the directory (e.g. other field groups for the same cycle)."""
    output_dir = Path(output_dir)
    # Allow for small differences between this node's clock and the file servers'.
    cutoff = since - 2
    nfiles = 0
    nbytes = 0
    try:
        with os.scandir(output_dir) as entries:
            for entry in entries:
                if name_contains not in entry.name:
                    continue
                try:
                    st = entry.stat()
                except FileNotFoundError:
                    continue
                if entry.is_file() and st.st_mtime >= cutoff:
                    nfiles += 1
                    nbytes += st.st_size
    except FileNotFoundError:
        logger.warning(f"Output directory {output_dir} does not exist; can't report output size")
        return
    logger.info(f"Output written: {nfiles} file(s), {_gib(nbytes):.3f} GiB "
                f"in {output_dir} (names containing '{name_contains}')")


def set_met_nc_compress(cfg, section=None):
    """Sets the MET_NC_COMPRESS environment variable, which MET reads for the compression
    (deflate) level of the netCDF files it writes, from 0 (none, MET's default) to 9 (smallest
    files, slowest), for the METplus runs this process starts.

    The value is the MET_NC_COMPRESS setting of the tool's section of the configuration (e.g.
    genensprod.MET_NC_COMPRESS) if it has one, and verification.MET_NC_COMPRESS otherwise.  If
    the value is empty, the environment is not changed.  A tool's "-compress" command-line
    option, if METplus passes one, takes precedence over this variable.

    Args:
        cfg (dict): The experiment configuration (var_defns.yaml)
        section (str): The tool's section of the configuration, or None for tools without one
    Returns:
        The level that was set, or None
    Raises:
        ValueError: if the value is not an integer from 0 to 9
    """
    def _get(sect):
        value = (cfg.get(sect) or {}).get("MET_NC_COMPRESS") if sect else None
        return None if value is None or str(value).strip() == "" else value

    where = f"{section}.MET_NC_COMPRESS"
    value = _get(section)
    if value is None:
        where = "verification.MET_NC_COMPRESS"
        value = _get("verification")
    if value is None:
        return None
    try:
        level = int(str(value).strip())
    except ValueError:
        level = -1
    if not 0 <= level <= 9:
        raise ValueError(f"{where} must be an integer from 0 to 9 (or empty), not {value!r}")
    os.environ["MET_NC_COMPRESS"] = str(level)
    logging.getLogger(__name__).info(f"MET_NC_COMPRESS={level} (from {where})")
    return level
