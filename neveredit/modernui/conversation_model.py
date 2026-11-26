"""wx-free read-only model of a Neverwinter Nights dialogue.

The legacy :mod:`neveredit.game.Conversation` builds mutable node objects that
depend on a global ResourceManager. Viewers only need the tree and resolved
texts, so this module reads the DLG GFF directly and keeps the result plain and
inert. Cycles are represented as link nodes instead of recursing forever.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from neveredit.file.CExoLocString import CExoLocString
from neveredit.file.GFFFile import GFFFile, GFFStruct

from .strrefs import StrRefResolver


MAX_DEPTH = 64


@dataclass
class ConversationNode:
    index: int
    role: str
    text: str = ''
    speaker: str = ''
    script: str = ''
    comment: str = ''
    link_index: Optional[int] = None
    children: List['ConversationNode'] = field(default_factory=list)

    @property
    def label(self):
        if self.role == 'LINK':
            return 'Link → {}'.format(self.link_index)
        return '{} #{}'.format(self.role, self.index)


@dataclass
class ConversationModel:
    name: str
    roots: List[ConversationNode] = field(default_factory=list)
    npc_count: int = 0
    pc_count: int = 0

    @property
    def node_count(self):
        return self.npc_count + self.pc_count

    @property
    def summary(self):
        return '{} NPC, {} PC'.format(self.npc_count, self.pc_count)


def _field(struct, label, default=None):
    try:
        return struct[label]
    except Exception:
        return default


def _entries(struct, label):
    value = _field(struct, label)
    if value is None:
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _as_int(value, default=-1):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _indexed(structs):
    """Index DLG nodes by their position in ``EntryList``/``ReplyList``.

    Real DLG node structs do not carry an ``Index`` field: links and
    ``StartingList`` entries point at a position in the containing list. This
    matches the legacy game code, which indexes those lists directly.
    """
    return {position: struct for position, struct in enumerate(structs)}


def _plain_text(value):
    if value is None:
        return ''
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('latin1', errors='replace')
    return str(value)


def _loc_text(struct, resolver=None, label='Text'):
    raw = _field(struct, label)
    if raw is None:
        return ''
    if hasattr(raw, 'locStrings'):
        loc = raw
    else:
        try:
            loc = CExoLocString(raw)
        except Exception:
            return _plain_text(raw)
    if resolver is not None:
        return resolver.format_loc_string(loc)
    try:
        return loc.getString()
    except Exception:
        return ''


def _node_text(index, role, npc_entries, pc_entries, resolver=None):
    entries = npc_entries if role == 'NPC' else pc_entries
    struct = entries.get(index)
    return _loc_text(struct, resolver) if struct is not None else ''


def _build_node(index, role, npc_entries, pc_entries, resolver, path, depth=0):
    if index < 0 or depth > MAX_DEPTH:
        return None

    key = (role, index)
    if key in path:
        return ConversationNode(
            index=index, role='LINK', link_index=index,
            text='Cycle → {}'.format(index),
        )

    entries = npc_entries if role == 'NPC' else pc_entries
    struct = entries.get(index)
    if struct is None:
        return ConversationNode(
            index=index, role=role, text='<missing node {}>'.format(index),
        )

    node = ConversationNode(
        index=index,
        role=role,
        text=_loc_text(struct, resolver),
        speaker=(_plain_text(_field(struct, 'Speaker'))
                 if role == 'NPC' else 'Player'),
        script=_plain_text(_field(struct, 'Script')),
        comment=_plain_text(_field(struct, 'Comment')),
    )

    next_path = path | {key}
    child_role = 'PC' if role == 'NPC' else 'NPC'
    child_field = 'RepliesList' if role == 'NPC' else 'EntriesList'

    for child in _entries(struct, child_field):
        target = _as_int(_field(child, 'Index'), -1)
        # In the DLG format IsChild == 0 means an embedded real node; 1 marks
        # a terminal link whose Index points at a node in the opposite list.
        real_node = _as_int(_field(child, 'IsChild'), 0) == 0
        if real_node:
            child_node = _build_node(
                target, child_role, npc_entries, pc_entries,
                resolver, next_path, depth + 1,
            )
        else:
            comment = _plain_text(_field(child, 'LinkComment'))
            child_node = ConversationNode(
                index=target,
                role='LINK',
                link_index=target,
                text=(comment
                      or _node_text(target, child_role, npc_entries, pc_entries, resolver)
                      or 'Link → {}'.format(target)),
                script=_plain_text(_field(child, 'Active')),
                comment=comment,
            )
        if child_node is not None:
            node.children.append(child_node)

    return node


def build_conversation_model(gff, resolver: Optional[StrRefResolver] = None,
                             name: str = ''):
    """Return a read-only :class:`ConversationModel` for GFF *gff*."""
    if not isinstance(gff, GFFFile) or gff.getRoot() is None:
        return ConversationModel(name or '')

    root = gff.getRoot()
    npc_entries: Dict[int, GFFStruct] = _indexed(_entries(root, 'EntryList'))
    pc_entries: Dict[int, GFFStruct] = _indexed(_entries(root, 'ReplyList'))
    roots = []

    for starting in _entries(root, 'StartingList'):
        node = _build_node(
            _as_int(_field(starting, 'Index'), -1), 'NPC',
            npc_entries, pc_entries, resolver, set(),
        )
        if node is not None:
            roots.append(node)

    return ConversationModel(
        name=name or '',
        roots=roots,
        npc_count=len(npc_entries),
        pc_count=len(pc_entries),
    )
