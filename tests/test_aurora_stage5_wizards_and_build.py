"""Headless tests for Stage 5 Aurora parity: Script Wizard, Plot Wizard, and Build Module checks."""

from types import SimpleNamespace

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_script_wizard_conditional_and_action_builders():
    from neveredit.modernui.script_wizard import (
        generate_action_script,
        generate_conditional_script,
    )

    cond_and = generate_conditional_script([
        ('race', 'RACIAL_TYPE_ELF'),
        ('level', '5'),
        ('has_gold', '200'),
        ('quest_state', 'q_goblin=10'),
    ], combine='AND')
    assert 'int StartingConditional()' in cond_and
    assert 'GetRacialType(oPC) == RACIAL_TYPE_ELF' in cond_and
    assert 'GetHitDice(oPC) >= 5' in cond_and
    assert 'GetGold(oPC) >= 200' in cond_and
    assert 'NW_JOURNAL_ENTRYq_goblin' in cond_and
    assert ' && ' in cond_and

    cond_or = generate_conditional_script([
        ('is_day', ''),
        ('align_ge', 'ALIGNMENT_GOOD'),
    ], combine='OR')
    assert 'GetIsDay()' in cond_or
    assert ' || ' in cond_or

    act = generate_action_script([
        ('give_gold', '150'),
        ('give_xp', '300'),
        ('journal_entry', 'q_goblin=100'),
        ('play_animation', 'ANIMATION_FIREFORGET_VICTORY1'),
    ])
    assert 'void main()' in act
    assert 'GiveGoldToCreature(oPC, 150);' in act
    assert 'GiveXPToCreature(oPC, 300);' in act
    assert 'AddJournalQuestEntry("q_goblin", 100, oPC);' in act
    assert 'ActionPlayAnimation(ANIMATION_FIREFORGET_VICTORY1);' in act


def test_plot_wizard_quest_types_and_journal_sync():
    from neveredit.modernui.aurora_wizards import (
        _gff_to_bytes,
        append_plot_to_journal_gff,
        build_plot_resources,
    )

    fetch_res = build_plot_resources('q_fetch', 'Lost Crown', quest_type='fetch')
    assert len(fetch_res) == 5

    kill_res = build_plot_resources('q_kill', 'Slay Boss', quest_type='kill', target_name='Orc Chief')
    assert len(kill_res) == 7
    assert any(r.endswith('_tg') and ext == 'UTC' for r, ext, _ in kill_res)
    assert any(r.endswith('_kd') and ext == 'NSS' for r, ext, _ in kill_res)

    deliv_res = build_plot_resources('q_deliv', 'Secret Letter', quest_type='deliver', target_name='Captain')
    assert len(deliv_res) == 6
    assert any(r.endswith('_rc') and ext == 'UTC' for r, ext, _ in deliv_res)

    jrl = GFFFile()
    jrl.type = 'JRL '
    jrl.version = 'V3.2'
    jrl.rootStructure = GFFStruct(0xFFFFFFFF)
    jrl.rootStructure.add('Categories', [], 'List')

    assert append_plot_to_journal_gff(jrl, 'q_kill', 'Slay Boss', quest_type='kill', xp_reward=300) is True
    assert append_plot_to_journal_gff(jrl, 'q_kill', 'Slay Boss', quest_type='kill', xp_reward=300) is False
    assert len(_gff_to_bytes(jrl)) > 0
    cats = jrl.getRoot().entries['Categories'][0]
    assert len(cats) == 1
    assert cats[0].entries['Tag'][0] == 'q_kill'
    assert cats[0].entries['XP'][0] == 300
    entries = cats[0].entries['EntryList'][0]
    assert [e.entries['ID'][0] for e in entries] == [10, 100]


def test_build_module_aurora_validations():
    from neveredit.edit.module_builder import build_module_report

    def _gff(fields):
        g = GFFFile()
        r = GFFStruct(0xFFFFFFFF)
        for k, (v, t) in fields.items():
            r.add(k, v, t)
        g.rootStructure = r
        return g

    a1_ref = GFFStruct(6); a1_ref.add('Area_Name', 'area_start', 'ResRef')
    a2_ref = GFFStruct(6); a2_ref.add('Area_Name', 'area_cave', 'ResRef')
    a3_ref = GFFStruct(6); a3_ref.add('Area_Name', 'area_island', 'ResRef')
    ifo = _gff({
        'Mod_Entry_Area': ('area_start', 'ResRef'),
        'Mod_Area_list': ([a1_ref, a2_ref, a3_ref], 'List'),
    })

    # area_start has a valid door to area_cave, a broken door, and a creature with missing script & item
    d_ok = GFFStruct(8); d_ok.add('Tag', 'D_TO_CAVE', 'CExoString'); d_ok.add('LinkedTo', 'WP_CAVE_IN', 'CExoString')
    d_bad = GFFStruct(8); d_bad.add('Tag', 'D_BROKEN', 'CExoString'); d_bad.add('LinkedTo', 'WP_NOWHERE', 'CExoString')
    inv = GFFStruct(0); inv.add('InventoryRes', 'missing_sword', 'ResRef')
    cre = GFFStruct(4); cre.add('Tag', 'GUARD', 'CExoString'); cre.add('ScriptHeartbeat', 'missing_hb', 'ResRef'); cre.add('ItemList', [inv], 'List')
    git_start = _gff({'Door List': ([d_ok, d_bad], 'List'), 'Creature List': ([cre], 'List')})

    wp_in = GFFStruct(5); wp_in.add('Tag', 'WP_CAVE_IN', 'CExoString')
    git_cave = _gff({'WaypointList': ([wp_in], 'List')})
    git_island = _gff({})

    enc_c = GFFStruct(0); enc_c.add('ResRef', 'missing_orc', 'ResRef')
    ute = _gff({'Tag': ('ENC_1', 'CExoString'), 'CreatureList': ([enc_c], 'List')})

    store = {
        ('module', 'IFO'): ifo,
        ('area_start', 'ARE'): _gff({}),
        ('area_cave', 'ARE'): _gff({}),
        ('area_island', 'ARE'): _gff({}),
        ('area_start', 'GIT'): git_start,
        ('area_cave', 'GIT'): git_cave,
        ('area_island', 'GIT'): git_island,
        ('enc_1', 'UTE'): ute,
    }

    def _entry(r, e):
        return SimpleNamespace(resref=r, ext=e, name='{}.{}'.format(r, e.lower()), source='module')

    entries = [_entry(r, e) for (r, e) in store]
    lib = SimpleNamespace(
        erf=object(),
        find_entry=lambda r, e: _entry(r.lower(), e.upper()) if (r.lower(), e.upper()) in store else None,
        list_entries=lambda extension=None, source=None: [
            ent for ent in entries if (extension is None or ent.ext == extension.upper())
        ],
        parse_entry=lambda ent: store[(ent.resref, ent.ext)],
    )

    report = build_module_report(lib, compile_scripts=False)
    msgs = [i.message for i in report.issues]
    assert any('WP_NOWHERE' in m for m in msgs)
    assert any('area_island' in m and 'unreachable' in m for m in msgs)
    assert not any('area_cave' in m and 'unreachable' in m for m in msgs)
    assert any('missing_hb' in m for m in msgs)
    assert any('missing_sword' in m for m in msgs)
    assert any('missing_orc' in m for m in msgs)
