"""Preferences dialog for the modern browser."""

import wx

from neveredit.edit.script_compiler import detect_compiler_flavor, find_script_compiler
from neveredit.util.nwn_paths import find_nwn_dir, find_nwn_key


class PreferencesDialog(wx.Dialog):
    def __init__(self, parent, prefs):
        super().__init__(parent, -1, 'Preferences', size=(660, 350))
        self.prefs = prefs
        values = prefs.values

        nwn_dir = values.get('NWNAppDir') or ''
        extract_dir = values.get('ExtractDir') or ''
        compiler_path = values.get('ScriptCompilerPath') or ''
        compiler_mode = values.get('ScriptCompilerMode')
        if compiler_mode not in ('builtin', 'external'):
            compiler_mode = 'external' if compiler_path else 'builtin'
        backup_before_save = bool(values.get('BackupBeforeSave', True))
        max_backups = max(1, min(50, int(values.get('MaxBackups', 5) or 5)))
        autosave_enabled = bool(values.get('AutosaveEnabled', False))
        autosave_interval = max(1, min(60, int(values.get('AutosaveIntervalMin', 5) or 5)))
        context_buttons = bool(values.get('ContextButtons', True))

        grid = wx.FlexGridSizer(cols=3, vgap=10, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, -1, 'NWN directory:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.nwn_picker = wx.DirPickerCtrl(
            self, -1, path=nwn_dir, message='Select the NWN data directory',
            style=wx.DIRP_USE_TEXTCTRL | wx.DIRP_DIR_MUST_EXIST,
        )
        grid.Add(self.nwn_picker, 1, wx.EXPAND)
        auto = wx.Button(self, -1, 'Auto-detect')
        auto.Bind(wx.EVT_BUTTON, self.on_auto_detect)
        grid.Add(auto, 0, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Default extract folder:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.extract_picker = wx.DirPickerCtrl(
            self, -1, path=extract_dir, message='Select a default extraction folder',
            style=wx.DIRP_USE_TEXTCTRL,
        )
        grid.Add(self.extract_picker, 1, wx.EXPAND)
        grid.Add((0, 0))

        grid.Add(wx.StaticText(self, -1, 'Script compiler:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.compiler_mode_choice = wx.Choice(
            self, -1, choices=['Built-in (Python)', 'External binary'],
        )
        self.compiler_mode_choice.SetSelection(1 if compiler_mode == 'external' else 0)
        self.compiler_mode_choice.Bind(wx.EVT_CHOICE, self.on_compiler_mode_changed)
        grid.Add(self.compiler_mode_choice, 1, wx.EXPAND)
        grid.Add((0, 0))

        self.compiler_binary_label = wx.StaticText(self, -1, 'Compiler binary:')
        grid.Add(self.compiler_binary_label, 0, wx.ALIGN_CENTER_VERTICAL)
        self.compiler_picker = wx.FilePickerCtrl(
            self, -1, path=compiler_path,
            message='Select nwn_script_comp or nwnsc executable',
            style=wx.FLP_USE_TEXTCTRL | wx.FLP_OPEN,
        )
        self.compiler_picker.Bind(wx.EVT_FILEPICKER_CHANGED, self.on_compiler_path_changed)
        grid.Add(self.compiler_picker, 1, wx.EXPAND)
        self.auto_comp_btn = wx.Button(self, -1, 'Auto-detect')
        self.auto_comp_btn.Bind(wx.EVT_BUTTON, self.on_auto_detect_compiler)
        grid.Add(self.auto_comp_btn, 0, wx.EXPAND)

        grid.Add((0, 0))
        self.compiler_info = wx.StaticText(self, -1, '')
        grid.Add(self.compiler_info, 1, wx.EXPAND)
        grid.Add((0, 0))

        grid.Add(wx.StaticText(self, -1, 'Module backups:'), 0, wx.ALIGN_CENTER_VERTICAL)
        bak_row = wx.BoxSizer(wx.HORIZONTAL)
        self.backup_cb = wx.CheckBox(self, -1, 'Backup before save/build')
        self.backup_cb.SetValue(backup_before_save)
        self.max_backups_spin = wx.SpinCtrl(self, -1, min=1, max=50, initial=max_backups, size=(65, -1))
        bak_row.Add(self.backup_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        bak_row.Add(wx.StaticText(self, -1, 'Keep:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        bak_row.Add(self.max_backups_spin, 0)
        grid.Add(bak_row, 1, wx.EXPAND)
        grid.Add((0, 0))

        grid.Add(wx.StaticText(self, -1, 'Autosave:'), 0, wx.ALIGN_CENTER_VERTICAL)
        auto_row = wx.BoxSizer(wx.HORIZONTAL)
        self.autosave_cb = wx.CheckBox(self, -1, 'Enable autosave every')
        self.autosave_cb.SetValue(autosave_enabled)
        self.autosave_spin = wx.SpinCtrl(self, -1, min=1, max=60, initial=autosave_interval, size=(65, -1))
        auto_row.Add(self.autosave_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        auto_row.Add(self.autosave_spin, 0, wx.RIGHT, 4)
        auto_row.Add(wx.StaticText(self, -1, 'min'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(auto_row, 1, wx.EXPAND)
        grid.Add((0, 0))

        grid.Add(wx.StaticText(self, -1, 'Toolbar:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.context_buttons_cb = wx.CheckBox(
            self, -1, 'Context buttons (show only active buttons)',
        )
        self.context_buttons_cb.SetValue(context_buttons)
        grid.Add(self.context_buttons_cb, 1, wx.EXPAND)
        grid.Add((0, 0))

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        ok = wx.Button(self, wx.ID_OK, 'OK')
        cancel = wx.Button(self, wx.ID_CANCEL, 'Cancel')
        ok.Bind(wx.EVT_BUTTON, self.on_ok)
        ok.SetDefault()
        buttons.Add(ok, 0, wx.ALL, 6)
        buttons.Add(cancel, 0, wx.ALL, 6)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self._update_compiler_controls()
        self.Layout()

    def _is_external_mode(self):
        return self.compiler_mode_choice.GetSelection() == 1

    def _update_compiler_controls(self):
        is_ext = self._is_external_mode()
        self.compiler_binary_label.Enable(is_ext)
        self.compiler_picker.Enable(is_ext)
        self.auto_comp_btn.Enable(is_ext)
        if not is_ext:
            self.compiler_info.SetLabel('Using built-in Python NWScript compiler.')
        else:
            path = (self.compiler_picker.GetPath() or '').strip()
            if path:
                flavor = detect_compiler_flavor(path, probe=False)
                self.compiler_info.SetLabel('Detected external adapter: {}'.format(flavor))
            else:
                self.compiler_info.SetLabel('Select nwnsc or nwn_script_comp binary (or click Auto-detect).')

    def on_compiler_mode_changed(self, event):
        self._update_compiler_controls()

    def on_compiler_path_changed(self, event):
        self._update_compiler_controls()

    def on_auto_detect(self, event):
        path = find_nwn_dir(self.nwn_picker.GetPath() or None)
        if find_nwn_key(path):
            self.nwn_picker.SetPath(path)
        else:
            wx.MessageBox(
                'Could not find NWN key files automatically. '
                'Choose the folder manually.',
                'NWN directory not found', wx.OK | wx.ICON_INFORMATION, self,
            )

    def on_auto_detect_compiler(self, event):
        found = find_script_compiler(nwn_dir=self.nwn_picker.GetPath() or None)
        if found:
            self.compiler_picker.SetPath(found)
            self._update_compiler_controls()
        else:
            wx.MessageBox(
                'Could not find nwn_script_comp or nwnsc automatically. '
                'Choose the executable manually.',
                'Script compiler not found', wx.OK | wx.ICON_INFORMATION, self,
            )

    def on_ok(self, event):
        self.prefs['NWNAppDir'] = self.nwn_picker.GetPath() or None
        self.prefs['ExtractDir'] = self.extract_picker.GetPath() or ''
        self.prefs['ScriptCompilerMode'] = 'external' if self._is_external_mode() else 'builtin'
        self.prefs['ScriptCompilerPath'] = self.compiler_picker.GetPath() or ''
        self.prefs['BackupBeforeSave'] = bool(self.backup_cb.GetValue())
        self.prefs['MaxBackups'] = int(self.max_backups_spin.GetValue())
        self.prefs['AutosaveEnabled'] = bool(self.autosave_cb.GetValue())
        self.prefs['AutosaveIntervalMin'] = int(self.autosave_spin.GetValue())
        self.prefs['ContextButtons'] = bool(self.context_buttons_cb.GetValue())
        self.prefs.save()
        self.EndModal(wx.ID_OK)
