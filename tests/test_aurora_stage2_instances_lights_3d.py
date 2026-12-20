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


def test_door_snapping_custom_palette_sound_radii_and_waypoint_routes():
    import configparser
    from neveredit.modernui.area_map_model import build_area_map_model
    from neveredit.modernui.area_scene_model import (
        build_area_scene_model,
        build_waypoint_patrol_paths,
    )
    from neveredit.modernui.object_palette_model import PaletteNode, filter_palette_by_origin
    from neveredit.modernui.tileset_model import build_tileset_catalog, snap_door_to_tile_doorway

    # 1. Door snapping from [TILE0DOOR0]
    parser = configparser.ConfigParser()
    parser.read_string(
        '[TILES]\nCount=1\n'
        '[TILE0]\nModel=ttr01_a01\nDoors=1\n'
        '[TILE0DOOR0]\nX=2.0\nY=0.0\nZ=0.5\nOrientation=90.0\n'
    )
    cat = build_tileset_catalog(parser, resref='ttr01')
    tdef = cat.tiles[0]
    assert len(tdef.doors) == 1

    # Orientation 0°: tile (0,0) center is (5,5), door at (7,5,0.5), bearing 90°
    snap0 = snap_door_to_tile_doorway(0, 0, 6.5, 5.2, 0.0, 0, tdef)
    assert snap0 is not None
    assert abs(snap0[0] - 7.0) < 1e-4 and abs(snap0[1] - 5.0) < 1e-4
    assert abs(snap0[2] - 0.5) < 1e-4 and abs(snap0[3] - 90.0) < 1e-4

    # Orientation 1 (90° CCW): local (2,0) rotates to (0,2) -> world (5,7), bearing 180°
    snap1 = snap_door_to_tile_doorway(0, 0, 5.1, 6.8, 0.0, 1, tdef)
    assert snap1 is not None
    assert abs(snap1[0] - 5.0) < 1e-4 and abs(snap1[1] - 7.0) < 1e-4
    assert abs(snap1[3] - 180.0) < 1e-4

    # Out of snap range returns None
    assert snap_door_to_tile_doorway(0, 0, 0.0, 0.0, 0.0, 0, tdef, max_snap_dist=1.0) is None

    # 2. Palette Standard vs Custom filtering
    tree = [
        PaletteNode(name='Root', category_key='creature', children=[
            PaletteNode(name='Goblin', category_key='creature', resref='nw_goblin', source='game'),
            PaletteNode(name='Boss', category_key='creature', resref='my_boss', source='module'),
        ])
    ]
    std = filter_palette_by_origin(tree, 'standard')
    cust = filter_palette_by_origin(tree, 'custom')
    assert [n.resref for n in std[0].children] == ['nw_goblin']
    assert [n.resref for n in cust[0].children] == ['my_boss']

    # 3. Sound radii + Waypoint patrol paths
    are = GFFFile()
    are.rootStructure = GFFStruct(0xFFFFFFFF)
    are.rootStructure.add('Width', 2, 'INT')
    are.rootStructure.add('Height', 2, 'INT')
    are.rootStructure.add('Tileset', 'ttr01', 'ResRef')
    are.rootStructure.add('Tile_List', [], 'List')

    git = GFFFile()
    git.rootStructure = GFFStruct(0xFFFFFFFF)
    snd = GFFStruct(6)
    snd.add('Tag', 'CAMPFIRE_SND', 'CExoString')
    snd.add('PositionX', 4.0, 'FLOAT')
    snd.add('PositionY', 5.0, 'FLOAT')
    snd.add('PositionZ', 0.0, 'FLOAT')
    snd.add('MinDistance', 1.5, 'FLOAT')
    snd.add('MaxDistance', 12.0, 'FLOAT')
    git.rootStructure.add('SoundList', [snd], 'List')

    wps = []
    for tag, x, y in (
        ('WP_GUARD_02', 10.0, 2.0),
        ('WP_GUARD_01', 2.0, 2.0),
        ('POST_GUARD', 0.0, 0.0),
        ('WP_GUARD_10', 15.0, 8.0),
    ):
        w = GFFStruct(5)
        w.add('Tag', tag, 'CExoString')
        w.add('XPosition', x, 'FLOAT')
        w.add('YPosition', y, 'FLOAT')
        w.add('ZPosition', 0.0, 'FLOAT')
        wps.append(w)
    git.rootStructure.add('WaypointList', wps, 'List')

    area = build_area_map_model(are, git)
    scene = build_area_scene_model(area)
    sounds = [o for o in scene.objects if o.kind == 'sound']
    assert len(sounds) == 1
    assert abs(sounds[0].sound_min_dist - 1.5) < 1e-4
    assert abs(sounds[0].sound_max_dist - 12.0) < 1e-4

    paths = build_waypoint_patrol_paths(scene.objects)
    assert len(paths) == 1
    assert paths[0][0] == 'guard'
    assert [p[0] for p in paths[0][1]] == [0.0, 2.0, 10.0, 15.0]
