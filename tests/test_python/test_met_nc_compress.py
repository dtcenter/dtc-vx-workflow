""" Defines unit tests for set_met_nc_compress in ush/python_utils/run_command.py """

import os
import unittest
from unittest import mock

from python_utils import set_met_nc_compress


class TestSetMetNcCompress(unittest.TestCase):
    """ set_met_nc_compress sets MET_NC_COMPRESS from the tool's section, or from the
    verification section. """

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MET_NC_COMPRESS", None)

    def test_from_verification(self) -> None:
        """ With nothing in the tool's section, the verification value is used. """
        cfg = {"verification": {"MET_NC_COMPRESS": 2}, "genensprod": {"NPROCS": 4}}
        self.assertEqual(set_met_nc_compress(cfg, "genensprod"), 2)
        self.assertEqual(os.environ["MET_NC_COMPRESS"], "2")

    def test_tool_overrides(self) -> None:
        """ The tool's own value takes precedence, including 0 (no compression). """
        cfg = {"verification": {"MET_NC_COMPRESS": 4}, "gridstat": {"MET_NC_COMPRESS": 0}}
        self.assertEqual(set_met_nc_compress(cfg, "gridstat"), 0)
        self.assertEqual(os.environ["MET_NC_COMPRESS"], "0")

    def test_tool_empty_uses_verification(self) -> None:
        """ An empty value in the tool's section falls back to the verification value. """
        cfg = {"verification": {"MET_NC_COMPRESS": 1}, "gridstat": {"MET_NC_COMPRESS": ""}}
        self.assertEqual(set_met_nc_compress(cfg, "gridstat"), 1)

    def test_no_section(self) -> None:
        """ Tools without a section of their own (e.g. PcpCombine) use the verification value;
        so does a section name that isn't in the configuration. """
        cfg = {"verification": {"MET_NC_COMPRESS": "3"}}
        self.assertEqual(set_met_nc_compress(cfg), 3)
        self.assertEqual(set_met_nc_compress(cfg, "point2grid"), 3)

    def test_empty_leaves_environment_alone(self) -> None:
        """ When it's empty everywhere (the default), MET_NC_COMPRESS is not set. """
        cfg = {"verification": {"MET_NC_COMPRESS": ""}, "mode": {}}
        self.assertIsNone(set_met_nc_compress(cfg, "mode"))
        self.assertNotIn("MET_NC_COMPRESS", os.environ)

    def test_invalid(self) -> None:
        """ A value that isn't an integer from 0 to 9 is an error that names the setting. """
        for bad in (10, -1, "fast", 2.5):
            with self.subTest(bad=bad):
                cfg = {"verification": {"MET_NC_COMPRESS": 1},
                       "genensprod": {"MET_NC_COMPRESS": bad}}
                with self.assertRaisesRegex(ValueError, "genensprod.MET_NC_COMPRESS"):
                    set_met_nc_compress(cfg, "genensprod")
        self.assertNotIn("MET_NC_COMPRESS", os.environ)


if __name__ == "__main__":
    unittest.main()
