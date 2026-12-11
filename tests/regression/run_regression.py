#!/usr/bin/env python3

import argparse
import json
import socket
import subprocess
import sys
import shlex
from pathlib import Path

from regression_common import WORKFLOW_REPO, DEFAULT_REGRESSION_DIR, EXIT_STATUS_FILE, LAUNCH_INFO_FILE

def main():

    args = read_args()

    print(f"Regression directory: {args.regression_dir}")

    if args.work_dir:
        branch_or_pr_dir = Path(args.work_dir)
    else:
        branch_or_pr_dir = Path(args.regression_dir) / (f"pr_{args.pr}" if args.pr else args.branch)
    workflow_repo_dir = Path(branch_or_pr_dir) / WORKFLOW_REPO.split('/')[-1]

    setup_repo_dir(args, workflow_repo_dir)

    if args.conda_loc:
        write_conda_loc(args.conda_loc, workflow_repo_dir)

    # create directory for test output
    # get explicit commit if specified, otherwise get latest commit
    if args.commit:
        commit = args.commit
    else:
        commit = run_command(f"git -C {workflow_repo_dir} rev-parse HEAD")[:7]

    output_path = Path(branch_or_pr_dir) / f"output.{commit}"

    # Error/exit if branch/commit directory already exists
    if output_path.is_dir():
        print(f"WARNING: Test dir already exists: {output_path}")
        print("         Remove it to run")
    else:

        # Create test directory
        print(f"Creating directory: {output_path}")
        output_path.mkdir(parents=True, exist_ok=True)

        launch_tests(args, workflow_repo_dir, output_path)

def read_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run regression tests")
    parser.add_argument("--branch", help="Branch to run tests for.")
    parser.add_argument("--pr", help="Pull request to run tests for")
    parser.add_argument("--commit", help="Specific commit to run tests for")
    parser.add_argument("--account", required=True, help="Account to run jobs")
    parser.add_argument("--machine", required=True, help="Machine to run jobs")
    parser.add_argument("--regression_dir", default=DEFAULT_REGRESSION_DIR,
                        help=f"Directory to run regression tests (default: {DEFAULT_REGRESSION_DIR})")
    parser.add_argument("--work_dir",
                        help="Directory for the clone and the test output (default:"
                             " {regression_dir}/{branch} or {regression_dir}/pr_{pr})")
    parser.add_argument("--expect_head",
                        help="With --pr: stop without running the tests unless the head commit of"
                             " the PR starts with this SHA")
    parser.add_argument("--clone_https", action="store_true",
                        help="Clone and fetch via https instead of ssh (also switches an existing clone to https)")
    parser.add_argument("-t", "--tests", type=str, nargs="*",default=["all"],
                        help="Defines tests to run (default: all)."
                             " Matches format expected by run_we2e_tests.py script.")
    parser.add_argument("-p", "--procs", type=int, default=1,
                        help="Number of parallel processes run_we2e_tests.py uses to update the"
                             " experiments (calls to rocotorun) (default: 1)."
                             " Passed to the --procs argument of run_we2e_tests.py.")
    parser.add_argument("--conda_loc",
                        help="Path to an existing conda installation (a directory containing"
                             " etc/profile.d/conda.sh) for the tests to use, instead of"
                             " setup_conda.sh building a new one in the cloned repository."
                             " It is written to the conda_loc file in the cloned repository."
                             " If that installation already has the vx_workflow environment,"
                             " the environment is used as is, not updated from the"
                             " environment.yml of the branch being tested.")
    args = parser.parse_args()

    if args.procs < 1:
        print("ERROR: --procs must be at least 1")
        sys.exit(1)

    if args.conda_loc:
        args.conda_loc = Path(args.conda_loc).resolve()
        if not (args.conda_loc / "etc" / "profile.d" / "conda.sh").is_file():
            print(f"ERROR: Not a conda installation (no etc/profile.d/conda.sh): {args.conda_loc}")
            sys.exit(1)

    # error if pr is requested and a branch or commit is also requested

    if args.pr and (args.branch or args.commit):
        print("ERROR: Cannot specify --branch or --commit with --pr")
        sys.exit(1)

    if args.expect_head and not args.pr:
        print("ERROR: --expect_head requires --pr")
        sys.exit(1)

    return args

def run_command(command):
    """Run a command and return its output."""
    try:
        print("Running command:", command, flush=True)
        result = subprocess.run(shlex.split(command), capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        print(f"Error running command {command}: {e.stderr}")
        sys.exit(1)

def setup_repo_dir(args: argparse.Namespace, workflow_repo_dir: Path):
    if not workflow_repo_dir.exists():
        # Clone workflow repo
        repo_loc = f"https://github.com/{WORKFLOW_REPO}" if args.clone_https else f"git@github.com:{WORKFLOW_REPO}"
        run_command(f"git clone {repo_loc} {workflow_repo_dir}")
    else:
        # an existing clone may have been made via ssh, which is not available from cron
        if args.clone_https:
            run_command(f"git -C {workflow_repo_dir} remote set-url origin https://github.com/{WORKFLOW_REPO}")
        # get the latest changes if the repo has already been cloned
        run_command(f"git -C {workflow_repo_dir} fetch origin")

    # check out the branch or PR merge commit
    if args.pr:
        merge_commit_id = f"refs/pull/{args.pr}/merge"
        run_command(f"git -C {workflow_repo_dir} fetch origin {merge_commit_id}")
        run_command(f"git -C {workflow_repo_dir} checkout FETCH_HEAD")
        # the second parent of the merge commit is the head of the PR
        if args.expect_head:
            head = run_command(f"git -C {workflow_repo_dir} rev-parse HEAD^2")
            if not head.startswith(args.expect_head):
                print(f"ERROR: Head of PR {args.pr} is {head}, not the expected {args.expect_head}")
                sys.exit(1)
    elif args.branch:
        run_command(f"git -C {workflow_repo_dir} checkout {args.branch}")

    # check out specific commit if specified
    if args.commit:
        run_command(f"git -C {workflow_repo_dir} checkout {args.commit}")
    # otherwise pull the latest changes if requesting a branch
    elif args.branch:
        run_command(f"git -C {workflow_repo_dir} pull origin {args.branch}")

def write_conda_loc(conda_loc: Path, workflow_repo_dir: Path):
    """Write the conda_loc file in the cloned repository so that setup_conda.sh uses the
    conda installation at conda_loc instead of building a new one."""
    conda_loc_file = workflow_repo_dir / "conda_loc"
    print(f"Writing {conda_loc_file} to use conda installation: {conda_loc}")
    conda_loc_file.write_text(f"{conda_loc}\n")

def launch_tests(args: argparse.Namespace, workflow_repo_dir: Path, output_path: Path):
    pretty_list = "\n".join(str(x) for x in args.tests)
    print(f"Running WE2E tests in {Path(output_path.parent.name) / output_path.name}\n{pretty_list}")

    # Determine paths relative to the workflow repo directory

    test_script = workflow_repo_dir / "tests" / "WE2E" / "run_we2e_tests.py"

    # Commands to set up conda and run the tests

    cmd = (
        f"source {workflow_repo_dir}/setup_conda.sh --non-interactive &&"
        f" {test_script} --account {args.account} --machine {args.machine}"
        f" --tests {' '.join(args.tests)} --expt_basedir {output_path}"
        f" --procs {args.procs}"
    )
    # When the command ends, for whatever reason, write its exit status, so that a run that
    # ended without finishing (e.g. the conda build or the test setup failed) is noticed at once
    # instead of only when its files go stale. A subshell, so that nothing in it (e.g. an exit in
    # setup_conda.sh) can skip writing the status.
    status_file = shlex.quote(str(output_path / EXIT_STATUS_FILE))
    cmd = f"( {cmd} ); echo $? > {status_file}.tmp && mv {status_file}.tmp {status_file}"
    nohup_log = output_path / "nohup.out"

    print(f"RUNNING: {cmd}")
    print(f"CWD: {output_path}")
    print("Launching in background with nohup")
    print(f"Follow {nohup_log} for output", flush=True)

    try:
        # run setup_conda.sh and end-to-end test script

        # Redirect output to nohup.out explicitly: nohup only does so when output is a terminal,
        # so from cron (or a caller capturing output) the tests would otherwise write to the
        # caller's pipe, and the caller would wait for them to finish. A new session detaches
        # the tests from the caller entirely.
        with open(nohup_log, "w") as log:
            process = subprocess.Popen(["nohup", "bash", "-c", cmd], cwd=output_path,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        # In a new session, the process leads its own process group, which every process it
        # starts joins: record it, so that a run that hangs can be stopped as a whole
        (output_path / LAUNCH_INFO_FILE).write_text(json.dumps(
            {"pgid": process.pid, "host": socket.gethostname()}) + "\n")

    except Exception as e:
        print(f"Failed to launch test command: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
