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
    'nwn_script_comp.cmd',
    'nwnsc.cmd',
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


def detect_compiler_flavor(compiler_path, probe=True):
    """Detect whether *compiler_path* is ``nwnsc`` or ``nwn_script_comp``."""
    path_str = str(compiler_path or '')
    base = os.path.basename(path_str).lower()
    if 'nwnsc' in base and 'nwn_script_comp' not in base:
        return 'nwnsc'
    if 'nwn_script_comp' in base:
        return 'nwn_script_comp'

    if probe and path_str and os.path.isfile(path_str):
        try:
            proc = subprocess.run(
                [path_str, '-h'],
                capture_output=True,
                text=True,
                timeout=2,
            )
            help_text = (proc.stdout or '') + '\n' + (proc.stderr or '')
            if '--dirs' in help_text or '--root' in help_text or 'neverwinter.nim' in help_text:
                return 'nwn_script_comp'
            if '-r outfile' in help_text or 'batchoutdir' in help_text or 'nwnsc' in help_text.lower():
                return 'nwnsc'
        except Exception:
            pass

    return 'nwn_script_comp'


_compiler_flavor = detect_compiler_flavor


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


class ScriptCompilerAdapter:
    """Base interface for NWScript compiler backends."""

    name = 'base'
    display_name = 'NWScript compiler'

    def compile(
        self,
        source_text,
        resref,
        library=None,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
        timeout=30,
    ):
        raise NotImplementedError


class BuiltinPythonCompilerAdapter(ScriptCompilerAdapter):
    """Adapter for Neveredit's built-in Python NWScript compiler."""

    name = 'builtin'
    display_name = 'Built-in Python compiler'

    def compile(
        self,
        source_text,
        resref,
        library=None,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
        timeout=30,
    ):
        from .nwscript_builtin import compile_nwscript_builtin_ex

        clean_resref = str(resref or '').strip().lower()
        ncs_bytes, ndb_bytes, diags = compile_nwscript_builtin_ex(
            source_text,
            clean_resref,
            library=library,
            include_dirs=include_dirs,
            generate_ndb=generate_ndb,
        )
        return CompileResult(
            ok=ncs_bytes is not None,
            resref=clean_resref,
            ncs_bytes=ncs_bytes,
            ndb_bytes=ndb_bytes,
            diagnostics=diags,
            error=diags[0].message if diags else '',
        )


class ExternalCompilerAdapter(ScriptCompilerAdapter):
    """Base adapter for subprocess-based external NWScript compilers."""

    def __init__(self, compiler_path):
        self.compiler_path = str(compiler_path)

    def build_command(
        self,
        src_path,
        out_ncs,
        tmp_dir,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
    ):
        raise NotImplementedError

    def compile(
        self,
        source_text,
        resref,
        library=None,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
        timeout=30,
    ):
        clean_resref = str(resref or '').strip().lower()
        with tempfile.TemporaryDirectory(prefix='neveredit_nss_') as tmp_dir:
            _export_module_includes(library, tmp_dir, skip_resref=clean_resref)
            src_path = os.path.join(tmp_dir, '{}.nss'.format(clean_resref))
            out_ncs = os.path.join(tmp_dir, '{}.ncs'.format(clean_resref))
            out_ndb = os.path.join(tmp_dir, '{}.ndb'.format(clean_resref))
            with open(src_path, 'wb') as f:
                f.write(str(source_text or '').encode('latin1', errors='replace'))

            cmd = self.build_command(
                src_path=src_path,
                out_ncs=out_ncs,
                tmp_dir=tmp_dir,
                nwn_dir=nwn_dir,
                include_dirs=include_dirs,
                generate_ndb=generate_ndb,
            )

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


class NwnscAdapter(ExternalCompilerAdapter):
    """Adapter for ``nwnsc`` (nwneetools/nwnsc / Skywing NWScript compiler)."""

    name = 'nwnsc'
    display_name = 'nwnsc'

    def build_command(
        self,
        src_path,
        out_ncs,
        tmp_dir,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
    ):
        cmd = [self.compiler_path]
        if generate_ndb:
            cmd.append('-g')
        if nwn_dir:
            cmd.extend(['-n', str(nwn_dir)])
        all_inc_dirs = [tmp_dir] + [str(d) for d in (include_dirs or ()) if d]
        cmd.extend(['-i', ';'.join(all_inc_dirs)])
        cmd.extend(['-r', out_ncs, src_path])
        return cmd


class NwnScriptCompAdapter(ExternalCompilerAdapter):
    """Adapter for ``nwn_script_comp`` (neverwinter.nim)."""

    name = 'nwn_script_comp'
    display_name = 'nwn_script_comp'

    def build_command(
        self,
        src_path,
        out_ncs,
        tmp_dir,
        nwn_dir=None,
        include_dirs=None,
        generate_ndb=False,
    ):
        cmd = [self.compiler_path]
        if generate_ndb:
            cmd.append('-g')
        if nwn_dir:
            cmd.extend(['--root', str(nwn_dir)])
        all_inc_dirs = [tmp_dir] + [str(d) for d in (include_dirs or ()) if d]
        cmd.extend(['--dirs', ','.join(all_inc_dirs)])
        cmd.extend(['-o', out_ncs, src_path])
        return cmd


def get_compiler_adapter(
    compiler_mode='auto',
    compiler_path=None,
    nwn_dir=None,
    use_builtin_fallback=True,
):
    """Resolve and return the appropriate :class:`ScriptCompilerAdapter`."""
    mode = str(compiler_mode or 'auto').strip().lower()
    if mode == 'builtin':
        return BuiltinPythonCompilerAdapter()

    compiler = find_script_compiler(preferred_path=compiler_path, nwn_dir=nwn_dir)
    if compiler:
        flavor = detect_compiler_flavor(compiler)
        if flavor == 'nwnsc':
            return NwnscAdapter(compiler)
        return NwnScriptCompAdapter(compiler)

    if mode == 'auto' and use_builtin_fallback:
        return BuiltinPythonCompilerAdapter()
    return None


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
    compiler_mode='auto',
):
    """Compile *source_text* for *resref* into ``.ncs`` (and optional ``.ndb``) bytes."""
    clean_resref = str(resref or '').strip().lower()
    effective_nwn_dir = nwn_dir or (getattr(library, 'game_dir', None) if library is not None else None)
    adapter = get_compiler_adapter(
        compiler_mode=compiler_mode,
        compiler_path=compiler_path,
        nwn_dir=effective_nwn_dir,
        use_builtin_fallback=use_builtin_fallback,
    )
    if adapter is None:
        return CompileResult(
            ok=False,
            resref=clean_resref,
            error=(
                'No external NWScript compiler found. '
                'Configure nwn_script_comp or nwnsc in Preferences, '
                'or switch to the Built-in compiler.'
            ),
        )
    return adapter.compile(
        source_text=source_text,
        resref=clean_resref,
        library=library,
        nwn_dir=effective_nwn_dir,
        include_dirs=include_dirs,
        generate_ndb=generate_ndb,
        timeout=timeout,
    )


def compute_script_fingerprint(library, resref, source_text, _visited=None):
    """Compute a SHA-256 fingerprint of *source_text* and its recursive ``#include``s."""
    import hashlib
    visited = set() if _visited is None else _visited
    key = str(resref or '').strip().lower()
    if key in visited:
        return ''
    visited.add(key)
    h = hashlib.sha256()
    h.update(str(source_text or '').encode('utf-8', errors='replace'))
    if library is not None:
        for line in str(source_text or '').splitlines():
            m = re.match(r'^\s*#include\s+"([^"]+)"', line)
            if not m:
                continue
            inc_resref = m.group(1).strip().rsplit('.', 1)[0].lower()
            if inc_resref in visited:
                continue
            ent = library.find_entry(inc_resref, 'NSS')
            if ent is None:
                continue
            try:
                inc_text = library.read_bytes(ent).decode('latin1', errors='replace')
            except Exception:
                continue
            h.update(b'\0' + inc_resref.encode('ascii', errors='ignore') + b'\0')
            h.update(compute_script_fingerprint(library, inc_resref, inc_text, visited).encode('ascii'))
    return h.hexdigest()


def compile_all_scripts(
    library,
    compiler_path=None,
    nwn_dir=None,
    generate_ndb=False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    compiler_mode='auto',
    incremental=False,
):
    """Compile all compilable ``.nss`` scripts in the open module.

    When *incremental* is True, scripts whose ``.ncs`` already exists and whose
    source + ``#include`` SHA-256 fingerprint matches ``library._compiled_script_hashes``
    are skipped.
    """
    if library is None:
        return []
    hashes = getattr(library, '_compiled_script_hashes', None)
    if hashes is None:
        hashes = {}
        setattr(library, '_compiled_script_hashes', hashes)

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
        fp = compute_script_fingerprint(library, entry.resref, text)
        resref_l = entry.resref.lower()
        if incremental and hashes.get(resref_l) == fp and library.find_entry(resref_l, 'NCS') is not None:
            continue
        res = compile_script(
            text,
            entry.resref,
            library=library,
            compiler_path=compiler_path,
            nwn_dir=nwn_dir,
            generate_ndb=generate_ndb,
            compiler_mode=compiler_mode,
        )
        if res.ok:
            hashes[resref_l] = fp
        results.append(res)
    if progress_cb is not None:
        progress_cb(total, total, 'Done')
    return results
