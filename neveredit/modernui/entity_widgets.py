"""Reusable domain-editor widgets (VarTable, ScriptHooks, Inventory) backed by EditWorkspace."""

import copy
import wx

from neveredit.edit import Command, normalize_loc_string
from neveredit.file.GFFFile import GFFStruct


_VAR_TYPE_LABELS = {1: 'Int', 2: 'Float', 3: 'String'}
_VAR_TYPE_BY_LABEL = {'Int': 1, 'Float': 2, 'String': 3}


class ApplyStructFieldsCommand(Command):
    """Atomically update a set of root GFF fields with full Undo/Redo."""

    structural = True

    def __init__(self, gff, updates, label='Edit properties'):
        self._gff = gff
        self._updates = list(updates)
        root = gff.getRoot()
        self._prev = {
            name: copy.deepcopy(root.entries[name]) if name in root.entries else None
            for name, _, _ in self._updates
        }
        self.label = label

    def execute(self):
        root = self._gff.getRoot()
        for name, gff_type, val in self._updates:
            if name in root.entries:
                root.entries[name] = (copy.deepcopy(val), root.entries[name][1])
            else:
                root.add(name, copy.deepcopy(val), gff_type)

    def undo(self):
        root = self._gff.getRoot()
        for name, prev in self._prev.items():
            if prev is None:
                root.entries.pop(name, None)
            else:
                root.entries[name] = copy.deepcopy(prev)


def get_loc_text(root, field_name, lang=0):
    if root is None or field_name not in root.entries:
        return ''
    _sr, pairs = normalize_loc_string(root.entries[field_name][0])
    for lid, txt in pairs:
        if lid == lang:
            return txt
    return pairs[0][1] if pairs else ''


def set_loc_text(root, field_name, new_text, lang=0):
    if root is not None and field_name in root.entries:
        strref, pairs = normalize_loc_string(root.entries[field_name][0])
    else:
        strref, pairs = -1, []
    mapping = dict(pairs)
    mapping[lang] = str(new_text)
    return normalize_loc_string((strref, sorted(mapping.items())))


def execute_gff_updates(gff, updates, entry=None, workspace=None, source=None, label='Edit properties'):
    cmd = ApplyStructFieldsCommand(gff, updates, label=label)
    if workspace is not None and entry is not None and workspace.get_document(entry.key) is not None:
        workspace.execute_command(entry.key, cmd, source=source)
    else:
        cmd.execute()
    return cmd


class VarTablePanel(wx.Panel):
    """Reusable editor for GFF ``VarTable`` local variables."""

    def __init__(self, parent, gff, entry=None, workspace=None, editable=True):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(editable)
        self._rows = self._read_rows()

        sizer = wx.BoxSizer(wx.VERTICAL)
        self.var_list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.var_list.InsertColumn(0, 'Name', width=180)
        self.var_list.InsertColumn(1, 'Type', width=70)
        self.var_list.InsertColumn(2, 'Value', width=220)
        self.var_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        sizer.Add(self.var_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.name_ctrl = wx.TextCtrl(self, -1, '')
            self.name_ctrl.SetHint('Variable Name')
            self.type_ctrl = wx.Choice(self, -1, choices=['Int', 'Float', 'String'])
            self.type_ctrl.SetSelection(0)
            self.val_ctrl = wx.TextCtrl(self, -1, '')
            self.val_ctrl.SetHint('Value')
            set_btn = wx.Button(self, -1, 'Add / Update', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(self, -1, 'Remove', style=wx.BU_EXACTFIT)
            set_btn.Bind(wx.EVT_BUTTON, self._on_set)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del)
            row.Add(self.name_ctrl, 1, wx.RIGHT, 4)
            row.Add(self.type_ctrl, 0, wx.RIGHT, 4)
            row.Add(self.val_ctrl, 1, wx.RIGHT, 4)
            row.Add(set_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.SetSizer(sizer)
        self._refresh()

    def _read_rows(self):
        root = self.gff.getRoot()
        if 'VarTable' not in root.entries:
            return []
        out = []
        for s in (root.entries['VarTable'][0] or []):
            if not isinstance(s, GFFStruct):
                continue
            name = str(s.entries.get('Name', ('',))[0] or '')
            vtype = int(s.entries.get('Type', (1,))[0] or 1)
            val = s.entries.get('Value', ('',))[0]
            out.append((name, vtype, str(val)))
        return out

    def _build_structs(self):
        structs = []
        for name, vtype, raw in self._rows:
            s = GFFStruct(0)
            s.add('Name', name, 'CExoString')
            s.add('Type', int(vtype), 'DWORD')
            if vtype == 1:
                try:
                    iv = int(str(raw).strip(), 0)
                except Exception:
                    iv = 0
                s.add('Value', iv, 'INT')
            elif vtype == 2:
                try:
                    fv = float(str(raw).strip())
                except Exception:
                    fv = 0.0
                s.add('Value', fv, 'FLOAT')
            else:
                s.add('Value', str(raw), 'CExoString')
            structs.append(s)
        return structs

    def _refresh(self):
        self.var_list.DeleteAllItems()
        for name, vtype, val in self._rows:
            r = self.var_list.InsertItem(self.var_list.GetItemCount(), name)
            self.var_list.SetItem(r, 1, _VAR_TYPE_LABELS.get(vtype, 'Int'))
            self.var_list.SetItem(r, 2, str(val))

    def _commit(self):
        execute_gff_updates(
            self.gff, [('VarTable', 'List', self._build_structs())],
            entry=self.entry, workspace=self.workspace, source=self, label='Edit VarTable',
        )

    def _on_select(self, event):
        if not self.editable:
            return
        idx = event.GetIndex()
        if 0 <= idx < len(self._rows):
            name, vtype, val = self._rows[idx]
            self.name_ctrl.SetValue(name)
            self.type_ctrl.SetStringSelection(_VAR_TYPE_LABELS.get(vtype, 'Int'))
            self.val_ctrl.SetValue(str(val))
        event.Skip()

    def _on_set(self, _event):
        name = self.name_ctrl.GetValue().strip()
        if not name:
            return
        vtype = _VAR_TYPE_BY_LABEL.get(self.type_ctrl.GetStringSelection(), 1)
        val = self.val_ctrl.GetValue()
        for i, (n, _, _) in enumerate(self._rows):
            if n == name:
                self._rows[i] = (name, vtype, val)
                self._refresh()
                self._commit()
                return
        self._rows.append((name, vtype, val))
        self._refresh()
        self._commit()

    def _on_del(self, _event):
        idx = self.var_list.GetFirstSelected()
        if 0 <= idx < len(self._rows):
            self._rows.pop(idx)
            self._refresh()
            self._commit()


class ScriptHooksPanel(wx.Panel):
    """Reusable panel for editing a list of ``(field_name, label)`` ResRef script hooks."""

    def __init__(self, parent, gff, hooks, entry=None, workspace=None,
                 resources=None, on_open_resource=None, editable=True):
        super().__init__(parent)
        self.gff = gff
        self.hooks = list(hooks)
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self._on_open_resource = on_open_resource
        self.editable = bool(editable)
        self.ctrls = {}

        scripts = sorted({
            e.resref for e in (resources.list_entries(extension='NSS', source='module') if resources else [])
        })
        root = gff.getRoot()
        scroll = wx.ScrolledWindow(self)
        scroll.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=3, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        for field_name, label in self.hooks:
            grid.Add(wx.StaticText(scroll, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            val = str(root.entries.get(field_name, ('',))[0] or '')
            ctrl = wx.ComboBox(scroll, -1, value=val, choices=scripts)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)
            btn = wx.Button(scroll, -1, 'Edit/New', style=wx.BU_EXACTFIT)
            btn.Enable(resources is not None)
            btn.Bind(wx.EVT_BUTTON, lambda _e, c=ctrl: self._open_or_create(c.GetValue()))
            grid.Add(btn, 0)
            self.ctrls[field_name] = ctrl

        s_sizer = wx.BoxSizer(wx.VERTICAL)
        s_sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        scroll.SetSizer(s_sizer)

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(scroll, 1, wx.EXPAND)
        if self.editable:
            apply_btn = wx.Button(self, -1, 'Apply Scripts')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            outer.Add(apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _open_or_create(self, resref):
        clean = str(resref or '').strip().lower()
        if not clean or self.resources is None:
            return
        entry = self.resources.find_entry(clean, 'NSS')
        if entry is None:
            entry = self.resources.add_module_resource(
                clean, 'NSS', b'void main()\n{\n    \n}\n',
            )
        if entry is not None and callable(self._on_open_resource):
            self._on_open_resource(entry)

    def apply_changes(self):
        updates = [
            (field_name, 'ResRef', ctrl.GetValue().strip())
            for field_name, ctrl in self.ctrls.items()
        ]
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Scripts',
        )


class InventoryPanel(wx.Panel):
    """Reusable editor for GFF ``ItemList`` (UTC/UTP/UTM inventories)."""

    def __init__(self, parent, gff, list_field='ItemList', entry=None,
                 workspace=None, resources=None, editable=True):
        super().__init__(parent)
        self.gff = gff
        self.list_field = list_field
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.editable = bool(editable)
        self._items = self._read_items()

        sizer = wx.BoxSizer(wx.VERTICAL)
        self.item_list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.item_list.InsertColumn(0, 'Item ResRef', width=200)
        self.item_list.InsertColumn(1, 'Dropable', width=80)
        self.item_list.InsertColumn(2, 'Pickpocketable', width=100)
        sizer.Add(self.item_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            utis = sorted({
                e.resref for e in (resources.list_entries(extension='UTI') if resources else [])
            })[:300]
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.resref_ctrl = wx.ComboBox(self, -1, value='', choices=utis)
            self.drop_cb = wx.CheckBox(self, -1, 'Dropable')
            self.drop_cb.SetValue(True)
            add_btn = wx.Button(self, -1, 'Add Item', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(self, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del)
            row.Add(self.resref_ctrl, 1, wx.RIGHT, 6)
            row.Add(self.drop_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.SetSizer(sizer)
        self._refresh()

    def _read_items(self):
        root = self.gff.getRoot()
        if self.list_field not in root.entries:
            return []
        out = []
        for s in (root.entries[self.list_field][0] or []):
            if not isinstance(s, GFFStruct):
                continue
            res = str(s.entries.get('InventoryRes', ('',))[0] or '')
            drop = int(s.entries.get('Dropable', (1,))[0] or 0)
            pick = int(s.entries.get('Pickpocketable', (0,))[0] or 0)
            out.append((res, bool(drop), bool(pick)))
        return out

    def _build_structs(self):
        structs = []
        for idx, (res, drop, pick) in enumerate(self._items):
            s = GFFStruct(idx)
            s.add('InventoryRes', res, 'ResRef')
            s.add('Repos_PosX', idx % 10, 'WORD')
            s.add('Repos_Posy', idx // 10, 'WORD')
            s.add('Dropable', 1 if drop else 0, 'BYTE')
            s.add('Pickpocketable', 1 if pick else 0, 'BYTE')
            structs.append(s)
        return structs

    def _refresh(self):
        self.item_list.DeleteAllItems()
        for res, drop, pick in self._items:
            r = self.item_list.InsertItem(self.item_list.GetItemCount(), res)
            self.item_list.SetItem(r, 1, 'Yes' if drop else 'No')
            self.item_list.SetItem(r, 2, 'Yes' if pick else 'No')

    def _commit(self):
        execute_gff_updates(
            self.gff, [(self.list_field, 'List', self._build_structs())],
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Inventory',
        )

    def _on_add(self, _event):
        res = self.resref_ctrl.GetValue().strip().lower()
        if not res:
            return
        self._items.append((res, bool(self.drop_cb.GetValue()), False))
        self._refresh()
        self._commit()

    def _on_del(self, _event):
        idx = self.item_list.GetFirstSelected()
        if 0 <= idx < len(self._items):
            self._items.pop(idx)
            self._refresh()
            self._commit()
