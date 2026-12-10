"""Get the git version of the workflow clone, to record it with each experiment."""

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class WflowGitInfo:
    """Git version information for the workflow clone.

    Attributes:
        hash (str): Full hash of the commit checked out in the clone (HEAD), or "" if unknown
            (e.g. git is not installed or the clone is not a git repository).
        branch (str): Name of the checked-out branch, "HEAD" if no branch is checked out
            (detached HEAD), or "" if unknown.
        dirty (bool): True if tracked files have uncommitted changes (staged or not).
        diff (str): The uncommitted changes to tracked files, as output by
            ``git diff --binary HEAD`` (which ``git apply`` can apply), or "" if there are none.
        untracked (list): Paths, relative to the clone, of untracked files that are not ignored.
            These are not in ``diff``.
    """
    hash: str = ""
    branch: str = ""
    dirty: bool = False
    diff: str = ""
    untracked: list = field(default_factory=list)


def _git(homedir, *args):
    """Run a git command in homedir and return its stdout.  Raises OSError if git cannot be run
    and subprocess.CalledProcessError if the command fails."""
    return subprocess.run(["git", "-C", str(homedir), *args], check=True, capture_output=True,
                          text=True).stdout


def get_wflow_git_info(homedir):
    """Get the git version of the workflow clone in homedir.

    If the version cannot be determined (e.g. git is not installed or homedir is not a git
    repository), logs a warning and returns a WflowGitInfo with an empty hash and branch, so that
    experiment generation is not prevented by it.

    Args:
        homedir (str or Path): Top-level directory of the workflow clone (user.HOMEdir).

    Returns:
        WflowGitInfo: The clone's git version information.
    """
    logger = logging.getLogger(__name__)
    homedir = Path(homedir)
    try:
        info = WflowGitInfo(
            hash=_git(homedir, "rev-parse", "HEAD").strip(),
            branch=_git(homedir, "rev-parse", "--abbrev-ref", "HEAD").strip(),
            diff=_git(homedir, "diff", "--binary", "HEAD"),
            untracked=_git(homedir, "ls-files", "--others", "--exclude-standard").splitlines(),
        )
    except (OSError, subprocess.CalledProcessError) as e:
        detail = e.stderr.strip() if isinstance(e, subprocess.CalledProcessError) else str(e)
        logger.warning(f"Could not get the git version of the workflow in {homedir}, so it will "
                       f"not be recorded with the experiment: {detail}")
        return WflowGitInfo()
    info.dirty = bool(info.diff)
    return info
