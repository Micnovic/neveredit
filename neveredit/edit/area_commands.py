"""Reusable Undo/Redo commands for editing NWN Area (ARE) and Instance (GIT) files.

Shared by both the 2D AreaMapViewer (Stage 5) and the 3D Area3DViewer (Stage 6).
"""

import copy
import math

from .commands import Command
from .gff_path import FieldStep, GFFPath, ListItemStep, resolve_node


def _pos_field_names(struct):
    if 'PositionX' in struct.entries or 'PositionY' in struct.entries:
        return ('PositionX', 'PositionY', 'PositionZ')
    return ('XPosition', 'YPosition', 'ZPosition')


class MoveAreaObjectCommand(Command):
    """Move a placed object in a GIT GFF file to ``(new_x, new_y[, new_z])``."""

    def __init__(self, git_gff, list_name, list_index, new_x, new_y, new_z=None):
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(list_index)))
        node = resolve_node(git_gff, self._path)
        struct = node.value
        self._fx, self._fy, self._fz = _pos_field_names(struct)
        self._old_x = struct.entries[self._fx][0] if self._fx in struct.entries else 0.0
        self._old_y = struct.entries[self._fy][0] if self._fy in struct.entries else 0.0
        self._old_z = struct.entries[self._fz][0] if self._fz in struct.entries else 0.0
        self._new_x = float(new_x)
        self._new_y = float(new_y)
        self._new_z = float(self._old_z if new_z is None else new_z)
        self.affected_path = self._path
        self.label = 'Move object {}[{}]'.format(list_name, list_index)

    def _apply(self, x, y, z):
        struct = resolve_node(self._gff, self._path).value
        for name, val in ((self._fx, x), (self._fy, y), (self._fz, z)):
            if name in struct.entries:
                struct.entries[name] = (val, struct.entries[name][1])
            else:
                struct.add(name, val, 'FLOAT')

    def execute(self):
        self._apply(self._new_x, self._new_y, self._new_z)

    def undo(self):
        self._apply(self._old_x, self._old_y, self._old_z)


class RotateAreaObjectCommand(Command):
    """Set the facing/bearing (in degrees) of a placed object in a GIT GFF file."""

    def __init__(self, git_gff, list_name, list_index, new_bearing_deg):
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(list_index)))
        struct = resolve_node(git_gff, self._path).value
        self._use_xy = 'XOrientation' in struct.entries or 'YOrientation' in struct.entries
        self._new_rad = math.radians(float(new_bearing_deg) % 360.0)
        if self._use_xy:
            self._old_x = struct.entries.get('XOrientation', (1.0, 8))[0]
            self._old_y = struct.entries.get('YOrientation', (0.0, 8))[0]
            self._new_x = math.cos(self._new_rad)
            self._new_y = math.sin(self._new_rad)
        else:
            self._old_bearing = struct.entries.get('Bearing', (0.0, 8))[0]
        self.affected_path = self._path
        self.label = 'Rotate object {}[{}]'.format(list_name, list_index)

    def _set_float(self, struct, name, val):
        if name in struct.entries:
            struct.entries[name] = (float(val), struct.entries[name][1])
        else:
            struct.add(name, float(val), 'FLOAT')

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        if self._use_xy:
            self._set_float(struct, 'XOrientation', self._new_x)
            self._set_float(struct, 'YOrientation', self._new_y)
        else:
            self._set_float(struct, 'Bearing', self._new_rad)

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        if self._use_xy:
            self._set_float(struct, 'XOrientation', self._old_x)
            self._set_float(struct, 'YOrientation', self._old_y)
        else:
            self._set_float(struct, 'Bearing', self._old_bearing)


class DeleteAreaObjectCommand(Command):
    """Delete a placed object from a GIT GFF list."""

    structural = True

    def __init__(self, git_gff, list_name, list_index):
        self._gff = git_gff
        self._list_path = GFFPath((FieldStep(list_name),))
        self._index = int(list_index)
        list_val = resolve_node(git_gff, self._list_path).value
        if not (0 <= self._index < len(list_val)):
            raise IndexError('Object index {} out of range'.format(list_index))
        self._old_struct = copy.deepcopy(list_val[self._index])
        self.affected_path = self._list_path
        self.label = 'Delete object {}[{}]'.format(list_name, list_index)

    def execute(self):
        list_val = resolve_node(self._gff, self._list_path).value
        list_val.pop(self._index)

    def undo(self):
        list_val = resolve_node(self._gff, self._list_path).value
        list_val.insert(self._index, copy.deepcopy(self._old_struct))


class EditAreaTileCommand(Command):
    """Update Tile_ID, Tile_Orientation, and/or Tile_Height in an ARE Tile_List."""

    def __init__(self, are_gff, tile_index, tile_id=None, orientation=None, height=None):
        self._gff = are_gff
        self._path = GFFPath((FieldStep('Tile_List'), ListItemStep(int(tile_index))))
        struct = resolve_node(are_gff, self._path).value
        self._changes = []
        for field_name, new_val in (
            ('Tile_ID', tile_id),
            ('Tile_Orientation', orientation),
            ('Tile_Height', height),
        ):
            if new_val is not None and field_name in struct.entries:
                old_val, type_id = struct.entries[field_name]
                iv = int(new_val)
                if field_name == 'Tile_Orientation':
                    iv = iv % 4
                if iv != old_val:
                    self._changes.append((field_name, old_val, iv, type_id))
        self.affected_path = self._path
        self.label = 'Edit tile {}'.format(tile_index)

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        for field_name, _old_val, new_val, type_id in self._changes:
            struct.entries[field_name] = (new_val, type_id)

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        for field_name, old_val, _new_val, type_id in self._changes:
            struct.entries[field_name] = (old_val, type_id)


class BatchEditAreaTilesCommand(Command):
    """Atomically update multiple tiles in an ARE ``Tile_List`` (e.g. auto-tiling)."""

    def __init__(self, are_gff, edits, label='Paint tiles'):
        """*edits* is an iterable of ``(tile_index, tile_id, orientation, height)``."""
        self._commands = []
        for item in edits:
            if hasattr(item, 'tile_index'):
                tile_index = item.tile_index
                tile_id = item.tile_id
                orientation = item.orientation
                height = item.height
            else:
                tile_index, tile_id, orientation, height = item
            cmd = EditAreaTileCommand(
                are_gff, tile_index,
                tile_id=tile_id, orientation=orientation, height=height,
            )
            if cmd._changes:
                self._commands.append(cmd)
        self.affected_path = GFFPath((FieldStep('Tile_List'),))
        self.label = label

    @property
    def is_empty(self):
        return not self._commands

    def execute(self):
        for cmd in self._commands:
            cmd.execute()

    def undo(self):
        for cmd in reversed(self._commands):
            cmd.undo()


class AddAreaObjectCommand(Command):
    """Append a new placed object struct to a GIT GFF list (creating the list if absent)."""

    structural = True

    def __init__(self, git_gff, list_name, instance_struct, label=None):
        self._gff = git_gff
        self._list_name = str(list_name)
        self._list_path = GFFPath((FieldStep(self._list_name),))
        self._struct = copy.deepcopy(instance_struct)
        self._created_list = False
        self._inserted_index = None
        self.affected_path = self._list_path
        self.label = label or 'Add object to {}'.format(self._list_name)

    def execute(self):
        root = self._gff.getRoot()
        if self._list_name not in root.entries:
            root.add(self._list_name, [], 'List')
            self._created_list = True
        list_val = root.entries[self._list_name][0]
        self._inserted_index = len(list_val)
        list_val.append(copy.deepcopy(self._struct))

    def undo(self):
        root = self._gff.getRoot()
        if self._list_name not in root.entries:
            return
        list_val = root.entries[self._list_name][0]
        if self._inserted_index is not None and 0 <= self._inserted_index < len(list_val):
            list_val.pop(self._inserted_index)
        if self._created_list and not list_val:
            del root.entries[self._list_name]
            self._created_list = False
