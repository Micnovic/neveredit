"""NWScript preprocessor (#include) and tokenizer."""

from dataclasses import dataclass
import os
import re
from typing import List, Optional, Tuple


class NWSCompileError(Exception):
    """Structured compile error with filename and 1-based line number."""

    def __init__(self, filename: str, line: int, message: str):
        super().__init__('{}({}): {}'.format(filename, line, message))
        self.filename = filename
        self.line = int(line or 1)
        self.message = str(message)


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    filename: str
    file_idx: int
    line: int


KEYWORDS = frozenset((
    'void', 'int', 'float', 'string', 'object', 'vector',
    'effect', 'event', 'location', 'talent', 'itemproperty',
    'action', 'json', 'sqlquery', 'cassowary',
    'struct', 'const',
    'if', 'else', 'while', 'do', 'for',
    'switch', 'case', 'default', 'break', 'continue', 'return',
))

TYPE_KEYWORDS = frozenset((
    'void', 'int', 'float', 'string', 'object', 'vector',
    'effect', 'event', 'location', 'talent', 'itemproperty',
    'action', 'json', 'sqlquery', 'cassowary',
))

_INCLUDE_RE = re.compile(r'^\s*#include\s+"([^"]+)"')

_TOKEN_RE = re.compile(
    r'[ \t\r\n]*'
    r'(?:'
    r'(?P<COMMENT>//[^\r\n]*|/\*.*?\*/)|'
    r'(?P<STRING>"(?:\\.|[^"\\])*")|'
    r'(?P<HEX>0[xX][0-9a-fA-F]+)|'
    r'(?P<FLOAT>(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?[fF]?|\d+[eE][+-]?\d+[fF]?)|'
    r'(?P<INT>\d+)|'
    r'(?P<IDENT>[A-Za-z_]\w*)|'
    r'(?P<OP>>>>|<<|>>|==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|&=|\|=|\^=|\+\+|--|[(){}\[\];,.?:=+\-*/%&|^!~<>])'
    r')',
    re.DOTALL,
)


def _unescape_string(raw: str) -> str:
    inner = raw[1:-1]
    out = []
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == '\\' and i + 1 < n:
            nxt = inner[i + 1]
            mapping = {'n': '\n', 'r': '\r', 't': '\t', '"': '"', '\\': '\\'}
            out.append(mapping.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _resolve_include_source(inc_name: str, library=None, include_dirs=None) -> Optional[str]:
    clean = str(inc_name or '').strip()
    if not clean:
        return None
    resref = clean.rsplit('.', 1)[0].lower()
    fname = clean if clean.lower().endswith('.nss') else resref + '.nss'

    if library is not None:
        ent = library.find_entry(resref, 'NSS')
        if ent is not None:
            try:
                return library.read_bytes(ent).decode('latin1', errors='replace')
            except Exception:
                pass

    for d in (include_dirs or ()):
        if not d or not os.path.isdir(d):
            continue
        for cand in (os.path.join(d, fname), os.path.join(d, resref + '.nss')):
            if os.path.isfile(cand):
                with open(cand, 'r', encoding='latin1', errors='replace') as fh:
                    return fh.read()
    return None


def _tokenize_single(source_text: str, filename: str, file_idx: int) -> List[Token]:
    tokens: List[Token] = []
    line = 1
    pos = 0
    length = len(source_text)
    while pos < length:
        if not source_text[pos:].strip():
            break
        m = _TOKEN_RE.match(source_text, pos)
        if not m or m.end() == pos:
            bad = source_text[pos]
            raise NWSCompileError(filename, line, 'Unexpected character {!r}'.format(bad))
        chunk = source_text[pos:m.end()]
        # Line of the token itself is after leading whitespace
        ws_len = len(chunk) - len(chunk.lstrip(' \t\r\n'))
        tok_line = line + chunk[:ws_len].count('\n')
        line += chunk.count('\n')
        pos = m.end()
        kind = m.lastgroup
        if kind is None or kind == 'COMMENT':
            continue
        val = m.group(kind)
        if kind == 'STRING':
            val = _unescape_string(val)
        elif kind == 'IDENT' and val in KEYWORDS:
            kind = 'KW'
        tokens.append(Token(kind, val, filename, file_idx, tok_line))
    return tokens


def preprocess_and_tokenize(
    source_text: str,
    filename: str,
    library=None,
    include_dirs=None,
) -> Tuple[List[Token], List[str]]:
    """Expand ``#include`` directives recursively and return ``(tokens, file_table)``."""
    file_table: List[str] = []
    seen_includes = set()

    def _process(text: str, fname: str) -> List[Token]:
        file_idx = len(file_table)
        file_table.append(fname)
        out: List[Token] = []
        buf_lines: List[str] = []
        buf_start_line = 1

        def _flush():
            if not buf_lines:
                return
            chunk = '\n'.join(buf_lines)
            toks = _tokenize_single(chunk, fname, file_idx)
            if buf_start_line > 1:
                delta = buf_start_line - 1
                toks = [
                    Token(t.kind, t.value, t.filename, t.file_idx, t.line + delta)
                    for t in toks
                ]
            out.extend(toks)
            buf_lines.clear()

        in_block_comment = False
        for lineno, raw_line in enumerate(str(text or '').splitlines(), start=1):
            stripped = raw_line.strip()
            if not in_block_comment and stripped.startswith('/*') and '*/' not in stripped:
                in_block_comment = True
            elif in_block_comment and '*/' in stripped:
                in_block_comment = False
            elif not in_block_comment and stripped.startswith('#'):
                m = _INCLUDE_RE.match(raw_line)
                if m:
                    _flush()
                    inc_name = m.group(1).strip()
                    inc_key = inc_name.rsplit('.', 1)[0].lower()
                    if inc_key not in seen_includes:
                        seen_includes.add(inc_key)
                        inc_src = _resolve_include_source(inc_name, library=library, include_dirs=include_dirs)
                        if inc_src is None:
                            raise NWSCompileError(
                                fname, lineno,
                                'Could not find include file "{}"'.format(inc_name),
                            )
                        out.extend(_process(inc_src, inc_key + '.nss'))
                    buf_start_line = lineno + 1
                    continue
                if stripped.startswith('#pragma'):
                    _flush()
                    buf_start_line = lineno + 1
                    continue
            if not buf_lines:
                buf_start_line = lineno
            buf_lines.append(raw_line)
        _flush()
        return out

    tokens = _process(source_text, filename)
    tokens.append(Token('EOF', '', filename, 0, max(1, len(str(source_text or '').splitlines()))))
    return tokens, file_table
