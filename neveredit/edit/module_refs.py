"""wx-free reference finder and orphan resource detector for NWN modules."""

from dataclasses import dataclass
from typing import List, Set


@dataclass(frozen=True)
class ResourceReference:
    source_name: str
    source_ext: str
    field_path: str
    value: str


def _walk_gff_strings(struct, prefix, out):
    if struct is None or not hasattr(struct, 'entries'):
        return
    for name, entry in struct.entries.items():
        if not isinstance(entry, tuple) or not entry:
            continue
        val = entry[0]
        path = '{}.{}'.format(prefix, name) if prefix else name
        if isinstance(val, str):
            if val:
                out.append((path, val))
        elif isinstance(val, list):
            for idx, item in enumerate(val):
                _walk_gff_strings(item, '{}[{}]'.format(path, idx), out)
        elif hasattr(val, 'entries'):
            _walk_gff_strings(val, path, out)


def find_references(resources, target_name):
    """Return all GFF/NSS references to *target_name* (case-insensitive) in the module."""
    if resources is None or not target_name:
        return []
    needle = str(target_name).strip().casefold()
    if not needle:
        return []
    results: List[ResourceReference] = []
    for entry in resources.entries:
        if getattr(entry, 'source', None) != 'module':
            continue
        ext = (entry.ext or '').upper()
        if ext == 'NSS':
            try:
                text = resources.read_bytes(entry).decode('latin-1', errors='replace')
                for lineno, line in enumerate(text.splitlines(), 1):
                    if needle in line.casefold():
                        results.append(ResourceReference(
                            entry.name, ext, 'line {}'.format(lineno), line.strip(),
                        ))
            except Exception:
                pass
        elif entry.kind.family.value == 'GFF':
            try:
                gff = resources.parse_entry(entry)
                root = gff.getRoot() if gff is not None else None
                pairs = []
                _walk_gff_strings(root, '', pairs)
                for fpath, val in pairs:
                    if val.strip().casefold() == needle:
                        results.append(ResourceReference(entry.name, ext, fpath, val))
            except Exception:
                pass
    return results


def find_orphan_resources(resources):
    """Return module resource entries (scripts/blueprints) not referenced anywhere in the module."""
    if resources is None:
        return []
    module_entries = [e for e in resources.entries if getattr(e, 'source', None) == 'module']
    referenced: Set[str] = set()
    for entry in module_entries:
        if entry.kind.family.value == 'GFF':
            try:
                gff = resources.parse_entry(entry)
                root = gff.getRoot() if gff is not None else None
                pairs = []
                _walk_gff_strings(root, '', pairs)
                for _fpath, val in pairs:
                    s = val.strip().casefold()
                    if s:
                        referenced.add(s)
            except Exception:
                pass

    check_exts = {'NSS', 'UTC', 'UTI', 'UTP', 'UTD', 'UTW', 'UTT', 'UTE', 'UTM', 'UTS', 'DLG'}
    orphans = []
    for entry in module_entries:
        if (entry.ext or '').upper() in check_exts:
            if (entry.resref or '').casefold() not in referenced:
                orphans.append(entry)
    return orphans
