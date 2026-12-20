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
