"""UI dialogs for module maintenance: Find References and Orphan Resource cleanup."""

import wx

from neveredit.edit.module_refs import find_orphan_resources, find_references


class FindReferencesDialog(wx.Dialog):
    """Search every GFF field and NSS script in the module for a Tag/ResRef/Script."""

    def __init__(self, parent, library, initial_target='', on_open_entry=None):
        super().__init__(
            parent, title='Find References in Module', size=(640, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self._on_open_entry = on_open_entry
        self._results = []

        top = wx.BoxSizer(wx.HORIZONTAL)
        self.query_ctrl = wx.TextCtrl(self, -1, str(initial_target or ''), style=wx.TE_PROCESS_ENTER)
        self.query_ctrl.SetHint('Enter Tag, ResRef, or Script name...')
        self.query_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self.run_search())
        self.search_btn = wx.Button(self, -1, 'Find References', style=wx.BU_EXACTFIT)
        self.search_btn.Bind(wx.EVT_BUTTON, lambda _e: self.run_search())
        top.Add(self.query_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        top.Add(self.search_btn, 0)

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Resource', width=160)
        self.list_ctrl.InsertColumn(1, 'Type', width=60)
        self.list_ctrl.InsertColumn(2, 'Location', width=180)
        self.list_ctrl.InsertColumn(3, 'Value', width=210)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)

        self.status_label = wx.StaticText(self, -1, 'Enter a name and click Find References.')

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.open_btn = wx.Button(self, -1, 'Open Selected')
        self.open_btn.Bind(wx.EVT_BUTTON, self._on_activate)
        btn_row.Add(self.open_btn, 0)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(self.CreateButtonSizer(wx.CLOSE), 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.status_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(sizer)

        if initial_target:
            self.run_search()

    def run_search(self):
        target = self.query_ctrl.GetValue().strip()
        self.list_ctrl.DeleteAllItems()
        if not target or self.library is None:
            self._results = []
            self.status_label.SetLabel('0 references found.')
            return []
        self._results = find_references(self.library, target)
        for ref in self._results:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), ref.source_name)
            self.list_ctrl.SetItem(r, 1, ref.source_ext)
            self.list_ctrl.SetItem(r, 2, ref.field_path)
            self.list_ctrl.SetItem(r, 3, ref.value[:120])
        self.status_label.SetLabel('{} reference(s) found for "{}".'.format(len(self._results), target))
        return list(self._results)

    def _on_activate(self, _event=None):
        idx = self.list_ctrl.GetFirstSelected()
        if not (0 <= idx < len(self._results)) or self.library is None:
            return
        ref = self._results[idx]
        resref = ref.source_name.rsplit('.', 1)[0]
        entry = self.library.find_entry(resref, ref.source_ext, source='module')
        if entry is not None and callable(self._on_open_entry):
            self._on_open_entry(entry)


class OrphanResourcesDialog(wx.Dialog):
    """Detect and optionally remove unreferenced module scripts and blueprints."""

    def __init__(self, parent, library, on_open_entry=None, on_deleted=None):
        super().__init__(
            parent, title='Find Unused (Orphan) Resources', size=(560, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self._on_open_entry = on_open_entry
        self._on_deleted = on_deleted
        self._orphans = []

        self.info_label = wx.StaticText(
            self, -1, 'Resources in the module not referenced by any GFF field:',
        )
        self.check_list = wx.CheckListBox(self, -1)
        self.check_list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_open_selected)

        sel_row = wx.BoxSizer(wx.HORIZONTAL)
        sel_all_btn = wx.Button(self, -1, 'Select All', style=wx.BU_EXACTFIT)
        sel_none_btn = wx.Button(self, -1, 'Select None', style=wx.BU_EXACTFIT)
        open_btn = wx.Button(self, -1, 'Open Selected', style=wx.BU_EXACTFIT)
        self.delete_btn = wx.Button(self, -1, 'Delete Checked', style=wx.BU_EXACTFIT)
        sel_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all_checked(True))
        sel_none_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all_checked(False))
        open_btn.Bind(wx.EVT_BUTTON, self._on_open_selected)
        self.delete_btn.Bind(wx.EVT_BUTTON, self._on_delete_checked)
        for b in (sel_all_btn, sel_none_btn, open_btn, self.delete_btn):
            sel_row.Add(b, 0, wx.RIGHT, 6)

        self.status_label = wx.StaticText(self, -1, '')

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.info_label, 0, wx.ALL, 8)
        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(sel_row, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.status_label, 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.CreateButtonSizer(wx.CLOSE), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)
        self.refresh_orphans()

    def refresh_orphans(self):
        self._orphans = list(find_orphan_resources(self.library)) if self.library is not None else []
        self.check_list.Clear()
        for entry in self._orphans:
            self.check_list.Append('{}  ({})'.format(entry.name, entry.ext))
        self.status_label.SetLabel('{} unused resource(s) found.'.format(len(self._orphans)))
        self.delete_btn.Enable(bool(self._orphans))
        return list(self._orphans)

    def _set_all_checked(self, state):
        for i in range(self.check_list.GetCount()):
            self.check_list.Check(i, bool(state))

    def _on_open_selected(self, _event=None):
        idx = self.check_list.GetSelection()
        if 0 <= idx < len(self._orphans) and callable(self._on_open_entry):
            self._on_open_entry(self._orphans[idx])

    def delete_entries(self, entries):
        """Delete the given module entries via ``library.delete_module_resource``."""
        removed = 0
        if self.library is None:
            return 0
        for entry in list(entries):
            try:
                self.library.delete_module_resource(entry)
                removed += 1
            except Exception:
                pass
        if removed and callable(self._on_deleted):
            self._on_deleted(removed)
        self.refresh_orphans()
        return removed

    def _on_delete_checked(self, _event=None):
        checked = [
            self._orphans[i]
            for i in range(len(self._orphans))
            if self.check_list.IsChecked(i)
        ]
        if not checked:
            return
        self.delete_entries(checked)
