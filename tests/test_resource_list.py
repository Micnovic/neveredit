"""Tests for the virtual resource list used by the modern browser."""

from types import SimpleNamespace

import wx

from neveredit.modernui.main_frame import ResourceListCtrl
from neveredit.modernui.resource_kinds import kind_for_extension


def _entry(name, ext, size, source):
    return SimpleNamespace(
        name=name, ext=ext, size=size, source=source,
        kind=kind_for_extension(ext),
    )


def test_virtual_list_reads_visible_rows_from_entries():
    app = wx.App(False)
    frame = wx.Frame(None)
    try:
        control = ResourceListCtrl(frame)
        control.SetEntries([
            _entry('area.ARE', 'ARE', 1234, 'module'),
            _entry('tile.TGA', 'TGA', 812, 'game'),
        ])

        assert control.GetItemCount() == 2
        assert control.OnGetItemText(0, 0) == 'area.ARE'
        assert control.OnGetItemText(0, 1) == 'Area'
        assert control.OnGetItemText(0, 3) == '1.2 KiB'
        assert control.OnGetItemText(1, 2) == 'TGA'
        assert control.OnGetItemText(1, 4) == 'game'
        assert control.OnGetItemText(99, 0) == ''

        control.SetEntries([])
        assert control.GetItemCount() == 0
        assert control.OnGetItemText(0, 0) == ''
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()
