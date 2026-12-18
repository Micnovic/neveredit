"""wx-free ERF import and export helpers for ResourceLibrary / EditWorkspace."""

from dataclasses import dataclass, field
import os
import tempfile
from typing import List

from neveredit.file.ERFFile import ERFFile
from neveredit.game.ResourceManager import ResourceManager


@dataclass
class ImportResult:
    """Summary of resources imported from an external ERF archive."""

    added: List[str] = field(default_factory=list)
    overwritten: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


def import_erf_into_workspace(erf_path, library, overwrite=False, source=None):
    """Import resources from *erf_path* into *library*'s open module workspace.

    ``module.ifo`` is always skipped so importing a ``.mod`` or ``.erf`` never
    clobbers the active module header.
    """
    if library is None or library.erf is None:
        raise IOError('No archive is currently open')

    incoming = ERFFile()
    incoming.fromFile(os.path.abspath(os.fspath(erf_path)))
    result = ImportResult()
    ifo_key = ResourceManager.keyFromName('module.ifo')

    existing_module_keys = {
        entry.key for entry in library.list_entries(source='module')
    }
    try:
        for key, erf_key in incoming.entriesByNameAndType.items():
            if key == ifo_key:
                result.skipped.append('module.ifo')
                continue
            resref = key[0].strip('\0') or erf_key.getPrintableName()
            ext = ResourceManager.extensionFromResType(key[1])
            name = '{}.{}'.format(resref, ext if isinstance(ext, str) else 'UNK')
            if key in existing_module_keys and not overwrite:
                result.skipped.append(name)
                continue
            raw = incoming.getRawEntryContents(erf_key)
            library.workspace.add_resource(key, raw, source=source)
            if key in existing_module_keys:
                result.overwritten.append(name)
            else:
                result.added.append(name)
    finally:
        incoming.close()

    if result.added or result.overwritten:
        library._rebuild_entries()
    return result


def export_entries_to_erf(target_path, library, entries, description=''):
    """Write *entries* (using live workspace bytes) into a new ``.erf`` archive."""
    if library is None:
        raise IOError('No library available')
    dest = os.path.abspath(os.fspath(target_path))
    dest_dir = os.path.dirname(dest) or '.'
    os.makedirs(dest_dir, exist_ok=True)

    erf = ERFFile('ERF')
    if description:
        erf.localizedStrings[0] = str(description)

    count = 0
    for entry in entries or ():
        raw = library.read_bytes(entry)
        erf.addRawResourceByName(entry.name, raw)
        count += 1

    fd, tmp_path = tempfile.mkstemp(prefix='.neveredit_export_', suffix='.erf', dir=dest_dir)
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
