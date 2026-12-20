"""Dedicated Item (UTI) editor with 2DA BaseItem/ItemProperty names and cost estimation."""

import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import LocStringCtrl, VarTablePanel, execute_gff_updates, get_loc_text, set_loc_text
from .icon_preview import load_item_icon_image
from .preview_widgets import (
    ITEM_PLT_FIELDS,
    BitmapPreviewBox,
    PLTColorPickerPanel,
    create_model_preview,
    resolve_item_model_resref,
)
from .twoda_resolver import TwoDAResolver


ARMOR_PART_FIELDS = (
    ('ArmorPart_Neck', 'Neck'),
    ('ArmorPart_Torso', 'Torso'),
    ('ArmorPart_Belt', 'Belt'),
    ('ArmorPart_Pelvis', 'Pelvis'),
    ('ArmorPart_Robe', 'Robe'),
    ('ArmorPart_LShoul', 'L Shoulder'),
    ('ArmorPart_RShoul', 'R Shoulder'),
    ('ArmorPart_LBicep', 'L Bicep'),
    ('ArmorPart_RBicep', 'R Bicep'),
    ('ArmorPart_LFArm', 'L Forearm'),
    ('ArmorPart_RFArm', 'R Forearm'),
    ('ArmorPart_LHand', 'L Hand'),
    ('ArmorPart_RHand', 'R Hand'),
    ('ArmorPart_LThigh', 'L Thigh'),
    ('ArmorPart_RThigh', 'R Thigh'),
    ('ArmorPart_LShin', 'L Shin'),
    ('ArmorPart_RShin', 'R Shin'),
    ('ArmorPart_LFoot', 'L Foot'),
    ('ArmorPart_RFoot', 'R Foot'),
)

_MODEL_TYPE_LABELS = {
    'simple': 'Simple (1-Part)',
    'layered': 'Layered',
    'composite': 'Composite (3-Part)',
    'armor': 'Armor (19-Part)',
}


def classify_item_model_type(twoda, base_item_id):
    """Return ``'simple'``, ``'layered'``, ``'composite'``, or ``'armor'`` from ``baseitems.2da``."""
    bid = int(base_item_id or 0)
    if twoda is not None:
        try:
            raw = str(twoda.cell('baseitems', bid, 'ModelType') or '').strip()
            if raw in ('0', '1', '2', '3'):
                return ('simple', 'layered', 'composite', 'armor')[int(raw)]
        except Exception:
            pass
    return 'armor' if bid == 16 else 'composite'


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
        self.resolver = resolver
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

        self.name_ctrl = LocStringCtrl(panel, self._root, 'LocalizedName', resolver=self.resolver, editable=self.editable)
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        self.base_item_ctrl = wx.ComboBox(panel, -1, value=base_init, choices=[d for _, d in base_opts])
        self.base_item_ctrl.Bind(wx.EVT_COMBOBOX, lambda _e: self._refresh_previews())
        self.base_item_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._refresh_previews())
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

        self.unident_desc_ctrl = LocStringCtrl(
            panel, self._root, 'Description', resolver=self.resolver,
            editable=self.editable, multiline=True,
        )
        self.desc_ctrl = LocStringCtrl(
            panel, self._root, 'DescIdentified', resolver=self.resolver,
            editable=self.editable, multiline=True,
        )

        self.icon_preview = BitmapPreviewBox(panel, size=(96, 128), placeholder='No icon')

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        top_row.Add(grid, 1, wx.EXPAND | wx.RIGHT, 8)
        top_row.Add(self.icon_preview, 0, wx.ALIGN_TOP)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top_row, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(flags_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(wx.StaticText(panel, -1, 'Unidentified Description:'), 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.unident_desc_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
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
            row1 = wx.BoxSizer(wx.HORIZONTAL)
            self.p_name = wx.ComboBox(panel, -1, value='6', choices=[d for _, d in ip_opts], size=(180, -1))
            self.p_sub = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=0, size=(65, -1))
            self.p_ct = wx.SpinCtrl(panel, -1, min=0, max=255, initial=2, size=(55, -1))
            self.p_cv = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=1, size=(55, -1))
            for lbl, ctrl in (('Prop:', self.p_name), ('Sub:', self.p_sub), ('CT:', self.p_ct), ('CV:', self.p_cv)):
                row1.Add(wx.StaticText(panel, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
                row1.Add(ctrl, 0, wx.RIGHT, 6)
            sizer.Add(row1, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

            row2 = wx.BoxSizer(wx.HORIZONTAL)
            self.p_param1 = wx.SpinCtrl(panel, -1, min=0, max=255, initial=255, size=(60, -1))
            self.p_param1_val = wx.SpinCtrl(panel, -1, min=0, max=255, initial=0, size=(60, -1))
            self.p_chance = wx.SpinCtrl(panel, -1, min=0, max=100, initial=100, size=(60, -1))
            add_btn = wx.Button(panel, -1, 'Add Prop', style=wx.BU_EXACTFIT)
            upd_btn = wx.Button(panel, -1, 'Update Prop', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_prop)
            upd_btn.Bind(wx.EVT_BUTTON, self._on_update_prop)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_prop)
            self.prop_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select_prop)
            for lbl, ctrl in (('P1:', self.p_param1), ('P1Val:', self.p_param1_val), ('Chance%:', self.p_chance)):
                row2.Add(wx.StaticText(panel, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
                row2.Add(ctrl, 0, wx.RIGHT, 6)
            row2.Add(add_btn, 0, wx.RIGHT, 4)
            row2.Add(upd_btn, 0, wx.RIGHT, 4)
            row2.Add(del_btn, 0)
            sizer.Add(row2, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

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

    def _on_select_prop(self, _event):
        idx = self.prop_list.GetFirstSelected()
        if 0 <= idx < len(self._props) and self.editable:
            pn, sub, ct, cv, p1, p1v, ch = self._props[idx]
            self.p_name.SetValue(str(pn))
            self.p_sub.SetValue(sub)
            self.p_ct.SetValue(ct)
            self.p_cv.SetValue(cv)
            self.p_param1.SetValue(p1)
            self.p_param1_val.SetValue(p1v)
            self.p_chance.SetValue(ch)

    def _on_add_prop(self, _event):
        self.add_item_property(
            self._parse_id(self.p_name, 6), self.p_sub.GetValue(),
            self.p_ct.GetValue(), self.p_cv.GetValue(),
            self.p_param1.GetValue(), self.p_param1_val.GetValue(),
            self.p_chance.GetValue(),
        )

    def _on_update_prop(self, _event):
        idx = self.prop_list.GetFirstSelected()
        if 0 <= idx < len(self._props):
            self.update_item_property(
                idx,
                self._parse_id(self.p_name, 6), self.p_sub.GetValue(),
                self.p_ct.GetValue(), self.p_cv.GetValue(),
                self.p_param1.GetValue(), self.p_param1_val.GetValue(),
                self.p_chance.GetValue(),
            )

    def update_item_property(self, index, prop_name, subtype=0, cost_table=0, cost_value=0,
                             param1=255, param1_val=0, chance=100):
        if not (0 <= index < len(self._props)):
            return False
        self._props[index] = (
            int(prop_name), int(subtype), int(cost_table),
            int(cost_value), int(param1), int(param1_val), int(chance),
        )
        self._refresh_props()
        return True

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
        self.model_type_label = wx.StaticText(panel, -1, 'Model Type: Composite (3-Part)')
        self.model_type_label.SetFont(self.model_type_label.GetFont().Bold())

        self.model_parts_panel = wx.Panel(panel)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        self.app_ctrls = {}
        for field, label in (
            ('ModelPart1', 'Model Part 1 (Top):'),
            ('ModelPart2', 'Model Part 2 (Middle):'),
            ('ModelPart3', 'Model Part 3 (Bottom):'),
        ):
            grid.Add(wx.StaticText(self.model_parts_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.SpinCtrl(
                self.model_parts_panel, -1, min=0, max=255,
                initial=max(0, min(255, int(self._val(field, 0) or 0))),
            )
            ctrl.Enable(self.editable)
            ctrl.Bind(wx.EVT_SPINCTRL, lambda _e: self._refresh_previews())
            grid.Add(ctrl, 0)
            self.app_ctrls[field] = ctrl
        self.model_parts_panel.SetSizer(grid)

        self.armor_panel = wx.ScrolledWindow(panel, size=(-1, 210))
        self.armor_panel.SetScrollRate(0, 12)
        agrid = wx.FlexGridSizer(cols=4, vgap=4, hgap=8)
        self.armor_ctrls = {}
        for field, label in ARMOR_PART_FIELDS:
            agrid.Add(wx.StaticText(self.armor_panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.SpinCtrl(
                self.armor_panel, -1, min=0, max=255,
                initial=max(0, min(255, int(self._val(field, 0) or 0))),
                size=(60, -1),
            )
            ctrl.Enable(self.editable)
            agrid.Add(ctrl, 0)
            self.armor_ctrls[field] = ctrl
        self.armor_panel.SetSizer(agrid)

        plt_initial = {fn: int(self._val(fn, 0) or 0) for fn, _, _ in ITEM_PLT_FIELDS}
        self.plt_picker = PLTColorPickerPanel(
            panel, ITEM_PLT_FIELDS, initial_values=plt_initial,
            resources=self.resources, editable=self.editable,
        )
        for fn, _, _ in ITEM_PLT_FIELDS:
            self.app_ctrls[fn] = self.plt_picker.get_ctrl(fn)

        left_col = wx.BoxSizer(wx.VERTICAL)
        left_col.Add(self.model_type_label, 0, wx.LEFT | wx.TOP, 8)
        left_col.Add(self.model_parts_panel, 0, wx.ALL, 8)
        left_col.Add(self.armor_panel, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        left_col.Add(wx.StaticText(panel, -1, 'PLT Colors:'), 0, wx.LEFT | wx.TOP, 8)
        left_col.Add(self.plt_picker, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.model_preview = create_model_preview(panel, resources=self.resources, size=(220, 220))

        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(left_col, 1, wx.EXPAND)
        body.Add(self.model_preview, 0, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(body)
        nb.AddPage(panel, 'Appearance')
        self._refresh_previews()

    def _refresh_previews(self):
        base_id = max(0, self._parse_id(self.base_item_ctrl, 0))
        mtype = classify_item_model_type(self.twoda, base_id)
        has_armor_fields = any(f in self._root.entries for f, _ in ARMOR_PART_FIELDS)
        is_armor = (mtype == 'armor') or has_armor_fields
        if hasattr(self, 'model_type_label'):
            self.model_type_label.SetLabel('Model Type: {}'.format(_MODEL_TYPE_LABELS.get(mtype, mtype)))
        if hasattr(self, 'armor_panel') and hasattr(self, 'model_parts_panel'):
            self.armor_panel.Show(is_armor)
            self.model_parts_panel.Show(not is_armor)
            self.armor_panel.GetParent().Layout()
        part1 = int(self.app_ctrls['ModelPart1'].GetValue()) if 'ModelPart1' in self.app_ctrls else int(self._val('ModelPart1', 1) or 1)
        if hasattr(self, 'icon_preview'):
            item_cls = self.twoda.cell('baseitems', base_id, 'ItemClass')
            img = load_item_icon_image(self.resources, item_cls, part1) if (self.resources and item_cls) else None
            self.icon_preview.set_image(img, fallback_text='No icon')
        if hasattr(self, 'model_preview'):
            mdl = resolve_item_model_resref(self.twoda, base_id, part1)
            self.model_preview.set_model(mdl or None)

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
            ('LocalizedName', 'CExoLocString', self.name_ctrl.get_loc_value()),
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
            ('Description', 'CExoLocString', self.unident_desc_ctrl.get_loc_value()),
            ('DescIdentified', 'CExoLocString', self.desc_ctrl.get_loc_value()),
            ('PropertiesList', 'List', prop_structs),
        ]
        for field, ctrl in self.app_ctrls.items():
            if field in self._root.entries or int(ctrl.GetValue()) != 0:
                updates.append((field, 'BYTE', int(ctrl.GetValue())))
        for field, ctrl in getattr(self, 'armor_ctrls', {}).items():
            if field in self._root.entries or int(ctrl.GetValue()) != 0:
                updates.append((field, 'BYTE', int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Item',
        )


def filter_item_properties_for_base_item(twoda, base_item_id):
    """Return ``[(prop_id, label), ...]`` valid for *base_item_id* using ``baseitems.2da`` + ``itemprops.2da``."""
    if twoda is None:
        return []
    prop_col = str(twoda.cell('baseitems', int(base_item_id or 0), 'PropColumn') or '').strip()
    ip_rows = twoda.get_table('itemprops') if hasattr(twoda, 'get_table') else None
    def_rows = twoda.get_table('itempropdef') if hasattr(twoda, 'get_table') else None
    if not def_rows:
        return []
    out = []
    for idx, drow in enumerate(def_rows):
        if not isinstance(drow, dict):
            continue
        lbl = str(drow.get('Label') or drow.get('Name') or '').strip()
        if not lbl or lbl == '****':
            continue
        if prop_col and prop_col != '****' and ip_rows and idx < len(ip_rows):
            prow = ip_rows[idx]
            if isinstance(prow, dict):
                flag = str(prow.get(prop_col) or '').strip()
                if flag != '1':
                    continue
        out.append((idx, lbl))
    return out
