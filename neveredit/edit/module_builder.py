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
    entry_area = ''
    listed_areas = []
    ifo_entry = library.find_entry('module', 'IFO')
    if ifo_entry is None:
        report.issues.append(BuildIssue('error', 'module.ifo', 'Missing module.ifo'))
    else:
        ifo_gff = library.parse_entry(ifo_entry)
        if isinstance(ifo_gff, GFFFile) and ifo_gff.getRoot() is not None:
            root = ifo_gff.getRoot()
            entry_area = str(root.entries.get('Mod_Entry_Area', ('',))[0] or '').strip().lower()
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
                    aname = str(item.entries.get('Area_Name', ('',))[0] or '').strip().lower()
                    if aname:
                        listed_areas.append(aname)
                        if library.find_entry(aname, 'ARE') is None:
                            report.issues.append(BuildIssue(
                                'error', 'module.ifo', 'Listed area {!r} is missing .are'.format(aname),
                            ))

    # Validate GIT conversation references, transitions, scripts, inventory/encounter refs & reachability
    _check_transitions_and_reachability(library, report, entry_area, listed_areas)
    _check_object_scripts_and_refs(library, report)

    # Check duplicate tags
    for tag, names in find_duplicate_tags(library).items():
        report.issues.append(BuildIssue(
            'warning', ', '.join(names[:3]),
            'Duplicate Tag {!r} used by {} resources'.format(tag, len(names)),
        ))

    return report


def _script_exists(library, script_ref):
    ref = str(script_ref or '').strip().lower()
    if not ref:
        return True
    return (
        library.find_entry(ref, 'NCS') is not None
        or library.find_entry(ref, 'NSS') is not None
    )


def _check_struct_scripts_and_refs(library, report, resource_name, struct, ext_hint=''):
    entries = getattr(struct, 'entries', None) or {}
    tag = str(entries.get('Tag', ('?',))[0] or '?')
    for fname, (val, _ftype) in entries.items():
        if isinstance(val, str) and (fname.startswith('Script') or fname.startswith('On')):
            sref = val.strip()
            if sref and not _script_exists(library, sref):
                report.issues.append(BuildIssue(
                    'warning', resource_name,
                    'Object {!r} ({}) references missing script {!r}'.format(tag, fname, sref),
                ))
    # Inventory items (UTC / UTP / UTM)
    for item in (entries.get('ItemList', ([],))[0] or []):
        if isinstance(item, GFFStruct):
            ires = str(item.entries.get('InventoryRes', ('',))[0] or '').strip().lower()
            if ires and library.find_entry(ires, 'UTI') is None:
                report.issues.append(BuildIssue(
                    'warning', resource_name,
                    'Object {!r} inventory references missing item {!r}'.format(tag, ires),
                ))
    # Encounter creatures (UTE)
    if ext_hint == 'UTE' or 'CreatureList' in entries:
        for cre in (entries.get('CreatureList', ([],))[0] or []):
            if isinstance(cre, GFFStruct):
                cres = str(cre.entries.get('ResRef', ('',))[0] or '').strip().lower()
                if cres and library.find_entry(cres, 'UTC') is None:
                    report.issues.append(BuildIssue(
                        'warning', resource_name,
                        'Encounter {!r} references missing creature {!r}'.format(tag, cres),
                    ))


def _check_transitions_and_reachability(library, report, entry_area, listed_areas):
    target_tag_to_areas = {}
    transitions = []  # (src_area, git_name, obj_tag, target_tag)

    for git_entry in library.list_entries(extension='GIT', source='module'):
        git_gff = library.parse_entry(git_entry)
        if not isinstance(git_gff, GFFFile) or git_gff.getRoot() is None:
            continue
        root = git_gff.getRoot()
        area_ref = git_entry.resref.lower()

        for list_name in ('Door List', 'WaypointList'):
            for inst in (root.entries.get(list_name, ([],))[0] or []):
                if isinstance(inst, GFFStruct):
                    t = str(inst.entries.get('Tag', ('',))[0] or '').strip()
                    if t:
                        target_tag_to_areas.setdefault(t, set()).add(area_ref)

        for list_name in ('Door List', 'TriggerList'):
            for inst in (root.entries.get(list_name, ([],))[0] or []):
                if isinstance(inst, GFFStruct):
                    linked = str(inst.entries.get('LinkedTo', ('',))[0] or '').strip()
                    if linked:
                        otag = str(inst.entries.get('Tag', ('?',))[0] or '?')
                        transitions.append((area_ref, git_entry.name, otag, linked))

    graph = {}
    for src_area, git_name, otag, target_tag in transitions:
        dst_areas = target_tag_to_areas.get(target_tag)
        if not dst_areas:
            report.issues.append(BuildIssue(
                'warning', git_name,
                'Transition {!r} links to missing target tag {!r}'.format(otag, target_tag),
            ))
        else:
            graph.setdefault(src_area, set()).update(dst_areas)

    if entry_area and len(listed_areas) > 1:
        visited = {entry_area}
        queue = [entry_area]
        while queue:
            cur = queue.pop(0)
            for nxt in graph.get(cur, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        for area_ref in listed_areas:
            if area_ref not in visited:
                report.issues.append(BuildIssue(
                    'warning', '{}.are'.format(area_ref),
                    'Area {!r} is unreachable from entry area {!r}'.format(area_ref, entry_area),
                ))


def _check_object_scripts_and_refs(library, report):
    # Placed GIT instances (conversations + scripts + inventories)
    for git_entry in library.list_entries(extension='GIT', source='module'):
        git_gff = library.parse_entry(git_entry)
        if not isinstance(git_gff, GFFFile) or git_gff.getRoot() is None:
            continue
        root = git_gff.getRoot()
        for list_name in (
            'Creature List', 'Placeable List', 'Door List',
            'TriggerList', 'Encounter List', 'StoreList',
        ):
            for inst in (root.entries.get(list_name, ([],))[0] or []):
                if not isinstance(inst, GFFStruct):
                    continue
                if list_name in ('Creature List', 'Placeable List', 'Door List'):
                    conv = str(inst.entries.get('Conversation', ('',))[0] or '').strip()
                    if conv and library.find_entry(conv, 'DLG') is None:
                        report.issues.append(BuildIssue(
                            'warning', git_entry.name,
                            'Object {!r} references missing dialogue {!r}'.format(
                                inst.entries.get('Tag', ('?',))[0], conv,
                            ),
                        ))
                _check_struct_scripts_and_refs(library, report, git_entry.name, inst)

    # Module blueprints & area scripts
    for entry in library.list_entries(source='module'):
        ext = entry.ext.upper()
        if ext not in ('ARE', 'UTC', 'UTP', 'UTD', 'UTT', 'UTE', 'UTM'):
            continue
        try:
            gff = library.parse_entry(entry)
        except Exception:
            continue
        if isinstance(gff, GFFFile) and gff.getRoot() is not None:
            _check_struct_scripts_and_refs(library, report, entry.name, gff.getRoot(), ext_hint=ext)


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
