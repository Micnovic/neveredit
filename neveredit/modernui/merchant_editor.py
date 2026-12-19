"""Specialized editor for NWN Merchant / Store (UTM) blueprints."""

import wx

from neveredit.edit import (
    CompoundCommand,
    FieldStep,
    GFFPath,
    SetFieldValueCommand,
)


STORE_PANELS = (
    (0, 'Armor'),
    (1, 'Misc'),
    (2, 'Potions / Scrolls'),
    (3, 'Rings / Amulets'),
    (4, 'Weapons'),
)


class MerchantEditorPanel(wx.Panel):
    """5-tab inventory & pricing editor for NWN Merchant (UTM) resources."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self._key = entry.key if entry is not None else None
        self._editable = bool(workspace is not None and self._key is not None)

        root = gff.getRoot()
        top_grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=8)
        top_grid.AddGrowableCol(1, 1)
        top_grid.AddGrowableCol(3, 1)

        self.tag_ctrl = wx.TextCtrl(self, -1, str(root.entries.get('Tag', ('',))[0] or ''))
        self.markup_ctrl = wx.SpinCtrl(
            self, -1, min=1, max=1000,
            initial=int(root.entries.get('MarkUp', (100,))[0] or 100),
        )
        self.markdown_ctrl = wx.SpinCtrl(
            self, -1, min=0, max=1000,
            initial=int(root.entries.get('MarkDown', (50,))[0] or 50),
        )
        self.gold_ctrl = wx.SpinCtrl(
            self, -1, min=-1, max=99999999,
            initial=int(root.entries.get('StoreGold', (-1,))[0] or -1),
        )
        self.max_buy_ctrl = wx.SpinCtrl(
            self, -1, min=-1, max=99999999,
            initial=int(root.entries.get('MaxBuyPrice', (-1,))[0] or -1),
        )
        self.bm_cb = wx.CheckBox(self, -1, 'Black Market')
        self.bm_cb.SetValue(bool(int(root.entries.get('BlackMarket', (0,))[0] or 0)))

        for label, ctrl in (
            ('Tag:', self.tag_ctrl),
            ('MarkUp %:', self.markup_ctrl),
            ('MarkDown %:', self.markdown_ctrl),
            ('Store Gold (-1=inf):', self.gold_ctrl),
            ('Max Buy (-1=inf):', self.max_buy_ctrl),
            ('', self.bm_cb),
        ):
            top_grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            top_grid.Add(ctrl, 1, wx.EXPAND)

        self.notebook = wx.Notebook(self, -1)
        self._tab_lists = {}
        store_list = root.entries.get('StoreList', ([],))[0] or []
        panel_items = {pid: [] for pid, _ in STORE_PANELS}
        for st in store_list:
            pid = int(getattr(st, 'struct_id', 0) or 0)
            items = st.entries.get('ItemList', ([],))[0] or []
            panel_items.setdefault(pid, []).extend(items)

        for pid, title in STORE_PANELS:
            lc = wx.ListCtrl(self.notebook, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
            lc.InsertColumn(0, 'Item ResRef', width=200)
            lc.InsertColumn(1, 'Infinite', width=70)
            lc.InsertColumn(2, 'Pos (X, Y)', width=80)
            for item_st in panel_items.get(pid, ()):
                resref = str(item_st.entries.get('InventoryRes', ('',))[0] or '')
                inf = 'Yes' if int(item_st.entries.get('Infinite', (0,))[0] or 0) else 'No'
                px = int(item_st.entries.get('Repos_PosX', (0,))[0] or 0)
                py = int(item_st.entries.get('Repos_PosY', (0,))[0] or 0)
                row = lc.InsertItem(lc.GetItemCount(), resref)
                lc.SetItem(row, 1, inf)
                lc.SetItem(row, 2, '{}, {}'.format(px, py))
            self.notebook.AddPage(lc, '{} ({})'.format(title, len(panel_items.get(pid, ()))))
            self._tab_lists[pid] = lc

        self.apply_btn = wx.Button(self, -1, 'Apply Store Pricing')
        self.apply_btn.Enable(self._editable)
        self.apply_btn.Bind(wx.EVT_BUTTON, self._on_apply)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top_grid, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

    def _on_apply(self, _event=None):
        if not self._editable:
            return
        root = self.gff.getRoot()
        cmds = []
        for field, val in (
            ('Tag', self.tag_ctrl.GetValue().strip()),
            ('MarkUp', int(self.markup_ctrl.GetValue())),
            ('MarkDown', int(self.markdown_ctrl.GetValue())),
            ('StoreGold', int(self.gold_ctrl.GetValue())),
            ('MaxBuyPrice', int(self.max_buy_ctrl.GetValue())),
            ('BlackMarket', 1 if self.bm_cb.GetValue() else 0),
        ):
            if field in root.entries:
                cmds.append(SetFieldValueCommand(self.gff, GFFPath((FieldStep(field),)), val))
        if cmds:
            cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Edit Merchant')
            self.workspace.execute_command(self._key, cmd, source=self)
