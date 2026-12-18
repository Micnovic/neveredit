"""wx-free blueprint-to-instance synchronization across module GIT files."""

import copy

from neveredit.edit.commands import Command
from neveredit.file.GFFFile import GFFStruct


EXT_TO_GIT_LIST = {
    'UTC': 'Creature List',
    'UTD': 'Door List',
    'UTP': 'Placeable List',
    'UTW': 'WaypointList',
    'UTE': 'Encounter List',
    'UTT': 'TriggerList',
    'UTS': 'SoundList',
    'UTM': 'StoreList',
    'UTI': 'List',
}

_PRESERVE_INSTANCE_FIELDS = frozenset({
    'XPosition', 'YPosition', 'ZPosition',
    'PositionX', 'PositionY', 'PositionZ',
    'X', 'Y', 'Z',
    'XOrientation', 'YOrientation', 'Bearing',
    'Scale', 'Geometry', 'LinkedTo', 'LinkedToFlags',
})


class _SyncBlueprintInstancesCommand(Command):
    """Undoable update of matching GIT instances from a blueprint struct."""

    def __init__(self, git_gff, list_name, blueprint_root, resref):
        self._gff = git_gff
        self._list_name = list_name
        self._resref = str(resref).lower()
        self._bp_entries = copy.deepcopy(blueprint_root.entries)
        self._snapshots = []  # (index, old_entries)
        self.updated_count = 0
        self.label = 'Update instances of {}'.format(self._resref)

    def execute(self):
        root = self._gff.getRoot()
        items = root.entries.get(self._list_name, ([],))[0] or []
        self._snapshots = []
        count = 0
        for idx, inst in enumerate(items):
            if not isinstance(inst, GFFStruct):
                continue
            tpl = str(inst.entries.get('TemplateResRef', ('',))[0] or '').lower()
            if tpl != self._resref:
                continue
            self._snapshots.append((idx, copy.deepcopy(inst.entries)))
            for fname, fval in self._bp_entries.items():
                if fname in _PRESERVE_INSTANCE_FIELDS:
                    continue
                inst.entries[fname] = copy.deepcopy(fval)
            count += 1
        self.updated_count = count

    def undo(self):
        root = self._gff.getRoot()
        items = root.entries.get(self._list_name, ([],))[0] or []
        for idx, old_entries in self._snapshots:
            if 0 <= idx < len(items):
                items[idx].entries = copy.deepcopy(old_entries)


def update_blueprint_instances(library, blueprint_entry, source=None):
    """Sync all placed instances matching *blueprint_entry* across module GITs."""
    if library is None or blueprint_entry is None:
        return 0
    ext = str(blueprint_entry.ext).upper()
    list_name = EXT_TO_GIT_LIST.get(ext)
    if not list_name:
        return 0

    bp_gff = library.parse_entry(blueprint_entry)
    if bp_gff is None or bp_gff.getRoot() is None:
        return 0
    bp_root = bp_gff.getRoot()
    resref = blueprint_entry.resref.lower()

    total_updated = 0
    for git_entry in library.list_entries(extension='GIT', source='module'):
        doc = library.workspace.get_document(git_entry.key)
        if doc is None:
            doc = library.workspace.open_document(git_entry, library.read_bytes(git_entry))
        if doc is None:
            continue
        cmd = _SyncBlueprintInstancesCommand(doc.model, list_name, bp_root, resref)
        library.workspace.execute_command(git_entry.key, cmd, source=source)
        if cmd.updated_count == 0:
            library.workspace.undo(git_entry.key, source=source)
        else:
            total_updated += cmd.updated_count
    return total_updated
