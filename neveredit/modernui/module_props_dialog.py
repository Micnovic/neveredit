"""Tabbed Module Properties dialog for editing module.ifo via EditWorkspace."""

import copy
import wx

from neveredit.edit import Command, normalize_loc_string
from neveredit.edit.module_factory import MODULE_EVENT_FIELDS
from neveredit.file.GFFFile import GFFStruct


_VAR_TYPE_LABELS = {1: 'Int', 2: 'Float', 3: 'String'}
_VAR_TYPE_BY_LABEL = {'Int': 1, 'Float': 2, 'String': 3}


class ApplyModulePropertiesCommand(Command):
    """Atomically apply edited module.ifo fields with full Undo/Redo support."""

    structural = True

    def __init__(self, gff, updates):
        """*updates* is a list of ``(field_name, gff_type, new_value)`` tuples."""
        self._gff = gff
        self._updates = list(updates)
        self._previous = {}
        root = gff.getRoot()
        for field_name, _gff_type, _new_val in self._updates:
            if field_name in root.entries:
                self._previous[field_name] = copy.deepcopy(root.entries[field_name])
            else:
                self._previous[field_name] = None
        self.label = 'Edit Module Properties'

    def execute(self):
        root = self._gff.getRoot()
        for field_name, gff_type, new_val in self._updates:
            if field_name in root.entries:
                root.entries[field_name] = (copy.deepcopy(new_val), root.entries[field_name][1])
            else:
                root.add(field_name, copy.deepcopy(new_val), gff_type)

    def undo(self):
        root = self._gff.getRoot()
        for field_name, prev in self._previous.items():
            if prev is None:
                root.entries.pop(field_name, None)
            else:
                root.entries[field_name] = copy.deepcopy(prev)


def _get_loc_text(root, field_name, lang=0):
    if field_name not in root.entries:
        return ''
    _strref, pairs = normalize_loc_string(root.entries[field_name][0])
    for lid, text in pairs:
        if lid == lang:
            return text
    return pairs[0][1] if pairs else ''


def _set_loc_text(root, field_name, new_text, lang=0):
    if field_name in root.entries:
        strref, pairs = normalize_loc_string(root.entries[field_name][0])
    else:
        strref, pairs = -1, []
    mapping = dict(pairs)
    mapping[lang] = str(new_text)
    return normalize_loc_string((strref, sorted(mapping.items())))


def _read_hak_list(root):
    if 'Mod_HakList' not in root.entries:
        return []
    items = root.entries['Mod_HakList'][0] or []
    result = []
    for struct in items:
        if isinstance(struct, GFFStruct) and 'Mod_Hak' in struct.entries:
            result.append(str(struct.entries['Mod_Hak'][0] or ''))
    return result


def _build_hak_list(names):
    structs = []
    for name in names:
        clean = str(name or '').strip()
        if not clean:
            continue
        if clean.lower().endswith('.hak'):
            clean = clean[:-4]
        s = GFFStruct(0)
        s.add('Mod_Hak', clean, 'CExoString')
        structs.append(s)
    return structs


def _read_var_table(root):
    if 'VarTable' not in root.entries:
        return []
    items = root.entries['VarTable'][0] or []
    rows = []
    for struct in items:
        if not isinstance(struct, GFFStruct):
            continue
        name = str(struct.entries.get('Name', ('',))[0] or '')
        vtype = int(struct.entries.get('Type', (1,))[0] or 1)
        val = struct.entries.get('Value', ('',))[0]
        rows.append((name, vtype, str(val)))
    return rows


def _build_var_table(rows):
    structs = []
    for name, vtype, raw_val in rows:
        clean_name = str(name or '').strip()
        if not clean_name:
            continue
        s = GFFStruct(0)
        s.add('Name', clean_name, 'CExoString')
        s.add('Type', int(vtype), 'DWORD')
        if vtype == 1:
            try:
                iv = int(str(raw_val).strip(), 0)
            except Exception:
                iv = 0
            s.add('Value', iv, 'INT')
        elif vtype == 2:
            try:
                fv = float(str(raw_val).strip())
            except Exception:
                fv = 0.0
            s.add('Value', fv, 'FLOAT')
        else:
            s.add('Value', str(raw_val), 'CExoString')
        structs.append(s)
    return structs


class ModulePropertiesDialog(wx.Dialog):
    """Aurora-style tabbed dialog for editing ``module.ifo``."""

    def __init__(self, parent, library, ifo_entry, ifo_gff):
        super().__init__(
            parent, -1, 'Module Properties',
            size=(620, 500),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self.ifo_entry = ifo_entry
        self.ifo_gff = ifo_gff
        self._root = ifo_gff.getRoot()
        self._var_rows = _read_var_table(self._root)

        self.notebook = wx.Notebook(self, -1)
        self._build_general_tab()
        self._build_events_tab()
        self._build_custom_content_tab()
        self._build_time_tab()
        self._build_variables_tab()

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _field_val(self, name, default=''):
        if name in self._root.entries:
            return self._root.entries[name][0]
        return default

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    def _build_general_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)
        grid.AddGrowableRow(2, 1)

        grid.Add(wx.StaticText(panel, -1, 'Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.name_ctrl = wx.TextCtrl(panel, -1, _get_loc_text(self._root, 'Mod_Name'))
        grid.Add(self.name_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._field_val('Mod_Tag', '')))
        grid.Add(self.tag_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Description:'), 0, wx.ALIGN_TOP)
        self.desc_ctrl = wx.TextCtrl(
            panel, -1, _get_loc_text(self._root, 'Mod_Description'),
            style=wx.TE_MULTILINE,
        )
        grid.Add(self.desc_ctrl, 1, wx.EXPAND)

        areas = sorted({
            e.resref for e in (self.library.list_entries(extension='ARE', source='module') if self.library else [])
        })
        grid.Add(wx.StaticText(panel, -1, 'Entry Area:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.entry_area_ctrl = wx.ComboBox(
            panel, -1, value=str(self._field_val('Mod_Entry_Area', '')), choices=areas,
        )
        grid.Add(self.entry_area_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'XP Scale (0-255):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.xp_scale_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=255, initial=int(self._field_val('Mod_XPScale', 10) or 0),
        )
        grid.Add(self.xp_scale_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'Min Game Version:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.min_ver_ctrl = wx.TextCtrl(panel, -1, str(self._field_val('Mod_MinGameVer', '1.69')))
        grid.Add(self.min_ver_ctrl, 1, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'General')

    def _build_events_tab(self):
        panel = wx.ScrolledWindow(self.notebook)
        panel.SetScrollRate(0, 12)
        scripts = sorted({
            e.resref for e in (self.library.list_entries(extension='NSS', source='module') if self.library else [])
        })
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)
        self.event_ctrls = {}
        for field in MODULE_EVENT_FIELDS:
            label = field.replace('Mod_', '')
            grid.Add(wx.StaticText(panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.ComboBox(
                panel, -1, value=str(self._field_val(field, '')), choices=scripts,
            )
            grid.Add(ctrl, 1, wx.EXPAND)
            self.event_ctrls[field] = ctrl

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Events')

    def _build_custom_content_tab(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        tlk_row = wx.BoxSizer(wx.HORIZONTAL)
        tlk_row.Add(wx.StaticText(panel, -1, 'Custom TLK:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.custom_tlk_ctrl = wx.TextCtrl(panel, -1, str(self._field_val('Mod_CustomTlk', '')))
        tlk_row.Add(self.custom_tlk_ctrl, 1, wx.EXPAND)
        sizer.Add(tlk_row, 0, wx.EXPAND | wx.ALL, 10)

        sizer.Add(wx.StaticText(panel, -1, 'HAK Packs (in load order):'), 0, wx.LEFT | wx.RIGHT, 10)
        hak_row = wx.BoxSizer(wx.HORIZONTAL)
        self.hak_list = wx.ListBox(panel, -1, choices=_read_hak_list(self._root))
        hak_row.Add(self.hak_list, 1, wx.EXPAND | wx.RIGHT, 8)

        btn_col = wx.BoxSizer(wx.VERTICAL)
        for label, handler in (
            ('Add...', self._on_hak_add),
            ('Remove', self._on_hak_remove),
            ('Move Up', lambda _e: self._on_hak_move(-1)),
            ('Move Down', lambda _e: self._on_hak_move(1)),
        ):
            btn = wx.Button(panel, -1, label)
            btn.Bind(wx.EVT_BUTTON, handler)
            btn_col.Add(btn, 0, wx.EXPAND | wx.BOTTOM, 4)
        hak_row.Add(btn_col, 0)
        sizer.Add(hak_row, 1, wx.EXPAND | wx.ALL, 10)

        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Custom Content')

    def _build_time_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        self.time_ctrls = {}
        specs = (
            ('Mod_StartYear', 'Start Year:', 0, 30000, 1372),
            ('Mod_StartMonth', 'Start Month (1-12):', 1, 24, 6),
            ('Mod_StartDay', 'Start Day (1-28):', 1, 31, 1),
            ('Mod_StartHour', 'Start Hour (0-23):', 0, 23, 13),
            ('Mod_DawnHour', 'Dawn Hour (0-23):', 0, 23, 6),
            ('Mod_DuskHour', 'Dusk Hour (0-23):', 0, 23, 18),
            ('Mod_MinPerHour', 'Minutes per Hour (1-255):', 1, 255, 2),
        )
        for field, label, lo, hi, default in specs:
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = int(self._field_val(field, default) or default)
            val = max(lo, min(hi, val))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            grid.Add(ctrl, 0)
            self.time_ctrls[field] = ctrl

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Time')

    def _build_variables_tab(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.var_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.var_list.InsertColumn(0, 'Name', width=200)
        self.var_list.InsertColumn(1, 'Type', width=80)
        self.var_list.InsertColumn(2, 'Value', width=240)
        self.var_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_var_select)
        sizer.Add(self.var_list, 1, wx.EXPAND | wx.ALL, 8)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        self.var_name_ctrl = wx.TextCtrl(panel, -1, '')
        self.var_name_ctrl.SetHint('Name')
        self.var_type_ctrl = wx.Choice(panel, -1, choices=['Int', 'Float', 'String'])
        self.var_type_ctrl.SetSelection(0)
        self.var_val_ctrl = wx.TextCtrl(panel, -1, '')
        self.var_val_ctrl.SetHint('Value')
        set_btn = wx.Button(panel, -1, 'Add / Update', style=wx.BU_EXACTFIT)
        del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
        set_btn.Bind(wx.EVT_BUTTON, self._on_var_set)
        del_btn.Bind(wx.EVT_BUTTON, self._on_var_del)

        edit_row.Add(self.var_name_ctrl, 1, wx.RIGHT, 4)
        edit_row.Add(self.var_type_ctrl, 0, wx.RIGHT, 4)
        edit_row.Add(self.var_val_ctrl, 1, wx.RIGHT, 4)
        edit_row.Add(set_btn, 0, wx.RIGHT, 4)
        edit_row.Add(del_btn, 0)
        sizer.Add(edit_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        panel.SetSizer(sizer)
        self._refresh_var_list()
        self.notebook.AddPage(panel, 'Variables')

    # ------------------------------------------------------------------
    # HAK & Variable handlers
    # ------------------------------------------------------------------
    def _on_hak_add(self, _event):
        dlg = wx.TextEntryDialog(self, 'Enter HAK pack name (without .hak):', 'Add HAK Pack')
        if dlg.ShowModal() == wx.ID_OK:
            name = dlg.GetValue().strip()
            if name.lower().endswith('.hak'):
                name = name[:-4]
            if name:
                self.hak_list.Append(name)
        dlg.Destroy()

    def _on_hak_remove(self, _event):
        sel = self.hak_list.GetSelection()
        if sel != wx.NOT_FOUND:
            self.hak_list.Delete(sel)

    def _on_hak_move(self, delta):
        sel = self.hak_list.GetSelection()
        if sel == wx.NOT_FOUND:
            return
        target = sel + delta
        if 0 <= target < self.hak_list.GetCount():
            text = self.hak_list.GetString(sel)
            self.hak_list.Delete(sel)
            self.hak_list.Insert(text, target)
            self.hak_list.SetSelection(target)

    def _refresh_var_list(self):
        self.var_list.DeleteAllItems()
        for name, vtype, val in self._var_rows:
            row = self.var_list.InsertItem(self.var_list.GetItemCount(), name)
            self.var_list.SetItem(row, 1, _VAR_TYPE_LABELS.get(vtype, 'Int'))
            self.var_list.SetItem(row, 2, str(val))

    def _on_var_select(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self._var_rows):
            name, vtype, val = self._var_rows[idx]
            self.var_name_ctrl.SetValue(name)
            label = _VAR_TYPE_LABELS.get(vtype, 'Int')
            self.var_type_ctrl.SetStringSelection(label)
            self.var_val_ctrl.SetValue(str(val))
        event.Skip()

    def _on_var_set(self, _event):
        name = self.var_name_ctrl.GetValue().strip()
        if not name:
            return
        vtype = _VAR_TYPE_BY_LABEL.get(self.var_type_ctrl.GetStringSelection(), 1)
        val = self.var_val_ctrl.GetValue()
        for i, (existing_name, _, _) in enumerate(self._var_rows):
            if existing_name == name:
                self._var_rows[i] = (name, vtype, val)
                self._refresh_var_list()
                return
        self._var_rows.append((name, vtype, val))
        self._refresh_var_list()

    def _on_var_del(self, _event):
        idx = self.var_list.GetFirstSelected()
        if 0 <= idx < len(self._var_rows):
            self._var_rows.pop(idx)
            self._refresh_var_list()

    # ------------------------------------------------------------------
    # Commit via EditWorkspace
    # ------------------------------------------------------------------
    def apply_changes(self):
        """Build and execute an undoable ApplyModulePropertiesCommand on EditWorkspace."""
        updates = [
            ('Mod_Name', 'CExoLocString', _set_loc_text(self._root, 'Mod_Name', self.name_ctrl.GetValue())),
            ('Mod_Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('Mod_Description', 'CExoLocString', _set_loc_text(self._root, 'Mod_Description', self.desc_ctrl.GetValue())),
            ('Mod_Entry_Area', 'ResRef', self.entry_area_ctrl.GetValue().strip()),
            ('Mod_XPScale', 'BYTE', int(self.xp_scale_ctrl.GetValue())),
            ('Mod_MinGameVer', 'CExoString', self.min_ver_ctrl.GetValue().strip()),
            ('Mod_CustomTlk', 'CExoString', self.custom_tlk_ctrl.GetValue().strip()),
            ('Mod_HakList', 'List', _build_hak_list(self.hak_list.GetStrings())),
            ('VarTable', 'List', _build_var_table(self._var_rows)),
        ]
        for field, ctrl in self.event_ctrls.items():
            updates.append((field, 'ResRef', ctrl.GetValue().strip()))
        for field, ctrl in self.time_ctrls.items():
            gff_type = 'DWORD' if field == 'Mod_StartYear' else 'BYTE'
            updates.append((field, gff_type, int(ctrl.GetValue())))

        cmd = ApplyModulePropertiesCommand(self.ifo_gff, updates)
        if self.library is not None and self.ifo_entry is not None:
            self.library.workspace.execute_command(self.ifo_entry.key, cmd, source=self)
        else:
            cmd.execute()
        return cmd

    def _on_ok(self, _event):
        self.apply_changes()
        self.EndModal(wx.ID_OK)
