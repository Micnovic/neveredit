"""Dialog for editing a placed GIT object's instance properties from 3D view."""

import copy
import math
import wx

from neveredit.edit import Command, FieldStep, GFFPath, ListItemStep, normalize_loc_string, resolve_node
from neveredit.edit.area_commands import build_visual_transform_struct, read_visual_transform
from neveredit.file.GFFFile import GFFStruct


def read_var_table(struct):
    """Return list of ``(name, type_id, value_str)`` from a GFF struct's ``VarTable``."""
    out = []
    if struct is None or 'VarTable' not in struct.entries:
        return out
    for item in (struct.entries['VarTable'][0] or []):
        if not isinstance(item, GFFStruct):
            continue
        name = str(item.entries.get('Name', ('',))[0] or '')
        vtype = int(item.entries.get('Type', (1,))[0] or 1)
        val = item.entries.get('Value', ('',))[0]
        out.append((name, vtype, str(val if val is not None else '')))
    return out


def build_var_table(rows):
    """Build a GFF ``List`` of ``VarTable`` structs from ``(name, type_id, value_str)`` tuples."""
    out = []
    for name, vtype, val_str in (rows or ()):
        clean = str(name or '').strip()
        if not clean:
            continue
        vtype = int(vtype or 1)
        st = GFFStruct(0)
        st.add('Name', clean, 'CExoString')
        st.add('Type', vtype, 'DWORD')
        if vtype == 1:
            try:
                st.add('Value', int(float(val_str)), 'INT')
            except Exception:
                st.add('Value', 0, 'INT')
        elif vtype == 2:
            try:
                st.add('Value', float(val_str), 'FLOAT')
            except Exception:
                st.add('Value', 0.0, 'FLOAT')
        else:
            st.add('Value', str(val_str or ''), 'CExoString')
        out.append(st)
    return out


class _VarTableTab(wx.Panel):
    """Reusable dialog tab for editing a GFF struct's ``VarTable``."""

    _TYPE_LABELS = {1: 'int', 2: 'float', 3: 'string'}

    def __init__(self, parent, struct):
        super().__init__(parent)
        self._rows = list(read_var_table(struct))
        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Name', width=160)
        self.list_ctrl.InsertColumn(1, 'Type', width=65)
        self.list_ctrl.InsertColumn(2, 'Value', width=170)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        for label, fn in (('Add', self._on_add), ('Edit', self._on_edit), ('Delete', self._on_delete)):
            b = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, fn)
            btn_row.Add(b, 0, wx.RIGHT, 6)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self._refresh()

    def get_rows(self):
        return list(self._rows)

    def _refresh(self):
        self.list_ctrl.DeleteAllItems()
        for name, vtype, val in self._rows:
            idx = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), name)
            self.list_ctrl.SetItem(idx, 1, self._TYPE_LABELS.get(vtype, 'string'))
            self.list_ctrl.SetItem(idx, 2, str(val))

    def _prompt(self, name='', vtype=1, val=''):
        dlg = wx.Dialog(self, -1, 'Local Variable', size=(330, 185))
        nctrl = wx.TextCtrl(dlg, -1, name)
        tctrl = wx.Choice(dlg, -1, choices=['int', 'float', 'string'])
        tctrl.SetSelection(max(0, min(2, int(vtype) - 1)))
        vctrl = wx.TextCtrl(dlg, -1, str(val))
        g = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        g.AddGrowableCol(1, 1)
        for lbl, ctrl in (('Name:', nctrl), ('Type:', tctrl), ('Value:', vctrl)):
            g.Add(wx.StaticText(dlg, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctrl, 1, wx.EXPAND)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(g, 1, wx.EXPAND | wx.ALL, 10)
        s.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dlg.SetSizer(s)
        res = None
        if dlg.ShowModal() == wx.ID_OK:
            nm = nctrl.GetValue().strip()
            if nm:
                res = (nm, tctrl.GetSelection() + 1, vctrl.GetValue())
        dlg.Destroy()
        return res

    def _on_add(self, _e):
        row = self._prompt()
        if row is not None:
            self._rows.append(row)
            self._refresh()

    def _on_edit(self, _e):
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self._rows):
            row = self._prompt(*self._rows[sel])
            if row is not None:
                self._rows[sel] = row
                self._refresh()

    def _on_delete(self, _e):
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self._rows):
            self._rows.pop(sel)
            self._refresh()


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
        self._has_trap = list_name in ('Door List', 'Placeable List', 'TriggerList')

        self.notebook = wx.Notebook(self, -1)
        gen_panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(gen_panel, -1, 'Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tag_ctrl = wx.TextCtrl(gen_panel, -1, str(self._val('Tag', '')))
        grid.Add(self.tag_ctrl, 1, wx.EXPAND)

        self._name_field = 'LocalizedName' if 'LocalizedName' in entries else (
            'LocName' if 'LocName' in entries else None
        )
        self.name_ctrl = None
        if self._name_field is not None:
            grid.Add(wx.StaticText(gen_panel, -1, 'Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
            _sr, pairs = normalize_loc_string(entries[self._name_field][0])
            txt = dict(pairs).get(0, pairs[0][1] if pairs else '')
            self.name_ctrl = wx.TextCtrl(gen_panel, -1, txt)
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

        self.x_ctrl = wx.TextCtrl(gen_panel, -1, '{:.3f}'.format(px))
        self.y_ctrl = wx.TextCtrl(gen_panel, -1, '{:.3f}'.format(py))
        self.z_ctrl = wx.TextCtrl(gen_panel, -1, '{:.3f}'.format(pz))
        self.bearing_ctrl = wx.TextCtrl(gen_panel, -1, '{:.1f}'.format(bearing_deg))
        self.scale_ctrl = wx.TextCtrl(gen_panel, -1, '{:.3f}'.format(scale))

        for label, ctrl in (
            ('Position X:', self.x_ctrl),
            ('Position Y:', self.y_ctrl),
            ('Position Z:', self.z_ctrl),
            ('Bearing (deg):', self.bearing_ctrl),
            ('Scale (NWN:EE):', self.scale_ctrl),
        ):
            grid.Add(wx.StaticText(gen_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.linked_to_ctrl = None
        self.linked_flags_ctrl = None
        if self._has_transition:
            grid.Add(wx.StaticText(gen_panel, -1, 'Transition Target Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_to_ctrl = wx.TextCtrl(gen_panel, -1, str(self._val('LinkedTo', '')))
            grid.Add(self.linked_to_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(gen_panel, -1, 'Transition Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_flags_ctrl = wx.Choice(gen_panel, -1, choices=['None (0)', 'Door (1)', 'Waypoint (2)'])
            flag_val = int(self._val('LinkedToFlags', 0) or 0)
            self.linked_flags_ctrl.SetSelection(max(0, min(2, flag_val)))
            grid.Add(self.linked_flags_ctrl, 1, wx.EXPAND)

        self.sound_active_cb = None
        self.sound_min_ctrl = None
        self.sound_max_ctrl = None
        self.sound_vol_ctrl = None
        if self._is_sound:
            grid.Add(wx.StaticText(gen_panel, -1, 'Sound Active:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_active_cb = wx.CheckBox(gen_panel, -1, '')
            self.sound_active_cb.SetValue(bool(int(self._val('Active', 1) or 0)))
            grid.Add(self.sound_active_cb, 0)

            grid.Add(wx.StaticText(gen_panel, -1, 'Min Distance:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_min_ctrl = wx.TextCtrl(gen_panel, -1, '{:.2f}'.format(float(self._val('MinDistance', 1.0) or 1.0)))
            grid.Add(self.sound_min_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(gen_panel, -1, 'Max Distance:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_max_ctrl = wx.TextCtrl(gen_panel, -1, '{:.2f}'.format(float(self._val('MaxDistance', 10.0) or 10.0)))
            grid.Add(self.sound_max_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(gen_panel, -1, 'Volume (0-127):'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.sound_vol_ctrl = wx.SpinCtrl(
                gen_panel, -1, min=0, max=127,
                initial=max(0, min(127, int(self._val('Volume', 127) or 0))),
            )
            grid.Add(self.sound_vol_ctrl, 0)

        gen_sizer = wx.BoxSizer(wx.VERTICAL)
        gen_sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        gen_panel.SetSizer(gen_sizer)
        self.notebook.AddPage(gen_panel, 'General')

        self.trap_cbs = {}
        self.trap_nums = {}
        self.trap_scripts = {}
        if self._has_trap:
            trap_panel = wx.Panel(self.notebook)
            tgrid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
            tgrid.AddGrowableCol(1, 1)
            for field, label in (
                ('TrapFlag', 'Trapped'),
                ('TrapDetectable', 'Trap Detectable'),
                ('TrapDisarmable', 'Trap Disarmable'),
                ('TrapOneShot', 'Trap One-Shot'),
            ):
                cb = wx.CheckBox(trap_panel, -1, label)
                cb.SetValue(bool(int(self._val(field, 0) or 0)))
                tgrid.Add(wx.StaticText(trap_panel, -1, ''), 0)
                tgrid.Add(cb, 0)
                self.trap_cbs[field] = cb
            for field, label in (
                ('TrapType', 'Trap Type ID:'),
                ('TrapDetectDC', 'Trap Detect DC:'),
                ('DisarmDC', 'Trap Disarm DC:'),
            ):
                tgrid.Add(wx.StaticText(trap_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
                sp = wx.SpinCtrl(
                    trap_panel, -1, min=0, max=255,
                    initial=max(0, min(255, int(self._val(field, 0) or 0))),
                )
                tgrid.Add(sp, 0)
                self.trap_nums[field] = sp
            for field, label in (
                ('OnDisarm', 'OnDisarm Script:'),
                ('OnTrapTriggered', 'OnTrapTriggered Script:'),
            ):
                tgrid.Add(wx.StaticText(trap_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
                tc = wx.TextCtrl(trap_panel, -1, str(self._val(field, '')))
                tgrid.Add(tc, 1, wx.EXPAND)
                self.trap_scripts[field] = tc
            tsizer = wx.BoxSizer(wx.VERTICAL)
            tsizer.Add(tgrid, 0, wx.EXPAND | wx.ALL, 10)
            trap_panel.SetSizer(tsizer)
            self.notebook.AddPage(trap_panel, 'Trap')

        self.var_tab = _VarTableTab(self.notebook, self._struct)
        self.notebook.AddPage(self.var_tab, 'Variables')

        vt_panel = wx.Panel(self.notebook)
        vt_grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        vt_grid.AddGrowableCol(1, 1)
        vt_data = read_visual_transform(self._struct)
        self.vt_ctrls = {}
        for key, label in (
            ('scale_x', 'Scale X:'), ('scale_y', 'Scale Y:'), ('scale_z', 'Scale Z:'),
            ('rotate_x', 'Rotate X (deg):'), ('rotate_y', 'Rotate Y (deg):'), ('rotate_z', 'Rotate Z (deg):'),
            ('translate_x', 'Translate X:'), ('translate_y', 'Translate Y:'), ('translate_z', 'Translate Z:'),
        ):
            vt_grid.Add(wx.StaticText(vt_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            tc = wx.TextCtrl(vt_panel, -1, '{:.3f}'.format(vt_data[key]))
            vt_grid.Add(tc, 1, wx.EXPAND)
            self.vt_ctrls[key] = tc
        vt_sizer = wx.BoxSizer(wx.VERTICAL)
        vt_sizer.Add(vt_grid, 0, wx.EXPAND | wx.ALL, 10)
        vt_panel.SetSizer(vt_sizer)
        self.notebook.AddPage(vt_panel, 'Visual Transform (EE)')

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 8)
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

        if self._has_trap:
            for field, cb in self.trap_cbs.items():
                updates.append((field, 'BYTE', 1 if cb.GetValue() else 0))
            for field, sp in self.trap_nums.items():
                updates.append((field, 'BYTE', int(sp.GetValue())))
            for field, tc in self.trap_scripts.items():
                updates.append((field, 'ResRef', tc.GetValue().strip()))

        updates.append(('VarTable', 'List', build_var_table(self.var_tab.get_rows())))
        vt_out = {k: float(tc.GetValue()) for k, tc in self.vt_ctrls.items()}
        if (
            any(abs(vt_out[k] - 1.0) > 1e-4 for k in ('scale_x', 'scale_y', 'scale_z'))
            or any(abs(vt_out[k]) > 1e-4 for k in ('rotate_x', 'rotate_y', 'rotate_z', 'translate_x', 'translate_y', 'translate_z'))
            or 'ObjectVisualTransform' in self._struct.entries
        ):
            updates.append(('ObjectVisualTransform', 'Struct', build_visual_transform_struct(vt_out)))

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
