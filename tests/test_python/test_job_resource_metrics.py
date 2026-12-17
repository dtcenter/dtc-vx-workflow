""" Defines unit tests for the job resource reporting: run_metplus,
log_metplus_run_stats and log_output_size in ush/python_utils/run_command.py,
and report_job_resources in ush/bash_utils/report_job_resources.sh """

import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import multiprocessing
from pathlib import Path
from unittest import mock

from python_utils import (
    MetplusRunStats, log_metplus_run_stats, log_output_size, run_metplus
)

TEST_DIR = Path(__file__).resolve().parent
REPORT_SCRIPT = TEST_DIR / ".." / ".." / "ush" / "bash_utils" / "report_job_resources.sh"
MIB = 1024**2
GIB = 1024**3


class TestRunMetplus(unittest.TestCase):
    """ run_metplus runs METPLUS_ROOT/ush/run_metplus.py; these tests replace it
    with a small Python script that does what each test needs. """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "ush").mkdir()
        self.fake = self.tmp / "ush" / "run_metplus.py"
        # Point the out-of-memory kill count at a fake cgroup in tmp, so the tests never see the
        # real one; with nothing there, the count is not available.
        self.cgroup = self.tmp / "cgroup"
        self.proc_cgroup = self.tmp / "proc_self_cgroup"
        env = mock.patch.dict(os.environ, {
            "METPLUS_ROOT": str(self.tmp),
            "REPORT_JOB_RESOURCES_CGROUP_ROOT": str(self.cgroup),
            "REPORT_JOB_RESOURCES_PROC_CGROUP": str(self.proc_cgroup),
        })
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _fake_metplus(self, body: str) -> None:
        self.fake.write_text(
            f"#!{sys.executable}\nimport os, subprocess, sys\n{body}\n")
        self.fake.chmod(0o755)

    def test_success_returns_stats(self) -> None:
        """ A successful run returns its stats, including the memory of the
        process that METplus starts (as METplus starts the MET tool), and the
        conf files are passed to METplus. """
        args_file = self.tmp / "args"
        self._fake_metplus(
            f"open({str(args_file)!r}, 'w').write(' '.join(sys.argv[1:]))\n"
            # Write to every page of 150 MiB, so that the memory is really used
            "subprocess.run([sys.executable, '-c',\n"
            "                'b = bytearray(150 * 2**20); b[::4096] = bytes(150 * 256)'],\n"
            "               check=True)")
        stats = run_metplus("common.conf", "tool.conf.0")
        self.assertIsInstance(stats, MetplusRunStats)
        self.assertEqual(stats.config_fn, "tool.conf.0")
        self.assertEqual(args_file.read_text(), "-c common.conf -c tool.conf.0")
        self.assertGreaterEqual(stats.maxrss_bytes, 150 * MIB)
        self.assertGreater(stats.elapsed_s, 0)
        self.assertGreaterEqual(stats.user_s + stats.sys_s, 0)

    def test_failure_raises(self) -> None:
        """ A nonzero exit still raises CalledProcessError, as
        subprocess.run(check=True) did, and the failure is reported. """
        self._fake_metplus("sys.exit(3)")
        with mock.patch("sys.stderr", new_callable=_StringIO) as err:
            with self.assertRaises(subprocess.CalledProcessError) as cm:
                run_metplus("common.conf", "tool.conf.0")
        self.assertEqual(cm.exception.returncode, 3)
        self.assertIn("tool.conf.0 exited with code 3", err.getvalue())
        self.assertIn("peak RSS", err.getvalue())

    def test_through_pool(self) -> None:
        """ As the scripts use it: through a multiprocessing Pool, the stats come
        back to the parent, and a failure in one process still raises there.
        It uses the "spawn" start method because workers started by the default
        "forkserver" (Python 3.14+) get the environment of the fork server, which
        may have started before this test set METPLUS_ROOT. """
        Pool = multiprocessing.get_context("spawn").Pool  # pylint: disable=invalid-name
        self._fake_metplus("sys.exit(1 if sys.argv[-1].endswith('bad') else 0)")
        with Pool(processes=2) as pool:
            stats = pool.starmap(run_metplus, [("c", "x.conf.0"), ("c", "x.conf.1")])
        self.assertEqual([s.config_fn for s in stats], ["x.conf.0", "x.conf.1"])
        with mock.patch("sys.stderr", new_callable=_StringIO):
            with self.assertRaises(subprocess.CalledProcessError):
                with Pool(processes=2) as pool:
                    pool.starmap(run_metplus, [("c", "x.conf.0"), ("c", "x.conf.bad")])

    def test_killed_raises(self) -> None:
        """ A run killed by SIGKILL (e.g. by the out-of-memory killer) raises
        CalledProcessError, and the report says it may have run out of
        memory. """
        self._fake_metplus("os.kill(os.getpid(), 9)")
        with mock.patch("sys.stderr", new_callable=_StringIO) as err:
            with self.assertRaises(subprocess.CalledProcessError) as cm:
                run_metplus("common.conf", "tool.conf.0")
        self.assertEqual(cm.exception.returncode, -signal.SIGKILL)
        self.assertIn("killed by SIGKILL", err.getvalue())
        self.assertIn("out of memory", err.getvalue())

    def test_out_of_memory_exit_code_1(self) -> None:
        """ As METplus reports it when the kernel kills the MET tool: exit code 1, while the
        job's out-of-memory kill count goes up.  The report says the job ran out of memory. """
        self.proc_cgroup.write_text("0::/job_9/step_batch/user/task_0\n")
        events = self.cgroup / "job_9" / "step_batch" / "user" / "task_0" / "memory.events"
        events.parent.mkdir(parents=True)
        events.write_text("low 0\nhigh 0\nmax 120\noom 3\noom_kill 1\noom_group_kill 0\n")
        self._fake_metplus(
            f"open({str(events)!r}, 'w').write("
            "'low 0\\nhigh 0\\nmax 150\\noom 5\\noom_kill 3\\noom_group_kill 0\\n')\n"
            "sys.exit(1)")
        with mock.patch("sys.stderr", new_callable=_StringIO) as err:
            with self.assertRaises(subprocess.CalledProcessError) as cm:
                run_metplus("common.conf", "tool.conf.0")
        self.assertEqual(cm.exception.returncode, 1)
        self.assertIn("tool.conf.0 exited with code 1", err.getvalue())
        self.assertIn("the kernel killed 2 process(es) in this job", err.getvalue())

    def test_failure_without_out_of_memory_kills(self) -> None:
        """ With a cgroup v1 count that doesn't change, nothing is said about memory. """
        self.proc_cgroup.write_text("4:memory:/slurm/job_9\n0::/\n")
        oom_control = self.cgroup / "memory" / "slurm" / "job_9" / "memory.oom_control"
        oom_control.parent.mkdir(parents=True)
        oom_control.write_text("oom_kill_disable 0\nunder_oom 0\noom_kill 4\n")
        self._fake_metplus("sys.exit(1)")
        with mock.patch("sys.stderr", new_callable=_StringIO) as err:
            with self.assertRaises(subprocess.CalledProcessError):
                run_metplus("common.conf", "tool.conf.0")
        self.assertIn("exited with code 1", err.getvalue())
        self.assertNotIn("memory", err.getvalue())


class _StringIO:
    """ A minimal stand-in for sys.stderr that keeps what is written. """

    def __init__(self) -> None:
        self.parts = []

    def write(self, text: str) -> int:
        """ Keeps text, as a file's write() would. """
        self.parts.append(text)
        return len(text)

    def flush(self) -> None:
        """ Nothing to flush. """

    def getvalue(self) -> str:
        """ Returns everything written so far. """
        return "".join(self.parts)


class TestLogMetplusRunStats(unittest.TestCase):
    """ log_metplus_run_stats logs one line per run, then a summary. """

    def test_lines_and_summary(self) -> None:
        """ One line per run, with its time, CPU and memory, then a summary. """
        stats = [
            MetplusRunStats("/a/GenEnsProd.conf.0", 100.0, 90.0, 5.0, 1 * GIB),
            MetplusRunStats("/a/GenEnsProd.conf.1", 300.0, 280.0, 10.0, 2 * GIB),
        ]
        logger = logging.getLogger("test_log_metplus_run_stats")
        with self.assertLogs(logger, level="INFO") as cm:
            log_metplus_run_stats(logger, stats)
        self.assertEqual(len(cm.output), 3)
        self.assertIn("GenEnsProd.conf.0: 100 s elapsed, 95 s CPU, peak RSS 1.00 GiB", cm.output[0])
        summary = cm.output[2]
        self.assertIn("2 process(es)", summary)
        self.assertIn("longest 300 s (GenEnsProd.conf.1)", summary)
        self.assertIn("total CPU 385 s", summary)
        self.assertIn("largest peak RSS 2.00 GiB (GenEnsProd.conf.1)", summary)
        self.assertIn("sum of peak RSS 3.00 GiB", summary)

    def test_empty(self) -> None:
        """ Nothing is logged when there were no runs. """
        logger = logging.getLogger("test_log_metplus_run_stats_empty")
        with self.assertNoLogs(logger, level="INFO"):
            log_metplus_run_stats(logger, [])


class TestLogOutputSize(unittest.TestCase):
    """ log_output_size counts only files whose names match and that were
    written since the task started. """

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.logger = logging.getLogger("test_log_output_size")

    def tearDown(self) -> None:
        shutil.rmtree(self.dir)

    def test_counts_only_this_tasks_files(self) -> None:
        """ Files of other tasks, older files and directories aren't counted. """
        start = time.time()
        (self.dir / "gen_ens_prod_REFS_REFC_000000L.nc").write_bytes(b"x" * 1000)
        (self.dir / "gen_ens_prod_REFS_REFC_010000L.nc").write_bytes(b"x" * 2000)
        # Another field group's file, written at the same time
        (self.dir / "gen_ens_prod_REFS_RETOP_000000L.nc").write_bytes(b"x" * 5000)
        # A file from an earlier run of this task that was not rewritten
        old = self.dir / "gen_ens_prod_REFS_REFC_020000L.nc"
        old.write_bytes(b"x" * 7000)
        os.utime(old, (start - 3600, start - 3600))
        # A directory whose name matches
        (self.dir / "REFC_subdir").mkdir()
        with self.assertLogs(self.logger, level="INFO") as cm:
            log_output_size(self.logger, self.dir, "REFC", start)
        self.assertEqual(len(cm.output), 1)
        self.assertIn("Output written: 2 file(s), 0.000 GiB", cm.output[0])
        self.assertIn("'REFC'", cm.output[0])

    def test_size(self) -> None:
        """ The total size is reported in GiB. """
        start = time.time()
        with open(self.dir / "APCP01h.stat", "wb") as f:
            f.truncate(GIB // 2)  # sparse, so it takes no real space
        with self.assertLogs(self.logger, level="INFO") as cm:
            log_output_size(self.logger, self.dir, "APCP01h", start)
        self.assertIn("1 file(s), 0.500 GiB", cm.output[0])

    def test_missing_dir(self) -> None:
        """ A missing output directory gives a warning, not an error. """
        with self.assertLogs(self.logger, level="WARNING") as cm:
            log_output_size(self.logger, self.dir / "nonexistent", "REFC", time.time())
        self.assertIn("does not exist", cm.output[0])


class TestReportJobResources(unittest.TestCase):
    """ report_job_resources reads the job's peak memory from a fake cgroup
    file system. """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.proc_cgroup = self.tmp / "proc_self_cgroup"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _run(self, env_extra: dict,
             script: str = "report_job_resources") -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("PBS_JOBID", "SLURM_JOB_ID")}
        env.update({
            "REPORT_JOB_RESOURCES_CGROUP_ROOT": str(self.tmp / "cgroup"),
            "REPORT_JOB_RESOURCES_PROC_CGROUP": str(self.proc_cgroup),
        })
        env.update(env_extra)
        return subprocess.run(["bash", "-c", f". {REPORT_SCRIPT}; {script}"],
                              capture_output=True, text=True, env=env, check=False)

    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_cgroup_v2(self) -> None:
        """ cgroup v2, with a memory limit (as on a PBS system). """
        self._write(self.proc_cgroup, "0::/pbs_jobs.service/jobid/123.desched1\n")
        cg = self.tmp / "cgroup" / "pbs_jobs.service" / "jobid" / "123.desched1"
        self._write(cg / "memory.peak", f"{int(41.5 * GIB)}\n")
        self._write(cg / "memory.max", f"{86 * GIB}\n")
        result = self._run({"PBS_JOBID": "123.desched1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("peak memory 41.50 GiB (limit 86.00 GiB)", result.stdout)
        self.assertIn("cgroup v2 /pbs_jobs.service/jobid/123.desched1", result.stdout)

    def test_cgroup_v2_no_limit(self) -> None:
        """ cgroup v2, with no limit on the cgroup or any above it. """
        self._write(self.proc_cgroup, "0::/job_9/step_batch/user/task_0\n")
        cg = self.tmp / "cgroup" / "job_9" / "step_batch" / "user" / "task_0"
        self._write(cg / "memory.peak", f"{2 * GIB}\n")
        self._write(cg / "memory.max", "max\n")
        self._write(self.tmp / "cgroup" / "job_9" / "memory.max", "max\n")
        result = self._run({"SLURM_JOB_ID": "9"})
        self.assertIn("peak memory 2.00 GiB (no memory limit)", result.stdout)

    def test_cgroup_v2_limit_on_parent(self) -> None:
        """ cgroup v2 as Slurm sets it up: the limit is on the job's cgroup, above the cgroup
        the batch script runs in, and the smallest limit on the path is the one shown. """
        self._write(self.proc_cgroup,
                    "0::/system.slice/slurmstepd.scope/job_9/step_batch/user/task_0\n")
        scope = self.tmp / "cgroup" / "system.slice" / "slurmstepd.scope"
        cg = scope / "job_9" / "step_batch" / "user" / "task_0"
        self._write(cg / "memory.peak", f"{5 * GIB}\n")
        self._write(cg / "memory.max", "max\n")
        self._write(cg.parent / "memory.max", "max\n")
        self._write(scope / "job_9" / "step_batch" / "memory.max", f"{48 * GIB}\n")
        self._write(scope / "job_9" / "memory.max", f"{32 * GIB}\n")
        self._write(scope / "memory.max", f"{256 * GIB}\n")
        result = self._run({"SLURM_JOB_ID": "9"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("peak memory 5.00 GiB (limit 32.00 GiB)", result.stdout)
        self.assertIn("/job_9/step_batch/user/task_0", result.stdout)

    def test_cgroup_v1(self) -> None:
        """ cgroup v1: uses the hierarchy with the memory controller. """
        self._write(self.proc_cgroup,
                    "12:cpu,cpuacct:/slurm/uid_1/job_9\n5:memory:/slurm/uid_1/job_9/step_batch\n")
        cg = self.tmp / "cgroup" / "memory" / "slurm" / "uid_1" / "job_9" / "step_batch"
        self._write(cg / "memory.max_usage_in_bytes", f"{3 * GIB}\n")
        self._write(cg / "memory.limit_in_bytes", "9223372036854771712\n")
        self._write(cg.parent / "memory.limit_in_bytes", f"{12 * GIB}\n")
        result = self._run({"SLURM_JOB_ID": "9"})
        self.assertIn("peak memory 3.00 GiB (limit 12.00 GiB)", result.stdout)
        self.assertIn("cgroup v1 /slurm/uid_1/job_9/step_batch", result.stdout)

    def test_out_of_memory_kills(self) -> None:
        """ cgroup v2: the out-of-memory kill count of the job's cgroup is shown, with a
        warning when it is not zero. """
        self._write(self.proc_cgroup, "0::/job_9/step_batch/user/task_0\n")
        cg = self.tmp / "cgroup" / "job_9" / "step_batch" / "user" / "task_0"
        self._write(cg / "memory.peak", f"{32 * GIB}\n")
        self._write(cg / "memory.events",
                    "low 0\nhigh 0\nmax 812\noom 14\noom_kill 14\noom_group_kill 0\n")
        self._write(self.tmp / "cgroup" / "job_9" / "memory.max", f"{32 * GIB}\n")
        result = self._run({"SLURM_JOB_ID": "9"})
        self.assertIn("(limit 32.00 GiB); out-of-memory kills 14; from cgroup v2", result.stdout)
        self.assertIn("WARNING: the kernel killed 14 process(es)", result.stdout)

    def test_no_out_of_memory_kills(self) -> None:
        """ cgroup v1: a count of zero is shown, with no warning. """
        self._write(self.proc_cgroup, "5:memory:/pbs/123\n")
        cg = self.tmp / "cgroup" / "memory" / "pbs" / "123"
        self._write(cg / "memory.max_usage_in_bytes", f"{3 * GIB}\n")
        self._write(cg / "memory.limit_in_bytes", f"{8 * GIB}\n")
        self._write(cg / "memory.oom_control", "oom_kill_disable 0\nunder_oom 0\noom_kill 0\n")
        result = self._run({"PBS_JOBID": "123"})
        self.assertIn("(limit 8.00 GiB); out-of-memory kills 0; from cgroup v1", result.stdout)
        self.assertNotIn("WARNING", result.stdout)

    def test_not_available(self) -> None:
        """ With no readable cgroup memory files, it says so and succeeds. """
        self._write(self.proc_cgroup, "0::/somewhere\n")
        result = self._run({"PBS_JOBID": "1"})
        self.assertEqual(result.returncode, 0)
        self.assertIn("peak memory not available", result.stdout)

    def test_not_a_batch_job(self) -> None:
        """ Outside a batch job it prints nothing. """
        result = self._run({})
        self.assertEqual(result.stdout, "")

    def test_exit_status_kept(self) -> None:
        """ Used as an EXIT trap, it doesn't change the job's exit status. """
        self._write(self.proc_cgroup, "0::/somewhere\n")
        result = self._run({"PBS_JOBID": "1"}, "trap report_job_resources EXIT; exit 7")
        self.assertEqual(result.returncode, 7)
        self.assertIn("Job resources:", result.stdout)


if __name__ == "__main__":
    unittest.main()
