"""Dialog for editing a placed GIT object's instance properties from 3D view."""

import copy
import math
import wx

from neveredit.edit import Command, FieldStep, GFFPath, ListItemStep, normalize_loc_string, resolve_node


class EditInstancePropertiesCommand(Command):
    """Atomically apply edited fields to a GIT instance struct with Undo/Redo."""

    def __init__(self, git_gff, list_name, list_index, updates):
        self._gff = git_gff
        self._path = GFFPath((FieldStep(list_name), ListItemStep(int(list_index))))
        self._updates = list(updates)
        struct = resolve_node(git_gff, self._path).value
        self._prev = {
            name: copy.deepcopy(struct.entries[name]) if name in struct.entries else None
            for name, _, _ in self._updates
        }
        self.affected_path = self._path
        self.label = 'Edit {}[{}] properties'.format(list_name, list_index)

    def execute(self):
        struct = resolve_node(self._gff, self._path).value
        for name, gff_type, val in self._updates:
            if name in struct.entries:
                struct.entries[name] = (copy.deepcopy(val), struct.entries[name][1])
            else:
                struct.add(name, copy.deepcopy(val), gff_type)

    def undo(self):
        struct = resolve_node(self._gff, self._path).value
        for name, prev in self._prev.items():
            if prev is None:
                struct.entries.pop(name, None)
            else:
                struct.entries[name] = copy.deepcopy(prev)


class InstancePropertiesDialog(wx.Dialog):
    """Modal editor for a placed GIT object instance (transform, transition, sound)."""

    def __init__(self, parent, git_gff, list_name, list_index, workspace=None, git_key=None):
        super().__init__(
            parent, -1, 'Instance Properties',
            size=(440, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.git_gff = git_gff
        self.list_name = list_name
        self.list_index = int(list_index)
        self.workspace = workspace
        self.git_key = git_key

        path = GFFPath((FieldStep(list_name), ListItemStep(self.list_index)))
        self._struct = resolve_node(git_gff, path).value
        entries = self._struct.entries

        self._pos_fields = (
            ('PositionX', 'PositionY', 'PositionZ')
            if ('PositionX' in entries or 'PositionY' in entries)
            else ('XPosition', 'YPosition', 'ZPosition')
        )
        self._use_xy_ori = 'XOrientation' in entries or 'YOrientation' in entries
        self._has_transition = list_name in ('Door List', 'TriggerList')
        self._is_sound = list_name == 'SoundList'

        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, -1, 'Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tag_ctrl = wx.TextCtrl(self, -1, str(self._val('Tag', '')))
        grid.Add(self.tag_ctrl, 1, wx.EXPAND)

        self._name_field = 'LocalizedName' if 'LocalizedName' in entries else (
            'LocName' if 'LocName' in entries else None
        )
        self.name_ctrl = None
        if self._name_field is not None:
            grid.Add(wx.StaticText(self, -1, 'Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
            _sr, pairs = normalize_loc_string(entries[self._name_field][0])
            txt = dict(pairs).get(0, pairs[0][1] if pairs else '')
            self.name_ctrl = wx.TextCtrl(self, -1, txt)
            grid.Add(self.name_ctrl, 1, wx.EXPAND)

        px = float(self._val(self._pos_fields[0], 0.0) or 0.0)
        py = float(self._val(self._pos_fields[1], 0.0) or 0.0)
        pz = float(self._val(self._pos_fields[2], 0.0) or 0.0)
        if self._use_xy_ori:
            ox = float(self._val('XOrientation', 1.0) or 1.0)
            oy = float(self._val('YOrientation', 0.0) or 0.0)
            bearing_deg = math.degrees(math.atan2(oy, ox)) % 360.0
        else:
            bearing_deg = math.degrees(float(self._val('Bearing', 0.0) or 0.0)) % 360.0
        scale = float(self._val('Scale', 1.0) or 1.0)

        self.x_ctrl = wx.TextCtrl(self, -1, '{:.3f}'.format(px))
        self.y_ctrl = wx.TextCtrl(self, -1, '{:.3f}'.format(py))
        self.z_ctrl = wx.TextCtrl(self, -1, '{:.3f}'.format(pz))
        self.bearing_ctrl = wx.TextCtrl(self, -1, '{:.1f}'.format(bearing_deg))
        self.scale_ctrl = wx.TextCtrl(self, -1, '{:.3f}'.format(scale))

        for label, ctrl in (
            ('Position X:', self.x_ctrl),
            ('Position Y:', self.y_ctrl),
            ('Position Z:', self.z_ctrl),
            ('Bearing (deg):', self.bearing_ctrl),
            ('Scale (NWN:EE):', self.scale_ctrl),
        ):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.linked_to_ctrl = None
        self.linked_flags_ctrl = None
        if self._has_transition:
            grid.Add(wx.StaticText(self, -1, 'Transition Target Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_to_ctrl = wx.TextCtrl(self, -1, str(self._val('LinkedTo', '')))
            grid.Add(self.linked_to_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(self, -1, 'Transition Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_flags_ctrl = wx.Choice(self, -1, choices=['None (0)', 'Door (1)', 'Waypoint (2)'])
            flag_val = int(self._val('LinkedToFlags', 0) or 0)
            self.linked_flags_ctrl.SetSelection(max(0, min(2, flag_val)))
            grid.Add(self.linked_flags_ctrl, 1, wx.EXPAND)

        self.sound_active_cb = None
        self.sound_min_ctrl = None
        self.sound_max_ctrl = None
        self.sound_vol_ctrl = None
        if self._is_sound:
            grid.Add(wx.StaticText(self, -1, 'Sound Active:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_active_cb = wx.CheckBox(self, -1, '')
            self.sound_active_cb.SetValue(bool(int(self._val('Active', 1) or 0)))
            grid.Add(self.sound_active_cb, 0)

            grid.Add(wx.StaticText(self, -1, 'Min Distance:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_min_ctrl = wx.TextCtrl(self, -1, '{:.2f}'.format(float(self._val('MinDistance', 1.0) or 1.0)))
            grid.Add(self.sound_min_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(self, -1, 'Max Distance:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_max_ctrl = wx.TextCtrl(self, -1, '{:.2f}'.format(float(self._val('MaxDistance', 10.0) or 10.0)))
            grid.Add(self.sound_max_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(self, -1, 'Volume (0-127):'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_vol_ctrl = wx.SpinCtrl(
                self, -1, min=0, max=127,
                initial=max(0, min(127, int(self._val('Volume', 127) or 0))),
            )
            grid.Add(self.sound_vol_ctrl, 0)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _val(self, name, default=None):
        if name in self._struct.entries:
            return self._struct.entries[name][0]
        return default

    def apply_changes(self):
        updates = [
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            (self._pos_fields[0], 'FLOAT', float(self.x_ctrl.GetValue())),
            (self._pos_fields[1], 'FLOAT', float(self.y_ctrl.GetValue())),
            (self._pos_fields[2], 'FLOAT', float(self.z_ctrl.GetValue())),
            ('Scale', 'FLOAT', max(0.05, min(20.0, float(self.scale_ctrl.GetValue())))),
        ]
        rad = math.radians(float(self.bearing_ctrl.GetValue()) % 360.0)
        if self._use_xy_ori:
            updates.append(('XOrientation', 'FLOAT', math.cos(rad)))
            updates.append(('YOrientation', 'FLOAT', math.sin(rad)))
        else:
            updates.append(('Bearing', 'FLOAT', rad))

        if self._name_field is not None and self.name_ctrl is not None:
            strref, pairs = normalize_loc_string(self._struct.entries[self._name_field][0])
            mapping = dict(pairs)
            mapping[0] = self.name_ctrl.GetValue()
            updates.append((
                self._name_field, 'CExoLocString',
                normalize_loc_string((strref, sorted(mapping.items()))),
            ))

        if self._has_transition:
            updates.append(('LinkedTo', 'CExoString', self.linked_to_ctrl.GetValue().strip()))
            updates.append(('LinkedToFlags', 'BYTE', int(self.linked_flags_ctrl.GetSelection())))

        if self._is_sound:
            updates.append(('Active', 'BYTE', 1 if self.sound_active_cb.GetValue() else 0))
            updates.append(('MinDistance', 'FLOAT', max(0.0, float(self.sound_min_ctrl.GetValue()))))
            updates.append(('MaxDistance', 'FLOAT', max(0.0, float(self.sound_max_ctrl.GetValue()))))
            updates.append(('Volume', 'BYTE', int(self.sound_vol_ctrl.GetValue())))

        cmd = EditInstancePropertiesCommand(self.git_gff, self.list_name, self.list_index, updates)
        if self.workspace is not None and self.git_key is not None:
            self.workspace.execute_command(self.git_key, cmd, source=self)
        else:
            cmd.execute()
        return cmd

    def _on_ok(self, _event):
        try:
            self.apply_changes()
        except Exception as exc:
            wx.MessageBox(str(exc), 'Invalid Value', wx.OK | wx.ICON_ERROR, self)
            return
        self.EndModal(wx.ID_OK)
