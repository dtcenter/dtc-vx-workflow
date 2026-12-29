"""Tests of which probability fields make_ensprob_var_list() verifies, depending on the NEP,
NMEP and EAS flags."""

import re
import unittest

from python_utils import make_ensprob_var_list

FIELDS = {"REFC": [{"fcst_name": "REFC", "obs_name": "MergedReflectivityQCComposite",
                    "fcst_levels": ["L0"], "fcst_thresholds": ["ge20"]}]}


def fcst_names(**kwargs):
    """Return the forecast field names in the variable list for the given flags."""
    var_list = make_ensprob_var_list(FIELDS, "REFC", prob_thresh="==10", neighborhood=False,
                                     **kwargs)
    return re.findall(r"FCST_VAR\d+_NAME = (\S+)", var_list)


class TestEnsprobVarList(unittest.TestCase):
    """Tests of the NEP/NMEP/EAS flags of make_ensprob_var_list()."""

    def test_nep_on_by_default(self):
        """NEP is verified unless turned off, once per neighborhood width."""
        self.assertEqual(fcst_names(nbrhd_width=[15, 27]),
                         ["REFC_L0_ENS_FREQ_ge20", "REFC_L0_ENS_NEP_ge20_NBRHD225",
                          "REFC_L0_ENS_NEP_ge20_NBRHD729"])

    def test_nep_off(self):
        """With NEP off, NMEP and EAS are still verified."""
        self.assertEqual(fcst_names(nbrhd_width=27, do_nep=False, do_nmep=True, do_eas=True),
                         ["REFC_L0_ENS_FREQ_ge20", "REFC_L0_ENS_EAS_ge20",
                          "REFC_L0_ENS_NMEP_ge20_NBRHD729_GAUSSIAN1"])

    def test_no_neighborhood_methods(self):
        """With NEP and NMEP off, no neighborhood width is needed."""
        self.assertEqual(fcst_names(do_nep=False), ["REFC_L0_ENS_FREQ_ge20"])

    def test_width_required_for_nep(self):
        """NEP needs a neighborhood width, since its field names contain it."""
        with self.assertRaisesRegex(ValueError, "nbrhd_width is required"):
            fcst_names()


if __name__ == "__main__":
    unittest.main()
