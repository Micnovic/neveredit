"""Preferences dialog for the modern browser."""

import os

import wx

from neveredit.util.nwn_paths import find_nwn_dir


class PreferencesDialog(wx.Dialog):
    def __init__(self, parent, prefs):
        super().__init__(parent, -1, 'Preferences', size=(640, 260))
        self.prefs = prefs
        values = prefs.values

        nwn_dir = values.get('NWNAppDir') or ''
        extract_dir = values.get('ExtractDir') or ''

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
        self.Layout()

    def on_auto_detect(self, event):
        path = find_nwn_dir(self.nwn_picker.GetPath() or None)
        if path and os.path.isfile(os.path.join(path, 'chitin.key')):
            self.nwn_picker.SetPath(path)
        else:
            wx.MessageBox(
                'Could not find chitin.key automatically. Choose the folder manually.',
                'NWN directory not found', wx.OK | wx.ICON_INFORMATION, self,
            )

    def on_ok(self, event):
        self.prefs['NWNAppDir'] = self.nwn_picker.GetPath() or None
        self.prefs['ExtractDir'] = self.extract_picker.GetPath() or ''
        self.prefs.save()
        self.EndModal(wx.ID_OK)
