"""Dedicated blueprint editors for UTM, UTP, UTD, UTT, UTE, and UTS."""

import wx

from neveredit.edit.blueprint_sync import update_blueprint_instances
from .entity_widgets import (
    InventoryPanel,
    ScriptHooksPanel,
    VarTablePanel,
    execute_gff_updates,
    get_loc_text,
    set_loc_text,
)


_HOOKS_BY_EXT = {
    'UTP': (
        ('OnClosed', 'OnClosed'), ('OnDamaged', 'OnDamaged'), ('OnDeath', 'OnDeath'),
        ('OnHeartbeat', 'OnHeartbeat'), ('OnInvDisturbed', 'OnDisturbed'),
        ('OnLock', 'OnLock'), ('OnMeleeAttacked', 'OnAttacked'), ('OnOpen', 'OnOpen'),
        ('OnSpellCastAt', 'OnSpellCastAt'), ('OnUnlock', 'OnUnlock'),
        ('OnUsed', 'OnUsed'), ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTD': (
        ('OnClick', 'OnAreaTransitionClick'), ('OnClosed', 'OnClosed'),
        ('OnDamaged', 'OnDamaged'), ('OnDeath', 'OnDeath'),
        ('OnFailToOpen', 'OnFailToOpen'), ('OnHeartbeat', 'OnHeartbeat'),
        ('OnLock', 'OnLock'), ('OnMeleeAttacked', 'OnAttacked'),
        ('OnOpen', 'OnOpen'), ('OnSpellCastAt', 'OnSpellCastAt'),
        ('OnUnlock', 'OnUnlock'), ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTT': (
        ('ScriptOnEnter', 'OnEnter'), ('ScriptOnExit', 'OnExit'),
        ('ScriptHeartbeat', 'OnHeartbeat'), ('ScriptUserDefine', 'OnUserDefined'),
        ('OnClick', 'OnClick'),
    ),
    'UTE': (
        ('OnEntered', 'OnEnter'), ('OnExit', 'OnExit'),
        ('OnExhausted', 'OnExhausted'), ('OnHeartbeat', 'OnHeartbeat'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTM': (
        ('OnOpenStore', 'OnOpenStore'), ('OnStoreClosed', 'OnStoreClosed'),
    ),
}


class BlueprintEditorPanel(wx.Panel):
    """Domain editor for UTM, UTP, UTD, UTT, UTE, and UTS blueprints."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.ext = str(getattr(entry, 'ext', '')).upper()
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._root = gff.getRoot()
        self._name_field = 'LocName' if 'LocName' in self._root.entries else 'LocalizedName'

        nb = wx.Notebook(self, -1)
        self._build_general_tab(nb)
        if self.ext == 'UTP':
            nb.AddPage(
                InventoryPanel(
                    nb, gff, list_field='ItemList', entry=entry,
                    workspace=workspace, resources=resources, editable=self.editable,
                ),
                'Inventory',
            )
        hooks = _HOOKS_BY_EXT.get(self.ext)
        if hooks:
            nb.AddPage(
                ScriptHooksPanel(
                    nb, gff, hooks, entry=entry, workspace=workspace,
                    resources=resources, on_open_resource=on_open_resource,
                    editable=self.editable,
                ),
                'Scripts',
            )
        nb.AddPage(
            VarTablePanel(nb, gff, entry=entry, workspace=workspace, editable=self.editable),
            'Variables',
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(nb, 1, wx.EXPAND)
        if self.editable:
            btn_row = wx.BoxSizer(wx.HORIZONTAL)
            sync_btn = wx.Button(self, -1, 'Update Instances')
            sync_btn.Bind(wx.EVT_BUTTON, self._on_sync_instances)
            apply_btn = wx.Button(self, -1, 'Apply Changes')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            btn_row.Add(sync_btn, 0, wx.RIGHT, 8)
            btn_row.Add(apply_btn, 0)
            outer.Add(btn_row, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _val(self, name, default=0):
        return self._root.entries[name][0] if name in self._root.entries else default

    def _build_general_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.name_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, self._name_field))
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        for label, ctrl in (
            ('Name:', self.name_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.extra_ctrls = {}
        specs = []
        if self.ext == 'UTM':
            specs = [
                ('MarkUp', 'Mark Up (%):', 'INT', 0, 1000, 100),
                ('MarkDown', 'Mark Down (%):', 'INT', 0, 1000, 50),
                ('StoreGold', 'Store Gold (-1=inf):', 'INT', -1, 9999999, -1),
                ('MaxBuyPrice', 'Max Buy Price (-1=inf):', 'INT', -1, 9999999, -1),
            ]
        elif self.ext in ('UTP', 'UTD'):
            specs = [
                ('HP', 'Hit Points:', 'SHORT', 1, 32767, 15),
                ('OpenLockDC', 'Open Lock DC:', 'BYTE', 0, 255, 18),
                ('CloseLockDC', 'Close Lock DC:', 'BYTE', 0, 255, 0),
            ]
        elif self.ext == 'UTE':
            specs = [
                ('MaxCreatures', 'Max Creatures:', 'INT', 1, 64, 4),
                ('RecCreatures', 'Rec Creatures:', 'INT', 1, 64, 2),
                ('Respawns', 'Respawns (-1=inf):', 'INT', -1, 999, 0),
                ('ResetTime', 'Reset Time (s):', 'INT', 0, 99999, 1800),
            ]
        elif self.ext == 'UTS':
            specs = [
                ('Volume', 'Volume (0-127):', 'BYTE', 0, 127, 127),
                ('Interval', 'Interval (ms):', 'DWORD', 0, 999999, 0),
            ]

        for field, label, gff_type, lo, hi, default in specs:
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._val(field, default) or default)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.extra_ctrls[field] = (gff_type, ctrl)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'General')

    def apply_changes(self):
        updates = [
            (self._name_field, 'CExoLocString', set_loc_text(self._root, self._name_field, self.name_ctrl.GetValue())),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
        ]
        for field, (gff_type, ctrl) in self.extra_ctrls.items():
            updates.append((field, gff_type, int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self,
            label='Edit {} Blueprint'.format(self.ext),
        )

    def _on_sync_instances(self, _event):
        self.apply_changes()
        count = update_blueprint_instances(self.resources, self.entry, source=self)
        wx.MessageBox(
            'Updated {} placed instance(s) across module areas.'.format(count),
            'Update Instances', wx.OK | wx.ICON_INFORMATION, self,
        )
