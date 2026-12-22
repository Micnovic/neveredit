"""wx-free cached 2DA lookup helper resolving row IDs to human-readable names."""

import threading
from typing import Dict, List, Optional, Tuple

from neveredit.file.TwoDAFile import TwoDAFile


class TwoDAResolver:
    """Resolve NWN 2DA table row indices to readable labels using StrRefResolver."""

    def __init__(self, resources=None, strrefs=None):
        self.resources = resources
        self.strrefs = strrefs or getattr(resources, 'strrefs', None)
        self._lock = threading.RLock()
        self._cache: Dict[str, Optional[TwoDAFile]] = {}
        self._options_cache: Dict[Tuple[str, str, str], List[Tuple[int, str]]] = {}

    def clear(self):
        """Forget cached 2DA tables and option lists."""
        with self._lock:
            self._cache.clear()
            self._options_cache.clear()

    def get_table(self, name) -> Optional[TwoDAFile]:
        key = str(name or '').strip().lower()
        if not key or self.resources is None:
            return None
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        parsed = self.resources.get_parsed_resource(key, '2DA')
        table = parsed if isinstance(parsed, TwoDAFile) else None
        with self._lock:
            self._cache[key] = table
        return table

    def _resolve_strref_or_text(self, raw_val):
        text = str(raw_val or '').strip()
        if not text or text == '****':
            return ''
        if text.isdigit():
            if self.strrefs is not None:
                resolved = self.strrefs.lookup(int(text))
                if resolved:
                    return resolved
            return ''
        return text

    def options(self, table_name, name_col='Name', label_col='Label') -> List[Tuple[int, str]]:
        """Return ``[(row_id, 'row_id: DisplayName'), ...]`` for *table_name*."""
        cache_key = (str(table_name).lower(), str(name_col), str(label_col))
        with self._lock:
            if cache_key in self._options_cache:
                return list(self._options_cache[cache_key])

        table = self.get_table(table_name)
        if table is None:
            return []

        labels = list(getattr(table, 'columnLabels', []) or [])
        lower_map = {col.lower(): idx for idx, col in enumerate(labels)}
        name_idx = lower_map.get(str(name_col).lower())
        label_idx = lower_map.get(str(label_col).lower())

        out: List[Tuple[int, str]] = []
        for row_idx, row in enumerate(getattr(table, 'rows', []) or []):
            display = ''
            if name_idx is not None and name_idx < len(row):
                display = self._resolve_strref_or_text(row[name_idx])
            if not display and label_idx is not None and label_idx < len(row):
                val = str(row[label_idx] or '').strip()
                if val and val != '****':
                    display = val
            if display:
                out.append((row_idx, '{}: {}'.format(row_idx, display)))
        with self._lock:
            self._options_cache[cache_key] = out
        return list(out)

    def label_for(self, table_name, row_id, name_col='Name', label_col='Label') -> str:
        rid = int(row_id)
        for idx, disp in self.options(table_name, name_col=name_col, label_col=label_col):
            if idx == rid:
                return disp
        return str(rid)

    def choices(self, table_name, cols=('Name', 'Label')) -> List[str]:
        """Return display strings ``['row_id: DisplayName', ...]`` for *table_name*."""
        col_list = list(cols) if isinstance(cols, (list, tuple)) else [str(cols)]
        name_col = col_list[0] if len(col_list) >= 1 else 'Name'
        label_col = col_list[1] if len(col_list) >= 2 else name_col
        return [disp for _idx, disp in self.options(table_name, name_col=name_col, label_col=label_col)]

    def cell(self, table_name, row_id, col_name) -> str:
        table = self.get_table(table_name)
        if table is None:
            return ''
        labels = list(getattr(table, 'columnLabels', []) or [])
        lower_map = {col.lower(): idx for idx, col in enumerate(labels)}
        cidx = lower_map.get(str(col_name).lower())
        rows = getattr(table, 'rows', []) or []
        if cidx is None or not (0 <= int(row_id) < len(rows)):
            return ''
        row = rows[int(row_id)]
        if cidx >= len(row):
            return ''
        val = str(row[cidx] or '').strip()
        return '' if val == '****' else val
