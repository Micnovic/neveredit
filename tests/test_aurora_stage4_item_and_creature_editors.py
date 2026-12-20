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


def test_creature_derived_3e_stats_and_2da_auto_leveler():
    from neveredit.modernui.aurora_wizards import auto_level_creature_gff
    from neveredit.modernui.creature_cr import compute_creature_derived_stats

    # Fighter 5 with STR 16, DEX 14 (+2), CON 14 (+2), NaturalAC 2
    utc = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    utc.rootStructure = root
    root.add('Str', 16, 'BYTE')
    root.add('Dex', 14, 'BYTE')
    root.add('Con', 14, 'BYTE')
    root.add('Int', 12, 'BYTE')
    root.add('Wis', 10, 'BYTE')
    root.add('Cha', 8, 'BYTE')
    root.add('NaturalAC', 2, 'BYTE')
    cls = GFFStruct(2)
    cls.add('Class', 4, 'INT')       # Fighter
    cls.add('ClassLevel', 5, 'SHORT')
    root.add('ClassList', [cls], 'List')

    st = compute_creature_derived_stats(utc)
    assert st['total_level'] == 5
    assert st['bab'] == 5
    assert st['ac'] == 14   # 10 + 2 NaturalAC + 2 DEX
    assert st['fort'] == 6  # base 4 + 2 CON
    assert st['ref'] == 3   # base 1 + 2 DEX
    assert st['will'] == 1  # base 1 + 0 WIS

    # 2DA-aware Auto-Leveler
    sk0 = GFFStruct(0)
    sk0.add('Rank', 0, 'BYTE')
    sk1 = GFFStruct(0)
    sk1.add('Rank', 0, 'BYTE')
    root.add('SkillList', [sk0, sk1], 'List')

    fake_twoda = SimpleNamespace(
        cell=lambda tbl, row, col: {
            ('classes', 4, 'HitDie'): '10',
            ('classes', 4, 'SkillPointBase'): '2',
            ('classes', 4, 'FeatsTable'): 'cls_feat_fight',
        }.get((tbl, row, col), ''),
        get_table=lambda tbl: [
            {'List': '3', 'GrantedOnLevel': '1', 'FeatIndex': '2'},
            {'List': '3', 'GrantedOnLevel': '4', 'FeatIndex': '45'},
            {'List': '3', 'GrantedOnLevel': '10', 'FeatIndex': '99'},
        ] if tbl == 'cls_feat_fight' else [],
    )
    hp = auto_level_creature_gff(utc, 6, twoda=fake_twoda)
    assert hp == 10 + 5 * 6  # HD 10 -> 10 + 5*(10//2 + 1) = 40
    feats = [int(f.entries['Feat'][0]) for f in root.entries['FeatList'][0]]
    assert 2 in feats and 45 in feats and 99 not in feats
    assert sk0.entries['Rank'][0] == 9  # capped at lvl + 3 = 9
