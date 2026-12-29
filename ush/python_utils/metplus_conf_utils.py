"""
Common utilities for creating/handling METplus configuration files
"""
import copy
import logging
import os

def merge_field_configs(base, override, exclude=None):
    """Merge per-task field overrides onto a base field configuration.

    Both ``base`` and ``override`` are dictionaries keyed by field group (e.g. ``SFC``, ``UPA``,
    ``REFC``), each mapping to a LIST of field entries. For every group present in ``override``:

      * an override entry whose ``fcst_name`` matches one or more entries in the base group is
        merged onto those entries key-by-key (the override's keys win), so listing a single key
        overrides only that key and inherits the rest;
      * an override entry whose ``fcst_name`` is not present in the base group is appended as a new
        variable;
      * a group present in ``override`` but not in ``base`` is added wholesale.

    An override entry with ``omit: true`` REMOVES the matching entry(ies) from the group instead of
    merging (per-variable omission). This lets a task drop a variable it does not need without
    re-listing the rest of the group.

    Matching: an override entry is matched to base entries by ``fcst_name``, AND, if the override
    entry also specifies ``fcst_levels``, by ``fcst_levels`` as well. The extra key disambiguates
    groups that hold several entries with the same ``fcst_name`` at different levels (e.g. UPA
    ``TMP`` at P850/P700/P500) -- without it, an override for ``TMP`` would clobber every ``TMP``
    entry. A minimal override that lists only ``fcst_name`` (plus the key being changed) still works
    for field names that are unique within their group.

    Groups absent from ``override`` are carried through from ``base`` unchanged. ``base`` is not
    mutated (a deep copy is returned).

    ``exclude`` is an optional list of forecast field names (``fcst_name``) to drop from EVERY field
    group after merging. This provides an experiment-wide "omit this variable everywhere" switch
    (e.g. from ``verification: VX_FIELDS_EXCLUDE``), complementing the per-task ``omit`` directive.
    All entries with a matching ``fcst_name`` are removed, regardless of level.

    Note: if the base group still contains more than one entry that the override cannot tell apart
    (same ``fcst_name`` AND same ``fcst_levels``, e.g. the two UPA ``CAPE`` entries that differ only
    by ``obs_name``), the override (or omission) is applied to ALL of them.
    """
    def matches(base_entry, ov):
        if base_entry.get("fcst_name") != ov.get("fcst_name"):
            return False
        # If the override names levels, use them to disambiguate duplicate field names
        if "fcst_levels" in ov and base_entry.get("fcst_levels") != ov.get("fcst_levels"):
            return False
        return True

    merged = copy.deepcopy(base) if base else {}
    for field_group, override_entries in (override or {}).items():
        group = merged.setdefault(field_group, [])
        for override_entry in override_entries:
            if override_entry.get("omit"):
                # Per-variable omission: drop matching entries from this group
                group[:] = [e for e in group if not matches(e, override_entry)]
                continue
            # Strip the 'omit' directive so it never leaks into the field entry
            ov = {k: v for k, v in override_entry.items() if k != "omit"}
            found = [e for e in group if matches(e, ov)]
            if found:
                for match in found:
                    match.update(ov)
            else:
                group.append(copy.deepcopy(ov))

    # Experiment-wide exclusions: drop any entry whose fcst_name is excluded, from every group
    if exclude:
        exclude = set(exclude)
        for field_group in merged:
            merged[field_group] = [e for e in merged[field_group]
                                   if e.get("fcst_name") not in exclude]

    return merged


def make_var_list(vx_config_dict,field_group,level,ens=False):
    """Renders a multi-line string representing the list of forecast and observation variables
    as expected by METplus in a .conf file. For each field group, ``vx_config_dict[field_group]``
    is a LIST of field entries; each entry becomes one ``FCST_VARn`` / ``OBS_VARn`` block. Using a
    list (rather than a dict keyed by forecast field name) allows the same forecast field to appear
    more than once in a group (e.g. surface CAPE and MLCAPE, both with forecast name ``CAPE``).

    Each entry is a dictionary with the following keys:

      fcst_name          (str) : Forecast field name (required).
      obs_name      (str) : Observation field name (optional; defaults to ``fcst_name``).
      fcst_levels       (list) : Forecast levels (required).
      obs_levels   (list) : Observation levels (optional; defaults to ``fcst_levels``; must be the
                            same length as ``fcst_levels`` when provided).
      fcst_thresholds   (list) : Forecast thresholds (optional).
      obs_thresholds(list): Observation thresholds (optional; defaults to ``fcst_thresholds``).
      fcst_options  (str) : Extra METplus options for the forecast field (optional).
      obs_options   (str) : Extra METplus options for the observation field (optional).

    The output is a multiline string representing the list of forecast and obs variables,
    levels, and (optionally) thresholds and options.

    Example:

      vx_config_dict entry:

      SFC:
        - fcst_name: TMP
          fcst_levels: [Z2]
        - fcst_name: DPT
          fcst_levels: [Z2]

      var_list:

      FCST_VAR1_NAME = TMP
      FCST_VAR1_LEVELS = Z2
      OBS_VAR1_NAME = TMP
      OBS_VAR1_LEVELS = Z2

      FCST_VAR2_NAME = DPT
      FCST_VAR2_LEVELS = Z2
      OBS_VAR2_NAME = DPT
      OBS_VAR2_LEVELS = Z2
    """
    lgr = logging.getLogger(__name__)

    if field_group not in vx_config_dict:
        raise ValueError(f"Provided field group {field_group} is not in field config dictionary")

    var_list=''
    ens_var_list=''
    i=1

    for entry in vx_config_dict[field_group]:
        lgr.debug(f"{entry=}")
        fcstvar = entry["fcst_name"]
        obsvar = entry.get("obs_name", fcstvar)
        lgr.debug(f"{level=}")
        if level != "all":
            if level not in entry["fcst_levels"]:
                lgr.debug("SKIPPING BAD LEVEL")
                continue
        fcst_levels = list(entry["fcst_levels"])
        obs_levels = list(entry.get("obs_levels", fcst_levels))
        if len(obs_levels) != len(fcst_levels):
            raise ValueError(
                f"For field '{fcstvar}' in group '{field_group}', 'obs_levels' "
                f"(length {len(obs_levels)}) must be the same length as 'levels' "
                f"(length {len(fcst_levels)})")
        lgr.debug(f"{fcst_levels}")
        lgr.debug(f"{obs_levels}")
        if ens:
            ens_var_list+=f"ENS_VAR{i}_NAME = {fcstvar}\n"
            ens_var_list+=f"ENS_VAR{i}_LEVELS = {', '.join(fcst_levels)}\n"
            if entry.get("fcst_thresholds"):
                ens_var_list+=f"ENS_VAR{i}_THRESH = {', '.join(entry['fcst_thresholds'])}\n"
            if opt:=entry.get("fcst_options"):
                ens_var_list+=f"ENS_VAR{i}_OPTIONS = {opt}\n"
            lgr.debug(f"{ens_var_list}")
            i+=1
            continue

        fcst_var_list=f"FCST_VAR{i}_NAME = {fcstvar}\n"
        fcst_var_list+=f"FCST_VAR{i}_LEVELS = {', '.join(fcst_levels)}\n"
        obs_var_list=f"OBS_VAR{i}_NAME = {obsvar}\n"
        obs_var_list+=f"OBS_VAR{i}_LEVELS = {', '.join(obs_levels)}\n"

        # Set threshold variables unless thresh has been set to "none" (or thresholds is an empty list or missing)
        if entry.get("fcst_thresholds"):
            fcst_threshlist = ', '.join(entry["fcst_thresholds"])
            obs_threshlist = ', '.join(entry.get("obs_thresholds", entry["fcst_thresholds"]))
            fcst_var_list+=f"FCST_VAR{i}_THRESH = {fcst_threshlist}\n"
            obs_var_list+=f"OBS_VAR{i}_THRESH = {obs_threshlist}\n"

        if opt:=entry.get("fcst_options"):
            fcst_var_list+=f"FCST_VAR{i}_OPTIONS = {opt}\n"
        if opt:=entry.get("obs_options"):
            obs_var_list+=f"OBS_VAR{i}_OPTIONS = {opt}\n"
        var_list+=fcst_var_list
        var_list+=obs_var_list
        var_list+="\n"

        lgr.debug(f"{fcst_var_list=}")
        lgr.debug(f"{obs_var_list=}")
        lgr.debug(f"{var_list=}")
        i+=1

    lgr.debug(f"Ending {ens_var_list}")

    if ens:
        return ens_var_list

    return var_list

def render_metplus_confs(cfg,settings,template_fn,vx_leadhr_list,nprocs,extra=None):
    """Renders metplus conf files from the appropriate template and user settings.
    If nprocs > 1 and vx_leadhr_list contains more than one lead hour, renders a
    conf file for each parallel process, dividing the lead hours among them.
    Returns the filename(s) of metplus conf files that were rendered

    vx_leadhr_list (list): Lead hours to process, i.e. offsets (in hours) from
        the cycle's initial time, as used in the METplus LEAD_SEQ setting.  For
        most tools these are forecast lead hours; for tools that process only
        observations (e.g. PB2NC), they are the observation valid times
        expressed as offsets from the cycle time.
    nprocs (int): The number of parallel processes to prepare conf files for
    extra (dict): A dictionary of additional settings to append to the conf file"""
    from jinja2 import Environment, FileSystemLoader

    logger = logging.getLogger(__name__)

    # initialize extra as an empty dictionary if not provided
    if extra is None:
        extra={}
    num_fhrs = len(vx_leadhr_list)
    outconfs = []
    logger.debug(f"Loading METplus conf template file: {template_fn}")
    templates_dir = os.path.join(cfg['user']['METPLUS_PARMdir'], 'conf_templates')
    logger.debug(f"from directory {templates_dir}")
    env = Environment(loader=FileSystemLoader(templates_dir))
    template = env.get_template(template_fn)

    if nprocs > 1:
        # Break down lead hours according to number of processes requested
        if nprocs > num_fhrs:
            logger.warning("Number of processes is greater than number of lead hours\n"\
                           f"Only running {num_fhrs} processes in parallel")
            nprocs = len(vx_leadhr_list)

        for i in range(nprocs):
            logger.debug(f"Rendering conf file for process {i}")
            # We will have i conf files, so append i to the base filename for each
            settings['metplus_log_fn'] = f"{settings['metplus_log_fn'].rsplit('.',1)[0]}.{i}"
            settings['metplus_config_fn'] = f"{settings['metplus_config_fn'].rsplit('.',1)[0]}.{i}"
            outconf = f"{settings['output_dir']}/{settings['metplus_config_fn']}"
            logger.debug(f"metplus log file for process: {settings['metplus_log_fn']}")
            logger.debug(f"metplus final rendered conf for process: {outconf}")
            hours_per_proc,remainder = divmod(num_fhrs,nprocs)
            if settings.get("staging_dir"):
                settings['staging_dir'] = f"{str(settings['staging_dir']).rsplit('.',1)[0]}.{i}"
            # For cases where things don't divide evenly, ensure we get best distribution
            logger.debug(f"{vx_leadhr_list=}")
            if i >= remainder:
                vx_leadhr_list, proc_fhrs = vx_leadhr_list[hours_per_proc:],vx_leadhr_list[:hours_per_proc]
            else:
                vx_leadhr_list, proc_fhrs = vx_leadhr_list[hours_per_proc+1:],vx_leadhr_list[:hours_per_proc+1]
            settings['vx_leadhr_list'] = ', '.join(map(str,proc_fhrs))
            logger.debug(f"Process {i} will process lead hours: {settings['vx_leadhr_list']}")
            logger.debug(f"{vx_leadhr_list=}")
            logger.debug(f"{settings['vx_leadhr_list']=}")
            rendered = template.render(settings)
            with open(outconf,'w', encoding="utf-8") as f:
                f.write(rendered)
                # Write additional lines to the end of the conf file
                for k, v in extra.items():
                    logger.debug(f"Adding extra line to conf file: '{k} = {v}'")
                    f.write(f"\n{k} = {v}")
            outconfs.append(outconf)

    else:
        #Remove process-specific suffixes if we're only using one process
        settings['metplus_log_fn'] = settings['metplus_log_fn'].rsplit('.',1)[0]
        settings['metplus_config_fn'] = settings['metplus_config_fn'].rsplit('.',1)[0]
        if settings.get("staging_dir"):
            settings['staging_dir'] = f"{str(settings['staging_dir']).rsplit('.',1)[0]}"
        outconf = f"{settings['output_dir']}/{settings['metplus_config_fn']}"
        logger.debug("Rendering conf file")
        logger.debug(f"metplus log file: {settings['metplus_log_fn']}")
        logger.debug(f"metplus final rendered conf: {settings['metplus_config_fn']}")
        logger.debug(f"Will process lead hours: {vx_leadhr_list}")
        settings['vx_leadhr_list'] = vx_leadhr_list
        rendered = template.render(settings)
        with open(outconf,'w', encoding="utf-8") as f:
            f.write(rendered)
            # Write additional lines to the end of the conf file
            for k, v in extra.items():
                logger.debug(f"Adding extra line to conf file: '{k} = {v}'")
                f.write(f"\n{k} = {v}")
        outconfs = [outconf]

    return outconfs


def make_ensprob_var_list(vx_config_dict, field_group, level="all", prob_thresh=None,
                          neighborhood=True, nbrhd_width=None, do_nep=True, do_nmep=False,
                          do_eas=False, nmep_method="GAUSSIAN", nmep_width=1, nmep_shape="CIRCLE",
                          nmep_vld_thresh=0.0):
    """Render the FCST/OBS variable list for ensemble-probability (ensprob) verification of the
    ensemble-probability fields produced by GenEnsProd.

    Unlike make_var_list() (which emits one FCST/OBS pair per field with thresholds comma-joined),
    ensprob verification emits, for EACH forecast threshold, a separate FCST/OBS pair. Several
    GenEnsProd probability products are verified, in this order:

      1. ENS_FREQ probabilistic pass: the relative-frequency field verified as a probability
         (yields Brier/reliability/ROC via the PCT/PSTD/PJC line types).
      2. ENS_FREQ scalar pass: the same field verified as a scalar (``prob = FALSE``) using
         neighborhood methods (yields NBRCNT/NBRCTC). Emitted only when ``neighborhood`` is True
         (gridded verification / GridStat); for PointStat pass ``neighborhood=False`` to skip it.
      3. Neighborhood/agreement-scale probability methods, verified as probabilities like pass 1
         (THRESH=prob_thresh, base obs_options only, no ``prob = FALSE`` and no neighborhood
         clause), grouped per threshold in the order EAS, NEP, NMEP:
           - ENS_EAS  (when ``do_eas``)  -- ensemble agreement scale
           - ENS_NEP  (when ``do_nep``)  -- neighborhood ensemble probability
           - ENS_NMEP (when ``do_nmep``) -- neighborhood maximum ensemble probability
         These are emitted for both GridStat and PointStat. GenEnsProd writes one NEP and one
         NMEP field per neighborhood width, so if ``nbrhd_width`` is a list, NEP and NMEP are
         emitted once per width (in the order given); EAS is emitted once per threshold.

    For NMEP in gridded verification (``neighborhood`` True, i.e. GridStat), the observation field
    is given the same neighborhood maximum that GenEnsProd applied to each member, so that the
    forecast and observation are compared on the same footing:

        interp = { field = OBS; vld_thresh = {nmep_vld_thresh};
                   type = [ { method = MAX; width = {width}; shape = {nmep_shape}; } ]; }

    where ``width`` is that NMEP field's neighborhood width. The method is always MAX, because NMEP
    is the neighborhood *maximum* ensemble probability; it is unrelated to ``nmep_method``, which is
    the smoother GenEnsProd applies to the NMEP field afterward. PointStat gets no ``interp``
    clause, since its observations are points rather than a field to take a neighborhood max over.

    A single running counter drives the ``VARn`` index so it stays contiguous starting at 1 even
    when the level/threshold filters skip entries.

    The forecast field name must exactly match GenEnsProd's output-variable naming, which appends
    the level, the physical threshold, and (for the neighborhood methods) the neighborhood size and
    smoother to the field name:

        {fcst_name}_{level}_ENS_FREQ_{thresh}
        {fcst_name}_{level}_ENS_EAS_{thresh}
        {fcst_name}_{level}_ENS_NEP_{thresh}_NBRHD{nbrhd_width**2}
        {fcst_name}_{level}_ENS_NMEP_{thresh}_NBRHD{nbrhd_width**2}_{nmep_method}{nmep_width}

    where ``nbrhd_width`` is each width in genensprod.NBRHD_PROB_WIDTH (e.g. 27 -> NBRHD729)
    and the NMEP smoother
    token is ``{nmep_method}{nmep_width}`` from ensemble.NMEP.METHOD/WIDTH (e.g. GAUSSIAN1).

    For accumulated fields the accumulation period is expected to be part of ``fcst_name`` already
    (e.g. ``APCP_06``), so no special-casing is required here.

    The forecast THRESH is a probability-bin threshold, NOT the physical threshold. ``prob_thresh``
    is required and passed through verbatim, e.g. ``"==10"`` for a 10-member ensemble, which MET
    12.0.0+ expands to 11 probability bins centered on n/10 for n = 0..10 (MET issue #2280).

    Per-entry keys used (in addition to those documented in make_var_list()):

      nbrhd_options (str): Neighborhood option string appended to ``OBS_VARn_OPTIONS`` on the
                           ENS_FREQ scalar pass only (optional).

    Note that the entry's ``fcst_options`` are intentionally NOT applied here: for ensprob the
    forecast field is a probability field, so the only forecast option is ``prob = FALSE`` on the
    ENS_FREQ scalar pass.
    """
    lgr = logging.getLogger(__name__)

    if field_group not in vx_config_dict:
        raise ValueError(f"Provided field group {field_group} is not in field config dictionary")

    if prob_thresh is None:
        raise ValueError("make_ensprob_var_list requires prob_thresh (e.g. '==10')")
    lgr.debug(f"{prob_thresh=}")

    def _entry_fields(entry):
        """Extract and validate the per-entry field/level/threshold info shared by all passes."""
        fcstvar = entry["fcst_name"]
        obsvar = entry.get("obs_name", fcstvar)
        fcst_levels = list(entry["fcst_levels"])
        obs_levels = list(entry.get("obs_levels", fcst_levels))
        if len(obs_levels) != len(fcst_levels):
            raise ValueError(
                f"For field '{fcstvar}' in group '{field_group}', 'obs_levels' "
                f"(length {len(obs_levels)}) must be the same length as 'fcst_levels' "
                f"(length {len(fcst_levels)})")
        fcst_threshes = entry.get("fcst_thresholds", [])
        obs_threshes = entry.get("obs_thresholds", fcst_threshes)
        if len(obs_threshes) != len(fcst_threshes):
            raise ValueError(
                f"For field '{fcstvar}' in group '{field_group}', 'obs_thresholds' "
                f"(length {len(obs_threshes)}) must be the same length as 'fcst_thresholds' "
                f"(length {len(fcst_threshes)})")
        return (fcstvar, obsvar, fcst_levels, obs_levels, fcst_threshes, obs_threshes,
                entry.get("obs_options"), entry.get("nbrhd_options"))

    def _emit_pair(idx, fcstvar, level_fcst, level_obs, obsvar, obs_thresh_val,
                   name_suffix, fcst_opts, obs_opts_list):
        """Build one FCST_VARn/OBS_VARn block. name_suffix is the part after '{fcstvar}_{level}_'."""
        block = f"FCST_VAR{idx}_NAME = {fcstvar}_{level_fcst}_{name_suffix}\n"
        block += f"FCST_VAR{idx}_LEVELS = {level_fcst}\n"
        block += f"FCST_VAR{idx}_THRESH = {prob_thresh}\n"
        if fcst_opts:
            block += f"FCST_VAR{idx}_OPTIONS = {fcst_opts}\n"
        block += f"OBS_VAR{idx}_NAME = {obsvar}\n"
        block += f"OBS_VAR{idx}_LEVELS = {level_obs}\n"
        if obs_thresh_val:
            block += f"OBS_VAR{idx}_THRESH = {obs_thresh_val}\n"
        obs_opts = [o.rstrip() for o in obs_opts_list if o]
        if obs_opts:
            block += f"OBS_VAR{idx}_OPTIONS = {' '.join(obs_opts)}\n"
        lgr.debug(f"{block=}")
        return block + "\n"

    var_list = ''
    i = 0
    # ENS_FREQ: probabilistic pass always runs; the scalar+neighborhood pass runs only when
    # neighborhood methods apply (gridded verification / GridStat, not PointStat).
    passes = (True, False) if neighborhood else (True,)
    for treat_as_prob in passes:
        for entry in vx_config_dict[field_group]:
            lgr.debug(f"{entry=}")
            (fcstvar, obsvar, fcst_levels, obs_levels, fcst_threshes, obs_threshes,
             base_obs_opts, nbrhd_opts) = _entry_fields(entry)
            for li, level_fcst in enumerate(fcst_levels):
                if level != "all" and level != level_fcst:
                    continue
                level_obs = obs_levels[li]
                for ti, thresh_fcst in enumerate(fcst_threshes):
                    # Increment only after passing the skip checks so VARn stays contiguous
                    i += 1
                    # MET field names cannot contain '&&' or '||'
                    thresh_name = thresh_fcst.replace("&&", ".and.").replace("||", ".or.")
                    # Base obs options apply on both passes; the neighborhood clause is added only
                    # on the scalar pass.
                    obs_opts_list = [base_obs_opts] if treat_as_prob else [base_obs_opts, nbrhd_opts]
                    var_list += _emit_pair(
                        i, fcstvar, level_fcst, level_obs, obsvar, obs_threshes[ti],
                        f"ENS_FREQ_{thresh_name}",
                        None if treat_as_prob else "prob = FALSE;", obs_opts_list)

    # Neighborhood/agreement-scale probability methods (pass 3), each only when its flag is set.
    methods = ((["ENS_EAS"] if do_eas else []) + (["ENS_NEP"] if do_nep else [])
               + (["ENS_NMEP"] if do_nmep else []))
    if isinstance(nmep_width, (list, tuple)):
        raise ValueError(
            "make_ensprob_var_list: a list-valued NMEP smoother width is not supported (GenEnsProd "
            f"would emit one NMEP field per width); got nmep_width={nmep_width!r}")
    # NEP and NMEP names embed the neighborhood size, so nbrhd_width is required for them.
    if nbrhd_width is None and (do_nep or do_nmep):
        raise ValueError(
            "make_ensprob_var_list: nbrhd_width is required (e.g. genensprod.NBRHD_PROB_WIDTH) "
            "because NEP/NMEP field names embed the neighborhood size NBRHD{width**2}")
    if not (do_nep or do_nmep):
        nbrhd_widths = []
    else:
        nbrhd_widths = [int(w) for w in
                        (nbrhd_width if isinstance(nbrhd_width, (list, tuple)) else [nbrhd_width])]
    if (do_nep or do_nmep) and not nbrhd_widths:
        raise ValueError("make_ensprob_var_list: nbrhd_width must contain at least one width")
    for entry in vx_config_dict[field_group]:
        lgr.debug(f"{entry=}")
        (fcstvar, obsvar, fcst_levels, obs_levels, fcst_threshes, obs_threshes,
         base_obs_opts, _) = _entry_fields(entry)
        for li, level_fcst in enumerate(fcst_levels):
            if level != "all" and level != level_fcst:
                continue
            level_obs = obs_levels[li]
            for ti, thresh_fcst in enumerate(fcst_threshes):
                thresh_name = thresh_fcst.replace("&&", ".and.").replace("||", ".or.")
                # (method, name suffix, obs options) for each field to verify at this threshold.
                fields = []
                if "ENS_EAS" in methods:
                    fields.append(("ENS_EAS", f"ENS_EAS_{thresh_name}", [base_obs_opts]))
                for width in nbrhd_widths:
                    nbrhd_tag = f"_NBRHD{width ** 2}"
                    if "ENS_NEP" in methods:
                        fields.append(("ENS_NEP", f"ENS_NEP_{thresh_name}{nbrhd_tag}",
                                       [base_obs_opts]))
                    if "ENS_NMEP" in methods:
                        nmep_obs_opts = [base_obs_opts]
                        if neighborhood:
                            nmep_obs_opts.append(
                                f"interp = {{ field = OBS; vld_thresh = {nmep_vld_thresh}; "
                                f"type = [ {{ method = MAX; width = {width}; "
                                f"shape = {nmep_shape}; }} ]; }}")
                        fields.append(("ENS_NMEP",
                                       f"ENS_NMEP_{thresh_name}{nbrhd_tag}"
                                       f"_{nmep_method}{nmep_width}",
                                       nmep_obs_opts))
                for _, name_suffix, obs_opts_list in fields:
                    i += 1
                    var_list += _emit_pair(
                        i, fcstvar, level_fcst, level_obs, obsvar, obs_threshes[ti],
                        name_suffix, None, obs_opts_list)

    return var_list


def make_ensmean_var_list(vx_config_dict, field_group, level="all"):
    """Render the FCST/OBS variable list for ensemble-mean verification of the ensemble-mean
    fields produced by GenEnsProd.

    Like the deterministic make_var_list() this emits one FCST/OBS pair per variable with the
    thresholds comma-joined, EXCEPT it expands one pair PER LEVEL rather than collapsing all of a
    field's levels into a single VARn. This is required because GenEnsProd names each ensemble-mean
    field with its level embedded:

        {fcst_name}_{level}_ENS_MEAN

    so e.g. TMP at P1000 and P925 are the distinct variables TMP_P1000_ENS_MEAN and
    TMP_P925_ENS_MEAN and cannot share one FCST_VARn_NAME. The observation side is the plain
    field/level (no suffix). A single running counter drives the VARn index so it stays contiguous
    starting at 1 even when the level filter skips entries.

    For accumulated fields the accumulation period is expected to be part of fcst_name already
    (e.g. 'APCP_06'), so no special-casing is required here.

    The entry's fcst_options and obs_options are emitted as-is. Note that the ensemble field
    config (unlike the deterministic one) omits raw-forecast options such as set_attr_lead from
    fcst_options precisely because they do not apply to the GenEnsProd ENS_MEAN product; the ones
    that remain (e.g. cnt_thresh for CAPE) are meant to be passed through.
    """
    lgr = logging.getLogger(__name__)

    if field_group not in vx_config_dict:
        raise ValueError(f"Provided field group {field_group} is not in field config dictionary")

    var_list = ''
    i = 0
    for entry in vx_config_dict[field_group]:
        lgr.debug(f"{entry=}")
        fcstvar = entry["fcst_name"]
        obsvar = entry.get("obs_name", fcstvar)
        fcst_levels = list(entry["fcst_levels"])
        obs_levels = list(entry.get("obs_levels", fcst_levels))
        if len(obs_levels) != len(fcst_levels):
            raise ValueError(
                f"For field '{fcstvar}' in group '{field_group}', 'obs_levels' "
                f"(length {len(obs_levels)}) must be the same length as 'fcst_levels' "
                f"(length {len(fcst_levels)})")
        fcst_threshes = entry.get("fcst_thresholds", [])
        obs_threshes = entry.get("obs_thresholds", fcst_threshes)
        obs_opts = entry.get("obs_options")

        for li, level_fcst in enumerate(fcst_levels):
            if level != "all" and level != level_fcst:
                continue
            # Increment only after passing the skip check so VARn stays contiguous
            i += 1
            fcst_var = f"FCST_VAR{i}_NAME = {fcstvar}_{level_fcst}_ENS_MEAN\n"
            fcst_var += f"FCST_VAR{i}_LEVELS = {level_fcst}\n"
            obs_var = f"OBS_VAR{i}_NAME = {obsvar}\n"
            obs_var += f"OBS_VAR{i}_LEVELS = {obs_levels[li]}\n"

            if fcst_threshes:
                fcst_var += f"FCST_VAR{i}_THRESH = {', '.join(fcst_threshes)}\n"
                obs_var += f"OBS_VAR{i}_THRESH = {', '.join(obs_threshes)}\n"

            if opt := entry.get("fcst_options"):
                fcst_var += f"FCST_VAR{i}_OPTIONS = {opt}\n"
            if obs_opts:
                obs_var += f"OBS_VAR{i}_OPTIONS = {obs_opts}\n"

            var_list += fcst_var + obs_var + "\n"
            lgr.debug(f"{fcst_var=}")
            lgr.debug(f"{obs_var=}")

    return var_list

