"""Aurora-style NWScript Wizard (quick templates + multi-condition AND/OR & action builders)."""

import wx

from neveredit.edit.module_factory import validate_resref


SCRIPT_WIZARD_TEMPLATES = (
    ('give_item', 'Give Item to PC', 'Item ResRef', 'nw_it_mpotion001'),
    ('take_item', 'Take Item from PC', 'Item Tag', 'KEY_TAG'),
    ('has_item', 'Conditional: PC Has Item', 'Item Tag', 'KEY_TAG'),
    ('set_local_int', 'Set Local Int on PC', 'Var Name=Value', 'quest_state=1'),
    ('check_local_int', 'Conditional: Check Local Int', 'Var Name=Value', 'quest_state=1'),
    ('journal_entry', 'Add Journal Quest Entry', 'QuestTag=EntryID', 'q_main=10'),
    ('jump_waypoint', 'Jump PC to Waypoint', 'Waypoint Tag', 'WP_DEST'),
    ('spawn_creature', 'Spawn Creature at Waypoint', 'ResRef=WaypointTag', 'nw_goblin=WP_SPAWN'),
)

CONDITION_SPECS = (
    ('race', 'PC Race Is', 'RACIAL_TYPE_*', 'RACIAL_TYPE_ELF'),
    ('class', 'PC Has Class Level >=', 'CLASS_TYPE_*=MinLevel', 'CLASS_TYPE_FIGHTER=1'),
    ('level', 'PC Total Level >=', 'MinLevel', '5'),
    ('align_ge', 'PC Good/Evil Alignment', 'ALIGNMENT_GOOD|NEUTRAL|EVIL', 'ALIGNMENT_GOOD'),
    ('align_lc', 'PC Law/Chaos Alignment', 'ALIGNMENT_LAWFUL|NEUTRAL|CHAOTIC', 'ALIGNMENT_LAWFUL'),
    ('ability', 'PC Ability Score >=', 'ABILITY_*=MinScore', 'ABILITY_CHARISMA=14'),
    ('has_item', 'PC Possesses Item (Tag)', 'Item Tag', 'KEY_TAG'),
    ('has_gold', 'PC Has Gold >=', 'Amount', '100'),
    ('local_int', 'Local Int on PC ==', 'VarName=Value', 'quest_state=1'),
    ('quest_state', 'Journal Quest State >=', 'QuestTag=EntryID', 'q_main=10'),
    ('is_day', 'Is Daytime', '(none)', ''),
    ('is_night', 'Is Nighttime', '(none)', ''),
)

ACTION_SPECS = (
    ('give_item', 'Give Item to PC', 'Item ResRef', 'nw_it_mpotion001'),
    ('take_item', 'Take Item from PC', 'Item Tag', 'KEY_TAG'),
    ('give_gold', 'Give Gold to PC', 'Amount', '100'),
    ('take_gold', 'Take Gold from PC', 'Amount', '50'),
    ('give_xp', 'Give XP to PC', 'Amount', '250'),
    ('set_local_int', 'Set Local Int on PC', 'VarName=Value', 'quest_state=1'),
    ('journal_entry', 'Add Journal Quest Entry', 'QuestTag=EntryID', 'q_main=10'),
    ('adjust_alignment', 'Adjust PC Alignment', 'ALIGNMENT_*=Shift', 'ALIGNMENT_GOOD=5'),
    ('jump_waypoint', 'Jump PC to Waypoint', 'Waypoint Tag', 'WP_DEST'),
    ('play_animation', 'Play NPC Animation', 'ANIMATION_*', 'ANIMATION_FIREFORGET_BOW'),
    ('spawn_creature', 'Spawn Creature at Waypoint', 'ResRef=WaypointTag', 'nw_goblin=WP_SPAWN'),
)


def _condition_expr(cond_id, param=''):
    p = str(param or '').strip()
    if cond_id == 'race':
        return '(GetRacialType(oPC) == {})'.format(p or 'RACIAL_TYPE_HUMAN')
    if cond_id == 'class':
        cls, _, lvl = p.partition('=')
        return '(GetLevelByClass({}, oPC) >= {})'.format(cls.strip() or 'CLASS_TYPE_FIGHTER', lvl.strip() or '1')
    if cond_id == 'level':
        return '(GetHitDice(oPC) >= {})'.format(p or '1')
    if cond_id == 'align_ge':
        return '(GetAlignmentGoodEvil(oPC) == {})'.format(p or 'ALIGNMENT_GOOD')
    if cond_id == 'align_lc':
        return '(GetAlignmentLawChaos(oPC) == {})'.format(p or 'ALIGNMENT_LAWFUL')
    if cond_id == 'ability':
        ab, _, val = p.partition('=')
        return '(GetAbilityScore(oPC, {}) >= {})'.format(ab.strip() or 'ABILITY_CHARISMA', val.strip() or '12')
    if cond_id == 'has_item':
        return 'GetIsObjectValid(GetItemPossessedBy(oPC, "{}"))'.format(p or 'ITEM_TAG')
    if cond_id == 'has_gold':
        return '(GetGold(oPC) >= {})'.format(p or '100')
    if cond_id == 'local_int':
        name, _, val = p.partition('=')
        return '(GetLocalInt(oPC, "{}") == {})'.format(name.strip() or 'var_name', val.strip() or '1')
    if cond_id == 'quest_state':
        tag, _, eid = p.partition('=')
        return '(GetLocalInt(oPC, "NW_JOURNAL_ENTRY{}") >= {})'.format(tag.strip() or 'q_main', eid.strip() or '10')
    if cond_id == 'is_day':
        return 'GetIsDay()'
    if cond_id == 'is_night':
        return 'GetIsNight()'
    raise ValueError('Unknown condition id: {!r}'.format(cond_id))


def generate_conditional_script(conditions, combine='AND'):
    """Generate ``int StartingConditional()`` combining *conditions* with ``AND`` or ``OR``."""
    op = ' && ' if str(combine or 'AND').upper() != 'OR' else ' || '
    exprs = [_condition_expr(cid, param) for cid, param in (conditions or ())]
    body = op.join(exprs) if exprs else 'TRUE'
    return (
        'int StartingConditional()\n{\n'
        '    object oPC = GetPCSpeaker();\n'
        '    if (!GetIsObjectValid(oPC)) oPC = GetEnteringObject();\n'
        f'    return ({body});\n'
        '}\n'
    )


def _action_stmt(act_id, param=''):
    p = str(param or '').strip()
    if act_id == 'give_item':
        return '    CreateItemOnObject("{}", oPC);'.format(p or 'nw_it_mpotion001')
    if act_id == 'take_item':
        return (
            '    {\n'
            f'        object oIt = GetItemPossessedBy(oPC, "{p or "ITEM_TAG"}");\n'
            '        if (GetIsObjectValid(oIt)) DestroyObject(oIt);\n'
            '    }'
        )
    if act_id == 'give_gold':
        return '    GiveGoldToCreature(oPC, {});'.format(p or '100')
    if act_id == 'take_gold':
        return '    TakeGoldFromCreature({}, oPC, TRUE);'.format(p or '50')
    if act_id == 'give_xp':
        return '    GiveXPToCreature(oPC, {});'.format(p or '250')
    if act_id == 'set_local_int':
        name, _, val = p.partition('=')
        return '    SetLocalInt(oPC, "{}", {});'.format(name.strip() or 'var_name', val.strip() or '1')
    if act_id == 'journal_entry':
        tag, _, eid = p.partition('=')
        return '    AddJournalQuestEntry("{}", {}, oPC);'.format(tag.strip() or 'q_main', eid.strip() or '10')
    if act_id == 'adjust_alignment':
        al, _, shift = p.partition('=')
        return '    AdjustAlignment(oPC, {}, {});'.format(al.strip() or 'ALIGNMENT_GOOD', shift.strip() or '5')
    if act_id == 'jump_waypoint':
        return '    AssignCommand(oPC, JumpToLocation(GetLocation(GetWaypointByTag("{}"))));'.format(p or 'WP_DEST')
    if act_id == 'play_animation':
        return '    ActionPlayAnimation({});'.format(p or 'ANIMATION_FIREFORGET_BOW')
    if act_id == 'spawn_creature':
        res, _, wp = p.partition('=')
        return '    CreateObject(OBJECT_TYPE_CREATURE, "{}", GetLocation(GetWaypointByTag("{}")));'.format(
            res.strip() or 'nw_goblin', wp.strip() or 'WP_SPAWN',
        )
    raise ValueError('Unknown action id: {!r}'.format(act_id))


def generate_action_script(actions):
    """Generate ``void main()`` executing *actions* sequentially."""
    stmts = [_action_stmt(aid, param) for aid, param in (actions or ())]
    lines = [
        'void main()',
        '{',
        '    object oPC = GetPCSpeaker();',
        '    if (!GetIsObjectValid(oPC)) oPC = GetEnteringObject();',
    ]
    lines.extend(stmts or ['    // Add actions'])
    lines.append('}')
    return '\n'.join(lines) + '\n'


def generate_wizard_script(template_id, param=''):
    """Generate clean, ready-to-compile NWScript source for *template_id*."""
    p = str(param or '').strip()
    if template_id == 'give_item':
        item = p or 'nw_it_mpotion001'
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            '    if (!GetIsObjectValid(oPC)) oPC = GetEnteringObject();\n'
            f'    CreateItemOnObject("{item}", oPC);\n'
            '}\n'
        )
    if template_id == 'take_item':
        tag = p or 'ITEM_TAG'
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    object oItem = GetItemPossessedBy(oPC, "{tag}");\n'
            '    if (GetIsObjectValid(oItem)) DestroyObject(oItem);\n'
            '}\n'
        )
    if template_id == 'has_item':
        tag = p or 'ITEM_TAG'
        return (
            'int StartingConditional()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    return GetIsObjectValid(GetItemPossessedBy(oPC, "{tag}"));\n'
            '}\n'
        )
    if template_id == 'set_local_int':
        name, _, val = p.partition('=')
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    SetLocalInt(oPC, "{name.strip() or "var_name"}", {val.strip() or "1"});\n'
            '}\n'
        )
    if template_id == 'check_local_int':
        name, _, val = p.partition('=')
        return (
            'int StartingConditional()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    return GetLocalInt(oPC, "{name.strip() or "var_name"}") == {val.strip() or "1"};\n'
            '}\n'
        )
    if template_id == 'journal_entry':
        tag, _, eid = p.partition('=')
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    AddJournalQuestEntry("{tag.strip() or "q_main"}", {eid.strip() or "10"}, oPC);\n'
            '}\n'
        )
    if template_id == 'jump_waypoint':
        wp = p or 'WP_DEST'
        return (
            'void main()\n{\n'
            '    object oPC = GetEnteringObject();\n'
            '    if (!GetIsObjectValid(oPC)) oPC = GetPCSpeaker();\n'
            f'    location lDest = GetLocation(GetWaypointByTag("{wp}"));\n'
            '    AssignCommand(oPC, JumpToLocation(lDest));\n'
            '}\n'
        )
    if template_id == 'spawn_creature':
        resref, _, wp = p.partition('=')
        return (
            'void main()\n{\n'
            f'    location lLoc = GetLocation(GetWaypointByTag("{wp.strip() or "WP_SPAWN"}"));\n'
            f'    CreateObject(OBJECT_TYPE_CREATURE, "{resref.strip() or "nw_goblin"}", lLoc);\n'
            '}\n'
        )
    raise ValueError('Unknown script wizard template: {!r}'.format(template_id))


class ScriptWizardDialog(wx.Dialog):
    """Modal Script Wizard with Quick Templates, Conditional (AND/OR), and Action builders."""

    def __init__(self, parent):
        super().__init__(
            parent, -1, 'Script Wizard', size=(580, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.result = None  # (resref, source_text)
        self._cond_rows = []
        self._act_rows = []

        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(wx.StaticText(self, -1, 'Script ResRef:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.resref_ctrl = wx.TextCtrl(self, -1, 'new_wiz_script')
        top.Add(self.resref_ctrl, 1, wx.EXPAND)

        self.nb = wx.Notebook(self, -1)
        self._build_quick_tab()
        self._build_conditional_tab()
        self._build_action_tab()
        self.nb.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, lambda _e: (self._update_preview(), _e.Skip()))

        self.preview = wx.TextCtrl(self, -1, '', style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.preview.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.nb, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.preview, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self._update_preview()
        self.CentreOnParent()

    def _build_quick_tab(self):
        panel = wx.Panel(self.nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)
        grid.Add(wx.StaticText(panel, -1, 'Template:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tpl_choice = wx.Choice(panel, -1, choices=[lbl for _, lbl, _, _ in SCRIPT_WIZARD_TEMPLATES])
        self.tpl_choice.SetSelection(0)
        self.tpl_choice.Bind(wx.EVT_CHOICE, self._on_template_changed)
        grid.Add(self.tpl_choice, 1, wx.EXPAND)
        self.param_label = wx.StaticText(panel, -1, SCRIPT_WIZARD_TEMPLATES[0][2] + ':')
        self.param_ctrl = wx.TextCtrl(panel, -1, SCRIPT_WIZARD_TEMPLATES[0][3])
        self.param_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._update_preview())
        grid.Add(self.param_label, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.param_ctrl, 1, wx.EXPAND)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(s)
        self.nb.AddPage(panel, 'Quick Templates')

    def _build_conditional_tab(self):
        panel = wx.Panel(self.nb)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.cond_choice = wx.Choice(panel, -1, choices=[lbl for _, lbl, _, _ in CONDITION_SPECS])
        self.cond_choice.SetSelection(0)
        self.cond_param = wx.TextCtrl(panel, -1, CONDITION_SPECS[0][3])
        self.cond_choice.Bind(wx.EVT_CHOICE, lambda _e: self.cond_param.SetValue(CONDITION_SPECS[self.cond_choice.GetSelection()][3]))
        self.combine_choice = wx.Choice(panel, -1, choices=['AND', 'OR'])
        self.combine_choice.SetSelection(0)
        self.combine_choice.Bind(wx.EVT_CHOICE, lambda _e: self._update_preview())
        add_b = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
        del_b = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
        add_b.Bind(wx.EVT_BUTTON, self._on_add_cond)
        del_b.Bind(wx.EVT_BUTTON, self._on_del_cond)
        row.Add(self.cond_choice, 1, wx.RIGHT, 4)
        row.Add(self.cond_param, 1, wx.RIGHT, 4)
        row.Add(self.combine_choice, 0, wx.RIGHT, 4)
        row.Add(add_b, 0, wx.RIGHT, 4)
        row.Add(del_b, 0)
        self.cond_list = wx.ListBox(panel, -1, size=(-1, 80))
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(self.cond_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(s)
        self.nb.AddPage(panel, 'Conditional Builder')

    def _build_action_tab(self):
        panel = wx.Panel(self.nb)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.act_choice = wx.Choice(panel, -1, choices=[lbl for _, lbl, _, _ in ACTION_SPECS])
        self.act_choice.SetSelection(0)
        self.act_param = wx.TextCtrl(panel, -1, ACTION_SPECS[0][3])
        self.act_choice.Bind(wx.EVT_CHOICE, lambda _e: self.act_param.SetValue(ACTION_SPECS[self.act_choice.GetSelection()][3]))
        add_b = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
        del_b = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
        add_b.Bind(wx.EVT_BUTTON, self._on_add_act)
        del_b.Bind(wx.EVT_BUTTON, self._on_del_act)
        row.Add(self.act_choice, 1, wx.RIGHT, 4)
        row.Add(self.act_param, 1, wx.RIGHT, 4)
        row.Add(add_b, 0, wx.RIGHT, 4)
        row.Add(del_b, 0)
        self.act_list = wx.ListBox(panel, -1, size=(-1, 80))
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(self.act_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(s)
        self.nb.AddPage(panel, 'Action Builder')

    def _on_add_cond(self, _e):
        idx = self.cond_choice.GetSelection()
        cid, lbl, _, _ = CONDITION_SPECS[idx]
        p = self.cond_param.GetValue().strip()
        self._cond_rows.append((cid, p))
        self.cond_list.Append('{}: {}'.format(lbl, p))
        self._update_preview()

    def _on_del_cond(self, _e):
        sel = self.cond_list.GetSelection()
        if 0 <= sel < len(self._cond_rows):
            self._cond_rows.pop(sel)
            self.cond_list.Delete(sel)
            self._update_preview()

    def _on_add_act(self, _e):
        idx = self.act_choice.GetSelection()
        aid, lbl, _, _ = ACTION_SPECS[idx]
        p = self.act_param.GetValue().strip()
        self._act_rows.append((aid, p))
        self.act_list.Append('{}: {}'.format(lbl, p))
        self._update_preview()

    def _on_del_act(self, _e):
        sel = self.act_list.GetSelection()
        if 0 <= sel < len(self._act_rows):
            self._act_rows.pop(sel)
            self.act_list.Delete(sel)
            self._update_preview()

    def _on_template_changed(self, _event):
        idx = self.tpl_choice.GetSelection()
        if 0 <= idx < len(SCRIPT_WIZARD_TEMPLATES):
            _, _, lbl, default = SCRIPT_WIZARD_TEMPLATES[idx]
            self.param_label.SetLabel(lbl + ':')
            self.param_ctrl.SetValue(default)
            self._update_preview()

    def _update_preview(self):
        page = self.nb.GetSelection()
        if page == 0:
            idx = self.tpl_choice.GetSelection()
            if 0 <= idx < len(SCRIPT_WIZARD_TEMPLATES):
                self.preview.SetValue(generate_wizard_script(SCRIPT_WIZARD_TEMPLATES[idx][0], self.param_ctrl.GetValue()))
        elif page == 1:
            comb = 'OR' if self.combine_choice.GetSelection() == 1 else 'AND'
            self.preview.SetValue(generate_conditional_script(self._cond_rows, combine=comb))
        else:
            self.preview.SetValue(generate_action_script(self._act_rows))

    def _on_ok(self, _event):
        try:
            resref = validate_resref(self.resref_ctrl.GetValue())
        except ValueError as exc:
            wx.MessageBox(str(exc), 'Invalid ResRef', wx.OK | wx.ICON_ERROR, self)
            return
        self.result = (resref, self.preview.GetValue())
        self.EndModal(wx.ID_OK)
