"""Undoable command infrastructure and GFF edit commands."""

import copy
from abc import ABC, abstractmethod

from neveredit.file.GFFFile import GFFStruct

from .gff_path import GFFPath, ListItemStep, resolve_node
from .gff_types import (
    DEFAULT_ENCODING,
    default_gff_value,
    type_id_for_name,
    validate_field_label,
    validate_gff_value,
    validate_struct_id,
)


class Command(ABC):
    """Base class for undoable edits."""

    label = 'Edit'
    affected_path = None
    structural = False

    @abstractmethod
    def execute(self):
        """Apply the change."""

    @abstractmethod
    def undo(self):
        """Revert the change."""


class CommandStack:
    """Per-resource Undo/Redo stack with exact save-point dirty tracking."""

    def __init__(self):
        self._done = []
        self._undone = []
        self._save_point = 0

    @property
    def can_undo(self):
        return bool(self._done)

    @property
    def can_redo(self):
        return bool(self._undone)

    @property
    def undo_label(self):
        return self._done[-1].label if self._done else ''

    @property
    def redo_label(self):
        return self._undone[-1].label if self._undone else ''

    def peek_undo(self):
        return self._done[-1] if self._done else None

    def peek_redo(self):
        return self._undone[-1] if self._undone else None

    @property
    def is_dirty(self):
        return len(self._done) != self._save_point

    def execute(self, command):
        command.execute()
        if self._save_point > len(self._done):
            # Previous save point was on a redo branch that is now discarded.
            self._save_point = -1
        self._done.append(command)
        self._undone.clear()
        return command

    def undo(self):
        if not self._done:
            return None
        command = self._done.pop()
        command.undo()
        self._undone.append(command)
        return command

    def redo(self):
        if not self._undone:
            return None
        command = self._undone.pop()
        command.execute()
        self._done.append(command)
        return command

    def mark_saved(self):
        self._save_point = len(self._done)

    def clear(self):
        self._done.clear()
        self._undone.clear()
        self._save_point = 0


class SetFieldValueCommand(Command):
    """Replace the value of an existing non-container GFF field."""

    def __init__(self, gff, path, new_value, encoding=DEFAULT_ENCODING):
        if not isinstance(path, GFFPath):
            raise TypeError('path must be a GFFPath')
        node = resolve_node(gff, path)
        if node.kind != 'field':
            raise ValueError('Cannot set scalar value on {} node'.format(node.kind))
        validated = validate_gff_value(node.type_name, new_value, encoding=encoding)

        self._gff = gff
        self.affected_path = path
        self._type_id = node.type_id
        self._old_value = copy.deepcopy(node.value)
        self._new_value = copy.deepcopy(validated)
        self.label = "Edit '{}'".format(path.display())

    def execute(self):
        node = resolve_node(self._gff, self.affected_path)
        node.parent_struct.entries[node.field_label] = (
            copy.deepcopy(self._new_value),
            self._type_id,
        )

    def undo(self):
        node = resolve_node(self._gff, self.affected_path)
        node.parent_struct.entries[node.field_label] = (
            copy.deepcopy(self._old_value),
            self._type_id,
        )


class SetStructTypeCommand(Command):
    """Change the StructID (type) of a GFFStruct node."""

    def __init__(self, gff, path, new_struct_id):
        if not isinstance(path, GFFPath):
            raise TypeError('path must be a GFFPath')
        node = resolve_node(gff, path)
        if not isinstance(node.value, GFFStruct):
            raise ValueError('Node at {} is not a GFFStruct'.format(path.display()))
        validated = validate_struct_id(new_struct_id)

        self._gff = gff
        self.affected_path = path
        self._old_id = node.value.getType()
        self._new_id = validated
        self.label = "Edit StructID '{}'".format(path.display())

    def execute(self):
        node = resolve_node(self._gff, self.affected_path)
        node.value.setType(self._new_id)

    def undo(self):
        node = resolve_node(self._gff, self.affected_path)
        node.value.setType(self._old_id)


class AddFieldCommand(Command):
    """Add a new field to an existing GFFStruct."""

    structural = True

    def __init__(self, gff, struct_path, label, type_name, value=None, encoding=DEFAULT_ENCODING):
        if not isinstance(struct_path, GFFPath):
            raise TypeError('struct_path must be a GFFPath')
        node = resolve_node(gff, struct_path)
        if not isinstance(node.value, GFFStruct):
            raise ValueError('Node at {} is not a GFFStruct'.format(struct_path.display()))

        validated_label = validate_field_label(label)
        if validated_label in node.value.entries:
            raise ValueError('Field {!r} already exists in {}'.format(
                validated_label, struct_path.display()))

        type_id = type_id_for_name(type_name)
        if value is None:
            validated_value = default_gff_value(type_name)
        elif type_name == 'Struct':
            if not isinstance(value, GFFStruct):
                raise ValueError('Struct field value must be a GFFStruct')
            validated_value = value
        elif type_name == 'List':
            if not isinstance(value, list):
                raise ValueError('List field value must be a list')
            validated_value = value
        else:
            validated_value = validate_gff_value(type_name, value, encoding=encoding)

        self._gff = gff
        self._struct_path = struct_path
        self._field_label = validated_label
        self._type_id = type_id
        self._value = copy.deepcopy(validated_value)
        self.affected_path = struct_path.child_field(validated_label)
        self.label = "Add field '{}'".format(self.affected_path.display())

    def execute(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        struct_node.value.entries[self._field_label] = (
            copy.deepcopy(self._value),
            self._type_id,
        )

    def undo(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        struct_node.value.entries.pop(self._field_label, None)


class DeleteFieldCommand(Command):
    """Delete an existing field from its parent GFFStruct."""

    structural = True

    def __init__(self, gff, field_path):
        if not isinstance(field_path, GFFPath):
            raise TypeError('field_path must be a GFFPath')
        node = resolve_node(gff, field_path)
        if node.parent_struct is None or not node.field_label:
            raise ValueError('Node at {} is not a deletable struct field'.format(field_path.display()))

        self._gff = gff
        self._struct_path = field_path.parent
        self._field_label = node.field_label
        self._old_value = copy.deepcopy(node.value)
        self._type_id = node.type_id
        self.affected_path = self._struct_path
        self.label = "Delete field '{}'".format(field_path.display())

    def execute(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        struct_node.value.entries.pop(self._field_label, None)

    def undo(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        struct_node.value.entries[self._field_label] = (
            copy.deepcopy(self._old_value),
            self._type_id,
        )


class RenameFieldCommand(Command):
    """Rename an existing field inside its parent GFFStruct."""

    structural = True

    def __init__(self, gff, field_path, new_label):
        if not isinstance(field_path, GFFPath):
            raise TypeError('field_path must be a GFFPath')
        node = resolve_node(gff, field_path)
        if node.parent_struct is None or not node.field_label:
            raise ValueError('Node at {} is not a renamable struct field'.format(field_path.display()))

        validated_label = validate_field_label(new_label)
        if validated_label == node.field_label:
            raise ValueError('New field label is identical to the current label')
        if validated_label in node.parent_struct.entries:
            raise ValueError('Field {!r} already exists'.format(validated_label))

        self._gff = gff
        self._struct_path = field_path.parent
        self._old_label = node.field_label
        self._new_label = validated_label
        self.affected_path = self._struct_path.child_field(validated_label)
        self.label = "Rename '{}' to '{}'".format(self._old_label, self._new_label)

    def execute(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        entries = struct_node.value.entries
        entries[self._new_label] = entries.pop(self._old_label)

    def undo(self):
        struct_node = resolve_node(self._gff, self._struct_path)
        entries = struct_node.value.entries
        entries[self._old_label] = entries.pop(self._new_label)


class InsertListItemCommand(Command):
    """Insert a GFFStruct item into a GFF List field (used for Add and Duplicate)."""

    structural = True

    def __init__(self, gff, list_path, index=None, item=None):
        if not isinstance(list_path, GFFPath):
            raise TypeError('list_path must be a GFFPath')
        node = resolve_node(gff, list_path)
        if node.kind != 'list_field' or not isinstance(node.value, list):
            raise ValueError('Node at {} is not a GFF List'.format(list_path.display()))

        if index is None:
            index = len(node.value)
        if isinstance(index, bool) or not isinstance(index, int) or not (0 <= index <= len(node.value)):
            raise IndexError('Insert index {} out of range for list of length {}'.format(
                index, len(node.value)))

        if item is None:
            new_item = GFFStruct(0)
        elif isinstance(item, GFFStruct):
            new_item = copy.deepcopy(item)
        else:
            raise ValueError('List item must be a GFFStruct')

        self._gff = gff
        self._list_path = list_path
        self._index = index
        self._item = new_item
        self.affected_path = list_path.child_index(index)
        self.label = "Insert list item '{}'".format(self.affected_path.display())

    def execute(self):
        list_node = resolve_node(self._gff, self._list_path)
        list_node.value.insert(self._index, copy.deepcopy(self._item))

    def undo(self):
        list_node = resolve_node(self._gff, self._list_path)
        list_node.value.pop(self._index)


class DeleteListItemCommand(Command):
    """Delete an item from a GFF List field."""

    structural = True

    def __init__(self, gff, item_path):
        if not isinstance(item_path, GFFPath):
            raise TypeError('item_path must be a GFFPath')
        node = resolve_node(gff, item_path)
        if node.kind != 'list_item' or not item_path.steps or not isinstance(item_path.steps[-1], ListItemStep):
            raise ValueError('Node at {} is not a list item'.format(item_path.display()))

        self._gff = gff
        self._list_path = item_path.parent
        self._index = item_path.steps[-1].index
        self._old_item = copy.deepcopy(node.value)
        self.affected_path = self._list_path
        self.label = "Delete list item '{}'".format(item_path.display())

    def execute(self):
        list_node = resolve_node(self._gff, self._list_path)
        list_node.value.pop(self._index)

    def undo(self):
        list_node = resolve_node(self._gff, self._list_path)
        list_node.value.insert(self._index, copy.deepcopy(self._old_item))


class MoveListItemCommand(Command):
    """Move an item within a GFF List field to a new index."""

    structural = True

    def __init__(self, gff, item_path, new_index):
        if not isinstance(item_path, GFFPath):
            raise TypeError('item_path must be a GFFPath')
        node = resolve_node(gff, item_path)
        if node.kind != 'list_item' or not item_path.steps or not isinstance(item_path.steps[-1], ListItemStep):
            raise ValueError('Node at {} is not a list item'.format(item_path.display()))

        list_path = item_path.parent
        list_node = resolve_node(gff, list_path)
        old_index = item_path.steps[-1].index
        if isinstance(new_index, bool) or not isinstance(new_index, int) or not (0 <= new_index < len(list_node.value)):
            raise IndexError('Target index {} out of range'.format(new_index))
        if new_index == old_index:
            raise ValueError('Target index is identical to current index')

        self._gff = gff
        self._list_path = list_path
        self._old_index = old_index
        self._new_index = new_index
        self.affected_path = list_path.child_index(new_index)
        self.label = "Move list item '{}'".format(item_path.display())

    def execute(self):
        list_node = resolve_node(self._gff, self._list_path)
        item = list_node.value.pop(self._old_index)
        list_node.value.insert(self._new_index, item)

    def undo(self):
        list_node = resolve_node(self._gff, self._list_path)
        item = list_node.value.pop(self._new_index)
        list_node.value.insert(self._old_index, item)


class SetTextCommand(Command):
    """Replace the text content of a :class:`TextDocument`."""

    def __init__(self, doc_model, new_text):
        self._model = doc_model
        self._old_text = doc_model.text
        self._new_text = str(new_text)
        self.label = 'Edit text'

    def execute(self):
        self._model.text = self._new_text

    def undo(self):
        self._model.text = self._old_text


class SetTwoDACellCommand(Command):
    """Set a single cell in a :class:`TwoDAFile`."""

    def __init__(self, twoda, row_index, col_index, new_value):
        if not (0 <= row_index < len(twoda.rows)):
            raise IndexError('Row index {} out of range'.format(row_index))
        col_count = len(twoda.columnLabels)
        if not (0 <= col_index < col_count):
            raise IndexError('Column index {} out of range'.format(col_index))
        self._twoda = twoda
        self._row_index = row_index
        self._col_index = col_index
        row = twoda.rows[row_index]
        self._old_len = len(row)
        self._old_value = row[col_index] if col_index < len(row) else ''
        cleaned = str(new_value).strip()
        self._new_value = cleaned if cleaned else '****'
        self.affected_path = (row_index, col_index)
        self.label = 'Set 2DA cell ({}, {})'.format(row_index, col_index)

    def execute(self):
        row = self._twoda.rows[self._row_index]
        while len(row) <= self._col_index:
            row.append('****')
        row[self._col_index] = self._new_value

    def undo(self):
        row = self._twoda.rows[self._row_index]
        if self._col_index < self._old_len:
            row[self._col_index] = self._old_value
        else:
            del row[self._old_len:]


class InsertTwoDARowCommand(Command):
    """Insert a new row into a :class:`TwoDAFile`."""

    structural = True

    def __init__(self, twoda, row_index=None, values=None):
        if row_index is None:
            row_index = len(twoda.rows)
        if not (0 <= row_index <= len(twoda.rows)):
            raise IndexError('Row index {} out of range'.format(row_index))
        col_count = len(twoda.columnLabels)
        if values is None:
            new_row = [str(row_index)] + ['****'] * max(0, col_count - 1)
        else:
            new_row = [str(v) for v in values]
            while len(new_row) < col_count:
                new_row.append('****')
        self._twoda = twoda
        self._row_index = row_index
        self._new_row = new_row
        self.affected_path = (row_index, 0)
        self.label = 'Insert 2DA row {}'.format(row_index)

    def execute(self):
        self._twoda.rows.insert(self._row_index, list(self._new_row))

    def undo(self):
        self._twoda.rows.pop(self._row_index)


class DeleteTwoDARowCommand(Command):
    """Delete a row from a :class:`TwoDAFile`."""

    structural = True

    def __init__(self, twoda, row_index):
        if not (0 <= row_index < len(twoda.rows)):
            raise IndexError('Row index {} out of range'.format(row_index))
        self._twoda = twoda
        self._row_index = row_index
        self._old_row = list(twoda.rows[row_index])
        self.affected_path = (max(0, row_index - 1), 0)
        self.label = 'Delete 2DA row {}'.format(row_index)

    def execute(self):
        self._twoda.rows.pop(self._row_index)

    def undo(self):
        self._twoda.rows.insert(self._row_index, list(self._old_row))


class ReplaceBytesCommand(Command):
    """Replace the raw bytes of a :class:`BinaryDocument`."""

    def __init__(self, doc_model, new_bytes):
        self._model = doc_model
        self._old_bytes = bytes(doc_model.data)
        self._new_bytes = bytes(new_bytes)
        self.label = 'Replace resource bytes'

    def execute(self):
        self._model.data = self._new_bytes

    def undo(self):
        self._model.data = self._old_bytes


class CompoundCommand(Command):
    """Group multiple commands into a single atomic Undo/Redo step."""

    def __init__(self, commands, label='Batch edit'):
        self._commands = list(commands)
        self.label = label
        self.structural = any(getattr(c, 'structural', False) for c in self._commands)
        self.affected_path = self._commands[0].affected_path if self._commands else None

    @property
    def is_empty(self):
        return not self._commands

    def execute(self):
        for cmd in self._commands:
            cmd.execute()

    def undo(self):
        for cmd in reversed(self._commands):
            cmd.undo()
