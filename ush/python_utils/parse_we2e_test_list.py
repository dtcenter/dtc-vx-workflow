#!/usr/bin/env python3

"""
This file provides utilities for gathering end-to-end test names
Supported formats include:

    a) A test name or list of test names.
    b) A subdirectory name under test_configs/
    c) The name of a file (full or relative path) containing a list of test names.
    d) "all" to run all tests
"""

import os
import logging
import glob
from textwrap import dedent
from pathlib import Path
from typing import Optional

REPO_WE2E_TESTS_DIR = Path(__file__).absolute().parents[2] / "tests" / "WE2E"

# Test configuration files are named {TEST_FILE_PREFIX}<test_name>{TEST_FILE_SUFFIX}.
TEST_FILE_PREFIX = "config."
TEST_FILE_SUFFIX = ".yaml"
TEST_FILE_GLOB = f"{TEST_FILE_PREFIX}*{TEST_FILE_SUFFIX}"

def get_we2e_test_config_rel_paths(categ="**"):
    """
    Returns the paths, relative to REPO_WE2E_TESTS_DIR, to the test configuration
    files either in one WE2E test category (if categ is specified to be
    something other than its default value of "**") or in all of them (if
    categ is set to its default value).  The test categories are the
    subdirectories of REPO_WE2E_TESTS_DIR/test_configs/.  The test configuration
    files are found using the glob pattern

        test_configs/<categ>/{TEST_FILE_GLOB}

    This pattern is relative to REPO_WE2E_TESTS_DIR, and TEST_FILE_GLOB is

        {TEST_FILE_PREFIX}*{TEST_FILE_SUFFIX}

    i.e. config.*.yaml.  Only paths to files (including symbolic links to
    files) are returned.  Paths to directories whose names happen to match
    the pattern are excluded.

    The paths are found each time this function is called (instead of once,
    when this module is imported, e.g. by setting a global variable), so
    that REPO_WE2E_TESTS_DIR is read each time they are needed.

    Note that:
    1) Symbolic links (both absolute and relative ones) are followed
       wherever they point, including outside the directory that is searched
       (REPO_WE2E_TESTS_DIR/test_configs/ or one of its subdirectories) or
       completely outside the dtc-vx-workflow repository.  Such a link to an
       existing file is returned as the path of the link, not of its target
       (regardless of whether the target is in or outside the repository).
       This allows _get_unique_we2e_test_config_paths_from_names() to
       recognize a link to the configuration file of another test.
    2) Files in a directory reached through a symbolic link (e.g. a test
       category under REPO_WE2E_TESTS_DIR/test_configs/ that is a symbolic link
       to a directory) are also returned.
    3) The relative path to a symbolic link whose target does not exist
       (i.e. a broken symbolic link) is not returned.

    Args:
        categ (str): Name of the test category to search, or "**" (the
            default) to search all test categories.  A test category is
            expected to exist; for one that does not, an empty list is
            returned (without a warning or error).

    Returns:
        paths: List of the paths (relative to REPO_WE2E_TESTS_DIR) of the test
            configuration files found
    """
    pattern = f"test_configs/{categ}/{TEST_FILE_GLOB}"
    return [f for f in glob.glob(pattern, recursive=True, root_dir=REPO_WE2E_TESTS_DIR)
            if (REPO_WE2E_TESTS_DIR / f).is_file()]

def _get_we2e_test_categ_names():
    """
    Returns the names of the WE2E test categories, i.e. of the subdirectories
    under REPO_WE2E_TESTS_DIR/test_configs/.

    As in get_we2e_test_config_rel_paths(), this is done in a function so that
    REPO_WE2E_TESTS_DIR is re-read each time the names are needed.
    """
    return next(os.walk(os.path.join(REPO_WE2E_TESTS_DIR, "test_configs")))[1]

def get_we2e_test_name_from_config_path(filename) -> Optional[str]:
    """
    Gets the name of a test from the name of its configuration file

    Args:
        filename (str or Path): Name (or path) of a file

    Returns:
        test_name: Name of the test if the file name has the form
            {TEST_FILE_PREFIX}<test_name>{TEST_FILE_SUFFIX} (with a non-empty
            <test_name>), None otherwise (i.e. if the file is not a test
            configuration file)
    """
    name = Path(filename).name
    if (name.startswith(TEST_FILE_PREFIX) and name.endswith(TEST_FILE_SUFFIX)
            and len(name) > len(TEST_FILE_PREFIX) + len(TEST_FILE_SUFFIX)):
        return name[len(TEST_FILE_PREFIX):-len(TEST_FILE_SUFFIX)]
    return None

def get_pretty_list(test_list, indent_by=0):
    """
    Returns the items of a list as a string, one item per line.

    Args:
        test_list (list): Items to include; each is converted with str().
        indent_by (int): Number of spaces to put before each item (default 0).

    Returns:
        str: The items, separated by newlines (with no trailing newline).
    """
    return "\n".join(" " * indent_by + str(x) for x in test_list)

def get_we2e_tests_to_run_from_tests_arg(args_tests, names_only=False):
    """
    Returns the WE2E tests specified by the --tests argument of
    run_we2e_tests.py or run_diff.py.

    Args:
        args_tests (list[str]): Values of the --tests argument: one or more
            test names, or a single test category, file containing test names
            (one per line), or "all".
        names_only (bool): If True, return the names of the tests instead of
            the paths to their configuration files (default False).

    Returns:
        list: Absolute paths (as Path) to the configuration files of the
            tests, or (if names_only is True) the names of the tests, with
            duplicates removed.

    Raises:
        FileNotFoundError: If args_tests is not valid, or if a requested test
            is not found.
        ValueError: If two test configuration files have the same name.
    """
    test_names_requested = _get_requested_we2e_test_names_from_tests_arg(args_tests)
    test_paths_to_run = _get_unique_we2e_test_config_paths_from_names(test_names_requested)
    if names_only:
        return _get_we2e_test_names_from_config_paths(test_paths_to_run)
    return test_paths_to_run

def _get_requested_we2e_test_names_from_tests_arg(args_tests):
    # If args_tests is a list containing more than one element, we assume it is
    # a list of test names.
    if len(args_tests) > 1:
        test_names = args_tests
        logging.debug(f"Requested tests are:\n{get_pretty_list(test_names, indent_by=2)}")
        return test_names

    # Since at this point args_tests is a list of length 1, save that element in
    # a new variable.
    user_spec_test = args_tests[0]

    # If user_spec_test is a valid test name, return a list containing only that
    # name.
    logging.debug(f"Checking if '{user_spec_test}' is a valid WE2E test name...")
    match = _get_we2e_test_config_path_from_name(user_spec_test)
    if match:
        test_names = [user_spec_test]
        logging.debug(f"Requested tests are:\n{get_pretty_list(test_names, indent_by=2)}")
        return test_names

    # If user_spec_test is not a valid test name, check if it's a test category,
    # i.e. one of the subdirectories of REPO_WE2E_TESTS_DIR/test_configs.  If
    # so, return the names of all the tests in that category.
    logging.debug(f"Checking if '{user_spec_test}' is a valid WE2E test category...")
    test_categ_names = _get_we2e_test_categ_names()
    if user_spec_test in test_categ_names:
        logging.debug(
            f"'{user_spec_test}' is one of the available WE2E test categories:\n"
            f"{get_pretty_list(test_categ_names, indent_by=2)}"
        )
        logging.debug(
            f"Will run all tests in:\n  {REPO_WE2E_TESTS_DIR}/test_configs/{user_spec_test}"
        )
        tests_in_dir = get_we2e_test_config_rel_paths(user_spec_test)
        test_names = _get_we2e_test_names_from_config_paths(tests_in_dir)
        logging.debug(f"Requested tests are:\n{get_pretty_list(test_names, indent_by=2)}")
        return test_names

    # If user_spec_test is neither a valid test name nor a test category,
    # check if it is a file containing test names.  If so, return the
    # lines in that file.
    logging.debug(
        f"Checking if '{user_spec_test}' is a file containing WE2E test names..."
    )
    if Path(user_spec_test).is_file():
        with open(user_spec_test, encoding="utf-8") as f:
            test_names = [x.rstrip() for x in f]
        logging.debug(f"Requested tests are:\n{get_pretty_list(test_names, indent_by=2)}")
        return test_names

    # If user_spec_test is "all", return the names of all the WE2E tests in
    # REPO_WE2E_TESTS_DIR/test_configs.
    logging.debug(f"Checking if '{user_spec_test}' is set to 'all'...")
    if user_spec_test == "all":
        logging.debug(
            f"Will run all WE2E tests in:\n  {REPO_WE2E_TESTS_DIR}/test_configs"
        )
        test_names = _get_we2e_test_names_from_config_paths(get_we2e_test_config_rel_paths())
        logging.debug(f"Requested tests are:\n{get_pretty_list(test_names, indent_by=2)}")
        return test_names

    raise FileNotFoundError(
        dedent(
            f"""
    The specified '--tests' argument '{user_spec_test}'
    does not appear to be a valid test name, a test category (i.e. a
    subdirectory of test_configs/), a file containing valid test names, or
    "all".

    Check your inputs and try again.
    """
        )
    )

def _get_we2e_test_names_from_config_paths(we2e_test_config_paths) -> list[str]:
    """
    Returns the names of the WE2E tests whose configuration file paths are given.

    A path whose file name does not have the form
    {TEST_FILE_PREFIX}<test_name>{TEST_FILE_SUFFIX} is not that of a test
    configuration file, so it is skipped (with a debug message).

    Args:
        we2e_test_config_paths (list): Paths (absolute or relative, as str or
            Path) to WE2E test configuration files.

    Returns:
        list[str]: Names of the WE2E tests, in the same order as the paths.
    """
    we2e_test_names = []
    for config_path in we2e_test_config_paths:
        test_name = get_we2e_test_name_from_config_path(config_path)
        if test_name:
            we2e_test_names.append(test_name)
        else:
            logging.debug(f"Skipping non-test file {Path(config_path).name}")

    return we2e_test_names

def _get_unique_we2e_test_config_paths_from_names(tests: list) -> list:
    """
    Checks that all tests in a provided list of tests are valid

    Args:
        tests (list): List of potentially valid test names

    Returns:
        tests_to_run: List of configuration files corresponding to test names
    """
    logging.info("Checking that all tests are valid")

    # Check that there are no duplicate test filenames
    _check_we2e_test_config_names_unique()

    tests_to_run = []
    for test in tests:
        # Skip blank/empty testnames; this avoids failure if newlines or spaces
        # are included.
        if not test or test.isspace():
            continue
        # Skip if string has an octothorpe
        if "#" in test:
            logging.debug(
                f"Assuming line is a comment due to presence of '#' character:\n{test}"
            )
            continue
        match = _get_we2e_test_config_path_from_name(test)
        if not match:
            raise FileNotFoundError(f"Could not find test {test}")
        tests_to_run.append(match)
    # Because some test files are symlinked to other tests, check that we don't
    # include the same test twice
    for testfile in tests_to_run.copy():
        testfile = Path(testfile)
        if testfile.is_symlink() and testfile.resolve() in tests_to_run:
            logging.warning(
                dedent(
                    f"""WARNING: test file {testfile} is a symbolic link to a
                            test file ({testfile.resolve()}) that is also included in
                            the test list. Only the latter test will be run."""
                )
            )
            tests_to_run.remove(str(testfile))
    if len(tests_to_run) != len(set(tests_to_run)):
        logging.warning(
            "\nWARNING: Duplicate test names were found in list. "
            "Removing duplicates and continuing.\n"
        )
        tests_to_run = list(set(tests_to_run))
    return tests_to_run

def _check_we2e_test_config_names_unique():
    """
    Checks that no two WE2E test configuration files under
    REPO_WE2E_TESTS_DIR/test_configs have the same file name, i.e. that each
    test name is used by only one test.

    For example, if both test_configs/deterministic/config.foo.yaml and
    test_configs/ensemble/config.foo.yaml existed, the test name "foo" would
    not identify a single test.

    Raises:
        ValueError: If two such files have the same name (with their paths in
            the error message).
    """
    testfilenames = []
    for testfile in get_we2e_test_config_rel_paths():
        testfile = Path(testfile)
        if testfile.name in testfilenames:
            duplicates = glob.glob(f"test_configs/**/{testfile.name}",
                                   recursive=True, root_dir=REPO_WE2E_TESTS_DIR)
            raise ValueError(
                dedent(
                    f"""
                            Found duplicate test file names:
                            {duplicates}
                            Ensure that each test file name under the test_configs/ directory
                            is unique.
                            """
                )
            )
        testfilenames.append(testfile.name)

def _get_we2e_test_config_path_from_name(test_name: str) -> Optional[Path]:
    """
    Returns the path to the configuration file of a WE2E test, given its name.

    Args:
        test_name (str): Possible name of a WE2E test (leading and trailing
            white space is ignored).

    Returns:
        Path: Absolute path to the test's configuration file, i.e. the file
            under REPO_WE2E_TESTS_DIR/test_configs named
            {TEST_FILE_PREFIX}<test_name>{TEST_FILE_SUFFIX}, or None if there
            is no such file.
    """
    config_file_name = f"{TEST_FILE_PREFIX}{test_name.strip()}{TEST_FILE_SUFFIX}"
    for config_rel_path in get_we2e_test_config_rel_paths():
        if Path(config_rel_path).name == config_file_name:
            logging.debug(f"Found test {test_name}, config file {config_rel_path}")
            return REPO_WE2E_TESTS_DIR / config_rel_path
    return None
