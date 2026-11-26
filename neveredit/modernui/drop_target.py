"""Drag-and-drop support for ERF-family module files."""

import wx

from .archive import is_supported_archive


class ModuleDropTarget(wx.FileDropTarget):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def OnDropFiles(self, x, y, filenames):
        supported = [path for path in filenames if is_supported_archive(path)]
        if not supported:
            wx.CallAfter(self.callback.on_unsupported_drop, filenames)
            return False
        for path in supported:
            wx.CallAfter(self.callback.open_module, path)
        return True
