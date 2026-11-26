"""Tests for the wx-free DLG conversation model.

The fixtures mirror real DLG files: node structs in EntryList/ReplyList have no
``Index`` field, and their index is the position in the containing list. Only
link structs and StartingList entries carry an explicit ``Index``.
"""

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


def link(index, real_node=True, comment='', active=''):
    """Build a DLG link struct; IsChild == 0 points to a real child node."""
    struct = GFFStruct()
    struct.add('Index', index, 'INT')
    struct.add('Active', active, 'ResRef')
    struct.add('IsChild', 0 if real_node else 1, 'BYTE')
    if comment:
        struct.add('LinkComment', comment, 'CExoString')
    return struct


def node(strref, speaker='', script='', children=None,
         child_field='RepliesList'):
    """Build a DLG node struct without an explicit Index field."""
    struct = GFFStruct()
    struct.add('Text', (strref, []), 'CExoLocString')
    struct.add('Speaker', speaker, 'CExoString')
    struct.add('Script', script, 'ResRef')
    struct.add('Comment', 'comment {}'.format(strref), 'CExoString')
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
    npc0 = node(10, speaker='Guard', script='guard_ai',
                children=[link(0)])
    npc1 = node(12, speaker='Guard')
    pc0 = node(11, children=[link(1)], child_field='EntriesList')
    gff = make_gff(npc=[npc0, npc1], pc=[pc0])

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
    npc0 = node(10, children=[
        link(0, real_node=False, comment='See reply zero', active='cond'),
    ])
    pc0 = node(12, child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc0])

    model = build_conversation_model(gff, resolver())
    link_node = model.roots[0].children[0]

    assert link_node.role == 'LINK'
    assert link_node.link_index == 0
    assert link_node.text == 'See reply zero'
    assert link_node.script == 'cond'
    assert link_node.children == []


def test_link_without_comment_shows_target_text():
    npc0 = node(10, children=[link(0, real_node=False)])
    pc0 = node(12, child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc0])

    model = build_conversation_model(gff, resolver())

    assert model.roots[0].children[0].text == 'Guard: a passerby'


def test_cycles_become_link_nodes():
    npc0 = node(10, children=[link(0)])
    pc0 = node(11, children=[link(0)], child_field='EntriesList')
    gff = make_gff(npc=[npc0], pc=[pc0])

    model = build_conversation_model(gff, resolver())
    cycle = model.roots[0].children[0].children[0]

    assert cycle.role == 'LINK'
    assert cycle.link_index == 0
    assert cycle.text.startswith('Cycle')
    assert cycle.children == []


def test_node_position_wins_over_an_explicit_index_field():
    npc0 = node(10)
    npc0.add('Index', 99, 'INT')
    gff = make_gff(npc=[npc0])

    model = build_conversation_model(gff, resolver())

    assert model.roots[0].index == 0
    assert model.roots[0].text == 'Guard: hello'


def test_invalid_input_returns_empty_model():
    model = build_conversation_model(b'not a gff', resolver(), name='raw')
    assert model.name == 'raw'
    assert model.roots == []
    assert model.node_count == 0
