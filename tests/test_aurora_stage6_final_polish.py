"""Headless tests for Stage 6 final Aurora polish."""

from types import SimpleNamespace

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_tile_anim_loops_and_terrain_brush_footprint():
    from neveredit.edit import EditAreaTileCommand
    from neveredit.modernui.autotile import expand_brush_footprint

    are = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = root
    t0 = GFFStruct(1)
    t0.add('Tile_AnimLoop1', 1, 'BYTE')
    t0.add('Tile_AnimLoop2', 1, 'BYTE')
    t0.add('Tile_AnimLoop3', 0, 'BYTE')
    root.add('Tile_List', [t0], 'List')

    cmd = EditAreaTileCommand(are, 0, anim_loop1=0, anim_loop3=1)
    cmd.execute()
    assert t0.entries['Tile_AnimLoop1'][0] == 0
    assert t0.entries['Tile_AnimLoop2'][0] == 1
    assert t0.entries['Tile_AnimLoop3'][0] == 1
    cmd.undo()
    assert t0.entries['Tile_AnimLoop1'][0] == 1
    assert t0.entries['Tile_AnimLoop3'][0] == 0

    assert expand_brush_footprint(2, 2, 1, 4, 4) == [(2, 2)]
    assert len(expand_brush_footprint(1, 1, 2, 4, 4)) == 4
    assert len(expand_brush_footprint(2, 2, 3, 4, 4)) == 9
    # Clamped at corner (0, 0) for 3x3 -> 4 tiles
    assert len(expand_brush_footprint(0, 0, 3, 4, 4)) == 4


def test_encounter_spawn_points_and_2da_rules_filtering():
    from neveredit.modernui.creature_editor import class_spell_slots, filter_spells_for_class
    from neveredit.modernui.instance_props_dialog import (
        EditInstancePropertiesCommand,
        build_encounter_spawn_points,
        read_encounter_spawn_points,
    )
    from neveredit.modernui.item_editor import filter_item_properties_for_base_item

    # 1. Encounter SpawnPointList round-trip with Undo/Redo
    git = GFFFile()
    git.rootStructure = GFFStruct(0xFFFFFFFF)
    enc = GFFStruct(7)
    enc.add('Tag', 'ENC_BANDITS', 'CExoString')
    git.rootStructure.add('Encounter List', [enc], 'List')

    cmd = EditInstancePropertiesCommand(git, 'Encounter List', 0, [
        ('SpawnPointList', 'List', build_encounter_spawn_points([
            (10.0, 20.0, 0.5, 1.57),
            (12.0, 22.0, 0.5, 3.14),
        ])),
    ])
    cmd.execute()
    pts = read_encounter_spawn_points(enc)
    assert len(pts) == 2
    assert abs(pts[0][0] - 10.0) < 1e-4 and abs(pts[1][3] - 3.14) < 1e-4
    cmd.undo()
    assert read_encounter_spawn_points(enc) == []

    # 2. UTC 2DA spell filtering & class spell slots
    fake_twoda = SimpleNamespace(
        cell=lambda tbl, row, col: {
            ('classes', 10, 'SpellGainTable'): 'cls_spgn_wiz',
            ('cls_spgn_wiz', 4, 'SpellLevel0'): '4',
            ('cls_spgn_wiz', 4, 'SpellLevel1'): '3',
            ('cls_spgn_wiz', 4, 'SpellLevel2'): '2',
            ('cls_spgn_wiz', 4, 'SpellLevel3'): '1',
            ('baseitems', 16, 'PropColumn'): 'Armor',
        }.get((tbl, row, col), ''),
        get_table=lambda tbl: {
            'spells': [
                {'Label': 'Acid_Splash', 'Wiz_Sorc': '0', 'Cleric': '****'},
                {'Label': 'Fireball', 'Wiz_Sorc': '3', 'Cleric': '****'},
                {'Label': 'Cure_Light', 'Wiz_Sorc': '****', 'Cleric': '1'},
            ],
            'itempropdef': [
                {'Label': 'Ability_Bonus'},
                {'Label': 'AC_Bonus'},
                {'Label': 'Enhancement_Bonus'},
            ],
            'itemprops': [
                {'Armor': '1', 'Weapon': '1'},
                {'Armor': '1', 'Weapon': '0'},
                {'Armor': '0', 'Weapon': '1'},
            ],
        }.get(tbl, []),
    )

    wiz_l3 = filter_spells_for_class(fake_twoda, 10, 3)
    assert wiz_l3 == [(1, 'Fireball')]
    assert class_spell_slots(fake_twoda, 10, 5) == {0: 4, 1: 3, 2: 2, 3: 1}

    # 3. UTI 2DA Item Property filtering for Armor (base_item 16)
    armor_props = filter_item_properties_for_base_item(fake_twoda, 16)
    assert armor_props == [(0, 'Ability_Bonus'), (1, 'AC_Bonus')]
