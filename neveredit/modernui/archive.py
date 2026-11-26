"""Archive type helpers for the modern UI."""

import os


SUPPORTED_ARCHIVE_EXTENSIONS = {'.mod', '.erf', '.hak', '.sav'}


def is_supported_archive(path):
    """Return True when *path* looks like an ERF-family archive."""
    return os.path.splitext(str(path))[1].lower() in SUPPORTED_ARCHIVE_EXTENSIONS


def supported_extensions_label():
    return ', '.join(sorted(SUPPORTED_ARCHIVE_EXTENSIONS))
