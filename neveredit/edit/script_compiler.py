"""wx-free NWScript compiler adapter supporting nwn_script_comp and nwnsc."""

from dataclasses import dataclass, field
import os
import re
import shutil
import subprocess
import tempfile
from typing import Callable, List, Optional


@dataclass(frozen=True)
class CompilerDiagnostic:
    """One parsed error or warning line from an NWScript compiler."""

    filename: str
    line: Optional[int]
    severity: str  # 'error', 'warning', 'info'
    message: str


@dataclass
class CompileResult:
    """Outcome of compiling a single NWScript source file."""

    ok: bool
    resref: str
    ncs_bytes: Optional[bytes] = None
    ndb_bytes: Optional[bytes] = None
    diagnostics: List[CompilerDiagnostic] = field(default_factory=list)
    stdout: str = ''
    stderr: str = ''
    command: List[str] = field(default_factory=list)
    error: str = ''


_BLOCK_COMMENT_RE = re.compile(r'/\*.*?\*/', re.DOTALL)
_LINE_COMMENT_RE = re.compile(r'//[^\r\n]*')
_ENTRYPOINT_RE = re.compile(
    r'\b(?:void\s+main|int\s+StartingConditional)\s*\(',
)
_DIAG_LINE_RE = re.compile(
    r'^\s*(?P<file>[^:(]+?)\((?P<line>\d+)\)\s*:\s*'
    r'(?:(?P<sev>error|warning|fatal error|info)\s*:?\s*)?'
    r'(?P<msg>.+?)\s*$',
    re.IGNORECASE,
)
_GENERIC_ERROR_RE = re.compile(
    r'^\s*(?P<sev>error|warning|fatal error)\s*:\s*(?P<msg>.+?)\s*$',
    re.IGNORECASE,
)

_COMPILER_NAMES = (
    'nwn_script_comp',
    'nwnsc',
    'nwn_script_comp.exe',
    'nwnsc.exe',
)
_NWN_SUBDIRS = (
    '',
    'bin',
    os.path.join('bin', 'macos'),
    os.path.join('bin', 'win32'),
    os.path.join('bin', 'linux-x86'),
    'utils',
)


def is_compilable_script(source_text):
    """Return True if *source_text* defines ``void main()`` or ``int StartingConditional()``."""
    cleaned = _BLOCK_COMMENT_RE.sub(' ', str(source_text or ''))
    cleaned = _LINE_COMMENT_RE.sub(' ', cleaned)
    return bool(_ENTRYPOINT_RE.search(cleaned))


def find_script_compiler(preferred_path=None, nwn_dir=None, env=None):
    """Locate an NWScript compiler binary (``nwn_script_comp`` or ``nwnsc``)."""
    environ = os.environ if env is None else env
    candidates = []
    if preferred_path:
        candidates.append(str(preferred_path))
    env_path = environ.get('NWN_SCRIPT_COMP')
    if env_path:
        candidates.append(str(env_path))

    for candidate in candidates:
        expanded = os.path.expanduser(candidate)
        if os.path.isfile(expanded):
            return os.path.abspath(expanded)

    for name in _COMPILER_NAMES:
        found = shutil.which(name)
        if found:
            return os.path.abspath(found)

    if nwn_dir:
        base = os.path.abspath(os.path.expanduser(str(nwn_dir)))
        for sub in _NWN_SUBDIRS:
            folder = os.path.join(base, sub) if sub else base
            for name in _COMPILER_NAMES:
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    return path

    return None


def parse_compiler_output(output):
    """Parse stdout/stderr from ``nwn_script_comp`` or ``nwnsc`` into diagnostics."""
    diagnostics = []
    for raw_line in str(output or '').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _DIAG_LINE_RE.match(line)
        if match:
            sev_raw = (match.group('sev') or 'error').lower()
            severity = 'warning' if 'warn' in sev_raw else ('info' if sev_raw == 'info' else 'error')
            diagnostics.append(CompilerDiagnostic(
                filename=os.path.basename(match.group('file').strip()),
                line=int(match.group('line')),
                severity=severity,
                message=match.group('msg').strip(),
            ))
            continue
        match = _GENERIC_ERROR_RE.match(line)
        if match:
            sev_raw = match.group('sev').lower()
            severity = 'warning' if 'warn' in sev_raw else 'error'
            diagnostics.append(CompilerDiagnostic(
                filename='',
                line=None,
                severity=severity,
                message=match.group('msg').strip(),
            ))
    return diagnostics


def _compiler_flavor(compiler_path):
    base = os.path.basename(str(compiler_path or '')).lower()
    if 'nwnsc' in base and 'nwn_script_comp' not in base:
        return 'nwnsc'
    return 'nwn_script_comp'


def _export_module_includes(library, dest_dir, skip_resref):
    """Write module ``.nss`` files (including unsaved workspace edits) into *dest_dir*."""
    if library is None:
        return
    skip = str(skip_resref or '').casefold()
    for entry in library.list_entries(extension='NSS', source='module'):
        if entry.resref.casefold() == skip:
            continue
        try:
            data = library.read_bytes(entry)
        except Exception:
            continue
        target = os.path.join(dest_dir, '{}.nss'.format(entry.resref.lower()))
        with open(target, 'wb') as out:
            out.write(data)


def compile_script(
    source_text,
    resref,
    library=None,
    compiler_path=None,
    nwn_dir=None,
    include_dirs=None,
    generate_ndb=False,
    timeout=30,
    use_builtin_fallback=True,
):
    """Compile *source_text* for *resref* into ``.ncs`` (and optional ``.ndb``) bytes."""
    clean_resref = str(resref or '').strip().lower()
    effective_nwn_dir = nwn_dir or (getattr(library, 'game_dir', None) if library is not None else None)
    compiler = find_script_compiler(preferred_path=compiler_path, nwn_dir=effective_nwn_dir)
    if not compiler:
        if use_builtin_fallback:
            from .nwscript_builtin import compile_nwscript_builtin
            ncs_bytes, diags = compile_nwscript_builtin(source_text, clean_resref, library=library)
            return CompileResult(
                ok=ncs_bytes is not None,
                resref=clean_resref,
                ncs_bytes=ncs_bytes,
                diagnostics=diags,
                error=diags[0].message if diags else '',
            )
        return CompileResult(
            ok=False,
            resref=clean_resref,
            error=(
                'No NWScript compiler found. '
                'Configure nwn_script_comp or nwnsc in Preferences.'
            ),
        )

    with tempfile.TemporaryDirectory(prefix='neveredit_nss_') as tmp_dir:
        _export_module_includes(library, tmp_dir, skip_resref=clean_resref)
        src_path = os.path.join(tmp_dir, '{}.nss'.format(clean_resref))
        out_ncs = os.path.join(tmp_dir, '{}.ncs'.format(clean_resref))
        out_ndb = os.path.join(tmp_dir, '{}.ndb'.format(clean_resref))
        with open(src_path, 'wb') as f:
            f.write(str(source_text or '').encode('latin1', errors='replace'))

        flavor = _compiler_flavor(compiler)
        cmd = [compiler]
        if flavor == 'nwn_script_comp':
            cmd.append('-c')
        if generate_ndb:
            cmd.append('-g')
        if effective_nwn_dir:
            cmd.extend(['-n', str(effective_nwn_dir)])
        cmd.extend(['-i', tmp_dir])
        for inc_dir in (include_dirs or ()):
            if inc_dir:
                cmd.extend(['-i', str(inc_dir)])
        cmd.extend(['-o', out_ncs, src_path])

        try:
            proc = subprocess.run(
                cmd,
                cwd=tmp_dir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except Exception as exc:
            return CompileResult(
                ok=False,
                resref=clean_resref,
                command=cmd,
                error='Failed to run compiler: {}'.format(exc),
            )

        combined = '\n'.join(part for part in (proc.stdout, proc.stderr) if part)
        diagnostics = parse_compiler_output(combined)
        ncs_bytes = None
        ndb_bytes = None
        if os.path.isfile(out_ncs):
            with open(out_ncs, 'rb') as f:
                ncs_bytes = f.read()
        if os.path.isfile(out_ndb):
            with open(out_ndb, 'rb') as f:
                ndb_bytes = f.read()

        ok = proc.returncode == 0 and ncs_bytes is not None
        error_msg = ''
        if not ok:
            if diagnostics:
                error_msg = diagnostics[0].message
            elif combined.strip():
                error_msg = combined.strip().splitlines()[0]
            else:
                error_msg = 'Compiler exited with code {}'.format(proc.returncode)

        return CompileResult(
            ok=ok,
            resref=clean_resref,
            ncs_bytes=ncs_bytes,
            ndb_bytes=ndb_bytes,
            diagnostics=diagnostics,
            stdout=proc.stdout or '',
            stderr=proc.stderr or '',
            command=cmd,
            error=error_msg,
        )


def compile_all_scripts(
    library,
    compiler_path=None,
    nwn_dir=None,
    generate_ndb=False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
):
    """Compile all compilable ``.nss`` scripts in the open module."""
    if library is None:
        return []
    nss_entries = library.list_entries(extension='NSS', source='module')
    compilable = []
    for entry in nss_entries:
        raw = library.read_bytes(entry)
        text = raw.decode('latin1', errors='replace')
        if is_compilable_script(text):
            compilable.append((entry, text))

    results = []
    total = len(compilable)
    for idx, (entry, text) in enumerate(compilable):
        if progress_cb is not None:
            progress_cb(idx, total, entry.name)
        res = compile_script(
            text,
            entry.resref,
            library=library,
            compiler_path=compiler_path,
            nwn_dir=nwn_dir,
            generate_ndb=generate_ndb,
        )
        results.append(res)
    if progress_cb is not None:
        progress_cb(total, total, 'Done')
    return results
