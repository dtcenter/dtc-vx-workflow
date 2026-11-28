#!/usr/bin/env python3

"""
Handle the existence of a directory.
"""

import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from textwrap import dedent
from .check_var_valid_value import check_var_valid_value

logger = logging.getLogger(__name__)


def handle_preexisting_path(path, method):
    """Checks for a preexisting directory or file and, if present, deals with it
    according to the specified method.  If the path is a symbolic link, the
    method is applied to the link itself, never to its target.

    Args:
        path   (str): Path to directory
        method (str): Could be any of [ ``'delete'``, ``'rename'``, ``'quit'`` ]
    Returns:
        None
    Raises:
        ValueError: If an invalid method for dealing with a pre-existing directory is specified
        FileExistsError: If the specified directory or file (or a symbolic link
            with that name) already exists and the method is ``'quit'``
    """

    valid_methods = ["delete", "rename", "quit"]
    try:
        check_var_valid_value(method, valid_methods)
    except ValueError:
        errmsg = dedent(
            f"""
            Invalid method for dealing with pre-existing directory specified
            method = {method}
            Valid methods are: {valid_methods}
            """
        )
        raise ValueError(errmsg) from None
    path = Path(path)
    # Check if path is a symlink.  path.is_symlink() returns True both for a
    # link whose target exists and for a broken link (one whose target
    # doesn't exist), so both cases are passed to _handle_symlink().
    if path.is_symlink():
        # For symbolic links, apply the method to the link itself, never to its
        # target.  This is because the target may be another experiment's
        # directory (possibly one that is still running), e.g. if the link was
        # created manually as an alias for it, in which case it should not be
        # modified in any way.  So "delete" removes only the link, and "rename"
        # renames only the link.  For "delete" and "rename", the experiment
        # directory that is then created in place of the link (whether broken or
        # not) is a real directory, not another link.
        _handle_symlink(path, method)
    # Symbolic links have been handled above, so path.exists() is True here
    # only for a real (non-link) directory or file.
    elif path.exists():
        _handle_real_path(path, method)


def _handle_symlink(path, method):
    """Applies the specified method to a symbolic link (broken or not) itself,
    never to its target.  Called by handle_preexisting_path(), which has
    already checked that the method is valid.

    Args:
        path (Path): Path to the symbolic link
        method (str): One of ``'delete'``, ``'rename'``, ``'quit'``
    Returns:
        None
    Raises:
        ValueError: If the path is not a symbolic link
        FileExistsError: If the method is ``'quit'``
        ValueError: If no action is specified for the method
    """
    # Make sure that this function is used only for symbolic links, as
    # handle_preexisting_path() does.
    if not path.is_symlink():
        raise ValueError(f"Not a symbolic link: {path}")
    target = os.readlink(path)
    if method == "delete":
        logger.info(
            dedent(
                f"""
                Specified directory or file is a symbolic link:
                    {path} -> {target}
                Removing the link (but not its target)."""
            )
        )
        path.unlink()
    elif method == "rename":
        suffix = datetime.now().strftime("_old_%Y%m%d_%H%M%S")
        new_path = path.parent / (path.name + suffix)
        logger.info(
            dedent(
                f"""
                Specified directory or file is a symbolic link:
                    {path} -> {target}
                Renaming the link (but not its target) to:
                    {new_path}"""
            )
        )
        path.rename(new_path)
    elif method == "quit":
        raise FileExistsError(
            dedent(
                f"""
            Specified directory or file already exists (as a symbolic link):
                {path} -> {target}"""
            )
        )
    else:
        raise ValueError(_no_action_msg(method))


def _handle_real_path(path, method):
    """Applies the specified method to an existing directory or file that is
    not a symbolic link.  Called by handle_preexisting_path(), which has
    already checked that the method is valid.

    Args:
        path (Path): Path to the directory or file
        method (str): One of ``'delete'``, ``'rename'``, ``'quit'``
    Returns:
        None
    Raises:
        ValueError: If the path is a symbolic link or doesn't exist
        FileExistsError: If the method is ``'quit'``
        ValueError: If no action is specified for the method
    """
    # Make sure that this function is used only for existing directories and
    # files that are not symbolic links, as handle_preexisting_path() does.
    # This keeps it from ever acting on a link's target.
    if path.is_symlink() or not path.exists():
        raise ValueError(
            f"Not an existing directory or file (or is a symbolic link): {path}")
    if method == "delete":
        # Note that path.is_dir() would follow a link, but no paths that
        # are links will make it to this function (handle_preexisting_path()
        # passes them to _handle_symlink() instead).  Also, shutil.rmtree(),
        # used below for a real directory, would raise OSError if it were
        # given a link, but again, that cannot happen here.
        logger.info(
            dedent(
                f"""
                Specified directory or file already exists:
                    {path}
                Deleting it."""
            )
        )
        if path.is_dir():
            shutil.rmtree(path)
        else:
            # The path is a file, so path.unlink() deletes it.
            path.unlink()
    elif method == "rename":
        now = datetime.now()
        suffix = now.strftime("_old_%Y%m%d_%H%M%S")
        new_path = path.parent / (path.name + suffix)
        logger.info(
            dedent(
                f"""
                Specified directory or file already exists:
                    {path}
                Moving (renaming) it to:
                    {new_path}"""
            )
        )
        path.rename(new_path)
    elif method == "quit":
        raise FileExistsError(
            dedent(
                f"""
            Specified directory or file already exists:
                {path}"""
            )
        )
    else:
        raise ValueError(_no_action_msg(method))


def _no_action_msg(method):
    """Returns the error message for a valid method for which no action is
    specified in _handle_symlink() or _handle_real_path() (i.e. a method that
    was added to the list of valid methods without adding the action to take
    for it)"""
    return dedent(
        f"""
        No action is specified for dealing with a pre-existing directory or file
        using method = {method}
        """
    )
