"""Shared helpers for locating a Neverwinter Nights installation."""

import os

from neveredit.util import Preferences


NWN_DIR_CANDIDATES = [
    '/Applications/Neverwinter Nights',
    '/Applications/Neverwinter Nights.app/Contents/Resources',
    os.path.expanduser('~/Library/Application Support/Steam/steamapps/common/Neverwinter Nights'),
    os.path.expanduser('~/GOG Games/Neverwinter Nights'),
]


def find_nwn_dir(explicit=None, candidates=None):
    """Return an NWN data directory, preferring explicit and configured paths.

    A directory is considered valid when it contains ``chitin.key``. If none
    of the candidates is valid, the first explicit/configured value is
    returned so callers can report a useful error message.
    """
    paths = []
    if explicit:
        paths.append(explicit)
    if os.environ.get('NWN_DIR'):
        paths.append(os.environ['NWN_DIR'])
    try:
        configured = Preferences.getPreferences()['NWNAppDir']
        if configured:
            paths.append(configured)
    except Exception:
        pass
    paths.extend(candidates or NWN_DIR_CANDIDATES)

    for path in paths:
        if path and os.path.isfile(os.path.join(path, 'chitin.key')):
            return path
    return paths[0] if paths else ''
