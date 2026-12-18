"""wx-free parser and search index for nwscript.nss functions and constants."""

from dataclasses import dataclass
import re
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ScriptSymbol:
    """One indexed NWScript function or constant."""

    name: str
    kind: str  # 'function' or 'constant'
    signature: str
    return_type: str
    doc: str
    source: str = 'nwscript.nss'


_TYPES = (
    r'void|int|float|string|object|location|effect|event|talent|'
    r'itemproperty|action|vector|json|sqlquery|cassowary|struct\s+\w+'
)
_FUNC_RE = re.compile(
    r'^\s*(?P<ret>' + _TYPES + r')\s+(?P<name>[A-Za-z_]\w*)\s*\((?P<params>[^)]*)\)\s*;?\s*$',
)
_CONST_RE = re.compile(
    r'^\s*(?:const\s+)?(?P<ret>int|float|string|object)\s+'
    r'(?P<name>[A-Za-z_]\w*)\s*=\s*(?P<val>.+?)\s*;\s*$',
)


def parse_nwscript_source(text, source='nwscript.nss'):
    """Extract function and constant declarations with preceding ``//`` docs."""
    symbols = []
    comment_lines = []
    seen = set()

    for raw_line in str(text or '').splitlines():
        stripped = raw_line.strip()
        if not stripped:
            comment_lines = []
            continue
        if stripped.startswith('//'):
            comment_lines.append(stripped[2:].strip())
            continue
        if stripped.startswith('#'):
            comment_lines = []
            continue

        # Strip trailing inline comment
        code_part = stripped.split('//', 1)[0].strip()
        if not code_part:
            continue

        m_func = _FUNC_RE.match(code_part)
        if m_func:
            name = m_func.group('name')
            if name not in seen:
                seen.add(name)
                ret = m_func.group('ret').strip()
                params = ' '.join(m_func.group('params').split())
                sig = '{} {}({})'.format(ret, name, params)
                symbols.append(ScriptSymbol(
                    name=name,
                    kind='function',
                    signature=sig,
                    return_type=ret,
                    doc='\n'.join(comment_lines).strip(),
                    source=source,
                ))
            comment_lines = []
            continue

        m_const = _CONST_RE.match(code_part)
        if m_const:
            name = m_const.group('name')
            if name not in seen:
                seen.add(name)
                ret = m_const.group('ret').strip()
                val = m_const.group('val').strip()
                sig = '{} {} = {}'.format(ret, name, val)
                symbols.append(ScriptSymbol(
                    name=name,
                    kind='constant',
                    signature=sig,
                    return_type=ret,
                    doc='\n'.join(comment_lines).strip(),
                    source=source,
                ))
            comment_lines = []
            continue

        comment_lines = []

    return symbols


class NWScriptIndex:
    """In-memory index of NWScript functions and constants for autocomplete & reference."""

    def __init__(self, symbols=None):
        self._symbols: List[ScriptSymbol] = []
        self._by_name: Dict[str, ScriptSymbol] = {}
        if symbols:
            self.add_symbols(symbols)

    def add_symbols(self, symbols):
        for sym in symbols:
            if sym.name not in self._by_name:
                self._by_name[sym.name] = sym
                self._symbols.append(sym)
        self._symbols.sort(key=lambda s: s.name.lower())

    @property
    def symbols(self):
        return list(self._symbols)

    def lookup(self, name) -> Optional[ScriptSymbol]:
        return self._by_name.get(str(name or ''))

    def search(self, query='', kind=None) -> List[ScriptSymbol]:
        terms = str(query or '').lower().split()
        wanted_kind = str(kind).lower() if kind else None
        out = []
        for sym in self._symbols:
            if wanted_kind and sym.kind != wanted_kind:
                continue
            if terms:
                haystack = '{} {} {}'.format(sym.name, sym.signature, sym.doc).lower()
                if not all(t in haystack for t in terms):
                    continue
            out.append(sym)
        return out

    def completions(self, prefix, limit=50) -> List[str]:
        low = str(prefix or '').lower()
        if not low:
            return []
        matches = [sym.name for sym in self._symbols if sym.name.lower().startswith(low)]
        return matches[:limit]

    @classmethod
    def from_library(cls, library):
        """Build an index from ``nwscript.nss`` (if available) and module ``.nss`` files."""
        index = cls()
        if library is None:
            return index

        nwscript_entry = library.find_entry('nwscript', 'NSS')
        if nwscript_entry is not None:
            try:
                raw = library.read_bytes(nwscript_entry)
                text = raw.decode('latin1', errors='replace')
                index.add_symbols(parse_nwscript_source(text, source='nwscript.nss'))
            except Exception:
                pass

        for entry in library.list_entries(extension='NSS', source='module'):
            if entry.resref.casefold() == 'nwscript':
                continue
            try:
                raw = library.read_bytes(entry)
                text = raw.decode('latin1', errors='replace')
                index.add_symbols(parse_nwscript_source(text, source=entry.name))
            except Exception:
                pass

        return index
