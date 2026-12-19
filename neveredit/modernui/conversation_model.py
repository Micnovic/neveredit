"""wx-free read-only model of a Neverwinter Nights dialogue.

The legacy :mod:`neveredit.game.Conversation` builds mutable node objects that
depend on a global ResourceManager. Viewers only need the tree and resolved
texts, so this module reads the DLG GFF directly and keeps the result plain and
inert. Cycles are represented as link nodes instead of recursing forever.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from neveredit.edit.gff_path import FieldStep, GFFPath, ListItemStep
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
    struct_path: Optional[GFFPath] = None
    link_path: Optional[GFFPath] = None
    active_script: str = ''
    sound: str = ''
    animation: int = 0
    quest: str = ''
    quest_entry: int = 0
    delay: int = 0xFFFFFFFF
    link_list_path: Optional[GFFPath] = None
    link_item_index: int = -1
    link_sibling_count: int = 0
    action_params: Tuple[Tuple[str, str], ...] = ()
    condition_params: Tuple[Tuple[str, str], ...] = ()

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


def read_script_params(struct, field_name) -> Tuple[Tuple[str, str], ...]:
    """Read NWN 1.69/EE ``ActionParams`` or ``ConditionParams`` list from *struct*."""
    items = _entries(struct, field_name)
    out = []
    for item in items:
        if isinstance(item, GFFStruct):
            key = _plain_text(_field(item, 'Key'))
            val = _plain_text(_field(item, 'Value'))
            out.append((key, val))
    return tuple(out)


def build_script_params_list(pairs) -> List[GFFStruct]:
    """Build a GFF ``List`` of ``GFFStruct(0)`` items with ``Key`` and ``Value`` fields."""
    out = []
    for key, val in (pairs or ()):
        k = str(key or '').strip()
        if not k:
            continue
        st = GFFStruct(0)
        st.add('Key', k, 'CExoString')
        st.add('Value', str(val or ''), 'CExoString')
        out.append(st)
    return out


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


def _build_node(index, role, npc_entries, pc_entries, resolver, path, depth=0,
                link_path=None, active_script='', condition_params=()):
    if index < 0 or depth > MAX_DEPTH:
        return None

    key = (role, index)
    if key in path:
        return ConversationNode(
            index=index, role='LINK', link_index=index,
            text='Cycle → {}'.format(index),
            link_path=link_path,
            active_script=active_script,
            condition_params=tuple(condition_params or ()),
        )

    entries = npc_entries if role == 'NPC' else pc_entries
    struct = entries.get(index)
    list_field = 'EntryList' if role == 'NPC' else 'ReplyList'
    struct_path = GFFPath((FieldStep(list_field), ListItemStep(index)))

    if struct is None:
        return ConversationNode(
            index=index, role=role, text='<missing node {}>'.format(index),
            struct_path=struct_path,
            link_path=link_path,
            active_script=active_script,
            condition_params=tuple(condition_params or ()),
        )

    node = ConversationNode(
        index=index,
        role=role,
        text=_loc_text(struct, resolver),
        speaker=(_plain_text(_field(struct, 'Speaker'))
                 if role == 'NPC' else 'Player'),
        script=_plain_text(_field(struct, 'Script')),
        comment=_plain_text(_field(struct, 'Comment')),
        struct_path=struct_path,
        link_path=link_path,
        active_script=active_script,
        sound=_plain_text(_field(struct, 'Sound')),
        animation=_as_int(_field(struct, 'Animation'), 0),
        quest=_plain_text(_field(struct, 'Quest')),
        quest_entry=_as_int(_field(struct, 'QuestEntry'), 0),
        delay=_as_int(_field(struct, 'Delay'), 0xFFFFFFFF),
        link_list_path=link_path.parent if link_path is not None else None,
        link_item_index=(
            link_path.steps[-1].index
            if link_path is not None and hasattr(link_path.steps[-1], 'index')
            else -1
        ),
        action_params=read_script_params(struct, 'ActionParams'),
        condition_params=tuple(condition_params or ()),
    )

    next_path = path | {key}
    child_role = 'PC' if role == 'NPC' else 'NPC'
    child_field = 'RepliesList' if role == 'NPC' else 'EntriesList'

    child_entries = _entries(struct, child_field)
    sibling_count = len(child_entries)
    for child_idx, child in enumerate(child_entries):
        target = _as_int(_field(child, 'Index'), -1)
        child_link_path = struct_path.child_field(child_field).child_index(child_idx)
        child_active = _plain_text(_field(child, 'Active'))
        child_cond_params = read_script_params(child, 'ConditionParams')
        # In the DLG format IsChild == 0 means an embedded real node; 1 marks
        # a terminal link whose Index points at a node in the opposite list.
        real_node = _as_int(_field(child, 'IsChild'), 0) == 0
        if real_node:
            child_node = _build_node(
                target, child_role, npc_entries, pc_entries,
                resolver, next_path, depth + 1,
                link_path=child_link_path,
                active_script=child_active,
                condition_params=child_cond_params,
            )
            if child_node is not None:
                child_node.link_sibling_count = sibling_count
        else:
            comment = _plain_text(_field(child, 'LinkComment'))
            child_node = ConversationNode(
                index=target,
                role='LINK',
                link_index=target,
                text=(comment
                      or _node_text(target, child_role, npc_entries, pc_entries, resolver)
                      or 'Link → {}'.format(target)),
                script=child_active,
                comment=comment,
                link_path=child_link_path,
                active_script=child_active,
                link_list_path=child_link_path.parent,
                link_item_index=child_idx,
                link_sibling_count=sibling_count,
                condition_params=child_cond_params,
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

    starting_entries = _entries(root, 'StartingList')
    start_count = len(starting_entries)
    for start_idx, starting in enumerate(starting_entries):
        start_link_path = GFFPath((FieldStep('StartingList'), ListItemStep(start_idx)))
        node = _build_node(
            _as_int(_field(starting, 'Index'), -1), 'NPC',
            npc_entries, pc_entries, resolver, set(),
            link_path=start_link_path,
            active_script=_plain_text(_field(starting, 'Active')),
            condition_params=read_script_params(starting, 'ConditionParams'),
        )
        if node is not None:
            node.link_sibling_count = start_count
            roots.append(node)

    return ConversationModel(
        name=name or '',
        roots=roots,
        npc_count=len(npc_entries),
        pc_count=len(pc_entries),
    )
