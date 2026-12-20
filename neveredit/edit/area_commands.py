"""Reusable Undo/Redo commands for editing NWN Area (ARE) and Instance (GIT) files.

Shared by both the 2D AreaMapViewer (Stage 5) and the 3D Area3DViewer (Stage 6).
"""

import copy
import math

from neveredit.file.GFFFile import GFFStruct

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
    """Update tile geometry and/or lighting fields in an ARE Tile_List."""

    def __init__(
        self,
        are_gff,
        tile_index,
        tile_id=None,
        orientation=None,
        height=None,
        main_light1=None,
        main_light2=None,
        src_light1=None,
        src_light2=None,
        anim_loop1=None,
        anim_loop2=None,
        anim_loop3=None,
    ):
        self._gff = are_gff
        self._path = GFFPath((FieldStep('Tile_List'), ListItemStep(int(tile_index))))
        struct = resolve_node(are_gff, self._path).value
        self._changes = []
        for field_name, new_val in (
            ('Tile_ID', tile_id),
            ('Tile_Orientation', orientation),
            ('Tile_Height', height),
            ('Tile_MainLight1', main_light1),
            ('Tile_MainLight2', main_light2),
            ('Tile_SrcLight1', src_light1),
            ('Tile_SrcLight2', src_light2),
            ('Tile_AnimLoop1', anim_loop1),
            ('Tile_AnimLoop2', anim_loop2),
            ('Tile_AnimLoop3', anim_loop3),
        ):
            if new_val is not None and field_name in struct.entries:
                old_val, type_id = struct.entries[field_name]
                iv = int(new_val)
                if field_name == 'Tile_Orientation':
                    iv = iv % 4
                elif 'Light' in field_name:
                    iv = max(0, min(255, iv))
                elif 'AnimLoop' in field_name:
                    iv = 1 if iv else 0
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


class ResizeAreaCommand(Command):
    """Resize an ARE grid (Width, Height, Tile_List) preserving existing tiles."""

    structural = True

    def __init__(self, are_gff, new_width, new_height, default_tile_id=0):
        self._gff = are_gff
        root = are_gff.getRoot()
        self._old_w = int(root.entries.get('Width', (0,))[0] or 0)
        self._old_h = int(root.entries.get('Height', (0,))[0] or 0)
        self._new_w = max(1, min(32, int(new_width)))
        self._new_h = max(1, min(32, int(new_height)))
        self._default_tile_id = int(default_tile_id)
        self._old_tiles = copy.deepcopy(root.entries.get('Tile_List', ([],))[0] or [])
        self.affected_path = GFFPath((FieldStep('Tile_List'),))
        self.label = 'Resize area to {}x{}'.format(self._new_w, self._new_h)

    def execute(self):
        from .area_factory import make_default_tile_struct
        root = self._gff.getRoot()
        new_tiles = []
        for y in range(self._new_h):
            for x in range(self._new_w):
                if x < self._old_w and y < self._old_h:
                    idx = y * self._old_w + x
                    if idx < len(self._old_tiles):
                        new_tiles.append(copy.deepcopy(self._old_tiles[idx]))
                        continue
                new_tiles.append(make_default_tile_struct(self._default_tile_id))
        if 'Width' in root.entries:
            root.entries['Width'] = (self._new_w, root.entries['Width'][1])
        else:
            root.add('Width', self._new_w, 'INT')
        if 'Height' in root.entries:
            root.entries['Height'] = (self._new_h, root.entries['Height'][1])
        else:
            root.add('Height', self._new_h, 'INT')
        if 'Tile_List' in root.entries:
            root.entries['Tile_List'] = (new_tiles, root.entries['Tile_List'][1])
        else:
            root.add('Tile_List', new_tiles, 'List')

    def undo(self):
        root = self._gff.getRoot()
        if 'Width' in root.entries:
            root.entries['Width'] = (self._old_w, root.entries['Width'][1])
        if 'Height' in root.entries:
            root.entries['Height'] = (self._old_h, root.entries['Height'][1])
        if 'Tile_List' in root.entries:
            root.entries['Tile_List'] = (copy.deepcopy(self._old_tiles), root.entries['Tile_List'][1])


class ScaleAreaObjectCommand(Command):
    """Set the NWN:EE ``Scale`` float on a placed GIT object."""

    def __init__(self, git_gff, list_name, list_index, new_scale):
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(int(list_index))))
        struct = resolve_node(git_gff, self._path).value
        self._had_field = 'Scale' in struct.entries
        self._old_scale = float(struct.entries['Scale'][0]) if self._had_field else 1.0
        self._new_scale = max(0.05, min(20.0, float(new_scale)))
        self.affected_path = self._path
        self.label = 'Scale object {}[{}]'.format(list_name, list_index)

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        if 'Scale' in struct.entries:
            struct.entries['Scale'] = (self._new_scale, struct.entries['Scale'][1])
        else:
            struct.add('Scale', self._new_scale, 'FLOAT')

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        if self._had_field:
            struct.entries['Scale'] = (self._old_scale, struct.entries['Scale'][1])
        else:
            struct.entries.pop('Scale', None)


def read_visual_transform(struct):
    """Read NWN:EE ``ObjectVisualTransform`` from a GIT instance struct."""
    out = {
        'scale_x': 1.0, 'scale_y': 1.0, 'scale_z': 1.0,
        'rotate_x': 0.0, 'rotate_y': 0.0, 'rotate_z': 0.0,
        'translate_x': 0.0, 'translate_y': 0.0, 'translate_z': 0.0,
    }
    if struct is None or not hasattr(struct, 'entries'):
        return out
    vt = struct.entries.get('ObjectVisualTransform', (None,))[0]
    if isinstance(vt, GFFStruct):
        e = vt.entries
        base_s = float(e.get('Scale', (1.0,))[0] or 1.0)
        out['scale_x'] = float(e.get('ScaleX', (base_s,))[0] or base_s)
        out['scale_y'] = float(e.get('ScaleY', (base_s,))[0] or base_s)
        out['scale_z'] = float(e.get('ScaleZ', (base_s,))[0] or base_s)
        out['rotate_x'] = float(e.get('RotateX', (0.0,))[0] or 0.0)
        out['rotate_y'] = float(e.get('RotateY', (0.0,))[0] or 0.0)
        out['rotate_z'] = float(e.get('RotateZ', (0.0,))[0] or 0.0)
        out['translate_x'] = float(e.get('TranslateX', (0.0,))[0] or 0.0)
        out['translate_y'] = float(e.get('TranslateY', (0.0,))[0] or 0.0)
        out['translate_z'] = float(e.get('TranslateZ', (0.0,))[0] or 0.0)
    return out


def build_visual_transform_struct(vt_dict):
    """Build an NWN:EE ``ObjectVisualTransform`` GFFStruct from *vt_dict*."""
    d = vt_dict or {}
    st = GFFStruct(0)
    sx = max(0.05, min(20.0, float(d.get('scale_x', 1.0))))
    sy = max(0.05, min(20.0, float(d.get('scale_y', 1.0))))
    sz = max(0.05, min(20.0, float(d.get('scale_z', 1.0))))
    st.add('Scale', (sx + sy + sz) / 3.0, 'FLOAT')
    st.add('ScaleX', sx, 'FLOAT')
    st.add('ScaleY', sy, 'FLOAT')
    st.add('ScaleZ', sz, 'FLOAT')
    st.add('RotateX', float(d.get('rotate_x', 0.0)) % 360.0, 'FLOAT')
    st.add('RotateY', float(d.get('rotate_y', 0.0)) % 360.0, 'FLOAT')
    st.add('RotateZ', float(d.get('rotate_z', 0.0)) % 360.0, 'FLOAT')
    st.add('TranslateX', float(d.get('translate_x', 0.0)), 'FLOAT')
    st.add('TranslateY', float(d.get('translate_y', 0.0)), 'FLOAT')
    st.add('TranslateZ', float(d.get('translate_z', 0.0)), 'FLOAT')
    return st


class EditVisualTransformCommand(Command):
    """Undoable edit of NWN:EE ``ObjectVisualTransform`` on a placed GIT object."""

    def __init__(self, git_gff, list_name, list_index, vt_dict):
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(int(list_index))))
        struct = resolve_node(git_gff, self._path).value
        self._had_field = 'ObjectVisualTransform' in struct.entries
        self._old_val = copy.deepcopy(struct.entries['ObjectVisualTransform']) if self._had_field else None
        self._new_struct = build_visual_transform_struct(vt_dict)
        self.affected_path = self._path
        self.label = 'Visual Transform {}[{}]'.format(list_name, list_index)

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        if 'ObjectVisualTransform' in struct.entries:
            struct.entries['ObjectVisualTransform'] = (
                copy.deepcopy(self._new_struct), struct.entries['ObjectVisualTransform'][1],
            )
        else:
            struct.add('ObjectVisualTransform', copy.deepcopy(self._new_struct), 'Struct')

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        if self._had_field:
            struct.entries['ObjectVisualTransform'] = copy.deepcopy(self._old_val)
        else:
            struct.entries.pop('ObjectVisualTransform', None)


class SetStartingLocationCommand(Command):
    """Update ``module.ifo`` starting area, coordinates, and facing."""

    def __init__(self, ifo_gff, area_resref, x, y, z, dir_x=0.0, dir_y=1.0):
        self._gff = ifo_gff
        self._updates = (
            ('Mod_Entry_Area', 'ResRef', str(area_resref)),
            ('Mod_Entry_X', 'FLOAT', float(x)),
            ('Mod_Entry_Y', 'FLOAT', float(y)),
            ('Mod_Entry_Z', 'FLOAT', float(z)),
            ('Mod_Entry_Dir_X', 'FLOAT', float(dir_x)),
            ('Mod_Entry_Dir_Y', 'FLOAT', float(dir_y)),
        )
        root = ifo_gff.getRoot()
        self._prev = {
            name: copy.deepcopy(root.entries[name]) if name in root.entries else None
            for name, _, _ in self._updates
        }
        self.label = 'Set Starting Location'

    def execute(self):
        root = self._gff.getRoot()
        for name, gff_type, val in self._updates:
            if name in root.entries:
                root.entries[name] = (val, root.entries[name][1])
            else:
                root.add(name, val, gff_type)

    def undo(self):
        root = self._gff.getRoot()
        for name, prev in self._prev.items():
            if prev is None:
                root.entries.pop(name, None)
            else:
                root.entries[name] = copy.deepcopy(prev)


class EditObjectGeometryCommand(Command):
    """Undoably replace the ``Geometry`` vertex list of a GIT trigger or encounter."""

    structural = True

    def __init__(self, git_gff, list_name, list_index, new_points):
        from neveredit.file.GFFFile import GFFStruct
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(int(list_index))))
        self._list_name = list_name
        struct = resolve_node(git_gff, self._path).value
        self._had_geom = 'Geometry' in struct.entries
        self._old_geom = copy.deepcopy(struct.entries['Geometry']) if self._had_geom else None
        is_trigger = list_name == 'TriggerList'
        fx, fy, fz = ('PointX', 'PointY', 'PointZ') if is_trigger else ('X', 'Y', 'Z')
        self._new_structs = []
        for idx, (px, py, pz) in enumerate(new_points):
            s = GFFStruct(idx)
            s.add(fx, float(px), 'FLOAT')
            s.add(fy, float(py), 'FLOAT')
            s.add(fz, float(pz), 'FLOAT')
            self._new_structs.append(s)
        self.affected_path = self._path
        self.label = 'Edit {}[{}] polygon'.format(list_name, list_index)

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        if 'Geometry' in struct.entries:
            struct.entries['Geometry'] = (copy.deepcopy(self._new_structs), struct.entries['Geometry'][1])
        else:
            struct.add('Geometry', copy.deepcopy(self._new_structs), 'List')

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        if not self._had_geom:
            struct.entries.pop('Geometry', None)
        else:
            struct.entries['Geometry'] = copy.deepcopy(self._old_geom)
