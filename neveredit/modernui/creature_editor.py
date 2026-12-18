"""Dedicated Creature (UTC / BIC) editor backed by EditWorkspace."""

import wx

from .entity_widgets import (
    InventoryPanel,
    ScriptHooksPanel,
    VarTablePanel,
    execute_gff_updates,
    get_loc_text,
    set_loc_text,
)


CREATURE_SCRIPT_HOOKS = (
    ('ScriptAttacked', 'OnPhysicalAttacked'),
    ('ScriptDamaged', 'OnDamaged'),
    ('ScriptDeath', 'OnDeath'),
    ('ScriptDialogue', 'OnConversation'),
    ('ScriptDisturbed', 'OnDisturbed'),
    ('ScriptEndRound', 'OnEndCombatRound'),
    ('ScriptHeartbeat', 'OnHeartbeat'),
    ('ScriptOnBlocked', 'OnBlocked'),
    ('ScriptOnNotice', 'OnPerception'),
    ('ScriptRested', 'OnRested'),
    ('ScriptSpawn', 'OnSpawn'),
    ('ScriptSpellAt', 'OnSpellCastAt'),
    ('ScriptUserDefine', 'OnUserDefined'),
)


class CreatureEditorPanel(wx.Panel):
    """Tabbed Creature (UTC/BIC) editor: Basic, Stats, Inventory, Scripts, Variables."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._root = gff.getRoot()

        nb = wx.Notebook(self, -1)
        self._build_basic_tab(nb)
        self._build_stats_tab(nb)
        nb.AddPage(
            InventoryPanel(
                nb, gff, list_field='ItemList', entry=entry,
                workspace=workspace, resources=resources, editable=self.editable,
            ),
            'Inventory',
        )
        self.scripts_panel = ScriptHooksPanel(
            nb, gff, CREATURE_SCRIPT_HOOKS, entry=entry, workspace=workspace,
            resources=resources, on_open_resource=on_open_resource, editable=self.editable,
        )
        nb.AddPage(self.scripts_panel, 'Scripts')
        nb.AddPage(
            VarTablePanel(nb, gff, entry=entry, workspace=workspace, editable=self.editable),
            'Variables',
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(nb, 1, wx.EXPAND)
        if self.editable:
            apply_btn = wx.Button(self, -1, 'Apply Creature Changes')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            outer.Add(apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _val(self, name, default=0):
        return self._root.entries[name][0] if name in self._root.entries else default

    def _build_basic_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.first_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, 'FirstName'))
        self.last_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, 'LastName'))
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        self.conv_ctrl = wx.TextCtrl(panel, -1, str(self._val('Conversation', '')))
        self.race_ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=max(0, min(255, int(self._val('Race', 6) or 0))))
        self.app_ctrl = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=max(0, int(self._val('Appearance_Type', 6) or 0)))
        self.faction_ctrl = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=max(0, int(self._val('FactionID', 2) or 0)))
        self.soundset_ctrl = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=max(0, int(self._val('SoundSetFile', 0) or 0)))
        self.good_evil_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('GoodEvil', 50) or 50))))
        self.law_chaos_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('LawfulChaotic', 50) or 50))))

        for label, ctrl in (
            ('First Name:', self.first_ctrl),
            ('Last Name:', self.last_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
            ('Conversation:', self.conv_ctrl),
            ('Race ID:', self.race_ctrl),
            ('Appearance ID:', self.app_ctrl),
            ('Faction ID:', self.faction_ctrl),
            ('SoundSet ID:', self.soundset_ctrl),
            ('Good/Evil (0-100):', self.good_evil_ctrl),
            ('Law/Chaos (0-100):', self.law_chaos_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        flags = wx.BoxSizer(wx.HORIZONTAL)
        self.plot_cb = wx.CheckBox(panel, -1, 'Plot')
        self.plot_cb.SetValue(bool(int(self._val('Plot', 0) or 0)))
        self.immortal_cb = wx.CheckBox(panel, -1, 'Immortal')
        self.immortal_cb.SetValue(bool(int(self._val('IsImmortal', 0) or 0)))
        self.disarm_cb = wx.CheckBox(panel, -1, 'Disarmable')
        self.disarm_cb.SetValue(bool(int(self._val('Disarmable', 1) or 0)))
        for cb in (self.plot_cb, self.immortal_cb, self.disarm_cb):
            cb.Enable(self.editable)
            flags.Add(cb, 0, wx.RIGHT, 10)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(flags, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Basic')

    def _build_stats_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        self.stat_ctrls = {}
        for field, label, lo, hi, default in (
            ('Str', 'Strength:', 1, 255, 10),
            ('Dex', 'Dexterity:', 1, 255, 10),
            ('Con', 'Constitution:', 1, 255, 10),
            ('Int', 'Intelligence:', 1, 255, 10),
            ('Wis', 'Wisdom:', 1, 255, 10),
            ('Cha', 'Charisma:', 1, 255, 10),
            ('NaturalAC', 'Natural AC:', 0, 255, 0),
            ('HitPoints', 'Hit Points:', 1, 32767, 8),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._val(field, default) or default)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.stat_ctrls[field] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 10)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Stats')

    def apply_changes(self):
        updates = [
            ('FirstName', 'CExoLocString', set_loc_text(self._root, 'FirstName', self.first_ctrl.GetValue())),
            ('LastName', 'CExoLocString', set_loc_text(self._root, 'LastName', self.last_ctrl.GetValue())),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
            ('Conversation', 'ResRef', self.conv_ctrl.GetValue().strip()),
            ('Race', 'BYTE', int(self.race_ctrl.GetValue())),
            ('Appearance_Type', 'WORD', int(self.app_ctrl.GetValue())),
            ('FactionID', 'WORD', int(self.faction_ctrl.GetValue())),
            ('SoundSetFile', 'WORD', int(self.soundset_ctrl.GetValue())),
            ('GoodEvil', 'BYTE', int(self.good_evil_ctrl.GetValue())),
            ('LawfulChaotic', 'BYTE', int(self.law_chaos_ctrl.GetValue())),
            ('Plot', 'BYTE', 1 if self.plot_cb.GetValue() else 0),
            ('IsImmortal', 'BYTE', 1 if self.immortal_cb.GetValue() else 0),
            ('Disarmable', 'BYTE', 1 if self.disarm_cb.GetValue() else 0),
        ]
        for field, ctrl in self.stat_ctrls.items():
            gff_type = 'SHORT' if field == 'HitPoints' else 'BYTE'
            updates.append((field, gff_type, int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Creature',
        )
