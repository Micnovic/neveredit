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


_LOC_LANGUAGES = (
    (0, 'English (M)'),
    (1, 'English (F)'),
    (2, 'French (M)'),
    (3, 'French (F)'),
    (4, 'German (M)'),
    (5, 'German (F)'),
    (6, 'Italian (M)'),
    (7, 'Italian (F)'),
    (8, 'Spanish (M)'),
    (9, 'Spanish (F)'),
    (10, 'Polish (M)'),
    (11, 'Polish (F)'),
)
_LOC_LANG_LABELS = dict(_LOC_LANGUAGES)


class LocStringDialog(wx.Dialog):
    """Full CExoLocString editor (StrRef with TLK preview + per-language texts)."""

    def __init__(self, parent, loc_value, resolver=None, title='Edit Localized String'):
        super().__init__(parent, title=title, size=(500, 360),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.resolver = resolver
        strref, pairs = normalize_loc_string(loc_value)
        self._strref = int(strref)
        self._mapping = {int(lid): str(txt) for lid, txt in pairs}

        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(wx.StaticText(self, -1, 'StrRef (-1=custom):'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.strref_ctrl = wx.SpinCtrl(self, -1, min=-1, max=0x7FFFFFFF, initial=max(-1, self._strref), size=(110, -1))
        self.strref_ctrl.Bind(wx.EVT_SPINCTRL, lambda _e: self._update_tlk_preview())
        top.Add(self.strref_ctrl, 0, wx.RIGHT, 8)
        self.tlk_preview = wx.StaticText(self, -1, '')
        top.Add(self.tlk_preview, 1, wx.ALIGN_CENTER_VERTICAL)

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Language', width=130)
        self.list_ctrl.InsertColumn(1, 'Text', width=320)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        self.lang_choice = wx.Choice(self, -1, choices=['{}: {}'.format(k, v) for k, v in _LOC_LANGUAGES])
        self.lang_choice.SetSelection(0)
        self.text_ctrl = wx.TextCtrl(self, -1, '')
        set_btn = wx.Button(self, -1, 'Set', style=wx.BU_EXACTFIT)
        del_btn = wx.Button(self, -1, 'Remove', style=wx.BU_EXACTFIT)
        set_btn.Bind(wx.EVT_BUTTON, self._on_set)
        del_btn.Bind(wx.EVT_BUTTON, self._on_del)
        edit_row.Add(self.lang_choice, 0, wx.RIGHT, 4)
        edit_row.Add(self.text_ctrl, 1, wx.RIGHT, 4)
        edit_row.Add(set_btn, 0, wx.RIGHT, 4)
        edit_row.Add(del_btn, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(edit_row, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

        self._update_tlk_preview()
        self._refresh_list()

    def _update_tlk_preview(self):
        sr = int(self.strref_ctrl.GetValue())
        if sr >= 0 and self.resolver is not None:
            txt = self.resolver.lookup(sr) or '(not found)'
            self.tlk_preview.SetLabel('TLK: ' + txt[:60])
        else:
            self.tlk_preview.SetLabel('')

    def _refresh_list(self):
        self.list_ctrl.DeleteAllItems()
        for lid in sorted(self._mapping):
            lbl = _LOC_LANG_LABELS.get(lid, 'Lang {}'.format(lid))
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), '{}: {}'.format(lid, lbl))
            self.list_ctrl.SetItem(r, 1, self._mapping[lid])

    def _on_select(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        keys = sorted(self._mapping)
        if 0 <= idx < len(keys):
            lid = keys[idx]
            for pos, (k, _lbl) in enumerate(_LOC_LANGUAGES):
                if k == lid:
                    self.lang_choice.SetSelection(pos)
                    break
            self.text_ctrl.SetValue(self._mapping[lid])

    def _on_set(self, _event):
        sel = self.lang_choice.GetSelection()
        lid = _LOC_LANGUAGES[sel][0] if 0 <= sel < len(_LOC_LANGUAGES) else 0
        self._mapping[lid] = self.text_ctrl.GetValue()
        self._refresh_list()

    def _on_del(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        keys = sorted(self._mapping)
        if 0 <= idx < len(keys):
            self._mapping.pop(keys[idx], None)
            self._refresh_list()

    def get_loc_value(self):
        return normalize_loc_string((int(self.strref_ctrl.GetValue()), sorted(self._mapping.items())))


class LocStringCtrl(wx.Panel):
    """Inline CExoLocString control with text box + ``...`` full localization dialog."""

    def __init__(self, parent, root, field_name, resolver=None, editable=True, multiline=False):
        super().__init__(parent)
        self.resolver = resolver
        self.editable = bool(editable)
        if root is not None and field_name in root.entries:
            self._loc = normalize_loc_string(root.entries[field_name][0])
        else:
            self._loc = (-1, [])

        style = wx.TE_MULTILINE if multiline else 0
        self.text_ctrl = wx.TextCtrl(self, -1, self._primary_text(), style=style)
        self.text_ctrl.Enable(self.editable)
        self.more_btn = wx.Button(self, -1, '...', style=wx.BU_EXACTFIT)
        self.more_btn.SetToolTip('Edit StrRef and all language variants')
        self.more_btn.Enable(self.editable)
        self.more_btn.Bind(wx.EVT_BUTTON, self._on_open_dialog)

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        sizer.Add(self.more_btn, 0, wx.ALIGN_TOP if multiline else wx.ALIGN_CENTER_VERTICAL)
        self.SetSizer(sizer)

    def _primary_text(self):
        _sr, pairs = self._loc
        for lid, txt in pairs:
            if lid == 0:
                return txt
        return pairs[0][1] if pairs else ''

    def GetValue(self):
        return self.text_ctrl.GetValue()

    def SetValue(self, text):
        self.text_ctrl.SetValue(str(text))

    def Enable(self, enable=True):
        self.editable = bool(enable)
        self.text_ctrl.Enable(self.editable)
        self.more_btn.Enable(self.editable)
        return super().Enable(enable)

    def get_loc_value(self):
        strref, pairs = self._loc
        mapping = dict(pairs)
        mapping[0] = self.text_ctrl.GetValue()
        return normalize_loc_string((strref, sorted(mapping.items())))

    def set_loc_value(self, loc_value):
        self._loc = normalize_loc_string(loc_value)
        self.text_ctrl.SetValue(self._primary_text())

    def _on_open_dialog(self, _event):
        if not self.editable:
            return
        dlg = LocStringDialog(self, self.get_loc_value(), resolver=self.resolver)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._loc = dlg.get_loc_value()
                self.text_ctrl.SetValue(self._primary_text())
        finally:
            dlg.Destroy()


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
        self.browse_btns = {}
        self.open_btns = {}

        root = gff.getRoot()
        scroll = wx.ScrolledWindow(self)
        scroll.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=6)
        grid.AddGrowableCol(1, 1)
        folder_bmp = wx.ArtProvider.GetBitmap(wx.ART_FOLDER, wx.ART_BUTTON, (16, 16))

        for field_name, label in self.hooks:
            grid.Add(wx.StaticText(scroll, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            val = str(root.entries.get(field_name, ('',))[0] or '')
            ctrl = wx.TextCtrl(scroll, -1, val)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)
            browse_btn = wx.BitmapButton(scroll, -1, folder_bmp)
            browse_btn.SetToolTip('Choose script...')
            browse_btn.Enable(self.editable and resources is not None)
            browse_btn.Bind(wx.EVT_BUTTON, lambda _e, c=ctrl: self._on_browse_script(c))
            grid.Add(browse_btn, 0, wx.ALIGN_CENTER_VERTICAL)
            btn = wx.Button(scroll, -1, '\u2192', style=wx.BU_EXACTFIT)
            btn.SetToolTip('Open script in new tab (or create if missing)')
            btn.Enable(resources is not None)
            btn.Bind(wx.EVT_BUTTON, lambda _e, c=ctrl: self._open_or_create(c.GetValue()))
            grid.Add(btn, 0, wx.ALIGN_CENTER_VERTICAL)
            self.ctrls[field_name] = ctrl
            self.browse_btns[field_name] = browse_btn
            self.open_btns[field_name] = btn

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

    def _emit_open_resource(self, entry):
        if entry is None or not callable(self._on_open_resource):
            return
        try:
            self._on_open_resource(entry, new_tab=True)
        except TypeError:
            self._on_open_resource(entry)

    def _on_browse_script(self, text_ctrl):
        from .script_picker_dialog import ScriptPickerDialog
        initial = str(text_ctrl.GetValue() or '').strip()
        dlg = ScriptPickerDialog(self, library=self.resources, initial_script=initial)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                selected = dlg.get_selected_script()
                if selected:
                    clean = selected[:16]
                    text_ctrl.SetValue(clean)
                    if self.resources is not None:
                        entry = self.resources.find_entry(clean, 'NSS') or self.resources.find_entry(clean, 'NCS')
                        self._emit_open_resource(entry)
        finally:
            dlg.Destroy()

    def _open_or_create(self, resref):
        clean = str(resref or '').strip().lower()
        if clean.endswith('.nss'):
            clean = clean[:-4]
        clean = clean[:16]
        if not clean or self.resources is None:
            return
        entry = self.resources.find_entry(clean, 'NSS')
        if entry is None:
            res = wx.MessageBox(
                'Script not found. Create?',
                'Script Not Found',
                wx.OK | wx.CANCEL | wx.ICON_QUESTION,
                self,
            )
            if res != wx.OK:
                return
            entry = self.resources.add_module_resource(
                clean, 'NSS', b'void main()\n{\n    \n}\n',
            )
        self._emit_open_resource(entry)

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
            browse_btn = wx.Button(self, -1, 'Palette...', style=wx.BU_EXACTFIT)
            grid_btn = wx.Button(self, -1, 'Grid (10x6)...', style=wx.BU_EXACTFIT)
            add_btn = wx.Button(self, -1, 'Add Item', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(self, -1, 'Remove', style=wx.BU_EXACTFIT)
            browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_palette)
            grid_btn.Bind(wx.EVT_BUTTON, self._on_open_grid)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del)
            row.Add(self.resref_ctrl, 1, wx.RIGHT, 4)
            row.Add(browse_btn, 0, wx.RIGHT, 4)
            row.Add(grid_btn, 0, wx.RIGHT, 6)
            row.Add(self.drop_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.SetSizer(sizer)
        self._refresh()

    def _on_open_grid(self, _event=None):
        from .inventory_grid import InventoryGridCanvas, InventoryGridModel, resolve_item_grid_size
        if InventoryGridCanvas is None:
            return
        model = InventoryGridModel(cols=10, rows=6, pages=6)
        root = self.gff.getRoot()
        structs = [s for s in (root.entries.get(self.list_field, ([],))[0] or []) if isinstance(s, GFFStruct)]
        for st in structs:
            res = str(st.entries.get('InventoryRes', ('',))[0] or '')
            px = int(st.entries.get('Repos_PosX', (0,))[0] or 0)
            py = int(st.entries.get('Repos_PosY', (0,))[0] or 0)
            w, h = resolve_item_grid_size(res, resources=self.resources)
            model.add_item(res, w=w, h=h, page=0, x=px, y=py)
        dlg = wx.Dialog(self, -1, '2D Inventory Grid (10x6)', size=(380, 310))

        def _on_item_moved(idx, grid_item):
            if not self.editable or not (0 <= idx < len(structs)):
                return
            import copy
            new_structs = copy.deepcopy(structs)
            st = new_structs[idx]
            if 'Repos_PosX' in st.entries:
                st.entries['Repos_PosX'] = (int(grid_item.x), st.entries['Repos_PosX'][1])
            else:
                st.add('Repos_PosX', int(grid_item.x), 'WORD')
            if 'Repos_PosY' in st.entries:
                st.entries['Repos_PosY'] = (int(grid_item.y), st.entries['Repos_PosY'][1])
            else:
                st.add('Repos_PosY', int(grid_item.y), 'WORD')
            structs[:] = new_structs
            execute_gff_updates(
                self.gff, [(self.list_field, 'List', new_structs)],
                entry=self.entry, workspace=self.workspace, source=self,
                label='Move Inventory Grid Item',
            )

        canvas = InventoryGridCanvas(dlg, model, editable=self.editable, on_moved=_on_item_moved)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(canvas, 1, wx.EXPAND | wx.ALL, 6)
        s.Add(dlg.CreateButtonSizer(wx.CLOSE), 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        dlg.SetSizer(s)
        dlg.ShowModal()
        dlg.Destroy()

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

    def add_item(self, resref, dropable=True, pickpocketable=False):
        clean = str(resref or '').strip().lower()
        if not clean:
            return False
        self._items.append((clean, bool(dropable), bool(pickpocketable)))
        self._refresh()
        self._commit()
        return True

    def remove_item(self, idx):
        if 0 <= idx < len(self._items):
            self._items.pop(idx)
            self._refresh()
            self._commit()
            return True
        return False

    def _on_browse_palette(self, _event):
        utis = sorted({
            e.resref for e in (self.resources.list_entries(extension='UTI') if self.resources else [])
        })
        if not utis:
            wx.MessageBox('No UTI item blueprints available.', 'Item Palette', wx.OK | wx.ICON_INFORMATION, self)
            return
        dlg = wx.SingleChoiceDialog(self, 'Select an item blueprint to add:', 'Item Palette', utis)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                chosen = dlg.GetStringSelection()
                if chosen:
                    self.resref_ctrl.SetValue(chosen)
                    self.add_item(chosen, dropable=bool(self.drop_cb.GetValue()))
        finally:
            dlg.Destroy()

    def _on_add(self, _event):
        res = self.resref_ctrl.GetValue().strip().lower()
        if not res:
            return
        self.add_item(res, dropable=bool(self.drop_cb.GetValue()))

    def _on_del(self, _event):
        idx = self.item_list.GetFirstSelected()
        self.remove_item(idx)
