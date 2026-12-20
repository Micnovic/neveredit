"""Specialized editor for NWN Merchant / Store (UTM) blueprints."""

import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import LocStringCtrl, ScriptHooksPanel, VarTablePanel, execute_gff_updates
from .twoda_resolver import TwoDAResolver


STORE_PANELS = (
    (0, 'Armor'),
    (1, 'Misc'),
    (2, 'Potions / Scrolls'),
    (3, 'Rings / Amulets'),
    (4, 'Weapons'),
)


def _parse_id_combo(ctrl, default=0):
    raw = ctrl.GetValue().strip()
    if ':' in raw:
        raw = raw.split(':', 1)[0].strip()
    try:
        return int(raw)
    except ValueError:
        return int(default)


class MerchantEditorPanel(wx.Panel):
    """5-tab interactive inventory, restrictions & pricing editor for NWN Merchant (UTM)."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None, resources=None):
        super().__init__(parent)
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.twoda = TwoDAResolver(resources, resolver)
        self._key = entry.key if entry is not None else None
        self._editable = bool(workspace is not None and self._key is not None)

        root = gff.getRoot()
        top_grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=8)
        top_grid.AddGrowableCol(1, 1)
        top_grid.AddGrowableCol(3, 1)

        self.name_ctrl = LocStringCtrl(
            self, root, 'LocName', resolver=resolver, editable=self._editable,
        )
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
        self.bm_markdown_ctrl = wx.SpinCtrl(
            self, -1, min=0, max=1000,
            initial=int(root.entries.get('BM_MarkDown', (15,))[0] or 15),
        )
        self.identify_price_ctrl = wx.SpinCtrl(
            self, -1, min=-1, max=999999,
            initial=int(root.entries.get('IdentifyPrice', (100,))[0] or 100),
        )

        for label, ctrl in (
            ('Name:', self.name_ctrl),
            ('Tag:', self.tag_ctrl),
            ('MarkUp %:', self.markup_ctrl),
            ('MarkDown %:', self.markdown_ctrl),
            ('Store Gold (-1=inf):', self.gold_ctrl),
            ('Max Buy (-1=inf):', self.max_buy_ctrl),
            ('BM MarkDown %:', self.bm_markdown_ctrl),
            ('Identify Price:', self.identify_price_ctrl),
            ('', self.bm_cb),
        ):
            top_grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            if ctrl is not self.name_ctrl:
                ctrl.Enable(self._editable)
            top_grid.Add(ctrl, 1, wx.EXPAND)

        # Read store panels and restrictions
        self._panel_items = self._read_store_panels(root)
        self._will_only_buy = self._read_base_item_list(root, 'WillOnlyBuy')
        self._will_not_buy = self._read_base_item_list(root, 'WillNotBuy')

        utis = sorted({
            e.resref for e in (resources.list_entries(extension='UTI') if resources else [])
        })[:400]

        self.notebook = wx.Notebook(self, -1)
        self._tab_lists = {}
        self._tab_add_ctrls = {}
        self._tab_inf_cbs = {}

        for pid, title in STORE_PANELS:
            page = wx.Panel(self.notebook)
            psizer = wx.BoxSizer(wx.VERTICAL)
            lc = wx.ListCtrl(page, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
            lc.InsertColumn(0, 'Item ResRef', width=220)
            lc.InsertColumn(1, 'Infinite', width=75)
            lc.InsertColumn(2, 'Pos (X, Y)', width=85)
            psizer.Add(lc, 1, wx.EXPAND | wx.ALL, 4)

            if self._editable:
                row = wx.BoxSizer(wx.HORIZONTAL)
                add_ctrl = wx.ComboBox(page, -1, value='', choices=utis)
                inf_cb = wx.CheckBox(page, -1, 'Infinite')
                add_btn = wx.Button(page, -1, 'Add Item', style=wx.BU_EXACTFIT)
                tog_btn = wx.Button(page, -1, 'Toggle Infinite', style=wx.BU_EXACTFIT)
                del_btn = wx.Button(page, -1, 'Remove', style=wx.BU_EXACTFIT)
                add_btn.Bind(wx.EVT_BUTTON, lambda _e, p=pid: self._on_add_item(p))
                tog_btn.Bind(wx.EVT_BUTTON, lambda _e, p=pid: self._on_toggle_infinite(p))
                del_btn.Bind(wx.EVT_BUTTON, lambda _e, p=pid: self._on_remove_item(p))
                row.Add(add_ctrl, 1, wx.RIGHT, 4)
                row.Add(inf_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
                row.Add(add_btn, 0, wx.RIGHT, 4)
                row.Add(tog_btn, 0, wx.RIGHT, 4)
                row.Add(del_btn, 0)
                psizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
                self._tab_add_ctrls[pid] = add_ctrl
                self._tab_inf_cbs[pid] = inf_cb

            page.SetSizer(psizer)
            self._tab_lists[pid] = lc
            self.notebook.AddPage(page, '{} ({})'.format(title, len(self._panel_items[pid])))
            self._refresh_panel(pid)

        self._build_restrictions_tab()
        self.notebook.AddPage(
            ScriptHooksPanel(
                self.notebook, gff,
                (('OnOpenStore', 'OnOpenStore'), ('OnStoreClosed', 'OnStoreClosed')),
                entry=entry, workspace=workspace, resources=resources, editable=self._editable,
            ),
            'Scripts',
        )
        self.notebook.AddPage(
            VarTablePanel(
                self.notebook, gff, entry=entry, workspace=workspace, editable=self._editable,
            ),
            'Variables',
        )

        self.apply_btn = wx.Button(self, -1, 'Apply Store Pricing')
        self.apply_btn.Enable(self._editable)
        self.apply_btn.Bind(wx.EVT_BUTTON, self._on_apply)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top_grid, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

    # ------------------------------------------------------------------
    # Store item helpers
    # ------------------------------------------------------------------
    def _read_store_panels(self, root):
        panels = {pid: [] for pid, _ in STORE_PANELS}
        store_list = root.entries.get('StoreList', ([],))[0] or []
        for st in store_list:
            pid = int(getattr(st, 'type', getattr(st, 'struct_id', 0)) or 0)
            items = st.entries.get('ItemList', ([],))[0] or []
            bucket = panels.setdefault(pid, [])
            for item_st in items:
                if not isinstance(item_st, GFFStruct):
                    continue
                resref = str(item_st.entries.get('InventoryRes', ('',))[0] or '')
                inf = bool(int(item_st.entries.get('Infinite', (0,))[0] or 0))
                px = int(item_st.entries.get('Repos_PosX', (0,))[0] or 0)
                py = int(item_st.entries.get('Repos_PosY', (0,))[0] or 0)
                bucket.append([resref, inf, px, py])
        return panels

    def _build_store_list_structs(self):
        out = []
        for pid, _title in STORE_PANELS:
            st = GFFStruct(pid)
            item_structs = []
            for idx, (resref, inf, px, py) in enumerate(self._panel_items.get(pid, ())):
                ist = GFFStruct(idx)
                ist.add('InventoryRes', str(resref), 'ResRef')
                ist.add('Repos_PosX', int(px), 'WORD')
                ist.add('Repos_PosY', int(py), 'WORD')
                if inf:
                    ist.add('Infinite', 1, 'BYTE')
                item_structs.append(ist)
            st.add('ItemList', item_structs, 'List')
            out.append(st)
        return out

    def _refresh_panel(self, pid):
        lc = self._tab_lists[pid]
        lc.DeleteAllItems()
        items = self._panel_items.get(pid, ())
        for resref, inf, px, py in items:
            row = lc.InsertItem(lc.GetItemCount(), resref)
            lc.SetItem(row, 1, 'Yes' if inf else 'No')
            lc.SetItem(row, 2, '{}, {}'.format(px, py))
        for page_idx, (spid, title) in enumerate(STORE_PANELS):
            if spid == pid and page_idx < self.notebook.GetPageCount():
                self.notebook.SetPageText(page_idx, '{} ({})'.format(title, len(items)))
                break

    def _commit_store_list(self, label='Edit Store Inventory'):
        execute_gff_updates(
            self.gff, [('StoreList', 'List', self._build_store_list_structs())],
            entry=self.entry, workspace=self.workspace, source=self, label=label,
        )

    def add_store_item(self, panel_id, resref, infinite=False):
        clean = str(resref or '').strip().lower()
        if not clean:
            return False
        bucket = self._panel_items.setdefault(int(panel_id), [])
        idx = len(bucket)
        bucket.append([clean, bool(infinite), idx % 10, idx // 10])
        self._refresh_panel(int(panel_id))
        self._commit_store_list('Add Store Item')
        return True

    def remove_store_item(self, panel_id, index):
        bucket = self._panel_items.get(int(panel_id), [])
        if 0 <= index < len(bucket):
            bucket.pop(index)
            self._refresh_panel(int(panel_id))
            self._commit_store_list('Remove Store Item')
            return True
        return False

    def toggle_store_item_infinite(self, panel_id, index):
        bucket = self._panel_items.get(int(panel_id), [])
        if 0 <= index < len(bucket):
            bucket[index][1] = not bucket[index][1]
            self._refresh_panel(int(panel_id))
            self._commit_store_list('Toggle Store Item Infinite')
            return True
        return False

    def _on_add_item(self, pid):
        resref = self._tab_add_ctrls[pid].GetValue().strip().lower()
        inf = bool(self._tab_inf_cbs[pid].GetValue())
        if resref:
            self.add_store_item(pid, resref, infinite=inf)

    def _on_toggle_infinite(self, pid):
        idx = self._tab_lists[pid].GetFirstSelected()
        if idx >= 0:
            self.toggle_store_item_infinite(pid, idx)

    def _on_remove_item(self, pid):
        idx = self._tab_lists[pid].GetFirstSelected()
        if idx >= 0:
            self.remove_store_item(pid, idx)

    # ------------------------------------------------------------------
    # WillOnlyBuy / WillNotBuy restrictions
    # ------------------------------------------------------------------
    def _read_base_item_list(self, root, field):
        out = []
        for s in (root.entries.get(field, ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append(int(s.entries.get('BaseItem', (0,))[0] or 0))
        return out

    def _build_restrictions_tab(self):
        page = wx.Panel(self.notebook)
        base_opts = self.twoda.options('baseitems', name_col='Name', label_col='label')
        choices = [d for _, d in base_opts]

        def _make_col(title, attr_list, add_cb, del_cb):
            box = wx.BoxSizer(wx.VERTICAL)
            box.Add(wx.StaticText(page, -1, title), 0, wx.BOTTOM, 4)
            lb = wx.ListBox(page, -1)
            box.Add(lb, 1, wx.EXPAND | wx.BOTTOM, 4)
            combo = None
            if self._editable:
                row = wx.BoxSizer(wx.HORIZONTAL)
                combo = wx.ComboBox(page, -1, value='0', choices=choices)
                ab = wx.Button(page, -1, 'Add', style=wx.BU_EXACTFIT)
                db = wx.Button(page, -1, 'Remove', style=wx.BU_EXACTFIT)
                ab.Bind(wx.EVT_BUTTON, add_cb)
                db.Bind(wx.EVT_BUTTON, del_cb)
                row.Add(combo, 1, wx.RIGHT, 4)
                row.Add(ab, 0, wx.RIGHT, 4)
                row.Add(db, 0)
                box.Add(row, 0, wx.EXPAND)
            return box, lb, combo

        only_box, self.only_buy_list, self.only_buy_combo = _make_col(
            'Will Only Buy (Base Items):', self._will_only_buy,
            self._on_add_only_buy, self._on_del_only_buy,
        )
        not_box, self.not_buy_list, self.not_buy_combo = _make_col(
            'Will Not Buy (Base Items):', self._will_not_buy,
            self._on_add_not_buy, self._on_del_not_buy,
        )

        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(only_box, 1, wx.EXPAND | wx.ALL, 6)
        body.Add(not_box, 1, wx.EXPAND | wx.ALL, 6)
        page.SetSizer(body)
        self.notebook.AddPage(page, 'Restrictions')
        self._refresh_restrictions()

    def _refresh_restrictions(self):
        self.only_buy_list.Clear()
        for bid in self._will_only_buy:
            self.only_buy_list.Append(self.twoda.label_for('baseitems', bid, name_col='Name', label_col='label'))
        self.not_buy_list.Clear()
        for bid in self._will_not_buy:
            self.not_buy_list.Append(self.twoda.label_for('baseitems', bid, name_col='Name', label_col='label'))

    def _commit_restrictions(self):
        def _structs(ids, sid):
            out = []
            for bid in ids:
                s = GFFStruct(sid)
                s.add('BaseItem', int(bid), 'INT')
                out.append(s)
            return out
        execute_gff_updates(
            self.gff,
            [
                ('WillOnlyBuy', 'List', _structs(self._will_only_buy, 97869)),
                ('WillNotBuy', 'List', _structs(self._will_not_buy, 97869)),
            ],
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Store Restrictions',
        )

    def _on_add_only_buy(self, _event):
        bid = max(0, _parse_id_combo(self.only_buy_combo, 0))
        if bid not in self._will_only_buy:
            self._will_only_buy.append(bid)
            self._refresh_restrictions()
            self._commit_restrictions()

    def _on_del_only_buy(self, _event):
        idx = self.only_buy_list.GetSelection()
        if 0 <= idx < len(self._will_only_buy):
            self._will_only_buy.pop(idx)
            self._refresh_restrictions()
            self._commit_restrictions()

    def _on_add_not_buy(self, _event):
        bid = max(0, _parse_id_combo(self.not_buy_combo, 0))
        if bid not in self._will_not_buy:
            self._will_not_buy.append(bid)
            self._refresh_restrictions()
            self._commit_restrictions()

    def _on_del_not_buy(self, _event):
        idx = self.not_buy_list.GetSelection()
        if 0 <= idx < len(self._will_not_buy):
            self._will_not_buy.pop(idx)
            self._refresh_restrictions()
            self._commit_restrictions()

    # ------------------------------------------------------------------
    # Pricing & General Apply
    # ------------------------------------------------------------------
    def _on_apply(self, _event=None):
        if not self._editable:
            return
        updates = [
            ('LocName', 'CExoLocString', self.name_ctrl.get_loc_value()),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue().strip()),
            ('MarkUp', 'INT', int(self.markup_ctrl.GetValue())),
            ('MarkDown', 'INT', int(self.markdown_ctrl.GetValue())),
            ('StoreGold', 'INT', int(self.gold_ctrl.GetValue())),
            ('MaxBuyPrice', 'INT', int(self.max_buy_ctrl.GetValue())),
            ('BlackMarket', 'BYTE', 1 if self.bm_cb.GetValue() else 0),
            ('BM_MarkDown', 'INT', int(self.bm_markdown_ctrl.GetValue())),
            ('IdentifyPrice', 'INT', int(self.identify_price_ctrl.GetValue())),
        ]
        execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Merchant',
        )
