"""Script picker view and modal dialog (Module / Hak / Game lists with search)."""

import re

import wx


_SCRIPT_EXTENSIONS = ('NSS', 'NCS')
_RESREF_RE = re.compile(r'^[A-Za-z0-9_]{1,16}$')
_SOURCES = (
    ('module', 'Module'),
    ('hak', 'Hak'),
    ('game', 'Game'),
)


def collect_scripts_by_source(library):
    """Return ``{'module': [...], 'hak': [...], 'game': [...]}`` of sorted script resrefs."""
    buckets = {src: set() for src, _label in _SOURCES}
    if library is None:
        return {src: [] for src, _label in _SOURCES}
    for src, _label in _SOURCES:
        seen = {}
        for ext in _SCRIPT_EXTENSIONS:
            for entry in library.list_entries(extension=ext, source=src):
                resref = str(getattr(entry, 'resref', '') or '').strip()
                if not resref:
                    continue
                key = resref.lower()
                if key not in seen:
                    seen[key] = resref
        buckets[src] = sorted(seen.values(), key=str.lower)
    return buckets


class ScriptPickerPanel(wx.Panel):
    """Reusable script picker view with search bar and Module / Hak / Game lists."""

    def __init__(self, parent, library=None, initial_script='',
                 on_selection_changed=None, on_activate=None):
        super().__init__(parent)
        self.library = library
        self._on_selection_changed = on_selection_changed
        self._on_activate = on_activate
        self._all_scripts = collect_scripts_by_source(library)
        self._selected_script = ''

        self.search_ctrl = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.SetDescriptiveText('Search scripts...')
        self.search_ctrl.ShowCancelButton(True)
        self.search_ctrl.Bind(wx.EVT_TEXT, self._on_search_changed)
        self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_search_cancel)

        self.lists = {}
        lists_sizer = wx.BoxSizer(wx.HORIZONTAL)
        for idx, (src, label) in enumerate(_SOURCES):
            col_sizer = wx.BoxSizer(wx.VERTICAL)
            header = wx.StaticText(self, -1, label)
            header.SetFont(header.GetFont().Bold())
            lb = wx.ListBox(self, -1, style=wx.LB_SINGLE)
            lb.Bind(wx.EVT_LISTBOX, lambda e, s=src: self._on_list_select(s, e))
            lb.Bind(wx.EVT_LISTBOX_DCLICK, lambda e, s=src: self._on_list_activate(s, e))
            col_sizer.Add(header, 0, wx.BOTTOM, 4)
            col_sizer.Add(lb, 1, wx.EXPAND)
            flag = wx.EXPAND | (wx.LEFT if idx > 0 else 0)
            lists_sizer.Add(col_sizer, 1, flag, 8 if idx > 0 else 0)
            self.lists[src] = lb

        self.module_list = self.lists['module']
        self.hak_list = self.lists['hak']
        self.game_list = self.lists['game']

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.search_ctrl, 0, wx.EXPAND | wx.BOTTOM, 8)
        sizer.Add(lists_sizer, 1, wx.EXPAND)
        self.SetSizer(sizer)

        self._apply_filter('')
        if initial_script:
            self.select_script(initial_script)

    def _apply_filter(self, query):
        q = str(query or '').strip().lower()
        prev = self._selected_script
        new_selected = ''
        for src, _label in _SOURCES:
            lb = self.lists[src]
            items = [name for name in self._all_scripts[src] if not q or q in name.lower()]
            lb.Set(items)
            if prev and not new_selected:
                for idx, name in enumerate(items):
                    if name.lower() == prev.lower():
                        lb.SetSelection(idx)
                        new_selected = name
                        break
        self._selected_script = new_selected
        self._notify_selection_changed()

    def _on_search_changed(self, _event):
        self._apply_filter(self.search_ctrl.GetValue())

    def _on_search_cancel(self, _event):
        self.search_ctrl.SetValue('')
        self._apply_filter('')

    def _on_list_select(self, source, _event):
        lb = self.lists[source]
        sel = lb.GetSelection()
        if sel == wx.NOT_FOUND:
            self._selected_script = ''
        else:
            for other_src, other_lb in self.lists.items():
                if other_src != source:
                    other_lb.SetSelection(wx.NOT_FOUND)
            self._selected_script = lb.GetString(sel)
        self._notify_selection_changed()

    def _on_list_activate(self, source, event):
        self._on_list_select(source, event)
        if self._selected_script and callable(self._on_activate):
            self._on_activate(self._selected_script)

    def _notify_selection_changed(self):
        if callable(self._on_selection_changed):
            self._on_selection_changed(self._selected_script)

    def select_script(self, name):
        target = str(name or '').strip().lower()
        if not target:
            return False
        for src, _label in _SOURCES:
            lb = self.lists[src]
            for idx in range(lb.GetCount()):
                if lb.GetString(idx).lower() == target:
                    for other_src, other_lb in self.lists.items():
                        if other_src != src:
                            other_lb.SetSelection(wx.NOT_FOUND)
                    lb.SetSelection(idx)
                    self._selected_script = lb.GetString(idx)
                    self._notify_selection_changed()
                    return True
        return False

    def get_selected_script(self):
        return self._selected_script

    def all_script_names(self):
        names = set()
        for src, _label in _SOURCES:
            for name in self._all_scripts.get(src, ()):
                names.add(name.lower())
        return names

    def refresh(self, select_name=''):
        self._all_scripts = collect_scripts_by_source(self.library)
        if select_name:
            self.search_ctrl.SetValue('')
            self._apply_filter('')
            self.select_script(select_name)
        else:
            self._apply_filter(self.search_ctrl.GetValue())


class NewScriptNameDialog(wx.Dialog):
    """Modal dialog for entering a new script name with live duplicate/format validation."""

    def __init__(self, parent, existing_names=(), title='New Script'):
        super().__init__(
            parent, -1, title,
            size=(360, 165),
            style=wx.DEFAULT_DIALOG_STYLE,
        )
        self._existing = {str(n).strip().lower() for n in existing_names if str(n).strip()}

        label = wx.StaticText(self, -1, 'Script name (ResRef, max 16 chars):')
        self.name_ctrl = wx.TextCtrl(self, -1, '', style=wx.TE_PROCESS_ENTER)
        self.warning_label = wx.StaticText(self, -1, '')
        self.warning_label.SetForegroundColour(wx.Colour(200, 40, 40))

        btn_sizer = wx.StdDialogButtonSizer()
        self.cancel_btn = wx.Button(self, wx.ID_CANCEL, 'Cancel')
        self.ok_btn = wx.Button(self, wx.ID_OK, 'Ok')
        self.ok_btn.SetDefault()
        self.ok_btn.Enable(False)
        btn_sizer.AddButton(self.cancel_btn)
        btn_sizer.AddButton(self.ok_btn)
        btn_sizer.Realize()

        self.name_ctrl.Bind(wx.EVT_TEXT, self._on_text_changed)
        self.name_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_enter)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        sizer.Add(self.name_ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        sizer.Add(self.warning_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.AddStretchSpacer(1)
        sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()
        self.name_ctrl.SetFocus()

    def _normalized_name(self):
        raw = str(self.name_ctrl.GetValue() or '').strip()
        if raw.lower().endswith('.nss'):
            raw = raw[:-4]
        return raw.lower()

    def validate(self):
        name = self._normalized_name()
        if not name:
            return False, ''
        if not _RESREF_RE.match(name):
            return False, 'Use 1-16 ASCII letters, digits, or underscores.'
        if name in self._existing:
            return False, 'A script with this name already exists.'
        return True, ''

    def _on_text_changed(self, _event=None):
        valid, warning = self.validate()
        self.warning_label.SetLabel(warning)
        self.ok_btn.Enable(valid)
        self.Layout()

    def _on_enter(self, _event=None):
        valid, _warning = self.validate()
        if valid and self.IsModal():
            self.EndModal(wx.ID_OK)

    def get_script_name(self):
        return self._normalized_name()


class ScriptPickerDialog(wx.Dialog):
    """Modal dialog hosting :class:`ScriptPickerPanel` with New Script, Cancel, and Ok buttons."""

    def __init__(self, parent, library=None, initial_script='', title='Select Script'):
        super().__init__(
            parent, -1, title,
            size=(620, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self.ok_btn = None
        self.cancel_btn = None

        self.picker = ScriptPickerPanel(
            self,
            library=library,
            initial_script=initial_script,
            on_selection_changed=self._on_selection_changed,
            on_activate=self._on_activate,
        )

        self.new_script_btn = wx.Button(self, -1, 'New Script')
        self.new_script_btn.Enable(
            library is not None and hasattr(library, 'add_module_resource')
        )
        self.new_script_btn.Bind(wx.EVT_BUTTON, self._on_new_script)

        self.cancel_btn = wx.Button(self, wx.ID_CANCEL, 'Cancel')
        self.ok_btn = wx.Button(self, wx.ID_OK, 'Ok')
        self.ok_btn.SetDefault()

        bottom_sizer = wx.BoxSizer(wx.HORIZONTAL)
        bottom_sizer.Add(self.new_script_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        bottom_sizer.AddStretchSpacer(1)
        bottom_sizer.Add(self.cancel_btn, 0, wx.RIGHT, 8)
        bottom_sizer.Add(self.ok_btn, 0)

        self.ok_btn.Enable(bool(self.picker.get_selected_script()))

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.picker, 1, wx.EXPAND | wx.ALL, 10)
        sizer.Add(bottom_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _on_new_script(self, _event=None):
        if self.library is None or not hasattr(self.library, 'add_module_resource'):
            return
        dlg = NewScriptNameDialog(self, existing_names=self.picker.all_script_names())
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.get_script_name()
        finally:
            dlg.Destroy()
        if not name:
            return
        try:
            self.library.add_module_resource(
                name, 'NSS', b'void main()\n{\n    \n}\n', source=self,
            )
        except Exception as exc:
            wx.MessageBox(str(exc), 'Create Script Error', wx.OK | wx.ICON_ERROR, self)
            return
        self.picker.refresh(select_name=name)
        if self.IsModal():
            self.EndModal(wx.ID_OK)

    def _on_selection_changed(self, selected):
        if self.ok_btn is not None:
            self.ok_btn.Enable(bool(selected))

    def _on_activate(self, _selected):
        if self.IsModal():
            self.EndModal(wx.ID_OK)

    def get_selected_script(self):
        return self.picker.get_selected_script()
