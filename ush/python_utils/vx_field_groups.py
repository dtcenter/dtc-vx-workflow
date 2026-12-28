"""
The verification field groups and the observation (obs) types that they can be verified against,
and functions for getting the obs type used for each field group to verify in an experiment.
"""

# All the obs types that each valid field group (fg) can be verified against.
# This defines both the set of valid field groups and the set of valid obs
# types.
VALID_OBTYPES_BY_VALID_FG = {
    "APCP": ["CCPA"],
    "ASNOW": ["NOHRSC"],
    "REFC": ["MRMS"],
    "RETOP": ["MRMS"],
    "SFC": ["NDAS", "GDAS"],
    "UPA": ["NDAS", "GDAS"],
    "AOD": ["AERONET"],
    "PM25": ["AIRNOW"],
    "PM10": ["AIRNOW"],
    "GOESAOD": ["GOESAOD"],
    "GOESADP": ["GOESADP"],
}

# The field groups that consist of cumulative fields (e.g. accumulated
# precipitation), whose values are built by adding the values of shorter
# periods.  All the other field groups consist of instantaneous fields.
CUMULATIVE_FGS = ("APCP", "ASNOW")


def get_valid_fgs() -> list[str]:
    """Get the list of valid field groups, i.e. the keys of VALID_OBTYPES_BY_VALID_FG, in the
    order in which they appear there.

    Returns:
        list[str]: The valid field groups.
    """
    return list(VALID_OBTYPES_BY_VALID_FG.keys())


def get_valid_obtypes() -> list[str]:
    """Get the list of all valid obs types, i.e. all the obs types in the values of
    VALID_OBTYPES_BY_VALID_FG, without duplicates and in the order in which they first appear
    there.

    Returns:
        list[str]: The valid obs types.
    """
    valid_obtypes = []
    for possible_obtypes in VALID_OBTYPES_BY_VALID_FG.values():
        for obtype in possible_obtypes:
            if obtype not in valid_obtypes:
                valid_obtypes.append(obtype)
    return valid_obtypes


def get_obtype_setting_name_by_fg() -> dict[str, str]:
    """Get the name of the setting in the workflow config file that selects the obs type of each
    field group in VALID_OBTYPES_BY_VALID_FG that can be verified against more than one obs type.

    Returns:
        dict[str, str]: The setting names, with the field groups as keys.

    Raises:
        ValueError: If a field group can be verified against more than one obs type but no
                    setting is specified for it here.
    """
    obtype_setting_name_by_fg = {}
    for fg, possible_obtypes in VALID_OBTYPES_BY_VALID_FG.items():
        if len(possible_obtypes) > 1:
            if fg == "SFC":
                setting_name = "VX_OBTYPE_SFC_UPA"
            elif fg == "UPA":
                setting_name = "VX_OBTYPE_SFC_UPA"
            else:
                raise ValueError(
                    f"Field group {fg} can be verified against more than one "
                    f"obs type ({possible_obtypes}), but the function "
                    f"get_obtype_setting_name_by_fg() does not specify the "
                    f"config setting that selects its obs type.  Code that does "
                    f"so must be added there and, if not already present, the "
                    f"setting must be created in config_defaults.yaml (with its "
                    f"allowed values in experiment.jsonschema).")
            obtype_setting_name_by_fg[fg] = setting_name
    return obtype_setting_name_by_fg


def get_obtype_used_by_each_fg_to_verify(vx_config) -> dict[str, str]:
    """Get the obs type used for each field group to verify in the experiment.  For a field group
    that can be verified against more than one obs type, this is the obs type selected by the
    corresponding config setting (e.g. VX_OBTYPE_SFC_UPA); for any other field group, it is its
    only obs type.

    Args:
        vx_config (dict): The verification section of the experiment config.  Its
            VX_FIELD_GROUPS setting gives the field groups to verify.

    Returns:
        dict[str, str]: The obs types, with the field groups to verify as keys, in the order in
        which the field groups appear in VX_FIELD_GROUPS.

    Raises:
        ValueError: If a setting selects an obs type that its field group can't be verified
                    against.
    """
    fgs_to_verify = vx_config["VX_FIELD_GROUPS"]
    obtype_setting_name_by_fg = get_obtype_setting_name_by_fg()
    obtype_used_by_each_fg_to_verify = {}
    for fg in fgs_to_verify:
        possible_obtypes = VALID_OBTYPES_BY_VALID_FG[fg]
        if len(possible_obtypes) > 1:
            setting_name = obtype_setting_name_by_fg[fg]
            obtype = vx_config[setting_name]
            if obtype not in possible_obtypes:
                raise ValueError(
                    f"{setting_name} is set to {obtype!r}, but field group {fg} can "
                    f"only be verified against these obs types: {possible_obtypes}")
            obtype_used_by_each_fg_to_verify[fg] = obtype
        else:
            obtype_used_by_each_fg_to_verify[fg] = possible_obtypes[0]
    return obtype_used_by_each_fg_to_verify


def get_obtypes_used_in_expt(vx_config) -> list[str]:
    """Get the obs types used in the experiment, i.e. those that at least one field group to verify
    is verified against.  Each is listed once, even if it is used for more than one field group
    (e.g. MRMS for REFC and RETOP).

    Args:
        vx_config (dict): The verification section of the experiment config (see
            get_obtype_used_by_each_fg_to_verify()).

    Returns:
        list[str]: The obs types used, in the order of get_valid_obtypes().

    Raises:
        ValueError: As for get_obtype_used_by_each_fg_to_verify().
    """
    obtypes_used = set(get_obtype_used_by_each_fg_to_verify(vx_config).values())
    return [obtype for obtype in get_valid_obtypes() if obtype in obtypes_used]
