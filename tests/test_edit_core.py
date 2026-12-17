"""Unit tests for the wx-free neveredit.edit package."""

import io
import pytest

from neveredit.edit import (
    AddFieldCommand,
    DeleteFieldCommand,
    DeleteListItemCommand,
    EditWorkspace,
    GFFCodec,
    GFFPath,
    GFF_TYPE_NAMES,
    InsertListItemCommand,
    MoveListItemCommand,
    RenameFieldCommand,
    SetFieldValueCommand,
    SetStructTypeCommand,
    default_gff_value,
    parse_scalar_text,
    resolve_node,
    validate_field_label,
    validate_gff_value,
)
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.resource_kinds import ResourceKind
from neveredit.modernui.resource_model import ResourceEntry


def _make_sample_gff_bytes():
    gff = GFFFile()
    gff.type = 'UTC '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root
    root.add('HitPoints', 25, 'SHORT')
    root.add('Tag', 'goblin_01', 'CExoString')
    root.add('TemplateResRef', 'nw_goblin', 'ResRef')
    root.add('FirstName', (-1, [(0, 'Goblin')]), 'CExoLocString')
    root.add('Raw', b'\x01\x02', 'VOID')

    item = GFFStruct(3)
    item.add('Rank', 4, 'BYTE')
    root.add('SkillList', [item], 'List')

    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def _make_entry(source='module'):
    raw = _make_sample_gff_bytes()
    return ResourceEntry(
        key=('nw_goblin\0\0\0\0\0\0\0', 2027),
        name='nw_goblin.UTC',
        resref='nw_goblin',
        ext='UTC',
        kind=ResourceKind.CREATURE,
        type_id=2027,
        size=len(raw),
        source=source,
        reader=lambda: raw,
    ), raw


def test_gff_type_validation_and_parsing():
    assert parse_scalar_text('BYTE', '255') == 255
    with pytest.raises(ValueError):
        parse_scalar_text('BYTE', '256')
    with pytest.raises(ValueError):
        parse_scalar_text('BYTE', '-1')

    assert parse_scalar_text('ResRef', 'My_Area') == 'my_area'
    with pytest.raises(ValueError):
        parse_scalar_text('ResRef', 'a' * 17)

    assert parse_scalar_text('VOID', '0a ff 10') == b'\x0a\xff\x10'
    with pytest.raises(ValueError):
        parse_scalar_text('VOID', 'abc')

    assert validate_gff_value('CExoLocString', (-1, [(0, 'Hello')])) == (-1, [(0, 'Hello')])


def test_workspace_execute_undo_redo_and_save_point():
    ws = EditWorkspace()
    entry, raw = _make_entry('module')
    game_entry, _ = _make_entry('game')

    assert ws.is_editable(entry) is True
    assert ws.is_editable(game_entry) is False

    events = []
    ws.subscribe(events.append)

    doc = ws.open_document(entry, raw)
    assert doc.is_dirty is False

    hp_path = GFFPath().child_field('HitPoints')
    ws.execute_command(entry.key, SetFieldValueCommand(doc.model, hp_path, 42))
    assert doc.model['HitPoints'] == 42
    assert doc.is_dirty is True
    assert ws.has_dirty() is True

    # Undo back to save point clears dirty flag!
    ws.undo(entry.key)
    assert doc.model['HitPoints'] == 25
    assert doc.is_dirty is False
    assert ws.has_dirty() is False

    # Redo restores edit and dirty flag
    ws.redo(entry.key)
    assert doc.model['HitPoints'] == 42
    assert doc.is_dirty is True

    # Edit nested list item field and StructID
    item_path = GFFPath().child_field('SkillList').child_index(0)
    rank_path = item_path.child_field('Rank')
    ws.execute_command(entry.key, SetFieldValueCommand(doc.model, rank_path, 200))
    ws.execute_command(entry.key, SetStructTypeCommand(doc.model, item_path, 9))

    assert resolve_node(doc.model, rank_path).value == 200
    assert resolve_node(doc.model, item_path).value.getType() == 9

    payload = ws.collect_save_payload()
    assert entry.key in payload
    redecoded = GFFCodec().decode(payload[entry.key])
    assert redecoded['HitPoints'] == 42
    assert redecoded['SkillList'][0]['Rank'] == 200
    assert redecoded['SkillList'][0].getType() == 9

    ws.mark_saved(payload)
    assert doc.is_dirty is False
    assert ws.has_dirty() is False
    assert any(e.kind == 'saved' for e in events)


def test_workspace_revert_discards_unsaved_edits():
    ws = EditWorkspace()
    entry, raw = _make_entry('module')
    doc = ws.open_document(entry, raw)

    tag_path = GFFPath().child_field('Tag')
    ws.execute_command(entry.key, SetFieldValueCommand(doc.model, tag_path, 'boss_01'))
    assert doc.model['Tag'] == 'boss_01'
    assert doc.is_dirty is True

    ws.revert_document(entry.key)
    assert doc.model['Tag'] == 'goblin_01'
    assert doc.is_dirty is False
    assert doc.can_undo is False


def test_validate_field_label_and_defaults():
    assert validate_field_label('MyField_1') == 'MyField_1'
    with pytest.raises(ValueError):
        validate_field_label('')
    with pytest.raises(ValueError):
        validate_field_label('a' * 17)
    with pytest.raises(ValueError):
        validate_field_label('кириллица')

    for tname in GFF_TYPE_NAMES:
        val = default_gff_value(tname)
        assert val is not None


def test_add_rename_delete_field_commands_and_roundtrip():
    ws = EditWorkspace()
    entry, raw = _make_entry()
    doc = ws.open_document(entry, raw)
    events = []
    ws.subscribe(events.append)

    root = GFFPath()
    # Add all 16 GFF types with default values and verify serialization roundtrip.
    for idx, tname in enumerate(GFF_TYPE_NAMES):
        label = 'F{:02d}_{}'.format(idx, tname[:8])
        cmd = AddFieldCommand(doc.model, root, label, tname)
        ws.execute_command(entry.key, cmd)
        assert doc.model.getRoot().hasEntry(label)

    assert any(e.kind == 'document_changed' and e.structural for e in events)

    # Rename one field
    renamed_path = root.child_field('F00_BYTE')
    ws.execute_command(entry.key, RenameFieldCommand(doc.model, renamed_path, 'RenamedByte'))
    assert not doc.model.getRoot().hasEntry('F00_BYTE')
    assert doc.model.getRoot().hasEntry('RenamedByte')

    # Delete it
    ws.execute_command(entry.key, DeleteFieldCommand(doc.model, root.child_field('RenamedByte')))
    assert not doc.model.getRoot().hasEntry('RenamedByte')

    # Serialize and reload to verify valid GFF binary output
    saved = doc.serialize()
    reloaded = GFFFile()
    reloaded.fromFile(io.BytesIO(saved))
    assert not reloaded.getRoot().hasEntry('RenamedByte')
    assert reloaded.getRoot().hasEntry('F14_Struct')
    assert reloaded.getRoot().hasEntry('F15_List')

    # Undo delete -> undo rename -> field is back under original name
    ws.undo(entry.key)
    assert doc.model.getRoot().hasEntry('RenamedByte')
    ws.undo(entry.key)
    assert doc.model.getRoot().hasEntry('F00_BYTE')
    assert not doc.model.getRoot().hasEntry('RenamedByte')


def test_list_item_insert_duplicate_move_delete_and_undo():
    ws = EditWorkspace()
    entry, raw = _make_entry()
    doc = ws.open_document(entry, raw)

    list_path = GFFPath().child_field('SkillList')
    # Insert new empty item at end
    ws.execute_command(entry.key, InsertListItemCommand(doc.model, list_path))
    items = resolve_node(doc.model, list_path).value
    assert len(items) == 2
    assert items[1].getType() == 0

    # Duplicate item 0 at index 1
    orig = items[0]
    ws.execute_command(entry.key, InsertListItemCommand(doc.model, list_path, index=1, item=orig))
    items = resolve_node(doc.model, list_path).value
    assert len(items) == 3
    assert items[1].getType() == 3
    assert items[1] is not items[0]

    # Move item 2 up to index 0
    ws.execute_command(entry.key, MoveListItemCommand(doc.model, list_path.child_index(2), 0))
    items = resolve_node(doc.model, list_path).value
    assert [it.getType() for it in items] == [0, 3, 3]

    # Delete item 0
    ws.execute_command(entry.key, DeleteListItemCommand(doc.model, list_path.child_index(0)))
    items = resolve_node(doc.model, list_path).value
    assert [it.getType() for it in items] == [3, 3]

    # Undo delete -> undo move -> undo duplicate -> undo insert
    ws.undo(entry.key)
    assert [it.getType() for it in resolve_node(doc.model, list_path).value] == [0, 3, 3]
    ws.undo(entry.key)
    assert [it.getType() for it in resolve_node(doc.model, list_path).value] == [3, 3, 0]
    ws.undo(entry.key)
    assert [it.getType() for it in resolve_node(doc.model, list_path).value] == [3, 0]
    ws.undo(entry.key)
    assert [it.getType() for it in resolve_node(doc.model, list_path).value] == [3]
    assert doc.is_dirty is False
