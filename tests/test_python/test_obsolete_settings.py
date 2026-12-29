"""Tests for check_for_obsolete_settings() in setup.py, which checks the
experiment config for settings that have been renamed, moved, or removed."""

import unittest

from setup import check_for_obsolete_settings


class TestCheckForObsoleteSettings(unittest.TestCase):
    """Tests of check_for_obsolete_settings()."""

    @staticmethod
    def _make_config(execution=None, verification=None):
        """Return a minimal experiment config, as a dict.

        check_for_obsolete_settings() reads the
        verification_resources:execution and platform sections, so the config
        must contain them (platform can be empty)."""
        config = {
            "verification_resources": {"execution": execution or {}},
            "platform": {},
        }
        if verification is not None:
            config["verification"] = verification
        return config

    def _get_message(self, config):
        """Return the message that check_for_obsolete_settings() logs for the
        given config, which must contain obsolete settings.  The test fails if
        the function doesn't raise a KeyError."""
        with self.assertLogs(level="CRITICAL") as logs:
            with self.assertRaises(KeyError):
                check_for_obsolete_settings(config)
        # The function logs a header line and then the message that describes
        # all the obsolete settings found; return the latter.
        return logs.records[-1].getMessage()

    def test_no_obsolete_settings(self):
        """A config without obsolete settings passes."""
        check_for_obsolete_settings(self._make_config(verification={"VX_MASKS": ["FULL"]}))

    def test_renamed_setting(self):
        """A renamed setting is reported with its new name."""
        message = self._get_message(self._make_config(verification={"VX_MASK": ["FULL"]}))
        self.assertIn("VX_MASK has been renamed to verification:VX_MASKS", message)

    def test_vx_obtype_sfc_upa(self):
        """VX_OBTYPE_SFC_UPA is reported as replaced by
        VX_OBTYPE_BY_FIELD_GROUP, with an example of how to replace it."""
        message = self._get_message(self._make_config(
            verification={"VX_OBTYPE_SFC_UPA": "GDAS"}))
        self.assertIn("verification:VX_OBTYPE_SFC_UPA has been replaced by\n"
                      "verification:VX_OBTYPE_BY_FIELD_GROUP", message)
        self.assertIn("  VX_OBTYPE_BY_FIELD_GROUP:\n    SFC: GDAS\n    UPA: GDAS\n", message)

    def test_deterministic_known_key_only(self):
        """An old deterministic section with only gridstat settings is
        reported as moved, without an unknown-key message."""
        message = self._get_message(self._make_config(execution={
            "deterministic": {"gridstat": {"walltime": "01:00:00"}}}))
        self.assertIn("gridstat settings have been moved to top-level `gridstat` section",
                      message)
        self.assertNotIn("unknown key", message)

    def test_deterministic_unknown_key(self):
        """An unknown key in an old deterministic section is reported by
        name, along with the section."""
        message = self._get_message(self._make_config(execution={
            "deterministic": {"gridstat": {"walltime": "01:00:00"}, "typo": 1}}))
        self.assertIn("gridstat settings have been moved", message)
        self.assertIn(
            "verification_resources:execution:deterministic has unknown key(s) ['typo']",
            message)

    def test_ensemble_known_keys_only(self):
        """The gridstat and pointstat settings of an old ensemble section are
        reported as moved to the sections that exist, without an unknown-key
        message."""
        message = self._get_message(self._make_config(execution={
            "ensemble": {"gridstat": {"walltime": "01:00:00"},
                         "pointstat": {"walltime": "01:00:00"}}}))
        self.assertIn("`gridstat_ensmean` and `gridstat_ensprob` sections", message)
        self.assertIn("`pointstat_ensmean` and `pointstat_ensprob` sections", message)
        self.assertNotIn("unknown key", message)

    def test_ensemble_unknown_key(self):
        """An unknown key in an old ensemble section is reported by name,
        along with the section."""
        message = self._get_message(self._make_config(execution={
            "ensemble": {"genensprod": {"walltime": "01:00:00"}, "typo": 1}}))
        self.assertIn("moved to top-level `genensprod` section", message)
        self.assertIn(
            "verification_resources:execution:ensemble has unknown key(s) ['typo']",
            message)

    def test_gaussian_dx_replaced(self):
        """The GAUSSIAN_DX settings of NMEP, EAS and RegridDataPlane are each
        reported as replaced by workflow:FCST_GRID_DX."""
        config = self._make_config()
        config["ensemble"] = {"NMEP": {"GAUSSIAN_DX": 3}, "EAS": {"GAUSSIAN_DX": 3}}
        config["regriddataplane"] = {"GAUSSIAN_DX": 12}
        message = self._get_message(config)
        for path in ("ensemble:NMEP", "ensemble:EAS", "regriddataplane"):
            self.assertIn(f"{path}:GAUSSIAN_DX has been replaced by workflow:FCST_GRID_DX",
                          message)
