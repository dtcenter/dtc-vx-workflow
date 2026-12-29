#!/usr/bin/env python3
"""
Keep the regression baseline in step with the top of the develop branch.

Meant to be run regularly from cron, but can also be run by hand. Each call does one step and exits:

  1. Ask GitHub for the commit at the top of develop (git ls-remote, no clone needed).
  2. If output.baseline in the regression directory already points at that commit, do nothing.
  3. If no test run of that commit exists, launch one with run_regression.py.
  4. If a run is in progress, check whether it has finished. When it has, and every experiment
     is COMPLETE, point output.baseline at it. If any experiment failed, or the run stalled or
     timed out, leave the old baseline in place and record the failure so the same commit is not
     run again (use --retry to run it again).

The exit status tells a calling script whether the baseline is current, so that further regression
testing (e.g. of pull requests) can wait for it:

  0  output.baseline is the top of develop
  1  error
  2  the baseline is not current (a run is in progress, the last run failed, or another instance
     holds the lock)

{regression_dir}/baseline_state.json holds the current state: the baseline, the run in progress
and commits whose runs failed. {regression_dir}/baseline_history.jsonl gets one line for every
event (a run launched or failed, a new baseline, a change made outside this script), and is only
ever appended to. Everything is logged to {regression_dir}/logs/update_baseline.log. Only events worth knowing
about (a run launched, a new baseline, a failure) are printed to standard output, so cron mails
nothing when nothing has changed.
"""

import argparse
import fcntl
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from regression_common import WORKFLOW_REPO, DEFAULT_REGRESSION_DIR, BASELINE_BRANCH, EXIT_STATUS_FILE, \
    LAUNCH_INFO_FILE

EXIT_CURRENT = 0
EXIT_ERROR = 1
EXIT_NOT_CURRENT = 2

BASELINE_LINK = "output.baseline"
# warn when the regression directory's disk quota has less than this free (enough for a few runs)
DEFAULT_MIN_FREE_GB = 500
# lines of saccount_params output (RDHPCS machines, e.g. Ursa) giving a project directory's usage
QUOTA_RE = re.compile(r"Directory:\s*(\S+)\s+DiskInUse=(\d+)\s*GB,\s*Quota=(\d+)\s*GB"
                      r"(?:,\s*Files=(\d+),\s*FileQuota=(\d+))?")
STATE_FILE = "baseline_state.json"
HISTORY_FILE = "baseline_history.jsonl"
LOCK_FILE = ".update_baseline.lock"

# Log level for messages that are also printed to standard output (and so mailed by cron)
NOTICE = 25
logging.addLevelName(NOTICE, "NOTICE")

# Final message logged by monitor_jobs.py when every experiment has finished
FINISHED_RE = re.compile(r"All \d+ experiments finished")
# WE2E status files, which run_we2e_tests.py writes in the output directory and rewrites as the
# experiments run. They were named WE2E_tests_<datetime>.yaml until PR #76 renamed them; the old
# name can be dropped once no run being tested or used as a baseline predates that change.
STATUS_FILE_GLOBS = ("WE2E_status_*.yaml", "WE2E_tests_*.yaml")
# Lines of a WE2E status file: experiment names at column 0, experiment status indented 2 spaces
EXPT_RE = re.compile(r"^([^\s#][^:]*):\s*$")
EXPT_STATUS_RE = re.compile(r"^  status:\s*(\S+)")


def main():
    args = read_args()
    regression_dir = Path(args.regression_dir)
    if not regression_dir.is_dir():
        print(f"ERROR: Regression directory does not exist: {regression_dir}")
        return EXIT_ERROR

    setup_logging(regression_dir, "update_baseline.log", verbose=args.dry_run)

    # kept open (and so locked) until this script exits
    lock_file = acquire_lock(regression_dir)
    if lock_file is None:
        logging.info("Another instance holds the lock; exiting")
        return EXIT_NOT_CURRENT

    try:
        if not (args.list_old or args.promote):
            check_disk_space(regression_dir)
        return run(args, regression_dir)
    except Exception:
        logging.exception("Unexpected error")
        return EXIT_ERROR


def run(args, regression_dir: Path) -> int:
    state = load_state(regression_dir)
    if not args.dry_run:
        sync_state(regression_dir, state)

    if args.list_old:
        list_old(regression_dir, state)
        return EXIT_CURRENT
    if args.promote:
        return manual_promote(Path(args.promote), regression_dir, state)

    develop_sha = get_remote_head(args.clone_https)
    baseline_sha = get_baseline_commit(regression_dir)
    logging.info(f"Top of {BASELINE_BRANCH}: {develop_sha}; baseline: {baseline_sha or 'none'}")

    candidate = state.get("candidate")

    # A run that is already under way is followed to the end before anything else is launched,
    # even if develop has moved on since: the result is still newer than the current baseline.
    if candidate:
        finished = check_candidate(args, regression_dir, state, candidate)
        if not finished:
            return EXIT_NOT_CURRENT
        baseline_sha = get_baseline_commit(regression_dir)

    if baseline_sha and develop_sha.startswith(baseline_sha):
        logging.info("Baseline is current")
        return EXIT_CURRENT

    failed = state.setdefault("failed", {})
    if develop_sha in failed and not args.retry:
        logging.info(f"Run of {develop_sha[:7]} failed earlier ({failed[develop_sha]}); not rerunning."
                     " Use --retry to run it again")
        return EXIT_NOT_CURRENT
    if develop_sha in failed and not args.dry_run:
        # Move the failed run's output aside (it is kept), so that launch() starts a new run
        # rather than following the old one
        # The whole work directory, so the new run gets a fresh clone and conda too
        old_dir = baseline_output_dir(regression_dir, develop_sha).parent
        moved = None
        if old_dir.exists():
            moved = old_dir.with_name(f"{old_dir.name}.failed_{datetime.now():%Y%m%d%H%M%S}")
            old_dir.rename(moved)
            logging.log(NOTICE, f"Moved the failed run of {develop_sha[:7]} to {moved}")
        failed.pop(develop_sha)
        save_state(regression_dir, state)
        record_event(regression_dir, "retry", commit=develop_sha,
                     failed_output_dir=str(moved) if moved else None)

    launch(args, regression_dir, state, develop_sha)
    return EXIT_NOT_CURRENT


def read_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=f"Run the regression tests for the top of {BASELINE_BRANCH} and update"
                    f" {BASELINE_LINK} when they succeed. See the module docstring for exit statuses.")
    parser.add_argument("--account", help="Account to run jobs (required to launch a run)")
    parser.add_argument("--machine", help="Machine to run jobs (required to launch a run)")
    parser.add_argument("--regression_dir", default=DEFAULT_REGRESSION_DIR,
                        help=f"Directory to run regression tests (default: {DEFAULT_REGRESSION_DIR})")
    parser.add_argument("--clone_https", action="store_true",
                        help="Clone and query GitHub via https instead of ssh (use from cron, which"
                             " has no ssh agent)")
    parser.add_argument("-p", "--procs", type=int, default=1,
                        help="Passed to run_regression.py --procs (default: 1)")
    parser.add_argument("--conda_loc", help="Passed to run_regression.py --conda_loc")
    parser.add_argument("--stall_hours", type=float, default=4.0,
                        help="Give up on a run whose log and status files have not changed for this"
                             " many hours (default: 4)")
    parser.add_argument("--timeout_hours", type=float, default=24.0,
                        help="Give up on a run that has not finished this many hours after it was"
                             " launched (default: 24)")
    parser.add_argument("--list_old", action="store_true",
                        help="List baseline directories that nothing refers to any more and can be"
                             " removed; nothing is removed")
    parser.add_argument("--retry", action="store_true",
                        help="Run the top of develop again even if an earlier run of it failed")
    parser.add_argument("--promote", metavar="OUTPUT_DIR",
                        help=f"Point {BASELINE_LINK} at this output directory now, without checking"
                             " its results, and exit. For bootstrapping a new machine or accepting a"
                             " run with known failures.")
    parser.add_argument("--dry_run", action="store_true",
                        help="Report what would be done without launching or promoting anything")
    args = parser.parse_args()

    if not (args.promote or args.list_old or args.dry_run) and not (args.account and args.machine):
        parser.error("--account and --machine are required unless --promote, --list_old or --dry_run is given")

    return args


def acquire_lock(regression_dir: Path):
    """Take the lock that keeps this script and auto_rt.py from running at the same time (e.g.
    when a cron call runs long). Return the open lock file, which must be kept open while the lock
    is needed, or None if another instance holds it."""
    lock = open(regression_dir / LOCK_FILE, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


def setup_logging(regression_dir: Path, log_name: str, verbose: bool = False):
    """Log everything to a file, and print events (NOTICE and above) or, if verbose (e.g. for a
    dry run), everything."""
    log_dir = regression_dir / "logs"
    log_dir.mkdir(exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    file_handler = logging.FileHandler(log_dir / log_name)
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(file_handler)

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(logging.INFO if verbose else NOTICE)
    stdout_handler.setFormatter(logging.Formatter("%(message)s"))
    root.addHandler(stdout_handler)


def load_state(regression_dir: Path) -> dict:
    state_file = regression_dir / STATE_FILE
    if state_file.is_file():
        return json.loads(state_file.read_text())
    return {}


def save_state(regression_dir: Path, state: dict):
    # Write to a temporary file and rename, so an interrupted write never leaves a corrupt file
    state["updated"] = now()
    state_file = regression_dir / STATE_FILE
    tmp_file = state_file.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    os.replace(tmp_file, state_file)


def record_event(regression_dir: Path, event: str, **fields):
    """Append an event to the baseline history, one JSON object per line. The file is only ever
    appended to, so it is a complete record even if the state file is lost or edited."""
    entry = {"time": now(), "event": event, **fields}
    with open(regression_dir / HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    logging.info(f"History: {json.dumps(entry)}")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def same_commit(a: str, b: str) -> bool:
    """Whether two commit hashes, either of which may be abbreviated, name the same commit."""
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def link_record(output_dir: Path) -> dict:
    """Where a baseline is: output_dir as named (which may be a link to an earlier, identical
    baseline) and the real directory."""
    return {"output_dir": str(output_dir.absolute()), "real_output_dir": str(output_dir.resolve())}


def set_baseline(regression_dir: Path, state: dict, output_dir: Path, commit: str, how: str,
                 detail: str, **extra):
    """Make output_dir the baseline. Every change of baseline goes through here, so that the state
    file and history always match output.baseline."""
    previous = state.get("baseline", {}).get("commit") or get_baseline_commit(regression_dir)
    promote(output_dir, regression_dir)
    state["baseline"] = {"commit": commit, **link_record(output_dir), "how": how,
                         "detail": detail, "since": now(), **extra}
    for sha in [sha for sha in state.get("failed", {}) if same_commit(sha, commit)]:
        state["failed"].pop(sha)
    if same_commit(state.get("candidate", {}).get("commit"), commit):
        state.pop("candidate")
    save_state(regression_dir, state)
    record_event(regression_dir, "new_baseline", commit=commit, previous=previous, how=how,
                 detail=detail, **link_record(output_dir), **extra)


def sync_state(regression_dir: Path, state: dict):
    """Make the state file's record of the baseline match output.baseline, in case the link was
    changed by hand (or by a version of this script that didn't keep the record), and note the
    change in the history."""
    link = regression_dir / BASELINE_LINK
    current = get_baseline_commit(regression_dir) if link.is_symlink() else None
    recorded = state.get("baseline", {})
    output_dir = link.parent / os.readlink(link) if current else None
    if current and same_commit(recorded.get("commit"), current) \
            and recorded.get("output_dir") == str(output_dir.absolute()):
        return
    if not current and not recorded:
        return
    detail = f"{BASELINE_LINK} was changed outside update_baseline.py, or before this record was kept"
    if current:
        state["baseline"] = {"commit": current, **link_record(output_dir),
                             "how": "found", "detail": detail, "since": now()}
        event = dict(commit=current, **link_record(output_dir))
    else:
        state.pop("baseline")
        event = {}
    save_state(regression_dir, state)
    record_event(regression_dir, "baseline_found" if current else "baseline_missing",
                 previous=recorded.get("commit"), detail=detail, **event)
    logging.log(NOTICE, f"WARNING: {detail}; it now points at"
                        f" {os.readlink(link) if current else 'nothing'}. Recorded this in {HISTORY_FILE}.")


def baseline_output_dir(regression_dir: Path, sha: str) -> Path:
    """Where the baseline run of a commit goes: each commit gets its own work directory, with a
    fresh clone and conda (as PR tests do), so that a change to a conda environment is picked up
    by the next baseline: develop/<sha7>/dtc-vx-workflow and develop/<sha7>/output.<sha7>.
    (Baselines made before this layout are in develop/output.<sha7>; links to them still work.)"""
    return regression_dir / BASELINE_BRANCH / sha[:7] / f"output.{sha[:7]}"


def get_remote_head(clone_https: bool) -> str:
    repo = f"https://github.com/{WORKFLOW_REPO}" if clone_https else f"git@github.com:{WORKFLOW_REPO}"
    result = subprocess.run(["git", "ls-remote", repo, f"refs/heads/{BASELINE_BRANCH}"],
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"git ls-remote {repo} failed: {result.stderr.strip()}")
    return result.stdout.split()[0]


def get_baseline_commit(regression_dir: Path):
    """Return the (abbreviated) commit that output.baseline points at, from the name of the
    output.<commit> directory it links to, or None if there is no baseline."""
    link = regression_dir / BASELINE_LINK
    if not link.exists():
        return None
    # Read only the link itself: what it points at may also be a link
    name = Path(os.readlink(link)).name
    if not name.startswith("output."):
        logging.warning(f"{link} points at {os.readlink(link)}, which is not an output.<commit> directory")
        return None
    return name[len("output."):]


def launch(args, regression_dir: Path, state: dict, sha: str):
    short_sha = sha[:7]
    output_dir = baseline_output_dir(regression_dir, sha)

    if output_dir.exists():
        # Probably a run launched by hand; follow it rather than refusing to do anything
        logging.log(NOTICE, f"Found an existing run of {BASELINE_BRANCH} {short_sha}: {output_dir};"
                            " following it as the baseline candidate")
        detail = "found an existing run, probably launched by hand; following it"
    else:
        cmd = [sys.executable, str(Path(__file__).resolve().parent / "run_regression.py"),
               "--branch", BASELINE_BRANCH, "--commit", short_sha,
               "--account", str(args.account), "--machine", str(args.machine),
               "--regression_dir", str(regression_dir), "--work_dir", str(output_dir.parent),
               "--procs", str(args.procs)]
        if args.clone_https:
            cmd.append("--clone_https")
        if args.conda_loc:
            cmd += ["--conda_loc", args.conda_loc]

        if args.dry_run:
            logging.log(NOTICE, f"DRY RUN: would launch: {' '.join(cmd)}")
            return

        logging.info(f"Running: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        logging.info(f"run_regression.py output:\n{result.stdout}{result.stderr}")
        if result.returncode != 0 or not output_dir.is_dir():
            raise RuntimeError(f"run_regression.py failed (exit {result.returncode}); see the log")
        logging.log(NOTICE, f"Launched regression tests of {BASELINE_BRANCH} {short_sha} for a new"
                            f" baseline: {output_dir}")
        detail = "launched run_regression.py"

    if args.dry_run:
        return
    state["candidate"] = {
        "commit": sha,
        "output_dir": str(output_dir),
        "launched": now(),
    }
    save_state(regression_dir, state)
    record_event(regression_dir, "launched", commit=sha, output_dir=str(output_dir), detail=detail)


def check_candidate(args, regression_dir: Path, state: dict, candidate: dict) -> bool:
    """Check on the baseline candidate run. Return True once it is resolved (promoted or failed),
    False while it is still running."""
    output_dir = Path(candidate["output_dir"])
    short_sha = candidate["commit"][:7]
    status, detail = evaluate_run(output_dir, candidate["launched"],
                                  args.stall_hours, args.timeout_hours)
    logging.info(f"Candidate {short_sha} ({output_dir}): {status} {detail}")

    if status == "RUNNING":
        if not args.dry_run:
            candidate.update(status=status, detail=detail, checked=now())
            save_state(regression_dir, state)
        return False

    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: candidate {short_sha} is {status} {detail}; would"
                            f" {'promote it' if status == 'PASSED' else 'record the failure'}")
        return False

    if status == "PASSED":
        set_baseline(regression_dir, state, output_dir, candidate["commit"], "tests passed", detail)
        logging.log(NOTICE, f"New baseline: {BASELINE_BRANCH} {short_sha} ({output_dir}). {detail}")
        return True

    if status in ("STALLED", "TIMED_OUT"):
        detail = f"{detail}. {stop_run(output_dir)}"
    state.setdefault("failed", {})[candidate["commit"]] = f"{status}: {detail}"
    state.pop("candidate")
    save_state(regression_dir, state)
    record_event(regression_dir, "run_failed", commit=candidate["commit"], status=status,
                 detail=detail, output_dir=str(output_dir))
    logging.log(NOTICE, f"Regression tests of {BASELINE_BRANCH} {short_sha} {status}: {detail}\n"
                        f"Keeping the current baseline. Output: {output_dir}\n"
                        "To accept this run anyway: update_baseline.py --promote"
                        f" {output_dir}\n"
                        "To run it again: update_baseline.py --retry ...")
    return True


def evaluate_run(output_dir: Path, launched: str, stall_hours: float, timeout_hours: float):
    """Return (status, detail) for a test run, where status is RUNNING, PASSED, FAILED, STALLED
    or TIMED_OUT."""
    log_file = output_dir / "log.run_WE2E_tests"
    status_files = sorted((f for pattern in STATUS_FILE_GLOBS for f in output_dir.glob(pattern)),
                          key=lambda f: f.stat().st_mtime)

    finished = log_file.is_file() and FINISHED_RE.search(tail(log_file))
    if finished:
        if not status_files:
            return "FAILED", f"no WE2E status file ({' or '.join(STATUS_FILE_GLOBS)}) found"
        statuses = read_expt_statuses(status_files[-1])
        bad = sorted(f"{expt} ({status})" for expt, status in statuses.items() if status != "COMPLETE")
        if not statuses:
            return "FAILED", f"no experiments found in {status_files[-1].name}"
        if bad:
            return "FAILED", f"{len(bad)} of {len(statuses)} experiments did not complete: {', '.join(bad)}"
        return "PASSED", f"All {len(statuses)} experiments completed."

    # The launched command writes its exit status when it ends, finished or not
    exit_file = output_dir / EXIT_STATUS_FILE
    if exit_file.is_file():
        code = exit_file.read_text().strip()
        return "FAILED", (f"the test command exited (status {code}) before all experiments"
                          f" finished; see {output_dir / 'nohup.out'}")

    now = time.time()
    hours_running = (now - datetime.fromisoformat(launched).timestamp()) / 3600
    if hours_running > timeout_hours:
        return "TIMED_OUT", f"not finished {hours_running:.1f} hours after launch"

    # run_we2e_tests.py rewrites the status file on every pass, so if nothing has been written
    # for a long time the script has probably died (e.g. the login node was rebooted)
    activity = [f for f in [log_file, output_dir / "nohup.out", *status_files] if f.is_file()]
    last_write = max((f.stat().st_mtime for f in activity), default=0)
    if last_write:
        hours_quiet = (now - last_write) / 3600
    else:
        hours_quiet = hours_running
    if hours_quiet > stall_hours:
        return "STALLED", (f"no log or status file updates for {hours_quiet:.1f} hours;"
                           f" check {output_dir / 'nohup.out'}")

    return "RUNNING", f"({hours_running:.1f} hours since launch)"


def stop_run(output_dir: Path) -> str:
    """A run that stalled or timed out may still be running, and would then overlap the next one.
    Stop it if that can be done safely, and return a sentence saying what was done or what to do.
    The process group recorded at launch is only signaled if this is the host it was launched on
    and the group's leader is still the test command for this output directory, so a recycled
    process ID can't lead to stopping something else."""
    if (output_dir / EXIT_STATUS_FILE).is_file():
        return "Its test command has exited."
    info_file = output_dir / LAUNCH_INFO_FILE
    if not info_file.is_file():
        return ("It may still be running (its process wasn't recorded at launch): look for its"
                " run_we2e_tests.py process and stop it by hand.")
    info = json.loads(info_file.read_text())
    pgid, host = info["pgid"], info["host"]
    if host != socket.gethostname():
        return (f"It may still be running on {host}: stop it there with `kill -- -{pgid}`"
                f" (after checking with `ps -g {pgid}`).")
    try:
        cmdline = Path(f"/proc/{pgid}/cmdline").read_bytes().decode(errors="replace")
    except OSError:
        cmdline = ""
    if str(output_dir.absolute()) not in cmdline:
        # The group's leader is gone (or the ID now belongs to something else). Processes it
        # started may remain in the group, but they can't be told apart from a different group
        # that reused the ID, so they are only pointed out
        try:
            os.killpg(pgid, 0)
        except OSError:
            return "Its test command is no longer running."
        return (f"Its test command has ended, but process group {pgid} still has processes: if"
                f" `ps -g {pgid}` shows they belong to this run, stop them with `kill -- -{pgid}`.")
    try:
        os.killpg(pgid, signal.SIGTERM)
    except OSError as e:
        return f"It is still running, as process group {pgid}, but couldn't be stopped: {e}."
    return (f"Its test command (process group {pgid}) was stopped. Batch jobs it had already"
            " submitted were not cancelled: check squeue.")


def check_disk_space(regression_dir: Path, min_free_gb: float = DEFAULT_MIN_FREE_GB):
    """Warn, on every call so it is mailed until dealt with, when the project quota holding the
    regression directory is nearly used up (less than min_free_gb, or over 90% of its file count).
    Uses saccount_params, so it is skipped quietly on machines without it."""
    if not shutil.which("saccount_params"):
        logging.info("saccount_params not found; not checking disk space")
        return
    try:
        result = subprocess.run(["saccount_params"], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        logging.log(NOTICE, f"WARNING: Could not check disk space with saccount_params: {e}")
        return
    # The quota whose directory is the closest parent of the regression directory
    paths = [str(regression_dir.absolute()), str(regression_dir.resolve())]
    quota = None
    for match in QUOTA_RE.finditer(result.stdout):
        directory = match.group(1).rstrip("/")
        if any(p == directory or p.startswith(directory + "/") for p in paths):
            if quota is None or len(directory) > len(quota.group(1).rstrip("/")):
                quota = match
    if quota is None:
        logging.info(f"saccount_params lists no quota for {regression_dir}; not checking disk space")
        return
    directory, used, limit = quota.group(1), int(quota.group(2)), int(quota.group(3))
    free = limit - used
    logging.info(f"Disk space for {directory}: {used} GB used of {limit} GB ({free} GB free)")
    advice = (f"Remove old runs (see update_baseline.py --list_old and auto_rt.py --list_closed in"
              f" {regression_dir}), or old files elsewhere in {directory}.")
    if free < min_free_gb:
        logging.log(NOTICE, f"WARNING: Only {free} GB of disk space left in {directory}"
                            f" ({used} GB used of the {limit} GB quota), which holds the regression"
                            f" tests in {regression_dir}. {advice}")
    if quota.group(4) and int(quota.group(4)) > 0.9 * int(quota.group(5)):
        logging.log(NOTICE, f"WARNING: {directory} has {quota.group(4)} files, over 90% of its"
                            f" quota of {quota.group(5)}. {advice}")


def list_old(regression_dir: Path, state: dict):
    """Print the baseline directories under develop/ that nothing refers to: not the baseline
    (nor a link on the way to it), and not the run in progress. Failed runs moved aside by
    --retry, and the shared clone that baselines used before each got its own, are listed too."""
    develop = regression_dir / BASELINE_BRANCH
    keep = set()
    link = regression_dir / BASELINE_LINK
    if link.is_symlink():
        # every step from output.baseline to the real output: the link it names (which may be a
        # link to an earlier baseline) and the real directory, each with its work directory
        named = (link.parent / os.readlink(link)).absolute()
        for path in (named, named.resolve()):
            keep.add(Path(os.path.normpath(path)))
            keep.add(Path(os.path.normpath(path.parent)))
    if state.get("candidate"):
        output_dir = Path(state["candidate"]["output_dir"]).absolute()
        keep.update({output_dir, output_dir.parent})
    old = sorted(entry for entry in develop.iterdir()
                 if Path(os.path.normpath(entry.absolute())) not in keep) if develop.is_dir() else []
    if not old:
        print(f"Nothing in {develop} is out of use.")
        return
    print("These are not the baseline, part of the way to it, or in progress, so they can be removed:")
    for entry in old:
        what = ("a link" if entry.is_symlink() else
                "a failed run moved aside by --retry" if ".failed_" in entry.name else
                "the clone shared by baselines before each got its own" if entry.name == "dtc-vx-workflow" else
                "only a link to an earlier baseline" if (entry / f"output.{entry.name}").is_symlink() else
                "an old baseline")
        print(f"  {entry}  ({what})")
    print(f"The baseline itself is {link.resolve() if link.is_symlink() else 'not set'}.")


def read_expt_statuses(status_file: Path) -> dict:
    """Read the status of each experiment from a WE2E status file. A line-based reader is used
    instead of a YAML parser so this script needs nothing beyond the standard library."""
    statuses = {}
    expt = None
    for line in status_file.read_text().splitlines():
        match = EXPT_RE.match(line)
        if match:
            expt = match.group(1)
            continue
        match = EXPT_STATUS_RE.match(line)
        if match and expt:
            # Drop the _YYYYMMDDHHMMSS suffix that run_we2e_tests.py adds to experiment names
            statuses[re.sub(r"_\d{14}$", "", expt)] = match.group(1)
    return statuses


def tail(path: Path, nbytes: int = 65536) -> str:
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - nbytes))
        return f.read().decode(errors="replace")


def promote(output_dir: Path, regression_dir: Path):
    """Point output.baseline at output_dir, replacing the link in one step so that a diff
    starting at the same moment never finds it missing."""
    link = regression_dir / BASELINE_LINK
    if link.exists() and not link.is_symlink():
        raise RuntimeError(f"{link} exists and is not a symbolic link; not replacing it")
    # Use a relative link when the output is inside the regression directory, so that the
    # directory can be moved or reached through a different mount path
    output_dir = output_dir.absolute()
    try:
        target = output_dir.relative_to(regression_dir.absolute())
    except ValueError:
        target = output_dir
    tmp_link = regression_dir / f".{BASELINE_LINK}.tmp"
    if tmp_link.is_symlink():
        tmp_link.unlink()
    tmp_link.symlink_to(target, target_is_directory=True)
    os.replace(tmp_link, link)
    logging.info(f"{link} -> {target}")


def manual_promote(output_dir: Path, regression_dir: Path, state: dict) -> int:
    if not output_dir.is_dir() or not output_dir.name.startswith("output."):
        logging.error(f"Not an output.<commit> directory: {output_dir}")
        return EXIT_ERROR
    # The full hash is known if the run was launched by this script (it may be the run in progress,
    # or one recorded as failed); otherwise use the abbreviated one in the directory name
    commit = output_dir.name[len("output."):]
    known = [state.get("candidate", {}).get("commit"), *state.get("failed", {})]
    commit = next((sha for sha in known if same_commit(sha, commit)), commit)
    why = state.get("failed", {}).get(commit)
    set_baseline(regression_dir, state, output_dir, commit, "promoted by hand",
                 f"the run had {why}" if why else "")
    logging.log(NOTICE, f"New baseline (promoted by hand): {output_dir}")
    return EXIT_CURRENT


if __name__ == "__main__":
    sys.exit(main())
