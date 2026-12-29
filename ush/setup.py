#!/usr/bin/env python3

"""
Read in the configuration YAMLs and prepare a self-consistent
experiment configuration file.
"""

# pylint: disable=too-many-lines, too-many-branches, logging-fstring-interpolation

import datetime
import logging
import os
import re
import sys
from io import StringIO
from pathlib import Path
from textwrap import dedent


from uwtools.api.config import get_yaml_config, validate
from uwtools.api.template import render

from python_utils import (
    check_vx_mask_settings,
    find_duplicate_yaml_keys,
    find_unknown_config_keys,
    get_obtype_for_each_valid_fg,
    get_obtype_used_by_each_fg_to_verify,
    get_obtypes_used_in_expt,
    get_valid_fgs,
    get_valid_obtypes,
    get_wflow_git_info,
    handle_preexisting_path,
)

from set_cycle_and_obs_timeinfo import (
    set_cycle_dates,
    set_fcst_output_times_and_obs_days_all_cycles,
    set_rocoto_cycledefs_for_obs_days,
    check_temporal_consistency_cumul_fields,
    get_obs_retrieve_times_by_day,
)


def load_config_for_setup(ushdir, default_config_path, user_config_path):
    """Load in the default, machine, and user configuration files into
    Python dictionaries. Return the combined experiment dictionary.

    Args:
      ushdir             (str): Path to the ``ush`` directory for the VX workflow
      default_config     (str): Path to ``config_defaults.yaml``
      user_config        (str): Path to the user-provided config YAML (usually named
                                ``config.yaml``)

    Returns:
        The combined, schema-checked experiment Config object.

    Raises:
        FileNotFoundError: If the user-provided configuration file or the machine file does not
                           exist.
        Exception: If (1) the user-provided configuration file cannot be loaded or (2) it contains
                   invalid sections/keys or (3) it does not contain mandatory information or (4)
                   an invalid datetime format is used.
    """
    logger = logging.getLogger(__name__)


    ushdir = Path(ushdir)

    # Load the default and user configs.
    logger.debug(f"Loading config defaults file {default_config_path}")
    default_config = get_yaml_config(default_config_path)
    logger.debug("Read in the following values from config defaults file:\n")
    logger.debug(default_config)

    # PyYAML's loaders (including the one used by uwtools) silently keep only
    # the last occurrence of a key that appears more than once in the same
    # mapping, so check the user config for such keys before loading it.
    if duplicates := find_duplicate_yaml_keys(user_config_path):
        raise ValueError(
            "\n".join(
                [f"The user config file {user_config_path} contains the following duplicate keys:"]
                + [f"  {dup}" for dup in duplicates]
                + [
                    "Only the last occurrence of each of these keys would be used, and the earlier",
                    "ones (with any settings under them) would be ignored.  Remove or combine the",
                    "duplicates.",
                ]
            )
        )
    user_config = get_yaml_config(user_config_path)
    logger.debug(
        f"Read in the following values from YAML config file {user_config}:\n"
    )
    logger.debug(user_config)

    machine = user_config["user"]["MACHINE"].upper()
    user_config["user"]["MACHINE"] = machine

    # Load the machine config file

    machine_file = ushdir / "machine" / f"{machine.lower()}.yaml"

    if not machine_file.exists():
        raise FileNotFoundError(
            dedent(
                f"""
            The machine file {machine_file} does not exist.
            Check that you have specified the correct machine
            ({machine}) in your config file {user_config}"""
            )
        )
    logger.debug(f"Loading machine defaults file {machine_file}")
    machine_config = get_yaml_config(machine_file)


    # Load the rocoto workflow default file
    default_workflow = ushdir.parent / "parm" / "wflow" / "default_workflow.yaml"
    workflow_config = get_yaml_config(default_workflow)

    # Update default config with other loaded config file. Order matters.
    for cfg in (
        workflow_config,
        machine_config,
        user_config,
    ):
        default_config.update_from(cfg)


    # Set the path to the top-level workflow directory
    homedir = Path(__file__).parent.parent.resolve()
    default_config["user"]["HOMEdir"] = str(homedir)

    # Expand out the workflow tasks now that all settings have been applied
    taskgroups = default_config["workflow"]["taskgroups"]
    default_config["rocoto"]["tasks"] = {}
    for taskgroup in taskgroups:
        if "verify_pre.yaml" in taskgroup:
            logger.error("The `verify_pre.yaml` task group has been split into two task groups:")
            logger.error("`get_obs.yaml` and `preprocessing.yaml`.")
            logger.error("Update your config accordingly")
            raise ValueError(f'{taskgroups=}')
        tasks = get_yaml_config(homedir / taskgroup)
        keep = {k: v for k, v in tasks.items() if not re.search(r"^default_*", k)}
        default_config["rocoto"]["tasks"].update(keep)


    # Update one more time in case there are user or machine settings to override the tasks
    for cfg in (machine_config, user_config):
        default_config.update_from(cfg)


    # Special logic if EXPT_BASEDIR is a relative path; see config_defaults.yaml for explanation
    expt_basedir = default_config["workflow"]["EXPT_BASEDIR"]
    if not expt_basedir:
        expt_basedir = homedir.parent / "expt_dirs" / expt_basedir
    elif expt_basedir[0] != "/":
        expt_basedir = homedir.parent / "expt_dirs" / expt_basedir
    default_config["workflow"]["EXPT_BASEDIR"] = str(Path(expt_basedir).resolve())

    return default_config

def check_for_obsolete_settings(cfg):
    # pylint: disable=too-many-statements
    """Check the experiment config for obsolete settings, i.e. settings that have been renamed,
    moved to another section, or removed.

    Each obsolete setting found is reported with what to use instead, if anything.  All of them
    are reported together, so that they can be fixed at once.

    Args:
        cfg (uwtools.api.config.YAMLConfig): The experiment config.

    Raises:
        KeyError: If the config contains obsolete settings.  The messages that describe them
                  are logged before the exception is raised.
    """
    logger = logging.getLogger(__name__)

    msg=''
    if bad:=cfg.get("global"):
        msg+=f"Config file contains invalid key `global`:\n{bad}\n"
        msg+="The `global` section has been renamed to `ensemble`"
    # VX_TASKS and the tools' TASKS settings have been renamed to VX_NPROCS and NPROCS.
    if "VX_TASKS" in (cfg.get("verification") or {}):
        msg+="verification:VX_TASKS has been renamed to verification:VX_NPROCS\n"
    # VX_MASK has been renamed to VX_MASKS.
    if "VX_MASK" in (cfg.get("verification") or {}):
        msg+="verification:VX_MASK has been renamed to verification:VX_MASKS\n"
    # VX_OBTYPE_SFC_UPA has been replaced by VX_OBTYPE_BY_FIELD_GROUP.
    if "VX_OBTYPE_SFC_UPA" in (cfg.get("verification") or {}):
        msg+="verification:VX_OBTYPE_SFC_UPA has been replaced by\n"
        msg+="verification:VX_OBTYPE_BY_FIELD_GROUP; e.g. replace\n"
        msg+="  VX_OBTYPE_SFC_UPA: GDAS\n"
        msg+="with\n"
        msg+="  VX_OBTYPE_BY_FIELD_GROUP:\n"
        msg+="    SFC: GDAS\n"
        msg+="    UPA: GDAS\n"
    # METPLUS_CONF has been renamed to METPLUS_PARMdir.
    if "METPLUS_CONF" in (cfg.get("user") or {}):
        msg+="user:METPLUS_CONF has been renamed to user:METPLUS_PARMdir\n"
    for section, sect_cfg in cfg.items():
        if isinstance(sect_cfg, dict) and "TASKS" in sect_cfg:
            msg+=f"{section}:TASKS has been renamed to {section}:NPROCS\n"
    # The tasks_per_node settings have been removed: the number of processes per node
    # (Rocoto's ppn) of a tool's jobs is now always that tool's NPROCS setting (or 1 for
    # tasks that run a single process).
    for section, sect_cfg in cfg.items():
        if isinstance(sect_cfg, dict) and isinstance(sect_cfg.get("execution"), dict) \
                and "tasks_per_node" in sect_cfg["execution"]:
            msg+=f"{section}:execution:tasks_per_node has been removed; the number of processes\n"
            msg+="per node of a tool's jobs is now always the tool's NPROCS setting (or 1 for\n"
            msg+="tasks that run a single process); remove this setting\n"
    if ex:=cfg.get("verification_resources").get("execution"):
        if bad:=ex.get("point2grid"):
            msg+=f"verification_resources:execution contains invalid key `point2grid`:\n{bad}\n"
            msg+="these variables for this task have moved to top-level `point2grid` section"
        if bad:=ex.get("regriddataplane"):
            msg+=f"verification_resources:execution contains invalid key `regriddataplane`:\n{bad}"
            msg+="these variables for this task moved to top-level `regriddataplane` section \n"
        if bad:=ex.get("mode"):
            msg+=f"verification_resources:execution contains invalid key `mode`:\n{bad}\n"
            msg+="these variables for this task have been moved to top-level `mode` section\n"
        if bad:=ex.get("pb2nc"):
            msg+=f"verification_resources:execution contains invalid key `pb2nc`:\n{bad}\n"
            msg+="these variables for this task have been moved to top-level `pb2nc` section\n"
        if bad:=ex.get("deterministic"):
            msg+=f"verification_resources:execution contains invalid key `deterministic`:\n{bad}\n"
            if bad.get("gridstat"):
                msg+="gridstat settings have been moved to top-level `gridstat` section\n"
            if bad.get("pointstat"):
                msg+="pointstat settings have been moved to top-level `pointstat` section\n"
            if unknown:=[key for key in bad if key not in ("gridstat", "pointstat")]:
                msg+="verification_resources:execution:deterministic has unknown key(s) "
                msg+=f"{unknown}\n"
                msg+="see config_defaults.yaml for valid settings\n"
        if bad:=ex.get("ensemble"):
            if bad.get("genensprod"):
                msg+="verification_resources:execution:ensemble contains invalid key `genensprod`\n"
                msg+="These settings have been moved to top-level `genensprod` section\n"
            if bad.get("ensemblestat"):
                msg+="verification_resources:execution:ensemble has invalid key `ensemblestat`\n"
                msg+="These settings have been moved to top-level `ensemblestat` section\n"
            if bad.get("gridstat"):
                msg+="verification_resources:execution:ensemble contains invalid key `gridstat`\n"
                msg+="These settings have been moved to top-level `gridstat_ensmean` and "
                msg+="`gridstat_ensprob` sections\n"
            if bad.get("pointstat"):
                msg+="verification_resources:execution:ensemble contains invalid key `pointstat`\n"
                msg+="These settings have been moved to top-level `pointstat_ensmean` and "
                msg+="`pointstat_ensprob` sections\n"
            known_keys = ("genensprod", "ensemblestat", "gridstat", "pointstat")
            if unknown:=[key for key in bad if key not in known_keys]:
                msg+=f"verification_resources:execution:ensemble has unknown key(s) {unknown}\n"
                msg+="see config_defaults.yaml for valid settings\n"
    if bt:=cfg.get("platform").get("BEST_TRACK"):
        msg+=f"Config file contains invalid key `platform: BEST_TRACK`:\n{bt}\n"
        msg+="The variable `BEST_TRACK` has been renamed to `BEST_TRACK_DIR`\n"
    # Platform settings from the SRW App that have been removed, since nothing
    # in the workflow used them.
    for key in ("QUEUE_FCST", "PARTITION_FCST",
                "FIXaer", "FIXgsm", "FIXlut", "FIXorg", "FIXsfc", "FIXshp",
                "TEST_EXTRN_MDL_SOURCE_BASEDIR", "TEST_ALT_EXTRN_MDL_SYSBASEDIR_ICS",
                "TEST_ALT_EXTRN_MDL_SYSBASEDIR_LBCS", "EXTRN_MDL_DATA_STORES"):
        if key in cfg.get("platform"):
            msg+=f"platform:{key} has been removed (it was not used); remove this setting\n"
    # The grid spacing of the Gaussian smoothers is now a single setting, since it is always
    # that of the forecast grid.
    for path, sect_cfg in (("ensemble:NMEP", (cfg.get("ensemble") or {}).get("NMEP")),
                           ("ensemble:EAS", (cfg.get("ensemble") or {}).get("EAS")),
                           ("regriddataplane", cfg.get("regriddataplane"))):
        if isinstance(sect_cfg, dict) and "GAUSSIAN_DX" in sect_cfg:
            msg+=f"{path}:GAUSSIAN_DX has been replaced by workflow:FCST_GRID_DX (the forecast\n"
            msg+="grid spacing, in km, used by all the Gaussian smoothers); remove this setting\n"
    if vf:=cfg.get("verification"):
        if bad:=vf.get("FCST_SUBDIR_TEMPLATE"):
            msg+=f"verification: contains deprecated key `FCST_SUBDIR_TEMPLATE`:\n{bad}\n"
            msg+="Prepend this value to `FCST_FN_TEMPLATE` to restore previous functionality\n"
    if msg:
        logger.critical("The following problems with your config must be fixed:")
        logger.critical(msg)
        raise KeyError("Invalid key(s) found in config.yaml file; see above messages for details")


# The smoothing methods (MET interp/regrid methods) that apply a Gaussian smoother, and so need
# the grid spacing (workflow.FCST_GRID_DX).
GAUSSIAN_METHODS = ("GAUSSIAN", "MAXGAUSS")


def check_fcst_grid_dx(cfg, genensprod_in_wflow, regriddataplane_in_wflow):
    """Check that workflow.FCST_GRID_DX is set if any Gaussian smoother in the workflow uses it.

    MET's Gaussian smoothers convert their radius (in km) to grid points by dividing it by the
    grid spacing.  FCST_GRID_DX has no default, so that a smoother is never silently set up for
    the wrong grid.  It is needed by:

    - NMEP, if ensemble.NMEP.FLAG_NMEP is true and its METHOD is GAUSSIAN or MAXGAUSS
    - EAS, if ensemble.EAS.FLAG_EAS is true (MET always smooths EAS)
    - RegridDataPlane, if regriddataplane.REGRID_METHOD is GAUSSIAN or MAXGAUSS

    NMEP and EAS count only if the workflow has GenEnsProd tasks, and RegridDataPlane only if it
    has the RegridDataPlane task.

    Args:
        cfg (dict): The experiment config.
        genensprod_in_wflow (bool): Whether the workflow contains GenEnsProd tasks.
        regriddataplane_in_wflow (bool): Whether the workflow contains the RegridDataPlane task.

    Raises:
        ValueError: If FCST_GRID_DX is needed but not set, or is set but not a positive number.
    """
    dx = cfg["workflow"].get("FCST_GRID_DX")
    if dx is not None and (isinstance(dx, bool) or not isinstance(dx, (int, float)) or dx <= 0):
        raise ValueError(f"workflow:FCST_GRID_DX must be a positive number (in km); got {dx!r}")

    users = []
    if genensprod_in_wflow:
        enscfg = cfg["ensemble"]
        nmep = enscfg["NMEP"]
        if nmep["FLAG_NMEP"] and str(nmep["METHOD"]).upper() in GAUSSIAN_METHODS:
            users.append(f"ensemble:NMEP (FLAG_NMEP is true and METHOD is {nmep['METHOD']})")
        if enscfg["EAS"]["FLAG_EAS"]:
            users.append("ensemble:EAS (FLAG_EAS is true; MET always smooths EAS)")
    if regriddataplane_in_wflow:
        method = cfg["regriddataplane"]["REGRID_METHOD"]
        if str(method).upper() in GAUSSIAN_METHODS:
            users.append(f"regriddataplane (REGRID_METHOD is {method})")
    if users and dx is None:
        raise ValueError(
            "workflow:FCST_GRID_DX (the grid spacing of the forecast grid, in km) must be set,\n"
            "since these Gaussian smoothers use it:\n  " + "\n  ".join(users) + "\n"
            "MET's smoothers convert their GAUSSIAN_RADIUS (in km) to grid points by dividing it\n"
            "by FCST_GRID_DX; it has no default so that they are never set up for the wrong grid.")


# Paths of the keys that check_for_unknown_keys() accepts in the user config,
# with everything under them, although config_defaults.yaml doesn't define
# them:
#
# - rocoto: the Rocoto settings, which may include any task or Rocoto
#   setting.  uwtools checks them against its Rocoto schema when it writes
#   the workflow XML file (in generate_wflow.py).
UNKNOWN_KEY_CHECK_FREE_FORM_PATHS = (
    "rocoto",
)

# Names of the keys whose contents check_for_unknown_keys() doesn't check,
# wherever config_defaults.yaml (or the machine file) defines them:
#
# - fields: the definitions of the fields to verify, in field groups (e.g.
#   fields.APCP) whose names and entries the user chooses.
#
# - conf: METplus settings that are written directly to the end of a
#   METplus configuration file (e.g. genensprod.conf), whose names are those
#   of METplus, not of the workflow.
UNKNOWN_KEY_CHECK_FREE_FORM_KEYS = ("fields", "conf")


def check_for_unknown_keys(user_config_path, default_config_path, machine_file):
    """Check that every key in the user config is a workflow setting.

    A key in the user config is a workflow setting if the default config or the machine file
    defines a key with the same path (e.g. ``verification.VX_FIELD_GROUPS``), with the exceptions
    in ``UNKNOWN_KEY_CHECK_FREE_FORM_PATHS`` and ``UNKNOWN_KEY_CHECK_FREE_FORM_KEYS`` (see
    ``find_unknown_config_keys()`` in ``python_utils/unknown_config_keys.py``).  A key that is not a
    workflow setting is not read by any part of the workflow, so it would be silently ignored;
    it is most likely misspelled or in the wrong section.  This function raises a ValueError
    that lists all such keys.

    Args:
        user_config_path (str or Path): Path to the user config file.
        default_config_path (str or Path): Path to the default config file
            (``config_defaults.yaml``).
        machine_file (str or Path): Path to the machine file of the user's machine.

    Raises:
        ValueError: If the user config contains keys that are not workflow settings.  The
                    message lists them.
    """
    ref_config = get_yaml_config(default_config_path)
    ref_config.update_from(get_yaml_config(machine_file))
    unknown_keys = find_unknown_config_keys(
        get_yaml_config(user_config_path).data,
        ref_config.data,
        UNKNOWN_KEY_CHECK_FREE_FORM_PATHS,
        UNKNOWN_KEY_CHECK_FREE_FORM_KEYS,
    )
    if unknown_keys:
        raise ValueError(
            "\n".join(
                [
                    f"The user config file {user_config_path} contains the following keys,",
                    "which are not workflow settings (they are not defined in the default",
                    f"config file {default_config_path} or in the machine file",
                    f"{machine_file}):",
                ]
                + [f"  {key}" for key in unknown_keys]
                + [
                    "These keys would be ignored.  Check the spelling of each key and the",
                    "section it is in.",
                ]
            )
        )


def check_config_against_schema(expt_config, ushdir, stage):
    """Validate the experiment config, without its ``rocoto`` section, against the schema in
    ``experiment.jsonschema``.

    If the config is not valid, the uwtools validate() function logs each error found (the
    setting and why its value is not valid), and this function logs an error message and exits
    with status 1.

    Args:
        expt_config (uwtools.api.config.YAMLConfig): The experiment config.
        ushdir (str or Path): Path to the ``ush`` directory, which contains the schema file.
        stage (str): When the validation is done (e.g. ``"before the settings are used"``),
            included in the error message.
    """
    # Make a separate copy of the YAMLConfig object containing the experiment
    # configuration so that it can be changed without affecting expt_config
    # (since below, the rocoto: section is removed).
    config_to_validate = get_yaml_config(config=expt_config.data)
    # Remove the rocoto: section from the copy, because the schema does not
    # cover it (uwtools checks it against its own Rocoto schema when it
    # writes the workflow XML file).
    del config_to_validate["rocoto"]
    schema = Path(ushdir) / "experiment.jsonschema"
    # Use uwtools's validate() function to validate the config against the
    # schema.  Exit experiment generation if validation fails.
    if not validate(schema_file=schema, config_data=config_to_validate):
        logging.error(f"Experiment configuration is not valid against schema ({stage})")
        sys.exit(1)


def setup(ushdir, user_config_fn="config.yaml", debug: bool = False):
    # pylint: disable=too-many-statements
    """Validates user-provided configuration settings and derives
    a secondary set of parameters needed to configure a Rocoto-based verification
    workflow. The secondary parameters are derived from a set of required
    parameters defined in ``config_defaults.yaml``, a user-provided
    configuration file (e.g., ``config.yaml``), or a YAML machine file.

    A set of global variable definitions is saved to the experiment
    directory as a bash configure file that is sourced by scripts at run
    time.

    Args:
        ushdir          (str): The full path of the ``ush/`` directory where this script
                               (``setup.py``) is located
        user_config_fn  (str): The name of a user-provided configuration YAML (usually
                               ``config.yaml``)
        debug          (bool): Enable extra output for debugging

    Returns:
        None

    Raises:
        ValueError: If checked configuration values are invalid (e.g., forecast length,
                    ``EXPTDIR`` path)
        FileExistsError: If ``EXPTDIR`` already exists, and ``PREEXISTING_DIR_METHOD`` is not
                         set to a compatible handling method
        FileNotFoundError: If the path to a particular file does not exist or if the file itself
                           does not exist at the expected path
        KeyError: If an invalid value is provided (i.e., for ``GRID_GEN_METHOD``)
    """

    logger = logging.getLogger(__name__)

    # print message
    logger.info(
        f"""
        ========================================================================
        Starting function setup() in \"{os.path.basename(__file__)}\"...
        ========================================================================"""
    )

    # Create a dictionary of config options from defaults, machine, and
    # user config files.
    default_config_fp = os.path.join(ushdir, "config_defaults.yaml")
    user_config_fp = os.path.join(ushdir, user_config_fn)
    expt_config = load_config_for_setup(ushdir, default_config_fp, user_config_fp)

    # verification_resources.execution.nodes (the number of nodes for each job) is not a
    # user setting: it is set here, rather than in config_defaults.yaml, so that it cannot
    # be changed in config.yaml.  It must be 1 because the parallel processes of each job
    # are started with Python's multiprocessing module (multiprocessing.Pool), which does
    # not support running processes on more than one node: all processes it starts run on
    # the node on which the job's script runs, so any other nodes allocated to the job
    # would sit idle.  It is kept as a variable (used in the rocoto task templates in
    # parm/wflow) for possible future support of multi-node jobs.  It must be set before
    # the first call to dereference() below, which renders these templates.
    ex = expt_config["verification_resources"]["execution"]
    if "nodes" in ex:
        raise ValueError(
            f"verification_resources:execution:nodes is set (to {ex['nodes']}) in the "
            "user or machine config, but it is not a user setting (each job runs on one "
            "node); remove it")
    ex["nodes"] = 1

    # Update ush path
    expt_config["user"].update({"USHdir": ushdir,})
    expt_config.dereference(
        context={
            "today": datetime.date.today(),
            "timedelta": datetime.timedelta,
            **expt_config,
            }
        )

    # Check for settings that have been renamed, moved or removed.
    check_for_obsolete_settings(expt_config)

    # Check that every key in the user config is a workflow setting.  This is
    # done after check_for_obsolete_settings() so that settings that have been
    # renamed or removed get the more specific messages printed there.
    machine_file = Path(ushdir) / "machine" / f"{expt_config['user']['MACHINE'].lower()}.yaml"
    check_for_unknown_keys(user_config_fp, default_config_fp, machine_file)

    # Validate the config against the schema before any of its settings are
    # used, so that an invalid value (e.g. a quoted boolean such as "false",
    # which Python treats as true) is reported here rather than causing a
    # misleading error or wrong behavior later.  The config is validated
    # again at the end of this function, after it has been modified.
    check_config_against_schema(expt_config, ushdir, "before the settings are used")

    #
    # -----------------------------------------------------------------------
    #
    # Validate the experiment configuration starting with the workflow,
    # then in rough order of the tasks in the workflow
    #
    # -----------------------------------------------------------------------
    #

    # Workflow
    workflow_config = expt_config["workflow"]

    workflow_id = workflow_config["WORKFLOW_ID"]
    logger.info(f"""WORKFLOW ID = {workflow_id}""")

    debug = workflow_config["DEBUG"]
    if debug:
        logger.info(
            """
            Setting VERBOSE to \"True\" because DEBUG has been set to \"True\"..."""
        )
        workflow_config["VERBOSE"] = True

    # The forecast length (in integer hours) cannot contain more than 3 characters.
    fcst_len_hrs_max = 999
    fcst_len_hrs = workflow_config["FCST_LEN_HRS"]
    if fcst_len_hrs > fcst_len_hrs_max:
        raise ValueError(
            f"""
            Forecast length is greater than maximum allowed length:
              FCST_LEN_HRS = {fcst_len_hrs}
              fcst_len_hrs_max = {fcst_len_hrs_max}"""
        )

    #
    # -----------------------------------------------------------------------
    #
    # Set the full path to the experiment directory.  Then check if it already
    # exists and if so, deal with it as specified by PREEXISTING_DIR_METHOD.
    #
    # -----------------------------------------------------------------------
    #

    # Update some paths that include EXPTDIR and EXPT_BASEDIR
    expt_config.dereference()
    exptdir = workflow_config["EXPTDIR"]
    preexisting_dir_method = workflow_config["PREEXISTING_DIR_METHOD"]
    try:
        handle_preexisting_path(exptdir, preexisting_dir_method)
    except ValueError:
        logger.exception(
            f"""
            Check that the following values are valid:
            EXPTDIR {exptdir}
            PREEXISTING_DIR_METHOD {preexisting_dir_method}
            """
        )
        raise
    except FileExistsError:
        errmsg = dedent(
            f"""
            EXPTDIR ({exptdir}) exists, and PREEXISTING_DIR_METHOD = {preexisting_dir_method}

            To ignore this error, delete the directory, or set
            PREEXISTING_DIR_METHOD = delete, or
            PREEXISTING_DIR_METHOD = rename
            in your config file.
            """
        )
        raise FileExistsError(errmsg) from None

    #
    # -----------------------------------------------------------------------
    #
    # Set cron table entry for relaunching the workflow if
    # USE_CRON_TO_RELAUNCH is set to True.
    #
    # -----------------------------------------------------------------------
    #
    if workflow_config["USE_CRON_TO_RELAUNCH"]:
        intvl_mnts = workflow_config["CRON_RELAUNCH_INTVL_MNTS"]
        launch_script_fn = workflow_config["WFLOW_LAUNCH_SCRIPT_FN"]
        launch_log_fn = workflow_config["WFLOW_LAUNCH_LOG_FN"]
        workflow_config["CRONTAB_LINE"] = (
            f"""*/{intvl_mnts} * * * * cd {exptdir} && """
            f"""./{launch_script_fn} --called_from_cron="True" >> ./{launch_log_fn} 2>&1"""
        )
    #
    # -----------------------------------------------------------------------
    #
    # Check user settings against platform settings
    #
    # -----------------------------------------------------------------------
    #

    # Before setting task flags, ensure we don't have any invalid rocoto tasks
    # (e.g. metatasks with no tasks, tasks with no associated commands)
    clean_rocoto_dict(expt_config["rocoto"]["tasks"])

    rocoto_config = expt_config["rocoto"]
    rocoto_tasks = rocoto_config["tasks"]

    # A batch system account is specified
    if expt_config["platform"]["WORKFLOW_MANAGER"] != "":
        if not expt_config["user"]["ACCOUNT"]:
            raise ValueError(
                dedent(
                    f"""
                  ACCOUNT must be specified in config or machine file if using a workflow manager.
                  WORKFLOW_MANAGER = {expt_config["platform"].get("WORKFLOW_MANAGER")}\n"""
                )
            )

    # MET and METPLUS directories must be specified
    if not expt_config["platform"]["MET_INSTALL_DIR"]:
        raise ValueError("MET_INSTALL_DIR must be specified in config or machine file.")
    if not expt_config["platform"]["METPLUS_ROOT"]:
        raise ValueError("METPLUS_ROOT must be specified in config or machine file.")

    # Check the verification mask settings, and try to find the full path to
    # the file for each mask in VX_MASKS.  We do this here so that if there is
    # a problem with a given mask (e.g. its file is missing, or a directory
    # contains both a .poly and a .nc file for it), it is reported during
    # experiment generation rather than later when a verification task runs.
    # If the workflow contains MODE tasks, also warn if MODE will ignore some
    # of the masks (MODE takes at most one grid and one mask file).
    check_vx_mask_settings(
        expt_config,
        mode_tasks_in_wflow=rocoto_tasks_contain(rocoto_tasks, "task_run_MODE_"))

    def _remove_tag(tasks, tag, only_if_empty=False):
        """Remove the given XML tag from all the tasks in the workflow, or, if only_if_empty is
        True, only from the tasks in which its value is empty"""

        if not isinstance(tasks, dict):
            return
        # Loop through all the key-value pairs in the "tasks" dictionary and
        # consider only those keys that start with "task_" or "metatask_"
        # (since any others, e.g. a metatask's "var", do not represent tasks).
        # For a task, the value is a dict containing rocoto's settings for that
        # task; for a metatask, it is a dict containing the metatask's "var"
        # and the tasks and metatasks in it, which are processed by calling
        # this function on it.
        for key, value in tasks.items():
            key_type = key.split("_", maxsplit=1)[0]
            if key_type == "task":
                if not only_if_empty or not value.get(tag):
                    value.pop(tag, None)
            elif key_type == "metatask":
                _remove_tag(value, tag, only_if_empty)

    # Remove all memory tags for platforms that do not support them
    remove_memory = expt_config["platform"]["REMOVE_MEMORY"]
    if remove_memory:
        _remove_tag(rocoto_tasks, "memory")

    # Remove partition tags that should not be passed to the batch scheduler.
    #
    # Partitions are a Slurm concept, so if the scheduler is not Slurm (e.g.
    # PBS Pro on Derecho), remove the partition tags from all the tasks and
    # log a message saying that partitions are not used.  If, for a non-Slurm
    # scheduler, the machine file or the user config sets any partitions
    # anyway (e.g. by mistake), also log a warning listing them as ignored.
    #
    # If the scheduler is Slurm, remove the partition tag from each task whose
    # partition is not set on this machine.  In the workflow YAML files in
    # parm/wflow, each task's partition is a Jinja expression that evaluates
    # to an empty string in that case, e.g.
    #
    #   partition: '{{ "&PARTITION_HPSS;" if platform.get("PARTITION_HPSS") }}'
    #
    # evaluates to
    #
    #   partition: ''
    #
    # if PARTITION_HPSS is not set.  Left in place, this would be written to
    # the XML as an empty element, i.e.
    #
    #   <partition></partition>
    #
    # with unpredictable consequences.
    sched = expt_config["platform"]["SCHED"]
    if sched != "slurm":
        logger.info(
            f"The scheduler (platform.SCHED) is {sched!r}, not 'slurm', so partitions are not used."
        )
        # Create a dictionary containing those PARTITION_... settings under
        # platform: in the experiment config that are not set to empty strings.
        partitions_set = {
            key: value
            for key, value in expt_config["platform"].items()
            if key.startswith("PARTITION_") and value
        }
        if partitions_set:
            ignored = "\n".join(
                f"  platform.{key}: {value}" for key, value in partitions_set.items()
            )
            logger.warning(
                f"The scheduler (platform.SCHED) is {sched!r}, not 'slurm', so the following "
                f"partition settings are ignored:\n{ignored}"
            )
        _remove_tag(rocoto_tasks, "partition")
    else:
        # If the scheduler is Slurm, remove the partition key from the rocoto
        # settings of each task whose partition is an empty string.
        _remove_tag(rocoto_tasks, "partition", only_if_empty=True)

    date_first_cycl = workflow_config["DATE_FIRST_CYCL"]
    date_last_cycl = workflow_config["DATE_LAST_CYCL"]
    incr_cycl_freq = workflow_config["INCR_CYCL_FREQ"]

    date_first_cycl_dt = datetime.datetime.strptime(date_first_cycl, "%Y%m%d%H")
    date_last_cycl_dt = datetime.datetime.strptime(date_last_cycl, "%Y%m%d%H")
    cycl_intvl_dt = datetime.timedelta(hours=incr_cycl_freq)
    fcst_len_dt = datetime.timedelta(hours=fcst_len_hrs)
    #
    # -----------------------------------------------------------------------
    #
    # Set some variables needed for running checks on and creating new
    # (derived) configuration variables for the verification.
    #
    # -----------------------------------------------------------------------
    #
    vx_config = expt_config["verification"]

    # Complete VX_OBTYPE_BY_FIELD_GROUP so that it has an entry for every
    # valid field group, not just the multi-obs-capable ones (those that can
    # be verified against more than one obs type) and not just the ones to
    # verify in this experiment.  Its existing entries are kept as they are
    # (after being checked), and an entry is added for each field group that
    # has none, giving it that field group's only possible obs type (see
    # python_utils/vx_field_groups.py).  This lets the workflow YAML files,
    # which are rendered at the end of this function, look up the obs type
    # of any field group to verify.
    vx_config["VX_OBTYPE_BY_FIELD_GROUP"] = get_obtype_for_each_valid_fg(vx_config)

    vx_fcst_output_intvl_hrs = vx_config["VX_FCST_OUTPUT_INTVL_HRS"]
    vx_fcst_output_intvl_dt = datetime.timedelta(hours=vx_fcst_output_intvl_hrs)

    # Generate a list containing the starting times of the cycles.
    cycle_start_times = set_cycle_dates(
        date_first_cycl_dt, date_last_cycl_dt, cycl_intvl_dt, return_type="datetime"
    )

    # Call function that runs the consistency checks on the vx parameters.
    vx_config, _ = check_temporal_consistency_cumul_fields(
        vx_config, cycle_start_times, fcst_len_dt, vx_fcst_output_intvl_dt
    )

    vx_fcst_output_intvl_hrs = vx_config.get("VX_FCST_OUTPUT_INTVL_HRS")

    # To enable arithmetic with dates and times, convert various time
    # intervals from integer to datetime.timedelta objects.
    fcst_len_dt = datetime.timedelta(hours=fcst_len_hrs)
    vx_fcst_output_intvl_dt = datetime.timedelta(hours=vx_fcst_output_intvl_hrs)

    # Checks for consistency in ensemble settings
    ens_config = expt_config["ensemble"]
    do_ensemble = ens_config["DO_ENSEMBLE"]

    nummems = int(ens_config.get("NUM_ENS_MEMBERS"))
    if nummems < 1:
        raise ValueError(f"NUM_ENS_MEMBERS ({nummems}) must be > 0; set to 1 for deterministic vx")
    if do_ensemble and nummems < 2:
        raise ValueError(f"NUM_ENS_MEMBERS ({nummems}) must be > 1 if DO_ENSEMBLE=True")
    if not do_ensemble and nummems > 1:
        raise ValueError(f"NUM_ENS_MEMBERS ({nummems}) can not be > 1 if DO_ENSEMBLE=False")
    nbins = int(ens_config["NUM_ENS_BINS"])
    if do_ensemble and nbins < 2:
        raise ValueError(f"NUM_ENS_BINS ({nbins}) must be > 1 for ensemble probability binning")
    ensmem_indx_min = int(ens_config["ENSMEM_INDX_MIN"])
    ensmem_indx_max = int(ens_config["ENSMEM_INDX_MAX"])
    if ensmem_indx_min < 0:
        raise ValueError(f"ENSMEM_INDX_MIN ({ensmem_indx_min}) must be >= 0")
    if ensmem_indx_max != ensmem_indx_min + nummems - 1:
        raise ValueError(
            f"ENSMEM_INDX_MAX ({ensmem_indx_max}) must equal ENSMEM_INDX_MIN + NUM_ENS_MEMBERS - 1 "
            f"({ensmem_indx_min} + {nummems} - 1 = {ensmem_indx_min + nummems - 1}); "
            "ENSMEM_INDX_MAX is calculated automatically, so it does not need to be set"
        )

    #
    # If FCST_FN_TEMPLATE is a string, make it a list of strings, one entry per ensemble member.
    # If a list, ensure it's the same length as the specified ensemble size
    #
    fns = vx_config.get("FCST_FN_TEMPLATE")
    if isinstance(fns, str):
        fns = [fns]
    if isinstance(fns, list):
        # If list is len==1, make it len==nummems
        if len(fns) == 1:
            fns = fns * nummems
        elif len(fns) != nummems:
            logger.error(f"NUM_ENS_MEMBERS={nummems}\nFCST_FN_TEMPLATE={fns}")
            raise ValueError("Number of entries in FCST_FN_TEMPLATE must equal number of members!")
    else:
        raise TypeError(f"Invalid FCST_FN_TEMPLATE entry type {type(fns)}: {fns}")

    #
    # Ensure that ENS_TIME_LAG_HRS has exactly one entry per ensemble member, for members
    # ENSMEM_INDX_MIN through ENSMEM_INDX_MAX (in that order).
    #
    time_lags = ens_config["ENS_TIME_LAG_HRS"]
    if not isinstance(time_lags, list):
        raise TypeError(f"ENS_TIME_LAG_HRS must be a list; got {type(time_lags)}: {time_lags}")
    if len(time_lags) != nummems:
        raise ValueError(
            f"ENS_TIME_LAG_HRS has {len(time_lags)} entries but must have exactly one entry per "
            f"ensemble member, i.e. NUM_ENS_MEMBERS = {nummems} entries (for members "
            f"{ensmem_indx_min} through {ensmem_indx_max}):\n  {time_lags = }"
        )

    # Update dictionary with modified settings
    ens_config["NUM_ENS_MEMBERS"] = nummems
    vx_config["FCST_FN_TEMPLATE"] = fns

    #
    # -----------------------------------------------------------------------
    #
    # Generate a list of forecast output times and a list of obs days (i.e.
    # days on which observations are needed to perform verification because
    # there is forecast output on those days) over all cycles, both for
    # instantaneous fields (e.g. T2m, REFC, RETOP) and for cumulative ones
    # (e.g. APCP).  Then add these lists to the dictionary containing workflow
    # configuration variables.  These will be needed in generating the ROCOTO
    # XML.
    #
    # -----------------------------------------------------------------------
    #
    (
        fcst_output_times_all_cycles,
        obs_days_all_cycles,
    ) = set_fcst_output_times_and_obs_days_all_cycles(
        cycle_start_times, fcst_len_dt, vx_fcst_output_intvl_dt
    )

    workflow_config["OBS_DAYS_ALL_CYCLES_INST"] = obs_days_all_cycles["inst"]
    workflow_config["OBS_DAYS_ALL_CYCLES_CUMUL"] = obs_days_all_cycles["cumul"]
    #
    # -----------------------------------------------------------------------
    #
    # Generate lists of ROCOTO cycledef strings corresonding to the obs days
    # for instantaneous fields and those for cumulative ones.  Then save the
    # lists of cycledefs in the dictionary containing values needed to
    # construct the ROCOTO XML.
    #
    # -----------------------------------------------------------------------
    #

    cycledefs_obs_days_inst = set_rocoto_cycledefs_for_obs_days(
        obs_days_all_cycles["inst"]
    )
    for spec in cycledefs_obs_days_inst:
        rocoto_config["cycledef"].append({
            "attrs": {"group": "cycledefs_obs_days_inst"},
            "spec": spec,
            })

    cycledefs_obs_days_cumul = set_rocoto_cycledefs_for_obs_days(
        obs_days_all_cycles["cumul"]
    )
    for spec in cycledefs_obs_days_cumul:
        rocoto_config["cycledef"].append({
            "attrs": {"group": "cycledefs_obs_days_cumul"},
            "spec": spec,
            })
    #
    # -----------------------------------------------------------------------
    #
    # Generate dictionary of dictionaries that, for each combination of obs
    # type needed and obs day, contains a string list of the times at which
    # that type of observation is needed on that day.  The elements of each
    # list are formatted as 'YYYYMMDDHH'.  This information is used by the
    # day-based get_obs tasks in the workflow to get obs only at those times
    # at which they are needed (as opposed to for the whole day).
    #
    # -----------------------------------------------------------------------
    #
    obs_retrieve_times_by_day = get_obs_retrieve_times_by_day(
        vx_config,
        cycle_start_times,
        fcst_len_dt,
        fcst_output_times_all_cycles,
        obs_days_all_cycles,
    )

    for obtype, obs_days_dict in obs_retrieve_times_by_day.items():
        for obs_day, obs_retrieve_times in obs_days_dict.items():
            array_name = "_".join(["OBS_RETRIEVE_TIMES", obtype, obs_day])
            vx_config[array_name] = obs_retrieve_times
    expt_config["verification"] = vx_config
    #
    # -----------------------------------------------------------------------
    #
    # Remove all verification (meta)tasks which are not needed for the specified
    # list of verification field groups.
    # Note that if the metatask specification depends on the field group, it
    # does not need to be listed here because those metatasks will be removed
    # later by clean_rocoto_dict()
    #
    # -----------------------------------------------------------------------
    #
    # Get the valid field groups (fgs) and the valid obs types (see
    # python_utils/vx_field_groups.py).
    valid_fgs = get_valid_fgs()
    valid_obtypes = get_valid_obtypes()

    # Set the Rocoto (meta)tasks needed by each valid obs type.  Currently,
    # these consist of the obs type's retrieval and obs preprocessing tasks.
    # These tasks will be excluded from the workflow if the obs type is not
    # used.
    metatasks_for_each_valid_obtype = {}
    for obtype in valid_obtypes:
        if obtype == "CCPA":
            metatasks = ["task_get_obs_ccpa",
                         "metatask_PcpCombine_APCP_all_accums_obs_CCPA"]
        elif obtype == "NOHRSC":
            metatasks = ["task_get_obs_nohrsc",
                         "metatask_PcpCombine_ASNOW_all_accums_obs_NOHRSC"]
        elif obtype == "MRMS":
            metatasks = ["task_get_obs_mrms"]
        elif obtype == "NDAS":
            metatasks = ["task_get_obs_ndas", "task_run_MET_Pb2nc_obs_NDAS"]
        elif obtype == "GDAS":
            metatasks = ["task_get_obs_gdas", "task_run_MET_Pb2nc_obs_GDAS"]
        elif obtype == "AERONET":
            metatasks = ["task_get_obs_aeronet"]
        elif obtype == "AIRNOW":
            metatasks = ["task_get_obs_airnow"]
        elif obtype == "GOESAOD":
            metatasks = ["task_get_obs_goes_aod", "task_run_MET_Point2Grid_GOESAOD"]
        elif obtype == "GOESADP":
            metatasks = ["task_get_obs_goes_adp", "task_run_MET_Point2Grid_GOESAOD"]
        else:
            raise ValueError(
                "A list of (meta)tasks has not been specified for the "
                f"following valid obs type: {obtype}")
        metatasks_for_each_valid_obtype[obtype] = metatasks

    # Set the Rocoto (meta)tasks needed by each valid field group.  These
    # consist of
    # the field group's forecast preprocessing and verification tasks (which
    # are the same regardless of the obs type the field group is verified
    # against).  A (meta)task that verifies more than one field group (e.g.
    # REFC and RETOP) is listed under each of them.  An empty list means that
    # the field group has no (meta)tasks other than those of its obs types and
    # those that clean_rocoto_dict() removes.  The (meta)tasks of a given field
    # group are removed from the workflow if that field group is not to be
    # verified, unless a field group to verify also needs them (e.g. if REFC
    # is to be verified but RETOP not, then all (meta)tasks common to both are
    # kept in the workflow).
    metatasks_for_each_valid_fg = {}
    for fg in valid_fgs:
        if fg == "APCP":
            metatasks = ["metatask_PcpCombine_APCP_all_accums_all_mems",
                         "metatask_GridStat_APCP_all_accums_all_mems",
                         "metatask_GenEnsProd_EnsembleStat_APCP_all_accums",
                         "metatask_GridStat_APCP_all_accums_ensmean",
                         "metatask_GridStat_APCP_all_accums_ensprob"]
        elif fg == "ASNOW":
            metatasks = ["metatask_PcpCombine_ASNOW_all_accums_all_mems",
                         "metatask_GridStat_ASNOW_all_accums_all_mems",
                         "metatask_GenEnsProd_EnsembleStat_ASNOW_all_accums",
                         "metatask_GridStat_ASNOW_all_accums_ensmean",
                         "metatask_GridStat_ASNOW_all_accums_ensprob"]
        elif fg == "REFC":
            metatasks = ["metatask_GridStat_REFC_RETOP_all_mems",
                         "metatask_GenEnsProd_EnsembleStat_REFC_RETOP",
                         "metatask_GridStat_REFC_RETOP_ensprob"]
        elif fg == "RETOP":
            metatasks = ["metatask_GridStat_REFC_RETOP_all_mems",
                         "metatask_GenEnsProd_EnsembleStat_REFC_RETOP",
                         "metatask_GridStat_REFC_RETOP_ensprob"]
        elif fg == "SFC":
            metatasks = ["metatask_GenEnsProd_EnsembleStat_SFC_UPA",
                         "metatask_PointStat_SFC_UPA_ensmean",
                         "metatask_PointStat_SFC_UPA_ensprob"]
        elif fg == "UPA":
            metatasks = ["metatask_GenEnsProd_EnsembleStat_SFC_UPA",
                         "metatask_PointStat_SFC_UPA_ensmean",
                         "metatask_PointStat_SFC_UPA_ensprob"]
        elif fg == "AOD":
            metatasks = []
        elif fg == "PM25":
            metatasks = []
        elif fg == "PM10":
            metatasks = []
        elif fg == "GOESAOD":
            metatasks = []
        elif fg == "GOESADP":
            metatasks = []
        else:
            raise ValueError(
                "A list of (meta)tasks has not been specified for the "
                f"following valid field group: {fg}")
        metatasks_for_each_valid_fg[fg] = metatasks

    # Get the field groups to verify in this experiment.
    fgs_to_verify = vx_config["VX_FIELD_GROUPS"]

    # Get the obs types used in this experiment.
    obtypes_used_in_expt = get_obtypes_used_in_expt(vx_config)

    # Remove the (meta)tasks needed by each obs type that is not used in the
    # experiment.  A (meta)task listed under more than one obs type is removed
    # if any of those obs types is not used, even if another one that needs it
    # is used.  This needs to be fixed eventually.  For example, the GOESAOD
    # Point2Grid task is listed under both GOESAOD and GOESADP, since it also
    # reads the GOESADP obs (for quality control of the GOESAOD obs).  It is
    # therefore removed if GOESAOD is verified but GOESADP is not, although the
    # GOESAOD verification depends on it.
    for obtype, metatasks in metatasks_for_each_valid_obtype.items():
        if obtype not in obtypes_used_in_expt:
            for metatask in metatasks:
                if metatask in rocoto_config["tasks"]:
                    logging.info(
                        dedent(
                            f"""
                        Removing verification (meta)task
                          "{metatask}"
                        from workflow since observation type "{obtype}" is not used for
                        any of the field groups specified for verification."""
                        )
                    )
                    rocoto_config["tasks"].pop(metatask)

    # Remove the (meta)tasks needed by each field group that is not being
    # verified in this experiment and that are also not needed by another field
    # group that is being verified, e.g. if REFC is to be verified but RETOP
    # is not, then the REFC/RETOP GridStat metatask is kept.
    metatasks_needed_by_fgs_to_verify = set()
    metatasks_unneeded_by_fgs_to_verify = set()
    for fg in valid_fgs:
        metatasks_this_valid_fg = metatasks_for_each_valid_fg[fg]
        if fg in fgs_to_verify:
            metatasks_needed_by_fgs_to_verify.update(metatasks_this_valid_fg)
        else:
            metatasks_unneeded_by_fgs_to_verify.update(metatasks_this_valid_fg)
    metatasks_to_remove = metatasks_unneeded_by_fgs_to_verify - metatasks_needed_by_fgs_to_verify

    # Since metatasks_to_remove is a set, sort it before using in the for-loop
    # so that the log messages come out in the same order for each run.
    for metatask in sorted(metatasks_to_remove):
        if metatask in rocoto_config["tasks"]:
            logging.info(
                dedent(
                    f"""
                Removing verification (meta)task
                  "{metatask}"
                from workflow since no field group to verify needs it."""
                )
            )
            rocoto_config["tasks"].pop(metatask)

    # Create a list of Rocoto tasks that are common to all verification field
    # groups.
    metatasks_for_all_fgs = ["metatask_check_for_fcst_files_all_mems"]
    # If this experiment will not be verifying any field groups, remove from the
    # Rocoto workflow those (meta)tasks that are common to field groups.
    if not fgs_to_verify:
        for metatask in metatasks_for_all_fgs:
            rocoto_config["tasks"].pop(metatask)

    # Now that the workflow has only the tasks it will run, check that the
    # forecast grid spacing is set if any of them uses a Gaussian smoother.
    check_fcst_grid_dx(
        expt_config,
        genensprod_in_wflow=rocoto_tasks_contain(rocoto_config["tasks"],
                                                 "task_run_MET_GenEnsProd_"),
        regriddataplane_in_wflow=rocoto_tasks_contain(rocoto_config["tasks"],
                                                      "task_run_RegridDataPlane_"))

    #
    # -----------------------------------------------------------------------
    #
    # Make sure that the base obs directory is set for each obs type that has
    # field groups to verify.  If it is empty (e.g. because a test config sets
    # GDAS_OBS_DIR to platform.TEST_GDAS_OBS_DIR and the machine file does not
    # set the latter), the obs directory variable of the verification
    # metatasks (METAOBS_DIR) has fewer items than their other variables, so
    # rocoto rejects the whole workflow with the error "<var> tags do not
    # contain the same number of items!" and runs no tasks at all.
    #
    # -----------------------------------------------------------------------
    #
    empty_obs_dirs = []
    obtype_used_by_each_fg_to_verify = get_obtype_used_by_each_fg_to_verify(vx_config)
    for obtype in obtypes_used_in_expt:
        obs_dir_var_name = f"{obtype}_OBS_DIR"
        if obs_dir_var_name in vx_config \
        and not str(vx_config[obs_dir_var_name] or "").strip():
            field_groups = sorted(fg for fg, fg_obtype in obtype_used_by_each_fg_to_verify.items()
                                  if fg_obtype == obtype)
            empty_obs_dirs.append(
                f"verification.{obs_dir_var_name} (needed to verify field group(s) "
                f"{', '.join(field_groups)} against {obtype} obs)")
    if empty_obs_dirs:
        msg = "The following obs directories are empty, but must be set:\n  " \
              + "\n  ".join(empty_obs_dirs) \
              + "\nIf a directory is set to a platform setting (e.g. " \
              + "platform.TEST_GDAS_OBS_DIR), make sure that the machine file sets it."
        logging.error(msg)
        raise ValueError(msg)
    #
    # -----------------------------------------------------------------------
    #
    # If there are at least some field groups to verify, then make sure that
    # the base directories in which retrieved obs files will be placed are
    # distinct for the different obs types.
    #
    # -----------------------------------------------------------------------
    #
    if fgs_to_verify:
        obs_basedir_var_names = [f"{obtype}_OBS_DIR" for obtype in valid_obtypes]
        obs_basedirs_dict = {key: vx_config[key] for key in obs_basedir_var_names}
        obs_basedirs_orig = list(obs_basedirs_dict.values())
        obs_basedirs_uniq = list(set(obs_basedirs_orig))
        if len(obs_basedirs_orig) != len(obs_basedirs_uniq):
            obs_locations = "\n".join([f"{v} = {p}" for v, p in obs_basedirs_dict.items()])
            msg = dedent(
                f"""
                The base directories for the obs files must be distinct, but at least two
                are identical:
                {obs_locations}

                Modify these in the configuration file to make them distinct and rerun.
                """
            )
            logging.error(msg)
            raise ValueError(msg)

    # remove the data key -- it's not needed beyond this point
    if "data" in expt_config:
        expt_config.pop("data")

    #
    # -----------------------------------------------------------------------
    #
    # Forecast settings
    #
    # -----------------------------------------------------------------------
    #

    workflow_config = expt_config["workflow"]

    # set varying forecast lengths only when fcst_len_hrs=-1
    if fcst_len_hrs == -1:
        fcst_len_cycl = workflow_config.get("FCST_LEN_CYCL")

        # Check that the number of entries divides into a day
        if 24 / incr_cycl_freq != len(fcst_len_cycl):
            # Also allow for the possibility that the user is running
            # cycles for less than a day:
            num_cycles = len(
                set_cycle_dates(date_first_cycl_dt, date_last_cycl_dt, cycl_intvl_dt)
            )

            if num_cycles != len(fcst_len_cycl):
                logger.error(
                    f""" The number of entries in FCST_LEN_CYCL does
              not divide evenly into a 24 hour day or the number of cycles
              in your experiment!
                FCST_LEN_CYCL = {fcst_len_cycl}
              """
                )
                raise ValueError

        # Build cycledef entries for the long forecasts
        # Short forecast cycles will be relevant to all intended
        # forecasts...after all, a 12 hour forecast also encompasses a 3
        # hour forecast, so the short ones will be consistent with the
        # existing default forecast cycledef

        # Reset the hours to the short forecast length
        workflow_config["FCST_LEN_HRS"] = min(fcst_len_cycl)

        # Find the entries that match the long forecast, and map them to
        # their time of day.
        long_fcst_len = max(fcst_len_cycl)
        long_indices = [i for i, x in enumerate(fcst_len_cycl) if x == long_fcst_len]
        long_cycles = [i * incr_cycl_freq for i in long_indices]

        # add one forecast entry per cycle per day
        for hour in long_cycles:
            first = date_first_cycl_dt.replace(hour=hour).strftime("%Y%m%d%H%S")
            last = date_last_cycl_dt.replace(hour=hour).strftime("%Y%m%d%H%S")
            spec = f"{first} {last} 24:00:00"

            rocoto_config["cycledef"].append(
                {"attrs": {"group": "long_forecast"}, "spec": spec}
            )


    # create experiment dir
    Path(exptdir).mkdir(parents=True)

    #
    # -----------------------------------------------------------------------
    #
    # Record the git version of the workflow clone with the experiment (in
    # var_defns.yaml), so the code that generated it can be found later.
    # If tracked files have uncommitted changes, also save those changes to
    # a patch file in EXPTDIR, since the commit hash alone would not be
    # enough to reproduce the code.  Jobs log the version they run with and
    # warn if it differs from this one (see ush/set_job_env.sh).
    #
    # -----------------------------------------------------------------------
    #
    user_sect = expt_config["user"]
    git_info = get_wflow_git_info(user_sect["HOMEdir"])
    user_sect["WFLOW_GIT_HASH"] = git_info.hash
    user_sect["WFLOW_GIT_BRANCH"] = git_info.branch
    user_sect["WFLOW_GIT_DIRTY"] = git_info.dirty
    user_sect["WFLOW_GIT_DIFF_FP"] = ""
    if git_info.dirty:
        diff_fp = Path(exptdir, "wflow_git_diff.patch")
        diff_fp.write_text(git_info.diff, encoding="utf-8")
        user_sect["WFLOW_GIT_DIFF_FP"] = str(diff_fp)
        logger.warning(
            dedent(
                f"""
                The workflow clone has uncommitted changes to tracked files.  They
                have been saved, relative to commit {git_info.hash}, in:
                  {diff_fp}"""
            )
        )
    if git_info.untracked:
        untracked = "\n  ".join(git_info.untracked)
        logger.warning(
            "The workflow clone has untracked files, which are not recorded with the "
            f"experiment:\n  {untracked}"
        )
    if git_info.hash:
        dirty = ", with uncommitted changes" if git_info.dirty else ""
        logger.info(f"Workflow version: {git_info.hash} (branch {git_info.branch}){dirty}")

    #
    # -----------------------------------------------------------------------
    #
    # Check that the set of tasks to run in the workflow is internally
    # consistent.
    #
    # -----------------------------------------------------------------------
    #
    taskgroups = expt_config["workflow"]["taskgroups"]
    ens_vx_tasks = "verify_ens.yaml" in taskgroups
    # Get the value of the configuration flag for ensemble mode (DO_ENSEMBLE)
    # and ensure that it is set to True if ensemble vx tasks are included in
    # the workflow (or vice-versa).
    if (not do_ensemble) and ens_vx_tasks:
        msg = dedent(
            f"""
              Ensemble verification can not be run unless running in ensemble mode:
                  DO_ENSEMBLE = \"{do_ensemble}\"
              Please set DO_ENSEMBLE to True or remove ensemble vx tasks from the
              workflow."""
        )
        raise ValueError(msg)

    #
    # -----------------------------------------------------------------------
    #
    # Generate var_defns.yaml file in the EXPTDIR. This file contains all
    # the user-specified settings from expt_config.
    #
    # -----------------------------------------------------------------------
    #

    logger.debug(str(expt_config))

    global_var_defns_fp = workflow_config["GLOBAL_VAR_DEFNS_FP"]
    # print info message
    logger.info(
        f"""
        Generating the global experiment variable definitions file here:
          GLOBAL_VAR_DEFNS_FP = '{global_var_defns_fp}'
        For more detailed information, set DEBUG to 'True' in the experiment
        configuration file ('{user_config_fn}')."""
    )

    # Final failsafe before writing rocoto yaml to ensure we don't have any invalid dicts
    # (e.g. metatasks with no tasks, tasks with no associated commands)
    clean_rocoto_dict(expt_config["rocoto"]["tasks"])
    expt_config.dereference()

    rocoto_yaml_fp = Path(workflow_config["ROCOTO_YAML_FP"])
    rocoto_yaml = get_yaml_config({"workflow": expt_config["rocoto"]})
    rocoto_yaml.dump(rocoto_yaml_fp)

    var_defns_cfg = get_yaml_config(config=expt_config.data)
    del var_defns_cfg["rocoto"]

    # Fixup a couple of data types:
    var_defns_cfg.dump(Path(global_var_defns_fp))

    # Run render on the Rocoto YAML to check for unrendered values.
    # Quit and report on any found.
    with StringIO() as buffer:
        logger = logging.getLogger()
        handler = logging.StreamHandler(buffer)
        handler.setLevel(logging.INFO)
        logger.addHandler(handler)
        xml_config_str = render(input_file=rocoto_yaml_fp, values_needed=True)
        values_needed = buffer.getvalue().split("\n")[1:]
        logger.removeHandler(handler)
    uwtags = ("!bool", "!float", "!int")
    not_rendered = any(v for v in values_needed if v.strip() != "jobname") or \
            any(tag in xml_config_str for tag in uwtags)
    if not_rendered:
        # Regex to match '{{' or '{%' but not '{{ jobname }}', as the rocoto
        # tool adds jobname for each task. Also matches UW-supported tags.
        pattern = r"({{(?! jobname )|{%.*?%})|!bool|!float|!int"
        line_not_ok = lambda l: any(m for m in re.finditer(pattern, l)) # pylint: disable=unnecessary-lambda-assignment
        unrendered_lines = "\n".join([l.strip() for l in xml_config_str.split("\n") if line_not_ok(l)]) # pylint: disable=line-too-long
        msg = f"""
        Jinja expressions remain in the XML configuration file.

        {str(rocoto_yaml_fp)}

        They include:

        {unrendered_lines}
        """
        raise ValueError(msg)

    # -----------------------------------------------------------------------
    # Check that TC settings are correct and consistent
    # -----------------------------------------------------------------------
    # Ensure that STORM_IDS is a list of 2-digit strings
    stormids = expt_config["tropical"]["STORM_IDS"]
    if not isinstance(stormids, list):
        stormids=[stormids]
    stormids = [str(x).zfill(2) for x in stormids]

    # -----------------------------------------------------------------------
    # Validate the experiment config against the schema again, now that it
    # has been modified.
    # -----------------------------------------------------------------------
    check_config_against_schema(expt_config, ushdir, "after the setup")


    return expt_config


def rocoto_tasks_contain(rocotodict, prefix):
    """Returns True if ``rocotodict`` contains a task whose name starts with ``prefix``, either
    at the top level or in a metatask (at any depth), and False otherwise.

    Args:
        rocotodict (dict): A dictionary of Rocoto tasks and metatasks, e.g. the "tasks" section
            of the Rocoto workflow settings
        prefix (str): The beginning of the task name, including the ``task_`` part
    """
    for key, value in rocotodict.items():
        if key.startswith(prefix):
            return True
        # Check whether key names a metatask.  split("_", maxsplit=1) splits
        # key only at its first underscore, so e.g.
        # "metatask_GridStat_APCP_all_mems" gives
        # ["metatask", "GridStat_APCP_all_mems"], and [0] is "metatask".  This
        # is the same test that clean_rocoto_dict() uses, so the two functions
        # agree on what counts as a metatask.
        if key.split("_", maxsplit=1)[0] == "metatask" and isinstance(value, dict) \
                and rocoto_tasks_contain(value, prefix):
            return True
    return False


def clean_rocoto_dict(rocotodict):
    """Removes any invalid entries from ``rocotodict``. Examples of invalid entries are:

    1. A task dictionary containing no "command" key
    2. A metatask definition dependent on a variable with no entries
    3. A metatask dictionary containing no task dictionaries

    Args:
        rocotodict (dict): A dictionary containing Rocoto workflow settings
    """


    # Loop 1: search for tasks with no command key, iterating over metatasks, and popping metatasks
    # with var keys having empty values
    for key in list(rocotodict.keys()):
        if key.split("_", maxsplit=1)[0] == "metatask":
            clean_rocoto_dict(rocotodict[key])
            # After checking for metatasks with no command key, now check for empty var entries
            if rocotodict.get(key).get('var'):
                for varkey in list(rocotodict[key]['var'].keys()):
                    if not rocotodict[key]['var'][varkey]:
                        popped = rocotodict.pop(key)
                        logging.warning(f"Invalid metatask {key} removed due to empty/unset var:")
                        logging.warning(f"{varkey}")
                        logging.debug(f"Removed entry:\n{popped}")
                        break

        elif key.split("_", maxsplit=1)[0] in ["task"]:
            if not rocotodict[key].get("command"):
                popped = rocotodict.pop(key)
                logging.warning(
                    f"Invalid task {key} removed due to empty/unset run command"
                )
                logging.debug(f"Removed entry:\n{popped}")

    # Loop 2: search for metatasks with no tasks in them
    for key in list(rocotodict.keys()):
        if key.split("_", maxsplit=1)[0] == "metatask":
            valid = False
            for key2 in list(rocotodict[key].keys()):
                if key2.split("_", maxsplit=1)[0] == "metatask":
                    clean_rocoto_dict(rocotodict[key][key2])
                    # After above recursion, any nested empty metatasks will have popped themselves
                    if rocotodict[key].get(key2):
                        valid = True
                elif key2.split("_", maxsplit=1)[0] == "task":
                    valid = True
            if not valid:
                popped = rocotodict.pop(key)
                logging.warning(f"Invalid/empty metatask {key} removed")
                logging.debug(f"Removed entry:\n{popped}")


#
# -----------------------------------------------------------------------
#
# Call the function defined above.
#
# -----------------------------------------------------------------------
#
if __name__ == "__main__":
    USHDIR = Path(__file__).resolve().parent.as_posix()
    setup(USHDIR)
