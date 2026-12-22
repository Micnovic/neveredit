"""Dialog for editing a placed GIT object's instance properties from 3D view."""

import copy
import math
import wx

from neveredit.edit import Command, FieldStep, GFFPath, ListItemStep, normalize_loc_string, resolve_node
from neveredit.edit.area_commands import build_visual_transform_struct, read_visual_transform
from neveredit.file.GFFFile import GFFStruct


INSTANCE_SCRIPT_HOOKS = {
    'Creature List': (
        ('ScriptAttacked', 'OnPhysicalAttacked'),
        ('ScriptDamaged', 'OnDamaged'),
        ('ScriptDeath', 'OnDeath'),
        ('ScriptDialogue', 'OnConversation'),
        ('ScriptDisturbed', 'OnDisturbed'),
        ('ScriptEndRound', 'OnEndCombatRound'),
        ('ScriptHeartbeat', 'OnHeartbeat'),
        ('ScriptOnBlocked', 'OnBlocked'),
        ('ScriptOnNotice', 'OnPerception'),
        ('ScriptRested', 'OnRested'),
        ('ScriptSpawn', 'OnSpawn'),
        ('ScriptSpellAt', 'OnSpellCastAt'),
        ('ScriptUserDefine', 'OnUserDefined'),
    ),
    'Placeable List': (
        ('OnClosed', 'OnClosed'),
        ('OnDamaged', 'OnDamaged'),
        ('OnDeath', 'OnDeath'),
        ('OnDisarm', 'OnDisarm'),
        ('OnHeartbeat', 'OnHeartbeat'),
        ('OnInvDisturbed', 'OnDisturbed'),
        ('OnLock', 'OnLock'),
        ('OnMeleeAttacked', 'OnPhysicalAttacked'),
        ('OnOpen', 'OnOpen'),
        ('OnSpellCastAt', 'OnSpellCastAt'),
        ('OnTrapTriggered', 'OnTrapTriggered'),
        ('OnUnlock', 'OnUnlock'),
        ('OnUsed', 'OnUsed'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'Door List': (
        ('OnClick', 'OnAreaTransitionClick'),
        ('OnClosed', 'OnClosed'),
        ('OnDamaged', 'OnDamaged'),
        ('OnDeath', 'OnDeath'),
        ('OnDisarm', 'OnDisarm'),
        ('OnFailToOpen', 'OnFailToOpen'),
        ('OnHeartbeat', 'OnHeartbeat'),
        ('OnLock', 'OnLock'),
        ('OnMeleeAttacked', 'OnPhysicalAttacked'),
        ('OnOpen', 'OnOpen'),
        ('OnSpellCastAt', 'OnSpellCastAt'),
        ('OnTrapTriggered', 'OnTrapTriggered'),
        ('OnUnlock', 'OnUnlock'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'TriggerList': (
        ('ScriptOnEnter', 'OnEnter'),
        ('ScriptOnExit', 'OnExit'),
        ('ScriptHeartbeat', 'OnHeartbeat'),
        ('ScriptUserDefine', 'OnUserDefined'),
        ('OnClick', 'OnClick'),
        ('OnDisarm', 'OnDisarm'),
        ('OnTrapTriggered', 'OnTrapTriggered'),
    ),
    'Encounter List': (
        ('OnEntered', 'OnEnter'),
        ('OnExit', 'OnExit'),
        ('OnExhausted', 'OnExhausted'),
        ('OnHeartbeat', 'OnHeartbeat'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'StoreList': (
        ('OnOpenStore', 'OnOpenStore'),
        ('OnStoreClosed', 'OnStoreClosed'),
    ),
}


def read_instance_inventory(struct):
    """Return ``[(resref, dropable, pickpocketable), ...]`` from an instance's ``ItemList``."""
    out = []
    if struct is None or 'ItemList' not in struct.entries:
        return out
    for item in (struct.entries['ItemList'][0] or []):
        if not isinstance(item, GFFStruct):
            continue
        resref = str(item.entries.get('InventoryRes', ('',))[0] or '').strip().lower()
        dropable = bool(int(item.entries.get('Dropable', (1,))[0] or 0))
        pick = bool(int(item.entries.get('Pickpocketable', (0,))[0] or 0))
        if resref:
            out.append((resref, dropable, pick))
    return out


def build_instance_inventory(rows):
    """Build a GFF ``List`` of ``ItemList`` structs from ``(resref, dropable, pickpocketable)``."""
    out = []
    for idx, (resref, dropable, pick) in enumerate(rows or ()):
        clean = str(resref or '').strip().lower()[:16]
        if not clean:
            continue
        st = GFFStruct(idx)
        st.add('InventoryRes', clean, 'ResRef')
        st.add('Repos_PosX', idx % 10, 'WORD')
        st.add('Repos_Posy', idx // 10, 'WORD')
        st.add('Dropable', 1 if dropable else 0, 'BYTE')
        st.add('Pickpocketable', 1 if pick else 0, 'BYTE')
        out.append(st)
    return out


def read_encounter_spawn_points(struct):
    """Return ``[(x, y, z, orientation), ...]`` from an Encounter's ``SpawnPointList``."""
    out = []
    if struct is None or 'SpawnPointList' not in struct.entries:
        return out
    for sp in (struct.entries['SpawnPointList'][0] or []):
        if not isinstance(sp, GFFStruct):
            continue
        x = float(sp.entries.get('X', (0.0,))[0] or 0.0)
        y = float(sp.entries.get('Y', (0.0,))[0] or 0.0)
        z = float(sp.entries.get('Z', (0.0,))[0] or 0.0)
        ori = float(sp.entries.get('Orientation', (0.0,))[0] or 0.0)
        out.append((x, y, z, ori))
    return out


def build_encounter_spawn_points(rows):
    """Build ``SpawnPointList`` GFF structs from ``(x, y, z, orientation)`` tuples."""
    out = []
    for idx, (x, y, z, ori) in enumerate(rows or ()):
        st = GFFStruct(2)
        st.add('X', float(x), 'FLOAT')
        st.add('Y', float(y), 'FLOAT')
        st.add('Z', float(z), 'FLOAT')
        st.add('Orientation', float(ori), 'FLOAT')
        out.append(st)
    return out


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


class _MultiRowNotebook(wx.Panel):
    """Simplebook with a multi-row wrapped tab bar (works natively on macOS)."""

    def __init__(self, parent):
        super().__init__(parent)
        self._bar = wx.WrapSizer(wx.HORIZONTAL)
        self._book = wx.Simplebook(self, -1)
        self._buttons = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self._bar, 0, wx.EXPAND | wx.BOTTOM, 4)
        sizer.Add(self._book, 1, wx.EXPAND)
        self.SetSizer(sizer)

    def AddPage(self, page, text, select=False):
        idx = self._book.GetPageCount()
        page.Reparent(self._book)
        self._book.AddPage(page, text, select=select)
        btn = wx.ToggleButton(self, -1, text, style=wx.BU_EXACTFIT)
        btn.Bind(wx.EVT_TOGGLEBUTTON, lambda _e, i=idx: self.SetSelection(i))
        self._bar.Add(btn, 0, wx.ALL, 2)
        self._buttons.append(btn)
        if idx == 0 or select:
            self.SetSelection(idx)
        self.Layout()
        return True

    def SetSelection(self, idx):
        if 0 <= idx < self._book.GetPageCount():
            self._book.SetSelection(idx)
            for i, b in enumerate(self._buttons):
                b.SetValue(i == idx)
        return idx

    def GetSelection(self):
        return self._book.GetSelection()

    def GetPageCount(self):
        return self._book.GetPageCount()

    def GetPageText(self, idx):
        return self._book.GetPageText(idx)

    def GetPage(self, idx):
        return self._book.GetPage(idx)


class InstancePropertiesView(wx.Panel):
    """Reusable editor panel for a placed GIT object instance (shared by Dialog & Inspector)."""

    def __init__(self, parent, git_gff, list_name, list_index, workspace=None, git_key=None,
                 multi_row_tabs=False, auto_apply=False, resources=None):
        super().__init__(parent)
        self.git_gff = git_gff
        self.list_name = list_name
        self.list_index = int(list_index)
        self.workspace = workspace
        self.git_key = git_key
        self.resources = resources
        self._auto_apply = bool(auto_apply)
        self._dirty = False
        self._applying = False
        self._apply_pending = False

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

        self.notebook = _MultiRowNotebook(self) if multi_row_tabs else wx.Notebook(self, -1)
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

        # Aurora-parity per-type Flags / Locks / Behavior tab
        self._extra_cbs = {}
        self._extra_nums = {}
        self._extra_factions = {}
        self._extra_texts = {}
        self._extra_locs = {}
        self._build_type_details_tab()

        # Scripts tab (all Aurora event hooks for this instance type)
        self._script_ctrls = {}
        self._script_browse_btns = {}
        self._script_btns = {}
        hooks = INSTANCE_SCRIPT_HOOKS.get(list_name, ())
        if hooks:
            sc_panel = wx.ScrolledWindow(self.notebook)
            sc_panel.SetScrollRate(0, 12)
            sc_grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=6)
            sc_grid.AddGrowableCol(1, 1)
            folder_bmp = wx.ArtProvider.GetBitmap(wx.ART_FOLDER, wx.ART_BUTTON, (16, 16))
            for field, label in hooks:
                sc_grid.Add(wx.StaticText(sc_panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
                tc = wx.TextCtrl(sc_panel, -1, str(self._val(field, '') or ''))
                sc_grid.Add(tc, 1, wx.EXPAND)
                browse_btn = wx.BitmapButton(sc_panel, -1, folder_bmp)
                browse_btn.SetToolTip('Choose script...')
                browse_btn.Bind(wx.EVT_BUTTON, lambda _e, c=tc: self._on_browse_script(c))
                sc_grid.Add(browse_btn, 0, wx.ALIGN_CENTER_VERTICAL)
                btn = wx.Button(sc_panel, -1, '\u2192', style=wx.BU_EXACTFIT)
                btn.SetToolTip('Open script in new tab (or create if missing)')
                btn.Bind(wx.EVT_BUTTON, lambda _e, c=tc: self._on_open_or_create_script(c))
                sc_grid.Add(btn, 0, wx.ALIGN_CENTER_VERTICAL)
                self._script_ctrls[field] = tc
                self._script_browse_btns[field] = browse_btn
                self._script_btns[field] = btn
            sc_sizer = wx.BoxSizer(wx.VERTICAL)
            sc_sizer.Add(sc_grid, 1, wx.EXPAND | wx.ALL, 10)
            sc_panel.SetSizer(sc_sizer)
            self.notebook.AddPage(sc_panel, 'Scripts')

        # Inventory tab (Creature & Placeable instances)
        self._inv_rows = None
        if list_name in ('Creature List', 'Placeable List'):
            self._build_inventory_tab()

        # Spawn Points tab (Encounter instances)
        self._spawn_rows = None
        if list_name == 'Encounter List':
            self._build_spawn_points_tab()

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

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.notebook, 1, wx.EXPAND)
        self.SetSizer(sizer)
        if self._auto_apply:
            self._bind_auto_apply(self)
        self._workspace_listener = None
        if self.workspace is not None and self._extra_factions:
            self._workspace_listener = self._on_workspace_event
            self.workspace.subscribe(self._workspace_listener)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy_cleanup)

    def _on_destroy_cleanup(self, event):
        if event.GetEventObject() is self and self._workspace_listener is not None:
            if self.workspace is not None:
                self.workspace.unsubscribe(self._workspace_listener)
            self._workspace_listener = None
        event.Skip()

    def _get_resources(self):
        if self.resources is not None:
            return self.resources
        frame = self._find_main_frame()
        return frame.library if frame is not None else None

    def _faction_choices(self):
        from .blueprint_editor import collect_faction_choices
        return collect_faction_choices(self._get_resources(), workspace=self.workspace)

    def _on_workspace_event(self, event):
        if not self or not self._extra_factions:
            return
        if event.kind not in ('document_changed', 'reverted', 'resource_added', 'resource_deleted'):
            return
        key = getattr(event, 'key', None)
        if key is not None:
            parts = tuple(str(p).lower() for p in key) if isinstance(key, tuple) else (str(key).lower(),)
            if not any('fac' in p or 'repute' in p for p in parts):
                return
        self.refresh_faction_choices()

    def refresh_faction_choices(self):
        from .blueprint_editor import _parse_id_choice
        choices = self._faction_choices()
        for _field, (ch, _gff_type) in self._extra_factions.items():
            cur_id = _parse_id_choice(ch.GetStringSelection(), 0)
            item_choices = list(choices)
            sel_idx = next(
                (i for i, c in enumerate(item_choices) if _parse_id_choice(c, -1) == cur_id),
                -1,
            )
            if sel_idx < 0:
                item_choices.append('{}: Faction {}'.format(cur_id, cur_id))
                sel_idx = len(item_choices) - 1
            ch.SetItems(item_choices)
            ch.SetSelection(sel_idx)

    def _find_main_frame(self):
        win = self
        while win is not None:
            if hasattr(win, 'library') and hasattr(win, '_open_resource_entry'):
                return win
            win = win.GetParent()
        return None

    def _on_browse_script(self, text_ctrl):
        from .script_picker_dialog import ScriptPickerDialog
        frame = self._find_main_frame()
        library = frame.library if frame is not None else None
        initial = str(text_ctrl.GetValue() or '').strip()
        dlg = ScriptPickerDialog(self, library=library, initial_script=initial)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                selected = dlg.get_selected_script()
                if selected:
                    clean = selected[:16]
                    text_ctrl.SetValue(clean)
                    if self._auto_apply:
                        self._dirty = True
                        self._run_deferred_auto_apply()
                    if frame is not None and library is not None:
                        entry = library.find_entry(clean, 'NSS') or library.find_entry(clean, 'NCS')
                        if entry is not None:
                            frame._open_resource_entry(entry, new_tab=True)
        finally:
            dlg.Destroy()

    def _on_open_or_create_script(self, text_ctrl):
        raw = str(text_ctrl.GetValue() or '').strip()
        if not raw:
            return
        clean = raw.lower()
        if clean.endswith('.nss'):
            clean = clean[:-4]
        clean = clean[:16]
        if not clean:
            return
        frame = self._find_main_frame()
        if frame is None or frame.library is None:
            return
        entry = frame.library.find_entry(clean, 'NSS')
        if entry is None:
            res = wx.MessageBox(
                'Script not found. Create?',
                'Script Not Found',
                wx.OK | wx.CANCEL | wx.ICON_QUESTION,
                self,
            )
            if res != wx.OK:
                return
            try:
                entry = frame.library.add_module_resource(
                    clean, 'NSS', b'void main()\n{\n    \n}\n', source=self,
                )
            except Exception as exc:
                wx.MessageBox(str(exc), 'Create Script Error', wx.OK | wx.ICON_ERROR, self)
                return
        if entry is not None:
            frame._open_resource_entry(entry, new_tab=True)

    def _bind_auto_apply(self, root):
        for child in root.GetChildren():
            if isinstance(child, wx.TextCtrl) and not (child.GetWindowStyleFlag() & wx.TE_READONLY):
                child.SetWindowStyleFlag(child.GetWindowStyleFlag() | wx.TE_PROCESS_ENTER)
                child.Bind(wx.EVT_TEXT, self._on_mark_dirty)
                child.Bind(wx.EVT_TEXT_ENTER, self._on_auto_apply)
                child.Bind(wx.EVT_KILL_FOCUS, self._on_auto_apply_blur)
            elif isinstance(child, wx.CheckBox):
                child.Bind(wx.EVT_CHECKBOX, self._on_auto_apply_immediate)
            elif isinstance(child, wx.Choice):
                child.Bind(wx.EVT_CHOICE, self._on_auto_apply_immediate)
            elif isinstance(child, wx.SpinCtrl):
                child.Bind(wx.EVT_SPINCTRL, self._on_auto_apply_immediate)
            self._bind_auto_apply(child)

    def _on_mark_dirty(self, event):
        self._dirty = True
        event.Skip()

    def _schedule_auto_apply(self):
        if not self._dirty or self._apply_pending:
            return
        self._apply_pending = True
        wx.CallAfter(self._run_deferred_auto_apply)

    def _run_deferred_auto_apply(self):
        if not self:
            return
        self._apply_pending = False
        if not self._dirty:
            return
        self._dirty = False
        try:
            self._applying = True
            self.apply_changes()
        except Exception:
            pass
        finally:
            if self:
                self._applying = False

    def _on_auto_apply_immediate(self, event):
        self._dirty = True
        self._schedule_auto_apply()
        event.Skip()

    def _on_auto_apply(self, event):
        self._dirty = True
        self._schedule_auto_apply()
        event.Skip()

    def _on_auto_apply_blur(self, event):
        if self._dirty:
            self._schedule_auto_apply()
        event.Skip()

    def _val(self, name, default=None):
        if name in self._struct.entries:
            return self._struct.entries[name][0]
        return default

    def _loc_text(self, field):
        if field not in self._struct.entries:
            return ''
        _sr, pairs = normalize_loc_string(self._struct.entries[field][0])
        return dict(pairs).get(0, pairs[0][1] if pairs else '')

    def _build_type_details_tab(self):
        panel = wx.ScrolledWindow(self.notebook)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        def add_cb(field, label, default=0):
            cb = wx.CheckBox(panel, -1, label)
            cb.SetValue(bool(int(self._val(field, default) or 0)))
            grid.Add(wx.StaticText(panel, -1, ''), 0)
            grid.Add(cb, 0)
            self._extra_cbs[field] = cb

        def add_num(field, label, gff_type, lo, hi, default=0):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = int(self._val(field, default) or 0)
            sp = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=max(lo, min(hi, val)))
            grid.Add(sp, 0)
            self._extra_nums[field] = (sp, gff_type)

        def add_faction(field, label, gff_type, default=1):
            from .blueprint_editor import _parse_id_choice
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(0, int(self._val(field, default) or 0))
            choices = list(self._faction_choices())
            sel_idx = next(
                (i for i, c in enumerate(choices) if _parse_id_choice(c, -1) == val),
                -1,
            )
            if sel_idx < 0:
                choices.append('{}: Faction {}'.format(val, val))
                sel_idx = len(choices) - 1
            ch = wx.Choice(panel, -1, choices=choices)
            ch.SetSelection(sel_idx)
            grid.Add(ch, 1, wx.EXPAND)
            self._extra_factions[field] = (ch, gff_type)

        def add_txt(field, label, gff_type='CExoString', default=''):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            tc = wx.TextCtrl(panel, -1, str(self._val(field, default) or ''))
            grid.Add(tc, 1, wx.EXPAND)
            self._extra_texts[field] = (tc, gff_type)

        def add_loc(field, label):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            tc = wx.TextCtrl(panel, -1, self._loc_text(field))
            grid.Add(tc, 1, wx.EXPAND)
            self._extra_locs[field] = tc

        add_cb('Plot', 'Plot')
        add_txt('Comment', 'Comment:', 'CExoString')

        ln = self.list_name
        if ln == 'Creature List':
            add_loc('FirstName', 'First Name:')
            add_loc('LastName', 'Last Name:')
            add_txt('Conversation', 'Conversation:', 'ResRef')
            add_faction('FactionID', 'Faction:', 'WORD', 1)
            add_num('Appearance_Type', 'Appearance ID:', 'WORD', 0, 65535, 0)
            add_num('PortraitId', 'Portrait ID:', 'WORD', 0, 65535, 0)
            add_num('HitPoints', 'Hit Points:', 'SHORT', 1, 32767, 10)
            add_num('CurrentHitPoints', 'Current HP:', 'SHORT', 1, 32767, 10)
            add_num('MaxHitPoints', 'Max HP:', 'SHORT', 1, 32767, 10)
            add_txt('ChallengeRating', 'Challenge Rating:', 'FLOAT', '1.0')
            add_cb('IsImmortal', 'Immortal')
            add_cb('Disarmable', 'Disarmable')
            add_cb('Interruptable', 'Interruptable', 1)
            add_cb('NoPermDeath', 'No Perm Death')
            add_cb('Lootable', 'Lootable')
        elif ln in ('Placeable List', 'Door List'):
            add_txt('Conversation', 'Conversation:', 'ResRef')
            add_faction('Faction', 'Faction:', 'DWORD', 1)
            add_num('Appearance', 'Appearance ID:', 'DWORD', 0, 65535, 0)
            add_num('HP', 'Hit Points:', 'SHORT', 1, 32767, 15)
            add_num('CurrentHP', 'Current HP:', 'SHORT', 1, 32767, 15)
            add_num('Hardness', 'Hardness:', 'BYTE', 0, 255, 5)
            if ln == 'Placeable List':
                add_cb('Useable', 'Useable', 1)
                add_cb('HasInventory', 'Has Inventory')
                add_cb('Static', 'Static')
            else:
                add_num('AnimationState', 'Door State (0=Closed,1=Open1,2=Open2):', 'BYTE', 0, 2, 0)
            add_cb('Lockable', 'Lockable')
            add_cb('Locked', 'Locked')
            add_cb('KeyRequired', 'Key Required')
            add_cb('AutoRemoveKey', 'Auto-Remove Key')
            add_txt('KeyName', 'Key Tag:', 'CExoString')
            add_num('OpenLockDC', 'Open Lock DC:', 'BYTE', 0, 255, 18)
            add_num('CloseLockDC', 'Close Lock DC:', 'BYTE', 0, 255, 0)
        elif ln == 'StoreList':
            add_num('MarkUp', 'Mark Up (%):', 'INT', 0, 1000, 100)
            add_num('MarkDown', 'Mark Down (%):', 'INT', 0, 1000, 50)
            add_num('BM_MarkDown', 'Black Market Mark Down (%):', 'INT', 0, 1000, 25)
            add_num('IdentifyPrice', 'Identify Price:', 'INT', -1, 100000, 100)
            add_num('MaxBuyPrice', 'Max Buy Price:', 'INT', -1, 10000000, -1)
            add_num('StoreGold', 'Store Gold:', 'INT', -1, 10000000, -1)
            add_cb('BlackMarket', 'Black Market')
        elif ln == 'Encounter List':
            add_cb('Active', 'Active', 1)
            add_cb('Reset', 'Respawns / Reset')
            add_cb('PlayerOnly', 'Player Only', 1)
            add_num('Respawns', 'Respawns (-1=Inf):', 'INT', -1, 1000, 0)
            add_num('ResetTime', 'Reset Time (sec):', 'INT', 0, 86400, 1800)
            add_num('MaxCreatures', 'Max Creatures:', 'INT', 1, 100, 4)
            add_num('RecCreatures', 'Rec Creatures:', 'INT', 1, 100, 2)
            add_num('DifficultyIndex', 'Difficulty Index:', 'INT', 0, 10, 1)
            add_faction('Faction', 'Faction:', 'DWORD', 0)
        elif ln == 'WaypointList':
            add_cb('HasMapNote', 'Has Map Note')
            add_cb('MapNoteEnabled', 'Map Note Enabled')
            add_loc('MapNote', 'Map Note:')
        elif ln == 'List':
            add_num('StackSize', 'Stack Size:', 'WORD', 1, 999, 1)
            add_num('Charges', 'Charges:', 'BYTE', 0, 255, 0)
            add_num('AddCost', 'Additional Cost:', 'DWORD', 0, 10000000, 0)
            add_cb('Identified', 'Identified', 1)
            add_cb('Stolen', 'Stolen')
            add_cb('Dropable', 'Dropable', 1)
            add_cb('Cursed', 'Cursed')

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Properties')

    def _build_inventory_tab(self):
        panel = wx.Panel(self.notebook)
        self._inv_rows = list(read_instance_inventory(self._struct))
        self._inv_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self._inv_list.InsertColumn(0, 'Item ResRef', width=180)
        self._inv_list.InsertColumn(1, 'Dropable', width=80)
        self._inv_list.InsertColumn(2, 'Pickpocket', width=85)

        add_row = wx.BoxSizer(wx.HORIZONTAL)
        self._inv_res_ctrl = wx.TextCtrl(panel, -1, '')
        self._inv_res_ctrl.SetHint('item_resref')
        self._inv_drop_cb = wx.CheckBox(panel, -1, 'Drop')
        self._inv_drop_cb.SetValue(True)
        add_btn = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
        del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
        add_btn.Bind(wx.EVT_BUTTON, self._on_inv_add)
        del_btn.Bind(wx.EVT_BUTTON, self._on_inv_del)
        add_row.Add(self._inv_res_ctrl, 1, wx.RIGHT, 4)
        add_row.Add(self._inv_drop_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        add_row.Add(add_btn, 0, wx.RIGHT, 4)
        add_row.Add(del_btn, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self._inv_list, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(add_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        panel.SetSizer(sizer)
        self._refresh_inv_list()
        self.notebook.AddPage(panel, 'Inventory')

    def _refresh_inv_list(self):
        self._inv_list.DeleteAllItems()
        for resref, drop, pick in self._inv_rows:
            row = self._inv_list.InsertItem(self._inv_list.GetItemCount(), resref)
            self._inv_list.SetItem(row, 1, 'Yes' if drop else 'No')
            self._inv_list.SetItem(row, 2, 'Yes' if pick else 'No')

    def _on_inv_add(self, _e):
        res = self._inv_res_ctrl.GetValue().strip().lower()[:16]
        if not res:
            return
        self._inv_rows.append((res, bool(self._inv_drop_cb.GetValue()), False))
        self._inv_res_ctrl.SetValue('')
        self._refresh_inv_list()

    def _on_inv_del(self, _e):
        sel = self._inv_list.GetFirstSelected()
        if 0 <= sel < len(self._inv_rows):
            self._inv_rows.pop(sel)
            self._refresh_inv_list()

    def _build_spawn_points_tab(self):
        panel = wx.Panel(self.notebook)
        self._spawn_rows = list(read_encounter_spawn_points(self._struct))
        self._sp_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for col, (t, w) in enumerate((('#', 35), ('X', 80), ('Y', 80), ('Z', 70), ('Orientation', 85))):
            self._sp_list.InsertColumn(col, t, width=w)
        self._sp_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_sp_select)

        row = wx.BoxSizer(wx.HORIZONTAL)
        self._sp_x = wx.TextCtrl(panel, -1, '0.0', size=(60, -1))
        self._sp_y = wx.TextCtrl(panel, -1, '0.0', size=(60, -1))
        self._sp_z = wx.TextCtrl(panel, -1, '0.0', size=(55, -1))
        self._sp_o = wx.TextCtrl(panel, -1, '0.0', size=(55, -1))
        add_b = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
        upd_b = wx.Button(panel, -1, 'Update', style=wx.BU_EXACTFIT)
        del_b = wx.Button(panel, -1, 'Delete', style=wx.BU_EXACTFIT)
        add_b.Bind(wx.EVT_BUTTON, self._on_sp_add)
        upd_b.Bind(wx.EVT_BUTTON, self._on_sp_upd)
        del_b.Bind(wx.EVT_BUTTON, self._on_sp_del)
        for c in (self._sp_x, self._sp_y, self._sp_z, self._sp_o, add_b, upd_b, del_b):
            row.Add(c, 0, wx.RIGHT, 4)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self._sp_list, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        panel.SetSizer(sizer)
        self._refresh_sp_list()
        self.notebook.AddPage(panel, 'Spawn Points')

    def _refresh_sp_list(self):
        self._sp_list.DeleteAllItems()
        for i, (x, y, z, o) in enumerate(self._spawn_rows):
            r = self._sp_list.InsertItem(self._sp_list.GetItemCount(), str(i))
            self._sp_list.SetItem(r, 1, '{:.2f}'.format(x))
            self._sp_list.SetItem(r, 2, '{:.2f}'.format(y))
            self._sp_list.SetItem(r, 3, '{:.2f}'.format(z))
            self._sp_list.SetItem(r, 4, '{:.2f}'.format(o))

    def _on_sp_select(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self._spawn_rows):
            x, y, z, o = self._spawn_rows[idx]
            self._sp_x.SetValue('{:.2f}'.format(x))
            self._sp_y.SetValue('{:.2f}'.format(y))
            self._sp_z.SetValue('{:.2f}'.format(z))
            self._sp_o.SetValue('{:.2f}'.format(o))
        event.Skip()

    def _sp_vals(self):
        return (
            float(self._sp_x.GetValue() or 0.0),
            float(self._sp_y.GetValue() or 0.0),
            float(self._sp_z.GetValue() or 0.0),
            float(self._sp_o.GetValue() or 0.0),
        )

    def _on_sp_add(self, _e):
        self._spawn_rows.append(self._sp_vals())
        self._refresh_sp_list()

    def _on_sp_upd(self, _e):
        sel = self._sp_list.GetFirstSelected()
        if 0 <= sel < len(self._spawn_rows):
            self._spawn_rows[sel] = self._sp_vals()
            self._refresh_sp_list()

    def _on_sp_del(self, _e):
        sel = self._sp_list.GetFirstSelected()
        if 0 <= sel < len(self._spawn_rows):
            self._spawn_rows.pop(sel)
            self._refresh_sp_list()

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

        for field, cb in self._extra_cbs.items():
            updates.append((field, 'BYTE', 1 if cb.GetValue() else 0))
        for field, (sp, gff_type) in self._extra_nums.items():
            updates.append((field, gff_type, int(sp.GetValue())))
        if self._extra_factions:
            from .blueprint_editor import _parse_id_choice
            for field, (ch, gff_type) in self._extra_factions.items():
                updates.append((field, gff_type, max(0, _parse_id_choice(ch.GetStringSelection(), 0))))
        for field, (tc, gff_type) in self._extra_texts.items():
            raw = tc.GetValue().strip()
            if gff_type == 'FLOAT':
                updates.append((field, 'FLOAT', float(raw or 0.0)))
            else:
                updates.append((field, gff_type, raw))
        for field, tc in self._extra_locs.items():
            if field in self._struct.entries:
                strref, pairs = normalize_loc_string(self._struct.entries[field][0])
            else:
                strref, pairs = -1, []
            mapping = dict(pairs)
            mapping[0] = tc.GetValue()
            updates.append((field, 'CExoLocString', normalize_loc_string((strref, sorted(mapping.items())))))
        for field, tc in self._script_ctrls.items():
            updates.append((field, 'ResRef', tc.GetValue().strip()[:16]))
        if self._inv_rows is not None:
            updates.append(('ItemList', 'List', build_instance_inventory(self._inv_rows)))
        if self._spawn_rows is not None:
            updates.append(('SpawnPointList', 'List', build_encounter_spawn_points(self._spawn_rows)))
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


class InstancePropertiesDialog(wx.Dialog):
    """Modal dialog hosting :class:`InstancePropertiesView` with OK/Cancel buttons."""

    def __init__(self, parent, git_gff, list_name, list_index, workspace=None, git_key=None,
                 resources=None):
        super().__init__(
            parent, -1, 'Instance Properties',
            size=(440, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.view = InstancePropertiesView(
            self, git_gff, list_name, list_index,
            workspace=workspace, git_key=git_key,
            multi_row_tabs=False, auto_apply=False,
            resources=resources,
        )
        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.view, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def __getattr__(self, name):
        view = self.__dict__.get('view')
        if view is not None:
            return getattr(view, name)
        raise AttributeError(name)

    def _on_ok(self, _event):
        try:
            self.view.apply_changes()
        except Exception as exc:
            wx.MessageBox(str(exc), 'Invalid Value', wx.OK | wx.ICON_ERROR, self)
            return
        self.EndModal(wx.ID_OK)
