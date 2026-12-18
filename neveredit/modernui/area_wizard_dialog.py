"""Area Wizard and Resize Area dialogs for the modern UI."""

import wx

from neveredit.edit.area_factory import COMMON_TILESETS
from neveredit.edit.module_factory import validate_resref


class AreaWizardDialog(wx.Dialog):
    """Modal dialog for creating a new NWN area (ARE + GIT + GIC)."""

    def __init__(self, parent, library=None):
        super().__init__(
            parent, -1, 'New Area Wizard',
            size=(440, 320),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.result_params = None

        tilesets = list(COMMON_TILESETS)
        known = {resref for resref, _ in tilesets}
        if library is not None:
            for entry in library.list_entries(extension='SET'):
                ref = entry.resref.lower()
                if ref and ref not in known:
                    known.add(ref)
                    tilesets.append((ref, '{} ({})'.format(ref, entry.source)))
        self._tilesets = tilesets

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, -1, 'ResRef (<=16 chars):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.resref_ctrl = wx.TextCtrl(self, -1, 'new_area')
        grid.Add(self.resref_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Area Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.name_ctrl = wx.TextCtrl(self, -1, 'New Area')
        grid.Add(self.name_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Tileset:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tileset_choice = wx.Choice(self, -1, choices=[label for _, label in tilesets])
        self.tileset_choice.SetSelection(0)
        grid.Add(self.tileset_choice, 1, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Width (tiles, 1-32):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.width_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=4)
        grid.Add(self.width_ctrl, 0)

        grid.Add(wx.StaticText(self, -1, 'Height (tiles, 1-32):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.height_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=4)
        grid.Add(self.height_ctrl, 0)

        flags_row = wx.BoxSizer(wx.HORIZONTAL)
        self.interior_cb = wx.CheckBox(self, -1, 'Interior')
        self.underground_cb = wx.CheckBox(self, -1, 'Underground')
        self.natural_cb = wx.CheckBox(self, -1, 'Natural')
        self.natural_cb.SetValue(True)
        flags_row.Add(self.interior_cb, 0, wx.RIGHT, 12)
        flags_row.Add(self.underground_cb, 0, wx.RIGHT, 12)
        flags_row.Add(self.natural_cb, 0)

        self.error_label = wx.StaticText(self, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        sizer.Add(flags_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        sizer.Add(self.error_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _on_ok(self, _event):
        try:
            resref = validate_resref(self.resref_ctrl.GetValue())
        except ValueError as exc:
            self.error_label.SetLabel(str(exc))
            return
        sel = self.tileset_choice.GetSelection()
        tileset = self._tilesets[sel][0] if 0 <= sel < len(self._tilesets) else 'ttr01'
        self.result_params = {
            'resref': resref,
            'name': self.name_ctrl.GetValue().strip() or resref,
            'tileset': tileset,
            'width': int(self.width_ctrl.GetValue()),
            'height': int(self.height_ctrl.GetValue()),
            'interior': bool(self.interior_cb.GetValue()),
            'underground': bool(self.underground_cb.GetValue()),
            'natural': bool(self.natural_cb.GetValue()),
        }
        self.EndModal(wx.ID_OK)


class ResizeAreaDialog(wx.Dialog):
    """Modal dialog for resizing an existing ARE map."""

    def __init__(self, parent, current_width, current_height):
        super().__init__(parent, -1, 'Resize Area', size=(320, 175))
        self.result_size = None

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.Add(wx.StaticText(self, -1, 'New Width (1-32):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.width_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=max(1, min(32, int(current_width))))
        grid.Add(self.width_ctrl, 0)

        grid.Add(wx.StaticText(self, -1, 'New Height (1-32):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.height_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=max(1, min(32, int(current_height))))
        grid.Add(self.height_ctrl, 0)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _on_ok(self, _event):
        self.result_size = (int(self.width_ctrl.GetValue()), int(self.height_ctrl.GetValue()))
        self.EndModal(wx.ID_OK)
