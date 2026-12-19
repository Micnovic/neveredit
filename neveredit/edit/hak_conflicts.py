"""wx-free HAK / 2DA / Custom TLK conflict checker."""

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from neveredit.file.ERFFile import ERFFile


@dataclass(frozen=True)
class ResourceCollision:
    resref: str
    ext: str
    sources: Tuple[str, ...]
    winner: str


@dataclass(frozen=True)
class TwoDARowCollision:
    table_name: str
    row_index: int
    source_a: str
    source_b: str
    columns: Tuple[str, ...]


@dataclass
class HakConflictReport:
    resource_collisions: List[ResourceCollision] = field(default_factory=list)
    twoda_collisions: List[TwoDARowCollision] = field(default_factory=list)
    tlk_warnings: List[str] = field(default_factory=list)


def _parse_2da_rows(raw_bytes: bytes) -> Dict[int, Dict[str, str]]:
    text = raw_bytes.decode('latin1', errors='replace')
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3 or not lines[0].upper().startswith('2DA'):
        return {}
    cols = lines[1].split()
    out: Dict[int, Dict[str, str]] = {}
    for ln in lines[2:]:
        parts = ln.split()
        if len(parts) < 2:
            continue
        try:
            ridx = int(parts[0])
        except ValueError:
            continue
        row = {}
        for i, cname in enumerate(cols):
            val = parts[i + 1] if i + 1 < len(parts) else '****'
            if val != '****':
                row[cname] = val
        if row:
            out[ridx] = row
    return out


def analyze_hak_conflicts(hak_archives: List[Tuple[str, ERFFile]], module_entries=None, custom_tlk_count=None) -> HakConflictReport:
    """Analyze resource & 2DA row collisions across ordered ``[(name, ERFFile), ...]``."""
    report = HakConflictReport()
    seen: Dict[Tuple[str, str], List[str]] = {}
    twoda_by_name: Dict[str, List[Tuple[str, Dict[int, Dict[str, str]]]]] = {}

    if module_entries:
        for resref, ext in module_entries:
            key = (str(resref).lower(), str(ext).upper())
            seen.setdefault(key, []).append('module')

    for hak_name, erf in hak_archives:
        if erf is None:
            continue
        entries_map = getattr(erf, 'entriesByNameAndType', None) or {}
        for (resref, res_type), entry in entries_map.items():
            ext = ''
            try:
                from neveredit.game.ResourceManager import ResourceManager
                ext = str(ResourceManager.extensionFromResType(res_type) or '').upper()
            except Exception:
                pass
            key = (str(resref).rstrip('\x00').lower(), ext)
            seen.setdefault(key, []).append(hak_name)
            if ext == '2DA':
                try:
                    import io
                    raw = None
                    if hasattr(erf, 'getRawEntryContents'):
                        try:
                            raw = erf.getRawEntryContents(entry)
                        except Exception:
                            raw = None
                    if raw is None and hasattr(entry, 'contents') and entry.contents is not None:
                        c = entry.contents
                        if isinstance(c, (bytes, bytearray)):
                            raw = bytes(c)
                        elif hasattr(c, 'content'):
                            raw = c.content
                        elif hasattr(c, 'rawData'):
                            raw = c.rawData
                    if isinstance(raw, (bytes, bytearray)):
                        rows = _parse_2da_rows(bytes(raw))
                        twoda_by_name.setdefault(key[0], []).append((hak_name, rows))
                except Exception:
                    pass

    for (resref, ext), srcs in sorted(seen.items()):
        if len(srcs) > 1:
            report.resource_collisions.append(ResourceCollision(
                resref=resref, ext=ext, sources=tuple(srcs), winner=srcs[0],
            ))

    for table_name, tables in sorted(twoda_by_name.items()):
        if len(tables) < 2:
            continue
        for i in range(len(tables)):
            src_a, rows_a = tables[i]
            for j in range(i + 1, len(tables)):
                src_b, rows_b = tables[j]
                shared = sorted(set(rows_a.keys()) & set(rows_b.keys()))
                for ridx in shared:
                    ra, rb = rows_a[ridx], rows_b[ridx]
                    diff_cols = tuple(
                        c for c in sorted(set(ra.keys()) | set(rb.keys()))
                        if ra.get(c) != rb.get(c)
                    )
                    if diff_cols:
                        report.twoda_collisions.append(TwoDARowCollision(
                            table_name=table_name,
                            row_index=ridx,
                            source_a=src_a,
                            source_b=src_b,
                            columns=diff_cols,
                        ))

    if custom_tlk_count is not None and custom_tlk_count == 0:
        report.tlk_warnings.append('Custom TLK is configured but contains 0 entries.')
    return report
