"""Dedicated Creature (UTC / BIC) editor with 2DA dropdowns, classes, feats, skills & equipment."""

import copy
import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import (
    InventoryPanel,
    ScriptHooksPanel,
    VarTablePanel,
    execute_gff_updates,
    get_loc_text,
    set_loc_text,
)
from .twoda_resolver import TwoDAResolver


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

EQUIPMENT_SLOTS = (
    (1, 'Head (Helmet)'),
    (2, 'Chest (Armor)'),
    (4, 'Boots'),
    (8, 'Arms (Gloves/Bracers)'),
    (16, 'Right Hand (Weapon)'),
    (32, 'Left Hand (Shield/Offhand)'),
    (64, 'Cloak'),
    (128, 'Left Ring'),
    (256, 'Right Ring'),
    (512, 'Neck (Amulet)'),
    (1024, 'Belt'),
    (2048, 'Arrows'),
    (4096, 'Bullets'),
    (8192, 'Bolts'),
)


def _make_id_combo(parent, current_id, options, editable=True):
    """Create a ComboBox showing 'id: Name' entries, preserving numeric fallback."""
    choices = [disp for _, disp in options]
    initial = str(current_id)
    for oid, disp in options:
        if oid == int(current_id):
            initial = disp
            break
    ctrl = wx.ComboBox(parent, -1, value=initial, choices=choices)
    ctrl.Enable(editable)
    return ctrl


def _parse_id_combo(ctrl, default=0):
    raw = ctrl.GetValue().strip()
    if ':' in raw:
        raw = raw.split(':', 1)[0].strip()
    try:
        return int(raw)
    except ValueError:
        return int(default)


class CreatureEditorPanel(wx.Panel):
    """Tabbed Creature (UTC/BIC) editor with 2DA-backed dropdowns and full character tabs."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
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
        self._classes = self._read_classes()
        self._feats = self._read_feats()
        self._skills = self._read_skills()
        self._equip = self._read_equip()

        nb = wx.Notebook(self, -1)
        self._build_basic_tab(nb)
        self._build_stats_tab(nb)
        self._build_classes_tab(nb)
        self._build_feats_tab(nb)
        self._build_skills_tab(nb)
        self._build_equipment_tab(nb)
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
        panel = wx.ScrolledWindow(nb)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.first_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, 'FirstName'))
        self.last_ctrl = wx.TextCtrl(panel, -1, get_loc_text(self._root, 'LastName'))
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        self.conv_ctrl = wx.TextCtrl(panel, -1, str(self._val('Conversation', '')))
        self.race_ctrl = _make_id_combo(
            panel, int(self._val('Race', 6) or 0),
            self.twoda.options('racialtypes'), self.editable,
        )
        self.app_ctrl = _make_id_combo(
            panel, int(self._val('Appearance_Type', 6) or 0),
            self.twoda.options('appearance', name_col='STRING_REF', label_col='LABEL'),
            self.editable,
        )
        self.soundset_ctrl = _make_id_combo(
            panel, int(self._val('SoundSetFile', 0) or 0),
            self.twoda.options('soundset', name_col='STRREF', label_col='LABEL'),
            self.editable,
        )
        self.faction_ctrl = wx.SpinCtrl(panel, -1, min=0, max=65535, initial=max(0, int(self._val('FactionID', 2) or 0)))
        self.good_evil_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('GoodEvil', 50) or 50))))
        self.law_chaos_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('LawfulChaotic', 50) or 50))))

        for label, ctrl in (
            ('First Name:', self.first_ctrl),
            ('Last Name:', self.last_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
            ('Conversation:', self.conv_ctrl),
            ('Race:', self.race_ctrl),
            ('Appearance:', self.app_ctrl),
            ('SoundSet:', self.soundset_ctrl),
            ('Faction ID:', self.faction_ctrl),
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

    # ------------------------------------------------------------------
    # Classes, Feats, Skills, Equipment
    # ------------------------------------------------------------------
    def _read_classes(self):
        out = []
        for s in (self._root.entries.get('ClassList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append((
                    int(s.entries.get('Class', (0,))[0] or 0),
                    int(s.entries.get('ClassLevel', (1,))[0] or 1),
                ))
        return out

    def _build_classes_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.class_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.class_list.InsertColumn(0, 'Class', width=240)
        self.class_list.InsertColumn(1, 'Level', width=70)
        sizer.Add(self.class_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.class_combo = _make_id_combo(panel, 0, self.twoda.options('classes'), True)
            self.class_lvl = wx.SpinCtrl(panel, -1, min=1, max=40, initial=1, size=(70, -1))
            add_btn = wx.Button(panel, -1, 'Add Class', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_class)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_class)
            row.Add(self.class_combo, 1, wx.RIGHT, 6)
            row.Add(self.class_lvl, 0, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_classes()
        nb.AddPage(panel, 'Classes')

    def _refresh_classes(self):
        self.class_list.DeleteAllItems()
        for cid, lvl in self._classes:
            r = self.class_list.InsertItem(
                self.class_list.GetItemCount(), self.twoda.label_for('classes', cid),
            )
            self.class_list.SetItem(r, 1, str(lvl))

    def add_class(self, class_id, level=1):
        self._classes.append((int(class_id), max(1, int(level))))
        self._refresh_classes()

    def _on_add_class(self, _event):
        self.add_class(_parse_id_combo(self.class_combo, 0), self.class_lvl.GetValue())

    def _on_del_class(self, _event):
        idx = self.class_list.GetFirstSelected()
        if 0 <= idx < len(self._classes):
            self._classes.pop(idx)
            self._refresh_classes()

    def _read_feats(self):
        out = []
        for s in (self._root.entries.get('FeatList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append(int(s.entries.get('Feat', (0,))[0] or 0))
        return out

    def _build_feats_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.feat_list = wx.ListBox(panel, -1)
        sizer.Add(self.feat_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.feat_combo = _make_id_combo(panel, 0, self.twoda.options('feat', name_col='FEAT', label_col='LABEL'), True)
            add_btn = wx.Button(panel, -1, 'Add Feat', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_feat)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_feat)
            row.Add(self.feat_combo, 1, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_feats()
        nb.AddPage(panel, 'Feats')

    def _refresh_feats(self):
        self.feat_list.Set([
            self.twoda.label_for('feat', fid, name_col='FEAT', label_col='LABEL')
            for fid in self._feats
        ])

    def add_feat(self, feat_id):
        fid = int(feat_id)
        if fid not in self._feats:
            self._feats.append(fid)
            self._refresh_feats()

    def _on_add_feat(self, _event):
        self.add_feat(_parse_id_combo(self.feat_combo, 0))

    def _on_del_feat(self, _event):
        sel = self.feat_list.GetSelection()
        if 0 <= sel < len(self._feats):
            self._feats.pop(sel)
            self._refresh_feats()

    def _read_skills(self):
        out = []
        for s in (self._root.entries.get('SkillList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append(int(s.entries.get('Rank', (0,))[0] or 0))
        return out

    def _build_skills_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.skill_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.skill_list.InsertColumn(0, 'Skill', width=260)
        self.skill_list.InsertColumn(1, 'Rank', width=70)
        sizer.Add(self.skill_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.skill_rank = wx.SpinCtrl(panel, -1, min=0, max=255, initial=0, size=(80, -1))
            set_btn = wx.Button(panel, -1, 'Set Rank', style=wx.BU_EXACTFIT)
            set_btn.Bind(wx.EVT_BUTTON, self._on_set_skill)
            row.Add(wx.StaticText(panel, -1, 'Rank:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(self.skill_rank, 0, wx.RIGHT, 6)
            row.Add(set_btn, 0)
            sizer.Add(row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_skills()
        nb.AddPage(panel, 'Skills')

    def _refresh_skills(self):
        self.skill_list.DeleteAllItems()
        for sid, rank in enumerate(self._skills):
            r = self.skill_list.InsertItem(
                self.skill_list.GetItemCount(), self.twoda.label_for('skills', sid),
            )
            self.skill_list.SetItem(r, 1, str(rank))

    def _on_set_skill(self, _event):
        idx = self.skill_list.GetFirstSelected()
        if 0 <= idx < len(self._skills):
            self._skills[idx] = int(self.skill_rank.GetValue())
            self._refresh_skills()

    def _read_equip(self):
        out = {}
        for s in (self._root.entries.get('Equip_ItemList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out[int(s.getType())] = str(s.entries.get('EquippedRes', ('',))[0] or '')
        return out

    def _build_equipment_tab(self, nb):
        panel = wx.ScrolledWindow(nb)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)
        self.equip_ctrls = {}
        utis = sorted({
            e.resref for e in (self.resources.list_entries(extension='UTI') if self.resources else [])
        })[:300]
        for slot_id, label in EQUIPMENT_SLOTS:
            grid.Add(wx.StaticText(panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.ComboBox(panel, -1, value=self._equip.get(slot_id, ''), choices=utis)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)
            self.equip_ctrls[slot_id] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Equipment')

    def apply_changes(self):
        class_structs = []
        for cid, lvl in self._classes:
            s = GFFStruct(2)
            s.add('Class', int(cid), 'INT')
            s.add('ClassLevel', int(lvl), 'SHORT')
            class_structs.append(s)

        feat_structs = []
        for fid in self._feats:
            s = GFFStruct(1)
            s.add('Feat', int(fid), 'WORD')
            feat_structs.append(s)

        skill_structs = []
        for rank in self._skills:
            s = GFFStruct(0)
            s.add('Rank', max(0, min(255, int(rank))), 'BYTE')
            skill_structs.append(s)

        equip_structs = []
        for slot_id, ctrl in self.equip_ctrls.items():
            res = ctrl.GetValue().strip().lower()
            if res:
                s = GFFStruct(slot_id)
                s.add('EquippedRes', res, 'ResRef')
                equip_structs.append(s)

        updates = [
            ('FirstName', 'CExoLocString', set_loc_text(self._root, 'FirstName', self.first_ctrl.GetValue())),
            ('LastName', 'CExoLocString', set_loc_text(self._root, 'LastName', self.last_ctrl.GetValue())),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
            ('Conversation', 'ResRef', self.conv_ctrl.GetValue().strip()),
            ('Race', 'BYTE', max(0, min(255, _parse_id_combo(self.race_ctrl, 6)))),
            ('Appearance_Type', 'WORD', max(0, min(65535, _parse_id_combo(self.app_ctrl, 6)))),
            ('SoundSetFile', 'WORD', max(0, min(65535, _parse_id_combo(self.soundset_ctrl, 0)))),
            ('FactionID', 'WORD', int(self.faction_ctrl.GetValue())),
            ('GoodEvil', 'BYTE', int(self.good_evil_ctrl.GetValue())),
            ('LawfulChaotic', 'BYTE', int(self.law_chaos_ctrl.GetValue())),
            ('Plot', 'BYTE', 1 if self.plot_cb.GetValue() else 0),
            ('IsImmortal', 'BYTE', 1 if self.immortal_cb.GetValue() else 0),
            ('Disarmable', 'BYTE', 1 if self.disarm_cb.GetValue() else 0),
            ('ClassList', 'List', class_structs),
            ('FeatList', 'List', feat_structs),
            ('Equip_ItemList', 'List', equip_structs),
        ]
        if self._skills:
            updates.append(('SkillList', 'List', skill_structs))
        for field, ctrl in self.stat_ctrls.items():
            gff_type = 'SHORT' if field == 'HitPoints' else 'BYTE'
            updates.append((field, gff_type, int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Creature',
        )
