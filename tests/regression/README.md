# Regression Testing

## Initializing the Test Environment

1. Create regression directory

Determine a directory to store the test output, e.g. `/scratch3/BMC/dtc/dtc-vx-workflow_testing`.
This directory will be used to store the output of the end-to-end test runs
and the METplus code that contains the diff utility script.

Create the directory if it does not already exist.

```
regression_dir=/scratch3/BMC/dtc/dtc-vx-workflow_testing
mkdir -p ${regression_dir}
```

To enable other users to run the tests in this directory,
ensure that the **{regression_dir}** directory has group read/write permissions.

```
chmod g+w ${regression_dir}
```

2. Get METplus

Navigate to the test directory and clone the METplus repository,
using the develop branch.

```
regression_dir=/scratch3/BMC/dtc/dtc-vx-workflow_testing
cd ${regression_dir}
git clone git@github.com:dtcenter/METplus --branch develop
```

3. Create the Baseline Output

Run the regression test script on the develop branch of `dtc-vx-workflow`
to establish a baseline output dataset to compare to the output from other
branches and/or pull requests.
Follow the instructions under the **Generating/Updating the Baseline Output** section.

## Running the Tests

Tests can be run for a branch, pull request, or a specific commit.
The `run_regression.py` script will submit a workflow for each end-to-end test case.
In the **{regression_dir}** directory,
a directory will be created named after the branch or pull request. 
In that directory, the **dtc-vx-workflow** repository will be cloned using
the branch or merge commit of the pull request. The end-to-end test script
will be run from the **dtc-vx-workflow** directory.
The output will be written to a directory named **output.XXXXXXX** where
*XXXXXXX* is the latest commit has of the branch or pull request.
Subsequent runs will pull the latest changes from the branch or pull request
and rerun the tests, writing to a new **output.XXXXXXX** directory.

```text
{regression_dir}/
├── develop/
│   ├── dtc-vx-workflow/
│   ├── output.abcdef1/
│   └── output.2345678/
├── pr_10/
│   ├── dtc-vx-workflow/
│   ├── output.9abcdef/
│   └── output.1234567/
└── feature/add_HAFS_vx/
    ├── dtc-vx-workflow/
    └── output.b252ab7/
```

The script starts the end-to-end test script using nohup.
The full path to the nohup.out is printed to the screen.
Run `tail -f` on it to see the progress of the tests.

### Generating/Updating the Baseline Output

The baseline is the output of the regression tests for the latest commit on the develop branch.
The **output.baseline** symbolic link in the regression directory points at it, e.g. `output.baseline -> develop/58b25e7/output.58b25e7`.
The baseline is current when that commit is the top of develop.

The `update_baseline.py` script keeps the baseline current. Each call does one step and exits:

1. Asks GitHub for the commit at the top of develop.
2. If **output.baseline** already points at the output for that commit, does nothing.
3. If there is no test run of that commit yet, launches one with `run_regression.py`. Each commit gets its own work directory, **{regression_dir}/develop/XXXXXXX/**, with a fresh clone (**dtc-vx-workflow/**) and output (**output.XXXXXXX/**). The fresh clone builds its own conda, so a change to a conda environment on develop is picked up by the next baseline, as it is by PR tests; with one shared clone, the existing environment would be used as is. (Baselines made before this layout are in **develop/output.XXXXXXX**; they still work.)
4. If a run is in progress, checks whether it has finished. When it has, and every experiment is COMPLETE, it points **output.baseline** at the new output. If any experiment failed, the test command exited without finishing (it writes its exit status to **exit_status** in the output directory, so e.g. a failed conda build is noticed on the next call), or the run stalled (no updates to its log or WE2E status file, `WE2E_status_*.yaml`, or `WE2E_tests_*.yaml` from before PR #76, for `--stall_hours`) or timed out (`--timeout_hours` after launch), the old baseline is kept and the failure is recorded, so the same commit is not run again on the next call.

If develop moves while a run is in progress, the run is followed to the end (and promoted if it passes) before the new top of develop is run.

The exit status says whether the baseline is current, so that a script that tests pull requests can wait for it:
**0** the baseline is current, **1** error, **2** the baseline is not current (a run is in progress or failed).

Everything is logged to **{regression_dir}/logs/update_baseline.log**, and two files in the regression directory keep track of the baseline:

- **baseline_state.json** is the current state: the baseline (its commit, output directory, when and how it became the baseline), the run in progress (if any) with the result of its last check, and the commits whose runs failed and won't be run again without `--retry`.
- **baseline_history.jsonl** is the full history, one JSON object per line, and is only ever appended to. Each line has a `time`, an `event` and the `commit` it concerns, plus details:

| Event | When |
|-------|------|
| `launched` | a baseline run was launched (or an existing run of the commit was found and followed) |
| `run_failed` | a baseline run failed, stalled or timed out (`status`, `detail`); the old baseline is kept |
| `new_baseline` | **output.baseline** was changed: `how` is `tests passed`, `promoted by hand` or `reused without a rebuild` (with the `pr` and `merge_sha` whose test showed the output is unchanged); `previous` is the commit it replaced |
| `retry` | a failed commit was run again with `--retry` (`failed_output_dir` is where the failed run was moved) |
| `baseline_found` / `baseline_missing` | **output.baseline** didn't match the state file, because it was changed by hand (or before these files were kept); the state file was corrected |

Every change of baseline goes through one function that updates the link, the state file and the history together, and every call first checks the state file against the link, so the two can't drift apart unnoticed. To see the history, e.g.: `tail -n 20 baseline_history.jsonl`, or `jq -c 'select(.event == "new_baseline")' baseline_history.jsonl`.

Only events (a run launched, a new baseline, a failure) are printed, so when run from cron, mail is only sent when something happens.

#### Disk space

On machines with `saccount_params` (e.g. Ursa), every call checks the disk quota of the project directory holding the regression directory, and warns (and so cron mails) on every call while less than 500 GB is free (about enough for a few more test runs; `DEFAULT_MIN_FREE_GB` in `update_baseline.py`), or more than 90% of the file quota is used. See **Removing old runs** below for what can go.

#### Running from cron

Run the script from a clone of `dtc-vx-workflow` that is used only for this purpose, not from one of the clones in the regression directory, so that the commits being tested don't change the script that tests them.
For example, to check every hour:

```
MAILTO=<your email>
0 * * * * bash -lc '/path/to/dtc-vx-workflow/tests/regression/update_baseline.py --account dtc --machine ursa --regression_dir /scratch3/BMC/dtc/dtc-vx-workflow_testing --procs 8 --clone_https'
```

`bash -lc` gives the job a login environment (cron's own is nearly empty), and `--clone_https` is needed because cron has no ssh agent.
Add `--conda_loc` to use an existing conda installation (see **Using an Existing Conda Installation** below).

To also test pull requests automatically, run `auto_rt.py` from cron instead (see **Automated Pull Request Testing** below): it keeps the baseline current too. Don't run both from cron.

#### Running by hand

The same command can be run by hand at any time; add `--dry_run` to see what it would do without launching or promoting anything.

If a baseline run fails because of a known problem, accept it anyway with:

```
./tests/regression/update_baseline.py --regression_dir ${regression_dir} --promote ${regression_dir}/develop/XXXXXXX/output.XXXXXXX
```

`--promote` is also the way to set up the first baseline on a new machine from an existing run.
To run a failed commit again, add `--retry`: the failed run's work directory is moved to **develop/XXXXXXX.failed_<time>** (and kept), and a new run is launched with a fresh clone. To accept a run that you fixed by hand (e.g. by rerunning a failed experiment), use `--promote` instead.

### Running on a Branch

```
branch=develop
account=dtc

machine=ursa
regression_dir=/scratch3/BMC/dtc/dtc-vx-workflow_testing

cd dtc-vx-workflow
python3 ./tests/regression/run_regression.py \
  --branch ${branch} \
  --account ${account} \
  --machine ${machine} \
  --regression_dir ${regression_dir}
```

### Running on a Pull Request

The instructions for running on a pull request are nearly the same as for running on a branch.
The only difference is that the pull request number is specified using the `--pr` argument instead
of specifying the branch name using the `--branch` argument.

```
pr_number=10
account=dtc

machine=ursa
regression_dir=/scratch3/BMC/dtc/dtc-vx-workflow_testing

cd dtc-vx-workflow
python3 ./tests/regression/run_regression.py \
  --pr ${pr_number} \
  --account ${account} \
  --machine ${machine} \
  --regression_dir ${regression_dir}
```

### Running on a Subset of Tests

The `--tests` argument can be provided to the `run_regression.py` script
to define a subset of tests to run.
The format of the argument is the same as the `--tests` argument to the
`tests/WE2E/run_we2e_tests.py` script.
The default behavior is to pass `--tests all` to the `run_we2e_tests.py` script.

### Updating Experiments in Parallel

The `--procs` (`-p`) argument is passed to the `--procs` argument of the `tests/WE2E/run_we2e_tests.py` script, which then updates that many experiments (i.e. calls `rocotorun` for them) in parallel.
The default is 1, which updates the experiments one at a time.
This matters most on machines that need a long delay between calls to `rocotorun`, such as Casper and Derecho (60 seconds): there, updating each experiment takes a few minutes, so with one process and the full set of tests, each experiment would only be updated about once an hour.
The parallel processes spend nearly all their time waiting, so a value such as 8 adds little load to the login node.

### Using an Existing Conda Installation

By default, the `setup_conda.sh` script in each cloned `dtc-vx-workflow` repository builds a new conda installation and `vx_workflow` environment in that repository, which takes several GB of disk space and many files per clone.
To use an existing conda installation instead, pass its path (the directory containing `etc/profile.d/conda.sh`) with the `--conda_loc` argument.
The script writes it to the `conda_loc` file in the cloned repository, which `setup_conda.sh` reads.
If that installation does not have a `vx_workflow` environment, `setup_conda.sh` creates it.
If it already has one, the environment is used as is: it is **not** updated from the `environment.yml` of the branch being tested, so if a branch or pull request changes `environment.yml`, run its tests without `--conda_loc` (or update the environment yourself first).

### Running on NCAR Machines (Casper and Derecho)

On Casper and Derecho, the regression directory is `/glade/campaign/ral/wsap/dtc-vx-workflow_testing`, which also contains the staged test data.
For example, to run the tests on a branch on Casper, using an existing conda installation and updating 8 experiments at a time:

```
branch=develop
account=<project_code>

machine=casper
regression_dir=/glade/campaign/ral/wsap/dtc-vx-workflow_testing

cd dtc-vx-workflow
python3 ./tests/regression/run_regression.py \
  --branch ${branch} \
  --account ${account} \
  --machine ${machine} \
  --regression_dir ${regression_dir} \
  --procs 8 \
  --conda_loc $(cat conda_loc)
```

Add `--clone_https` if you do not have a GitHub SSH key set up on the machine.

### Automated Pull Request Testing

`auto_rt.py` runs the regression tests of pull requests that a maintainer labels `run_RT`, and keeps the baseline current as `update_baseline.py` does. Run it from cron, in place of `update_baseline.py`. Each call:

1. Queues every open pull request labeled `run_RT`: it records a request to test the PR's current head commit and removes the label. To test a PR again (e.g. after new commits are pushed), re-apply the label.
2. Checks on the test run in progress, if there is one, and stops. Only one run (of a PR or of the baseline) is in progress at a time, so the batch queue is never flooded.
3. Makes sure the baseline is current, launching a baseline run if it isn't (unless the new develop commit was already tested as a PR; see **Skipping the baseline rebuild after a merge**). PRs wait until the baseline is current, since their output is compared to it.
4. Launches the oldest queued request.
5. Updates the status labels on the PRs (see **Status labels and notifications** below).

When a PR's test run ends, `run_diff.py` compares its output to the baseline in a Slurm job, and the results are posted on the PR: whether every experiment completed, how many tests match the baseline, a table of the tests that differ, and where the output and diff log are. The test counts as in progress (so nothing else is launched) until the diff job ends. If the results can't be posted (e.g. GitHub is down), posting is retried on the next call. A run that stalled or timed out is reported without a diff, since it may still be writing output.

The diff job uses the PR's own clone and conda, so changes to `run_diff.py`, the list of tests or the `vx_diff` environment are tested too. It needs the METplus clone in the regression directory (see **Initializing the Test Environment**). The job's Slurm settings default to Ursa's service partition: `--diff_partition u1-service --diff_qos batch --diff_walltime 01:00:00`.

A request is only launched if the PR's head is still the commit that was labeled. If anything was pushed after the label was applied, the request is skipped and a maintainer has to look at the PR and label it again: anyone who can push to the PR's branch can change the code that runs under the account running the tests. Requests are also skipped if the PR was closed or is not into develop, and fail if the PR has merge conflicts; each of these is reported in a comment on the PR.

The queue is kept on disk, one directory per PR and one subdirectory per request, named after the commit that was labeled:

```text
{regression_dir}/autoRT/
├── dtc-vx-workflow/       the clone that cron runs auto_rt.py from (suggested)
└── pr_12/
    ├── abc1234/
    │   ├── pr_info.json       PR number, head commit, title, when queued and launched
    │   ├── launch.log         output of run_regression.py
    │   ├── dtc-vx-workflow/   fresh clone of the PR's merge commit, with its own new conda
    │   ├── output.def5678/    test output, named after the merge commit
    │   ├── run_result.json    how the test run ended
    │   ├── diff_job.sh        the Slurm job that runs run_diff.py, with its output in diff_job.out
    │   ├── diff_WE2E_*.txt    the run_diff.py log
    │   ├── diff_exit          exit status of run_diff.py, or why there is none
    │   └── result.json        final status, written once the results are reported, or the request was skipped, cancelled or failed to launch
    └── abc1234_2/             the same commit labeled again
```

The state of a request follows from which of these files exist: with no output directory it is waiting; with an output directory, it is running; with **run_result.json**, it is waiting for its diff job to be submitted, then being diffed (until **diff_exit** appears), and then reported; with **result.json**, it is done. Every request gets a fresh clone and builds a new conda installation, so changes to the conda environments are always tested; the clones take a few GB each, so remove old requests from time to time.

Everything is logged to **{regression_dir}/logs/auto_rt.log**, and as with `update_baseline.py`, only events are printed (and so mailed by cron).

When something goes wrong, `auto_rt.py` reports it (and so cron mails it) on every call until it is dealt with, and carries on with whatever it still can:

- If GitHub or the network is down, no PRs are queued or launched, but running tests and the baseline are still looked after.
- If a failed baseline run is holding up queued PR tests, a warning names the waiting PRs and gives the `--promote` and `--retry` commands.
- A test request whose files are damaged is reported and skipped, without stopping the others.
- A run that stalled or timed out may still be running, and would overlap the next one. `run_regression.py` records the process group and host of the test command (**launch_info.json** in the output directory), so the run is stopped if it is still going, when that can be done safely: only on the same host, and only if the group's leader is still this run's command. Otherwise the report says how to stop it. Batch jobs it already submitted are not cancelled. This applies to baseline runs too.

#### Status labels and notifications

Every comment on a PR emails everyone subscribed to it, which includes everyone a review was requested from (e.g. all CODEOWNERS), but adding or removing a label sends no email. So the progress of a test is shown with labels, and a normal test run posts only one comment: the results. Each PR with a test request gets at most one of these labels:

| Label | Meaning |
|-------|---------|
| `RT pending` | a test of the PR is queued |
| `RT running` | a test of the PR is running, being diffed, or waiting for its results to be posted |
| `RT passed` | the PR's latest test passed: every experiment completed and the output matches the baseline. Removed when commits are pushed to the PR after the test |
| `RT diffs` | every experiment in the PR's latest test completed, but some of the output differs from the baseline (see below) |
| `RT error` | the PR's latest test failed: an experiment didn't complete, the diff couldn't be done or found a problem, or the tests couldn't be started (e.g. merge conflicts) |

The labels are worked out from the queue on disk on every call, so a label changed by hand, or a failed attempt to change one, is put right on the next call. `RT diffs` and `RT error` stay until the PR is labeled `run_RT` again; a skipped or cancelled request leaves them as they are. Create the five labels in the repository (**Issues > Labels > New label**) before the first run; otherwise GitHub creates them with a random color and no description.

**Differences from the baseline are not errors.** Many PRs are meant to change the output, so a test whose experiments all completed, but whose output differs from the baseline, is reported as DIFFERS with the `RT diffs` label, and the results comment lists the tests that differ. Reviewers check that these are the differences the PR intends. Differences count as such when files differ, or when a test or date is in only one of the two outputs (e.g. a test added by the PR). Nothing waits on them: once the PR is merged, the baseline is rebuilt from develop as usual, and later PRs are compared to the new output. Real problems still get `RT error`: a failed experiment, a diff that couldn't be done, or a test in neither output.

Comments are still posted when a request is skipped or can't be started (the PR's head changed after it was labeled, the PR has merge conflicts or is not into develop), since someone needs to act on those.

#### Skipping the baseline rebuild after a merge

Merging a PR moves develop on, which would normally mean rebuilding the baseline. That rebuild is skipped when the new commit's files are identical to those of a PR merge commit that was tested here, and whose test passed (every experiment completed and the output matched the current baseline). Then the existing baseline output is also the output of the new commit, so `auto_rt.py` links **develop/<new commit>/output.<new commit>** to the current baseline's output directory and points **output.baseline** at that link, and PR testing carries on without waiting.

Identical files are checked by comparing git tree hashes, so this works for squash, merge and rebase merges. It only applies when nothing else was merged into develop in between and nothing was pushed to the PR after its test; otherwise the trees differ and the baseline is rebuilt as usual. A PR whose output differed from the baseline always triggers a rebuild. Since these links point at an earlier baseline output directory, don't delete that directory while the baseline still points at it, even indirectly (`readlink -f output.baseline` shows the real directory).

#### GitHub token

Changing labels and commenting need a fine-grained personal access token. In GitHub, go to **Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token**, and set:

- **Resource owner:** dtcenter (an organization owner may have to approve the token before it works)
- **Repository access:** Only select repositories: `dtcenter/dtc-vx-workflow`
- **Repository permissions:** Pull requests: Read and write (Metadata: Read-only is added automatically). Nothing else is needed.

The token can do no more than its owner can, so the owner needs at least triage access to the repository to remove labels. Comments are posted as the token's owner.

Save the token in a file readable only by you (the script refuses a file that others can read). `read -s` keeps it out of your shell history:

```
mkdir -p ~/.config/dtc-vx-workflow && chmod 700 ~/.config/dtc-vx-workflow
(umask 077; read -rs -p "Token: " token && echo "$token" > ~/.config/dtc-vx-workflow/github_token)
```

Alternatively, set the `GITHUB_TOKEN` environment variable, which takes precedence.

Starting 14 days before the token expires, `auto_rt.py` prints a warning (mailed by cron) on every call. If the token is missing, expired, revoked, still awaiting approval, or lacks the needed permission, PR testing is put on hold (labels are left in place and nothing is queued) and an error is printed on every call; checking on running tests and keeping the baseline current carry on. Once a working token is in place, testing resumes on the next call. To replace the token, generate a new one with the same settings and overwrite the file.

#### Running auto_rt.py

From cron, with the same considerations as for `update_baseline.py` above:

```
MAILTO=<your email>
50 * * * * bash -lc '/scratch3/BMC/dtc/dtc-vx-workflow_testing/autoRT/dtc-vx-workflow/tests/regression/auto_rt.py --account dtc --machine ursa --regression_dir /scratch3/BMC/dtc/dtc-vx-workflow_testing --procs 8'
```

Add `--dry_run` to see what it would do without changing anything on GitHub or on disk; this needs no token.
`auto_rt.py` and `update_baseline.py` share a lock, so `update_baseline.py --promote` or `--retry` can still be run by hand.

#### Cancelling a request and cleaning up

To cancel a request that is still waiting (e.g. one queued by mistake), give its directory relative to `{regression_dir}/autoRT`:

```
./tests/regression/auto_rt.py --regression_dir ${regression_dir} --cancel pr_70/abc1234
```

This marks it done (status CANCELLED) without removing anything. A request that has already been launched can't be cancelled this way: kill its `run_we2e_tests.py` process and cancel its Slurm jobs, then write a **result.json** in its directory or remove the directory.

To diff a finished request again (e.g. after fixing a problem with the diff job), and post the new results on the PR:

```
./tests/regression/auto_rt.py --regression_dir ${regression_dir} --rediff pr_69/0188512
```

This moves the request's diff files and **result.json** into a `previous_diff_<date>/` subdirectory, and the next call submits a new diff job.

#### Removing old runs

Each test run, of a PR or of the baseline, takes a few GB (a clone, a conda installation and the output). Some are removed automatically, and the rest can be found with two listing options, which never delete anything:

- **Superseded PR tests are removed automatically.** Once a test of a newer commit of a PR has finished and been reported, the PR's requests for older commits are removed (with a NOTICE, so cron mails it). Only finished requests are removed, and earlier tests of the newest tested commit itself (e.g. a rerun) are kept.
- **PR tests of closed or merged PRs:** `auto_rt.py --list_closed` lists them. Once a PR is merged, its last test is only needed if the merge could reuse it as the baseline, which happens at most on the next call after the merge.
- **Old baselines:** `update_baseline.py --regression_dir ${regression_dir} --list_old` lists everything under **develop/** that isn't the baseline, a link on the way to it (a reused baseline is a link to an earlier one), or a run in progress: old baselines, failed runs moved aside by `--retry`, and the clone that baselines shared before each got its own.

To see what the baseline really is: `readlink -f ${regression_dir}/output.baseline`. The history of baselines is in **baseline_history.jsonl** (see above).

## Running the Diff Utility

To run the METplus diff utility, call the `run_diff.py` script,
passing the path to the output directory of the end-to-end tests.
By default, the output.baseline directory is used as the baseline.
You can override this by passing the `--baseline_dir` argument.
You can also override the location of METplus to use with the `--metplus` argument.

The default behavior is to run the diff utility on all files in the dated subdirectories
under the output directory, because these are assumed to contain the actual MET output.
The `--diff_inputs` argument can be added to run the diff utility on each
output directory, which includes the input observation files.
A list of keywords to skip workflow files are defined in the `run_diff.py`
script in the **SKIP_KEYWORDS** variable.

```
regression_dir=/scratch3/BMC/dtc/dtc-vx-workflow_testing
test_dir=${regression_dir}/feature/my_branch_name/output.abcdef1

cd dtc-vx-workflow
source ./setup_conda.sh vx_diff
python3 ./tests/regression/run_diff.py \
  ${test_dir} \
  --regression_dir ${regression_dir}
```

`setup_conda.sh vx_diff` creates the `vx_diff` conda environment from
`tests/regression/environment.yml` the first time it's run. If `vx_diff` already exists,
the script asks whether to update it from `environment.yml`. Answer `y` if
`environment.yml` has changed since you built the environment (for example, after pulling
new commits), or if `run_diff.py` fails with `ModuleNotFoundError`. Otherwise, there is
no need to update the environment, so answer `n` to keep it as it is.

### Diffing a Subset of Tests

The `--tests` argument can be provided to the `run_diff.py` script
to define a subset of tests to diff.
The format of the argument is the same as the `--tests` argument to the
`tests/WE2E/run_we2e_tests.py` script.
The list of tests defined here determines which subdirectories to pass to the
diff utility. Tests not found in either directory will be reported as a failure.
The default behavior is diff all tests found under `tests/WE2E/test_configs`.
