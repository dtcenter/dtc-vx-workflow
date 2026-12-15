#!/usr/bin/env python3
"""
Automated regression testing: keep the baseline current and test pull requests labeled run_RT.

Meant to be run regularly from cron. It calls update_baseline.py itself (step 3), so only this
script goes in the crontab; a separate cron entry for update_baseline.py would be redundant
(though harmless, as the two share a lock). Each call does the following and exits:

  1. Queue every open pull request that has the run_RT label: record a test request for the
     PR's current head commit and remove the label. A maintainer re-applies the label to test
     the PR again.
  2. If a test run (of a PR or of the baseline) is in progress, check on it and stop. Only one
     run is in progress at a time, so the batch queue is never flooded.
  3. Make sure the baseline is current, with update_baseline.py. If it isn't, that run comes
     before any PR test, unless develop now holds exactly the code of a PR test that matched
     the baseline, in which case the baseline is reused instead of rebuilt.
  4. Launch the oldest queued PR test.
  5. Remove the requests of a PR made stale by a test of a newer commit of the PR, and set the
     RT pending / RT running / RT error / RT diffs labels from the queue. Progress is shown with labels
     rather than comments, since every comment emails everyone subscribed to the PR.

Each call also warns when the disk quota is nearly used up (see update_baseline.check_disk_space).

When a PR test finishes, run_diff.py compares its output to the baseline in a Slurm job, and
the results are posted on the PR. The test counts as in progress until then.

The queue is kept on disk under {regression_dir}/autoRT, one directory per PR and one
subdirectory per test request, named after the head commit that was labeled:

  autoRT/pr_12/abc1234/
      pr_info.json       PR number, head commit, title, when queued and launched
      launch.log         output of run_regression.py
      dtc-vx-workflow/   a fresh clone of the PR's merge commit, with its own fresh conda
      output.def5678/    test output, named after the merge commit
      run_result.json    how the test run ended
      diff_job.sh        the Slurm job that runs run_diff.py, and its output, diff_job.out
      diff_WE2E_*.txt    the run_diff.py log
      diff_exit          exit status of run_diff.py (or why there is none)
      result.json        written once everything is done and reported, or the request was
                         skipped, cancelled or failed to launch

The state of a request follows from which of these files exist (see test_state). If the same
commit is labeled again after it was tested, the next request is named abc1234_2, and so on.

A queued request is only launched if the PR's head is still the commit that was labeled: a
push after the label was applied needs a maintainer to look at the PR and label it again. This
matters because anyone who can push to the PR's branch can change the code that runs under
this account.

GitHub access needs a token with write access to the repository's pull requests (to change
labels and comment), from the GITHUB_TOKEN environment variable or --token_file. With --dry_run,
no token is needed and nothing is changed, on GitHub or on disk.
"""

import argparse
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import update_baseline as ub
from update_baseline import NOTICE
from regression_common import WORKFLOW_REPO, DEFAULT_REGRESSION_DIR, BASELINE_BRANCH

GITHUB_API = "https://api.github.com"
# label that requests a test of a PR
RUN_LABEL = "run_RT"
# labels that show a PR's place in the queue; unlike comments, labels don't send email
PENDING_LABEL = "RT pending"
RUNNING_LABEL = "RT running"
ERROR_LABEL = "RT error"
DIFF_LABEL = "RT diffs"
PASSED_LABEL = "RT passed"
STATUS_LABELS = (PENDING_LABEL, RUNNING_LABEL, ERROR_LABEL, DIFF_LABEL, PASSED_LABEL)
# test states in which a request counts as running (see test_state)
RUNNING_STATES = ("LAUNCHED", "DIFF_PENDING", "DIFFING", "REPORTING")
# Final statuses (in result.json) of requests whose tests ran or were meant to, with the label
# each gives the PR; skipped and cancelled requests leave the earlier result standing.
# DIFFERS: everything ran, but the output differs from the baseline, which a PR may well intend;
# FAILED and LAUNCH_FAILED: something went wrong, and needs looking into.
OUTCOME_LABELS = {"PASSED": PASSED_LABEL, "DIFFERS": DIFF_LABEL, "FAILED": ERROR_LABEL, "LAUNCH_FAILED": ERROR_LABEL}
# run_diff.py statuses that are differences in the output, rather than signs of a problem: changed
# files, and tests or dates present in only one of the two outputs (e.g. a test added by the PR)
DIFFERENCE_STATUSES = ("FAILED (diffs found)", "FAILED (not in baseline)", "FAILED (not in baseline output)",
                       "FAILED (not in new output)")
DEFAULT_TOKEN_FILE = "~/.config/dtc-vx-workflow/github_token"
# directory in the regression directory for the PR test queue (it can also hold the clone that
# cron runs this script from, as long as that is not named pr_*)
PR_ROOT = "autoRT"
INFO_FILE = "pr_info.json"
RESULT_FILE = "result.json"
LAUNCH_LOG = "launch.log"
RUN_RESULT_FILE = "run_result.json"
DIFF_JOB_FILE = "diff_job.json"
DIFF_EXIT_FILE = "diff_exit"
# run statuses whose output is compared to the baseline
DIFFED_STATUSES = ("PASSED", "FAILED")
# warn this many days before the GitHub token expires
TOKEN_WARNING_DAYS = 14


def main():
    args = read_args()
    regression_dir = Path(args.regression_dir)
    if not regression_dir.is_dir():
        print(f"ERROR: Regression directory does not exist: {regression_dir}")
        return 1

    ub.setup_logging(regression_dir, "auto_rt.log", verbose=args.dry_run)
    # kept open (and so locked) until this script exits
    lock_file = ub.acquire_lock(regression_dir)
    if lock_file is None:
        logging.info("Another instance holds the lock; exiting")
        return 0

    try:
        github = GitHub(args, args.dry_run)
        if args.cancel:
            status = cancel(args, regression_dir / PR_ROOT / args.cancel)
            sync_labels(args, github, regression_dir / PR_ROOT)
            return status
        if args.rediff:
            return rediff(args, regression_dir / PR_ROOT / args.rediff)
        if args.list_closed:
            list_closed(github, regression_dir / PR_ROOT)
            return 0
        run(args, github, regression_dir)
        return 0
    except Exception:
        logging.exception("Unexpected error")
        return 1


def run(args, github, regression_dir: Path):
    pr_root = regression_dir / PR_ROOT
    # Every call, whatever else is going on
    ub.check_disk_space(regression_dir)

    # 1. Queue newly labeled PRs first, whatever else is going on, so the label is acknowledged.
    # A GitHub token problem puts PR testing on hold, but the rest carries on.
    github_ok = poll_github(args, github, pr_root)

    advance(args, github, regression_dir, pr_root, github_ok)

    remove_superseded(args, pr_root)

    # 5. Show each PR's place in the queue with labels, now that everything has moved along
    if github_ok:
        sync_labels(args, github, pr_root)


def advance(args, github, regression_dir: Path, pr_root: Path, github_ok: bool):
    """Steps 2-4 of run(): move the test in progress along, keep the baseline current, and
    launch the next test when there is nothing else to do."""
    # 2. One test run at a time: a PR test is in progress until it has been diffed
    if process_active_tests(args, github, regression_dir, pr_root):
        return

    # 3. The baseline must be current before PRs are compared to it. This also covers a
    # baseline run that is in progress. If develop now holds exactly the code of a PR merge that
    # matched the baseline, the baseline output is still valid and isn't rebuilt.
    if reuse_baseline(args, regression_dir, pr_root) and args.dry_run:
        return
    baseline_args = argparse.Namespace(**vars(args), promote=None, retry=False,
                                       conda_loc=None, clone_https=True, list_old=False)
    if ub.run(baseline_args, regression_dir) != ub.EXIT_CURRENT:
        logging.info("Baseline is not current; not launching PR tests")
        report_blocked_queue(regression_dir, pr_root)
        return

    # 4. Launch the next PR test
    if not github_ok:
        logging.info("No GitHub access; not launching PR tests")
        return
    launch_next_test(args, github, pr_root)


def report_blocked_queue(regression_dir: Path, pr_root: Path):
    """If a failed baseline run is holding up queued PR tests, say so on every call (and so in
    every cron mail) until someone deals with it: nothing else will."""
    state = ub.load_state(regression_dir)
    failed = state.get("failed", {})
    if state.get("candidate") or not failed:
        return
    develop_sha = ub.get_remote_head(True)
    if develop_sha not in failed:
        return
    waiting = sorted({read_info(d)["pr"] for d in all_tests(pr_root) if test_state(d) == "QUEUED"})
    if not waiting:
        return
    output_dir = ub.baseline_output_dir(regression_dir, develop_sha)
    logging.log(NOTICE, f"WARNING: PR testing is on hold: the baseline run of {BASELINE_BRANCH}"
                        f" {develop_sha[:7]} failed ({failed[develop_sha]}), and PR tests are only"
                        f" run against a current baseline. Waiting: "
                        f"{', '.join(f'#{n}' for n in waiting)}.\n"
                        f"To accept the run anyway: update_baseline.py --regression_dir {regression_dir}"
                        f" --promote {output_dir}\n"
                        f"To run it again: update_baseline.py --regression_dir {regression_dir}"
                        " --account ... --machine ... --retry")


def poll_github(args, github, pr_root: Path) -> bool:
    """Queue the PRs labeled for testing. Return False if there is a problem with the GitHub
    token, which is reported (and so mailed by cron) on every call until it is fixed."""
    try:
        numbers = labeled_prs(github, RUN_LABEL)
        warn_if_token_expiring(github)
        for number in numbers:
            try:
                enqueue(args, github, pr_root, number)
            except TokenError:
                raise
            except Exception:
                logging.exception(f"Could not queue PR #{number}")
    except TokenError as e:
        logging.log(NOTICE, f"ERROR: {e}\nPR testing is on hold until this is fixed; the baseline is"
                            " still kept current. See \"GitHub token\" in tests/regression/README.md.")
        return False
    except Exception as e:
        # e.g. GitHub is down or rate limiting, or the network is: carry on with everything that
        # doesn't need GitHub (running tests and the baseline), and try again next time
        logging.log(NOTICE, f"ERROR: Could not check GitHub for labeled PRs: {e}\nNo PR tests are"
                            " queued or launched on this call; running tests and the baseline are"
                            " still looked after.")
        return False
    return True


def warn_if_token_expiring(github):
    """GitHub sends the expiration date of the token with every response; warn ahead of it, so
    there is time to make a new token (and for an organization owner to approve it)."""
    if not github.expiration:
        return
    # e.g. "2027-03-09 17:00:00 UTC" or "2027-03-09 10:00:00 -0700"
    try:
        expires = datetime.strptime(github.expiration.replace(" UTC", " +0000"), "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        logging.info(f"Could not read the token expiration date: {github.expiration}")
        return
    days_left = (expires - datetime.now(timezone.utc)).total_seconds() / 86400
    logging.info(f"GitHub token expires {github.expiration} ({days_left:.0f} days)")
    if days_left <= TOKEN_WARNING_DAYS:
        logging.log(NOTICE, f"WARNING: The GitHub token used for PR testing expires"
                            f" {github.expiration} ({days_left:.0f} days). Replace it before then;"
                            " see \"GitHub token\" in tests/regression/README.md.")


def read_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Keep the regression baseline current and run the regression tests for pull"
                    f" requests labeled {RUN_LABEL}, one run at a time.")
    parser.add_argument("--account", help="Account to run jobs (required unless --dry_run)")
    parser.add_argument("--machine", help="Machine to run jobs (required unless --dry_run)")
    parser.add_argument("--regression_dir", default=DEFAULT_REGRESSION_DIR,
                        help=f"Directory to run regression tests (default: {DEFAULT_REGRESSION_DIR})")
    parser.add_argument("-p", "--procs", type=int, default=1,
                        help="Passed to run_regression.py --procs (default: 1)")
    parser.add_argument("--token_file", default=DEFAULT_TOKEN_FILE,
                        help="File holding the GitHub token, readable only by you; used when the"
                             f" GITHUB_TOKEN environment variable is not set (default: {DEFAULT_TOKEN_FILE})")
    parser.add_argument("--stall_hours", type=float, default=4.0,
                        help="Give up on a run whose log and monitor files have not changed for this"
                             " many hours (default: 4)")
    parser.add_argument("--timeout_hours", type=float, default=24.0,
                        help="Give up on a run that has not finished this many hours after it was"
                             " launched (default: 24)")
    parser.add_argument("--diff_partition", default="u1-service",
                        help="Slurm partition for the diff job (default: u1-service, on Ursa)")
    parser.add_argument("--diff_qos", default="batch",
                        help="Slurm QOS for the diff job (default: batch)")
    parser.add_argument("--diff_walltime", default="01:00:00",
                        help="Wall time limit of the diff job (default: 01:00:00)")
    parser.add_argument("--dry_run", action="store_true",
                        help="Report what would be done without changing anything on GitHub or on disk")
    parser.add_argument("--cancel", metavar="pr_N/REQUEST",
                        help="Cancel a queued request, e.g. pr_70/abc1234, and exit")
    parser.add_argument("--rediff", metavar="pr_N/REQUEST",
                        help="Diff a finished request again, e.g. pr_69/0188512, and report the new"
                             " results: move its diff files and result aside (into previous_diff_*/),"
                             " so that the next call submits a new diff job. Then exit.")
    parser.add_argument("--list_closed", action="store_true",
                        help="List the request directories of PRs that have been closed, for cleaning"
                             " up, and exit. Nothing is deleted.")
    args = parser.parse_args()

    if not (args.dry_run or args.cancel or args.rediff or args.list_closed) and not (args.account and args.machine):
        parser.error("--account and --machine are required unless --dry_run, --cancel, --rediff"
                     " or --list_closed is given")
    # placeholders for what a dry run reports
    args.account = args.account or "<account>"
    args.machine = args.machine or "<machine>"

    return args


class TokenError(Exception):
    """The GitHub token is missing, unreadable, or was rejected (e.g. because it expired)."""


def read_token(args):
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    token_file = Path(args.token_file).expanduser()
    if token_file.is_file():
        if token_file.stat().st_mode & 0o077:
            raise TokenError(f"{token_file} must be readable only by you: chmod 600 {token_file}")
        return token_file.read_text().strip()
    if args.dry_run or args.list_closed:
        logging.info("No GitHub token; making read-only requests without one")
        return None
    raise TokenError(f"No GitHub token: set GITHUB_TOKEN or create {token_file}")


class GitHub:
    """Minimal GitHub REST API client using only the standard library."""

    def __init__(self, args, dry_run):
        self.args = args
        self.dry_run = dry_run
        self.token = None
        self.token_read = False
        # expiration date of the token, from the last response
        self.expiration = None

    def get(self, path):
        return self._request("GET", path)

    def change(self, method, path, data=None, what=""):
        """Make a request that changes something, unless this is a dry run."""
        if self.dry_run:
            logging.log(NOTICE, f"DRY RUN: would {what}")
            return None
        return self._request(method, path, data)

    def comment(self, number, body) -> bool:
        """Comment on a PR. Failing to post a comment is reported but does not stop anything.
        Return True if the comment was posted."""
        try:
            self.change("POST", f"/repos/{WORKFLOW_REPO}/issues/{number}/comments", {"body": body},
                        what=f"comment on PR #{number}:\n{body}")
        except Exception as e:
            logging.log(NOTICE, f"ERROR: Could not comment on PR #{number}: {e}\nThe comment was: {body}")
            return False
        return True

    def _request(self, method, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(GITHUB_API + path, data=body, method=method)
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "dtc-vx-workflow-regression-tests")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        if not self.token_read:
            self.token = read_token(self.args)
            self.token_read = True
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                text = response.read().decode()
                self.expiration = response.headers.get("GitHub-Authentication-Token-Expiration")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            if e.code == 401:
                raise TokenError("GitHub rejected the token (HTTP 401); it has probably expired or"
                                 f" been revoked. GitHub said: {detail}") from None
            if e.code == 403 and "not accessible by personal access token" in detail:
                raise TokenError(f"The token is not allowed to {method} {path} (HTTP 403). It may"
                                 " still be awaiting approval by an organization owner, or lack the"
                                 " \"Pull requests: Read and write\" permission."
                                 f" GitHub said: {detail}") from None
            raise RuntimeError(f"GitHub API {method} {path} failed: HTTP {e.code}: {detail}") from None
        return json.loads(text) if text else None


def labeled_prs(github, label, state="open") -> list:
    query = urllib.parse.urlencode({"labels": label, "state": state, "per_page": 100})
    issues = github.get(f"/repos/{WORKFLOW_REPO}/issues?{query}")
    # The issues API lists PRs too; only PRs are wanted
    numbers = sorted(issue["number"] for issue in issues if "pull_request" in issue)
    logging.info(f"{'Open' if state == 'open' else 'All'} PRs labeled {label}: {numbers or 'none'}")
    return numbers


def enqueue(args, github, pr_root: Path, number: int):
    pr = github.get(f"/repos/{WORKFLOW_REPO}/pulls/{number}")
    head = pr["head"]["sha"]

    # Remove the label before queueing, and queue only if that worked: a label that stays on
    # would queue the PR again on every call
    label = urllib.parse.quote(RUN_LABEL, safe="")
    github.change("DELETE", f"/repos/{WORKFLOW_REPO}/issues/{number}/labels/{label}",
                  what=f"remove the {RUN_LABEL} label from PR #{number}")

    # Labeling a commit that is already waiting to be tested doesn't queue it again
    pr_dir = pr_root / f"pr_{number}"
    waiting = [d for d in test_dirs(pr_dir) if test_state(d) == "QUEUED" and read_info(d)["head_sha"] == head]
    if waiting:
        logging.info(f"PR #{number} {head[:7]} is already queued in {waiting[0]}")
        return

    test_dir = new_test_dir(pr_dir, head)
    info = {
        "pr": number,
        "head_sha": head,
        "head_label": pr["head"]["label"],
        "title": pr["title"],
        # to the microsecond, since this orders the queue
        "queued": datetime.now().isoformat(),
    }
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would queue PR #{number} {head[:7]} in {test_dir}")
    else:
        test_dir.mkdir(parents=True)
        write_json(test_dir / INFO_FILE, info)
        logging.log(NOTICE, f"Queued PR #{number} {head[:7]} ({pr['title']}) in {test_dir}")
    # No comment: every comment emails everyone subscribed to the PR. The pending label, set by
    # sync_labels, shows that the request was queued.


def process_active_tests(args, github, regression_dir: Path, pr_root: Path) -> bool:
    """Move each launched test along: when its run ends, submit the diff job; when the diff job
    ends, report the results on the PR. Return True if a test run or diff job is still going."""
    busy = False
    for test_dir in all_tests(pr_root):
        # One broken request (e.g. a damaged file) is reported, on every call until it is fixed or
        # removed, but doesn't stop the others
        try:
            busy = process_test(args, github, regression_dir, test_dir) or busy
        except Exception:
            logging.exception(f"ERROR: Could not process {test_dir}; skipping it. Fix or remove it"
                              " (see \"Cancelling a request and cleaning up\" in the README).")
    return busy


def process_test(args, github, regression_dir: Path, test_dir: Path) -> bool:
    """Move one test request along (see process_active_tests). Return True if it is busy."""
    state = test_state(test_dir)
    info = read_info(test_dir)
    name = f"PR #{info['pr']} test {test_dir.name}"

    if state == "LAUNCHED":
        # "launched" is written just after the launch; if that was interrupted, the output
        # directory's creation is close enough
        launched = info.get("launched") or datetime.fromtimestamp(
            output_dir(test_dir).stat().st_mtime).isoformat(timespec="seconds")
        status, detail = ub.evaluate_run(output_dir(test_dir), launched,
                                         args.stall_hours, args.timeout_hours)
        logging.info(f"{name}: {status} {detail}")
        if status == "RUNNING":
            return True
        if args.dry_run:
            logging.log(NOTICE, f"DRY RUN: {name} run ended: {status}: {detail}; would"
                                f" {'submit the diff job' if status in ('PASSED', 'FAILED') else 'report it'}")
            return True
        if status in ("STALLED", "TIMED_OUT"):
            # It may still be running, and would overlap the next test
            detail = f"{detail}. {ub.stop_run(output_dir(test_dir))}"
        write_json(test_dir / RUN_RESULT_FILE, {"status": status, "detail": detail, "ended": now()})
        logging.log(NOTICE, f"{name} run ended: {status}: {detail}")
        state = test_state(test_dir)

    if state == "DIFF_PENDING":
        if args.dry_run:
            logging.log(NOTICE, f"DRY RUN: would submit the diff job for {name}")
        else:
            submit_diff(args, regression_dir, test_dir)
        return True

    if state == "DIFFING":
        if not diff_finished(args, test_dir):
            return True
        state = "REPORTING"

    if state == "REPORTING":
        report(args, github, test_dir)

    return False


def submit_diff(args, regression_dir: Path, test_dir: Path):
    """Submit a Slurm job that runs run_diff.py on the output of a test, using the test's own
    clone and conda (so changes to run_diff.py, the test list or the vx_diff environment are
    tested too). The job writes the exit status of run_diff.py to diff_exit."""
    info = read_info(test_dir)
    q = shlex.quote
    # Follow output.baseline one level only, to the output.<commit> it names: that directory may
    # itself be a link to an earlier, identical baseline (see reuse_baseline)
    link = regression_dir.absolute() / ub.BASELINE_LINK
    baseline = link.parent / os.readlink(link)
    exit_file = test_dir / DIFF_EXIT_FILE
    script = test_dir / "diff_job.sh"
    script.write_text(f"""#!/bin/bash
#SBATCH --job-name=rt_diff_pr{info['pr']}
#SBATCH --account={args.account}
#SBATCH --partition={args.diff_partition}
#SBATCH --qos={args.diff_qos}
#SBATCH --ntasks=1
#SBATCH --time={args.diff_walltime}
#SBATCH --output={test_dir / 'diff_job.out'}

# Write output as it happens, instead of when Python's buffer fills (it isn't writing to a terminal)
export PYTHONUNBUFFERED=1
cd {q(str(test_dir / 'dtc-vx-workflow'))}
source ./setup_conda.sh vx_diff --non-interactive && \
python3 ./tests/regression/run_diff.py {q(str(output_dir(test_dir)))} \
  --regression_dir {q(str(regression_dir))} --baseline_dir {q(str(baseline))} --log_dir {q(str(test_dir))}
echo $? > {q(str(exit_file))}.tmp && mv {q(str(exit_file))}.tmp {q(str(exit_file))}
""")
    result = subprocess.run(["sbatch", "--parsable", str(script)], capture_output=True, text=True,
                            cwd=test_dir)
    if result.returncode != 0:
        exit_file.write_text(f"the diff job could not be submitted: {result.stderr.strip()}\n")
        logging.log(NOTICE, f"ERROR: sbatch failed for {script}: {result.stderr.strip()}")
        return
    job_id = result.stdout.strip().split(";")[0]
    write_json(test_dir / DIFF_JOB_FILE, {"job_id": job_id, "submitted": now(),
                                          "baseline": str(baseline)})
    logging.log(NOTICE, f"Submitted diff job {job_id} for PR #{info['pr']} test {test_dir.name}"
                        f" against baseline {baseline.name}")


def diff_finished(args, test_dir: Path) -> bool:
    """Return True if the diff job has ended. If it ended without writing diff_exit (e.g. it
    ran out of time or was cancelled), write diff_exit to say so."""
    if (test_dir / DIFF_EXIT_FILE).is_file():
        return True
    job_id = json.loads((test_dir / DIFF_JOB_FILE).read_text())["job_id"]
    result = subprocess.run(["squeue", "--noheader", "--jobs", job_id, "--format", "%T"],
                            capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip():
        logging.info(f"Diff job {job_id} for {test_dir}: {result.stdout.strip()}")
        return False
    if result.returncode != 0 and "Invalid job id" not in result.stderr:
        # Slurm itself may be having trouble; check again next time
        logging.info(f"Could not check diff job {job_id}: {result.stderr.strip()}")
        return False
    # The job may have written diff_exit just before leaving the queue
    if (test_dir / DIFF_EXIT_FILE).is_file():
        return True
    if not args.dry_run:
        (test_dir / DIFF_EXIT_FILE).write_text(
            f"the diff job ({job_id}) ended without finishing; see {test_dir / 'diff_job.out'}\n")
    return True


def read_diff_results(test_dir: Path) -> dict:
    """Summarize the diff of a test: the status of each test (combining its dated
    subdirectories), or an error if there are no results."""
    exit_file = test_dir / DIFF_EXIT_FILE
    if not exit_file.is_file():
        return {"error": "the output was not compared to the baseline"}
    logs = sorted(test_dir.glob("diff_WE2E_*.txt"))
    if not logs:
        exit_text = exit_file.read_text().strip()
        if not exit_text.isdigit():
            # e.g. the job could not be submitted, or ended without finishing
            return {"error": exit_text}
        return {"error": f"run_diff.py produced no log (exit status {exit_text});"
                         f" see {test_dir / 'diff_job.out'}"}

    # The summary comes first in the log, one line per test or test/YYYYMMDDHH; the details
    # after it can be long, so stop there
    statuses = {}
    in_summary = False
    with open(logs[-1]) as log:
        for line in log:
            line = line.rstrip()
            if line == "SUMMARY:":
                in_summary = True
            elif line == "DETAILS:":
                break
            elif in_summary and ":  " in line:
                entry, status = (x.strip() for x in line.split(":  ", 1))
                statuses.setdefault(entry.split("/")[0], []).append(status)
    if not statuses:
        return {"error": f"no summary found in {logs[-1]}"}
    tests = {}
    for test, entry_statuses in statuses.items():
        problems = sorted(set(st for st in entry_statuses if st != "SUCCEEDED"))
        tests[test] = "; ".join(problems) if problems else "SUCCEEDED"
    return {"tests": tests, "log": str(logs[-1])}


def report(args, github, test_dir: Path):
    """Post the results of a finished test on the PR, then record that the request is done.
    If the comment can't be posted, try again next time."""
    info = read_info(test_dir)
    run_result = json.loads((test_dir / RUN_RESULT_FILE).read_text())
    diff = read_diff_results(test_dir)
    head, merge = info["head_sha"][:7], info.get("merge_sha", "?")
    diff_job = test_dir / DIFF_JOB_FILE
    baseline = (json.loads(diff_job.read_text())["baseline"] if diff_job.is_file() else None)
    baseline_commit = Path(baseline).name[len("output."):] if baseline else info.get("baseline_commit", "?")

    differ = {t: st for t, st in diff.get("tests", {}).items() if st != "SUCCEEDED"}
    if run_result["status"] != "PASSED" or "tests" not in diff:
        overall = "FAILED"
        headline = "Some checks did not pass; see below."
    elif not differ:
        overall = "PASSED"
        headline = "All experiments completed, and the output matches the baseline."
    elif all(s in DIFFERENCE_STATUSES for st in differ.values() for s in st.split("; ")):
        overall = "DIFFERS"
        headline = (f"All experiments completed, but the output of {len(differ)} test(s) differs from the"
                    f" baseline. If this PR is meant to change these results, that is expected;"
                    f" reviewers should check that the differences below are the ones intended.")
    else:
        overall = "FAILED"
        headline = "All experiments completed, but the diff found problems; see below."

    if "tests" in diff:
        n = len(diff["tests"])
        diff_line = f"{n - len(differ)} of {n} tests match the baseline"
    else:
        diff_line = f"not done: {diff['error']}"

    lines = [
        f"### Regression test results for {head}: {overall}",
        "",
        headline,
        "",
        "| | |",
        "|---|---|",
        f"| Tested | {head}, merged with {BASELINE_BRANCH} as {merge}, on {args.machine} |",
        f"| Baseline | {BASELINE_BRANCH} {baseline_commit} |",
        f"| Experiments | {run_result['status']}: {run_result['detail']} |",
        f"| Diff | {diff_line} |",
    ]
    merge_base = info.get("merge_base")
    if merge_base and baseline_commit != "?" and not merge_base.startswith(baseline_commit):
        lines += ["", f"Note: the merge commit is based on {BASELINE_BRANCH} {merge_base[:7]}, not the"
                      f" baseline commit {baseline_commit}, so differences may come from {BASELINE_BRANCH}."]
    if differ:
        lines += ["", "| Test | Diff result |", "|---|---|"]
        lines += [f"| {t} | {st} |" for t, st in sorted(differ.items())]
    lines += ["", f"Output on {args.machine}: `{output_dir(test_dir) or test_dir}`"]
    if diff.get("log"):
        lines.append(f"Diff log: `{diff['log']}`")
    body = "\n".join(lines)

    detail = f"run {run_result['status']}; diff: {diff_line}"
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would post on PR #{info['pr']}:\n{body}")
        return
    if github.comment(info["pr"], body):
        finish(args, test_dir, overall, detail)


def reuse_baseline(args, regression_dir: Path, pr_root: Path) -> bool:
    """If develop has moved on to a commit whose files are identical to those of a tested PR merge
    commit, and that test passed with output matching the current baseline, the baseline output
    is valid for the new commit too. Then, instead of rebuilding the baseline, name the current
    output after the new commit (develop/<new>/output.<new> -> the current output directory) and
    point output.baseline at that. Return True if this was done (or would be, in a dry run)."""
    state = ub.load_state(regression_dir)
    if not args.dry_run:
        ub.sync_state(regression_dir, state)
    baseline_sha = ub.get_baseline_commit(regression_dir)
    if state.get("candidate") or not baseline_sha:
        return False
    develop_sha = ub.get_remote_head(True)
    new_dir = ub.baseline_output_dir(regression_dir, develop_sha)
    if develop_sha.startswith(baseline_sha) or new_dir.exists() or new_dir.is_symlink():
        return False
    baseline = (regression_dir / ub.BASELINE_LINK).resolve()

    for test_dir in reversed(all_tests(pr_root)):
        result_file, diff_job = test_dir / RESULT_FILE, test_dir / DIFF_JOB_FILE
        if not (result_file.is_file() and diff_job.is_file()):
            continue
        # PASSED means every experiment completed and the diff found no differences
        if (json.loads(result_file.read_text())["status"] != "PASSED"
                or Path(json.loads(diff_job.read_text())["baseline"]).resolve() != baseline):
            continue
        info = read_info(test_dir)
        if same_tree(test_dir / "dtc-vx-workflow", info.get("merge_sha"), develop_sha):
            break
    else:
        return False

    how = (f"{BASELINE_BRANCH} {develop_sha[:7]} has the same files as the merge commit"
           f" {info['merge_sha']} tested for PR #{info['pr']} ({test_dir}), whose output matched"
           f" the baseline {baseline_sha}")
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would reuse the baseline output for {develop_sha[:7]}: {how}")
        return True
    # A relative link (as output.baseline is), so the regression directory can be moved
    new_dir.parent.mkdir(parents=True, exist_ok=True)
    target = Path(os.path.relpath(baseline, new_dir.parent.resolve()))
    new_dir.symlink_to(target, target_is_directory=True)
    ub.set_baseline(regression_dir, state, new_dir, develop_sha, "reused without a rebuild", how,
                    pr=info["pr"], merge_sha=info["merge_sha"], test_dir=str(test_dir))
    logging.log(NOTICE, f"New baseline without a rebuild: {how}. {new_dir} -> {target}")
    return True


def same_tree(clone: Path, merge_sha, develop_sha: str) -> bool:
    """Whether commit develop_sha has exactly the files of merge_sha, compared by git tree hash.
    develop_sha is fetched into the PR test's clone."""
    if not merge_sha or not clone.is_dir():
        return False
    fetch = subprocess.run(["git", "-C", str(clone), "fetch", "--quiet", "origin", BASELINE_BRANCH],
                           capture_output=True, text=True)
    if fetch.returncode != 0:
        logging.info(f"Could not fetch {BASELINE_BRANCH} into {clone}: {fetch.stderr.strip()}")
        return False
    trees = []
    for sha in (merge_sha, develop_sha):
        tree = subprocess.run(["git", "-C", str(clone), "rev-parse", "--verify", "--quiet", f"{sha}^{{tree}}"],
                              capture_output=True, text=True)
        if tree.returncode != 0:
            # e.g. develop moved again between ls-remote and fetch; check again next time
            logging.info(f"Could not find commit {sha} in {clone}")
            return False
        trees.append(tree.stdout.strip())
    logging.info(f"Tree of {merge_sha} ({clone}): {trees[0]}; tree of {develop_sha[:7]}: {trees[1]}")
    return trees[0] == trees[1]


def sync_labels(args, github, pr_root: Path):
    """Set the status labels from the queue on disk: a PR has the pending label if it has a
    queued request, and the running label if it has one in progress. Otherwise, it has the label
    for the outcome of its latest test, if any (see OUTCOME_LABELS); the passed label only while
    that test was of the PR's current head, since a pass says nothing about later commits. Working
    the labels out
    from the queue each time (rather than adding and removing them step by step) puts them right
    again after a failed call or a change by hand. Failures are reported but don't stop anything."""
    wanted, outcome, outcome_head, unknown = {}, {}, {}, set()
    for test_dir in all_tests(pr_root):  # oldest first, so the latest outcome wins
        number = read_info(test_dir)["pr"]
        labels = wanted.setdefault(number, set())
        try:
            state = test_state(test_dir)
            if state == "QUEUED":
                labels.add(PENDING_LABEL)
            elif state in RUNNING_STATES:
                labels.add(RUNNING_LABEL)
            else:
                status = read_result(test_dir)
                if status in OUTCOME_LABELS:
                    outcome[number] = status
                    outcome_head[number] = read_info(test_dir)["head_sha"]
        except Exception as e:
            # a damaged request (reported by process_active_tests): leave this PR's labels alone
            logging.info(f"Not updating the labels of PR #{number}: can't read {test_dir}: {e!r}")
            unknown.add(number)
    for number in unknown:
        wanted.pop(number)
    for number, labels in wanted.items():
        status = outcome.get(number)
        if labels or not OUTCOME_LABELS.get(status):
            continue
        if status == "PASSED":
            try:
                head = github.get(f"/repos/{WORKFLOW_REPO}/pulls/{number}")["head"]["sha"]
            except Exception as e:
                logging.info(f"Not updating the labels of PR #{number}: can't read its head: {e!r}")
                unknown.add(number)
                continue
            if head != outcome_head[number]:
                continue  # commits were pushed after the test that passed
        labels.add(OUTCOME_LABELS[status])
    try:
        # PRs closed while queued or running have their labels removed too
        have = {label: set(labeled_prs(github, label, state="all"))
                for label in STATUS_LABELS}
        for label, numbers in have.items():
            for number in sorted((set(wanted) | numbers) - unknown):
                if label in wanted.get(number, set()) and number not in numbers:
                    github.change("POST", f"/repos/{WORKFLOW_REPO}/issues/{number}/labels",
                                  {"labels": [label]}, what=f"add the {label} label to PR #{number}")
                    logging.info(f"Added the {label} label to PR #{number}")
                elif label not in wanted.get(number, set()) and number in numbers:
                    github.change("DELETE", f"/repos/{WORKFLOW_REPO}/issues/{number}/labels/"
                                            f"{urllib.parse.quote(label, safe='')}",
                                  what=f"remove the {label} label from PR #{number}")
                    logging.info(f"Removed the {label} label from PR #{number}")
    except Exception as e:
        logging.log(NOTICE, f"ERROR: Could not update the {', '.join(STATUS_LABELS)} labels: {e}\n"
                            f"They will be set again on the next call.")


def remove_superseded(args, pr_root: Path):
    """Remove the requests of a PR that were made stale by a test of a newer commit of the PR:
    once a test of a newer head has finished and been reported, the older heads' requests (each
    a clone, conda and output, several GB) are of no more use. Only finished requests are removed,
    and earlier tests of the newest tested commit itself are kept."""
    all_requests = all_tests(pr_root)  # oldest first
    for pr_dir in sorted({d.parent for d in all_requests}):
        try:
            remove_superseded_pr(args, [d for d in all_requests if d.parent == pr_dir])
        except Exception as e:
            # a damaged request (reported by process_active_tests): leave this PR alone
            logging.info(f"Not removing superseded requests in {pr_dir}: {e!r}")


def remove_superseded_pr(args, requests: list):
    """remove_superseded for the requests of one PR, oldest first."""
    tested = [d for d in requests if test_state(d) == "DONE" and read_result(d) in ("PASSED", "DIFFERS", "FAILED")]
    if not tested:
        return
    newest = tested[-1]
    head = read_info(newest)["head_sha"]
    stale = [d for d in requests[:requests.index(newest)]
             if test_state(d) == "DONE" and read_info(d)["head_sha"] != head]
    for test_dir in stale:
        what = (f"PR #{read_info(test_dir)['pr']} test {test_dir.name} ({read_result(test_dir)}),"
                f" superseded by the test of {head[:7]} ({newest.name})")
        if args.dry_run:
            logging.log(NOTICE, f"DRY RUN: would remove {what}: {test_dir}")
            continue
        errors = remove_tree(test_dir)
        if errors:
            logging.log(NOTICE, f"ERROR: Could not completely remove {what}: {test_dir}:"
                                f" {'; '.join(errors[:5])}")
        else:
            logging.log(NOTICE, f"Removed {what}: {test_dir}")


def read_result(test_dir: Path):
    return json.loads((test_dir / RESULT_FILE).read_text()).get("status")


def remove_tree(path: Path) -> list:
    """Remove a directory tree, making read-only directories (e.g. in a conda installation)
    writable first. Return the errors, if any."""
    errors = []

    def retry_writable(function, failed_path, _):
        try:
            os.chmod(os.path.dirname(failed_path), 0o700)
            function(failed_path)
        except OSError as e:
            errors.append(f"{failed_path}: {e}")

    # Only ever a request directory in the queue
    if not (path / INFO_FILE).is_file() or path.is_symlink():
        return [f"{path} is not a test request directory"]
    shutil.rmtree(path, onerror=retry_writable)
    return errors


def cancel(args, test_dir: Path) -> int:
    if not (test_dir / INFO_FILE).is_file():
        print(f"ERROR: Not a test request: {test_dir}")
        return 1
    state = test_state(test_dir)
    if state != "QUEUED":
        print(f"ERROR: {test_dir} is {state}, not queued. To stop a test that has been launched,"
              " kill its run_we2e_tests.py process and cancel its Slurm jobs; then remove the"
              " directory or write a result.json to mark it done.")
        return 1
    finish(args, test_dir, "CANCELLED", "cancelled by hand")
    return 0


def rediff(args, test_dir: Path) -> int:
    if not (test_dir / INFO_FILE).is_file():
        print(f"ERROR: Not a test request: {test_dir}")
        return 1
    state = test_state(test_dir)
    if state not in ("REPORTING", "DONE") or not (test_dir / RUN_RESULT_FILE).is_file():
        print(f"ERROR: {test_dir} is {state}; only a request whose test run and diff have ended"
              " can be diffed again")
        return 1
    run_status = json.loads((test_dir / RUN_RESULT_FILE).read_text())["status"]
    if run_status not in DIFFED_STATUSES:
        print(f"ERROR: The test run of {test_dir} ended {run_status}; its output isn't diffed")
        return 1
    files = [test_dir / f for f in (DIFF_EXIT_FILE, DIFF_JOB_FILE, "diff_job.sh", "diff_job.out", RESULT_FILE)]
    files += list(test_dir.glob("diff_WE2E_*.txt"))
    files = [f for f in files if f.exists()]
    previous = test_dir / f"previous_diff_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    if args.dry_run:
        print(f"DRY RUN: would move {', '.join(f.name for f in files)} into {previous}")
        return 0
    previous.mkdir()
    for f in files:
        f.rename(previous / f.name)
    logging.log(NOTICE, f"Moved the previous diff of {test_dir} into {previous}; the next call"
                        " submits a new diff job")
    return 0


def list_closed(github, pr_root: Path):
    for pr_dir in sorted(pr_root.glob("pr_*")):
        requests = test_dirs(pr_dir)
        if not requests:
            continue
        number = pr_dir.name[len("pr_"):]
        pr = github.get(f"/repos/{WORKFLOW_REPO}/pulls/{number}")
        if pr["state"] == "open":
            continue
        print(f"PR #{number} ({'merged' if pr.get('merged_at') else 'closed'}): {pr_dir}")
        for test_dir in sorted(requests):
            print(f"  {test_dir.name}: {test_state(test_dir)}")


def launch_next_test(args, github, pr_root: Path):
    queued = [d for d in all_tests(pr_root) if test_state(d) == "QUEUED"]
    if not queued:
        logging.info("No PR tests queued")
        return

    for test_dir in queued:
        info = read_info(test_dir)
        number, head = info["pr"], info["head_sha"]
        pr = github.get(f"/repos/{WORKFLOW_REPO}/pulls/{number}")

        if pr["state"] != "open":
            finish(args, test_dir, "SKIPPED", "the PR was closed before the tests started")
            continue
        if pr["head"]["sha"] != head:
            detail = (f"the PR was updated (now {pr['head']['sha'][:7]}) after {head[:7]} was"
                      " labeled and before the tests started")
            finish(args, test_dir, "SKIPPED", detail)
            github.comment(number, f"Regression tests of {head[:7]} were not run: {detail}."
                                   f" Re-apply the `{RUN_LABEL}` label to test the new commits.")
            continue
        if pr["base"]["ref"] != BASELINE_BRANCH:
            detail = (f"the PR is into {pr['base']['ref']}, but the baseline is the top of"
                      f" {BASELINE_BRANCH}")
            finish(args, test_dir, "SKIPPED", detail)
            github.comment(number, f"Regression tests of {head[:7]} were not run: {detail}.")
            continue
        if pr["mergeable"] is None:
            # GitHub computes the merge commit in the background after a PR or its base changes
            # (this request starts it); move on rather than hold up the queue
            logging.info(f"GitHub has not yet computed the merge commit of PR #{number}; will try again")
            continue
        if pr["mergeable"] is False:
            detail = f"{head[:7]} has merge conflicts with {BASELINE_BRANCH}"
            finish(args, test_dir, "LAUNCH_FAILED", detail)
            github.comment(number, f"Regression tests of {head[:7]} were not run: {detail}."
                                   f" Resolve them and re-apply the `{RUN_LABEL}` label.")
            continue

        if launch(args, github, test_dir, info):
            return


def launch(args, github, test_dir: Path, info: dict) -> bool:
    """Launch the tests of one queued request. Return True if they were launched."""
    number, head = info["pr"], info["head_sha"]
    cmd = [sys.executable, str(Path(__file__).resolve().parent / "run_regression.py"),
           "--pr", str(number), "--expect_head", head, "--work_dir", str(test_dir),
           "--account", str(args.account), "--machine", str(args.machine),
           "--regression_dir", str(args.regression_dir), "--procs", str(args.procs),
           "--clone_https"]
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would launch: {' '.join(cmd)}")
        return True

    # Without --conda_loc, run_regression.py builds a new conda in the fresh clone, so changes
    # to the conda environment are always tested
    logging.info(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    (test_dir / LAUNCH_LOG).write_text(result.stdout + result.stderr)

    if result.returncode != 0 or not output_dir(test_dir):
        detail = f"run_regression.py failed (exit {result.returncode}); see {test_dir / LAUNCH_LOG}"
        finish(args, test_dir, "LAUNCH_FAILED", detail)
        github.comment(number, f"Regression tests of {head[:7]} could not be started on"
                               f" {args.machine}. The maintainers have been notified.")
        return False

    info["launched"] = now()
    info["merge_sha"] = output_dir(test_dir).name[len("output."):]
    # The first parent of the merge commit is the commit of develop the PR was merged with,
    # which should be the baseline
    parent = subprocess.run(["git", "-C", str(test_dir / "dtc-vx-workflow"), "rev-parse", "HEAD^1"],
                            capture_output=True, text=True)
    info["merge_base"] = parent.stdout.strip() if parent.returncode == 0 else None
    info["baseline_commit"] = ub.get_baseline_commit(Path(args.regression_dir))
    write_json(test_dir / INFO_FILE, info)
    logging.log(NOTICE, f"Launched regression tests of PR #{number} {head[:7]}"
                        f" (merge commit {info['merge_sha']}): {output_dir(test_dir)}")
    return True


def finish(args, test_dir: Path, status: str, detail: str):
    """Record the final state of a test request."""
    info = read_info(test_dir)
    message = f"PR #{info['pr']} test {test_dir.name}: {status}: {detail}"
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would record {message}")
        return
    write_json(test_dir / RESULT_FILE, {"status": status, "detail": detail, "finished": now()})
    logging.log(NOTICE, message)


# --- the queue on disk ---

# Damaged requests already reported by this run of the script. all_tests() is called several
# times per run; without this, cron would mail the same error several times an hour.
_reported_unreadable = set()


def all_tests(pr_root: Path) -> list:
    """All test requests that can be read, oldest first. One that can't be read (e.g. a damaged
    pr_info.json) is reported, on every call until it is fixed or removed, and left out, so it
    doesn't stop the others."""
    tests = []
    for test_dir in (d for pr_dir in pr_root.glob("pr_*") for d in test_dirs(pr_dir)):
        try:
            info = read_info(test_dir)
            tests.append(((info["queued"], info["pr"], test_dir.name), test_dir))
        except Exception as e:
            if test_dir not in _reported_unreadable:
                _reported_unreadable.add(test_dir)
                logging.log(NOTICE, f"ERROR: Can't read the test request in {test_dir}, so it is"
                                    f" ignored: {e!r}. Fix or remove it.")
    return [test_dir for _, test_dir in sorted(tests)]


def test_dirs(pr_dir: Path) -> list:
    if not pr_dir.is_dir():
        return []
    return [d for d in pr_dir.iterdir() if (d / INFO_FILE).is_file()]


def new_test_dir(pr_dir: Path, head: str) -> Path:
    name = head[:7]
    n = 1
    while (pr_dir / name).exists():
        n += 1
        name = f"{head[:7]}_{n}"
    return pr_dir / name


def test_state(test_dir: Path) -> str:
    """QUEUED: waiting to be launched
    LAUNCHED: the test run is in progress
    DIFF_PENDING: the run has ended, and the diff job is still to be submitted
    DIFFING: the diff job has been submitted
    REPORTING: the run (and diff) have ended, and the results are still to be posted
    DONE: finished and reported, skipped, cancelled, or failed to launch"""
    if (test_dir / RESULT_FILE).is_file():
        return "DONE"
    if (test_dir / RUN_RESULT_FILE).is_file():
        if (test_dir / DIFF_EXIT_FILE).is_file():
            return "REPORTING"
        if (test_dir / DIFF_JOB_FILE).is_file():
            return "DIFFING"
        # A run that stalled or timed out may still be writing output, so it isn't diffed
        if json.loads((test_dir / RUN_RESULT_FILE).read_text())["status"] in DIFFED_STATUSES:
            return "DIFF_PENDING"
        return "REPORTING"
    if output_dir(test_dir):
        return "LAUNCHED"
    return "QUEUED"


def output_dir(test_dir: Path):
    outputs = sorted(test_dir.glob("output.*"))
    return outputs[0] if outputs else None


def read_info(test_dir: Path) -> dict:
    return json.loads((test_dir / INFO_FILE).read_text())


def write_json(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
