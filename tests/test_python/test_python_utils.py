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
from unittest import mock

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

    def test_parse_we2e_test_list_get_we2e_test_name_from_config_path(self):
        """ Test extraction of WE2E test names from a list of file names.
            Some of the file names in the list have the expected form for
            a WE2E test configuration file (i.e. config.<test_name>.yaml)
            while others do not.  In the latter case, get_we2e_test_name_from_config_path() should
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
                self.assertEqual(util.get_we2e_test_name_from_config_path(filename), expected)

    def test_parse_we2e_test_list_get_we2e_tests_to_run_from_tests_arg(self):
        """ Test parsing of different --tests arguments formats.  The tests
            are run on a temporary test_configs directory with its own test
            configuration files, so that they do not depend on the WE2E tests
            in the repository. """

        with tempfile.TemporaryDirectory(prefix="parse_we2e_test_list_space") as tmp_dir:
            tmp_we2e_tests_dir = Path(tmp_dir)
            test_configs_dir = tmp_we2e_tests_dir / "test_configs"
            categ_a = test_configs_dir / "catA"
            categ_b = test_configs_dir / "catB"
            categ_a.mkdir(parents=True)
            categ_b.mkdir()
            # Test configuration files (the contents don't matter here)
            for config_path in (categ_a / "config.a1.yaml", categ_a / "config.a2.yaml",
                                categ_b / "config.b1.yaml"):
                config_path.write_text("")
            # Items that are not test configuration files
            (categ_a / "config.a1.yaml.old01").write_text("")
            (categ_a / "README.md").write_text("")
            (categ_a / "config.notatest.yaml").mkdir()

            all_test_names = ["a1", "a2", "b1"]

            # Each test case contains:
            # * name of the test case, to identify it if it fails
            # * list of arguments to pass to the --tests argument
            # * expected (sorted) list of the names of the tests to run
            # * exception that is expected to be raised (None if no exception
            #   is expected; the expected results are then not checked)
            test_cases = [
                ("all", ["all"],
                 ["a1", "a2", "b1"], None),
                ("single test", ["a1"],
                 ["a1"], None),
                ("multiple tests", ["a1", "b1"],
                 ["a1", "b1"], None),
                ("duplicate test", ["a1", "a1"],
                 ["a1"], None),
                ("catA subdir", ["catA"],
                 ["a1", "a2"], None),
                ("catB subdir", ["catB"],
                 ["b1"], None),
                ("all tests listed out", all_test_names,
                 ["a1", "a2", "b1"], None),
                ("file path - all tests", [self.create_tmp_test_file(all_test_names)],
                 ["a1", "a2", "b1"], None),
                ("file path - blank and comment lines",
                 [self.create_tmp_test_file(["b1", "", "# comment", "a2"])],
                 ["a2", "b1"], None),
                ("single test invalid", ["pizza"],
                 None, FileNotFoundError),
                ("single test file name (not supported)", ["config.a1.yaml"],
                 None, FileNotFoundError),
                ("multiple tests one invalid", ["a1", "pudding"],
                 None, FileNotFoundError),
                ("subdirectory invalid", ["olives"],
                 None, FileNotFoundError),
                ("non-test directory with a test-like name", ["notatest"],
                 None, FileNotFoundError),
                ("2 subdirectories (not supported)", ["catA", "catB"],
                 None, FileNotFoundError),
                ("file path - invalid test name",
                 [self.create_tmp_test_file(["a1", "pizza"])],
                 None, FileNotFoundError),
                ("file path - category (not supported)",
                 [self.create_tmp_test_file(["catA"])],
                 None, FileNotFoundError),
            ]

            # Point parse_we2e_test_list to the temporary test_configs
            # directory created above, using mock.patch.object() from the
            # unittest.mock module of the Python standard library.  This works
            # as follows:
            #
            # * The module-level variables of parse_we2e_test_list.py (such as
            #   REPO_WE2E_TESTS_DIR) are attributes of the module object
            #   util.parse_we2e_test_list, i.e. entries in its dictionary
            #   (util.parse_we2e_test_list.__dict__).
            # * The functions in parse_we2e_test_list.py look up
            #   REPO_WE2E_TESTS_DIR in that dictionary each time they use it
            #   (not once, when they are defined), so changing the entry
            #   changes what they see on their next call.
            # * On entering the "with" block, mock.patch.object() saves the
            #   current value of util.parse_we2e_test_list.REPO_WE2E_TESTS_DIR
            #   and replaces it with tmp_we2e_tests_dir.  On leaving the
            #   block, it restores the original value, also if the block is
            #   left because of a failed assertion or an exception, so other
            #   tests always see the original value.  In effect, it does the
            #   following (with module = util.parse_we2e_test_list):
            #
            #     original = getattr(module, "REPO_WE2E_TESTS_DIR")
            #     setattr(module, "REPO_WE2E_TESTS_DIR", tmp_we2e_tests_dir)
            #     try:
            #         ...  # the body of the "with" block
            #     finally:
            #         setattr(module, "REPO_WE2E_TESTS_DIR", original)
            #
            # This only works because parse_we2e_test_list.py reads
            # REPO_WE2E_TESTS_DIR when its functions are called (e.g. in
            # get_we2e_test_config_rel_paths() and
            # _get_we2e_test_categ_names()), not only when the module is
            # imported.  Also, the patch replaces the variable only in
            # parse_we2e_test_list itself: a module that imported it with
            # "from parse_we2e_test_list import REPO_WE2E_TESTS_DIR" would
            # keep its own copy of the original value.
            with mock.patch.object(util.parse_we2e_test_list, "REPO_WE2E_TESTS_DIR",
                                   tmp_we2e_tests_dir):
                # Test both options for the names_only argument; with
                # names_only=False, get the names from the returned paths.
                for names_only in (True, False):
                    for name, inputs, expected, exception in test_cases:
                        with self.subTest(msg=name, inputs=inputs, names_only=names_only):
                            if exception:
                                with self.assertRaises(exception):
                                    util.get_we2e_tests_to_run_from_tests_arg(
                                        inputs, names_only=names_only)
                                # This "continue" will skip over the rest of the
                                # "with self.subTest(...)" block and go on to
                                # the next iteration of the for-loop
                                # "for name, ... in test_cases:".
                                continue
                            results = util.get_we2e_tests_to_run_from_tests_arg(
                                inputs, names_only=names_only)
                            # With names_only=False, the results are paths.
                            # Check that each one is a file in the temporary
                            # test_configs tree (i.e. that the patch of
                            # REPO_WE2E_TESTS_DIR took effect), then turn the
                            # paths into test names for the comparison below.
                            if not names_only:
                                for config_abspath in results:
                                    # Check that the absolute path of the config
                                    # file starts with the temporary directory.
                                    # This verifies that the patch of
                                    # REPO_WE2E_TESTS_DIR by mock.patch.object()
                                    # took effect.
                                    self.assertTrue(
                                        str(config_abspath).startswith(str(test_configs_dir)))
                                    # Check that the path is that of an existing
                                    # file (not, e.g., a directory).
                                    self.assertTrue(Path(config_abspath).is_file())
                                # Get the test names from the paths.
                                results = [util.get_we2e_test_name_from_config_path(r)
                                           for r in results]
                            self.assertEqual(sorted(results), expected)

    def test_parse_we2e_test_list_repo_tests(self):
        """ Test that the list of all WE2E tests in the repository can be
            obtained, and that each test in it has a configuration file.  (The
            parsing of the --tests argument is tested more thoroughly in
            test_parse_we2e_test_list_get_we2e_tests_to_run_from_tests_arg.) """
        test_configs_dir = self.ushdir.parent / "tests" / "WE2E" / "test_configs"
        config_abspaths = util.get_we2e_tests_to_run_from_tests_arg(["all"])
        self.assertGreater(len(config_abspaths), 0)
        for config_abspath in config_abspaths:
            self.assertTrue(str(config_abspath).startswith(str(test_configs_dir)))
            self.assertTrue(Path(config_abspath).is_file())
            self.assertIsNotNone(util.get_we2e_test_name_from_config_path(config_abspath))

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
