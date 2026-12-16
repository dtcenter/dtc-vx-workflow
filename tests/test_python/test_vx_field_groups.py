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

from uwtools.api.config import get_yaml_config

from python_utils import (
    VALID_OBTYPES_BY_VALID_FG, CUMULATIVE_FGS, get_valid_fgs, get_valid_obtypes,
    get_obtype_for_each_valid_fg, get_obtype_used_by_each_fg_to_verify, get_obtypes_used_in_expt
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

    def test_get_obtype_for_each_valid_fg(self):
        """Every valid field group gets an obs type, in table order: the one set in
        VX_OBTYPE_BY_FIELD_GROUP if it has an entry there, and its only possible one otherwise."""
        for obtype_sfc_upa in ["NDAS", "GDAS"]:
            with self.subTest(obtype_sfc_upa=obtype_sfc_upa):
                vx_config = {"VX_OBTYPE_BY_FIELD_GROUP": {"SFC": obtype_sfc_upa,
                                                          "UPA": obtype_sfc_upa,
                                                          "REFC": "MRMS"}}
                result = get_obtype_for_each_valid_fg(vx_config)
                self.assertEqual(list(result.items()),
                                 [("APCP", "CCPA"), ("ASNOW", "NOHRSC"), ("REFC", "MRMS"),
                                  ("RETOP", "MRMS"), ("SFC", obtype_sfc_upa),
                                  ("UPA", obtype_sfc_upa), ("AOD", "AERONET"),
                                  ("PM25", "AIRNOW"), ("PM10", "AIRNOW"),
                                  ("GOESAOD", "GOESAOD"), ("GOESADP", "GOESADP")])

    def test_get_obtype_for_each_valid_fg_invalid_obtype(self):
        """An obs type that the field group can't be verified against is an error."""
        vx_config = {"VX_OBTYPE_BY_FIELD_GROUP": {"SFC": "NDAS", "UPA": "NDAS",
                                                  "APCP": "MRMS"}}
        with self.assertRaisesRegex(ValueError, "field group APCP to 'MRMS'"):
            get_obtype_for_each_valid_fg(vx_config)

    def test_get_obtype_for_each_valid_fg_missing_entry(self):
        """A field group with more than one possible obs type must have an entry, even if it
        is not verified."""
        for vx_obtype_by_fg in [{}, {"SFC": "NDAS"}]:
            with self.subTest(vx_obtype_by_fg=vx_obtype_by_fg):
                vx_config = {"VX_OBTYPE_BY_FIELD_GROUP": vx_obtype_by_fg}
                with self.assertRaisesRegex(ValueError, "has no entry"):
                    get_obtype_for_each_valid_fg(vx_config)

    def test_get_obtype_used_by_each_fg_to_verify(self):
        """The field groups to verify get the obs types of get_obtype_for_each_valid_fg(), and
        the keys are in VX_FIELD_GROUPS order."""
        for obtype_sfc_upa in ["NDAS", "GDAS"]:
            with self.subTest(obtype_sfc_upa=obtype_sfc_upa):
                vx_config = {"VX_FIELD_GROUPS": ["UPA", "APCP", "REFC", "SFC", "PM25"],
                             "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": obtype_sfc_upa,
                                                          "UPA": obtype_sfc_upa}}
                result = get_obtype_used_by_each_fg_to_verify(vx_config)
                self.assertEqual(list(result.items()),
                                 [("UPA", obtype_sfc_upa), ("APCP", "CCPA"),
                                  ("REFC", "MRMS"), ("SFC", obtype_sfc_upa),
                                  ("PM25", "AIRNOW")])

    def test_get_obtype_used_by_each_fg_to_verify_empty(self):
        """No field groups to verify give an empty dictionary."""
        vx_config = {"VX_FIELD_GROUPS": [],
                     "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": "NDAS", "UPA": "NDAS"}}
        self.assertEqual(get_obtype_used_by_each_fg_to_verify(vx_config), {})

    def test_get_obtype_used_by_each_fg_to_verify_invalid_obtype(self):
        """The error for an obs type that the field group can't be verified against is raised
        here too."""
        vx_config = {"VX_FIELD_GROUPS": ["SFC"],
                     "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": "MRMS", "UPA": "NDAS"}}
        with self.assertRaisesRegex(ValueError, "field group SFC to 'MRMS'"):
            get_obtype_used_by_each_fg_to_verify(vx_config)

    def test_get_obtypes_used_in_expt(self):
        """The obs types used are listed once each, in get_valid_obtypes() order (not
        VX_FIELD_GROUPS order), and unused ones are left out."""
        for obtype_sfc_upa in ["NDAS", "GDAS"]:
            with self.subTest(obtype_sfc_upa=obtype_sfc_upa):
                vx_config = {"VX_FIELD_GROUPS": ["PM10", "UPA", "RETOP", "SFC", "APCP", "REFC"],
                             "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": obtype_sfc_upa,
                                                          "UPA": obtype_sfc_upa}}
                self.assertEqual(get_obtypes_used_in_expt(vx_config),
                                 ["CCPA", "MRMS", obtype_sfc_upa, "AIRNOW"])

    def test_get_obtypes_used_in_expt_empty(self):
        """No field groups to verify give no obs types."""
        vx_config = {"VX_FIELD_GROUPS": [],
                     "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": "NDAS", "UPA": "NDAS"}}
        self.assertEqual(get_obtypes_used_in_expt(vx_config), [])

    def test_get_obtypes_used_in_expt_invalid_obtype(self):
        """The error for a setting value that the field group can't be verified against is
        raised here too."""
        vx_config = {"VX_FIELD_GROUPS": ["UPA"],
                     "VX_OBTYPE_BY_FIELD_GROUP": {"SFC": "NDAS", "UPA": "CCPA"}}
        with self.assertRaisesRegex(ValueError, "field group UPA to 'CCPA'"):
            get_obtypes_used_in_expt(vx_config)

    def test_schema_matches_table(self):
        """The VX_FIELD_GROUPS values allowed by the schema are the valid field groups, and
        VX_OBTYPE_BY_FIELD_GROUP allows an entry for each valid field group (and no other key),
        with that field group's possible obs types as its allowed values."""
        with open(TOP_DIR / "ush" / "experiment.jsonschema", encoding="utf-8") as f:
            schema = json.load(f)
        vx_props = schema["properties"]["verification"]["properties"]
        self.assertEqual(sorted(vx_props["VX_FIELD_GROUPS"]["items"]["enum"]),
                         sorted(get_valid_fgs()))
        obtype_by_fg_schema = vx_props["VX_OBTYPE_BY_FIELD_GROUP"]
        self.assertIs(obtype_by_fg_schema["additionalProperties"], False)
        self.assertEqual(sorted(obtype_by_fg_schema["properties"]), sorted(get_valid_fgs()))
        for fg, possible_obtypes in VALID_OBTYPES_BY_VALID_FG.items():
            with self.subTest(fg=fg):
                self.assertEqual(sorted(obtype_by_fg_schema["properties"][fg]["enum"]),
                                 sorted(possible_obtypes))

    def test_default_obtype_by_fg(self):
        """The default VX_OBTYPE_BY_FIELD_GROUP in config_defaults.yaml has an entry for each
        field group with more than one possible obs type, and each of its entries is valid."""
        vx_config = get_yaml_config(TOP_DIR / "ush" / "config_defaults.yaml")["verification"]
        default_obtype_by_fg = vx_config["VX_OBTYPE_BY_FIELD_GROUP"]
        for fg, possible_obtypes in VALID_OBTYPES_BY_VALID_FG.items():
            if len(possible_obtypes) > 1:
                self.assertIn(fg, default_obtype_by_fg)
        for fg, obtype in default_obtype_by_fg.items():
            with self.subTest(fg=fg):
                self.assertIn(obtype, VALID_OBTYPES_BY_VALID_FG[fg])


if __name__ == "__main__":
    unittest.main()
