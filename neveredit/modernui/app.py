"""Application entry point for the modern neveredit browser."""

import argparse
import sys

import wx

from .main_frame import MainFrame


class ModernNeverEditApp(wx.App):
    def OnInit(self):
        self.SetAppName('NeverEditModern')
        self.SetVendorName('neveredit')
        self.frame = MainFrame(None, title='NeverEdit — Resource Browser')
        self.SetTopWindow(self.frame)
        self.frame.Show()
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Browse and extract resources from NWN module files.',
    )
    parser.add_argument('module', nargs='?', help='optional .mod/.erf/.hak file to open')
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    app = ModernNeverEditApp(redirect=False)
    if args.module:
        wx.CallAfter(app.frame.open_module, args.module)
    app.MainLoop()
    return 0
