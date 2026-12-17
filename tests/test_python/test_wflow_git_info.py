"""
Unit tests for get_wflow_git_info() in python_utils/wflow_git_info.py.

To run them, set PYTHONPATH=ush in the environment, and issue the following command from the
top-level directory:
    python3 -m unittest -b tests/test_python/test_wflow_git_info.py
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from python_utils import get_wflow_git_info


def git(repo, *args):
    """Run a git command in repo, with an identity set so that commits work anywhere."""
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@test",
                    *args], check=True, capture_output=True, text=True)


class TestGetWflowGitInfo(unittest.TestCase):
    """Tests for get_wflow_git_info()."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.repo = Path(self.tmpdir.name, "repo")
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        # Name the branch explicitly (git init -b needs git 2.28+, which some HPCs lack).
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        (self.repo / "tracked.txt").write_text("original\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        git(self.repo, "add", "tracked.txt", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "initial")
        head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True)
        self.head = head.stdout.strip()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_clean(self):
        """A clean clone gives its hash and branch, and is not dirty."""
        info = get_wflow_git_info(self.repo)
        self.assertEqual(info.hash, self.head)
        self.assertEqual(info.branch, "main")
        self.assertFalse(info.dirty)
        self.assertEqual(info.diff, "")
        self.assertEqual(info.untracked, [])

    def test_dirty_diff_reproduces_changes(self):
        """Changes to tracked files (staged or not) make the clone dirty, and the diff can be
        applied to a clean checkout of the commit to reproduce them."""
        (self.repo / "tracked.txt").write_text("changed\n", encoding="utf-8")
        (self.repo / "staged.txt").write_text("new file\n", encoding="utf-8")
        git(self.repo, "add", "staged.txt")
        info = get_wflow_git_info(self.repo)
        self.assertTrue(info.dirty)
        self.assertEqual(info.hash, self.head)

        clone = Path(self.tmpdir.name, "clone")
        git(self.tmpdir.name, "clone", "-q", str(self.repo), str(clone))
        patch = Path(self.tmpdir.name, "changes.patch")
        patch.write_text(info.diff, encoding="utf-8")
        git(clone, "apply", str(patch))
        self.assertEqual((clone / "tracked.txt").read_text(encoding="utf-8"), "changed\n")
        self.assertEqual((clone / "staged.txt").read_text(encoding="utf-8"), "new file\n")

    def test_untracked_files(self):
        """Untracked files are listed (ignored ones are not), but do not make the clone dirty."""
        (self.repo / "untracked.txt").write_text("x\n", encoding="utf-8")
        (self.repo / "ignored.txt").write_text("x\n", encoding="utf-8")
        info = get_wflow_git_info(self.repo)
        self.assertFalse(info.dirty)
        self.assertEqual(info.untracked, ["untracked.txt"])

    def test_detached_head(self):
        """With no branch checked out, the branch is reported as HEAD."""
        git(self.repo, "checkout", "-q", "--detach")
        self.assertEqual(get_wflow_git_info(self.repo).branch, "HEAD")

    def test_not_a_git_repo(self):
        """A directory that is not a git repository gives empty values and a warning, not an
        error."""
        not_repo = Path(self.tmpdir.name, "not_repo")
        not_repo.mkdir()
        with self.assertLogs(level="WARNING"):
            info = get_wflow_git_info(not_repo)
        self.assertEqual(info.hash, "")
        self.assertEqual(info.branch, "")
        self.assertFalse(info.dirty)


if __name__ == "__main__":
    unittest.main()
