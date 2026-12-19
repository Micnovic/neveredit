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


def collect_erf_dependencies(library, seed_entries):
    """Return ``(seed_entries, extra_entries)`` by scanning GFF ResRef links in the module."""
    if library is None or not seed_entries:
        return list(seed_entries or ()), []
    from neveredit.file.GFFFile import GFFStruct

    seen = {e.key for e in seed_entries}
    extra = []
    queue = list(seed_entries)

    def _enqueue(resref, exts):
        clean = str(resref or '').strip().lower()
        if not clean:
            return
        for ext in exts:
            ent = library.find_entry(clean, ext)
            if ent is not None and getattr(ent, 'origin', None) == 'module' and ent.key not in seen:
                seen.add(ent.key)
                extra.append(ent)
                queue.append(ent)

    def _walk_struct(st):
        if not isinstance(st, GFFStruct):
            return
        for fname, (val, ftype) in st.entries.items():
            if ftype in ('ResRef', 'CResRef', 11) and isinstance(val, str) and val:
                fl = fname.lower()
                if 'conv' in fl or fl == 'conversation':
                    _enqueue(val, ('DLG',))
                elif fl in ('inventoryres', 'equipres'):
                    _enqueue(val, ('UTI',))
                elif fl == 'sound':
                    _enqueue(val, ('WAV', 'BMU'))
                elif 'script' in fl or fl.startswith('on') or fl in ('active', 'mod_on_'):
                    _enqueue(val, ('NSS', 'NCS'))
                elif fl == 'templateresref':
                    _enqueue(val, ('UTC', 'UTI', 'UTP', 'UTD', 'UTT', 'UTE', 'UTS', 'UTM', 'UTW'))
            elif isinstance(val, list):
                for item in val:
                    _walk_struct(item)
            elif isinstance(val, GFFStruct):
                _walk_struct(val)

    while queue:
        entry = queue.pop(0)
        ext = str(getattr(entry, 'ext', '')).upper()
        if ext in ('ARE', 'GIT', 'GIC'):
            _enqueue(entry.resref, ('ARE', 'GIT', 'GIC'))
        if ext == 'NSS':
            _enqueue(entry.resref, ('NCS',))
        try:
            parsed = library.parse_resource(entry)
            if parsed is not None and hasattr(parsed, 'getRoot'):
                _walk_struct(parsed.getRoot())
        except Exception:
            continue

    return list(seed_entries), extra


class SmartExportERFDialog(wx.Dialog):
    """Export ERF dialog that automatically discovers and offers dependent module resources."""

    def __init__(self, parent, library, seed_entries):
        super().__init__(
            parent, title='Export to ERF (with Dependencies)',
            size=(520, 420), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        seeds, extras = collect_erf_dependencies(library, seed_entries)
        self._entries = list(seeds) + list(extras)

        info = wx.StaticText(
            self, -1,
            'Selected {} resource(s) + {} discovered dependency(ies). Uncheck any you want to exclude:'.format(
                len(seeds), len(extras),
            ),
        )
        labels = [
            '{}.{}{}'.format(e.resref, e.ext.lower(), '  [dependency]' if i >= len(seeds) else '')
            for i, e in enumerate(self._entries)
        ]
        self.check_list = wx.CheckListBox(self, -1, choices=labels)
        for i in range(len(self._entries)):
            self.check_list.Check(i, True)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(info, 0, wx.ALL, 8)
        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

    def get_selected_entries(self):
        return [
            self._entries[i]
            for i in range(len(self._entries))
            if self.check_list.IsChecked(i)
        ]


class BuildModuleDialog(wx.Dialog):
    """Enhanced Build Module dialog with configurable validation checks and clickable errors."""

    def __init__(
        self, parent, library, compiler_path=None, nwn_dir=None,
        compiler_mode='builtin', on_open_issue=None,
    ):
        super().__init__(
            parent, title='Build Module',
            size=(660, 520), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self.compiler_path = compiler_path
        self.nwn_dir = nwn_dir
        self.compiler_mode = compiler_mode
        self._on_open_issue = on_open_issue
        self.last_report = None
        self._issue_rows = []

        self.cb_compile = wx.CheckBox(self, -1, 'Compile NWScript (.nss -> .ncs)')
        self.cb_compile.SetValue(True)
        self.cb_incremental = wx.CheckBox(self, -1, 'Incremental compile (only changed scripts)')
        self.cb_incremental.SetValue(True)
        self.cb_refs = wx.CheckBox(self, -1, 'Check broken references & missing resources')
        self.cb_refs.SetValue(True)
        self.cb_orphans = wx.CheckBox(self, -1, 'Check unused (orphan) resources')
        self.cb_orphans.SetValue(False)

        self.run_btn = wx.Button(self, -1, 'Build')
        self.run_btn.Bind(wx.EVT_BUTTON, self._on_run)
        self.goto_btn = wx.Button(self, -1, 'Go to Error')
        self.goto_btn.Enable(False)
        self.goto_btn.Bind(wx.EVT_BUTTON, self._on_goto_selected)
        self.summary_lbl = wx.StaticText(self, -1, 'Choose build checks and click Build.')

        self.issues_list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.issues_list.InsertColumn(0, 'Severity', width=70)
        self.issues_list.InsertColumn(1, 'Resource', width=140)
        self.issues_list.InsertColumn(2, 'Line', width=55)
        self.issues_list.InsertColumn(3, 'Message', width=340)
        self.issues_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_issue_activated)
        self.issues_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_issue_selected)

        self.results = wx.TextCtrl(
            self, -1, '', style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 90),
        )

        sizer = wx.BoxSizer(wx.VERTICAL)
        for cb in (self.cb_compile, self.cb_incremental, self.cb_refs, self.cb_orphans):
            sizer.Add(cb, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(self.run_btn, 0, wx.RIGHT, 8)
        row.Add(self.goto_btn, 0, wx.RIGHT, 10)
        row.Add(self.summary_lbl, 1, wx.ALIGN_CENTER_VERTICAL)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.issues_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(self.results, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.CreateButtonSizer(wx.CLOSE), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

    def run_build(self):
        from neveredit.edit.module_builder import build_module_report
        report = build_module_report(
            self.library,
            compile_scripts=bool(self.cb_compile.GetValue()),
            compiler_path=self.compiler_path,
            nwn_dir=self.nwn_dir,
            compiler_mode=self.compiler_mode,
            incremental=bool(self.cb_incremental.GetValue()),
        )
        self.last_report = report
        self._issue_rows = []
        self.issues_list.DeleteAllItems()
        self.goto_btn.Enable(False)

        lines = [
            'Build finished: {} compiled, {} skipped, {} failed, {} issue(s).'.format(
                report.compiled_ok, report.compiled_skipped, report.compiled_failed, len(report.issues),
            )
        ]
        if self.cb_refs.GetValue() or report.compiled_failed > 0:
            for issue in report.issues:
                if not self.cb_refs.GetValue() and not issue.resource.lower().endswith('.nss'):
                    continue
                self._issue_rows.append(issue)
                idx = self.issues_list.InsertItem(self.issues_list.GetItemCount(), issue.severity.upper())
                self.issues_list.SetItem(idx, 1, issue.resource)
                self.issues_list.SetItem(idx, 2, str(issue.line) if issue.line else '')
                self.issues_list.SetItem(idx, 3, issue.message)
                loc = ':{}'.format(issue.line) if issue.line else ''
                lines.append('[{}] {}{}: {}'.format(issue.severity.upper(), issue.resource, loc, issue.message))
        if self.cb_orphans.GetValue():
            orphans = find_orphan_resources(self.library)
            lines.append('')
            lines.append('Unused (orphan) resources: {}'.format(len(orphans)))
            for ent in orphans[:50]:
                lines.append('  - {}.{}'.format(ent.resref, ent.ext.lower()))
        self.summary_lbl.SetLabel(lines[0])
        self.results.SetValue('\n'.join(lines))
        return report

    def _on_issue_selected(self, _event=None):
        sel = self.issues_list.GetFirstSelected()
        self.goto_btn.Enable(0 <= sel < len(self._issue_rows) and self._on_open_issue is not None)

    def _on_issue_activated(self, event):
        idx = event.GetIndex()
        self._activate_issue(idx)

    def _on_goto_selected(self, _event=None):
        sel = self.issues_list.GetFirstSelected()
        self._activate_issue(sel)

    def _activate_issue(self, idx):
        if not (0 <= idx < len(self._issue_rows)) or self._on_open_issue is None:
            return
        issue = self._issue_rows[idx]
        self._on_open_issue(issue.resource, issue.line)

    def _on_run(self, _event=None):
        self.run_build()


class UpdateInstancesDialog(wx.Dialog):
    """Selective category picker for Update Instances from Blueprint."""

    def __init__(self, parent, resref, ext=''):
        super().__init__(
            parent, title='Update Instances — {}.{}'.format(resref, str(ext).lower()),
            size=(480, 360), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        from neveredit.edit.blueprint_sync import UPDATE_INSTANCE_CATEGORIES
        self._categories = list(UPDATE_INSTANCE_CATEGORIES)

        lbl = wx.StaticText(
            self, -1,
            'Select which field categories to overwrite on all placed instances:',
        )
        self.check_list = wx.CheckListBox(
            self, -1, choices=[label for _, label in self._categories],
        )
        for i in range(len(self._categories)):
            self.check_list.Check(i, True)

        sel_row = wx.BoxSizer(wx.HORIZONTAL)
        all_btn = wx.Button(self, -1, 'Select All', style=wx.BU_EXACTFIT)
        none_btn = wx.Button(self, -1, 'Select None', style=wx.BU_EXACTFIT)
        all_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all(True))
        none_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all(False))
        sel_row.Add(all_btn, 0, wx.RIGHT, 6)
        sel_row.Add(none_btn, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(lbl, 0, wx.ALL, 8)
        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(sel_row, 0, wx.ALL, 8)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _set_all(self, flag):
        for i in range(len(self._categories)):
            self.check_list.Check(i, flag)

    def get_selected_categories(self):
        return {
            self._categories[i][0]
            for i in range(len(self._categories))
            if self.check_list.IsChecked(i)
        }
