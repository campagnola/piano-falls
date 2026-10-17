"""Canonical path form shared by every component that stores or compares file paths."""
import os
import pathlib


def normalize_path(path):
    """
    Return the canonical form of a path: user-expanded and absolute.

    Symlinks are deliberately not resolved, so that a symlinked search path keeps
    the name the user gave it. Paths stored in song metadata, listed by FileManager,
    and shown in the file tree all use this form, so they compare equal.

    Parameters
    ----------
    path : str or pathlib.Path

    Returns
    -------
    pathlib.Path
    """
    return pathlib.Path(os.path.abspath(os.path.expanduser(str(path))))
