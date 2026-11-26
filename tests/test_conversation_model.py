"""Tests for the wx-free DLG conversation model."""

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.conversation_model import build_conversation_model
from neveredit.modernui.strrefs import StrRefResolver


class FakeTlk:
    def __init__(self):
        self.strings = {
            10: 'Guard: hello',
            11: 'Player: who are you?',
            12: 'Guard: a passerby',
        }

    def getString(self, strref):
        return self.strings.get(strref)


def resolver():
    return StrRefResolver(main_tlk=FakeTlk())


def link(index, is_child=True, comment='', active=''):
    struct = GFFStruct()
    struct.add('Index', index, 'INT')
    struct.add('Active', active, 'ResRef')
    struct.add('IsChild', 0 if is_child else 1, 'BYTE')
    struct.add('LinkComment', comment, 'CExoString')
    return struct


def node(index, strref, speaker='', script='', children=None, child_field='RepliesList'):
    struct = GFFStruct()
    struct.add('Index', index, 'INT')
    struct.add('Text', (strref, []), 'CExoLocString')
    struct.add('Speaker', speaker, 'CExoString')
    struct.add('Script', script, 'ResRef')
    struct.add('Comment', 'comment {}'.format(index), 'CExoString')
    struct.add(child_field, children or [], 'List')
    return struct


def make_gff(starting=None, npc=None, pc=None):
    gff = GFFFile()
    gff.type = 'DLG '
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    gff.add('StartingList', starting if starting is not None else [link(0)], 'List')
    gff.add('EntryList', npc if npc is not None else [], 'List')
    gff.add('ReplyList', pc if pc is not None else [], 'List')
    return gff


def test_dialog_tree_follows_npc_and_pc_nodes():
    npc0 = node(0, 10, speaker='Guard', script='guard_ai',
                children=[link(1)], child_field='RepliesList')
    pc1 = node(1, 11, children=[link(2)], child_field='EntriesList')
    npc2 = node(2, 12, speaker='Guard', child_field='RepliesList')
    gff = make_gff(npc=[npc0, npc2], pc=[pc1])

    model = build_conversation_model(gff, resolver(), name='demo')

    assert model.name == 'demo'
    assert model.summary == '2 NPC, 1 PC'
    assert len(model.roots) == 1

    root = model.roots[0]
    assert (root.role, root.text, root.speaker, root.script) == (
        'NPC', 'Guard: hello', 'Guard', 'guard_ai',
    )
    choice = root.children[0]
    assert (choice.role, choice.text, choice.speaker) == (
        'PC', 'Player: who are you?', 'Player',
    )
    assert choice.children[0].text == 'Guard: a passerby'


def test_non_child_links_are_terminal_nodes_with_target_text():
    npc0 = node(0, 10, children=[
        link(2, is_child=False, comment='See reply two', active='cond'),
    ])
    pc2 = node(2, 12, child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc2])

    model = build_conversation_model(gff, resolver())
    link_node = model.roots[0].children[0]

    assert link_node.role == 'LINK'
    assert link_node.link_index == 2
    assert link_node.text == 'See reply two'
    assert link_node.script == 'cond'
    assert link_node.children == []


def test_link_without_comment_shows_target_text():
    npc0 = node(0, 10, children=[link(2, is_child=False)])
    pc2 = node(2, 12, child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc2])

    model = build_conversation_model(gff, resolver())

    assert model.roots[0].children[0].text == 'Guard: a passerby'


def test_cycles_become_link_nodes():
    npc0 = node(0, 10, children=[link(1)])
    pc1 = node(1, 11, children=[link(0)], child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc1])

    model = build_conversation_model(gff, resolver())
    cycle = model.roots[0].children[0].children[0]

    assert cycle.role == 'LINK'
    assert cycle.link_index == 0
    assert cycle.text.startswith('Cycle')
    assert cycle.children == []


def test_invalid_input_returns_empty_model():
    model = build_conversation_model(b'not a gff', resolver(), name='raw')
    assert model.name == 'raw'
    assert model.roots == []
    assert model.node_count == 0
