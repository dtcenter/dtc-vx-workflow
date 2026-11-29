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

CONFIG_YAML_GLOB = f"test_configs/**/{TEST_FILE_GLOB}"

def _glob_test_files(pattern):
    """
    Returns the paths (relative to REPO_WE2E_TESTS_DIR) of the files matching a glob
    pattern.  Only files (including symbolic links to files) are returned, not
    e.g. directories whose names happen to match the pattern.
    """
    return [f for f in glob.glob(pattern, recursive=True, root_dir=REPO_WE2E_TESTS_DIR)
            if (REPO_WE2E_TESTS_DIR / f).is_file()]

ALL_TESTS = _glob_test_files(CONFIG_YAML_GLOB)
TEST_DIRS = next(os.walk(os.path.join(REPO_WE2E_TESTS_DIR, "test_configs")))[1]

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

def get_pretty_list(test_list):
    return "\n".join(str(x) for x in test_list)

def get_we2e_tests_to_run_from_tests_arg(args_tests, names_only=False):
    tests_to_check = _get_requested_we2e_test_names_from_tests_arg(args_tests)
    tests_to_run = _get_unique_we2e_test_config_paths_from_names(tests_to_check)
    if names_only:
        return _get_we2e_test_names_from_config_paths(tests_to_run)
    return tests_to_run

def _get_requested_we2e_test_names_from_tests_arg(args_tests):
    # If args.tests is a list of length more than one, we assume it is a list of test names
    if len(args_tests) > 1:
        logging.debug(f"User specified a list of tests:\n{args_tests}")
        return args_tests

    # First see if args.tests is a valid test name
    user_spec_tests = args_tests
    logging.debug(f"Checking if {user_spec_tests} is a valid test name")
    match = _get_we2e_test_config_path_from_name(user_spec_tests[0])
    if match:
        return user_spec_tests

    # If not a valid test name, check if it is a test suite
    logging.debug(f"Checking if {user_spec_tests} is a valid test suite")
    if user_spec_tests[0] == "all":
        tests_to_check = _get_we2e_test_names_from_config_paths(ALL_TESTS)
        logging.debug(f"Will check all tests:\n{tests_to_check}")
        return tests_to_check

    if user_spec_tests[0] in TEST_DIRS:
        # If a subdirectory under test_configs/ is specified, run all
        # tests in that directory
        logging.debug(
            f"{user_spec_tests[0]} is one of the testing directories:\n{TEST_DIRS}"
        )
        logging.debug(
            f"Will run all tests in test_configs/{user_spec_tests[0]}"
        )
        tests_in_dir = _glob_test_files(f"test_configs/{user_spec_tests[0]}/{TEST_FILE_GLOB}")
        return _get_we2e_test_names_from_config_paths(tests_in_dir)

    # If we have gotten this far then the only option left for user_spec_tests is a
    # file containing test names
    logging.debug(
        f"Checking if {user_spec_tests} is a file containing test names"
    )
    if not Path(user_spec_tests[0]).is_file():
        raise FileNotFoundError(
            dedent(
                f"""
        The specified 'tests' argument '{user_spec_tests}'
        does not appear to be a valid test name, a valid test suite, a subdirectory
        under test_configs/, or a file containing valid test names.

        Check your inputs and try again.
        """
            )
        )

    # read file to get list of files to check
    with open(user_spec_tests[0], encoding="utf-8") as f:
        tests_to_check = [x.rstrip() for x in f]
    return tests_to_check

def _get_we2e_test_names_from_config_paths(test_list) -> list[str]:
    test_names = []
    for f in test_list:
        test_name = get_we2e_test_name_from_config_path(f)
        if test_name:
            test_names.append(test_name)
        else:
            logging.debug(f"Skipping non-test file {Path(f).name}")

    return test_names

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
        # Skip blank/empty testnames; this avoids failure if newlines or spaces are included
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
    testfilenames = []
    for testfile in ALL_TESTS:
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

def _get_we2e_test_config_path_from_name(test: str):
    """
    Checks that a string corresponds to a valid test name

    Args:
        test (str): Potential test name

    Returns:
        config: Name of the test configuration file (empty string if no test file is found)
    """
    # potential test file for input test name
    test_config = f"{TEST_FILE_PREFIX}{test.strip()}{TEST_FILE_SUFFIX}"
    config = ""
    for testfile in ALL_TESTS:
        if test_config in testfile:
            logging.debug(f"found test {test}, testfile {testfile}")
            config = REPO_WE2E_TESTS_DIR / Path(testfile)
    return config
