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


def get_obtype_for_each_valid_fg(vx_config) -> dict[str, str]:
    """Get the obs type for each valid field group, i.e. the one set for it in the
    VX_OBTYPE_BY_FIELD_GROUP setting or, if it has no entry there, its only possible obs type.

    Args:
        vx_config (dict): The verification section of the experiment config.  Its
            VX_OBTYPE_BY_FIELD_GROUP setting gives the obs types of some or all of the valid field
            groups.  It must have an entry for each field group that can be verified against more
            than one obs type (a multi-obs-capable field group).  It may also have entries for some
            or all of the field groups that can be verified against only one obs type.

    Returns:
        dict[str, str]: The obs types, with the valid field groups as keys, in the order of
            get_valid_fgs().

    Raises:
        ValueError: If VX_OBTYPE_BY_FIELD_GROUP sets an obs type that its field group can't be
            verified against, or has no entry for a field group that can be verified against
            more than one obs type.
    """
    obtype_by_fg_setting = vx_config["VX_OBTYPE_BY_FIELD_GROUP"]
    obtype_for_each_valid_fg = {}
    for fg, possible_obtypes in VALID_OBTYPES_BY_VALID_FG.items():
        if fg in obtype_by_fg_setting:
            obtype = obtype_by_fg_setting[fg]
            if obtype not in possible_obtypes:
                raise ValueError(
                    f"VX_OBTYPE_BY_FIELD_GROUP sets the obs type of field group "
                    f"{fg} to {obtype!r}, but {fg} can only be verified against "
                    f"these obs types: {possible_obtypes}")
        elif len(possible_obtypes) == 1:
            obtype = possible_obtypes[0]
        else:
            # The field group can be verified against more than one obs type
            # (i.e. it is a multi-obs-capable field group), but
            # VX_OBTYPE_BY_FIELD_GROUP has no entry for it, so it is not clear
            # which obs type to use.  Since a user config's
            # VX_OBTYPE_BY_FIELD_GROUP is merged with the default, this
            # happens only if config_defaults.yaml lacks a default entry for
            # such a field group.  test_default_obtype_by_fg() in the unit
            # tests catches this case, but the error is also raised here in
            # case the unit tests were not run after config_defaults.yaml or
            # VALID_OBTYPES_BY_VALID_FG was changed.
            raise ValueError(
                f"Field group {fg} can be verified against more than one obs "
                f"type ({possible_obtypes}), but VX_OBTYPE_BY_FIELD_GROUP has no "
                f"entry for it.  Its default entry must be added in "
                f"config_defaults.yaml.")
        obtype_for_each_valid_fg[fg] = obtype
    return obtype_for_each_valid_fg


def get_obtype_used_by_each_fg_to_verify(vx_config) -> dict[str, str]:
    """Get the obs type used by each field group to verify in the experiment (see
    get_obtype_for_each_valid_fg()).

    Args:
        vx_config (dict): The verification section of the experiment config.  Its
            VX_FIELD_GROUPS setting gives the field groups to verify, and its
            VX_OBTYPE_BY_FIELD_GROUP setting their obs types.

    Returns:
        dict[str, str]: The obs types, with the field groups to verify as keys, in the order in
            which the field groups appear in VX_FIELD_GROUPS.

    Raises:
        ValueError: As for get_obtype_for_each_valid_fg().
    """
    fgs_to_verify = vx_config["VX_FIELD_GROUPS"]
    obtype_for_each_valid_fg = get_obtype_for_each_valid_fg(vx_config)
    return {fg: obtype_for_each_valid_fg[fg] for fg in fgs_to_verify}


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
