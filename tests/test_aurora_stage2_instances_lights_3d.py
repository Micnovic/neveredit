"""Headless tests for Stage 2 Aurora parity: full instance props, tile light paint, door snapping, 3D overlays."""

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_instance_script_hooks_and_inventory_roundtrip():
    from neveredit.modernui.instance_props_dialog import (
        EditInstancePropertiesCommand,
        INSTANCE_SCRIPT_HOOKS,
        build_instance_inventory,
        read_instance_inventory,
    )

    assert len(INSTANCE_SCRIPT_HOOKS['Creature List']) == 13
    assert len(INSTANCE_SCRIPT_HOOKS['Placeable List']) == 14
    assert len(INSTANCE_SCRIPT_HOOKS['Door List']) == 14
    assert len(INSTANCE_SCRIPT_HOOKS['TriggerList']) == 7
    assert len(INSTANCE_SCRIPT_HOOKS['Encounter List']) == 5
    assert len(INSTANCE_SCRIPT_HOOKS['StoreList']) == 2

    git = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = root
    cre = GFFStruct(4)
    cre.add('Tag', 'GUARD_01', 'CExoString')
    cre.add('Conversation', 'old_dlg', 'ResRef')
    cre.add('Plot', 0, 'BYTE')
    root.add('Creature List', [cre], 'List')

    inv_structs = build_instance_inventory([
        ('nw_it_mpotion001', True, False),
        ('nw_wswls001', False, True),
    ])
    cmd = EditInstancePropertiesCommand(git, 'Creature List', 0, [
        ('Conversation', 'ResRef', 'new_dlg'),
        ('Plot', 'BYTE', 1),
        ('ScriptHeartbeat', 'ResRef', 'my_hb'),
        ('ItemList', 'List', inv_structs),
    ])
    cmd.execute()
    assert cre.entries['Conversation'][0] == 'new_dlg'
    assert cre.entries['Plot'][0] == 1
    assert cre.entries['ScriptHeartbeat'][0] == 'my_hb'
    assert read_instance_inventory(cre) == [
        ('nw_it_mpotion001', True, False),
        ('nw_wswls001', False, True),
    ]

    cmd.undo()
    assert cre.entries['Conversation'][0] == 'old_dlg'
    assert cre.entries['Plot'][0] == 0
    assert 'ScriptHeartbeat' not in cre.entries
    assert read_instance_inventory(cre) == []


def test_tile_light_paint_colors_and_undo():
    from types import SimpleNamespace
    from neveredit.edit import EditAreaTileCommand
    from neveredit.modernui.area_palettes import TILE_LIGHT_SLOTS, TILE_MODES
    from neveredit.modernui.tile_lights_dialog import load_tile_light_colors

    assert any(mode == 'tile_light' for _lbl, mode in TILE_MODES)
    assert len(TILE_LIGHT_SLOTS) == 4

    # Default fallback palette
    defaults = load_tile_light_colors(None)
    assert len(defaults) == 32
    assert defaults[0][0] == 0 and 'Black' in defaults[0][1]

    # Custom lightcolor.2da override
    fake_2da = SimpleNamespace(
        columns=['Name', 'Red', 'Green', 'Blue'],
        rows=[
            ['Black', '0', '0', '0'],
            ['TorchOrange', '255', '128', '32'],
        ],
    )
    fake_res = SimpleNamespace(
        find_entry=lambda r, e: object() if (r, e) == ('lightcolor', '2DA') else None,
        parse_entry=lambda _ent: fake_2da,
    )
    custom = load_tile_light_colors(fake_res)
    assert custom == [(0, 'Black', (0, 0, 0)), (1, 'TorchOrange', (255, 128, 32))]

    # Painting a tile light via EditAreaTileCommand supports execute + undo
    are = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = root
    t0 = GFFStruct(1)
    t0.add('Tile_MainLight1', 0, 'BYTE')
    t0.add('Tile_SrcLight2', 0, 'BYTE')
    root.add('Tile_List', [t0], 'List')

    cmd = EditAreaTileCommand(are, 0, main_light1=5, src_light2=29)
    cmd.execute()
    assert t0.entries['Tile_MainLight1'][0] == 5
    assert t0.entries['Tile_SrcLight2'][0] == 29
    cmd.undo()
    assert t0.entries['Tile_MainLight1'][0] == 0
    assert t0.entries['Tile_SrcLight2'][0] == 0
