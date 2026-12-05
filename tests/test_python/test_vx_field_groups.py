"""
Unit tests for the table of field groups and obs types and the functions in
python_utils/vx_field_groups.py, and a check that the table matches the
verification settings in ush/experiment.jsonschema.

To run them, issue the following command from the top-level directory:
    UNIT_TEST=True PYTHONPATH=ush python3 -m unittest -b tests/test_python/test_vx_field_groups.py
"""

import json
import unittest
from pathlib import Path

from python_utils import (
    VALID_OBTYPES_BY_VALID_FG, CUMULATIVE_FGS, get_valid_fgs, get_valid_obtypes,
    get_obtype_setting_name_by_fg, get_obtype_used_by_each_fg_to_verify, get_obtypes_used_in_expt
)

TOP_DIR = Path(__file__).resolve().parents[2]


class TestVxFieldGroups(unittest.TestCase):
    """Tests of python_utils/vx_field_groups.py."""

    def test_get_valid_fgs(self):
        """The valid field groups are the keys of the table, in table order."""
        self.assertEqual(get_valid_fgs(), list(VALID_OBTYPES_BY_VALID_FG))

    def test_get_valid_obtypes(self):
        """The valid obs types are in the order of first appearance in the table, and each
        appears once."""
        self.assertEqual(
            get_valid_obtypes(),
            ["CCPA", "NOHRSC", "MRMS", "NDAS", "GDAS", "AERONET", "AIRNOW", "GOESAOD",
             "GOESADP"])

    def test_cumulative_fgs_are_valid(self):
        """Each cumulative field group is a valid field group."""
        for fg in CUMULATIVE_FGS:
            self.assertIn(fg, VALID_OBTYPES_BY_VALID_FG)

    def test_obtypes_not_mixed_cumul_and_inst(self):
        """No obs type is used for both cumulative and instantaneous field groups, since
        set_cycle_and_obs_timeinfo.py sets the obs retrieval times for each obs type as a
        whole."""
        for obtype in get_valid_obtypes():
            # Get the list of (valid) field groups that can use the current
            # valid obs type.  This list is never empty, since the valid obs
            # types are taken from the table's values.
            fgs = [fg for fg, obtypes in VALID_OBTYPES_BY_VALID_FG.items() if obtype in obtypes]
            # Create a set (cumul) that contains a single True element if all
            # field groups that can use the current obs type are cumulative, a
            # single False element if all of them are instantaneous, and both
            # True and False if some are cumulative and others instantaneous
            # (which the self.assertEqual() below flags as an error).
            cumul = {fg in CUMULATIVE_FGS for fg in fgs}
            # Check that cumul contains exactly one element, indicating that the
            # field groups that can use the current obs type are all cumulative
            # or all instantaneous but never a mix.
            self.assertEqual(len(cumul), 1, msg=f"{obtype}: {fgs}")

    def test_get_obtype_setting_name_by_fg(self):
        """Each field group with more than one possible obs type, and no other, has a
        setting."""
        multi_obtype_fgs = [fg for fg, obtypes in VALID_OBTYPES_BY_VALID_FG.items()
                            if len(obtypes) > 1]
        self.assertEqual(get_obtype_setting_name_by_fg(),
                         {fg: "VX_OBTYPE_SFC_UPA" for fg in multi_obtype_fgs})

    def test_get_obtype_used_by_each_fg_to_verify(self):
        """SFC and UPA get the obs type selected by VX_OBTYPE_SFC_UPA, the other field groups
        get their only obs type, and the keys are in VX_FIELD_GROUPS order."""
        for obtype_sfc_upa in ["NDAS", "GDAS"]:
            with self.subTest(VX_OBTYPE_SFC_UPA=obtype_sfc_upa):
                vx_config = {"VX_FIELD_GROUPS": ["UPA", "APCP", "REFC", "SFC", "PM25"],
                             "VX_OBTYPE_SFC_UPA": obtype_sfc_upa}
                result = get_obtype_used_by_each_fg_to_verify(vx_config)
                self.assertEqual(list(result.items()),
                                 [("UPA", obtype_sfc_upa), ("APCP", "CCPA"),
                                  ("REFC", "MRMS"), ("SFC", obtype_sfc_upa),
                                  ("PM25", "AIRNOW")])

    def test_get_obtype_used_by_each_fg_to_verify_setting_unused(self):
        """VX_OBTYPE_SFC_UPA is not needed when neither SFC nor UPA is verified."""
        vx_config = {"VX_FIELD_GROUPS": ["ASNOW", "AOD", "GOESADP"]}
        self.assertEqual(get_obtype_used_by_each_fg_to_verify(vx_config),
                         {"ASNOW": "NOHRSC", "AOD": "AERONET", "GOESADP": "GOESADP"})

    def test_get_obtype_used_by_each_fg_to_verify_empty(self):
        """No field groups to verify give an empty dictionary."""
        self.assertEqual(get_obtype_used_by_each_fg_to_verify({"VX_FIELD_GROUPS": []}), {})

    def test_get_obtype_used_by_each_fg_to_verify_invalid_obtype(self):
        """A setting value that the field group can't be verified against is an error."""
        vx_config = {"VX_FIELD_GROUPS": ["SFC"], "VX_OBTYPE_SFC_UPA": "MRMS"}
        with self.assertRaisesRegex(ValueError, "VX_OBTYPE_SFC_UPA is set to 'MRMS'"):
            get_obtype_used_by_each_fg_to_verify(vx_config)

    def test_get_obtypes_used_in_expt(self):
        """The obs types used are listed once each, in get_valid_obtypes() order (not
        VX_FIELD_GROUPS order), and unused ones are left out."""
        for obtype_sfc_upa in ["NDAS", "GDAS"]:
            with self.subTest(VX_OBTYPE_SFC_UPA=obtype_sfc_upa):
                vx_config = {"VX_FIELD_GROUPS": ["PM10", "UPA", "RETOP", "SFC", "APCP", "REFC"],
                             "VX_OBTYPE_SFC_UPA": obtype_sfc_upa}
                self.assertEqual(get_obtypes_used_in_expt(vx_config),
                                 ["CCPA", "MRMS", obtype_sfc_upa, "AIRNOW"])

    def test_get_obtypes_used_in_expt_empty(self):
        """No field groups to verify give no obs types."""
        self.assertEqual(get_obtypes_used_in_expt({"VX_FIELD_GROUPS": []}), [])

    def test_get_obtypes_used_in_expt_invalid_obtype(self):
        """The error for a setting value that the field group can't be verified against is
        raised here too."""
        vx_config = {"VX_FIELD_GROUPS": ["UPA"], "VX_OBTYPE_SFC_UPA": "CCPA"}
        with self.assertRaisesRegex(ValueError, "VX_OBTYPE_SFC_UPA is set to 'CCPA'"):
            get_obtypes_used_in_expt(vx_config)

    def test_schema_matches_table(self):
        """The VX_FIELD_GROUPS values allowed by the schema are the valid field groups, and the
        values allowed for each obs type setting are the obs types of its field groups."""
        with open(TOP_DIR / "ush" / "experiment.jsonschema", encoding="utf-8") as f:
            schema = json.load(f)
        vx_props = schema["properties"]["verification"]["properties"]
        self.assertEqual(sorted(vx_props["VX_FIELD_GROUPS"]["items"]["enum"]),
                         sorted(get_valid_fgs()))
        for fg, setting_name in get_obtype_setting_name_by_fg().items():
            with self.subTest(fg=fg):
                self.assertEqual(sorted(vx_props[setting_name]["enum"]),
                                 sorted(VALID_OBTYPES_BY_VALID_FG[fg]))


if __name__ == "__main__":
    unittest.main()
