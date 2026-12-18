"""Dedicated Item (UTI) editor with 2DA BaseItem/ItemProperty names and cost estimation."""

import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import VarTablePanel, execute_gff_updates, get_loc_text, set_loc_text
from .twoda_resolver import TwoDAResolver


def estimate_item_cost(base_cost, props, add_cost=0):
    """Estimate NWN item GP cost from base cost, property count/cost values, and add_cost."""
    prop_bonus = sum(max(1, int(p[3]) + 1) * 250 for p in (props or ()))
    return max(0, int(base_cost) + prop_bonus + int(add_cost))


class ItemEditorPanel(wx.Panel):
    """Tabbed Item (UTI) editor: General, 2DA Item Properties, Appearance, Variables."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None, resources=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.twoda = TwoDAResolver(resources, resolver)
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._root = gff.getRoot()
        self._props = self._read_props()

        nb = wx.Notebook(self, -1)
        self._build_general_tab(nb)
        self._build_properties_tab(nb)
        self._build_appearance_tab(nb)
        nb.AddPage(
            VarTablePanel(nb, gff, entry=entry, workspace=workspace, editable=self.editable),
            'Variables',
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(nb, 1, wx.EXPAND)
        if self.editable:
            apply_btn = wx.Button(self, -1, 'Apply Item Changes')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            outer.Add(apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _val(self, name, default=0):
        return self._root.entries[name][0] if name in self._root.entries else default

    def _parse_id(self, ctrl, default=0):
        raw = ctrl.GetValue().strip()
        if ':' in raw:
            raw = raw.split(':', 1)[0].strip()
        try:
            return int(raw)
        except ValueError:
            return int(default)

    def _build_general_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        base_opts = self.twoda.options('baseitems', name_col='Name', label_col='label')
        cur_base = max(0, int(self._val('BaseItem', 0) or 0))
        base_init = self.twoda.label_for('baseitems', cur_base, name_col='Name', label_col='label')

        self.name_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, 'LocalizedName'))
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        self.base_item_ctrl = wx.ComboBox(panel, -1, value=base_init, choices=[d for _, d in base_opts])
        self.cost_ctrl = wx.SpinCtrl(panel, -1, min=0, max=9999999, initial=max(0, int(self._val('Cost', 0) or 0)))
        self.add_cost_ctrl = wx.SpinCtrl(panel, -1, min=0, max=9999999, initial=max(0, int(self._val('AddCost', 0) or 0)))
        self.stack_ctrl = wx.SpinCtrl(panel, -1, min=1, max=999, initial=max(1, int(self._val('StackSize', 1) or 1)))
        self.charges_ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=max(0, int(self._val('Charges', 0) or 0)))

        for label, ctrl in (
            ('Name:', self.name_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
            ('Base Item:', self.base_item_ctrl),
            ('Base Cost:', self.cost_ctrl),
            ('Additional Cost:', self.add_cost_ctrl),
            ('Stack Size:', self.stack_ctrl),
            ('Charges:', self.charges_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        flags_row = wx.BoxSizer(wx.HORIZONTAL)
        self.plot_cb = wx.CheckBox(panel, -1, 'Plot')
        self.plot_cb.SetValue(bool(int(self._val('Plot', 0) or 0)))
        self.cursed_cb = wx.CheckBox(panel, -1, 'Cursed')
        self.cursed_cb.SetValue(bool(int(self._val('Cursed', 0) or 0)))
        self.ident_cb = wx.CheckBox(panel, -1, 'Identified')
        self.ident_cb.SetValue(bool(int(self._val('Identified', 1) or 0)))
        self.stolen_cb = wx.CheckBox(panel, -1, 'Stolen')
        self.stolen_cb.SetValue(bool(int(self._val('Stolen', 0) or 0)))
        for cb in (self.plot_cb, self.cursed_cb, self.ident_cb, self.stolen_cb):
            cb.Enable(self.editable)
            flags_row.Add(cb, 0, wx.RIGHT, 10)

        self.desc_ctrl = wx.TextCtrl(
            panel, -1, get_loc_text(self._root, 'DescIdentified'), style=wx.TE_MULTILINE,
        )
        self.desc_ctrl.Enable(self.editable)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(flags_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(wx.StaticText(panel, -1, 'Identified Description:'), 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.desc_ctrl, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'General')

    def _read_props(self):
        out = []
        for s in (self._root.entries.get('PropertiesList', ([],))[0] or []):
            if not isinstance(s, GFFStruct):
                continue
            out.append((
                int(s.entries.get('PropertyName', (0,))[0] or 0),
                int(s.entries.get('Subtype', (0,))[0] or 0),
                int(s.entries.get('CostTable', (0,))[0] or 0),
                int(s.entries.get('CostValue', (0,))[0] or 0),
                int(s.entries.get('Param1', (255,))[0] or 255),
                int(s.entries.get('Param1Value', (0,))[0] or 0),
                int(s.entries.get('ChanceAppear', (100,))[0] or 100),
            ))
        return out

    def _build_properties_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.prop_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for col, (title, w) in enumerate((
            ('Property', 180), ('Subtype', 75), ('CostTable', 80),
            ('CostVal', 70), ('Param1', 70), ('Param1Val', 75), ('Chance%', 70),
        )):
            self.prop_list.InsertColumn(col, title, width=w)
        sizer.Add(self.prop_list, 1, wx.EXPAND | wx.ALL, 6)

        self.cost_est_label = wx.StaticText(panel, -1, '')
        sizer.Add(self.cost_est_label, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if self.editable:
            ip_opts = self.twoda.options('itempropdef', name_col='GameStrRef', label_col='Label')
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.p_name = wx.ComboBox(panel, -1, value='6', choices=[d for _, d in ip_opts], size=(180, -1))
            self.p_sub = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=0, size=(65, -1))
            self.p_ct = wx.SpinCtrl(panel, -1, min=0, max=255, initial=2, size=(55, -1))
            self.p_cv = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=1, size=(55, -1))
            add_btn = wx.Button(panel, -1, 'Add Prop', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_prop)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_prop)
            for lbl, ctrl in (('Prop:', self.p_name), ('Sub:', self.p_sub), ('CT:', self.p_ct), ('CV:', self.p_cv)):
                row.Add(wx.StaticText(panel, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
                row.Add(ctrl, 0, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_props()
        nb.AddPage(panel, 'Item Properties')

    def _refresh_props(self):
        self.prop_list.DeleteAllItems()
        for tup in self._props:
            prop_label = self.twoda.label_for(
                'itempropdef', tup[0], name_col='GameStrRef', label_col='Label',
            )
            r = self.prop_list.InsertItem(self.prop_list.GetItemCount(), prop_label)
            for c in range(1, len(tup)):
                self.prop_list.SetItem(r, c, str(tup[c]))
        est = estimate_item_cost(self.cost_ctrl.GetValue(), self._props, self.add_cost_ctrl.GetValue())
        self.cost_est_label.SetLabel('Estimated GP Value: {}'.format(est))

    def _on_add_prop(self, _event):
        self.add_item_property(
            self._parse_id(self.p_name, 6), self.p_sub.GetValue(),
            self.p_ct.GetValue(), self.p_cv.GetValue(),
        )

    def add_item_property(self, prop_name, subtype=0, cost_table=0, cost_value=0,
                          param1=255, param1_val=0, chance=100):
        self._props.append((
            int(prop_name), int(subtype), int(cost_table),
            int(cost_value), int(param1), int(param1_val), int(chance),
        ))
        self._refresh_props()

    def _on_del_prop(self, _event):
        idx = self.prop_list.GetFirstSelected()
        if 0 <= idx < len(self._props):
            self._props.pop(idx)
            self._refresh_props()

    def _build_appearance_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        self.app_ctrls = {}
        for field, label in (
            ('ModelPart1', 'Model Part 1:'),
            ('ModelPart2', 'Model Part 2:'),
            ('ModelPart3', 'Model Part 3:'),
            ('Cloth1Color', 'Cloth 1 Color:'),
            ('Cloth2Color', 'Cloth 2 Color:'),
            ('Leather1Color', 'Leather 1 Color:'),
            ('Leather2Color', 'Leather 2 Color:'),
            ('Metal1Color', 'Metal 1 Color:'),
            ('Metal2Color', 'Metal 2 Color:'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=max(0, min(255, int(self._val(field, 0) or 0))))
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.app_ctrls[field] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 10)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Appearance')

    def apply_changes(self):
        prop_structs = []
        for prop_name, sub, ct, cv, p1, p1v, ch in self._props:
            s = GFFStruct(0)
            s.add('PropertyName', prop_name, 'WORD')
            s.add('Subtype', sub, 'WORD')
            s.add('CostTable', ct, 'BYTE')
            s.add('CostValue', cv, 'WORD')
            s.add('Param1', p1, 'BYTE')
            s.add('Param1Value', p1v, 'BYTE')
            s.add('ChanceAppear', ch, 'BYTE')
            prop_structs.append(s)

        updates = [
            ('LocalizedName', 'CExoLocString', set_loc_text(self._root, 'LocalizedName', self.name_ctrl.GetValue())),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
            ('BaseItem', 'INT', max(0, self._parse_id(self.base_item_ctrl, 0))),
            ('Cost', 'DWORD', int(self.cost_ctrl.GetValue())),
            ('AddCost', 'DWORD', int(self.add_cost_ctrl.GetValue())),
            ('StackSize', 'WORD', int(self.stack_ctrl.GetValue())),
            ('Charges', 'BYTE', int(self.charges_ctrl.GetValue())),
            ('Plot', 'BYTE', 1 if self.plot_cb.GetValue() else 0),
            ('Cursed', 'BYTE', 1 if self.cursed_cb.GetValue() else 0),
            ('Identified', 'BYTE', 1 if self.ident_cb.GetValue() else 0),
            ('Stolen', 'BYTE', 1 if self.stolen_cb.GetValue() else 0),
            ('DescIdentified', 'CExoLocString', set_loc_text(self._root, 'DescIdentified', self.desc_ctrl.GetValue())),
            ('PropertiesList', 'List', prop_structs),
        ]
        for field, ctrl in self.app_ctrls.items():
            if field in self._root.entries or int(ctrl.GetValue()) != 0:
                updates.append((field, 'BYTE', int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Item',
        )
