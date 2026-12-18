"""Virtualized TLK viewer/editor without the 1000-entry limit."""

import wx

from neveredit.file.TLKWriter import write_tlk_bytes


class _VirtualTLKList(wx.ListCtrl):
    def __init__(self, parent, rows):
        super().__init__(parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL)
        self.InsertColumn(0, 'StrRef', width=80)
        self.InsertColumn(1, 'Text', width=560)
        self._rows = list(rows)
        self.SetItemCount(len(self._rows))

    def set_rows(self, rows):
        self._rows = list(rows)
        self.SetItemCount(len(self._rows))
        self.Refresh()

    def OnGetItemText(self, item, column):
        if not 0 <= item < len(self._rows):
            return ''
        sid, text = self._rows[item]
        return str(sid) if column == 0 else str(text)


class TLKEditorPanel(wx.Panel):
    """Virtualized searchable TLK string table viewer/editor."""

    def __init__(self, parent, lines):
        super().__init__(parent)
        self._all_rows = []
        for idx, item in enumerate(lines or ()):
            if isinstance(item, tuple) and len(item) >= 2:
                self._all_rows.append((int(item[0]), str(item[1])))
            else:
                text = str(item)
                sid_str, sep, rest = text.partition(': ')
                if sep and sid_str.isdigit():
                    self._all_rows.append((int(sid_str), rest))
                else:
                    self._all_rows.append((idx, text))
        self._filtered = list(self._all_rows)

        top = wx.BoxSizer(wx.HORIZONTAL)
        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText('Filter TLK entries by StrRef or text...')
        self.search.Bind(wx.EVT_TEXT, self._on_filter)
        self.count_label = wx.StaticText(self, -1, '{} entries'.format(len(self._all_rows)))
        top.Add(self.search, 1, wx.EXPAND | wx.RIGHT, 8)
        top.Add(self.count_label, 0, wx.ALIGN_CENTER_VERTICAL)

        self.list_ctrl = _VirtualTLKList(self, self._filtered)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        self.edit_ctrl = wx.TextCtrl(self, -1, '')
        update_btn = wx.Button(self, -1, 'Update Entry', style=wx.BU_EXACTFIT)
        update_btn.Bind(wx.EVT_BUTTON, self._on_update_entry)
        save_btn = wx.Button(self, -1, 'Save As .tlk...', style=wx.BU_EXACTFIT)
        save_btn.Bind(wx.EVT_BUTTON, self._on_save_tlk)
        edit_row.Add(self.edit_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        edit_row.Add(update_btn, 0, wx.RIGHT, 4)
        edit_row.Add(save_btn, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND)
        sizer.Add(edit_row, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(sizer)

    def _on_filter(self, _event):
        q = self.search.GetValue().strip().lower()
        if not q:
            self._filtered = list(self._all_rows)
        else:
            self._filtered = [
                (sid, txt) for sid, txt in self._all_rows
                if q in str(sid) or q in txt.lower()
            ]
        self.list_ctrl.set_rows(self._filtered)

    def _on_save_tlk(self, _event):
        dlg = wx.FileDialog(
            self, 'Save Talk Table',
            defaultFile='custom.tlk',
            wildcard='NWN Talk Table (*.tlk)|*.tlk|All files|*.*',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dlg.ShowModal() == wx.ID_OK:
            path = dlg.GetPath()
            with open(path, 'wb') as out:
                out.write(write_tlk_bytes(self._all_rows))
        dlg.Destroy()
        self.count_label.SetLabel('{}/{} entries'.format(len(self._filtered), len(self._all_rows)))

    def _on_select(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self._filtered):
            self.edit_ctrl.SetValue(self._filtered[idx][1])
        event.Skip()

    def _on_update_entry(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        if not (0 <= idx < len(self._filtered)):
            return
        sid, _old = self._filtered[idx]
        new_text = self.edit_ctrl.GetValue()
        self._filtered[idx] = (sid, new_text)
        for i, (orig_sid, _) in enumerate(self._all_rows):
            if orig_sid == sid:
                self._all_rows[i] = (sid, new_text)
                break
        self.list_ctrl.set_rows(self._filtered)

    def _on_save_tlk(self, _event):
        dlg = wx.FileDialog(
            self, 'Save Talk Table',
            defaultFile='custom.tlk',
            wildcard='NWN Talk Table (*.tlk)|*.tlk|All files|*.*',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dlg.ShowModal() == wx.ID_OK:
            path = dlg.GetPath()
            with open(path, 'wb') as out:
                out.write(write_tlk_bytes(self._all_rows))
        dlg.Destroy()
