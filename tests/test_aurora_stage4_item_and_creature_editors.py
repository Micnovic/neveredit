"""Headless tests for Stage 4 Aurora parity: UTI 19-part Armor Appearance & UTC 3e stats/fields."""

from types import SimpleNamespace

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_item_armor_part_fields_and_model_type():
    from neveredit.modernui.entity_widgets import execute_gff_updates
    from neveredit.modernui.item_editor import ARMOR_PART_FIELDS, classify_item_model_type

    assert len(ARMOR_PART_FIELDS) == 19
    names = {f for f, _ in ARMOR_PART_FIELDS}
    assert {'ArmorPart_Torso', 'ArmorPart_Belt', 'ArmorPart_Robe', 'ArmorPart_Neck', 'ArmorPart_Pelvis'} <= names

    fake_twoda = SimpleNamespace(
        cell=lambda tbl, row, col: {0: '0', 1: '1', 2: '2', 16: '3'}.get(row, '') if tbl == 'baseitems' else ''
    )
    assert classify_item_model_type(fake_twoda, 0) == 'simple'
    assert classify_item_model_type(fake_twoda, 1) == 'layered'
    assert classify_item_model_type(fake_twoda, 2) == 'composite'
    assert classify_item_model_type(fake_twoda, 16) == 'armor'
    assert classify_item_model_type(None, 16) == 'armor'
    assert classify_item_model_type(None, 4) == 'composite'

    uti = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    uti.rootStructure = root
    root.add('BaseItem', 16, 'INT')

    cmd = execute_gff_updates(uti, [
        ('ArmorPart_Torso', 'BYTE', 14),
        ('ArmorPart_Robe', 'BYTE', 3),
        ('ArmorPart_Belt', 'BYTE', 5),
    ])
    assert root.entries['ArmorPart_Torso'][0] == 14
    assert root.entries['ArmorPart_Robe'][0] == 3
    assert root.entries['ArmorPart_Belt'][0] == 5
    cmd.undo()
    assert 'ArmorPart_Torso' not in root.entries
