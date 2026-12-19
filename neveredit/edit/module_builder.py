"""wx-free Build Module validator and Test Module launcher."""

from dataclasses import dataclass, field
import os
import subprocess
from typing import List, Optional, Tuple

from neveredit.edit.module_factory import MODULE_EVENT_FIELDS
from neveredit.edit.script_compiler import compile_all_scripts
from neveredit.file.GFFFile import GFFFile, GFFStruct


@dataclass(frozen=True)
class BuildIssue:
    severity: str  # 'error' or 'warning'
    resource: str
    message: str
    line: int = 0


@dataclass
class BuildReport:
    compiled_ok: int = 0
    compiled_failed: int = 0
    compiled_skipped: int = 0
    issues: List[BuildIssue] = field(default_factory=list)

    @property
    def ok(self):
        return self.compiled_failed == 0 and not any(i.severity == 'error' for i in self.issues)


def find_duplicate_tags(library):
    """Return ``{tag: [resource_names...]}`` for tags appearing on >1 module GFF."""
    tag_map = {}
    if library is None:
        return {}
    for entry in library.list_entries(source='module'):
        if entry.ext.upper() not in (
            'ARE', 'UTC', 'UTI', 'UTP', 'UTD', 'UTW', 'UTT', 'UTS', 'UTE', 'UTM',
        ):
            continue
        try:
            gff = library.parse_entry(entry)
            if isinstance(gff, GFFFile) and gff.getRoot() is not None:
                tag = str(gff.getRoot().entries.get('Tag', ('',))[0] or '').strip()
                if tag:
                    tag_map.setdefault(tag, []).append(entry.name)
        except Exception:
            continue
    return {t: names for t, names in tag_map.items() if len(names) > 1}


def build_module_report(
    library,
    compile_scripts=True,
    compiler_path=None,
    nwn_dir=None,
    compiler_mode='auto',
    incremental=False,
):
    """Compile module scripts (optional) and validate module references."""
    report = BuildReport()
    if library is None or library.erf is None:
        report.issues.append(BuildIssue('error', '', 'No module archive is open.'))
        return report

    if compile_scripts:
        from neveredit.edit.script_compiler import is_compilable_script
        total_compilable = sum(
            1 for e in library.list_entries(extension='NSS', source='module')
            if is_compilable_script(library.read_bytes(e).decode('latin1', errors='replace'))
        )
        results = compile_all_scripts(
            library,
            compiler_path=compiler_path,
            nwn_dir=nwn_dir,
            compiler_mode=compiler_mode,
            incremental=incremental,
        )
        report.compiled_skipped = max(0, total_compilable - len(results))
        for res in results:
            if res.ok and res.ncs_bytes is not None:
                library.add_module_resource(res.resref, 'NCS', res.ncs_bytes)
                report.compiled_ok += 1
            else:
                report.compiled_failed += 1
                diags = getattr(res, 'diagnostics', None) or []
                if diags:
                    for diag in diags:
                        report.issues.append(BuildIssue(
                            getattr(diag, 'severity', 'error') or 'error',
                            '{}.nss'.format(res.resref),
                            getattr(diag, 'message', None) or res.error or 'Compile failed',
                            line=int(getattr(diag, 'line', 0) or 0),
                        ))
                else:
                    report.issues.append(BuildIssue(
                        'error', '{}.nss'.format(res.resref), res.error or 'Compile failed',
                    ))

    # Validate module.ifo
    ifo_entry = library.find_entry('module', 'IFO')
    if ifo_entry is None:
        report.issues.append(BuildIssue('error', 'module.ifo', 'Missing module.ifo'))
    else:
        ifo_gff = library.parse_entry(ifo_entry)
        if isinstance(ifo_gff, GFFFile) and ifo_gff.getRoot() is not None:
            root = ifo_gff.getRoot()
            entry_area = str(root.entries.get('Mod_Entry_Area', ('',))[0] or '').strip()
            if not entry_area:
                report.issues.append(BuildIssue('warning', 'module.ifo', 'Mod_Entry_Area is empty'))
            elif library.find_entry(entry_area, 'ARE') is None:
                report.issues.append(BuildIssue(
                    'error', 'module.ifo', 'Mod_Entry_Area {!r} not found'.format(entry_area),
                ))

            for field_name in MODULE_EVENT_FIELDS:
                script_ref = str(root.entries.get(field_name, ('',))[0] or '').strip()
                if script_ref and library.find_entry(script_ref, 'NCS') is None and library.find_entry(script_ref, 'NSS') is None:
                    report.issues.append(BuildIssue(
                        'warning', 'module.ifo', '{} references missing script {!r}'.format(field_name, script_ref),
                    ))

            for item in (root.entries.get('Mod_Area_list', ([],))[0] or []):
                if isinstance(item, GFFStruct):
                    aname = str(item.entries.get('Area_Name', ('',))[0] or '').strip()
                    if aname and library.find_entry(aname, 'ARE') is None:
                        report.issues.append(BuildIssue(
                            'error', 'module.ifo', 'Listed area {!r} is missing .are'.format(aname),
                        ))

    # Validate GIT conversation references
    for git_entry in library.list_entries(extension='GIT', source='module'):
        git_gff = library.parse_entry(git_entry)
        if not isinstance(git_gff, GFFFile) or git_gff.getRoot() is None:
            continue
        root = git_gff.getRoot()
        for list_name in ('Creature List', 'Placeable List', 'Door List'):
            for inst in (root.entries.get(list_name, ([],))[0] or []):
                if not isinstance(inst, GFFStruct):
                    continue
                conv = str(inst.entries.get('Conversation', ('',))[0] or '').strip()
                if conv and library.find_entry(conv, 'DLG') is None:
                    report.issues.append(BuildIssue(
                        'warning', git_entry.name,
                        'Object {!r} references missing dialogue {!r}'.format(
                            inst.entries.get('Tag', ('?',))[0], conv,
                        ),
                    ))

    # Check duplicate tags
    for tag, names in find_duplicate_tags(library).items():
        report.issues.append(BuildIssue(
            'warning', ', '.join(names[:3]),
            'Duplicate Tag {!r} used by {} resources'.format(tag, len(names)),
        ))

    return report


def find_nwn_executable(nwn_dir=None) -> Optional[str]:
    """Locate the Neverwinter Nights game binary (nwmain)."""
    if not nwn_dir:
        return None
    base = os.path.abspath(os.path.expanduser(str(nwn_dir)))
    candidates = (
        os.path.join(base, 'bin', 'macos', 'nwmain.app', 'Contents', 'MacOS', 'nwmain'),
        os.path.join(base, 'bin', 'macos', 'nwmain'),
        os.path.join(base, 'bin', 'win32', 'nwmain.exe'),
        os.path.join(base, 'bin', 'linux-x86', 'nwmain-linux'),
        os.path.join(base, 'nwmain.exe'),
        os.path.join(base, 'nwmain'),
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def launch_test_module(module_path, nwn_dir=None) -> Tuple[bool, str]:
    """Launch Neverwinter Nights with ``+LoadNewModule`` for *module_path*."""
    exe = find_nwn_executable(nwn_dir)
    if not exe:
        return False, 'Could not find nwmain executable in NWN directory.'
    mod_name = os.path.splitext(os.path.basename(str(module_path)))[0]
    try:
        subprocess.Popen([exe, '+LoadNewModule', mod_name], cwd=os.path.dirname(exe))
    except Exception as exc:
        return False, 'Failed to launch NWN: {}'.format(exc)
    return True, 'Launched {} with module {!r}'.format(os.path.basename(exe), mod_name)
