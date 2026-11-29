#!/usr/bin/env python3

import re

def find_pattern_in_str(pattern, source):
    """Finds a regular expression (regex) pattern in a string

    Args:
        pattern (str): Regex pattern
        source  (str): Text string to search for regex pattern
    Returns:
        A tuple of matched groups or None
    """
    pattern = re.compile(pattern)
    for match in re.finditer(pattern, source):
        return match.groups()
    return None


def find_pattern_in_file(pattern, file_name):
    """Finds a regular expression (regex) pattern in a file

    Args:
        pattern   (str): Regex pattern
        file_name (str): Name of text file
    Returns:
        A tuple of matched groups or None
    """
    pattern = re.compile(pattern)
    with open(file_name) as f:
        for line in f:
            for match in re.finditer(pattern, line):
                return match.groups()
    return None


def dict_find(user_dict, substring):
    """Find any keys in a dictionary that contain the provided substring

    Args:
        user_dict: dictionary to search
        substring: substring to search keys for
    Return:
        True if substring found, otherwise False
    """

    if not isinstance(user_dict, dict):
        return False

    for key, value in user_dict.items():
        if substring in key:
            return True
        if isinstance(value, dict):
            if dict_find(value, substring):
                return True

    return False


def get_pretty_list(items, indent_by=0):
    """
    Returns the items of a list as a string, one item per line.

    Args:
        items (list): Items to include; each is converted with str().
        indent_by (int): Number of spaces to put before each item (default 0).

    Returns:
        str: The items, separated by newlines (with no trailing newline).
    """
    return "\n".join(" " * indent_by + str(item) for item in items)
