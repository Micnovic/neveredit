"""DEPRECATED (may be used for debug): editable semantic property grid panel backed by EditWorkspace."""

import wx
import wx.propgrid

from neveredit.edit import (
    INT_RANGES,
    SetFieldValueCommand,
    format_scalar_text,
    normalize_loc_string,
    parse_scalar_text,
    resolve_node,
)

from .properties import build_property_rows, format_property_value


_EDITABLE_SCALAR_TYPES = set(INT_RANGES) | {
    'FLOAT', 'DOUBLE', 'CExoString', 'ResRef', 'VOID',
}


def _is_bool_row(row):
    return row.spec == 'Boolean' and row.type_name in INT_RANGES


class _LocStringDialog(wx.Dialog):
    """Modal editor for a CExoLocString field (StrRef + localized sub-strings)."""

    def __init__(self, parent, field_name, value, resolver=None):
        super().__init__(
            parent,
            title='Edit Localized String: {}'.format(field_name),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.resolver = resolver
        strref, pairs = normalize_loc_string(value)
        self._working = dict(pairs)
        self.result_value = None

        outer = wx.BoxSizer(wx.VERTICAL)

        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(wx.StaticText(self, -1, 'StrRef:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.strref_ctrl = wx.TextCtrl(self, -1, str(strref), size=(120, -1))
        top.Add(self.strref_ctrl, 0, wx.RIGHT, 8)
        self.tlk_preview = wx.StaticText(self, -1, '')
        top.Add(self.tlk_preview, 1, wx.ALIGN_CENTER_VERTICAL)
        outer.Add(top, 0, wx.EXPAND | wx.ALL, 10)

        self.loc_list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(480, 160))
        self.loc_list.InsertColumn(0, 'LangID', width=70)
        self.loc_list.InsertColumn(1, 'Text', width=390)
        outer.Add(self.loc_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        edit_row.Add(wx.StaticText(self, -1, 'LangID:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.lang_ctrl = wx.TextCtrl(self, -1, '0', size=(60, -1))
        self.text_ctrl = wx.TextCtrl(self, -1, '')
        set_btn = wx.Button(self, -1, 'Set')
        del_btn = wx.Button(self, -1, 'Remove')
        edit_row.Add(self.lang_ctrl, 0, wx.RIGHT, 6)
        edit_row.Add(self.text_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        edit_row.Add(set_btn, 0, wx.RIGHT, 4)
        edit_row.Add(del_btn, 0)
        outer.Add(edit_row, 0, wx.EXPAND | wx.ALL, 10)

        self.error_label = wx.StaticText(self, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))
        outer.Add(self.error_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        outer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.SetSizer(outer)
        self._refresh_list()
        self._update_tlk_preview()

        self.strref_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._update_tlk_preview())
        self.loc_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        set_btn.Bind(wx.EVT_BUTTON, self._on_set_entry)
        del_btn.Bind(wx.EVT_BUTTON, self._on_del_entry)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        self.Fit()
        self.CentreOnParent()

    def _update_tlk_preview(self):
        text = ''
        if self.resolver is not None:
            try:
                sid = int(self.strref_ctrl.GetValue().strip(), 0)
                if sid >= 0:
                    resolved = self.resolver.lookup(sid)
                    if resolved is not None:
                        text = 'TLK: ' + resolved
            except Exception:
                pass
        self.tlk_preview.SetLabel(text)

    def _refresh_list(self):
        self.loc_list.DeleteAllItems()
        for lang_id in sorted(self._working):
            idx = self.loc_list.InsertItem(self.loc_list.GetItemCount(), str(lang_id))
            self.loc_list.SetItem(idx, 1, self._working[lang_id])

    def _on_select(self, event):
        row = event.GetIndex()
        if 0 <= row < self.loc_list.GetItemCount():
            self.lang_ctrl.SetValue(self.loc_list.GetItemText(row, 0))
            self.text_ctrl.SetValue(self.loc_list.GetItemText(row, 1))
        event.Skip()

    def _on_set_entry(self, _event):
        try:
            lid = int(self.lang_ctrl.GetValue().strip(), 0)
            if lid < 0:
                raise ValueError('LangID must be >= 0')
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
            return
        self.error_label.SetLabel('')
        self._working[lid] = self.text_ctrl.GetValue()
        self._refresh_list()

    def _on_del_entry(self, _event):
        try:
            lid = int(self.lang_ctrl.GetValue().strip(), 0)
        except Exception:
            return
        self._working.pop(lid, None)
        self._refresh_list()

    def _on_ok(self, _event):
        try:
            new_strref = int(self.strref_ctrl.GetValue().strip(), 0)
            self.result_value = normalize_loc_string((new_strref, sorted(self._working.items())))
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
            return
        self.EndModal(wx.ID_OK)


class PropertyEditorPanel(wx.Panel):
    """Semantic property grid with inline editing and EditWorkspace live sync."""

    def __init__(self, parent, rows, gff=None, resolver=None, entry=None, workspace=None):
        super().__init__(parent)
        self.rows = list(rows)
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and gff is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )

        self.grid = wx.propgrid.PropertyGrid(self, -1)
        self.categories = {}
        self._prop_to_row = {}
        self._path_to_prop = {}
        self._path_to_row = {}
        self._updating = False

        self._populate_grid(self.rows)

        sizer = wx.BoxSizer(wx.VERTICAL)
        if self.rows:
            sizer.Add(self.grid, 1, wx.EXPAND)
        else:
            self.grid.Hide()
            message = wx.StaticText(self, -1, 'No semantic properties available.')
            sizer.Add(message, 0, wx.ALL, 12)

        self.info_label = wx.StaticText(self, -1, '')
        self.edit_loc_btn = wx.Button(self, -1, 'Edit Localized String...', style=wx.BU_EXACTFIT)
        self.edit_loc_btn.Hide()
        self.error_label = wx.StaticText(self, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))

        if self.editable and self.rows:
            bar = wx.BoxSizer(wx.HORIZONTAL)
            bar.Add(self.info_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
            bar.Add(self.edit_loc_btn, 0, wx.RIGHT, 8)
            bar.Add(self.error_label, 0, wx.ALIGN_CENTER_VERTICAL)
            sizer.Add(bar, 0, wx.EXPAND | wx.ALL, 6)

        self.SetSizer(sizer)

        self.grid.Bind(wx.propgrid.EVT_PG_CHANGED, self._on_pg_changed)
        self.grid.Bind(wx.propgrid.EVT_PG_SELECTED, self._on_pg_selected)
        self.grid.Bind(wx.propgrid.EVT_PG_DOUBLE_CLICK, self._on_pg_double_click)
        self.edit_loc_btn.Bind(wx.EVT_BUTTON, self._on_edit_locstring)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _on_destroy(self, event):
        if event.GetEventObject() is self and self.workspace is not None:
            self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _raw_value_for_row(self, row):
        if self.gff is not None and row.path is not None:
            try:
                return resolve_node(self.gff, row.path).value
            except Exception:
                pass
        return row.value

    def _populate_grid(self, rows):
        self._updating = True
        try:
            self.grid.Clear()
            self.categories = {}
            self._prop_to_row = {}
            self._path_to_prop = {}
            self._path_to_row = {}
            self.rows = list(rows)

            for row in self.rows:
                category = self.categories.get(row.section)
                if category is None:
                    category = wx.propgrid.PropertyCategory(row.section)
                    self.grid.Append(category)
                    self.categories[row.section] = category

                prop = self._make_pg_property(row)
                self.grid.AppendIn(category, prop)

                if not self._is_row_inline_editable(row):
                    self.grid.SetPropertyReadOnly(prop)

                if row.spec:
                    prop.SetHelpString('{} ({})'.format(row.type_name, row.spec))
                elif row.type_name:
                    prop.SetHelpString(row.type_name)

                self._prop_to_row[prop.GetName()] = row
                if row.path is not None:
                    self._path_to_prop[row.path] = prop
                    self._path_to_row[row.path] = row
        finally:
            self._updating = False

    def _is_row_inline_editable(self, row):
        if not self.editable or row.path is None:
            return False
        if _is_bool_row(row):
            return True
        return row.type_name in _EDITABLE_SCALAR_TYPES

    def _make_pg_property(self, row):
        if _is_bool_row(row):
            prop = wx.propgrid.BoolProperty(row.name, value=bool(row.value))
            prop.SetAttribute(wx.propgrid.PG_BOOL_USE_CHECKBOX, True)
            return prop
        if self._is_row_inline_editable(row):
            raw_val = self._raw_value_for_row(row)
            text = format_scalar_text(row.type_name, raw_val)
            return wx.propgrid.StringProperty(row.name, value=text)
        return wx.propgrid.StringProperty(row.name, value=row.display)

    def _selected_row(self):
        prop = self.grid.GetSelection()
        if prop is None:
            return None
        return self._prop_to_row.get(prop.GetName())

    def _on_pg_selected(self, event):
        row = self._selected_row()
        if row is None:
            self.info_label.SetLabel('')
            self.edit_loc_btn.Hide()
        else:
            parts = [row.type_name] if row.type_name else []
            if row.spec:
                parts.append(row.spec)
            self.info_label.SetLabel(' — '.join(parts))
            is_loc = self.editable and row.type_name == 'CExoLocString' and row.path is not None
            self.edit_loc_btn.Show(is_loc)
        self.error_label.SetLabel('')
        self.Layout()
        event.Skip()

    def _on_pg_double_click(self, event):
        row = self._selected_row()
        if row is not None and self.editable and row.type_name == 'CExoLocString' and row.path is not None:
            self._open_locstring_dialog(row)
        event.Skip()

    def _on_edit_locstring(self, _event):
        row = self._selected_row()
        if row is not None and self.editable and row.type_name == 'CExoLocString' and row.path is not None:
            self._open_locstring_dialog(row)

    def _open_locstring_dialog(self, row):
        raw_val = self._raw_value_for_row(row)
        dlg = _LocStringDialog(self, row.name, raw_val, resolver=self.resolver)
        try:
            if dlg.ShowModal() != wx.ID_OK or dlg.result_value is None:
                return
            if dlg.result_value == normalize_loc_string(raw_val):
                return
            cmd = SetFieldValueCommand(self.gff, row.path, dlg.result_value)
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        finally:
            dlg.Destroy()

    def apply_property_value(self, row, ui_value):
        """Validate *ui_value* for *row* and execute SetFieldValueCommand.

        Returns ``(True, None)`` on success or ``(False, error_message)`` on error.
        """
        if not self.editable or row.path is None:
            return False, 'Property is read-only'
        try:
            if _is_bool_row(row):
                parsed_val = 1 if bool(ui_value) else 0
            else:
                parsed_val = parse_scalar_text(row.type_name, str(ui_value))
        except Exception as exc:
            return False, str(exc)

        current_val = self._raw_value_for_row(row)
        if parsed_val == current_val:
            return True, None
        cmd = SetFieldValueCommand(self.gff, row.path, parsed_val)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True, None

    def _on_pg_changed(self, event):
        if self._updating or not self.editable:
            return
        prop = event.GetProperty()
        if prop is None:
            return
        row = self._prop_to_row.get(prop.GetName())
        if row is None or not self._is_row_inline_editable(row):
            return

        ok, err = self.apply_property_value(row, prop.GetValue())
        if not ok:
            self.error_label.SetLabel(err or 'Invalid value')
            self._refresh_single_path(row.path)
            self.Layout()
            return
        self.error_label.SetLabel('')
        self.Layout()

    def _refresh_single_path(self, path):
        prop = self._path_to_prop.get(path)
        row = self._path_to_row.get(path)
        if prop is None or row is None or self.gff is None:
            return
        try:
            node = resolve_node(self.gff, path)
        except Exception:
            return
        self._updating = True
        try:
            if _is_bool_row(row):
                prop.SetValue(bool(node.value))
            elif self._is_row_inline_editable(row):
                prop.SetValue(format_scalar_text(row.type_name, node.value))
            else:
                interp = self.gff.getRoot().getInterpretedEntry(row.name)
                prop.SetValue(format_property_value(interp, self.resolver))
        finally:
            self._updating = False

    def _on_workspace_event(self, event):
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None:
                self.gff = doc.model
            new_rows = build_property_rows(self.entry, self.gff, self.resolver)
            self._populate_grid(new_rows)
            self.error_label.SetLabel('')
            return
        if event.kind == 'document_changed':
            if event.structural or event.path not in self._path_to_prop:
                new_rows = build_property_rows(self.entry, self.gff, self.resolver)
                self._populate_grid(new_rows)
            else:
                self._refresh_single_path(event.path)
