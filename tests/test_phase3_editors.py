"""Unit tests for Phase 3: Creature CR calculator and Dialog Simulator."""

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.creature_cr import calculate_challenge_rating
from neveredit.modernui.dialog_simulator import DialogSimulator


def _make_utc(level=5, max_hp=45, nat_ac=2, str_val=16):
    gff = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    cls_st = GFFStruct(0)
    cls_st.add('Class', 4, 'INT')
    cls_st.add('ClassLevel', level, 'SHORT')
    root.add('ClassList', [cls_st], 'List')
    root.add('MaxHitPoints', max_hp, 'SHORT')
    root.add('NaturalAC', nat_ac, 'BYTE')
    for k in ('Str', 'Dex', 'Con', 'Int', 'Wis', 'Cha'):
        root.add(k, str_val if k == 'Str' else 10, 'BYTE')
    root.add('CRAdjust', 0, 'INT')
    gff.rootStructure = root
    return gff


def _make_dlg():
    gff = GFFFile()
    root = GFFStruct(0xFFFFFFFF)

    start_link = GFFStruct(0)
    start_link.add('Index', 0, 'DWORD')
    start_link.add('Active', '', 'ResRef')

    entry0 = GFFStruct(0)
    entry0.add('Speaker', 'guard', 'CExoString')
    entry0.add('Text', (-1, {0: 'Halt! Who goes there?'}), 'CExoLocString')
    entry0.add('Sound', 'vs_guard_01', 'ResRef')
    entry0.add('Script', '', 'ResRef')
    rep_link0 = GFFStruct(0)
    rep_link0.add('Index', 0, 'DWORD')
    rep_link0.add('Active', 'sc_is_friend', 'ResRef')
    rep_link1 = GFFStruct(1)
    rep_link1.add('Index', 1, 'DWORD')
    rep_link1.add('Active', '', 'ResRef')
    entry0.add('RepliesList', [rep_link0, rep_link1], 'List')

    entry1 = GFFStruct(1)
    entry1.add('Speaker', 'guard', 'CExoString')
    entry1.add('Text', (-1, {0: 'Pass, friend.'}), 'CExoLocString')
    entry1.add('RepliesList', [], 'List')

    reply0 = GFFStruct(0)
    reply0.add('Text', (-1, {0: 'A friend.'}), 'CExoLocString')
    e_link = GFFStruct(0)
    e_link.add('Index', 1, 'DWORD')
    e_link.add('Active', '', 'ResRef')
    reply0.add('EntriesList', [e_link], 'List')

    reply1 = GFFStruct(1)
    reply1.add('Text', (-1, {0: 'Goodbye.'}), 'CExoLocString')
    reply1.add('EntriesList', [], 'List')

    root.add('StartingList', [start_link], 'List')
    root.add('EntryList', [entry0, entry1], 'List')
    root.add('ReplyList', [reply0, reply1], 'List')
    gff.rootStructure = root
    return gff


def test_calculate_challenge_rating():
    utc = _make_utc(level=5, max_hp=45, nat_ac=2, str_val=16)
    cr = calculate_challenge_rating(utc)
    assert cr >= 5.0

    weak = _make_utc(level=0, max_hp=4, nat_ac=0, str_val=8)
    assert calculate_challenge_rating(weak) == 0.25


def test_dialog_simulator_walks_branches_and_conditions():
    dlg = _make_dlg()
    sim = DialogSimulator(dlg, condition_eval=lambda s: s == 'sc_is_friend')
    st0 = sim.start()
    assert not st0.ended
    assert st0.speaker == 'guard'
    assert st0.text == 'Halt! Who goes there?'
    assert len(st0.choices) == 2

    st1 = sim.choose_reply(0)
    assert not st1.ended
    assert st1.text == 'Pass, friend.'

    st_end = sim.choose_reply(1)
    assert st_end.ended
