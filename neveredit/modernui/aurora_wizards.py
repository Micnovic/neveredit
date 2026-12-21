"""Aurora-style creation wizards: Module, Plot, Creature Auto-Leveler, and Item."""

import io
import wx

from neveredit.file.GFFFile import FIELDTYPENAMES, GFFFile, GFFStruct


def _set_field(struct, label, value, ftype):
    t = FIELDTYPENAMES[ftype] if isinstance(ftype, str) else ftype
    struct.entries[label] = (value, t)


def _gff_to_bytes(gff):
    buf = io.BytesIO()
    gff.toFile(buf)
    return buf.getvalue()


def _make_gff(file_type, fields):
    gff = GFFFile()
    gff.type = file_type
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    for name, (val, ftype) in fields.items():
        root.add(name, val, ftype)
    gff.rootStructure = root
    return gff


def build_new_module_resources(mod_name, area_resref='area001', area_name='Start Area',
                               tileset='ttr01', width=4, height=4):
    """Build ``[(resref, ext, raw_bytes), ...]`` for a brand-new NWN module."""
    area_res = str(area_resref or 'area001').strip().lower()[:16]
    w = max(1, min(32, int(width)))
    h = max(1, min(32, int(height)))

    area_entry = GFFStruct(6)
    area_entry.add('Area_Name', area_res, 'ResRef')

    ifo = _make_gff('IFO ', {
        'Mod_Name': ((-1, [(0, str(mod_name or 'New Module'))]), 'CExoLocString'),
        'Mod_Tag': (str(mod_name or 'new_mod').lower().replace(' ', '_')[:32], 'CExoString'),
        'Mod_Entry_Area': (area_res, 'ResRef'),
        'Mod_Entry_X': (float(w) * 5.0, 'FLOAT'),
        'Mod_Entry_Y': (float(h) * 5.0, 'FLOAT'),
        'Mod_Entry_Z': (0.0, 'FLOAT'),
        'Mod_Entry_Dir_X': (0.0, 'FLOAT'),
        'Mod_Entry_Dir_Y': (1.0, 'FLOAT'),
        'Mod_Area_list': ([area_entry], 'List'),
        'Mod_HakList': ([], 'List'),
    })

    tiles = []
    for _ in range(w * h):
        t = GFFStruct(1)
        t.add('Tile_ID', 0, 'INT')
        t.add('Tile_Orientation', 0, 'INT')
        t.add('Tile_Height', 0, 'INT')
        t.add('Tile_MainLight1', 0, 'BYTE')
        t.add('Tile_MainLight2', 0, 'BYTE')
        t.add('Tile_SrcLight1', 0, 'BYTE')
        t.add('Tile_SrcLight2', 0, 'BYTE')
        t.add('Tile_AnimLoop1', 1, 'BYTE')
        t.add('Tile_AnimLoop2', 1, 'BYTE')
        t.add('Tile_AnimLoop3', 1, 'BYTE')
        tiles.append(t)

    are = _make_gff('ARE ', {
        'ResRef': (area_res, 'ResRef'),
        'Tag': (area_res, 'CExoString'),
        'Name': ((-1, [(0, str(area_name or 'Start Area'))]), 'CExoLocString'),
        'Tileset': (str(tileset or 'ttr01').lower()[:16], 'ResRef'),
        'Width': (w, 'INT'),
        'Height': (h, 'INT'),
        'Tile_List': (tiles, 'List'),
    })

    git = _make_gff('GIT ', {
        'Creature List': ([], 'List'),
        'Door List': ([], 'List'),
        'Encounter List': ([], 'List'),
        'List': ([], 'List'),
        'Placeable List': ([], 'List'),
        'SoundList': ([], 'List'),
        'StoreList': ([], 'List'),
        'TriggerList': ([], 'List'),
        'WaypointList': ([], 'List'),
    })

    gic = _make_gff('GIC ', {
        'Creature List': ([], 'List'),
        'Door List': ([], 'List'),
        'Encounter List': ([], 'List'),
        'List': ([], 'List'),
        'Placeable List': ([], 'List'),
        'SoundList': ([], 'List'),
        'StoreList': ([], 'List'),
        'TriggerList': ([], 'List'),
        'WaypointList': ([], 'List'),
    })

    jrl = _make_gff('JRL ', {'Categories': ([], 'List')})

    return [
        ('module', 'IFO', _gff_to_bytes(ifo)),
        (area_res, 'ARE', _gff_to_bytes(are)),
        (area_res, 'GIT', _gff_to_bytes(git)),
        (area_res, 'GIC', _gff_to_bytes(gic)),
        ('module', 'JRL', _gff_to_bytes(jrl)),
    ]


PLOT_QUEST_TYPES = (
    ('fetch', 'Fetch Item'),
    ('kill', 'Kill Target'),
    ('deliver', 'Deliver Item'),
)


def append_plot_to_journal_gff(jrl_gff, quest_tag, quest_name, quest_type='fetch',
                               item_name='Quest Relic', target_name='Bandit Leader', xp_reward=100):
    """Append a quest Category (entries 10 active & 100 complete) to *jrl_gff*.

    Returns ``True`` if added, ``False`` if *quest_tag* already exists.
    """
    tag = str(quest_tag or 'q_plot').strip().lower()[:32]
    root = jrl_gff.getRoot()
    cats = list(root.entries.get('Categories', ([],))[0] or [])
    for c in cats:
        if isinstance(c, GFFStruct) and str(c.entries.get('Tag', ('',))[0] or '').strip().lower() == tag:
            return False

    qtype = str(quest_type or 'fetch').strip().lower()
    if qtype == 'kill':
        active_txt = 'Defeat {} and report back.'.format(target_name or 'the target')
        done_txt = 'You defeated {} and completed the quest.'.format(target_name or 'the target')
    elif qtype == 'deliver':
        active_txt = 'Deliver {} to {}.'.format(item_name or 'the parcel', target_name or 'the recipient')
        done_txt = 'You delivered {} to {}.'.format(item_name or 'the parcel', target_name or 'the recipient')
    else:
        active_txt = 'Find {} and return it.'.format(item_name or 'the item')
        done_txt = 'You recovered {} and completed the quest.'.format(item_name or 'the item')

    e10 = GFFStruct(0)
    e10.add('ID', 10, 'DWORD')
    e10.add('End', 0, 'WORD')
    e10.add('Text', (-1, [(0, active_txt)]), 'CExoLocString')

    e100 = GFFStruct(0)
    e100.add('ID', 100, 'DWORD')
    e100.add('End', 1, 'WORD')
    e100.add('Text', (-1, [(0, done_txt)]), 'CExoLocString')

    cat = GFFStruct(len(cats))
    cat.add('Tag', tag, 'CExoString')
    cat.add('Name', (-1, [(0, str(quest_name or tag))]), 'CExoLocString')
    cat.add('XP', max(0, int(xp_reward)), 'DWORD')
    cat.add('Priority', 1, 'DWORD')
    cat.add('Comment', 'Generated by Plot Wizard ({})'.format(qtype), 'CExoString')
    cat.add('EntryList', [e10, e100], 'List')
    cats.append(cat)
    _set_field(root, 'Categories', cats, 'List')
    return True


def build_plot_resources(quest_tag, quest_name, npc_name='Quest Giver', item_name='Quest Relic',
                         xp_reward=100, quest_type='fetch', target_name='Bandit Leader'):
    """Generate a complete quest bundle (UTI/UTC/DLG/NSS) for fetch, kill, or deliver plots."""
    tag = str(quest_tag or 'q_plot').strip().lower()[:14]
    qtype = str(quest_type or 'fetch').strip().lower()
    item_res = (tag + '_it')[:16]
    npc_res = (tag + '_np')[:16]
    dlg_res = (tag + '_dl')[:16]
    sc_give = (tag + '_gv')[:16]
    sc_done = (tag + '_dn')[:16]

    uti = _make_gff('UTI ', {
        'TemplateResRef': (item_res, 'ResRef'),
        'Tag': (item_res, 'CExoString'),
        'LocalizedName': ((-1, [(0, str(item_name or 'Quest Item'))]), 'CExoLocString'),
        'BaseItem': (24, 'INT'),
        'Plot': (1, 'BYTE'),
        'StackSize': (1, 'WORD'),
    })

    utc = _make_gff('UTC ', {
        'TemplateResRef': (npc_res, 'ResRef'),
        'Tag': (npc_res, 'CExoString'),
        'FirstName': ((-1, [(0, str(npc_name or 'Quest Giver'))]), 'CExoLocString'),
        'Conversation': (dlg_res, 'ResRef'),
        'Plot': (1, 'BYTE'),
    })

    if qtype == 'kill':
        prompt_text = 'Please defeat {} for me.'.format(target_name or 'the target')
    elif qtype == 'deliver':
        prompt_text = 'Please deliver this {} to {}.'.format(item_name or 'parcel', target_name or 'the recipient')
    else:
        prompt_text = 'Please bring me the {}.'.format(item_name or 'item')

    reply0 = GFFStruct(0)
    reply0.add('Text', (-1, [(0, 'I will help you with {}.'.format(quest_name))]), 'CExoLocString')
    reply0.add('Script', sc_give, 'ResRef')
    reply0.add('EntriesList', [], 'List')

    rlink = GFFStruct(0)
    rlink.add('Index', 0, 'DWORD')

    entry0 = GFFStruct(0)
    entry0.add('Text', (-1, [(0, prompt_text)]), 'CExoLocString')
    entry0.add('RepliesList', [rlink], 'List')

    slink = GFFStruct(0)
    slink.add('Index', 0, 'DWORD')

    dlg = _make_gff('DLG ', {
        'EntryList': ([entry0], 'List'),
        'ReplyList': ([reply0], 'List'),
        'StartingList': ([slink], 'List'),
    })

    give_extra = (
        '    CreateItemOnObject("{}", oPC);\n'.format(item_res)
        if qtype == 'deliver' else ''
    )
    nss_give = (
        'void main()\n{{\n'
        '    object oPC = GetPCSpeaker();\n'
        '{}'
        '    AddJournalQuestEntry("{}", 10, oPC);\n'
        '}}\n'
    ).format(give_extra, tag).encode('utf-8')

    nss_done = (
        'void main()\n{{\n'
        '    object oPC = GetPCSpeaker();\n'
        '    AddJournalQuestEntry("{}", 100, oPC);\n'
        '    GiveXPToCreature(oPC, {});\n'
        '}}\n'
    ).format(tag, int(xp_reward)).encode('utf-8')

    out = [
        (item_res, 'UTI', _gff_to_bytes(uti)),
        (npc_res, 'UTC', _gff_to_bytes(utc)),
        (dlg_res, 'DLG', _gff_to_bytes(dlg)),
        (sc_give, 'NSS', nss_give),
        (sc_done, 'NSS', nss_done),
    ]

    if qtype == 'kill':
        tgt_res = (tag + '_tg')[:16]
        sc_die = (tag + '_kd')[:16]
        tgt_utc = _make_gff('UTC ', {
            'TemplateResRef': (tgt_res, 'ResRef'),
            'Tag': (tgt_res, 'CExoString'),
            'FirstName': ((-1, [(0, str(target_name or 'Quest Target'))]), 'CExoLocString'),
            'ScriptDeath': (sc_die, 'ResRef'),
        })
        nss_die = (
            'void main()\n{{\n'
            '    object oKiller = GetLastKiller();\n'
            '    SetLocalInt(oKiller, "{}_killed", 1);\n'
            '    AddJournalQuestEntry("{}", 50, oKiller);\n'
            '}}\n'
        ).format(tag, tag).encode('utf-8')
        out.append((tgt_res, 'UTC', _gff_to_bytes(tgt_utc)))
        out.append((sc_die, 'NSS', nss_die))
    elif qtype == 'deliver':
        rec_res = (tag + '_rc')[:16]
        rec_utc = _make_gff('UTC ', {
            'TemplateResRef': (rec_res, 'ResRef'),
            'Tag': (rec_res, 'CExoString'),
            'FirstName': ((-1, [(0, str(target_name or 'Quest Recipient'))]), 'CExoLocString'),
            'Plot': (1, 'BYTE'),
        })
        out.append((rec_res, 'UTC', _gff_to_bytes(rec_utc)))

    return out


def auto_level_creature_gff(gff, target_level, hit_die=8, twoda=None):
    """Auto-level a UTC GFF to *target_level*, updating ClassList, HP, saves, feats, skills, and CR."""
    lvl = max(1, min(40, int(target_level)))
    hd = max(4, min(12, int(hit_die)))
    root = gff.getRoot()
    classes = list(root.entries.get('ClassList', ([],))[0] or [])
    if not classes:
        cls_st = GFFStruct(2)
        cls_st.add('Class', 4, 'INT')
        cls_st.add('ClassLevel', lvl, 'SHORT')
        classes = [cls_st]
    else:
        _set_field(classes[0], 'ClassLevel', lvl, 'SHORT')
    _set_field(root, 'ClassList', classes, 'List')

    cid = int(classes[0].entries.get('Class', (4,))[0] or 4)
    skill_base = 2
    if twoda is not None:
        try:
            raw_hd = str(twoda.cell('classes', cid, 'HitDie') or '').strip()
            if raw_hd and raw_hd != '****':
                hd = max(4, min(12, int(raw_hd)))
            raw_sk = str(twoda.cell('classes', cid, 'SkillPointBase') or '').strip()
            if raw_sk and raw_sk != '****':
                skill_base = max(1, int(raw_sk))
            feat_tbl = str(twoda.cell('classes', cid, 'FeatsTable') or '').strip().lower()
            if feat_tbl and feat_tbl != '****':
                rows = twoda.get_table(feat_tbl) if hasattr(twoda, 'get_table') else None
                if rows:
                    existing_feats = set()
                    feat_list = list(root.entries.get('FeatList', ([],))[0] or [])
                    for f in feat_list:
                        if isinstance(f, GFFStruct) and 'Feat' in f.entries:
                            existing_feats.add(int(f.entries['Feat'][0]))
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        try:
                            lst = int(row.get('List') or 0)
                            granted = int(row.get('GrantedOnLevel') or 99)
                            fid = int(row.get('FeatIndex') or -1)
                        except (TypeError, ValueError):
                            continue
                        if lst == 3 and 1 <= granted <= lvl and fid >= 0 and fid not in existing_feats:
                            fs = GFFStruct(1)
                            fs.add('Feat', fid, 'WORD')
                            feat_list.append(fs)
                            existing_feats.add(fid)
                    _set_field(root, 'FeatList', feat_list, 'List')
        except Exception:
            pass

    int_score = int(root.entries.get('Int', (10,))[0] or 10)
    int_mod = (int_score - 10) // 2
    skill_budget = max(1, skill_base + int_mod) * (lvl + 3)
    skill_list = list(root.entries.get('SkillList', ([],))[0] or [])
    if skill_list:
        cap = min(255, lvl + 3)
        remaining = skill_budget
        for sk in skill_list:
            if remaining <= 0:
                break
            if isinstance(sk, GFFStruct) and 'Rank' in sk.entries:
                add = min(cap, remaining)
                _set_field(sk, 'Rank', max(int(sk.entries['Rank'][0] or 0), add), 'BYTE')
                remaining -= add
        _set_field(root, 'SkillList', skill_list, 'List')

    hp = max(1, hd + (lvl - 1) * (hd // 2 + 1))
    _set_field(root, 'HitPoints', hp, 'SHORT')
    _set_field(root, 'CurrentHitPoints', hp, 'SHORT')
    _set_field(root, 'MaxHitPoints', hp, 'SHORT')
    save_bonus = max(0, lvl // 2)
    _set_field(root, 'fortbonus', save_bonus, 'SHORT')
    _set_field(root, 'refbonus', save_bonus, 'SHORT')
    _set_field(root, 'willbonus', save_bonus, 'SHORT')
    _set_field(root, 'ChallengeRating', float(lvl), 'FLOAT')
    return hp


def build_item_gff(resref, name, base_item=0, cost=10, stack_size=1, plot=False):
    """Create a new ``UTI`` GFFFile from wizard parameters."""
    clean = str(resref or 'new_item').strip().lower()[:16]
    return _make_gff('UTI ', {
        'TemplateResRef': (clean, 'ResRef'),
        'Tag': (clean, 'CExoString'),
        'LocalizedName': ((-1, [(0, str(name or 'New Item'))]), 'CExoLocString'),
        'BaseItem': (int(base_item), 'INT'),
        'Cost': (max(0, int(cost)), 'DWORD'),
        'StackSize': (max(1, int(stack_size)), 'WORD'),
        'Plot': (1 if plot else 0, 'BYTE'),
    })


class ModuleWizardDialog(wx.Dialog):
    """Wizard dialog to create a new NWN module with a starting area."""

    def __init__(self, parent):
        super().__init__(parent, title='Module Wizard', size=(440, 300))
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.name_ctrl = wx.TextCtrl(self, -1, 'My New Module')
        self.area_name_ctrl = wx.TextCtrl(self, -1, 'Starting Area')
        self.area_res_ctrl = wx.TextCtrl(self, -1, 'area001')
        self.tileset_ctrl = wx.TextCtrl(self, -1, 'ttr01')
        self.width_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=4)
        self.height_ctrl = wx.SpinCtrl(self, -1, min=1, max=32, initial=4)

        for lbl, ctrl in (
            ('Module Name:', self.name_ctrl),
            ('Start Area Name:', self.area_name_ctrl),
            ('Start Area ResRef:', self.area_res_ctrl),
            ('Tileset ResRef:', self.tileset_ctrl),
            ('Width (tiles):', self.width_ctrl),
            ('Height (tiles):', self.height_ctrl),
        ):
            grid.Add(wx.StaticText(self, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(sizer)

    def build_resources(self):
        return build_new_module_resources(
            self.name_ctrl.GetValue(),
            area_resref=self.area_res_ctrl.GetValue(),
            area_name=self.area_name_ctrl.GetValue(),
            tileset=self.tileset_ctrl.GetValue(),
            width=self.width_ctrl.GetValue(),
            height=self.height_ctrl.GetValue(),
        )


class PlotWizardDialog(wx.Dialog):
    """Wizard dialog to generate a quest bundle (NPC, Item, DLG, Scripts)."""

    def __init__(self, parent):
        super().__init__(parent, title='Plot Wizard', size=(460, 340))
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.type_ctrl = wx.Choice(self, -1, choices=[lbl for _, lbl in PLOT_QUEST_TYPES])
        self.type_ctrl.SetSelection(0)
        self.tag_ctrl = wx.TextCtrl(self, -1, 'q_relic')
        self.name_ctrl = wx.TextCtrl(self, -1, 'The Lost Relic')
        self.npc_ctrl = wx.TextCtrl(self, -1, 'Elder Marcus')
        self.item_ctrl = wx.TextCtrl(self, -1, 'Ancient Relic')
        self.target_ctrl = wx.TextCtrl(self, -1, 'Bandit Leader')
        self.xp_ctrl = wx.SpinCtrl(self, -1, min=0, max=100000, initial=250)

        for lbl, ctrl in (
            ('Quest Type:', self.type_ctrl),
            ('Quest Tag:', self.tag_ctrl),
            ('Quest Name:', self.name_ctrl),
            ('Quest Giver Name:', self.npc_ctrl),
            ('Quest Item Name:', self.item_ctrl),
            ('Target / Recipient:', self.target_ctrl),
            ('XP Reward:', self.xp_ctrl),
        ):
            grid.Add(wx.StaticText(self, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(sizer)

    def quest_params(self):
        idx = max(0, min(self.type_ctrl.GetSelection(), len(PLOT_QUEST_TYPES) - 1))
        return {
            'quest_tag': self.tag_ctrl.GetValue(),
            'quest_name': self.name_ctrl.GetValue(),
            'npc_name': self.npc_ctrl.GetValue(),
            'item_name': self.item_ctrl.GetValue(),
            'target_name': self.target_ctrl.GetValue(),
            'xp_reward': self.xp_ctrl.GetValue(),
            'quest_type': PLOT_QUEST_TYPES[idx][0],
        }

    def build_resources(self):
        return build_plot_resources(**self.quest_params())


class ItemWizardDialog(wx.Dialog):
    """Wizard dialog to create a new UTI item blueprint."""

    def __init__(self, parent):
        super().__init__(parent, title='Item Wizard', size=(420, 290))
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.resref_ctrl = wx.TextCtrl(self, -1, 'custom_item')
        self.name_ctrl = wx.TextCtrl(self, -1, 'Custom Item')
        self.base_ctrl = wx.SpinCtrl(self, -1, min=0, max=255, initial=0)
        self.cost_ctrl = wx.SpinCtrl(self, -1, min=0, max=999999, initial=100)
        self.stack_ctrl = wx.SpinCtrl(self, -1, min=1, max=99, initial=1)
        self.plot_cb = wx.CheckBox(self, -1, 'Plot Item')

        for lbl, ctrl in (
            ('ResRef:', self.resref_ctrl),
            ('Item Name:', self.name_ctrl),
            ('BaseItem ID:', self.base_ctrl),
            ('Cost (GP):', self.cost_ctrl),
            ('Stack Size:', self.stack_ctrl),
            ('', self.plot_cb),
        ):
            grid.Add(wx.StaticText(self, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(sizer)

    def build_gff(self):
        return build_item_gff(
            self.resref_ctrl.GetValue(),
            self.name_ctrl.GetValue(),
            base_item=self.base_ctrl.GetValue(),
            cost=self.cost_ctrl.GetValue(),
            stack_size=self.stack_ctrl.GetValue(),
            plot=self.plot_cb.GetValue(),
        )


def link_area_transition(
    library, src_area, src_list, src_idx, dst_area, dst_list, dst_idx,
    bidirectional=True, source=None,
):
    """Link two doors/triggers/waypoints across areas atomically in one workspace transaction."""
    from neveredit.modernui.instance_props_dialog import EditInstancePropertiesCommand

    src_entry = library.find_entry(str(src_area).lower(), 'GIT')
    dst_entry = library.find_entry(str(dst_area).lower(), 'GIT')
    if src_entry is None or dst_entry is None:
        raise ValueError('Source or destination GIT not found')

    src_doc = library.workspace.get_document(src_entry.key) or library.workspace.open_document(
        src_entry, library.read_bytes(src_entry),
    )
    dst_doc = library.workspace.get_document(dst_entry.key) or library.workspace.open_document(
        dst_entry, library.read_bytes(dst_entry),
    )
    src_struct = src_doc.model.getRoot().entries[src_list][0][int(src_idx)]
    dst_struct = dst_doc.model.getRoot().entries[dst_list][0][int(dst_idx)]

    src_tag = str(src_struct.entries.get('Tag', ('',))[0] or '').strip()
    dst_tag = str(dst_struct.entries.get('Tag', ('',))[0] or '').strip()
    if not dst_tag:
        raise ValueError('Destination object has no Tag')

    dst_flag = 1 if dst_list == 'Door List' else 2
    src_flag = 1 if src_list == 'Door List' else 2

    with library.workspace.transaction('Link Area Transition'):
        cmd1 = EditInstancePropertiesCommand(
            src_doc.model, src_list, int(src_idx),
            [('LinkedTo', 'CExoString', dst_tag), ('LinkedToFlags', 'BYTE', dst_flag)],
        )
        library.workspace.execute_command(src_entry.key, cmd1, source=source)
        if bidirectional and src_tag and dst_list in ('Door List', 'TriggerList'):
            cmd2 = EditInstancePropertiesCommand(
                dst_doc.model, dst_list, int(dst_idx),
                [('LinkedTo', 'CExoString', src_tag), ('LinkedToFlags', 'BYTE', src_flag)],
            )
            library.workspace.execute_command(dst_entry.key, cmd2, source=source)
    return True


def create_creature_from_wizard(
    resref, first_name='Creature', last_name='', tag='', race=6,
    class_id=4, target_level=1, appearance=6, faction_id=1,
):
    """Build a valid auto-leveled UTC GFFFile from Creature Wizard parameters."""
    clean_res = str(resref or 'custom_npc').strip().lower()[:16]
    gff = GFFFile()
    gff.type = 'UTC '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root
    root.add('TemplateResRef', clean_res, 'ResRef')
    root.add('Tag', str(tag or clean_res.upper()), 'CExoString')
    root.add('FirstName', (-1, [(0, str(first_name or clean_res))]), 'CExoLocString')
    root.add('LastName', (-1, [(0, str(last_name or ''))]), 'CExoLocString')
    root.add('Race', int(race), 'BYTE')
    root.add('Appearance_Type', int(appearance), 'WORD')
    root.add('FactionID', int(faction_id), 'WORD')
    root.add('Str', 10, 'BYTE')
    root.add('Dex', 10, 'BYTE')
    root.add('Con', 10, 'BYTE')
    root.add('Int', 10, 'BYTE')
    root.add('Wis', 10, 'BYTE')
    root.add('Cha', 10, 'BYTE')
    cls_st = GFFStruct(2)
    cls_st.add('Class', int(class_id), 'INT')
    cls_st.add('ClassLevel', 1, 'SHORT')
    root.add('ClassList', [cls_st], 'List')
    root.add('HitPoints', 8, 'SHORT')
    root.add('CurrentHitPoints', 8, 'SHORT')
    root.add('MaxHitPoints', 8, 'SHORT')
    if int(target_level) > 1:
        auto_level_creature_gff(gff, target_level=int(target_level))
    return gff


class CreatureWizardDialog(wx.Dialog):
    """Aurora-style step-by-step Creature Wizard dialog."""

    def __init__(self, parent, resources=None):
        super().__init__(
            parent,
            title='Creature Wizard',
            size=(760, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.resources = resources

        scroll = wx.ScrolledWindow(self, -1, style=wx.VSCROLL)
        scroll.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.resref_ctrl = wx.TextCtrl(scroll, -1, 'custom_npc')
        self.first_ctrl = wx.TextCtrl(scroll, -1, 'Guard')
        self.last_ctrl = wx.TextCtrl(scroll, -1, '')
        self.tag_ctrl = wx.TextCtrl(scroll, -1, 'CUSTOM_NPC')
        self.race_ctrl = wx.SpinCtrl(scroll, -1, min=0, max=255, initial=6)
        self.class_ctrl = wx.SpinCtrl(scroll, -1, min=0, max=255, initial=4)
        self.level_ctrl = wx.SpinCtrl(scroll, -1, min=1, max=40, initial=1)
        self.app_ctrl = wx.SpinCtrl(scroll, -1, min=0, max=2000, initial=6)
        self.fac_ctrl = wx.SpinCtrl(scroll, -1, min=0, max=255, initial=1)

        for lbl, ctrl in (
            ('ResRef:', self.resref_ctrl),
            ('First Name:', self.first_ctrl),
            ('Last Name:', self.last_ctrl),
            ('Tag:', self.tag_ctrl),
            ('Race ID:', self.race_ctrl),
            ('Class ID:', self.class_ctrl),
            ('Target Level:', self.level_ctrl),
            ('Appearance ID:', self.app_ctrl),
            ('Faction ID:', self.fac_ctrl),
        ):
            grid.Add(wx.StaticText(scroll, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        scroll_sizer = wx.BoxSizer(wx.VERTICAL)
        scroll_sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        scroll.SetSizer(scroll_sizer)
        scroll.FitInside()

        from .model_preview import ModelPreview3D
        self.model_preview = ModelPreview3D(self, resources=resources)
        self.model_preview.SetMinSize((280, 340))

        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(scroll, 1, wx.EXPAND)
        body.Add(self.model_preview, 1, wx.EXPAND | wx.TOP | wx.RIGHT | wx.BOTTOM, 10)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(body, 1, wx.EXPAND)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

        self.app_ctrl.Bind(wx.EVT_SPINCTRL, lambda _e: self._refresh_preview())
        self.app_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._refresh_preview())
        self.race_ctrl.Bind(wx.EVT_SPINCTRL, lambda _e: self._refresh_preview())
        self.race_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._refresh_preview())
        self._refresh_preview()

    def _refresh_preview(self):
        if self.resources is None or not hasattr(self.model_preview, 'set_model_instances'):
            return
        try:
            app_id = int(self.app_ctrl.GetValue())
        except (TypeError, ValueError):
            return
        try:
            from .area_scene_model import SceneModelInstance
            from .object_models import ObjectModelResolver

            preview_struct = GFFStruct(0)
            _set_field(preview_struct, 'Appearance_Type', app_id, 'WORD')
            _set_field(preview_struct, 'Race', int(self.race_ctrl.GetValue()), 'BYTE')
            _set_field(preview_struct, 'Gender', 0, 'BYTE')
            for f in (
                'Appearance_Head', 'BodyPart_Torso', 'BodyPart_Pelvis', 'BodyPart_Neck',
                'BodyPart_RBicep', 'BodyPart_LBicep', 'BodyPart_RFArm', 'BodyPart_LFArm',
                'BodyPart_RHand', 'BodyPart_LHand', 'BodyPart_RThigh', 'BodyPart_LThigh',
                'BodyPart_RShin', 'BodyPart_LShin', 'BodyPart_RFoot', 'BodyPart_LFoot',
            ):
                _set_field(preview_struct, f, 1, 'BYTE')
            resolver = ObjectModelResolver(self.resources)
            creature_model = resolver.resolve_creature(struct=preview_struct)
            if creature_model is not None and creature_model.parts:
                palette_tuple = tuple(creature_model.palette)
                instances = [
                    SceneModelInstance(
                        resref=part.resref,
                        x=0.0, y=0.0, z=0.0, bearing=0.0,
                        base_resref=creature_model.base_resref,
                        attach_node=part.node,
                        palette=palette_tuple,
                    )
                    for part in creature_model.parts
                ]
                self.model_preview.set_model_instances(instances)
                return
            from .creature_editor import resolve_creature_model_resref
            from .twoda_resolver import TwoDAResolver
            twoda = getattr(self, '_twoda', None)
            if twoda is None:
                twoda = TwoDAResolver(self.resources)
                self._twoda = twoda
            mdl = resolve_creature_model_resref(twoda, app_id)
            self.model_preview.set_model(mdl)
        except Exception:
            pass

    def build_gff(self):
        return create_creature_from_wizard(
            self.resref_ctrl.GetValue(),
            first_name=self.first_ctrl.GetValue(),
            last_name=self.last_ctrl.GetValue(),
            tag=self.tag_ctrl.GetValue(),
            race=self.race_ctrl.GetValue(),
            class_id=self.class_ctrl.GetValue(),
            target_level=self.level_ctrl.GetValue(),
            appearance=self.app_ctrl.GetValue(),
            faction_id=self.fac_ctrl.GetValue(),
        )


def collect_area_transition_targets(library):
    """Return ``[(area_resref, list_name, idx, tag, label), ...]`` for module doors/triggers/waypoints."""
    out = []
    if library is None:
        return out
    kind_labels = (
        ('Door List', 'Door'),
        ('TriggerList', 'Trigger'),
        ('WaypointList', 'Waypoint'),
    )
    for git_entry in library.list_entries(extension='GIT', source='module'):
        area = git_entry.resref.lower()
        doc = library.workspace.get_document(git_entry.key) if hasattr(library, 'workspace') else None
        gff = doc.model if doc is not None else library.parse_entry(git_entry)
        if gff is None or gff.getRoot() is None:
            continue
        root = gff.getRoot()
        for lname, klabel in kind_labels:
            items = root.entries.get(lname, ([],))[0] or []
            for idx, st in enumerate(items):
                if not isinstance(st, GFFStruct):
                    continue
                tag = str(st.entries.get('Tag', ('',))[0] or '').strip()
                if tag:
                    label = '{} — {} #{} ({})'.format(area, klabel, idx, tag)
                    out.append((area, lname, idx, tag, label))
    return out


class AreaTransitionWizardDialog(wx.Dialog):
    """Aurora-style Area Transition Wizard linking two doors/triggers/waypoints."""

    def __init__(self, parent, library):
        super().__init__(parent, title='Area Transition Wizard', size=(500, 230))
        self.library = library
        all_targets = collect_area_transition_targets(library)
        self._src_targets = [t for t in all_targets if t[1] in ('Door List', 'TriggerList')]
        self._dst_targets = list(all_targets)

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.src_choice = wx.Choice(self, -1, choices=[t[4] for t in self._src_targets])
        self.dst_choice = wx.Choice(self, -1, choices=[t[4] for t in self._dst_targets])
        if self._src_targets:
            self.src_choice.SetSelection(0)
        if self._dst_targets:
            self.dst_choice.SetSelection(min(1, len(self._dst_targets) - 1))
        self.bidir_cb = wx.CheckBox(self, -1, 'Bidirectional link (when destination is Door/Trigger)')
        self.bidir_cb.SetValue(True)

        grid.Add(wx.StaticText(self, -1, 'Source (Door/Trigger):'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.src_choice, 1, wx.EXPAND)
        grid.Add(wx.StaticText(self, -1, 'Destination:'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.dst_choice, 1, wx.EXPAND)
        grid.Add(wx.StaticText(self, -1, ''), 0)
        grid.Add(self.bidir_cb, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def apply_link(self, source=None):
        si = self.src_choice.GetSelection()
        di = self.dst_choice.GetSelection()
        if not (0 <= si < len(self._src_targets)) or not (0 <= di < len(self._dst_targets)):
            raise ValueError('Select both source and destination objects.')
        sa, sl, sidx, _, _ = self._src_targets[si]
        da, dl, didx, _, _ = self._dst_targets[di]
        return link_area_transition(
            self.library, sa, sl, sidx, da, dl, didx,
            bidirectional=self.bidir_cb.GetValue(), source=source,
        )
