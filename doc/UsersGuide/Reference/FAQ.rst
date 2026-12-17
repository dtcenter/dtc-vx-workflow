.. _FAQ:

****
FAQ
****

.. contents::
   :depth: 2
   :local:

===========================
Configuring an Experiment
===========================

.. _DefineExptName:

How do I define an experiment name?
====================================

The name of the experiment is set in the ``workflow:`` section of the ``config.yaml`` file using the variable ``EXPT_SUBDIR``.
See :numref:`Section %s <UserSpecificConfig>` and/or :numref:`Section %s <DirParams>` for more details.

.. _SetTasks:

How can I select which workflow tasks to run?
===============================================

The ``parm/wflow`` directory contains several YAML files that each define a group of workflow tasks that are typically run together, such as ``get_obs.yaml``, ``preprocessing.yaml``, ``verify_det.yaml``, ``verify_ens.yaml``, ``mode.yaml`` and ``verify_tc.yaml``. The task groups to run are listed in ``workflow: taskgroups:``; the default is

.. code-block:: yaml

   workflow:
     taskgroups:
       - parm/wflow/get_obs.yaml
       - parm/wflow/preprocessing.yaml
       - parm/wflow/verify_det.yaml

To run a different set of tasks, list the task groups you want in ``workflow: taskgroups:`` in ``config.yaml``; the list replaces the default one.

.. _change-default-params:

How can I change the walltime, memory, or other resources of a workflow task?
==============================================================================

Each task-specific section of the configuration file (e.g., ``gridstat:``, ``genensprod:``, ``ensemblestat:``) has an ``execution:`` subsection that sets the resources requested for that task's jobs. To change them, set them in that section of ``config.yaml``. For example, to give GridStat jobs two hours and 8 GB of memory:

.. code-block:: yaml

   gridstat:
     execution:
       walltime: 02:00:00
       memory: 8G

The default ``memory`` of most tasks depends on the number of processes the task runs in parallel (``NPROCS`` in the same section, which defaults to ``verification.VX_NPROCS``), so setting ``NPROCS`` also changes the memory requested unless ``memory`` is set as well. The settings in each section are described in :numref:`Section %s <TaskSpecificSections>`. To find out how much time and memory a task actually needs, see :numref:`Section %s <TaskResources>`.

.. _NewExpt:

How can I configure and run a new experiment?
==============================================

If you have logged out since you last used the workflow, first reactivate its Python environment (see :numref:`Section %s <SetUpPythonEnv>`):

.. include:: ../../doc-snippets/load-env.rst

Then update the experiment parameters in ``ush/config.yaml`` (see :numref:`Section %s <UserSpecificConfig>`; parameters and valid values are listed in :numref:`Section %s <ConfigWorkflow>`), and generate the new experiment by running ``./generate_wflow.py`` from the ``ush`` directory.

Changing ``ush/config.yaml`` doesn't affect experiments that were already generated: when an experiment is generated, everything it needs is copied or linked to its experiment directory, including a copy of ``config.yaml``, so the settings of a previous experiment can be found there. Give the new experiment a different ``EXPT_SUBDIR``, or set ``PREEXISTING_DIR_METHOD: rename``. With the default, ``PREEXISTING_DIR_METHOD: quit``, experiment generation stops if the experiment directory already exists.

===========================================
Running an Experiment and Troubleshooting
===========================================

.. _RestartTask:

How do I restart a DEAD task?
=============================

If something goes wrong with the workflow, a task may end up in the DEAD state:

.. code-block:: console

   rocotostat -w vx_wflow.xml -d vx_wflow.db -v 10
          CYCLE            TASK        JOBID    STATE    EXIT STATUS  TRIES DURATION
   =================================================================================
   202605131200    get_obs_ccpa     29083340 SUCCEEDED             0      1     42.0
   202605131200    get_obs_mrms     29083341     DEAD            256      1     18.0
   202605131200    get_obs_ndas     29083342 SUCCEEDED             0      1     35.0

This means that the dead task has not completed successfully, so the tasks that depend on it will not run. Once the issue has been identified and fixed (by referencing the log files in ``$EXPTDIR/log``), users can re-run the failed task using the ``rocotorewind`` command:

.. code-block:: console

   rocotorewind -w vx_wflow.xml -d vx_wflow.db -v 10 -c 202605131200 -t get_obs_mrms

where ``-c`` specifies the cycle date (first column of ``rocotostat`` output) and ``-t`` represents the task name (second column of ``rocotostat`` output). After using ``rocotorewind``, the next time ``rocotorun`` is used to advance the workflow, the job will be resubmitted.

.. _TaskResources:

My task was killed, or I want to know how much time and memory it needs. Where can I find that?
=================================================================================================

At the end of each task's log file in ``$EXPTDIR/log``, the job prints a line like this when it exits:

.. code-block:: console

   Job resources: elapsed 1834 s; peak memory 41.27 GiB (limit 86.00 GiB); out-of-memory kills 0; from cgroup v2 /...

The peak memory is the most memory the job used at any one moment, counting every process it ran, and the limit is the job's memory limit. The out-of-memory kills are the number of the job's processes that the system killed because the job reached its limit; when there are any, a ``WARNING`` line follows. These numbers come from the Linux "cgroups" that PBS and Slurm use to track and limit each job's resources. If they can't be read on your system, the line says that the peak memory is not available.

The peak memory also counts the memory the system uses to cache the files the job reads and writes. The system frees that memory whenever it is needed, so a task that reads or writes a lot of data (e.g., ``GenEnsProd``) can show a peak at or close to its limit and still be fine. The out-of-memory kill count is what shows whether the job really ran out of memory.

Tasks that run METplus tools also print one line for each METplus run, with its elapsed time, CPU time and peak memory ("peak RSS"), followed by a summary:

.. code-block:: console

   GridStat_APCP_01h_2026051200.conf: 212 s elapsed, 198 s CPU, peak RSS 3.41 GiB
   METplus resource summary for 8 process(es): longest 240 s (GridStat_APCP_01h_2026051206.conf); total CPU 1580 s; largest peak RSS 3.41 GiB (GridStat_APCP_01h_2026051200.conf); sum of peak RSS 22.80 GiB (an upper bound on their combined memory)

When a METplus run fails, the error message says how it ended. When the system kills the MET tool because the job ran out of memory, METplus usually reports only that it "exited with code 1", so the message adds that the system killed processes in the job while the run was going, if it did. The out-of-memory kill count at the end of the log also shows it, and Slurm adds its own line there (e.g., ``Detected 14 oom_kill events``). In that case, increase the task's ``memory``, or lower its ``NPROCS`` so that fewer METplus runs share the job's memory at once (see :numref:`Section %s <change-default-params>`). If the job reached its walltime instead, the batch system's own message (e.g., ``DUE TO TIME LIMIT`` from Slurm) is usually at the end of the log, and the lines above may be missing. In that case, increase the task's ``walltime``.

To choose ``walltime`` and ``memory`` for a large experiment, run one cycle first and use these lines, leaving some margin: memory use grows with the number of ensemble members, fields, thresholds and verification masks, and the time a job takes can vary from one run to the next.

.. _TweakExpt:

I ran an experiment, and now I want to tweak one minor detail and rerun the task(s) without regenerating the experiment. How can I do this?
==============================================================================================================================================

In almost every case, it is best to regenerate the experiment from scratch, even if most of the experiment ran successfully and the modification seems minor. Some variable checks are performed in the workflow generation step, while others are done at runtime. Some settings are changed based on the cycle, and some changes may be incompatible with the output of a previous task. At this time, there is no general way to partially rerun an experiment with different settings, so it is almost always better just to regenerate the experiment from scratch.

The exception to this rule is tasks that failed due to platform reasons (e.g., disk space, incorrect file paths). In these cases, users can refer to the :ref:`FAQ on how to restart a DEAD task <RestartTask>`.

Users who are insistent on modifying and rerunning an experiment that fails for non-platform reasons would need to modify variables in ``config.yaml`` and ``var_defns.yaml`` at a minimum. Modifications to ``rocoto_defns.yaml`` and ``vx_wflow.xml`` may also be necessary. However, even with modifications to all appropriate variables, the task may not run successfully due to task dependencies or other factors mentioned above. If there is a compelling need to make such changes in place (e.g., resource shortage for expensive experiments), users are encouraged to reach out via `GitHub Discussions <https://github.com/dtcenter/dtc-vx-workflow/discussions>`__ for advice.
