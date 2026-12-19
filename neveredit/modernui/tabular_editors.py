"""Tabular GFF editors for GIC (area instance comments), PTM, and PTT."""

import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import execute_gff_updates


_GIC_LISTS = (
    ('Creature List', 'Creature'),
    ('Door List', 'Door'),
    ('Encounter List', 'Encounter'),
    ('List', 'Item'),
    ('Placeable List', 'Placeable'),
    ('SoundList', 'Sound'),
    ('StoreList', 'Store'),
    ('TriggerList', 'Trigger'),
    ('WaypointList', 'Waypoint'),
)


class GICEditorPanel(wx.Panel):
    """Tabular editor for ``.gic`` area instance comments."""

    def __init__(self, parent, gff, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._rows = []  # [(list_name, category, index, comment)]
        self._load_rows()

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Category', width=110)
        self.list_ctrl.InsertColumn(1, 'Index', width=60)
        self.list_ctrl.InsertColumn(2, 'Comment', width=420)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.ALL, 6)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        self.comment_ctrl = wx.TextCtrl(self, -1, '')
        self.comment_ctrl.SetHint('Select a row to edit its GIC comment...')
        self.comment_ctrl.Enable(self.editable)
        self.set_btn = wx.Button(self, -1, 'Update Comment', style=wx.BU_EXACTFIT)
        self.set_btn.Enable(self.editable)
        self.set_btn.Bind(wx.EVT_BUTTON, self._on_update_comment)
        edit_row.Add(self.comment_ctrl, 1, wx.RIGHT, 6)
        edit_row.Add(self.set_btn, 0)
        sizer.Add(edit_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.SetSizer(sizer)
        self._refresh()

    def _load_rows(self):
        self._rows = []
        root = self.gff.getRoot()
        for list_name, cat in _GIC_LISTS:
            items = root.entries.get(list_name, ([],))[0] or []
            for idx, st in enumerate(items):
                if isinstance(st, GFFStruct):
                    comment = str(st.entries.get('Comment', ('',))[0] or '')
                    self._rows.append([list_name, cat, idx, comment])

    def _refresh(self):
        self.list_ctrl.DeleteAllItems()
        for _ln, cat, idx, comment in self._rows:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), cat)
            self.list_ctrl.SetItem(r, 1, str(idx))
            self.list_ctrl.SetItem(r, 2, comment)

    def _on_select(self, _event):
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self._rows):
            self.comment_ctrl.SetValue(self._rows[sel][3])

    def set_row_comment(self, row_index, comment):
        if not (0 <= row_index < len(self._rows)):
            return False
        list_name, _cat, idx, _old = self._rows[row_index]
        self._rows[row_index][3] = str(comment)
        root = self.gff.getRoot()
        items = list(root.entries.get(list_name, ([],))[0] or [])
        if 0 <= idx < len(items):
            items[idx].entries['Comment'] = (str(comment), 'CExoString')
            execute_gff_updates(
                self.gff, [(list_name, 'List', items)],
                entry=self.entry, workspace=self.workspace, source=self,
                label='Edit GIC Comment',
            )
        self._refresh()
        return True

    def _on_update_comment(self, _event):
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self._rows):
            self.set_row_comment(sel, self.comment_ctrl.GetValue())


class PaletteTablePanel(wx.Panel):
    """Tabular inspector/editor for ``.ptm`` and ``.ptt`` plot/palette GFF files."""

    def __init__(self, parent, gff, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self._rows = self._flatten_root(gff.getRoot())

        self.search = wx.SearchCtrl(self, -1)
        self.search.SetDescriptiveText('Filter fields...')
        self.search.Bind(wx.EVT_TEXT, self._on_filter)

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Path', width=240)
        self.list_ctrl.InsertColumn(1, 'Type', width=90)
        self.list_ctrl.InsertColumn(2, 'Value', width=320)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.search, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self._populate(self._rows)

    @classmethod
    def _flatten_root(cls, st, prefix=''):
        rows = []
        if not isinstance(st, GFFStruct):
            return rows
        for name, (val, ftype) in st.entries.items():
            path = '{}.{}'.format(prefix, name) if prefix else name
            if isinstance(val, list):
                rows.append((path, 'List', '{} item(s)'.format(len(val))))
                for idx, item in enumerate(val):
                    rows.extend(cls._flatten_root(item, '{}[{}]'.format(path, idx)))
            elif isinstance(val, GFFStruct):
                rows.extend(cls._flatten_root(val, path))
            else:
                rows.append((path, str(ftype), str(val)))
        return rows

    def _populate(self, rows):
        self.list_ctrl.DeleteAllItems()
        for path, ftype, val in rows:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), path)
            self.list_ctrl.SetItem(r, 1, ftype)
            self.list_ctrl.SetItem(r, 2, val)

    def _on_filter(self, _event):
        q = self.search.GetValue().strip().lower()
        if not q:
            self._populate(self._rows)
        else:
            self._populate([
                row for row in self._rows
                if q in row[0].lower() or q in row[2].lower()
            ])
