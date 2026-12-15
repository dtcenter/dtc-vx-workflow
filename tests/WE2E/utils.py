#!/usr/bin/env python3
"""
A collection of utilities used by the various WE2E scripts
"""
import os
import re
import sys
import logging
import subprocess
import sqlite3
import glob
import time
from textwrap import dedent
from datetime import datetime
from contextlib import closing
from multiprocessing import Pool

from uwtools.api.config import get_yaml_config

sys.path.append("../../ush")

from python_utils import (
    cfg_to_yaml_str,
    flatten_dict,
)

REPORT_WIDTH = 100
EXPT_COLUMN_WIDTH = 65
TASK_COLUMN_WIDTH = 40
DEFAULT_DELAY = 1
def print_WE2E_summary(expts_dict: dict, debug: bool = False):
    """Creates a summary of the specified experiment

    Args:
        expts_dict (dict): A dictionary containing the information needed to run
                           one or more experiments. See example file ``WE2E_status.example.yaml``.
        debug      (bool): [optional] Enable extra output for debugging

    Returns:
        None
    """

    # Create summary table as list of strings
    summary = []
    summary.append('-'*REPORT_WIDTH)
    summary.append(f'Experiment name {" "*(EXPT_COLUMN_WIDTH-17)} | Status    | Estimated core hours used ')
    summary.append('-'*REPORT_WIDTH)
    total_core_hours = 0
    statuses = []
    expt_details = []
    for expt in expts_dict:
        statuses.append(expts_dict[expt]["status"])
        ch = 0
        expt_details.append('')
        expt_details.append('-'*REPORT_WIDTH)
        expt_details.append(f'Detailed summary of experiment {expt}')
        expt_details.append(f"in directory {os.path.abspath(expts_dict[expt]['expt_dir'])}")
        expt_details.append(f'{" "*TASK_COLUMN_WIDTH}| Status    | Walltime   | Estimated core hours used')
        expt_details.append('-'*REPORT_WIDTH)

        for task in expts_dict[expt]:
            # Skip non-task entries
            if task in ["expt_dir","status","start_time","walltime","rocoto_path"]:
                continue
            status = expts_dict[expt][task]["status"]
            walltime = expts_dict[expt][task]["walltime"]
            expt_details.append(f'{task[:TASK_COLUMN_WIDTH]:<{TASK_COLUMN_WIDTH}s}  {status:<12s} {walltime:>10.1f}')
            if "core_hours" in expts_dict[expt][task]:
                task_ch = expts_dict[expt][task]["core_hours"]
                ch += task_ch
                expt_details[-1] = f'{expt_details[-1]}  {task_ch:>13.2f}'
            else:
                expt_details[-1] = f'{expt_details[-1]}            -'
        expt_details.append('-'*REPORT_WIDTH)
        expt_details.append(f'Total {" "*(TASK_COLUMN_WIDTH - 6)}  {statuses[-1]:<12s} {" "*11} {ch:>13.2f}')
        summary.append(f'{expt[:EXPT_COLUMN_WIDTH]:<{EXPT_COLUMN_WIDTH}s}  {statuses[-1]:<12s}  {ch:>13.2f}')
        total_core_hours += ch
    if "ERROR" in statuses:
        total_status = "ERROR"
    elif "RUNNING" in statuses:
        total_status = "RUNNING"
    elif "QUEUED" in statuses:
        total_status = "QUEUED"
    elif "DEAD" in statuses:
        total_status = "DEAD"
    elif "COMPLETE" in statuses:
        total_status = "COMPLETE"
    else:
        total_status = "UNKNOWN"
    summary.append('-'*REPORT_WIDTH)
    summary.append(f'Total {" "*(EXPT_COLUMN_WIDTH - 6)}  {total_status:<12s}  {total_core_hours:>13.2f}')

    # Print summary to screen
    for line in summary:
        print(line)

    # Print summary and details to file
    summary_file = os.path.join(os.path.dirname(expts_dict[expt]["expt_dir"]),
                                f'WE2E_summary_{datetime.now().strftime("%Y%m%d%H%M%S")}.txt')
    print(f"\nDetailed summary written to {summary_file}\n")

    with open(summary_file, 'w', encoding="utf-8") as f:
        for line in summary:
            f.write(f"{line}\n")
        f.write("\nDetailed summary of each experiment:\n")
        for line in expt_details:
            f.write(f"{line}\n")

def create_expts_dict(expt_dir: str, delay: int = DEFAULT_DELAY):
    """
    Takes in a directory, searches that directory for subdirectories containing
    experiments, and creates a skeleton dictionary that can be filled out by ``update_expt_status()``

    Args:
        expt_dir (str): Experiment directory name
        delay    (int): [optional] Delay in seconds between calls to rocotorun.
    Returns:
        (status_file, expts_dict): A tuple including the name of the WE2E status file
                                   (``WE2E_status_YYYYMMDDHHmmSS.yaml``) and the experiment
                                   dictionary
    """
    contents = sorted(os.listdir(expt_dir))

    expts_dict=dict()
    for item in contents:
        # Look for vx_wflow.xml to indicate directories with experiments in them
        fullpath = os.path.join(expt_dir, item)
        if not os.path.isdir(fullpath):
            # If user is providing an experiment subdir directly, print a warning
            if item == "vx_wflow.xml":
                msg = "WARNING: found a rocoto XML in the provided directory!\n"
                msg += "This script will only look for experiments in subdirectories\n"
                msg += f"of the provided directory {expt_dir}\n"
                logging.warning(msg)
            continue
        xmlfile = os.path.join(expt_dir, item, 'vx_wflow.xml')
        if os.path.isfile(xmlfile):
            expts_dict[item] = dict()
            expts_dict[item].update({"expt_dir": os.path.join(expt_dir,item)})
            expts_dict[item].update({"status": "CREATED"})
            vardefs_file = os.path.join(expt_dir, item, "var_defns.yaml")
            if os.path.isfile(vardefs_file):
                vardefs = get_yaml_config(vardefs_file)
                rocoto_path = flatten_dict(vardefs).get("ROCOTO_PATH", "")
                expts_dict[item].update({"rocoto_path": rocoto_path})
            else:
                logging.warning(f"Could not read variable definitions file {vardefs_file}")
        else:
            logging.debug(f'Skipping directory {item}, experiment XML file not found')
            continue
        #Update the experiment dictionary
        logging.debug(f"Reading status of experiment {item}")
        update_expt_status(expts_dict[item],item,True,delay,False,False)
    status_file = f'WE2E_status_{datetime.now().strftime("%Y%m%d%H%M%S")}.yaml'

    return status_file, expts_dict

def calculate_core_hours(expts_dict: dict) -> dict:
    """
    Takes in an experiment dictionary, reads the ``var_defns.sh`` file for necessary information,
    and calculates the core hours used by each task, updating ``expts_dict`` with this information

    Args:
        expts_dict (dict): The information needed to run one or more experiments. See example
                           file ``WE2E_status.example.yaml``

    Returns:
        expts_dict: Experiment dictionary updated with core hours
    """

    for expt in expts_dict:
        # Read variable definitions file
        vardefs_file = os.path.join(expts_dict[expt]["expt_dir"],"var_defns.yaml")
        if not os.path.isfile(vardefs_file):
            logging.warning(f"\nWARNING: For experiment {expt}, variable definitions file")
            logging.warning(f"{vardefs_file}\ndoes not exist!\n\nDropping experiment from summary")
            continue
        logging.debug(f'Reading variable definitions file {vardefs_file}')
        vardefs = get_yaml_config(vardefs_file)
        vdf = flatten_dict(vardefs)
        cores_per_node = vdf["NCORES_PER_NODE"]
        for task in expts_dict[expt]:
            # Skip non-task entries
            if task in ["expt_dir","status","start_time","walltime","rocoto_path"]:
                continue
            # Cycle is last 12 characters, task name is rest (minus separating underscore)
            taskname = task[:-13]
            # Handle task names that have ensemble and/or fhr info appended with regex
            taskname = re.sub(r'_mem\d{3}', '', taskname)
            taskname = re.sub(r'_f\d{3}', '', taskname)
            nnodes_var = f'NNODES_{taskname.upper()}'
            if nnodes_var in vdf:
                nnodes = vdf[nnodes_var]
                # Users are charged for full use of nodes, so core hours = CPN * nodes * time in hrs
                core_hours = cores_per_node * nnodes * expts_dict[expt][task]['walltime'] / 3600
                expts_dict[expt][task]['exact_count'] = True
            else:
                # If we can't find the number of nodes, assume full usage (may undercount)
                core_hours = expts_dict[expt][task]['cores'] * \
                             expts_dict[expt][task]['walltime'] / 3600
                expts_dict[expt][task]['exact_count'] = False
            expts_dict[expt][task]['core_hours'] = round(core_hours,2)
    return expts_dict


def write_status_file(status_file: str, expts_dict: dict):
    """Writes the WE2E status file

    The contents are first written to a temporary file in the same directory, which then
    replaces the status file in one step.  So anyone reading the status file sees either the
    previous version or the new one, never a partly written file, and an interruption leaves
    the previous version in place.

    Args:
        status_file   (str): Name of the WE2E status file
        expts_dict   (dict): Experiments being monitored
    Returns:
        None
    Raises: 
        KeyboardInterrupt: If a user attempts to disrupt program execution (e.g., with ``Ctrl+C``)
                           while program is writing information to ``status_file``.
    """
    tmp_file = os.path.join(os.path.dirname(status_file),
                            f".{os.path.basename(status_file)}.tmp")
    try:
        with open(tmp_file,"w", encoding="utf-8") as f:
            f.write("### WARNING ###\n")
            f.write("### THIS FILE IS AUTO_GENERATED AND REGULARLY OVER-WRITTEN BY WORKFLOW SCRIPTS\n")
            f.write("### EDITS MAY RESULT IN MISBEHAVIOR OF EXPERIMENTS RUNNING\n")
            f.writelines(cfg_to_yaml_str(expts_dict))
        # Replace the status file in one step (os.replace() is atomic within a
        # directory), so that it is never empty or partly written.
        os.replace(tmp_file, status_file)
    except KeyboardInterrupt:
        logging.warning("\nRefusing to interrupt during file write; try again\n")
        write_status_file(status_file,expts_dict)
    except:
        logging.fatal("\n********************************\n")
        logging.fatal(f"WARNING WARNING WARNING\n")
        logging.fatal(f"Failure occurred while writing WE2E status file {status_file}")
        logging.fatal("The status file was not updated; any previous version is unchanged.")
        logging.fatal("\n********************************\n")
        raise


def update_expt_status(expt: dict, name: str, refresh: bool = False, delay: int = DEFAULT_DELAY,
                       debug: bool = False, submit: bool = True) -> dict:
    """
    This function reads the dictionary for a given experiment, runs the ``rocotorun`` command to update the experiment (by running new jobs and updating the status of previously submitted ones), and reads the Rocoto database (``.db``) file to update the status of each job in the experiment dictionary. The function then uses a simple set of rules to combine the statuses of every task into a useful summary status for the whole experiment and returns the updated experiment dictionary.

    Experiment status levels explained:

        * **CREATED:** The experiments have been created, but the monitor script has not yet processed them. This is immediately overwritten at the beginning of the ``monitor_jobs()`` function. 
        * **SUBMITTING:** All jobs are in status SUBMITTING or SUCCEEDED. This is a normal state; experiment monitoring will continue.
        * **DYING:** One or more tasks have died (status DEAD), so this experiment has an error. Experiment monitoring will continue until all previously submitted tasks are in either status DEAD or status SUCCEEDED (see next entry).
        * **DEAD:** One or more tasks are in status DEAD, and other previously submitted jobs are either DEAD or SUCCEEDED. This experiment will no longer be monitored.
        * **ERROR:** Could not read the Rocoto database (``.db``) file. This will require manual intervention to solve, so the experiment will no longer be monitored. 
        * **STALLED:** All submitted jobs are SUCCEEDED but one or more jobs have not been submitted; if this state persists, it will become "STUCK".
        * **STUCK:** All submitted jobs are SUCCEEDED but one or more jobs have not been submitted for multiple iterations; this can indicate system-level throttling or a problem with Rocoto dependencies.
        * **RUNNING:** One or more jobs are in status RUNNING, and other previously submitted jobs are in status QUEUED, SUBMITTED, or SUCCEEDED. This is a normal state; experiment monitoring will continue.
        * **QUEUED:** One or more jobs are in status QUEUED, and some others may be in status SUBMITTED or SUCCEEDED. This is a normal state; experiment monitoring will continue.
        * **SUCCEEDED:** All jobs are in status SUCCEEDED; experiment monitoring will continue for one more cycle in case there are unsubmitted jobs remaining.
        * **COMPLETE:** All jobs are in status SUCCEEDED, and the experiment has been monitored for an additional cycle to ensure that there are no unsubmitted jobs. This experiment will no longer be monitored.

    Args:
        expt    (dict): A dictionary containing the information for an individual experiment, as described in the main ``monitor_jobs()`` function.
        name     (str): Name of the experiment; used for logging only
        refresh (bool): If True, this flag will check an experiment status even if it is listed as DEAD, ERROR, or COMPLETE. Used for initial checks for experiments that may have been restarted.
        delay    (int): [optional] Delay in seconds between calls to rocotorun.
        debug   (bool): Will capture all output from ``rocotorun``. This will allow information such as job cards and job submit messages to appear in the log files, but turning on this option can drastically slow down the testing process.
        submit  (bool): In addition to reading the Rocoto database (``.db``) file, the script will advance the workflow by calling ``rocotorun``. If simply generating a report, set this to False.

    Returns:
        expt: The updated experiment dictionary
    """

    #If we are no longer tracking this experiment, return unchanged
    if (expt["status"] in ['DEAD','ERROR','COMPLETE']) and not refresh:
        return expt
    # Update experiment, read rocoto database
    rocoto_db = f"{expt['expt_dir']}/vx_wflow.db"
    rocoto_xml = f"{expt['expt_dir']}/vx_wflow.xml"
    rocoto_path = expt.get("rocoto_path", "")
    rocotorun_bin = f"{rocoto_path}/rocotorun" if rocoto_path else "rocotorun"
    if submit:
        if refresh:
            logging.debug(f"Updating database for experiment {name}")
        if debug:
            rocotorun_cmd = [rocotorun_bin, f"-w {rocoto_xml}", f"-d {rocoto_db}", "-v 10"]
            p = subprocess.run(rocotorun_cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
            logging.debug(p.stdout)

            # Run rocotorun again to get around rocotobqserver proliferation issue
            # Delay prevents problems with frequent calls to rocotorun, seen with very large
            # experiments and on some systems such as Derecho
            time.sleep(delay)
            p = subprocess.run(rocotorun_cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
            logging.debug(p.stdout)
        else:
            rocotorun_cmd = [rocotorun_bin, f"-w {rocoto_xml}", f"-d {rocoto_db}"]
            subprocess.run(rocotorun_cmd)
            # Run rocotorun again to get around rocotobqserver proliferation issue
            # Delay prevents problems with frequent calls to rocotorun, seen with very large
            # experiments and on some systems such as Derecho
            time.sleep(delay)
            subprocess.run(rocotorun_cmd)

        # Extra delay for Derecho/Casper
        time.sleep(delay)


    logging.debug(f"Reading database for experiment {name}, updating experiment dictionary")
    try:
        # This section of code queries the "job" table of the rocoto database, returning a list
        # of tuples containing the taskname, cycle, and state of each job respectively
        with closing(sqlite3.connect(rocoto_db)) as connection:
            with closing(connection.cursor()) as cur:
                db = cur.execute('SELECT taskname,cycle,state,cores,duration from jobs').fetchall()
    except:
        # Some platforms (including Hera) can have a problem with rocoto jobs not submitting
        # properly due to build-ups of background processes. This will resolve over time as
        # rocotorun continues to be called, so let's only treat this as an error if we are
        # past the first initial iteration of job submissions
        if not refresh:
            logging.warning(f"Unable to read database {rocoto_db}\nCan not track experiment {name}")
            expt["status"] = "ERROR"

        return expt

    for task in db:
        # For each entry from rocoto database, store that task's info under a dictionary key named
        # TASKNAME_CYCLE; cycle comes from the database in Unix Time (seconds), so convert to
        # human-readable time
        cycle = datetime.utcfromtimestamp(task[1]).strftime('%Y%m%d%H%M')
        if f"{task[0]}_{cycle}" not in expt:
            expt[f"{task[0]}_{cycle}"] = dict()
        expt[f"{task[0]}_{cycle}"]["status"] = task[2]
        expt[f"{task[0]}_{cycle}"]["cores"] = task[3]
        expt[f"{task[0]}_{cycle}"]["walltime"] = task[4]

    statuses = list()
    for task in expt:
        # Skip non-task entries
        if task in ["expt_dir","status","start_time","walltime","rocoto_path"]:
            continue
        statuses.append(expt[task]["status"])

    # A job in "UNKNOWN" status has been submitted, but rocoto could not get its state from the
    # batch system. Typically this occurs on Casper/Derecho where qstat output is cached and not
    # updated live. The job may still be queued or running, or it may have finished, so we
    # continue tracking until rocoto determines its final state. A job in "LOST" status is one
    # whose state could not be determined several times in a row, and will be retried if it has
    # tries left (otherwise rocoto marks it "DEAD").
    if "DEAD" in statuses:
        still_live = ["RUNNING", "SUBMITTING", "QUEUED", "FAILED", "UNKNOWN", "LOST"]
        if any(status in still_live for status in statuses):
            logging.debug(f'DEAD job in experiment {name}; continuing to track until all jobs are '\
                           'complete')
            expt["status"] = "DYING"
        else:
            expt["status"] = "DEAD"
            return expt
    elif "RUNNING" in statuses or "UNKNOWN" in statuses:
        expt["status"] = "RUNNING"
    elif "QUEUED" in statuses:
        expt["status"] = "QUEUED"
    elif "FAILED" in statuses or "LOST" in statuses or "SUBMITTING" in statuses:
        # Job in "FAILED" or "LOST" status means it will be retried
        expt["status"] = "SUBMITTING"
    elif "SUCCEEDED" in statuses:
        # If all task statuses are "SUCCEEDED", set the experiment status to "SUCCEEDED". This
        # will trigger a final check using rocotostat to make sure there are no remaining un-
        # started tests.
        if expt["status"] not in ['STALLED', 'STUCK']:
            expt["status"] = "SUCCEEDED"
    elif expt["status"] == "CREATED":
        # Some platforms (including Hera) can have a problem with rocoto jobs not submitting
        # properly due to build-ups of background processes. This will resolve over time as
        # rocotorun continues to be called, so let's only print this warning message if we
        # are past the first initial iteration of job submissions
        if not refresh:
            logging.warning(dedent(
                f"""WARNING:Tasks have not yet been submitted for experiment {name};
                it could be that your jobs are being throttled at the system level.

                If you continue to see this message, there may be an error with your
                experiment configuration, such as an incorrect queue or account number.

                You can use ctrl-c to pause this script and inspect log files.
                """))
    else:
        logging.fatal("Some kind of horrible thing has happened")
        raise ValueError(dedent(
              f"""Some kind of horrible thing has happened to the experiment status
              for experiment {name}
              status is {expt["status"]}
              all task statuses are {statuses}"""))

    # Final check for experiments where all tasks are "SUCCEEDED"; since the rocoto database does
    # not include info on jobs that have not been submitted yet, use rocotostat to check that
    # there are no un-submitted jobs remaining.
    if expt["status"] in ["SUCCEEDED","STALLED","STUCK"]:
        expt = compare_rocotostat(expt,name)

    return expt

def update_expt_status_parallel(expts_dict: dict, procs: int, refresh: bool = False,
                                delay: int = 5, debug: bool = False) -> dict:
    """
    This function updates an entire set of experiments in parallel, drastically speeding up
    the testing if given enough parallel processes. Given a dictionary of experiments, it will
    pass each individual experiment dictionary to ``update_expt_status()``, making use
    of the Python multiprocessing ``starmap()`` functionality to update the experiments in parallel.

    Args:
        expts_dict (dict): A dictionary containing information for all experiments
        procs       (int): The number of parallel processes
        refresh    (bool): "Refresh" flag to pass to ``update_expt_status()``. If True, this flag will check an experiment status even if it is listed as DEAD, ERROR, or COMPLETE. Used for initial checks for experiments that may have been restarted.
        delay       (int): [optional] Delay in seconds between calls to rocotorun.
        debug      (bool): Will capture all output from ``rocotorun``. This will allow information such as job cards and job submit messages to appear in the log files, but can drastically slow down the testing process.

    Returns:
        expts_dict: The updated dictionary of experiment dictionaries
    """

    args = []
    # Define a tuple of arguments to pass to starmap
    for expt in expts_dict:
        args.append( (expts_dict[expt],expt,refresh,delay,debug) )

    # call update_expt_status() in parallel
    with Pool(processes=procs) as pool:
        output = pool.starmap(update_expt_status, args)

    # Update dictionary with output from all calls to update_expt_status()
    i = 0
    for expt in expts_dict:
        expts_dict[expt] = output[i]
        i += 1

    return expts_dict


def compare_rocotostat(expt_dict,name):
    """Reads the dictionary showing the location of a given experiment, runs a ``rocotostat`` command
    to get the full set of tasks for the experiment, and compares the two to see if there are any
    unsubmitted tasks remaining.

    Args:
        expt_dict (dict): A dictionary containing the information for an individual experiment
        name       (str): Name of the experiment
    Returns:
        expt_dict: A dictionary containing the information for an individual experiment
    """

    # Call rocotostat and store output
    rocoto_db = f"{expt_dict['expt_dir']}/vx_wflow.db"
    rocoto_xml = f"{expt_dict['expt_dir']}/vx_wflow.xml"
    rocoto_path = expt_dict.get("rocoto_path", "")
    rocotostat_bin = f"{rocoto_path}/rocotostat" if rocoto_path else "rocotostat"
    rocotorun_cmd = [rocotostat_bin, f"-w {rocoto_xml}", f"-d {rocoto_db}", "-v 10"]
    p = subprocess.run(rocotorun_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rsout = p.stdout

    # Parse each line of rocotostat output, extracting relevant information
    untracked_tasks = []
    for line in rsout.split('\n'):
        # Skip blank lines and dividing lines of '=====...'
        if not line:
            continue
        if line[0] == '=':
            continue
        line_array = line.split()
        # Skip header lines
        if line_array[0] == 'CYCLE' or line_array[0] == '/apps/rocoto/1.3.3/lib/workflowmgr/launchserver.rb:40:':
            continue
        # We should now just have lines describing jobs, in the form:
        # line_array = ['cycle','task','jobid','status','exit status','num tries','walltime']

        # As defined in update_expt_status(), the "task names" in the dictionary are a combination
        # of the task name and cycle
        taskname = f'{line_array[1]}_{line_array[0]}'

        # If we're already tracking this task, continue
        if expt_dict.get(taskname):
            if expt_dict.get(taskname).get('status') not in ['STALLED', 'STUCK']:
                continue

        # Otherwise, extract information into dictionary of untracked tasks
        untracked_tasks.append(taskname)

    if untracked_tasks:
        # We want to give this a couple loops before reporting that it is "stuck"
        if expt_dict['status'] == 'SUCCEEDED':
            expt_dict['status'] = 'STALLED'
        elif expt_dict['status'] == 'STALLED':
            expt_dict['status'] = 'STUCK'
        elif expt_dict['status'] == 'STUCK':
            msg = f"WARNING: For experiment {name}, there are jobs that are not being submitted:"
            for ut in untracked_tasks:
                msg += ut
            msg = msg + f"""WARNING: For experiment {name},
                there are some jobs that are not being submitted.
                It could be that your jobs are being throttled at the system level, or
                some task dependencies have not been met.

                If you continue to see this message, there may be an error with your
                experiment configuration.

                You can use ctrl-c to pause this script and inspect log files.
                """
            logging.warning(dedent(msg))
        else:
            logging.fatal("Some kind of horrible thing has happened")
            raise ValueError(dedent(
                  f"""Some kind of horrible thing has happened to the experiment status
                  for experiment {name}
                  status is {expt_dict["status"]}
                  untracked tasknames are {untracked_tasks}"""))
    else:
        expt_dict["status"] = "COMPLETE"

    return expt_dict
