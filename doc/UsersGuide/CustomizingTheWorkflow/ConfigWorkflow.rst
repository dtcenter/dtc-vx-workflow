.. _ConfigWorkflow:

================================================================================================
Workflow Parameters: Configuring the Workflow in ``config.yaml`` and ``config_defaults.yaml``		
================================================================================================
To create an experiment with the verification workflow, the user must create an experiment configuration file (named ``config.yaml`` by default). This file contains experiment-specific information, such as dates, paths to data and utilities, forecast and observation settings, and other relevant settings. 

There is an extensive list of experiment parameters that a user can set when configuring the experiment. Not all of these parameters need to be set explicitly by the user in ``config.yaml``. If a user does not define a variable in the ``config.yaml`` script, its value in ``config_defaults.yaml`` will be used, or the value will be reset depending on other parameters, such as the platform (``MACHINE``) selected for the experiment. 

Every key in ``config.yaml`` must be a workflow setting, i.e. ``config_defaults.yaml`` or the machine file of the platform (``ush/machine/<machine>.yaml``, where ``<machine>`` is ``MACHINE`` in lowercase) must define a key with the same name in the same section.  A key that is not a workflow setting (e.g. a misspelled setting, or a setting placed in the wrong section) would be silently ignored, so experiment generation instead stops with an error that lists all such keys.  The exceptions are:

* the ``rocoto:`` section, which may contain any task or Rocoto setting (``uwtools`` checks it against its Rocoto schema);
* the contents of the ``fields:`` and ``conf:`` sections, wherever ``config_defaults.yaml`` defines these sections (e.g. ``gridstat.fields`` and ``genensprod.conf``);

A key also must not appear more than once in the same section of ``config.yaml``.  Only its last occurrence would be used (with the earlier ones, and any settings under them, silently ignored), so experiment generation stops with an error that lists each repeated key and the lines on which it appears.

The configuration file supports many custom functions for defining variables through ``uwtools``. For example, referencing the value of other variables can be done within a string by prefixing the variable of interest with the section (and possibly subsection) it is found in, and wrapping that definition in double curly brackets. For example:

.. code-block:: console

   workflow:
     EXPTDIR: '/path/to/experiment'
   verification:
     VX_FCST_INPUT_BASEDIR: '{{ workflow.EXPTDIR }}' # Filled in as string '/path/to/experiment'

Mathematical and Jinja logical experssions are also supported:

.. code-block:: console

   ensemble:
     NUM_ENS_MEMBERS: 3
     ENSMEM_INDX_MIN: 1
     ENSMEM_INDX_MAX: '{{ ensemble.ENSMEM_INDX_MIN + ensemble.NUM_ENS_MEMBERS - 1 }}' # Filled in as string '3'
   regriddataplane:
     execution:
       walltime: 00:30:00
       memory: '{{ 10 * regriddataplane.NPROCS }}G' # Filled in as string '10G'
     NPROCS: 1

Note that, in order for these templates to be filled in by ``uwtools``, the templates must be contained in strings. If a non-string value must be specified, the ``uwtools`` YAML language supports several pyYAML tags that apply appropriate typing. You can find more information about the Custom Tags in the `uwtools docs <https://uwtools.readthedocs.io/en/main/sections/user_guide/yaml/tags.html>`__. For example, those may be ``!int``, ``!float``, ``!bool``, etc.

.. code-block:: console

   workflow:
     FCST_LEN_HRS: 24
     FCST_LEN_CYCL:
       - !int '{{ workflow.FCST_LEN_HRS }}' # Results in a single-element list [ 24 ]
     LONG_FCST_LEN: !int '{{ workflow.FCST_LEN_CYCL|max if workflow.FCST_LEN_HRS < 0 else workflow.FCST_LEN_HRS }}' # Results in the integer 24


.. _METParamNote:

.. note::
   Where a date field is required:
      * ``YYYY`` refers to the 4-digit valid year
      * ``MM`` refers to the 2-digit valid month
      * ``DD`` refers to the 2-digit valid day of the month
      * ``HH`` refers to the 2-digit valid hour of the day
      * ``mm`` refers to the 2-digit valid minutes of the hour
      * ``SS`` refers to the two-digit valid seconds of the hour

.. _user:

``user:``
======================================

This section describes the valid ``user:`` config settings.

``MACHINE``: (Default: "BIG_COMPUTER")
   The machine (a.k.a. platform or system) on which the workflow will run. Currently supported platforms can be found by referencing the platform definition files found in ``ush/machine/``. 

``ACCOUNT``: (Default: "")
   The account under which users submit jobs to the queue on the specified ``MACHINE``. This is required in order to charge the correct account for the submitted jobs on an HPC system. On most HPC systems, you can determine which projects you have access to with the ``account_params`` or ``saccount_params`` command.

Workflow Directories
--------------------------

``HOMEdir``: (Default: ``'{{ user.HOMEdir }}'``)
   The path to the user's ``dtc-vx-workflow`` clone. This path is set in ``ush/setup.py`` as the parent directory to ``USHdir``. 

``USHdir``: (Default: ``'{{ user.USHdir }}'``)
   The path to the user's ``ush`` directory in their ``dtc-vx-workflow`` clone. This path is set automatically in the main function of ``setup.py`` and corresponds to the location of ``setup.py`` (i.e., the ``ush`` directory).

``SCRIPTSdir``: (Default: ``'{{ user.HOMEdir }}/scripts'``)
   The path to the user's ``scripts`` directory in their ``dtc-vx-workflow`` clone.

``JOBSdir``: (Default: ``'{{ user.HOMEdir }}/jobs'``)
   The path to the user's ``jobs`` directory in their ``dtc-vx-workflow`` clone.

``PARMdir``: (Default: ``'{{ user.HOMEdir }}/parm'``)
   The path to the user's ``parm`` directory in their ``dtc-vx-workflow`` clone.

``METPLUS_PARMdir``: (Default: ``'{{ user.PARMdir }}/metplus'``)
   The directory containing the METplus files needed by the workflow.  These consist of:

   * The file ``common.conf``, containing the settings that all the METplus tools share.
   * The Jinja templates of the METplus config files (in the ``conf_templates`` directory).
   * The verification masks that come with the workflow (in the ``vx_masks`` directory; see ``VX_MASKS``).

``METPLUS_COMMON_CONF``: (Default: ``'{{ user.METPLUS_PARMdir }}/common.conf'``)
   The path to the METplus common config file, i.e. the file containing settings shared by all the
   METplus tools.  The workflow passes it to METplus before each tool's own config file.

Workflow Version
--------------------------

To help reproduce an experiment later, ``ush/setup.py`` records the git version of the ``dtc-vx-workflow`` clone that generated it in the experiment's ``var_defns.yaml`` file. These settings are set automatically and cannot be set in the user's configuration file. If the version cannot be determined (e.g., the clone is not a git repository or ``git`` is not available), they are left empty and a warning is logged.

``WFLOW_GIT_HASH``:
   The full hash of the commit checked out in the clone.

``WFLOW_GIT_BRANCH``:
   The name of the branch checked out in the clone, or ``HEAD`` if no branch is checked out.

``WFLOW_GIT_DIRTY``:
   Whether tracked files in the clone had uncommitted changes (staged or not) when the experiment was generated.

``WFLOW_GIT_DIFF_FP``:
   If ``WFLOW_GIT_DIRTY`` is true, the path to the file in the experiment directory (``wflow_git_diff.patch``) that contains those changes, relative to ``WFLOW_GIT_HASH``; otherwise, empty. To reproduce the code, check out ``WFLOW_GIT_HASH`` and run ``git apply`` on this file. Untracked files are not included, but a warning listing them is logged when the experiment is generated.

Each job also logs the git version of the clone it runs with and warns if it differs from ``WFLOW_GIT_HASH``, e.g., because a different commit was checked out after the experiment was generated.

.. _PlatformConfig:

.. _user:

``platform:``
======================================

This section describes the valid ``platform:`` config settings. 

``WORKFLOW_MANAGER``: (Default: "none")
   The workflow manager to use (e.g., "rocoto"). This is set to "none" by default, but if the machine name is set to a platform that supports Rocoto, this will be overwritten and set to "rocoto." If set explicitly to "rocoto" along with the use of the ``MACHINE: "LINUX"`` target, the configuration layer assumes a Slurm batch manager when generating the XML. Valid values: ``"rocoto"`` | ``"none"``

   .. note:: 

      The ability to generate an ``ecflow`` workflow is not yet available in the SRW App. Although ``ecflow`` has been added to ``ush/valid_param_vals.yaml`` as a valid option, setting this option will fail to produce a functioning workflow. 
      Without the necessary ``ecf`` directory, it is impossible to generate ``ecflow`` workflows at this time. The addition of this functionality is planned but not yet completed. 

``NCORES_PER_NODE``: (Default: "")
   The number of cores available per node on the compute platform. Set for supported platforms in ``setup.py``, but it is now also configurable for all platforms.

``TASKTHROTTLE``: (Default: 1000)
  The number of active tasks that can be run simultaneously via Rocoto. For Linux/MacOS systems, it makes sense to set this to 1 because these systems often have a small number of available cores/CPUs and therefore less capacity to run multiple tasks simultaneously. 
``CYCLETHROTTLE``: (Default: 200)
  The number of active forecast cycles that can be run simultaneously via Rocoto.

.. _sched:

``SCHED``: (Default: "")
   The job scheduler to use (e.g., Slurm) on the specified ``MACHINE``. Leaving this an empty string allows the experiment generation script to set it automatically depending on the machine the workflow is running on. Valid values: ``"slurm"`` | ``"pbspro"`` | ``"lsf"`` | ``"lsfcray"`` | ``"none"``


Machine-Dependent Parameters
-------------------------------
These parameters vary depending on machine. On :srw-wiki:`Level 1 and 2 <Supported-Platforms-and-Compilers>` systems, the appropriate values for each machine can be viewed in the ``ush/machine/<platform>.sh`` scripts. To specify a value other than the default, add these variables and the desired value in the ``config.yaml`` file so that they override the ``config_defaults.yaml`` and machine default values. 

``PARTITION_DEFAULT``: (Default: "")
   This variable is only used with the Slurm job scheduler (i.e., when ``SCHED: "slurm"``). This is the default partition to which Slurm submits workflow tasks. Unless a task makes use of an alternative partition such as ``PARTITION_HPSS`` (see below), the task will be submitted to the default partition indicated in the ``PARTITION_DEFAULT`` variable. If this value is not set or is set to an empty string, it will be (re)set to a machine-dependent value. Options are machine-dependent and include: ``""`` | ``"hera"`` | ``"normal"`` | ``"orion"`` | ``"workq"``

``QUEUE_DEFAULT``: (Default: "")
   The default queue or QOS to which workflow tasks are submitted (QOS is Slurm's term for queue; it stands for "Quality of Service"). Unless a task makes use of an alternative queue such as ``QUEUE_HPSS`` (see below), the task will be submitted to the queue indicated by this variable. If this value is not set or is set to an empty string, it will be (re)set to a machine-dependent value. Options are machine-dependent and include: ``""`` | ``"batch"`` | ``"dev"`` | ``"normal"`` | ``"regular"`` | ``"workq"``

``PARTITION_HPSS``: (Default: "")
   This variable is only used with the Slurm job scheduler (i.e., when ``SCHED: "slurm"``). Tasks that get or create links to external model files are submitted to the partition specified in this variable. These links are needed to generate initial conditions (:term:`ICs`) and lateral boundary conditions (:term:`LBCs`) for the experiment. If this variable is not set or is set to an empty string, it will be (re)set to the ``PARTITION_DEFAULT`` value (if set) or to a machine-dependent value. Options are machine-dependent and include: ``""`` | ``"normal"`` | ``"service"`` | ``"workq"``

``QUEUE_HPSS``: (Default: "")
   Tasks that get or create links to external model files are submitted to this queue, or QOS (QOS is Slurm's term for queue; it stands for "Quality of Service"). These links are needed to generate initial conditions (:term:`ICs`) and lateral boundary conditions (:term:`LBCs`) for the experiment. If this value is not set or is set to an empty string, it will be (re)set to a machine-dependent value. Options are machine-dependent and include: ``""`` | ``"batch"`` | ``"dev_transfer"`` | ``"normal"`` | ``"regular"`` | ``"workq"``

``REMOVE_MEMORY``: (Default: False)
  Boolean flag that determines whether to remove the memory flag for the Rocoto XML. Some platforms are not configured to accept the memory flag, so it must not be included in the XML. Valid values: ``True`` | ``False``

Parameters for Running Without a Workflow Manager
-----------------------------------------------------
These settings define platform-specific run commands. Users should set run commands for platforms without a workflow manager. These values will be ignored unless ``WORKFLOW_MANAGER: "none"``.

``RUN_CMD_PRDGEN``: (Default: "")
  The run command for the product generation job.

``RUN_CMD_SERIAL``: (Default: "")
  The run command for some serial jobs.

``SCHED_NATIVE_CMD``: (Default: "")
   Allows an extra parameter to be passed to the job scheduler (Slurm or PBSPRO) via XML Native command. 

``PRE_TASK_CMDS``: (Default: "")
   Pre-task commands such as ``ulimit`` needed by tasks. For example: ``'{ ulimit -s unlimited; ulimit -a; }'``

Paths for MET and METplus
-------------------------
``MET_INSTALL_DIR``: (Default: "")
  Directory where MET binary executables can be found. The workflow will look in the subdirectory ${MET_INSTALL_DIR}/bin for MET executables.

``METPLUS_ROOT``: (Default: "")
  Directory where METplus wrappers and other METplus files can be found. The workflow will look in the subdirectory ${METPLUS_ROOT}/metplus/wrappers/ for METplus wrappers, and ${METPLUS_ROOT}/share/met/poly/ for VX mask polygons.


Test Directories
----------------------

These settings are used only by the Workflow End-to-End (WE2E) tests (see :numref:`Section %s <Testing>`).  They are set in the machine files, and users typically should not need to change them.

``TEST_CCPA_OBS_DIR``, ``TEST_MRMS_OBS_DIR``, ``TEST_NDAS_OBS_DIR``, ``TEST_GDAS_OBS_DIR``, ``TEST_NOHRSC_OBS_DIR``, ``TEST_AERONET_OBS_DIR``, ``TEST_AIRNOW_OBS_DIR``: (Default: "")
   Directories containing staged obs of each type for the WE2E tests.  For each obs type, if a WE2E test config does not set the obs directory in the ``verification:`` section (``CCPA_OBS_DIR``, ``MRMS_OBS_DIR``, ``NDAS_OBS_DIR``, etc.), the WE2E test script ``tests/WE2E/run_we2e_tests.py`` sets it to the value of the corresponding ``TEST_*_OBS_DIR`` in the machine file (if set there), so that the test uses the staged obs.

``STAGED_DATA``: (Default: "")
   The base path to the staged forecast output for the WE2E tests.  The WE2E test configs refer to it in ``VX_FCST_INPUT_BASEDIR``, e.g. ``VX_FCST_INPUT_BASEDIR: '{{ platform.STAGED_DATA }}/MET_verification'``.  (The TC test also reads its best-track data from there, since ``BEST_TRACK_DIR`` defaults to ``VX_FCST_INPUT_BASEDIR``.)

Tropical Cyclone Data
----------------------

``BEST_TRACK_DIR``: (Default: ``'{{ verification.VX_FCST_INPUT_BASEDIR }}'``)
   Staged location on disk for tropical cyclone (TC) "best track" data.

.. _workflow:

``workflow:``
======================================

This section describes the valid ``workflow:`` config settings. 

``taskgroups``: (Default:

.. code-block:: console

     - parm/wflow/verify_pre.yaml
     - parm/wflow/verify_det.yaml

)
   Users are most likely to use the ``taskgroups:`` entry to add or delete groups of tasks from the default list of tasks. For example, to add ensemble verification tasks, users would set:

.. code-block:: console

   taskgroups: 
     - parm/wflow/verify_pre.yaml
     - parm/wflow/verify_det.yaml
     - parm/wflow/verify_ens.yaml

``WORKFLOW_ID``: (Default: "")
   Unique ID for the workflow run that will be set in ``setup.py``.

``RELATIVE_LINK_FLAG``: (Default: "--relative")
   How to make links. The default is relative links; users may set an empty string for absolute paths in links.

.. _Cron:

Cron-Associated Parameters
------------------------------

Cron is a job scheduler accessed through the command-line on UNIX-like operating systems. It is useful for automating tasks such as the ``rocotorun`` command, which launches each workflow task in the SRW App. Cron periodically checks a cron table (aka crontab) to see if any tasks are ready to execute. If so, it runs them. 

``USE_CRON_TO_RELAUNCH``: (Default: false)
   Flag that determines whether to add a line to the user's cron table, which calls the experiment launch script every ``CRON_RELAUNCH_INTVL_MNTS`` minutes. Valid values: ``True`` | ``False``

``CRON_RELAUNCH_INTVL_MNTS``: (Default: 3)
   The interval (in minutes) between successive calls of the experiment launch script by a cron job to (re)launch the experiment (so that the workflow for the experiment kicks off where it left off). This is used only if ``USE_CRON_TO_RELAUNCH`` is set to true.

``CRONTAB_LINE``: (Default: "")
   The launch command that will appear in the crontab (e.g., ``*/3 * * * * cd <path/to/experiment/subdirectory> && ./launch_FV3LAM_wflow.sh called_from_cron="TRUE"``).

.. _DirParams:

Directory Parameters
-----------------------

``EXPT_BASEDIR``: (Default: "")
   The full path to the base directory in which the experiment directory (``EXPT_SUBDIR``) will be created. If this is not specified or if it is set to an empty string, it will default to ``${HOMEdir}/../expt_dirs``, where ``${HOMEdir}`` contains the full path to the ``dtc-vx-workflow`` directory. If set to a relative path, the provided path will be appended to the default value ``${HOMEdir}/../expt_dirs``. For example, if ``EXPT_BASEDIR=some/relative/path`` (i.e. a path that does not begin with ``/``), the value of ``EXPT_BASEDIR`` used by the workflow will be ``EXPT_BASEDIR=${HOMEdir}/../expt_dirs/some/relative/path``.

``EXPT_SUBDIR``: (Default: 'experiment')
   If ``EXPTDIR`` is not specified, ``EXPT_SUBDIR`` represents the name of the experiment directory (*not* the full path). 

``EXPTDIR``: (Default: ``'{{ workflow.EXPT_BASEDIR }}/{{ workflow.EXPT_SUBDIR }}'``)
   The full path to the experiment directory. By default, this value will point to ``"${EXPT_BASEDIR}/${EXPT_SUBDIR}"``, but the user can define it differently in the configuration file if desired. 

``WFLOW_FLAG_FILES_DIR``: (Default: ``'{{ workflow.EXPTDIR }}/wflow_flag_files'``)
    Directory in which flag files marking completion of various workflow tasks can be placed.

*Experiment Directory* Files and Paths
------------------------------------------

This section contains files and paths to files that are staged in the experiment directory at configuration time. 

``WFLOW_XML_FN``: (Default: "FV3LAM_wflow.xml")
   Name of the Rocoto workflow XML file that the experiment generation script creates. This file defines the workflow for the experiment.

``GLOBAL_VAR_DEFNS_FN``: (Default: "var_defns.yaml")
   Name of the auto-generated experiment configuration file. It contains the primary experiment variables defined in this default configuration script and in the user-specified configuration as well as secondary experiment variables generated by the experiment generation script from machine files and other settings. This file is the primary source of information used in the scripts at run time.

``ROCOTO_YAML_FN``: (Default: "rocoto_defns.yaml")
   Name of the YAML file containing the YAML workflow definition from which the Rocoto XML file is created.

``EXTRN_MDL_VAR_DEFNS_FN``: (Default: "extrn_mdl_var_defns")
   Name of the file (a shell script) containing the definitions of variables associated with the external model from which :term:`ICs` or :term:`LBCs` are generated. This file is created by the ``GET_EXTRN_*`` task because the values of the variables it contains are not known before this task runs. The file is then sourced by the ``MAKE_ICS`` and ``MAKE_LBCS`` tasks.

``WFLOW_LAUNCH_SCRIPT_FN``: (Default: "launch_FV3LAM_wflow.sh")
   Name of the script that can be used to (re)launch the experiment's Rocoto workflow.

``WFLOW_LAUNCH_LOG_FN``: (Default: "log.launch_FV3LAM_wflow")
   Name of the log file that contains the output from successive calls to the workflow launch script (``WFLOW_LAUNCH_SCRIPT_FN``).

``GLOBAL_VAR_DEFNS_FP``: (Default: ``'{{ workflow.EXPTDIR }}/{{ workflow.GLOBAL_VAR_DEFNS_FN }}'``) 
   Path to the global variable definition file (``GLOBAL_VAR_DEFNS_FN``) in the experiment directory. 

``ROCOTO_YAML_FP``: (Default: ``'{{ workflow.EXPTDIR }}/{{ workflow.ROCOTO_YAML_FN }}'``)
   Path to the Rocoto YAML configuration file (``ROCOTO_YAML_FN``) in the experiment directory. 

``WFLOW_LAUNCH_SCRIPT_FP``: (Default: ``'{{ user.USHdir }}/{{ workflow.WFLOW_LAUNCH_SCRIPT_FN }}'``) 
   Path to the workflow launch script (``WFLOW_LAUNCH_SCRIPT_FN``) in the experiment directory. 

``WFLOW_LAUNCH_LOG_FP``: (Default: ``'{{ workflow.EXPTDIR }}/{{ workflow.WFLOW_LAUNCH_LOG_FN }}'``) 
   Path to the log file (``WFLOW_LAUNCH_LOG_FN``) in the experiment directory that contains output from successive calls to the workflow launch script. 


Forecast Parameters
----------------------
``DATE_FIRST_CYCL``: (Default: "YYYYMMDDHH")
   Starting cycle date of the first forecast in the set of forecasts to run. Format is "YYYYMMDDHH".

``DATE_LAST_CYCL``: (Default: "YYYYMMDDHH")
   Starting cycle date of the last forecast in the set of forecasts to run. Format is "YYYYMMDDHH".

``INCR_CYCL_FREQ``: (Default: 24)
   Increment in hours for Rocoto cycle frequency. The default is 24, which means cycl_freq=24:00:00.

``FCST_LEN_HRS``: (Default: 24)
   The length of each forecast in integer hours. (Or the short forecast length when there are different lengths.)

``LONG_FCST_LEN_HRS``: (Default: ``'{% if FCST_LEN_HRS < 0 %}{{ FCST_LEN_CYCL|max }}{% else %}{{ FCST_LEN_HRS }}{% endif %}'``)
   The length of the longer forecast in integer hours in a system that varies the length of the forecast by time of day. There is no need for the user to update this value directly, as it is derived from ``FCST_LEN_CYCL`` when ``FCST_LEN_HRS=-1``.

``FCST_LEN_CYCL``: (Default: ``- '{{ FCST_LEN_HRS }}'``)
   The length of forecast for each cycle in a given day (in integer hours). This is valid only when ``FCST_LEN_HRS = -1``. This pattern recurs for all cycle dates. Must have the same number of entries as cycles per day (as defined by 24/``INCR_CYCL_FREQ``), or if less than one day the entries must include the length of each cycle to be run. By default, it is set to a 1-item list containing the standard fcst length. 

.. hint::
   The interaction of ``FCST_LEN_HRS``, ``LONG_FCST_LEN_HRS``, and ``FCST_LEN_CYCL`` can be confusing. As an example, take an experiment with cycling every three hours, a short forecast length of 18 hours, and a long forecast length of 48 hours. The long forecasts are run at 0 and 12 UTC. Users would put the following entry in their configuration file: 

      .. code-block:: console

         FCST_LEN_HRS: -1
         FCST_LEN_CYCL: 
           - 48
           - 18
           - 18 
           - 18 
           - 48
           - 18
           - 18
           - 18

   By setting ``FCST_LEN_HRS: -1``, the experiment will derive the values of ``FCST_LEN_HRS`` (18) and ``LONG_FCST_LEN_HRS`` (48) for each cycle date. 

``FCST_GRID_DX``: (Default: null)
   The grid spacing of the forecast grid, in km. MET's Gaussian smoothers convert their ``GAUSSIAN_RADIUS`` (in km) to grid points by dividing it by ``FCST_GRID_DX``; all gridded verification is done on the forecast grid, so this is the only grid spacing they need. It has no default, so that the smoothing is never silently wrong for the grid (MET's own default, 81.27 km, is meant for a much coarser grid). Experiment generation fails if it is not set and any of these smoothers is used:

   * ``ensemble: NMEP``, if ``FLAG_NMEP`` is true and ``METHOD`` is ``GAUSSIAN`` or ``MAXGAUSS``
   * ``ensemble: EAS``, if ``FLAG_EAS`` is true (MET always smooths EAS)
   * ``regriddataplane``, if the workflow includes the RegridDataPlane task and ``REGRID_METHOD`` is ``GAUSSIAN`` or ``MAXGAUSS``

   It replaces the ``GAUSSIAN_DX`` settings of those sections.

.. _preexisting-dirs:

Pre-Existing Directory Parameter
------------------------------------
``PREEXISTING_DIR_METHOD``: (Default: "quit")
   This variable specifies how to handle an existing directory or file that has the same path as the experiment directory (``EXPTDIR``) of the current experiment, e.g. the experiment directory generated by a previous call to the experiment generation script using the same experiment name (``EXPT_SUBDIR``). Possible values for this variable are ``"delete"``, ``"rename"``, and ``"quit"``. The behavior for each of these values is as follows:

   * **"delete":** The preexisting directory or file is deleted and a new directory (having the same name as the original preexisting directory or file) is created.

   * **"rename":** The preexisting directory or file is renamed and a new directory (having the same name as the original preexisting directory or file) is created. The new name of the preexisting directory or file consists of its original name and the suffix "_old_YYYYMMDD_HHmmss", where ``YYYYMMDD_HHmmss`` is the full date and time of the rename.

   * **"quit":** The preexisting directory or file is left unchanged, but execution of the currently running script (e.g. the experiment generation script) is terminated. In this case, the preexisting directory or file must be handled manually before rerunning the script.

   If the preexisting directory or file is a symbolic link, the method is applied to the link itself, never to its target: ``"delete"`` removes the link, ``"rename"`` renames it, and ``"quit"`` stops as usual. The target is left unchanged, and the new experiment directory is then created as a real directory, not a link.

Detailed Output Messages
--------------------------
These variables are flags that indicate whether to print more detailed messages.

``VERBOSE``: (Default: true)
   Flag that determines whether the experiment generation and workflow task scripts print out extra informational messages. Valid values: ``True`` | ``False``

``DEBUG``: (Default: false)
   Flag that determines whether to print out very detailed debugging messages.  Note that if DEBUG is set to true, then VERBOSE will also be reset to true if it isn't already. It also makes the workflow's dependency checks list the obs flag files they are still waiting for each time the workflow is launched (with Rocoto, in the output of ``rocotorun``); this is off by default because in a large experiment the list is very long. Valid values: ``True`` | ``False``

.. _ensemble:

``ensemble:``
======================================

This section describes the valid ``ensemble:`` config settings.  A deterministic forecast is treated as an ensemble with a single member, so ``NUM_ENS_MEMBERS``, ``ENSMEM_INDX_MIN``, and ``ENS_TIME_LAG_HRS`` apply to it as well, and its member name (e.g. *mem000*) is used in its task names.

``DO_ENSEMBLE``: (Default: false)
   Flag that determines whether the forecast to verify is an ensemble.  If true, ``NUM_ENS_MEMBERS`` must be greater than 1, and the ensemble verification tasks (in ``parm/wflow/verify_ens.yaml``) may be included in the workflow.  If false, the forecast is deterministic (a single member), ``NUM_ENS_MEMBERS`` must be 1, and the ensemble verification tasks may not be included.  Valid values: ``True`` | ``False``

``NUM_ENS_MEMBERS``: (Default: 1)
   The number of forecast members to verify.  Must be 1 if ``DO_ENSEMBLE`` is set to false and greater than 1 if ``DO_ENSEMBLE`` is set to true.

``ENSMEM_INDX_MIN``: (Default: 0)
   The index of the first forecast member.  The members are numbered consecutively starting from this index, and these numbers are used in the member names (e.g. *mem000, mem001, ...*; see ``VX_NDIGITS_ENSMEM_NAMES``) that appear in task names, workflow flag files, and verification output.

   Set this to match the numbering of the forecast's ensemble members, e.g. to 1 for an ensemble whose member directories are named *mem001, mem002, ...*.  This makes the member names and indices used by the workflow match those of the forecast, which allows a single ``FCST_FN_TEMPLATE`` to be used for all members (see the description of ``FCST_FN_TEMPLATE``).  For a deterministic forecast, this is the index of its single member; e.g. to verify member *mem007* of an ensemble on its own, set ``DO_ENSEMBLE`` to false, ``NUM_ENS_MEMBERS`` to 1, and ``ENSMEM_INDX_MIN`` to 7.

``ENSMEM_INDX_MAX``: (Default: ``'{{ ensemble.ENSMEM_INDX_MIN + ensemble.NUM_ENS_MEMBERS - 1 }}'``)
   The index of the last forecast member.  This is calculated from ``ENSMEM_INDX_MIN`` and ``NUM_ENS_MEMBERS``, so it does not need to be set; if it is set, it must equal ``ENSMEM_INDX_MIN + NUM_ENS_MEMBERS - 1``.

``ENS_TIME_LAG_HRS``: (Default: ``'[ {% for m in range([1,ensemble.NUM_ENS_MEMBERS]|max) %} 0, {% endfor %} ]'``)
   List of time lags (in hours), one per forecast member, in order from member ``ENSMEM_INDX_MIN`` to member ``ENSMEM_INDX_MAX`` (i.e. the list must have exactly ``NUM_ENS_MEMBERS`` entries).  A member's time lag is the amount by which its initialization time precedes the cycle time, i.e. for a time-lagged member, the cycle time is not its initialization time (see ``FCST_FN_TEMPLATE`` for how to account for this in the file name template).  The time lag is applied for deterministic forecasts as well (as a one-entry list), except in the MODE, Point2Grid, RegridDataPlane, and TCRMW tasks, which always use a time lag of zero.  The default is a lag of zero for every member.

.. _tropical:

``tropical:``
======================================

This section describes the valid ``tropical:`` config settings. These settings (in addition to task-specific settings, see later sections) control behavior of tropical cyclone verification. 

``BASIN``: (Default: ``"AL"``)
   Two-character indicator of the tropical cyclone basin. Valid basins are listed in the `MET users guide <https://metplus.readthedocs.io/projects/met/en/latest/Users_Guide/config_options_tc.html#basin>`_

``STORM_IDS``: (Default: ``[ 00 ]``)
   AKA "storm numbers", a list of the numerical ID for each storm for which TC verification tasks should be run. Each entry can be specified as a two-digit numerical string or an integer. This must be specified in each experiment's config_vx.yaml; the default value '00' is invalid.

``ADECK_DIR``: (Default: ``'{{ verification.VX_FCST_INPUT_BASEDIR }}'``)
   The directory where "a-deck" forecast track files can be found. For more information on these files see `the RAL hurricanes page <https://hurricanes.ral.ucar.edu/realtime/index.php#about_adecks>`_

``ADECK_TEMPLATE``: (Default: ``"{cyclone}l.{init?fmt=%Y%m%d%H}.hfsa.trak.atcfunix"``)
   Format for A-deck forecast track file name. The {cyclone} and {init?fmt=%Y%m%d%H} templates are filled in by METplus at runtime; see the `METplus Users Guide <https://metplus.readthedocs.io/en/latest/Users_Guide/systemconfiguration.html#directory-and-filename-template-info>`_ for more info.

``MODEL``: (Default: ``"HFSA"``)
   The identifier for the forecast data to use for TCPAIRS and TCSTAT comparison. Valid options are 'HFSA' (HAFS-A) and 'HFSB' (HAFS-B).


-.. _VXParams:

``verification:``
=================================

This section describes the valid ``verification:`` config settings. These settings (in addition to task-specific settings, see later sections) control behavior of various verification tasks.

.. _GeneralVXParams:

General VX Parameters
---------------------------------

``VX_FIELD_GROUPS``: (Default: [ "APCP", "REFC", "RETOP", "SFC", "UPA" ])
  The groups of fields (some of which may consist of only a single field) on which
  to run verification. Valid values:
  ``"AOD"`` |``"APCP"`` | ``"ASNOW"`` | ``"GOESADP"`` | ``"GOESAOD"`` | ``"PM10"`` | ``"PM25"`` | ``"REFC"`` | ``"RETOP"`` | ``"SFC"`` | ``"UPA"``

``VX_OBTYPE_BY_FIELD_GROUP``: (Default: ``{SFC: "NDAS", UPA: "NDAS"}``)
   The type of observations to use for verifying each field group.  The keys are
   field groups and the values obs types.  A field group that can be verified
   against more than one obs type must have an entry; one that can be verified
   against only one may also have one, but its value must then be that obs
   type.  Any other value is rejected.  The field groups with a choice are:

   * ``SFC`` (surface): Surface fields may be verified against either
     ``"NDAS"`` (:term:`NDAS` prepbufr obs, regional, North America) or
     ``"GDAS"`` (:term:`GDAS` prepbufr obs, global).

   * ``UPA`` (upper air): Upper air fields may be verified against either
     ``"NDAS"`` or ``"GDAS"`` obs.

   Since a user config's ``VX_OBTYPE_BY_FIELD_GROUP`` is merged with the
   default, it only needs entries for the field groups whose obs types differ
   from the default ones.  Entries for field groups not in ``VX_FIELD_GROUPS``
   are allowed; they must still meet the rules above but are otherwise not
   used.  Only the obs of the types used are retrieved and processed.  The
   interval at which each obs type is available is set by
   ``<OBTYPE>_OBS_AVAIL_INTVL_HRS`` (e.g. ``NDAS_OBS_AVAIL_INTVL_HRS``).  See
   :numref:`Table %s <VXFieldGroupDescsTable>` for the obs types of all the
   field groups.

``VX_GDAS_SFC_INCLUDE_SFCSHP``: (Default: ``true``)
   Whether to verify the surface (``"SFC"``) field group against marine surface
   (SFCSHP: ship, buoy, and other marine platform) observations as well as land
   surface (ADPSFC) observations.  This applies only if ``SFC`` is verified
   against GDAS obs (see ``VX_OBTYPE_BY_FIELD_GROUP``); with NDAS obs, only
   ADPSFC obs are used.  If ``true``, MET computes
   the statistics separately for each of the two message types, and the output
   file names contain ``ADPSFC-SFCSHP`` instead of ``ADPSFC``.
   Valid values: ``true`` | ``false``

``VX_APCP_ACCUMS_HRS``: (Default: [ 1, 3, 6, 24 ])
   The accumulation intervals (in hours) to include in the verification of
   accumulated precipitation (APCP).  If ``VX_FIELD_GROUPS`` contains ``"APCP"``,
   then ``VX_APCP_ACCUMS_HRS`` must contain at least one element.  Otherwise,
   ``VX_APCP_ACCUMS_HRS`` will be ignored.  Valid values: ``1`` | ``3`` | ``6`` | ``24``

``VX_ASNOW_ACCUMS_HRS``: (Default: [ 6, 24 ])
   The accumulation intervals (in hours) to include in the verification of
   accumulated snowfall (ASNOW).  If ``VX_FIELD_GROUPS`` contains ``"ASNOW"``,
   then ``VX_ASNOW_ACCUMS_HRS`` must contain at least one element.  Otherwise,
   ``VX_ASNOW_ACCUMS_HRS`` will be ignored.  Valid values: ``6`` | ``12`` | ``18`` | ``24``

``VX_OUTPUT_BASEDIR``: (Default: ``'{{ workflow.EXPTDIR }}'``)
   Template for base (i.e. top-level) directory in which METplus will place
   its output.


METplus-Specific Parameters
-----------------------------------

``METPLUS_VERBOSITY_LEVEL``: (Default: ``2``)
   Logging verbosity level used by METplus verification tools. Valid values: 0 to 9, with 0 having the fewest log messages and 9 having the most. Levels 5 and above can result in very large log files and slower tool execution.


VX Parameters for Observations
-------------------------------------

.. note::

   The observation types that the SRW App can currently retrieve (if necessary)
   and use in verification are:

      * CCPA (Climatology-Calibrated Precipitation Analysis)
      * NOHRSC (National Operational Hydrologic Remote Sensing Center)
      * MRMS (Multi-Radar Multi-Sensor)
      * NDAS (NAM Data Assimilation System)
      * GDAS (Global Data Assimilation System)
      * AERONET (Aerosol Robotic Network)
      * AIRNOW (AirNow air quality reports)
      * GOESAOD (GOES satellite Aerosol Optical Depth)
      * GOESADP (GOES satellite Aerosol Detection Product)

   The script ``ush/get_obs.py`` contains further details on the files and
   directory structure of each obs type.

``[CCPA|NOHRSC|MRMS|NDAS|GDAS|AERONET|AIRNOW|GOESAOD|GOESADP]_OBS_AVAIL_INTVL_HRS``: (Defaults: [1|6|1|1|6|1|1|1|1])
  Time interval (in hours) at which the various types of obs are available
  in the default location (see ``OBS_DATA_STORE_`` variables)

  Note that MRMS and GOES files are in fact available every few minutes, but here
  we set the obs availability interval to 1 hour because verification of sub-hourly forecast output is not yet supported.

``[CCPA|NOHRSC|MRMS|NDAS|GDAS|AERONET|AIRNOW|GOESAOD|GOESADP]_OBS_DIR``: (Default: ``"{{ workflow.EXPTDIR }}/obs_data/[ccpa|nohrsc|mrms|ndas|gdas|aeronet|airnow|goesaod|goesadp]"``)
   Base directory in which CCPA, NOHRSC, MRMS, NDAS, GDAS, AERONET, AIRNOW, or GOES obs files needed by
   the verification tasks are located.  If the files do not exist, they
   will be retrieved and placed under this directory.  Note that:

   * If the obs files need to be retrieved (e.g. from NOAA's HPSS), because
     they are not already staged on disk, then the user must have write
     permission to this directory.  Otherwise, the ``get_obs`` workflow 
     tasks that attempt to create these files will fail.

   * CCPA obs contain errors in the metadata for a certain range of dates
     that need to be corrected during obs retrieval.  This is described
     in more detail in the script ``ush/get_obs.py``.

``OBS_[CCPA|NOHRSC|MRMS|NDAS|GDAS|AERONET|AIRNOW|GOESAOD|GOESADP]_FN_TEMPLATES``:
     **Defaults:**

     ``OBS_CCPA_FN_TEMPLATES``:
        .. code-block:: console

           [ 'APCP',
           '{valid?fmt=%Y%m%d}/ccpa.t{valid?fmt=%H}z.{{ "%02d" % verification.CCPA_OBS_AVAIL_INTVL_HRS }}h.hrap.conus.gb2']

     ``OBS_NOHRSC_FN_TEMPLATES``:
        .. code-block:: console

           [ 'ASNOW',
             'sfav2_CONUS_{{ verification.NOHRSC_OBS_AVAIL_INTVL_HRS }}h_{valid?fmt=%Y%m%d%H}_grid184.grb2' ]

     ``OBS_MRMS_FN_TEMPLATES``:
        .. code-block:: console

           [ 'REFC', '{valid?fmt=%Y%m%d}/MergedReflectivityQCComposite_00.50_{valid?fmt=%Y%m%d}-{valid?fmt=%H%M%S}.grib2',
             'RETOP', '{valid?fmt=%Y%m%d}/EchoTop_18_00.50_{valid?fmt=%Y%m%d}-{valid?fmt=%H%M%S}.grib2' ]

     ``OBS_NDAS_FN_TEMPLATES``:
        .. code-block:: console

           [ 'SFCandUPA', 'prepbufr.ndas.{valid?fmt=%Y%m%d%H}' ]

     ``OBS_GDAS_FN_TEMPLATES``:
        .. code-block:: console

           [ 'SFCandUPA', 'prepbufr.gdas.{valid?fmt=%Y%m%d%H}' ]

     ``OBS_AERONET_FN_TEMPLATES``:
        .. code-block:: console

           [ 'AOD', '{valid?fmt=%Y%m%d}/{valid?fmt=%Y%m%d}.lev15' ]

     ``OBS_AIRNOW_FN_TEMPLATES``:
        .. code-block:: console

           [ 'PM', '{valid?fmt=%Y%m%d}/HourlyData_{valid?fmt=%Y%m%d%H}.dat' ]

     ``OBS_GOESAOD_FN_TEMPLATES``:
        .. code-block:: console

           [ 'GOESAOD', '{valid?fmt=%Y%m%d}/OR_ABI-L2-AODF_G16_{valid?fmt=%Y%m%d%H}.nc' ]

     ``OBS_GOESADP_FN_TEMPLATES``:
        .. code-block:: console

           [ 'GOESADP', '{valid?fmt=%Y%m%d}/OR_ABI-L2-ADPF_G16_{valid?fmt=%Y%m%d%H}.nc' ]

   File name templates for various obs types.  These are meant to be used
   in METplus configuration files and thus contain METplus time formatting
   strings.  Each of these variables is a python list containing pairs of
   values.  The first element of each pair specifies the verification field
   group(s) for which the file name template will be needed, and the second
   element is the file name template itself, which may include a leading
   relative directory.  (Here, by "verification field group", we mean a
   group of fields that is verified together in the workflow; see the
   description of the variable ``VX_FIELD_GROUPS``.)  For example, for CCPA
   obs, the variable name is ``OBS_CCPA_FN_TEMPLATES``.  From the default value
   of this variable given above, we see that if ``CCPA_OBS_AVAIL_INTVL_HRS``
   is set to 1 (i.e. the CCPA obs are assumed to be available every hour)
   and the valid time is 2024042903, then the obs file (including a relative
   path) to look for and, if necessary, create is

       ``20240429/ccpa.t03z.01h.hrap.conus.gb2``

   This file will be used in the verification of fields under the APCP
   field group (which consist of accumulated precipitation for the
   accumulation intervals specified in ``VX_APCP_ACCUMS_HRS``).

   Note that:

   * The file name templates are relative to the obs base directories given in
     the variables

         ``[CCPA|NOHRSC|MRMS|NDAS|GDAS]_OBS_DIR``

     defined above.  Thus, the template for the full path to the obs files
     is given, e.g. for CCPA obs, by

         .. code-block:: console

            CCPA_OBS_DIR/OBS_CCPA_FN_TEMPLATES[1]

     where the ``[1]`` indicates the second element of the list ``OBS_CCPA_FN_TEMPLATES``.

   * The file name templates may represent file names only, or they may
     include leading relative directories.

   * The default values of these variables for the CCPA, NOHRSC, NDAS, and
     GDAS obs types contain only one pair of values (because these obs types
     contain only one set of files that we use in the verification) while
     the default value for the MRMS obs type contains two pairs of values,
     one for the set of files that contains composite reflectivity data
     and another for the set that contains echo top data.  This is simply
     because the MRMS obs type does not group all its fields together into
     one set of files as does, for example, the NDAS obs type.

   * Each file name template must contain full information about the year,
     month, day, and hour by including METplus time formatting strings for
     this information.  Some of this information (e.g. the year, month,
     and day) may be in the relative directory portion of the template and
     the rest (e.g. the hour) in the file name, or there may be no relative
     directory portion and all of this information may be in the file name,
     but all four pieces of timing information must be present somewhere in
     each template as METplus time formatting strings.  If not, obs files
     created by the ``get_obs`` tasks for different days might overwrite each
     other.

   * The workflow generation scripts create a ``get_obs`` task for each obs
     type that is needed in the verification and for each day on which that
     obs type is needed at at least some hours.  That ``get_obs`` task first
     checks whether all the necessary obs files for that day already exist
     at the locations specified by the full path template(s) (which are
     obtained by combining the base directories [CCPA|NOHRSC|MRMS|NDAS|GDAS]_OBS_DIR
     with the file name template(s)).  If for a given day one or more of
     these obs files do not exist on disk, the ``get_obs`` task will retrieve
     "raw" versions of these files from a data store (e.g. NOAA's HPSS)
     and will place them in a temporary "raw" directory.  It will then
     move or copy these raw files to the locations specified by the full
     path template(s).

   * The raw obs files, i.e. the obs files as they are named and arranged
     in the data stores and retrieved and placed in the raw directories,
     may be arranged differently and/or have names that are different from
     the ones specified in the file name templates.  If so, they are renamed
     while being moved or copied from the raw directories to the locations
     specified by the full path template(s).  (The lists of templates for
     searching for and retrieving files from the data stores is different
     than the METplus templates described here; the former are given in
     the data retrieval configuration file at ``parm/data_locations.yml``.)

   * When the run scripts for the various vx tasks are converted from bash
     to python scripts, these variables should be converted from python
     lists to python dictionaries, where the first element of each pair
     becomes the key and the second becomes the value.  This currently
     cannot be done due to limitations in the workflow on converting
     python dictionaries to bash variables.

``REMOVE_RAW_OBS_DIRS``: (Default: ``True``)
   Flag specifying whether to remove the "raw" observation directories
   after retrieving the specified type of obs (CCPA, NOHRSC, MRMS, or
   NOHRSC) from a data store (e.g. NOAA's HPSS).  The raw directories
   are the ones in which the observation files are placed immediately
   after pulling them from the data store but before performing any
   processing on them such as renaming the files and/or reorganizing
   their directory structure.

``OBS_CCPA_APCP_FN_TEMPLATE_PCPCOMBINE_OUTPUT``:
   **Default:**

   .. code-block:: console

      ccpa.hrap.conus.${FIELD_GROUP}${ACCUM_HH}h.{valid?fmt=%Y%m%d%H?shift=-${ACCUM_HH}H}_to_{valid?fmt=%Y%m%d%H}.nc

   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's PcpCombine tool on
   CCPA observations.  These files will contain observed accumulated
   precipitation in NetCDF format for various accumulation intervals.

``OBS_NOHRSC_ASNOW_FN_TEMPLATE_PCPCOMBINE_OUTPUT``: 
   **Default:**

   .. code-block:: console

      sfav2_CONUS_{{ "%d" % NOHRSC_OBS_AVAIL_INTVL_HRS }}h_{valid?fmt=%Y%m%d%H}_grid184.grb2_a${ACCUM_HH}h.nc

   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's PcpCombine tool on
   NOHRSC observations.  These files will contain observed accumulated
   snowfall for various accumulation intervals.

``OBS_AERONET_FN_TEMPLATE_ASCII2NC_OUTPUT``: (Default: ``'hourly_aeronet_obs_{valid?fmt=%Y%m%d}00.nc'``)
   
   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's ASCII2NC tool on
   AERONET observations.

``OBS_AIRNOW_FN_TEMPLATE_ASCII2NC_OUTPUT``: (Default: ``'hourly_airnow_obs_{valid?fmt=%Y%m%d}00.nc'``)
   
   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's ASCII2NC tool on
   AIRNOW observations.  

``AIRNOW_INPUT_FORMAT``: (Default: ``"airnowhourlyaqobs"``)
   Observation format for ASCII Airnow observations. Observations retrieved from HPSS are in
   "airnowhourlyaqobs" format, observations retrieved from AWS are generally in "airnowhourly" format.
   For more information see the
   `METplus users guide <https://metplus.readthedocs.io/projects/met/en/latest/Users_Guide/reformat_point.html#ascii2nc-tool>`_

``FCST_SMOKE_TYPE``: (Default: ``RRFS``)
   Different forecast model data have different particulate matter variables that must be verified differently
   with AIRNOW observations.  Valid options are ``RRFS`` and ``HRRR``.

``OBS_DATA_STORE_[CCPA|NOHRSC|MRMS|NDAS|GDAS|AERONET|AIRNOW|GOESAOD|GOESADP]``: (Defaults: ``[hpss|hpss|hpss|hpss|hpss|hpss|hpss|aws|aws]``)
   Data repository to retrieve observation data from. Valid values are "aws" and/or "hpss", see
   ``parm/data_locations.yaml`` for info on these data stores.

``OBS_NDAS_SFCandUPA_FN_TEMPLATE_PB2NC_OUTPUT``: (Default: ``'{{ verification.OBS_NDAS_FN_TEMPLATES[1] }}.nc'``)
   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's Pb2nc tool on the 
   prepbufr files in NDAS observations.  These files will contain the
   observed surface (SFC) and upper-air (UPA) fields in NetCDF format
   (instead of NDAS's native prepbufr format).

``OBS_GDAS_SFCandUPA_FN_TEMPLATE_PB2NC_OUTPUT``: (Default: ``'{{ verification.OBS_GDAS_FN_TEMPLATES[1] }}.nc'``)
   Same as ``OBS_NDAS_SFCandUPA_FN_TEMPLATE_PB2NC_OUTPUT`` but for GDAS
   observations.

``NUM_MISSING_OBS_FILES_MAX``: (Default: 0)
   For verification tasks that need observational data, this specifies
   the maximum number of observation files that may be missing.  If more
   than this number are missing, the verification task will error out.


VX Parameters for Forecasts
----------------------------------

``VX_FCST_MODEL_NAME``: (Default: ``'srw'``)
   String that specifies a descriptive name for the model being verified.
   This is used in forming the names of the verification output files and
   is also included in the contents of those files.

``VX_FCST_OUTPUT_INTVL_HRS``: (Default: 1)
   The forecast output interval (in hours) to assume for verification
   purposes.

``VX_FCST_INPUT_BASEDIR``: (Default: ``'{{ workflow.EXPTDIR }}'``)
   METplus template for the name of the base (i.e. top-level) directory
   containing the forecast files to use as inputs to the verification
   tasks.

``FCST_SUBDIR_TEMPLATE``: (Default: ``'{init?fmt=%Y%m%d%H?shift=-${time_lag}}{{ "/${ensmem_name}" if ensemble.DO_ENSEMBLE }}/postprd'``)

   METplus template for the name of the subdirectory containing forecast
   files to use as inputs to the verification tasks.

``FCST_FN_TEMPLATE``: (Default: ``'srw.t{init?fmt=%H?shift=-${time_lag}}z.prslev.f{lead?fmt=%HHH?shift=${time_lag}}.{{ verification.VX_FCST_MODEL_NAME }}.grib2'``)
   METplus template for the names of the forecast files to use as inputs
   to the verification tasks.  This can be a single string, which is then
   used for all forecast members, or a list of strings with one entry per
   member, in order from member ``ENSMEM_INDX_MIN`` to member
   ``ENSMEM_INDX_MAX`` (i.e. with ``NUM_ENS_MEMBERS`` entries).  In either
   case, the template may contain the following variables, which are
   replaced by the corresponding values for each member:

   * ``${ensmem_name}``: the member's name (e.g. *mem002*)
   * ``${ensmem_indx}``: the member's index, zero-padded to
     ``VX_NDIGITS_ENSMEM_NAMES`` digits (e.g. *002*)
   * ``${time_lag}``: the member's time lag (from ``ENS_TIME_LAG_HRS``), in
     seconds

   For example, if the files of member 2 are named

   .. code-block:: console

      mem002/fcst.m002.f006.grib2

   the single template

   .. code-block:: console

      '${ensmem_name}/fcst.m${ensmem_indx}.f{lead?fmt=%HHH}.grib2'

   can be used for all members (with ``ENSMEM_INDX_MIN`` set to match the
   forecast's numbering).

   For a time-lagged member (see ``ENS_TIME_LAG_HRS``), the cycle time is
   not the member's initialization time: the member was initialized earlier,
   by its time lag.  When looking for the member's files, METplus fills in
   ``{init}`` with the cycle time and ``{lead}`` with the cycle's lead time,
   so the template must shift both by ``${time_lag}`` (in seconds):

   * ``shift=-${time_lag}`` in ``{init}`` moves the initialization time back
     to the member's actual initialization time;
   * ``shift=${time_lag}`` in ``{lead}`` lengthens the lead time by the lag,
     which restores the valid time to the intended one (the cycle time plus
     the cycle's lead time).

   For example, with the template

   .. code-block:: console

      'fcst.t{init?fmt=%H?shift=-${time_lag}}z.f{lead?fmt=%HHH?shift=${time_lag}}.grib2'

   for a member with a 12-hour lag, at cycle 12Z and lead hour 6 (valid at
   18Z), the member was initialized at 00Z, and its forecast valid at 18Z
   has lead hour 18, so the file read is *fcst.t00z.f018.grib2*.  If the
   initialization time also appears in a directory name, it must be shifted
   there as well.

   If the names of the subdirectories containing the forecast files depend
   on the forecast time or the member, i.e. contain METplus time fields
   (e.g. ``{init?fmt=%Y%m%d%H?shift=-${time_lag}}``) or ``${...}`` variables
   (e.g. ``${ensmem_name}``), include those subdirectories here rather than
   in ``VX_FCST_INPUT_BASEDIR``.

``FCST_FN_TEMPLATE_PCPCOMBINE_OUTPUT``:
   **Default:**

   .. code-block:: console
 
      srw.t{init?fmt=%H}z.prslev.{{ verification.VX_FCST_MODEL_NAME }}.${FIELD_GROUP}${ACCUM_HH}h.{valid?fmt=%Y%m%d%H?shift=-${ACCUM_HH}H}_to_{valid?fmt=%Y%m%d%H}.nc

   METplus template for the names of the NetCDF files generated by the
   workflow verification tasks that call METplus's PcpCombine tool on
   forecast output.  These files will contain forecast accumulated
   precipitation in NetCDF format for various accumulation intervals.

``VX_CLIMO_MEAN_INPUT_DIR``, ``VX_CLIMO_MEAN_INPUT_TEMPLATE``: (Default: ``''``)
   Directory and METplus file name template of the files containing the
   mean of the climatology to use in the GridStat and PointStat
   verification tasks, e.g. for anomaly statistics.  The template is
   relative to the directory and may include subdirectories, which may
   contain METplus time templates (e.g. ``{valid?fmt=%m}/...``); any
   time-dependent subdirectories should be included in the template
   rather than in the directory.  For example, for the NCEP 1x1-degree
   daily climatology, these may be set to ``'/path/to/climo'`` and
   ``'cmean_1d.1979{valid?fmt=%m%d}'``.  If these are left empty, no
   climatology is used.  The climatology files are assumed to contain the
   verified fields with the same names and levels as in the forecast
   files.  If ``VX_CLIMO_MEAN_INPUT_DIR`` is set, the PointStat tasks also
   write SAL1L2 lines (partial sums of anomalies from the climatological
   mean) to their output.

``VX_CLIMO_STDEV_INPUT_DIR``, ``VX_CLIMO_STDEV_INPUT_TEMPLATE``: (Default: ``''``)
   Same as ``VX_CLIMO_MEAN_INPUT_DIR`` and ``VX_CLIMO_MEAN_INPUT_TEMPLATE``
   but for the standard deviation of the climatology (e.g.
   ``'/path/to/climo'`` and ``'cstdv_1d.1979{valid?fmt=%m%d}'`` for the NCEP
   1x1-degree climatology).

``VX_NDIGITS_ENSMEM_NAMES``: (Default: 3)
   Number of digits to assume/use in the forecast ensemble member identifier
   string used in directory and file names and other instances in which the
   ensemble member needs to be identified.  For example, if this is set to
   3, the identifier for ensemble member 4 will be "mem004", while if it's
   set to 2, the identifier will be "mem04".  The same number of digits is
   used for ``${ensmem_indx}`` in ``FCST_FN_TEMPLATE`` (e.g. "004" or "04").
   Set this to match the number of digits in the member numbers used by the
   forecast (e.g. in its directory or file names).

``NUM_MISSING_FCST_FILES_MAX``: (Default: 0)
   For verification tasks that need forecast data, this specifies the
   maximum number of forecast files that may be missing.  If more than
   this number are missing, the verification task will exit with an error.

``VX_MASKS``: (Default: ``['FULL']``)
   Names of the verification masks, i.e. the regions to verify over.  The workflow does not check
   that each region overlaps the forecast domain.  ``VX_MASKS`` may not be empty, and each name
   may be listed only once.  Each name must be one of the following, which are checked in this
   order:

   * ``FULL``, the whole verification domain.  The whole domain is verified only if ``VX_MASKS``
     lists ``FULL``.

   * The name of a mask file.  The workflow uses the file ``<name>.poly`` or ``<name>.nc`` in the
     first of the following directories that contains one:

     #. ``VX_MASK_DIR`` (if set), which contains the user's own masks.
     #. ``parm/metplus/vx_masks`` in the workflow, which contains the masks that come with the
        workflow.
     #. ``share/met/poly`` in the MET installation (``MET_INSTALL_DIR``), which contains the masks
        that come with MET, e.g. ``CONUS``, ``EAST`` and ``WEST`` (see the
        `MET User's Guide <https://metplus.readthedocs.io/projects/met/en/latest/Users_Guide/appendixB.html#grids>`__).

     A ``.poly`` file lists the latitudes and longitudes of the vertices of a polygon.  A ``.nc``
     file is a NetCDF file containing a gridded mask, e.g. one made with MET's ``gen_vx_mask``
     tool (see ``VX_MASK_DIR``).  A directory may not contain both a ``.poly`` and a ``.nc`` file
     for the same mask.  If a mask has a file in more than one of the directories, the first one
     found is used, and the experiment generation log says which.

   * The name of a grid built into MET, e.g. the NCEP grid ``G212``, in which case the region is
     the area of that grid (see the MET source code file
     `find_grid_by_name.h <https://github.com/dtcenter/MET/blob/develop/src/libcode/vx_grid/find_grid_by_name.h>`__
     for the grids built into MET).  For each name that is not ``FULL`` and has no mask file, the
     workflow runs MET's ``gen_vx_mask`` tool during experiment generation to check whether MET
     knows a grid of that name.

   If a name is none of these, experiment generation stops with an error that lists the
   directories searched.  ``FULL`` and the names of the grids built into MET are reserved: no mask
   file in ``VX_MASK_DIR`` or ``parm/metplus/vx_masks`` may have one of these names.

   Grid-Stat, Point-Stat and Ensemble-Stat verify over each region separately.  MODE takes at
   most one grid (``FULL`` or a grid built into MET) and one mask file, so it uses only the first
   grid and the first mask file in ``VX_MASKS``, and verifies over the area where they overlap.
   If ``VX_MASKS`` contains other grids or mask files, MODE ignores them, and a warning naming
   them is written to the experiment generation log (if the workflow contains MODE tasks) and to
   the MODE task's log.  To have MODE use a different grid or mask file, list it before the other
   grids or mask files.  For example, with ``EAST`` and ``WEST`` the names of mask files and
   ``G212`` the name of a grid built into MET:

   .. list-table::
      :header-rows: 1

      * - ``VX_MASKS``
        - Region MODE verifies
      * - ``['FULL']``
        - The whole domain
      * - ``['EAST']``
        - ``EAST``
      * - ``['FULL', 'EAST']``
        - ``EAST``
      * - ``['EAST', 'WEST']``
        - ``EAST`` (``WEST`` is ignored)
      * - ``['FULL', 'G212']``
        - The whole domain (``G212`` is ignored)
      * - ``['G212', 'EAST']``
        - The overlap of ``G212`` and ``EAST``

   The script ``parm/metplus/vx_masks/plot_met_poly_points.py`` plots the polygon in a ``.poly``
   file on a map.

``VX_MASK_DIR``: (Default: ``''``)
   Directory containing the user's own verification mask files (see ``VX_MASKS``).  A file in this
   directory takes precedence over one of the same name in ``parm/metplus/vx_masks`` or the MET
   installation.  If empty, it is not searched.  It must be an absolute path to an existing
   directory.  To specify a directory in the clone of the workflow, use the top-level directory of
   the clone, i.e. ``user.HOMEdir``, in the value of ``VX_MASK_DIR``, e.g.
   ``'{{ user.HOMEdir }}/my_masks'``.

   A gridded (``.nc``) mask can be made with MET's ``gen_vx_mask`` tool from, for example, a
   ``.poly`` file, a shapefile, or a threshold on a gridded field (see the
   `MET User's Guide <https://metplus.readthedocs.io/projects/met/en/latest/Users_Guide/masking.html>`__).
   For example, the following commands (from
   `METplus Discussion #3186 <https://github.com/dtcenter/METplus/discussions/3186>`__) make a mask
   of the US states of Oregon, Washington and California on NCEP grid G184, using the Natural Earth
   shapefile of states and provinces, ``ne_110m_admin_1_states_provinces`` (from
   https://www.naturalearthdata.com/downloads/110m-cultural-vectors/):

   .. code-block:: console

      gis_dump_dbf ne_110m_admin_1_states_provinces.dbf > dbf.txt
      gen_vx_mask G184 ne_110m_admin_1_states_provinces.shp OR_WA_CA.nc -type shape \
                  -shape_str name Oregon,Washington,California -name OR_WA_CA

   MET's ``gis_dump_dbf`` utility prints the attributes of each shape in the shapefile, which show
   how to select shapes with ``-shape_str`` (here, the states' names are in the ``name``
   attribute).  ``-shape_str name ...`` selects the shapes whose ``name`` attribute is one of the
   given strings, and ``-name`` sets the name of the mask variable in the file.  ``gen_vx_mask``
   can also be run several times, passing the output of one run as the input grid of the next, to
   combine masks.  Name the file ``<name>.nc``, where ``<name>`` is the name listed in
   ``VX_MASKS`` (here, ``OR_WA_CA``), and put it in ``VX_MASK_DIR``.  The mask's grid need not be
   the verification grid: Grid-Stat and Point-Stat both accept a mask on a different grid, and
   Grid-Stat regrids it to the verification grid using nearest-neighbor interpolation.  A mask on
   a finer grid gives more accurate region edges.

   A grid built into MET can be listed in ``VX_MASKS`` by name and needs no mask file.  To verify
   over the area of any other grid, e.g. the domain of a different model, make a mask of it with
   ``gen_vx_mask -type grid``, giving a file that contains data on that grid (e.g. one of the
   model's output files) in place of the shapefile above, for example:

   .. code-block:: console

      gen_vx_mask G184 model_output.grib2 MODEL_DOMAIN.nc -type grid -name MODEL_DOMAIN

   Then list ``MODEL_DOMAIN`` in ``VX_MASKS`` and put ``MODEL_DOMAIN.nc`` in ``VX_MASK_DIR``.

``VX_NPROCS``: (Default: 1)
   Number of processes to run in parallel within each job that runs a METplus tool on a set of
   hours (forecast hours, or observation valid hours for PB2NC); the hours are divided among the
   processes.  Here, a "job" is a single run of a Rocoto task for a given cycle (i.e. a single
   batch job submitted by the workflow manager, Rocoto, to the job scheduler, e.g. Slurm).  The
   value of ``VX_NPROCS`` is the default value used for the ``NPROCS`` setting of each
   tool-specific section (e.g. ``gridstat.NPROCS``), which can be set separately for each tool.
   A tool's ``NPROCS`` also determines the number of cores requested for its jobs (one per
   process) and, by default, their memory (``execution.memory``).

   To check whether these settings fit, look at the end of a task's log in ``$EXPTDIR/log``.  Each
   job prints its elapsed time, the most memory it used at any one moment, its memory limit, and
   how many of its processes were killed because it ran out of memory (the ``Job resources:``
   line).  Jobs that run METplus tools also print the time and peak memory
   of each METplus run, and a summary of them.  See :numref:`Section %s <TaskResources>` for
   details.


.. _TaskSpecificSections:

Task-specific sections
======================

The following sections of the config file all apply to a specific workflow task, which usually runs a single MET/METplus task.
Unlike the above sections, each of these sections contains an ``execution:`` subsection where runtime settings for that particular job can be set.

.. _point2grid:

``point2grid:``
----------------------------------

This section describes the valid ``point2grid:`` config settings.

``execution:``
   ``walltime``: (Default: ``'01:00:00'``)

   ``memory``: (Default: ``'{{ 2 * point2grid.NPROCS }}G'``)

``REGRID_METHOD``: (Default: ``'BILIN'``)
   The method to interpolate point observations to the specified grid.

``GOES_QC_FLAGS``: (Default: ``'0,1'``)
  Comma-separated string indicating which DQF (quality control) flags to keep for GOES observations. Described in GOES_ABI_products_PUG-L2+-vol5.pdf 

  * 0: high quality
  * 1: medium quality
  * 2: low quality
  * 3: no retrieval quality flag

``NPROCS``: (Default: ``'{{ verification.VX_NPROCS }}'``)
   The number of processes to run in parallel in each Point2Grid job; each process runs Point2Grid
   (through METplus) on its share of the forecast hours for which the point obs need to be gridded
   onto the forecast grid (see ``VX_NPROCS``)

.. _regriddataplane:

``regriddataplane:``
----------------------------------

This section describes the valid ``regriddataplane:`` config settings.

``execution:``
   ``walltime``: (Default: ``'00:30:00'``)

   ``memory``: (Default: ``'{{ 10 * regriddataplane.NPROCS }}G'``)

``NPROCS``: (Default: ``'{{ verification.VX_NPROCS }}'``)
   The number of processes to run in parallel in each RegridDataPlane job; each process runs
   RegridDataPlane (through METplus) on its share of the forecast hours for which the obs need to
   be interpolated onto the forecast grid (see ``VX_NPROCS``)

``REGRID_METHOD``: (Default: ``MAXGAUSS``)
   Regridding method. See https://metplus.readthedocs.io/projects/met/en/latest/Users_Guide/reformat_grid.html#optional-arguments-for-regrid-data-plane for valid options

``GAUSSIAN_RADIUS``: (Default: 20)
   The standard deviation (sigma) of the Gaussian smoother, in km (an integer). Only used if ``REGRID_METHOD`` is ``GAUSSIAN`` or ``MAXGAUSS``, which also need ``workflow: FCST_GRID_DX``: MET uses a sigma of ``GAUSSIAN_RADIUS / FCST_GRID_DX`` grid points of the forecast grid, onto which the obs are regridded.



.. _mode: 

``mode:``
----------------------------
     
This section describes the valid ``mode:`` config settings.
     
``execution:``
   ``walltime``: (Default: ``'01:00:00'``)

   ``memory``: (Default: ``'{{ 10 * mode.NPROCS }}G'``)

``NPROCS``: (Default: ``'{{ verification.VX_NPROCS }}'``)
   The number of processes to run in parallel in each MODE job; each process runs MODE (through
   METplus) on its share of the forecast hours (see ``VX_NPROCS``)

``CONV_RADIUS``: (Default: ``[ 5 ]``)
   The radius of a circular convolution applied to the raw fields for defining MODE objects. This variable is a list, as multiple convolutional radii may be specified.

``CONV_THRESH``: (Default: ``['>=0']``)
  
  The value threshold defining what consitutes an object. Multiple values may be specified for multiple output convolutions. The threshold used should depend on the observation type; for example, 20, 30, or 40 (dBZ) are typically used for radar reflectivity.

``MERGE_FLAG``: (Default: ``'NONE'``)
  
  The merging techinque to use for MODE objects. Valid values are NONE, THRESH, ENGINE, or BOTH

``MERGE_THRESH``: (Default: ``['>=5']``)
   
  The threshold value(s) to be applied to the convolved field to define objects. Larger values will result in larger/more-merged objects. Should be the same length as ``CONV_THRESH``. No effect unless MERGE_FLAG=``THRESH`` or ``BOTH``

``GRID_RES``: (Default: ``0``)
   
  Nominal grid resolution in kilometers.

``TOTAL_INTEREST_THRESH``: (Default: ``0.7``)
   
  A value between 0 and 1 that controls how MODE objects are matched. Higher values will increase the strictness of the comparison (decreasing the number of matches), and vice versa

``OUTPUT_TEMPLATE``: (Default: ``'MODE_GOESAOD_{init?fmt=%Y%m%d%H}'``)
   
  Template for MODE output filenames

.. _tcpairs:

``tcpairs:``
----------------------------

This section describes the valid ``tcpairs:`` config settings.

``execution:``
   ``walltime``: (Default: ``'00:10:00'``)

   ``memory``: (Default: ``'2G'``)

``TECH_ID_VX``: (Default: ``'OFCL'``)

  The identifier for the best track data to use for TCPAIRS comparison, as read in from the ATCF-format input file. Valid values are documented here: https://ftp.nhc.noaa.gov/atcf/docs/nhc_techlist.dat

``OUTPUT_TEMPLATE``: (Default: ``'tc_pairs.{{ tropical.MODEL }}.{{ tropical.BASIN }}{cyclone}{init?fmt=%Y}'``)

  Template for output file(s) from TCPAIRS. ``{basin}``, ``{cyclone}``, and ``{init}`` are substituted in the METplus process, not in the workflow. The final filename will have the ".tcst" extension added to it

.. _tcstat:

``tcstat:``
----------------------------

This section describes the valid ``tcstat:`` config settings.

``execution:``
   ``walltime``: (Default: ``'00:10:00'``)

   ``memory``: (Default: ``'2G'``)

``SUMMARY_FILE``: (Default: ``'tc_stat_summary.{{ tropical.MODEL }}.{{ tropical.BASIN }}{cyclone}_{init?fmt=%Y}.tcst'``)

  Filename for TCstat summary output

``RI_FILE``: (Default: ``'tc_rirw.{{ tropical.MODEL }}.{{ tropical.BASIN }}{cyclone}_{init?fmt=%Y}.tcst'``)

  Filename for TCstat rapid intensification statistics output

.. _tcrmw:

``tcrmw:``
----------------------------

This section describes the valid ``tcrmw:`` config settings.

``execution:``
   ``walltime``: (Default: ``'00:30:00'``)

   ``memory``: (Default: ``'2G'``)

``OUTPUT_TEMPLATE``: (Default: ``'tc_rmw_{{ tropical.MODEL }}.{{ tropical.BASIN }}{cyclone}{date?fmt=%Y}.nc'``)

  Template for output file(s) from TCRMW. ``{cyclone}`` and ``{date}`` are substituted in the METplus process, not in the workflow.




