"""Shared helpers for locating a Neverwinter Nights installation."""

import os
import sys

from neveredit.util import Preferences


def default_nwn_dir_candidates(platform=None, env=None):
    """Return common NWN installation directories for *platform*."""
    plat = sys.platform if platform is None else platform
    environ = os.environ if env is None else env

    if plat == 'darwin':
        return [
            '/Applications/Neverwinter Nights Enhanced Edition',
            '/Applications/Neverwinter Nights',
            '/Applications/Neverwinter Nights.app/Contents/Resources',
            os.path.expanduser(
                '~/Library/Application Support/Steam/steamapps/common/Neverwinter Nights'
            ),
            os.path.expanduser('~/GOG Games/Neverwinter Nights'),
        ]
    if plat.startswith('win'):
        pf86 = environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
        pf = environ.get('ProgramFiles', r'C:\Program Files')
        return [
            os.path.join(pf86, 'Steam', 'steamapps', 'common', 'Neverwinter Nights'),
            os.path.join(pf, 'Steam', 'steamapps', 'common', 'Neverwinter Nights'),
            os.path.join(pf, 'Beamdog Library', '00785'),
            os.path.join(pf86, 'GOG Galaxy', 'Games', 'Neverwinter Nights Enhanced Edition'),
            r'C:\GOG Games\Neverwinter Nights Enhanced Edition',
            r'C:\NeverwinterNights\NWN',
            os.path.join(pf86, 'NeverwinterNights', 'NWN'),
        ]
    # Linux and other POSIX systems
    return [
        os.path.expanduser('~/.local/share/Steam/steamapps/common/Neverwinter Nights'),
        os.path.expanduser('~/.steam/steam/steamapps/common/Neverwinter Nights'),
        os.path.expanduser(
            '~/.var/app/com.valvesoftware.Steam/.local/share/Steam/'
            'steamapps/common/Neverwinter Nights'
        ),
        os.path.expanduser('~/GOG Games/Neverwinter Nights Enhanced Edition'),
        os.path.expanduser('~/GOG Games/Neverwinter Nights'),
        '/usr/local/games/nwn',
    ]


NWN_DIR_CANDIDATES = default_nwn_dir_candidates()

NWN_KEYFILES = (
    'chitin.key', 'patch.key', 'xp1.key', 'xp1patch.key',
    'xp2.key', 'xp2patch.key', 'nwn_base.key', 'nwn_retail.key',
)


def _find_child_ci(directory, target_lower):
    """Return the actual path of a child matching *target_lower* case-insensitively."""
    direct = os.path.join(directory, target_lower)
    if os.path.exists(direct):
        return direct
    try:
        for entry in os.listdir(directory):
            if entry.lower() == target_lower:
                return os.path.join(directory, entry)
    except OSError:
        return ''
    return ''


def find_nwn_key(path):
    """Return a key file under *path*, including Enhanced Edition's data/."""
    if not path or not os.path.isdir(path):
        return ''
    folders = [path]
    data_dir = _find_child_ci(path, 'data')
    if data_dir and os.path.isdir(data_dir):
        folders.append(data_dir)
    for folder in folders:
        for name in NWN_KEYFILES:
            candidate = _find_child_ci(folder, name)
            if candidate and os.path.isfile(candidate):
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
