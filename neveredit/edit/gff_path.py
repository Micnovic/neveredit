"""Immutable path addressing for nodes inside a GFFFile."""

from dataclasses import dataclass
from typing import Tuple, Union

from neveredit.file.GFFFile import FIELDTYPES, GFFStruct


@dataclass(frozen=True)
class FieldStep:
    """Step into a named field of a GFFStruct."""

    label: str


@dataclass(frozen=True)
class ListItemStep:
    """Step into an element of a GFF List field by index."""

    index: int


PathStep = Union[FieldStep, ListItemStep]


@dataclass(frozen=True)
class GFFPath:
    """Immutable path from a GFFFile's root GFFStruct to any nested node."""

    steps: Tuple[PathStep, ...] = ()

    def child_field(self, label):
        return GFFPath(self.steps + (FieldStep(label),))

    def child_index(self, index):
        return GFFPath(self.steps + (ListItemStep(index),))

    @property
    def is_root(self):
        return len(self.steps) == 0

    @property
    def parent(self):
        if not self.steps:
            return None
        return GFFPath(self.steps[:-1])

    def display(self):
        if not self.steps:
            return '<root>'
        parts = []
        for step in self.steps:
            if isinstance(step, FieldStep):
                if parts:
                    parts.append('.' + step.label)
                else:
                    parts.append(step.label)
            else:
                parts.append('[{}]'.format(step.index))
        return ''.join(parts)


@dataclass(frozen=True)
class ResolvedGFFNode:
    """Result of resolving a :class:`GFFPath` against a :class:`GFFFile`."""

    path: GFFPath
    kind: str  # 'root_struct', 'struct_field', 'list_item', 'list_field', 'field'
    value: object
    type_id: int
    type_name: str
    parent_struct: object = None
    field_label: str = ''


def resolve_node(gff, path):
    """Resolve *path* inside *gff* and return a :class:`ResolvedGFFNode`."""
    root = gff.getRoot()
    if root is None:
        raise KeyError('GFFFile has no root structure')
    if path.is_root:
        return ResolvedGFFNode(
            path=path,
            kind='root_struct',
            value=root,
            type_id=14,
            type_name='Struct',
        )

    current = root
    parent_struct = None
    field_label = ''
    current_type_id = 14

    for idx, step in enumerate(path.steps):
        if isinstance(step, FieldStep):
            if not isinstance(current, GFFStruct):
                raise KeyError('Expected GFFStruct before field {!r}'.format(step.label))
            if step.label not in current.entries:
                raise KeyError('Field {!r} not found at {}'.format(step.label, path.display()))
            parent_struct = current
            field_label = step.label
            current, current_type_id = current.entries[step.label]
        elif isinstance(step, ListItemStep):
            if not isinstance(current, list):
                raise KeyError('Expected List before index [{}]'.format(step.index))
            if not (0 <= step.index < len(current)):
                raise IndexError('List index {} out of range at {}'.format(step.index, path.display()))
            parent_struct = None
            field_label = ''
            current = current[step.index]
            current_type_id = 14 if isinstance(current, GFFStruct) else -1
        else:
            raise TypeError('Unknown path step: {!r}'.format(step))

        if idx == len(path.steps) - 1:
            type_name = FIELDTYPES.get(current_type_id, str(current_type_id))
            if isinstance(step, ListItemStep):
                kind = 'list_item'
            elif type_name == 'Struct':
                kind = 'struct_field'
            elif type_name == 'List':
                kind = 'list_field'
            else:
                kind = 'field'
            return ResolvedGFFNode(
                path=path,
                kind=kind,
                value=current,
                type_id=current_type_id,
                type_name=type_name,
                parent_struct=parent_struct,
                field_label=field_label,
            )

    raise KeyError('Failed to resolve {}'.format(path.display()))
