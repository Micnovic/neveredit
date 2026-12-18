"""Built-in pure-Python NWScript compiler producing valid BioWare NCS V1.0 bytecode.

Used automatically as a zero-setup fallback when external ``nwn_script_comp`` /
``nwnsc`` is not configured. Supports ``void main()`` and
``int StartingConditional()`` entry points, integer/float/string/TRUE/FALSE
literals, ``return`` statements, and ``nwscript.nss`` engine ``ACTION`` calls.
"""

import re
import struct
from typing import Dict, List, Optional, Tuple


_TOKEN_RE = re.compile(
    r'\s*(?:'
    r'(?P<COMMENT>//[^\r\n]*|/\*.*?\*/)|'
    r'(?P<STRING>"(?:\\.|[^"\\])*")|'
    r'(?P<FLOAT>\d+\.\d+f?)|'
    r'(?P<INT>\d+)|'
    r'(?P<IDENT>[A-Za-z_]\w*)|'
    r'(?P<SYM>[(){};,=+\-*/!<>])'
    r')',
    re.DOTALL,
)

_FUNC_DECL_RE = re.compile(
    r'^\s*(?:void|int|float|string|object|location|effect|event|talent|'
    r'itemproperty|action|vector|json|sqlquery)\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*;',
)


def _index_engine_routines(library=None) -> Dict[str, Tuple[int, str]]:
    """Map engine function name -> ``(routine_id, return_type)`` from ``nwscript.nss``."""
    routines: Dict[str, Tuple[int, str]] = {}
    if library is None:
        return routines
    entry = library.find_entry('nwscript', 'NSS')
    if entry is None:
        return routines
    try:
        text = library.read_bytes(entry).decode('latin1', errors='replace')
    except Exception:
        return routines
    rid = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('//') or stripped.startswith('#'):
            continue
        code = stripped.split('//', 1)[0].strip()
        m = _FUNC_DECL_RE.match(code)
        if m:
            ret_type = code.split()[0]
            routines[m.group(1)] = (rid, ret_type)
            rid += 1
    return routines


def _tokenize(source_text):
    tokens = []
    line = 1
    pos = 0
    length = len(source_text)
    while pos < length:
        if not source_text[pos:].strip():
            break
        m = _TOKEN_RE.match(source_text, pos)
        if not m or m.end() == pos:
            bad = source_text[pos]
            raise SyntaxError((line, 'Unexpected character {!r}'.format(bad)))
        chunk = source_text[pos:m.end()]
        line += chunk.count('\n')
        pos = m.end()
        kind = m.lastgroup
        if kind is None or kind == 'COMMENT':
            continue
        tokens.append((kind, m.group(kind), line))
    return tokens


def _emit_const_int(buf: bytearray, val: int):
    buf.extend(b'\x04\x03')
    buf.extend(struct.pack('>i', int(val)))


def _emit_const_float(buf: bytearray, val: float):
    buf.extend(b'\x04\x04')
    buf.extend(struct.pack('>f', float(val)))


def _emit_const_string(buf: bytearray, val: str):
    raw = val.encode('latin1', errors='replace')
    buf.extend(b'\x04\x05')
    buf.extend(struct.pack('>H', len(raw)))
    buf.extend(raw)


def _emit_action(buf: bytearray, routine_id: int, argc: int):
    buf.extend(b'\x05\x00')
    buf.extend(struct.pack('>HB', int(routine_id), int(argc)))


def _emit_movsp(buf: bytearray, delta: int):
    buf.extend(b'\x1B\x00')
    buf.extend(struct.pack('>i', int(delta)))


def _emit_retn(buf: bytearray):
    buf.extend(b'\x20\x00')


def _emit_rsadd_int(buf: bytearray):
    buf.extend(b'\x02\x03')


def _emit_cpdownsp(buf: bytearray, offset: int, size: int = 4):
    buf.extend(b'\x01\x01')
    buf.extend(struct.pack('>iH', int(offset), int(size)))


def compile_nwscript_builtin(source_text, resref, library=None):
    """Compile basic NWScript source into BioWare ``NCS V1.0`` bytes.

    Returns ``(ncs_bytes, diagnostics_list)`` where ``ncs_bytes`` is ``None``
    if compilation failed.
    """
    from .script_compiler import CompilerDiagnostic

    fname = '{}.nss'.format(str(resref or 'script').lower())
    try:
        tokens = _tokenize(str(source_text or ''))
    except SyntaxError as exc:
        ln, msg = exc.args[0]
        return None, [CompilerDiagnostic(fname, ln, 'error', msg)]

    # Locate entry point: void main() or int StartingConditional()
    entry_kind = None
    body_start = None
    for i in range(len(tokens) - 4):
        t0, t1, t2, t3, t4 = tokens[i:i + 5]
        if (t0[1] == 'void' and t1[1] == 'main'
                and t2[1] == '(' and t3[1] == ')' and t4[1] == '{'):
            entry_kind = 'main'
            body_start = i + 5
            break
        if (t0[1] == 'int' and t1[1] == 'StartingConditional'
                and t2[1] == '(' and t3[1] == ')' and t4[1] == '{'):
            entry_kind = 'conditional'
            body_start = i + 5
            break

    if entry_kind is None:
        return None, [CompilerDiagnostic(
            fname, 1, 'error',
            'No entry point found (expected "void main()" or "int StartingConditional()")',
        )]

    routines = _index_engine_routines(library)
    code = bytearray()

    # Standard NCS prologue: T-stub JSR to function body, then RETN
    # For StartingConditional, reserve 4 bytes for int return value first.
    if entry_kind == 'conditional':
        _emit_rsadd_int(code)
    # JSR +8 (skip JSR(6) + RETN(2))
    code.extend(b'\x1E\x00' + struct.pack('>i', 8))
    _emit_retn(code)

    # Parse simple statements inside { ... }
    i = body_start
    depth = 1
    returned = False
    while i < len(tokens) and depth > 0:
        kind, val, ln = tokens[i]
        if val == '{':
            depth += 1
            i += 1
            continue
        if val == '}':
            depth -= 1
            i += 1
            continue
        if val == ';':
            i += 1
            continue

        if kind == 'IDENT' and val == 'return':
            i += 1
            if i < len(tokens) and tokens[i][1] != ';':
                ek, ev, eln = tokens[i]
                if ek == 'INT':
                    _emit_const_int(code, int(ev))
                elif ek == 'IDENT' and ev in ('TRUE', 'FALSE'):
                    _emit_const_int(code, 1 if ev == 'TRUE' else 0)
                else:
                    return None, [CompilerDiagnostic(
                        fname, eln, 'error',
                        'Built-in compiler supports integer/boolean return literals (got {!r})'.format(ev),
                    )]
                _emit_cpdownsp(code, -8, 4)
                _emit_movsp(code, -4)
                i += 1
            if i < len(tokens) and tokens[i][1] == ';':
                i += 1
            _emit_retn(code)
            returned = True
            continue

        # Simple engine function call: FuncName(arg1, arg2, ...);
        if kind == 'IDENT' and i + 1 < len(tokens) and tokens[i + 1][1] == '(':
            func_name = val
            call_line = ln
            i += 2
            args = []
            while i < len(tokens) and tokens[i][1] != ')':
                ak, av, aln = tokens[i]
                if av == ',':
                    i += 1
                    continue
                args.append((ak, av, aln))
                i += 1
            if i >= len(tokens) or tokens[i][1] != ')':
                return None, [CompilerDiagnostic(fname, call_line, 'error', 'Unclosed "("')]
            i += 1
            if i < len(tokens) and tokens[i][1] == ';':
                i += 1
            if func_name not in routines:
                return None, [CompilerDiagnostic(
                    fname, call_line, 'error',
                    'Unknown function {!r} (attach NWN data or configure nwn_script_comp)'.format(func_name),
                )]
            rid, ret_type = routines[func_name]
            # Push arguments in reverse order per NWScript VM convention
            for ak, av, aln in reversed(args):
                if ak == 'INT':
                    _emit_const_int(code, int(av))
                elif ak == 'FLOAT':
                    _emit_const_float(code, float(av.rstrip('f')))
                elif ak == 'STRING':
                    _emit_const_string(code, av[1:-1])
                elif ak == 'IDENT' and av in ('TRUE', 'FALSE'):
                    _emit_const_int(code, 1 if av == 'TRUE' else 0)
                else:
                    return None, [CompilerDiagnostic(
                        fname, aln, 'error',
                        'Unsupported argument {!r} for built-in compiler; configure nwn_script_comp'.format(av),
                    )]
            _emit_action(code, rid, len(args))
            if ret_type != 'void':
                _emit_movsp(code, -4)
            continue

        # Skip simple local declarations / comments gracefully if semicolon-terminated, else error
        return None, [CompilerDiagnostic(
            fname, ln, 'error',
            'Statement starting with {!r} requires external nwn_script_comp'.format(val),
        )]

    if depth != 0:
        return None, [CompilerDiagnostic(fname, 1, 'error', 'Unclosed "{" in script')]

    if not returned:
        if entry_kind == 'conditional':
            _emit_const_int(code, 0)
            _emit_cpdownsp(code, -8, 4)
            _emit_movsp(code, -4)
        _emit_retn(code)

    total_size = 13 + len(code)
    header = b'NCS V1.0\x42' + struct.pack('>I', total_size)
    return bytes(header + code), []
