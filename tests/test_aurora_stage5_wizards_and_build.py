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
    jrl.rootStructure = GFFStruct(0xFFFFFFFF)
    jrl.rootStructure.add('Categories', [], 'List')

    assert append_plot_to_journal_gff(jrl, 'q_kill', 'Slay Boss', quest_type='kill', xp_reward=300) is True
    assert append_plot_to_journal_gff(jrl, 'q_kill', 'Slay Boss', quest_type='kill', xp_reward=300) is False
    cats = jrl.getRoot().entries['Categories'][0]
    assert len(cats) == 1
    assert cats[0].entries['Tag'][0] == 'q_kill'
    assert cats[0].entries['XP'][0] == 300
    entries = cats[0].entries['EntryList'][0]
    assert [e.entries['ID'][0] for e in entries] == [10, 100]
