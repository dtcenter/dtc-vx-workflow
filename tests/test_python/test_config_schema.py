"""Tests for the validation of the experiment config against the schema
(ush/experiment.jsonschema) in setup.py."""

import os
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from uwtools.api.config import get_yaml_config

from setup import check_config_against_schema, setup

TEST_DIR = os.path.dirname(os.path.abspath(__file__))
USH_DIR = os.path.join(TEST_DIR, "..", "..", "ush")


class TestCheckConfigAgainstSchema(unittest.TestCase):
    """Tests of check_config_against_schema()."""

    @staticmethod
    def _config(do_ensemble):
        """Return a minimal experiment config with the given DO_ENSEMBLE value.

        The config has a rocoto section (which check_config_against_schema()
        removes before the validation) and NCORES_PER_NODE (which the schema
        requires)."""
        return get_yaml_config(config={
            "rocoto": {"tasks": {}},
            "platform": {"NCORES_PER_NODE": 1},
            "ensemble": {"DO_ENSEMBLE": do_ensemble},
        })

    def test_valid_config(self):
        """A valid config passes, and is not changed (in particular, its rocoto
        section is kept)."""
        config = self._config(False)
        check_config_against_schema(config, USH_DIR, "in a test")
        self.assertIn("rocoto", config)

    def test_invalid_config(self):
        """A config with a quoted boolean makes the function exit with status
        1, after logging an error that names the stage."""
        config = self._config("false")
        # assertLogs(level="ERROR") captures the messages logged at level
        # ERROR or higher (and stores them in "logs") while its "with" block
        # runs, and it makes the test fail if "logs" does not contain any such
        # messages.  After the "with" block, logs.output contains the list of
        # the captured messages, and it is checked for the expected message.
        with self.assertLogs(level="ERROR") as logs:
            # assertRaises() makes the test fail unless the code in its "with"
            # block raises a SystemExit exception (which sys.exit() raises), and
            # catches the exception so that it doesn't end the test run.
            # Outside the "with" block, context.exception contains the caught
            # exception.
            #
            # This block must be inside the assertLogs() block: since the
            # exception is caught here, the assertLogs() block ends normally
            # and checks that something was logged.  If the exception passed
            # through the assertLogs() block instead, assertLogs() would skip
            # that check.
            with self.assertRaises(SystemExit) as context:
                check_config_against_schema(config, USH_DIR, "in a test")
        self.assertEqual(context.exception.code, 1)
        self.assertTrue(
            any("not valid against schema (in a test)" in msg for msg in logs.output),
            logs.output)


class TestSetupValidatesBeforeUse(unittest.TestCase):
    """Test that setup() validates the config against the schema before it
    uses the settings."""

    def setUp(self):
        # pylint: disable=consider-using-with
        # A temporary directory for the user config file, removed after each
        # test (by the cleanup function added below).
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)

    def test_quoted_boolean(self):
        """With DO_ENSEMBLE: "false" (a quoted boolean, which Python treats as
        true) in a deterministic config, setup() exits at the validation that
        it does before using the settings.  Without that validation, setup()
        would go on and fail later with a different error: with this minimal
        config, about a setting that the config doesn't set; with a complete
        deterministic config, saying that NUM_ENS_MEMBERS must be greater
        than 1."""
        user_config_path = Path(self.tmp_dir.name) / "config.yaml"
        # The experiment directory is also put in the temporary directory, so
        # that if setup() went on past the validation (i.e. if this test
        # fails), it wouldn't create or change a directory anywhere else.
        user_config_path.write_text(dedent(f"""\
            user:
              MACHINE: LINUX
              ACCOUNT: an_account
            workflow:
              EXPT_BASEDIR: {self.tmp_dir.name}
              EXPT_SUBDIR: expt
            ensemble:
              DO_ENSEMBLE: "false"
            """), encoding="utf-8")
        # setup() joins USH_DIR and the user config file name with
        # os.path.join(), which returns the second argument unchanged if it is
        # an absolute path, so the user config can be in a temporary directory.
        # Check that setup() logs an error and exits (for how these two "with"
        # blocks work, see test_invalid_config() above).
        with self.assertLogs(level="ERROR") as logs:
            with self.assertRaises(SystemExit) as context:
                setup(USH_DIR, str(user_config_path))
        self.assertEqual(context.exception.code, 1)
        self.assertTrue(
            any("not valid against schema (before the settings are used)" in msg
                for msg in logs.output),
            logs.output)
