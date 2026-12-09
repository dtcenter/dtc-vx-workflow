#!/usr/bin/env python3
"""
Automated regression testing: keep the baseline current and test pull requests labeled run_RT.

Meant to be run regularly from cron, in place of update_baseline.py (it does that job too).
Each call does the following and exits:

  1. Queue every open pull request that has the run_RT label: record a test request for the
     PR's current head commit, remove the label and comment on the PR. A maintainer re-applies
     the label to test the PR again.
  2. If a test run (of a PR or of the baseline) is in progress, check on it and stop. Only one
     run is in progress at a time, so the batch queue is never flooded.
  3. Make sure the baseline is current, as update_baseline.py does. If it isn't, that run
     comes before any PR test.
  4. Launch the oldest queued PR test.

The queue is kept on disk under {regression_dir}/autoRT, one directory per PR and one
subdirectory per test request, named after the head commit that was labeled:

  autoRT/pr_12/abc1234/
      pr_info.json       PR number, head commit, title, when queued and launched
      launch.log         output of run_regression.py
      dtc-vx-workflow/   a fresh clone of the PR's merge commit, with its own fresh conda
      output.def5678/    test output, named after the merge commit
      result.json        written when the test is finished, skipped or fails to launch

A request with no output directory and no result.json is queued; one with an output directory
and no result.json is running. If the same commit is labeled again after it was tested, the
next request is named abc1234_2, and so on.

A queued request is only launched if the PR's head is still the commit that was labeled: a
push after the label was applied needs a maintainer to look at the PR and label it again. This
matters because anyone who can push to the PR's branch can change the code that runs under
this account.

GitHub access needs a token with write access to the repository's pull requests (to remove the
label and comment), from the GITHUB_TOKEN environment variable or --token_file. With --dry_run,
no token is needed and nothing is changed, on GitHub or on disk.
"""

import argparse
import json
import logging
import os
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
DEFAULT_LABEL = "run_RT"
DEFAULT_TOKEN_FILE = "~/.config/dtc-vx-workflow/github_token"
# directory in the regression directory for the PR test queue (it can also hold the clone that
# cron runs this script from, as long as that is not named pr_*)
PR_ROOT = "autoRT"
INFO_FILE = "pr_info.json"
RESULT_FILE = "result.json"
LAUNCH_LOG = "launch.log"
# warn this many days before the GitHub token expires
TOKEN_WARNING_DAYS = 14


def main():
    args = read_args()
    regression_dir = Path(args.regression_dir)
    if not regression_dir.is_dir():
        print(f"ERROR: Regression directory does not exist: {regression_dir}")
        return 1

    ub.setup_logging(regression_dir, "auto_rt.log")
    lock = ub.acquire_lock(regression_dir)
    if not lock:
        logging.info("Another instance holds the lock; exiting")
        return 0

    try:
        github = GitHub(args, args.dry_run)
        run(args, github, regression_dir)
        return 0
    except Exception:
        logging.exception("Unexpected error")
        return 1


def run(args, github, regression_dir: Path):
    pr_root = regression_dir / PR_ROOT

    # 1. Queue newly labeled PRs first, whatever else is going on, so the label is acknowledged.
    # A GitHub token problem puts PR testing on hold, but the rest carries on.
    github_ok = poll_github(args, github, regression_dir, pr_root)

    # 2. One test run at a time
    if check_running_test(args, github, pr_root):
        return

    # 3. The baseline must be current before PRs are compared to it. This also covers a
    # baseline run that is in progress.
    baseline_args = argparse.Namespace(**vars(args), promote=None, retry=False, conda_loc=None,
                                       clone_https=True)
    if ub.run(baseline_args, regression_dir) != ub.EXIT_CURRENT:
        logging.info("Baseline is not current; not launching PR tests")
        return

    # 4. Launch the next PR test
    if not github_ok:
        logging.info("No GitHub access; not launching PR tests")
        return
    launch_next_test(args, github, pr_root)


def poll_github(args, github, regression_dir: Path, pr_root: Path) -> bool:
    """Queue the PRs labeled for testing. Return False if there is a problem with the GitHub
    token, which is reported (and so mailed by cron) on every call until it is fixed."""
    try:
        numbers = labeled_prs(github, args.label)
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
                    f" requests labeled {DEFAULT_LABEL}, one run at a time.")
    parser.add_argument("--account", help="Account to run jobs (required unless --dry_run)")
    parser.add_argument("--machine", help="Machine to run jobs (required unless --dry_run)")
    parser.add_argument("--regression_dir", default=DEFAULT_REGRESSION_DIR,
                        help=f"Directory to run regression tests (default: {DEFAULT_REGRESSION_DIR})")
    parser.add_argument("-p", "--procs", type=int, default=1,
                        help="Passed to run_regression.py --procs (default: 1)")
    parser.add_argument("--label", default=DEFAULT_LABEL,
                        help=f"Label that requests a test of a PR (default: {DEFAULT_LABEL})")
    parser.add_argument("--token_file", default=DEFAULT_TOKEN_FILE,
                        help="File holding the GitHub token, readable only by you; used when the"
                             f" GITHUB_TOKEN environment variable is not set (default: {DEFAULT_TOKEN_FILE})")
    parser.add_argument("--stall_hours", type=float, default=4.0,
                        help="Give up on a run whose log and monitor files have not changed for this"
                             " many hours (default: 4)")
    parser.add_argument("--timeout_hours", type=float, default=24.0,
                        help="Give up on a run that has not finished this many hours after it was"
                             " launched (default: 24)")
    parser.add_argument("--dry_run", action="store_true",
                        help="Report what would be done without changing anything on GitHub or on disk")
    args = parser.parse_args()

    if not args.dry_run and not (args.account and args.machine):
        parser.error("--account and --machine are required unless --dry_run is given")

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
    if args.dry_run:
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

    def comment(self, number, body):
        """Comment on a PR. A comment is only for information, so failing to post one is
        reported but does not stop anything."""
        try:
            self.change("POST", f"/repos/{WORKFLOW_REPO}/issues/{number}/comments", {"body": body},
                        what=f"comment on PR #{number}: {body}")
        except Exception as e:
            logging.log(NOTICE, f"ERROR: Could not comment on PR #{number}: {e}\nThe comment was: {body}")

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


def labeled_prs(github, label) -> list:
    query = urllib.parse.urlencode({"labels": label, "state": "open", "per_page": 100})
    issues = github.get(f"/repos/{WORKFLOW_REPO}/issues?{query}")
    # The issues API lists PRs too; only PRs are wanted
    numbers = sorted(issue["number"] for issue in issues if "pull_request" in issue)
    logging.info(f"Open PRs labeled {label}: {numbers or 'none'}")
    return numbers


def enqueue(args, github, pr_root: Path, number: int):
    pr = github.get(f"/repos/{WORKFLOW_REPO}/pulls/{number}")
    head = pr["head"]["sha"]

    # Remove the label before queueing, and queue only if that worked: a label that stays on
    # would queue the PR again on every call
    label = urllib.parse.quote(args.label, safe="")
    github.change("DELETE", f"/repos/{WORKFLOW_REPO}/issues/{number}/labels/{label}",
                  what=f"remove the {args.label} label from PR #{number}")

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

    ahead = len([d for d in all_tests(pr_root) if test_state(d) in ("QUEUED", "LAUNCHED")]) - 1
    github.comment(number,
        f"Regression tests of {head[:7]} are queued on {args.machine} ({max(ahead, 0)} test run(s)"
        " ahead of this one). Pushing new commits before the tests start cancels this request;"
        f" re-apply the `{args.label}` label to test the new commits.")


def check_running_test(args, github, pr_root: Path) -> bool:
    """Check on any PR test that has been launched and not finished. Return True if one is
    still running."""
    running = False
    for test_dir in all_tests(pr_root):
        if test_state(test_dir) != "LAUNCHED":
            continue
        info = read_info(test_dir)
        status, detail = ub.evaluate_run(output_dir(test_dir), info["launched"],
                                         args.stall_hours, args.timeout_hours)
        logging.info(f"PR #{info['pr']} test {test_dir.name}: {status} {detail}")
        if status == "RUNNING":
            running = True
        else:
            finish(args, test_dir, status, detail)
    return running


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
                                   f" Re-apply the `{args.label}` label to test the new commits.")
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
                                   f" Resolve them and re-apply the `{args.label}` label.")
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
    write_json(test_dir / INFO_FILE, info)
    logging.log(NOTICE, f"Launched regression tests of PR #{number} {head[:7]}"
                        f" (merge commit {info['merge_sha']}): {output_dir(test_dir)}")
    github.comment(number, f"Regression tests of {head[:7]} (merged with {BASELINE_BRANCH} as"
                           f" {info['merge_sha']}) started on {args.machine}.")
    return True


def finish(args, test_dir: Path, status: str, detail: str):
    """Record the final state of a test request. Reporting the results of a test that ran is
    not done yet: it comes in the next stage."""
    info = read_info(test_dir)
    message = f"PR #{info['pr']} test {test_dir.name}: {status}: {detail}"
    if args.dry_run:
        logging.log(NOTICE, f"DRY RUN: would record {message}")
        return
    write_json(test_dir / RESULT_FILE, {"status": status, "detail": detail, "finished": now()})
    logging.log(NOTICE, message)


# --- the queue on disk ---

def all_tests(pr_root: Path) -> list:
    """All test requests, oldest first."""
    tests = [d for pr_dir in pr_root.glob("pr_*") for d in test_dirs(pr_dir)]
    return sorted(tests, key=lambda d: (read_info(d)["queued"], read_info(d)["pr"], d.name))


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
    if (test_dir / RESULT_FILE).is_file():
        return "DONE"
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
