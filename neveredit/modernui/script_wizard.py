"""Aurora-style NWScript Wizard (wx-free templates + dialog)."""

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
        vname = name.strip() or 'var_name'
        vval = val.strip() or '1'
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    SetLocalInt(oPC, "{vname}", {vval});\n'
            '}\n'
        )

    if template_id == 'check_local_int':
        name, _, val = p.partition('=')
        vname = name.strip() or 'var_name'
        vval = val.strip() or '1'
        return (
            'int StartingConditional()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    return GetLocalInt(oPC, "{vname}") == {vval};\n'
            '}\n'
        )

    if template_id == 'journal_entry':
        tag, _, eid = p.partition('=')
        qtag = tag.strip() or 'q_main'
        qid = eid.strip() or '10'
        return (
            'void main()\n{\n'
            '    object oPC = GetPCSpeaker();\n'
            f'    AddJournalQuestEntry("{qtag}", {qid}, oPC);\n'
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
        rref = resref.strip() or 'nw_goblin'
        wptag = wp.strip() or 'WP_SPAWN'
        return (
            'void main()\n{\n'
            f'    location lLoc = GetLocation(GetWaypointByTag("{wptag}"));\n'
            f'    CreateObject(OBJECT_TYPE_CREATURE, "{rref}", lLoc);\n'
            '}\n'
        )

    raise ValueError('Unknown script wizard template: {!r}'.format(template_id))


class ScriptWizardDialog(wx.Dialog):
    """Modal Script Wizard generating a new NWScript source."""

    def __init__(self, parent):
        super().__init__(parent, -1, 'Script Wizard', size=(500, 380))
        self.result = None  # (resref, source_text)

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, -1, 'Script ResRef:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.resref_ctrl = wx.TextCtrl(self, -1, 'new_wiz_script')
        grid.Add(self.resref_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Template:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tpl_choice = wx.Choice(self, -1, choices=[lbl for _, lbl, _, _ in SCRIPT_WIZARD_TEMPLATES])
        self.tpl_choice.SetSelection(0)
        self.tpl_choice.Bind(wx.EVT_CHOICE, self._on_template_changed)
        grid.Add(self.tpl_choice, 1, wx.EXPAND)

        self.param_label = wx.StaticText(self, -1, SCRIPT_WIZARD_TEMPLATES[0][2] + ':')
        self.param_ctrl = wx.TextCtrl(self, -1, SCRIPT_WIZARD_TEMPLATES[0][3])
        self.param_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._update_preview())
        grid.Add(self.param_label, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.param_ctrl, 1, wx.EXPAND)

        self.preview = wx.TextCtrl(self, -1, '', style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.preview.SetFont(wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        sizer.Add(self.preview, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self._update_preview()
        self.CentreOnParent()

    def _on_template_changed(self, _event):
        idx = self.tpl_choice.GetSelection()
        if 0 <= idx < len(SCRIPT_WIZARD_TEMPLATES):
            _, _, lbl, default = SCRIPT_WIZARD_TEMPLATES[idx]
            self.param_label.SetLabel(lbl + ':')
            self.param_ctrl.SetValue(default)
            self._update_preview()

    def _update_preview(self):
        idx = self.tpl_choice.GetSelection()
        if 0 <= idx < len(SCRIPT_WIZARD_TEMPLATES):
            tid = SCRIPT_WIZARD_TEMPLATES[idx][0]
            self.preview.SetValue(generate_wizard_script(tid, self.param_ctrl.GetValue()))

    def _on_ok(self, _event):
        try:
            resref = validate_resref(self.resref_ctrl.GetValue())
        except ValueError as exc:
            wx.MessageBox(str(exc), 'Invalid ResRef', wx.OK | wx.ICON_ERROR, self)
            return
        self.result = (resref, self.preview.GetValue())
        self.EndModal(wx.ID_OK)
