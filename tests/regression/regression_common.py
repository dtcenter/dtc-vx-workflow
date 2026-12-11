# default directory for regression test files (Ursa)
DEFAULT_REGRESSION_DIR = "/scratch3/BMC/dtc/dtc-vx-workflow_testing"

# repository for dtc-vx-workflow git clone
WORKFLOW_REPO = "dtcenter/dtc-vx-workflow"

# string used in diff results to indicate a test was not run
NOT_RUN = "NOT RUN"

# branch whose latest commit is the regression baseline (see update_baseline.py)
BASELINE_BRANCH = "develop"

# file in a test output directory that the launched test command writes its exit status to, so
# that a run that ended without finishing is noticed at once (see run_regression.py)
EXIT_STATUS_FILE = "exit_status"

# file in a test output directory recording the launched test command's process group and host,
# so that a run that stalled or timed out can be stopped (see update_baseline.stop_run)
LAUNCH_INFO_FILE = "launch_info.json"
