"""Shared helpers for locating a Neverwinter Nights installation."""

import os

from neveredit.util import Preferences


NWN_DIR_CANDIDATES = [
    '/Applications/Neverwinter Nights Enhanced Edition',
    '/Applications/Neverwinter Nights',
    '/Applications/Neverwinter Nights.app/Contents/Resources',
    os.path.expanduser('~/Library/Application Support/Steam/steamapps/common/Neverwinter Nights'),
    os.path.expanduser('~/GOG Games/Neverwinter Nights'),
]

NWN_KEYFILES = (
    'chitin.key', 'patch.key', 'xp1.key', 'xp1patch.key',
    'xp2.key', 'xp2patch.key', 'nwn_base.key', 'nwn_retail.key',
)


def find_nwn_key(path):
    """Return a key file under *path*, including Enhanced Edition's data/."""
    if not path:
        return ''
    for folder in (path, os.path.join(path, 'data')):
        for name in NWN_KEYFILES:
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate):
                return candidate
    return ''


def find_nwn_dir(explicit=None, candidates=None):
    """Return an NWN data directory, preferring explicit and configured paths.

    A directory is considered valid when it contains a key file (classic
    ``chitin.key`` or Enhanced Edition's ``nwn_base.key`` in ``data/``). If none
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
        if find_nwn_key(path):
            return path
    return paths[0] if paths else ''


def configured_nwn_dir():
    """Return the configured NWN path when its key files are present.

    An absent or unusable path yields an empty string so callers can fall back
    to a colour-only map instead of attaching a broken installation.
    """
    try:
        configured = Preferences.getPreferences()['NWNAppDir']
    except Exception:
        configured = None
    return configured if find_nwn_key(configured) else ''
