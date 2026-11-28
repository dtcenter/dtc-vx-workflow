"""
Unit tests for python utilities.

To run them, issue the following command from the top-level directory:
    python3 -m unittest -b tests/test_python/test_python_utils.py

All conda packages needed to run the workflow must be loaded for unit tests to pass

"""

#pylint: disable=invalid-name

import glob
import importlib
import itertools
import os
import shutil
from pathlib import Path
import tempfile
import unittest

import jinja2
from uwtools.api.config import get_yaml_config

import python_utils as util


class Testing(unittest.TestCase):
    """ Define the tests"""

    def test_pattern_finding(self):
        """ Test that find_pattern_in_file can work with a string or a
        file path"""

        # Test given a file path
        pattern = "^[ ]*<scheme>(lsm_ruc)</scheme>[ ]*$"
        test_file = os.path.join(
           self.ushdir,
           "test_data",
           "suite_FV3_GSD_SAR.xml",
           )
        match = util.find_pattern_in_file(pattern, test_file)
        self.assertEqual(("lsm_ruc",), match)

        # Test given a string
        with open(test_file, encoding='utf-8') as file_:
            content = file_.read()

        util.find_pattern_in_str(pattern, content)
        self.assertEqual(("lsm_ruc",), match)

    def test_handle_preexisting_path(self):
        """ Test handle_preexisting_path() when the preexisting path is a real
        (non-symlink) directory or file.

        Each method ("delete", "rename", "quit") is tested both for a
        directory and for a file, each combination in its own subtest and
        temporary directory.  In each case, the preexisting path is named
        "existing".  If it is a directory, a file named "file" containing
        the string "contents" is created inside it; if it is a file, it
        contains the string "contents" itself.  After calling
        handle_preexisting_path() on it, the test checks that:
          * "quit" raises FileExistsError and leaves the path and its
            contents unchanged;
          * "delete" removes the path and leaves nothing else behind;
          * "rename" renames the path to existing_old_<date>, with its
            contents unchanged, and leaves nothing at the original path.
        """

        for method, is_dir in itertools.product(
                ("delete", "rename", "quit"), (True, False)):
            with (self.subTest(method=method, is_dir=is_dir),
                  tempfile.TemporaryDirectory(dir=os.path.abspath("."),
                                              prefix="preexist_space") as tmp_dir):

                existing = Path(tmp_dir, "existing")
                if is_dir:
                    existing.mkdir()
                    Path(existing, "file").write_text("contents", encoding="utf-8")
                else:
                    existing.write_text("contents", encoding="utf-8")

                # Each branch below calls handle_preexisting_path(), checks
                # what is left in tmp_dir, and sets "remaining" to the path
                # that should still exist afterwards, whose contents are then
                # checked below (None if nothing should be left).
                if method == "quit":
                    with self.assertRaises(FileExistsError):
                        util.handle_preexisting_path(existing, method)
                    # Nothing was changed: the path is the only entry in
                    # tmp_dir.
                    self.assertEqual(os.listdir(tmp_dir), ["existing"])
                    remaining = existing
                elif method == "delete":
                    util.handle_preexisting_path(existing, method)
                    # Nothing is left: neither the path nor e.g. a renamed
                    # copy of it.
                    self.assertEqual(os.listdir(tmp_dir), [])
                    remaining = None
                else:
                    # The method is "rename".
                    util.handle_preexisting_path(existing, method)
                    # Nothing is left at the original path, and the renamed
                    # path is the only entry in tmp_dir.
                    self.assertFalse(existing.exists())
                    entries = os.listdir(tmp_dir)
                    self.assertEqual(len(entries), 1)
                    self.assertTrue(entries[0].startswith("existing_old_"))
                    remaining = Path(tmp_dir, entries[0])

                # Check that the path that should still exist (the original
                # one for "quit", the renamed one for "rename") still has its
                # original contents.
                if remaining is not None:
                    if is_dir:
                        self.assertTrue(remaining.is_dir())
                        self.assertEqual(os.listdir(remaining), ["file"])
                        self.assertEqual(
                            Path(remaining, "file").read_text(encoding="utf-8"),
                            "contents")
                    else:
                        self.assertTrue(remaining.is_file())
                        self.assertEqual(
                            remaining.read_text(encoding="utf-8"), "contents")

    def test_handle_preexisting_path_invalid_method(self):
        """ Test that an invalid method, e.g. the removed "reuse", raises a
        ValueError and leaves an existing directory untouched"""

        # Make a scratch directory that is deleted, with its contents, when
        # the "with" block ends, even if the test fails.  As in the test
        # above, it goes in the current directory (the top-level directory of
        # the repo, when the tests are run as the docstring at the top of this
        # file says), and its name starts with "preexist_space" followed by
        # random characters.  Its path is saved in tmp_dir as a string.
        with tempfile.TemporaryDirectory(
            dir=os.path.abspath("."),
            prefix="preexist_space",
            ) as tmp_dir:

            # Create a directory that stands in for an existing EXPTDIR.  The
            # function acts on a path only if it exists, so this is the case
            # in which an invalid method must stop it before it acts.
            existing_dir = os.path.join(tmp_dir, "dir")
            os.makedirs(existing_dir)

            # Try the removed "reuse" method and an arbitrary invalid value.
            for method in ("reuse", "not_a_method"):
                # The "with self.subTest(method=method)" block causes each
                # pass through the for-loop to be reported separately.  Thus,
                # if "reuse" failed, the report would say which method= value
                # failed, and the loop would still go on to try "not_a_method".
                # Without it, the first failure would end the test, and the
                # message wouldn't say which value caused it.
                with self.subTest(method=method):
                    # Called with only the exception type and a regex,
                    # assertRaisesRegex() returns a context manager.  The
                    # code inside the "with" block must raise a ValueError
                    # whose message matches the regex "Valid methods are".
                    # If it raises nothing, or a different exception, or a
                    # ValueError with another message, the test fails.
                    with self.assertRaisesRegex(ValueError, "Valid methods are"):
                        util.handle_preexisting_path(existing_dir, method)
                    # The existing directory must be untouched: not deleted,
                    # renamed or copied.  This check is outside the
                    # assertRaisesRegex block because the exception ends it.
                    self.assertEqual(os.listdir(tmp_dir), ["dir"])

    def test_handle_preexisting_path_helpers_check_path(self):
        """ Test that the private helpers of handle_preexisting_path() raise
        a ValueError, and change nothing, when given the wrong kind of path:
        _handle_symlink() for anything that is not a symbolic link, and
        _handle_real_path() for a symbolic link or a path that doesn't
        exist"""

        # The helpers are not exported by the python_utils package, so get
        # them from the module itself.  python_utils.handle_preexisting_path
        # is the function (imported in python_utils/__init__.py), not the
        # module, so the module is looked up by its full name.
        module = importlib.import_module("python_utils.handle_preexisting_path")

        with tempfile.TemporaryDirectory(dir=os.path.abspath("."),
                                         prefix="preexist_helpers_space") as tmp_dir:
            real_dir = Path(tmp_dir, "real_dir")
            real_dir.mkdir()
            real_file = Path(tmp_dir, "real_file")
            real_file.write_text("contents", encoding="utf-8")
            link = Path(tmp_dir, "link")
            link.symlink_to(real_dir.name)
            broken_link = Path(tmp_dir, "broken_link")
            broken_link.symlink_to("no_such_target")
            missing = Path(tmp_dir, "missing")

            # This test is about the private helpers, so it accesses them
            # directly, which pylint would otherwise warn about.
            # pylint: disable=protected-access
            cases = [(module._handle_symlink, p)
                     for p in (real_dir, real_file, missing)]
            cases += [(module._handle_real_path, p)
                      for p in (link, broken_link, missing)]
            # pylint: enable=protected-access
            for func, path in cases:
                for method in ("delete", "rename", "quit"):
                    with self.subTest(func=func.__name__, path=path.name,
                                      method=method):
                        with self.assertRaises(ValueError):
                            func(path, method)
                        # Nothing in tmp_dir was changed.
                        self.assertEqual(
                            sorted(os.listdir(tmp_dir)),
                            ["broken_link", "link", "real_dir", "real_file"])

    def test_handle_preexisting_path_on_symlink(self):
        """ Test handle_preexisting_path() when the preexisting path is a
        symbolic link: each method must be applied to the link itself, never
        to its target.

        Each method ("delete", "rename", "quit") is tested both for a link to
        an existing directory and for a broken link, each combination in
        its own subtest and temporary directory.  In each case, a relative
        link named "link" is created, pointing to "target_dir".  For a link
        to an existing directory, target_dir is created, and a file named
        "file" containing the string "contents" is created inside
        target_dir; for a broken link, target_dir is not created.  After
        calling handle_preexisting_path() on the link, the test checks that:
          * "quit" raises FileExistsError and leaves the link in place;
          * "delete" removes the link (and leaves no renamed link);
          * "rename" renames the link to link_old_<date>, as a symlink that
            still contains exactly the relative path "target_dir" (i.e. it
            was renamed as is);
          * for all methods, target_dir and its file are unchanged (for a link
            to an existing directory), and no real (non-symlink) file or
            directory was created, e.g. a copy of the target.
        """

        # itertools.product() gives all the combinations of its arguments
        # (just as two nested for-loops over them would).
        for method, broken in itertools.product(
                ("delete", "rename", "quit"), (False, True)):
            # The "with" statement enters two context managers (objects that
            # do some setup when a with-block starts and the corresponding
            # cleanup when it ends, whether or not an exception occurs):
            #
            # * self.subTest() labels any failure in the block with the
            #   values of "method" and "broken", and lets the loop continue
            #   with the next combination after a failure.
            #
            # * tempfile.TemporaryDirectory() creates a new, empty directory,
            #   whose path is assigned to tmp_dir, and deletes it (along with
            #   everything in it) at the end of the block.
            with (self.subTest(method=method, broken=broken),
                  tempfile.TemporaryDirectory(dir=os.path.abspath("."),
                                              prefix="preexist_link_space") as tmp_dir):

                # This only sets the paths; the target directory and the link
                # themselves are created below.
                target = Path(tmp_dir, "target_dir")
                link = Path(tmp_dir, "link")
                if not broken:
                    target.mkdir()
                    Path(target, "file").write_text("contents", encoding="utf-8")
                # The link is relative, since target.name is only the last
                # part of the target's path ("target_dir"), which is resolved
                # relative to the directory containing the link.
                link.symlink_to(target.name)

                if method == "quit":
                    # assertRaises() checks that the code in the "with" block
                    # below raises the specified exception.
                    with self.assertRaises(FileExistsError):
                        util.handle_preexisting_path(link, method)
                    # Check that the symlink still exists.
                    self.assertTrue(link.is_symlink())
                else:
                    util.handle_preexisting_path(link, method)
                    # Check that nothing at all is left at the path "link":
                    # both methods ("delete" and "rename") should remove the
                    # link from that path, and handle_preexisting_path()
                    # doesn't create anything in its place (the new experiment
                    # directory is created later, by setup.py).  The two calls
                    # cover the two ways something could still be there:
                    #
                    # * is_symlink() is True if a link is still at that path,
                    #   whether broken or not.  It is the only way to catch a
                    #   leftover broken link, since exists() is False for one.
                    #
                    # * exists() is True if a real file or directory is at
                    #   that path, e.g. if a bug replaced the link with a copy
                    #   of its target.  is_symlink() would be False for that.
                    #
                    # assertFalse(A or B) passes only if both A and B are
                    # False, so either check alone would miss one of the cases.
                    self.assertFalse(link.is_symlink() or link.exists())
                    renamed = glob.glob(f"{link}_old_*")
                    if method == "delete":
                        self.assertEqual(len(renamed), 0)
                    else:
                        # There is exactly one item in renamed.
                        self.assertEqual(len(renamed), 1)
                        # That item is still a symlink.
                        self.assertTrue(Path(renamed[0]).is_symlink())
                        # The renamed link points to the original target.
                        # os.readlink() returns the path stored in the link,
                        # without resolving it.
                        self.assertEqual(os.readlink(renamed[0]), target.name)

                if not broken:
                    # The target directory the link pointed to still contains
                    # the file, and the file has its original contents.
                    self.assertEqual(os.listdir(target), ["file"])
                    self.assertEqual(
                        Path(target, "file").read_text(encoding="utf-8"), "contents")

                # For every case, the only real (non-symlink) entry in tmp_dir
                # should be target_dir, if it originally existed (i.e. broken
                # was False).  The link (or the renamed link) is not counted,
                # since is_symlink() is True for it.
                self.assertEqual(
                    len([d for d in Path(tmp_dir).iterdir() if not d.is_symlink()]),
                    0 if broken else 1)

    def test_check_var_valid_value(self):
        """ Test that a string is available in a given list. """
        self.assertTrue(util.check_var_valid_value("rice", ["egg", "spam", "rice"]))

    def test_filesys_cmds(self):
        """ Test the functions that perform filesystem commands"""

        with tempfile.TemporaryDirectory(
            dir=os.path.abspath("."),
            prefix="filesys_space",
            ) as tmp_dir:

            testable_path = os.path.join(
                tmp_dir,
                "dir",
                )

            # Make sure a desired path is created
            os.makedirs(testable_path)
            self.assertTrue(os.path.exists(testable_path))

            # Make sure a file is copied
            shutil.copy(f"{self.ushdir}/python_utils/misc.py", f"{testable_path}/miscs.py")
            self.assertTrue(os.path.exists(f"{testable_path}/miscs.py"))

    def test_run_command(self):
        """ Test the return of the run_command task is as expected."""
        self.assertEqual(util.run_command("echo hello"), (0, "hello", ""))

    def test_metplus_common_conf_default(self):
        """Test that the default value of METPLUS_COMMON_CONF in config_defaults.yaml is the path
        to the workflow's common.conf.  The defaults of the settings it is built from (PARMdir and
        METPLUS_PARMdir) are rendered in turn, starting from the top directory of this clone."""
        top_dir = Path(__file__).resolve().parents[2]
        user = get_yaml_config(top_dir / "ush" / "config_defaults.yaml")["user"]
        user["HOMEdir"] = str(top_dir)
        for key in ("PARMdir", "METPLUS_PARMdir", "METPLUS_COMMON_CONF"):
            user[key] = jinja2.Template(user[key]).render(user=user)
        self.assertTrue(os.path.isfile(user["METPLUS_COMMON_CONF"]))

    def test_create_symlink_to_file(self):
        """ Test that a simlink is created as expected."""

        target = f"{self.test_dir}/test_python_utils.py"
        with tempfile.TemporaryDirectory(
            dir=os.path.abspath("."),
            prefix="simlink_space",
            ) as tmp_dir:

            symlink = os.path.join(
                tmp_dir,
                "test_python_utils.py"
                )
            util.create_symlink_to_file(target, symlink)

    def test_print_input_args(self):
        """ Test that print_input_args can count the args. """
        valid_args = {"arg1": 1, "arg2": 2, "arg3": 3, "arg4": 4}
        self.assertEqual(util.print_input_args(valid_args), 4)

    def test_config_parser(self):
        """ Test loading different config files """
        cfg = {"HRS": ["1", "2"]}
        shell_str = util.cfg_to_shell_str(cfg)
        self.assertIn('HRS=( "1" "2" )\n', shell_str)
        # ini file
        file_path = os.path.join(
            self.ushdir,
            "python_utils",
            "test_data",
            "Externals.cfg",
            )
        cfg = util.load_ini_config(file_path)
        self.assertIn(
            "regional_workflow", util.get_ini_value(cfg, "regional_workflow", "repo_url")
        )

    def test_parse_test_list_get_test_name(self):
        """ Test extraction of WE2E test names from a list of file names.
            Some of the file names in the list have the expected form for
            a WE2E test configuration file (i.e. config.<test_name>.yaml)
            while others do not.  In the latter case, get_test_name() should
            return None."""
        test_cases = [
            ("config.MET_verification.yaml", "MET_verification"),
            ("/path/to/test_configs/deterministic/config.MET_verification.yaml",
             "MET_verification"),
            ("config.MET_verification.yaml.old01", None),
            ("MET_verification.yaml", None),
            ("config.yaml", None),
            ("config..yaml", None),
            ("README.md", None),
        ]
        for filename, expected in test_cases:
            with self.subTest(filename=filename):
                self.assertEqual(util.get_test_name(filename), expected)

    def test_parse_test_list_get_tests_to_run(self):
        """ Test parsing of different --tests arguments formats """
        # get all existing tests from tests/WE2E/test_configs directory
        test_configs_dir = Path(self.ushdir).parent / "tests" / "WE2E" / "test_configs"
        test_categories = [f.name for f in os.scandir(test_configs_dir) if f.is_dir()]
        we2e_tests = {}
        for test_category in test_categories:
            we2e_tests[test_category] = []
            # Keep the test names of the items in the test category directory that
            # are test configuration files.  get_test_name() returns None for items
            # not named config.<test_name>.yaml (e.g. backups), and is_file() is
            # False for e.g. subdirectories (but True for symbolic links to files).
            for f in os.scandir(os.path.join(test_configs_dir, test_category)):
                test_name = util.get_test_name(f.name)
                if test_name and f.is_file():
                    we2e_tests[test_category].append(test_name)

        total_test_num = sum(len(tests) for tests in we2e_tests.values())
        all_tests = [item for tests in we2e_tests.values() for item in tests]

        # sub tests to run to test different values for --tests argument and their expected results
        # each test contains:
        # * name of the test to identify it if it fails
        # * list of arguments to pass to the --tests argument
        # * expected number of tests that were found
        # * exception that is expected to be raised (set to None if no exception is expected)
        # Note: number of expected tests for tests that raise exceptions are set to the expected
        #  number of valid tests found if logic is revised to ignore/warn instead of error when a
        #  bad value is provided, enhanced to support multiple test categories or categories in
        #  file list files, etc. These tests are noted with "(not supported)" in the name.

        test_cases = [
            (
                "all",
               ["all"],
               total_test_num, None
            ),
            (
                "single test",
                 ["MET_verification_winter_wx"],
                 1, None
            ),
            (
                "single test invalid",
                 ["pizza"],
                 0, FileNotFoundError
            ),
            (
                "single test file name (not supported)",
                 ["config.MET_verification_winter_wx.yaml"],
                 1, FileNotFoundError
            ),
            (
                "multiple tests",
                 ["MET_verification_winter_wx", "vx-det_multicyc_fcst-overlap_ncep-hrrr"],
                 2, None
            ),
            (
                "all tests listed out",
                 all_tests,
                 total_test_num, None
            ),
            (
                "multiple tests one invalid",
                 ["MET_verification_winter_wx", "pudding"],
                 1, FileNotFoundError
            ),
            (
                "subdirectory invalid",
                 ["olives"],
                 0, FileNotFoundError
            ),
            (
                "2 subdirectories (not supported)",
                 ["deterministic", "ensemble"],
                 len(we2e_tests["deterministic"] + we2e_tests["ensemble"]), FileNotFoundError
            ),
        ]

        # add test cases for each subdirectory
        # list of test names and temporary file containing list of test names
        for test_cat, tests in we2e_tests.items():
            test_cases.append((
                f"{test_cat} subdir",
                [test_cat],
                len(tests), None
            ))
            test_cases.append((
                f"file path - {test_cat} subdir",
                [self.create_tmp_test_file(tests)],
                len(tests), None
            ))

        # name of file path using temporary files
        test_cases.append((
            "file path - all tests",
            [self.create_tmp_test_file(all_tests)],
            total_test_num, None
        ))

        # file path that contains an invalid test name
        test_cases.append((
            "file path - invalid test name",
            [self.create_tmp_test_file(["MET_verification_winter_wx", "pizza"])],
            1, FileNotFoundError
        ))

        # file path that contains a test category (not supported)
        test_cases.append((
            "file path - category (not supported)",
            [self.create_tmp_test_file(["deterministic"])],
            len(we2e_tests["deterministic"]), FileNotFoundError
        ))

        # test both options for names_only argument to get_tests_to_run function
        for names_only in (True, False):
            for name, inputs, expected, exception in test_cases:
                with self.subTest(msg=name, inputs=inputs, expected=expected):
                    if exception:
                        with self.assertRaises(exception):
                            util.get_tests_to_run(inputs, names_only=names_only)
                    else:
                        actual_results = util.get_tests_to_run(inputs, names_only=names_only)
                        self.assertEqual(len(actual_results), expected)
                        if not names_only:
                            for result in actual_results:
                                self.assertIn(str(test_configs_dir), str(result))

    def create_tmp_test_file(self, contents: list) -> str:
        """Helper to create a temporary file and automatically schedule its deletion."""
        with tempfile.NamedTemporaryFile(mode="w", delete=False) as tmp:
            tmp.write("\n".join(contents))
            file_path = tmp.name

        self.addCleanup(os.remove, file_path)
        return file_path

    def setUp(self):
        """setUp is where we do preparation for running the unittests.
        If you need to download files for running test cases, prepare common stuff
        for all test cases etc, this is the best place to do it"""

        util.set_env_var("DEBUG", "FALSE")
        self.test_dir = Path(__file__).resolve().parent
        self.ushdir = self.test_dir.parents[1] / "ush"

if __name__ == "__main__":
    unittest.main()
