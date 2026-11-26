"""A small logging panel that mirrors neveredit log records into the UI."""

import logging

import wx


class LogPanel(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.text = wx.TextCtrl(
            self, -1, '',
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
        )
        self.text.SetBackgroundColour(wx.Colour(245, 245, 245))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 1, wx.EXPAND | wx.ALL, 2)
        self.SetSizer(sizer)

    def AppendText(self, message):
        self.text.AppendText(message)
        self.text.ShowPosition(self.text.GetLastPosition())

    def Clear(self):
        self.text.Clear()


class WxLogHandler(logging.Handler):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))

    def emit(self, record):
        message = self.format(record) + '\n'
        wx.CallAfter(self.panel.AppendText, message)
