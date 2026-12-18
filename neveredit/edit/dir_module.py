"""wx-free Unpacked Directory (Git Mode) export and packing for NWN modules."""

import os
import tempfile

from neveredit.file.ERFFile import ERFFile
from neveredit.game.ResourceManager import ResourceManager


def export_module_to_directory(library, target_dir):
    """Export all module resources (including live unsaved edits) to *target_dir*."""
    if library is None or library.erf is None:
        raise IOError('No module archive is currently open')
    dest = os.path.abspath(os.fspath(target_dir))
    os.makedirs(dest, exist_ok=True)
    count = 0
    for entry in library.list_entries(source='module'):
        raw = library.read_bytes(entry)
        out_path = os.path.join(dest, entry.name.lower())
        with open(out_path, 'wb') as f:
            f.write(raw)
        count += 1
    return count


def pack_directory_to_module(source_dir, target_mod_path):
    """Pack a folder of NWN resource files into a valid ``.mod`` ERF archive."""
    src = os.path.abspath(os.fspath(source_dir))
    if not os.path.isdir(src):
        raise IOError('Source folder does not exist: ' + src)
    dest = os.path.abspath(os.fspath(target_mod_path))
    dest_dir = os.path.dirname(dest) or '.'
    os.makedirs(dest_dir, exist_ok=True)

    erf = ERFFile('MOD')
    count = 0
    for name in sorted(os.listdir(src)):
        full = os.path.join(src, name)
        if not os.path.isfile(full) or '.' not in name or name.startswith('.'):
            continue
        stem, ext = os.path.splitext(name)
        ext_upper = ext.lstrip('.').upper()
        if not stem or len(stem) > 16:
            continue
        if ResourceManager.resTypeFromExtension(ext_upper) is None:
            continue
        with open(full, 'rb') as f:
            raw = f.read()
        erf.addRawResourceByName('{}.{}'.format(stem.lower(), ext_upper), raw)
        count += 1

    fd, tmp_path = tempfile.mkstemp(prefix='.neveredit_pack_', suffix='.mod', dir=dest_dir)
    os.close(fd)
    try:
        erf.toFile(tmp_path)
        os.replace(tmp_path, dest)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
    return count
