"""Tests for TilesetCatalog, auto-tiling, ObjectPaletteModel, and batch/add commands."""

import configparser
import io
import math
from types import SimpleNamespace

import pytest

from neveredit.edit import (
    AddAreaObjectCommand,
    BatchEditAreaTilesCommand,
    EditWorkspace,
)
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import AreaMapModel, TileCell
from neveredit.modernui.area_scene_model import (
    SceneCamera,
    build_area_scene_model,
    screen_to_world_on_plane,
)
from neveredit.modernui.autotile import (
    paint_crosser,
    paint_group,
    paint_raw_tile,
    paint_terrain,
)
from neveredit.modernui.object_palette_model import (
    blueprint_to_git_struct,
    build_object_palette,
    filter_palette_nodes,
    parse_itp_palette,
)
from neveredit.modernui.resource_kinds import kind_for_extension
from neveredit.modernui.tileset_model import build_tileset_catalog


SAMPLE_SET = """
[GENERAL]
Name=Forest
Type=Exterior
HeightTransition=5.0
DefaultTerrain=Grass

[TERRAINS]
Count=2
[TERRAIN0]
Name=Grass
[TERRAIN1]
Name=Trees

[CROSSERS]
Count=1
[CROSSER0]
Name=Road

[GROUPS]
Count=1
[GROUP0]
Name=Cabin
Rows=1
Columns=2
Tile0=7
Tile1=8

[TILES]
Count=9

[TILE0]
Model=ttf01_grass
ImageMap2D=ttf01_g
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=
Right=
Bottom=
Left=

[TILE1]
Model=ttf01_road_end
ImageMap2D=ttf01_re
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=Road
Right=
Bottom=
Left=

[TILE2]
Model=ttf01_road_str
ImageMap2D=ttf01_rs
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=Road
Right=
Bottom=Road
Left=

[TILE3]
Model=ttf01_road_cor
ImageMap2D=ttf01_rc
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=Road
Right=Road
Bottom=
Left=

[TILE4]
Model=ttf01_road_t
ImageMap2D=ttf01_rt
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=Road
Right=Road
Bottom=Road
Left=

[TILE5]
Model=ttf01_road_x
ImageMap2D=ttf01_rx
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=Road
Right=Road
Bottom=Road
Left=Road

[TILE6]
Model=ttf01_trees
ImageMap2D=ttf01_t
TopLeft=Trees
TopRight=Trees
BottomRight=Trees
BottomLeft=Trees
Top=
Right=
Bottom=
Left=

[TILE7]
Model=ttf01_cabin_l
ImageMap2D=ttf01_cl
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=
Right=
Bottom=
Left=

[TILE8]
Model=ttf01_cabin_r
ImageMap2D=ttf01_cr
TopLeft=Grass
TopRight=Grass
BottomRight=Grass
BottomLeft=Grass
Top=
Right=
Bottom=
Left=
"""


def _catalog():
    parser = configparser.ConfigParser()
    parser.read_string(SAMPLE_SET)
    return build_tileset_catalog(parser, resref='ttf01')


def _empty_area(width=3, height=3):
    return AreaMapModel(
        name='Forest Clearing',
        width=width,
        height=height,
        tileset='ttf01',
        tiles=[TileCell(tile_id=0, orientation=0, height=0) for _ in range(width * height)],
    )


def _apply_edits(area, edits):
    tiles = list(area.tiles)
    for e in edits:
        tiles[e.tile_index] = TileCell(
            tile_id=e.tile_id, orientation=e.orientation, height=e.height,
        )
    area.tiles = tiles


def test_tileset_catalog_parses_brushes_and_previews():
    cat = _catalog()
    assert cat.resref == 'ttf01'
    assert cat.display_name == 'Forest'
    assert [t.name for t in cat.terrains] == ['Grass', 'Trees']
    assert [c.name for c in cat.crossers] == ['Road']
    assert len(cat.groups) == 1
    assert cat.groups[0].name == 'Cabin'
    assert cat.groups[0].tile_ids == (7, 8)
    assert cat.tiles[7].in_group is True
    assert cat.tiles[0].in_group is False
    assert cat.crossers[0].preview_tile_id == 2  # straight road preferred


def test_autotile_crosser_forms_straight_corner_t_and_crossroads():
    cat = _catalog()
    area = _empty_area(3, 3)

    # 1. Place road at center (1, 1) -> default straight road (tile 2)
    edits = paint_crosser(area, cat, 1, 1, 'Road')
    assert len(edits) == 1
    assert edits[0].tile_id == 2
    _apply_edits(area, edits)

    # 2. Place road to the right (2, 1) -> connects to (1, 1), turning (1, 1) into T-junction (tile 4)!
    edits = paint_crosser(area, cat, 2, 1, 'Road')
    _apply_edits(area, edits)
    center_cell = area.tiles[1 * 3 + 1]
    right_cell = area.tiles[1 * 3 + 2]
    assert center_cell.tile_id == 4  # T-junction (Top, Right, Bottom)
    assert right_cell.tile_id == 1   # End piece pointing Left

    # 3. Place road to the left (0, 1) -> center (1, 1) becomes 4-way crossroads (tile 5)!
    edits = paint_crosser(area, cat, 0, 1, 'Road')
    _apply_edits(area, edits)
    assert area.tiles[1 * 3 + 1].tile_id == 5


def test_autotile_terrain_group_and_raw():
    cat = _catalog()
    area = _empty_area(3, 3)

    edits = paint_terrain(area, cat, 1, 1, 'Trees', tile_height=1)
    assert any(e.tile_index == 4 and e.tile_id == 6 and e.height == 1 for e in edits)

    gedits = paint_group(area, cat, 0, 0, cat.groups[0], orientation=0)
    assert [(e.tile_index, e.tile_id) for e in gedits] == [(0, 7), (1, 8)]

    redits = paint_raw_tile(area, 2, 2, 5, orientation=2, tile_height=2)
    assert len(redits) == 1
    assert redits[0].tile_id == 5 and redits[0].orientation == 2 and redits[0].height == 2


def test_object_palette_and_blueprint_to_git_struct():
    # Build synthetic ITP GFF
    itp = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    itp.rootStructure = root
    leaf = GFFStruct(2)
    leaf.add('NAME', 'Goblin Warrior', 'CExoString')
    leaf.add('RESREF', 'nw_goblin', 'ResRef')
    folder = GFFStruct(1)
    folder.add('NAME', 'Monsters', 'CExoString')
    folder.add('LIST', [leaf], 'List')
    root.add('MAIN', [folder], 'List')

    nodes = parse_itp_palette(itp, 'creature')
    assert len(nodes) == 1
    assert nodes[0].name == 'Monsters'
    assert nodes[0].children[0].resref == 'nw_goblin'

    # STRREF-only category/leaf names must resolve through StrRefResolver.lookup
    from neveredit.modernui.strrefs import StrRefResolver
    fake_tlk = SimpleNamespace(getString=lambda sid: {100: 'Undead', 101: 'Ghoul'}.get(sid))
    resolver = StrRefResolver(main_tlk=fake_tlk)
    itp_sr = GFFFile()
    root_sr = GFFStruct(0xFFFFFFFF)
    itp_sr.rootStructure = root_sr
    leaf_sr = GFFStruct(2)
    leaf_sr.add('STRREF', 101, 'DWORD')
    leaf_sr.add('RESREF', 'nw_ghoul', 'ResRef')
    folder_sr = GFFStruct(1)
    folder_sr.add('STRREF', 100, 'DWORD')
    folder_sr.add('LIST', [leaf_sr], 'List')
    root_sr.add('MAIN', [folder_sr], 'List')
    sr_nodes = parse_itp_palette(itp_sr, 'creature', resolver=resolver)
    assert sr_nodes[0].name == 'Undead'
    assert sr_nodes[0].children[0].name == 'Ghoul'

    fake_resources = SimpleNamespace(
        entries=[
            SimpleNamespace(resref='custom_boss', ext='UTC', source='module'),
        ],
        get_parsed_resource=lambda resref, ext: itp if ext == 'ITP' else None,
    )
    tree = build_object_palette(fake_resources, 'creature')
    assert tree[0].name.startswith('Custom')
    assert tree[1].name == 'Monsters'

    filtered = filter_palette_nodes(tree, 'goblin')
    assert len(filtered) == 1
    assert filtered[0].children[0].resref == 'nw_goblin'

    # Blueprint -> GIT instance (Creature vs Placeable)
    bp = GFFFile()
    bp_root = GFFStruct(0xFFFFFFFF)
    bp.rootStructure = bp_root
    bp_root.add('Tag', 'GOBLIN', 'CExoString')
    bp_root.add('Comment', 'remove me', 'CExoString')
    bp_root.add('PaletteID', 1, 'BYTE')

    creature_inst = blueprint_to_git_struct(
        bp, 'creature', 12.5, 14.0, 2.0, bearing_deg=90.0, template_resref='nw_goblin',
    )
    assert creature_inst.type == 4
    assert 'Comment' not in creature_inst.entries
    assert 'PaletteID' not in creature_inst.entries
    assert creature_inst.entries['XPosition'][0] == pytest.approx(12.5)
    assert creature_inst.entries['YOrientation'][0] == pytest.approx(1.0, abs=1e-5)

    plc_inst = blueprint_to_git_struct(
        bp, 'placeable', 3.0, 4.0, 0.5, bearing_deg=180.0, template_resref='plc_chest',
    )
    assert plc_inst.type == 9
    assert plc_inst.entries['X'][0] == pytest.approx(3.0)
    assert plc_inst.entries['Bearing'][0] == pytest.approx(math.pi, abs=1e-5)


def test_batch_tile_and_add_object_commands_undo_redo():
    are = GFFFile()
    are.type = 'ARE '
    are.version = 'V3.2'
    are_root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = are_root
    tiles = []
    for i in range(4):
        t = GFFStruct(1)
        t.add('Tile_ID', 0, 'INT')
        t.add('Tile_Orientation', 0, 'INT')
        t.add('Tile_Height', 0, 'INT')
        tiles.append(t)
    are_root.add('Tile_List', tiles, 'List')

    git = GFFFile()
    git.type = 'GIT '
    git.version = 'V3.2'
    git.rootStructure = GFFStruct(0xFFFFFFFF)

    are_buf = io.BytesIO()
    are.toFile(are_buf, 0)
    git_buf = io.BytesIO()
    git.toFile(git_buf, 0)

    ws = EditWorkspace()
    are_entry = SimpleNamespace(key=('a', 'ARE'), name='a.are', resref='a', ext='ARE', source='module', kind=kind_for_extension('ARE'))
    git_entry = SimpleNamespace(key=('a', 'GIT'), name='a.git', resref='a', ext='GIT', source='module', kind=kind_for_extension('GIT'))
    are_doc = ws.open_document(are_entry, are_buf.getvalue())
    git_doc = ws.open_document(git_entry, git_buf.getvalue())

    batch = BatchEditAreaTilesCommand(are_doc.model, [(0, 2, 1, 0), (1, 4, 2, 1)])
    ws.execute_command(are_entry.key, batch)
    assert are_doc.model.getRoot().entries['Tile_List'][0][0].entries['Tile_ID'][0] == 2
    assert are_doc.model.getRoot().entries['Tile_List'][0][1].entries['Tile_ID'][0] == 4
    ws.undo(are_entry.key)
    assert are_doc.model.getRoot().entries['Tile_List'][0][0].entries['Tile_ID'][0] == 0
    assert are_doc.model.getRoot().entries['Tile_List'][0][1].entries['Tile_ID'][0] == 0

    inst = blueprint_to_git_struct(None, 'waypoint', 5.0, 6.0, 0.0, template_resref='nw_wp')
    ws.execute_command(git_entry.key, AddAreaObjectCommand(git_doc.model, 'WaypointList', inst))
    assert len(git_doc.model.getRoot().entries['WaypointList'][0]) == 1
    ws.undo(git_entry.key)
    assert 'WaypointList' not in git_doc.model.getRoot().entries


def test_screen_to_world_on_plane_hits_camera_target():
    scene = build_area_scene_model(_empty_area(4, 4))
    cam = SceneCamera.for_model(scene)
    pt = screen_to_world_on_plane(cam, 200, 150, 400, 300, plane_z=0.0)
    assert pt is not None
    assert pt[0] == pytest.approx(cam.target_x, abs=1e-3)
    assert pt[1] == pytest.approx(cam.target_y, abs=1e-3)
    assert pt[2] == pytest.approx(0.0)


def test_remaining_categories_trigger_encounter_sound_store_roundtrip():
    from neveredit.modernui.area_map_model import build_area_map_model

    pts = [(10.0, 10.0, 0.0), (14.0, 10.0, 0.0), (14.0, 14.0, 0.0), (10.0, 14.0, 0.0)]
    trig = blueprint_to_git_struct(
        None, 'trigger', 0.0, 0.0, 0.0, template_resref='trg_trap', polygon_points=pts,
    )
    assert trig.type == 1
    assert len(trig.entries['Geometry'][0]) == 4
    assert trig.entries['Geometry'][0][1].entries['PointX'][0] == pytest.approx(4.0)

    enc = blueprint_to_git_struct(
        None, 'encounter', 0.0, 0.0, 0.0, template_resref='enc_goblins', polygon_points=pts,
    )
    assert enc.type == 7
    assert enc.entries['SpawnPointList'][0] == []
    assert enc.entries['Geometry'][0][2].entries['Y'][0] == pytest.approx(4.0)

    snd = blueprint_to_git_struct(None, 'sound', 5.0, 7.0, 1.0, template_resref='snd_wind')
    assert snd.type == 6

    store = blueprint_to_git_struct(None, 'store', 8.0, 9.0, 0.0, template_resref='sto_shop')
    assert store.type == 11

    are = GFFFile()
    are_root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = are_root
    are_root.add('Width', 2, 'INT')
    are_root.add('Height', 2, 'INT')
    are_root.add('Tile_List', [], 'List')

    git = GFFFile()
    git_root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = git_root
    git_root.add('TriggerList', [trig], 'List')
    git_root.add('Encounter List', [enc], 'List')
    git_root.add('SoundList', [snd], 'List')
    git_root.add('StoreList', [store], 'List')

    model = build_area_map_model(are, git)
    kinds = {obj.kind: obj for obj in model.objects}
    assert set(kinds.keys()) == {'trigger', 'encounter', 'sound', 'store'}
    assert len(kinds['trigger'].footprint) == 4
    assert kinds['trigger'].footprint[1] == pytest.approx((14.0, 10.0, 0.0))
    assert len(kinds['encounter'].footprint) == 4
    assert kinds['sound'].x == pytest.approx(5.0)
    assert kinds['store'].x == pytest.approx(8.0)


def test_autotile_terrain_randomizes_target_but_preserves_compatible_neighbors():
    import random

    cat = _catalog()
    # Add a second flat Grass variation (tile 9) so Grass has multiple candidates.
    from neveredit.modernui.tileset_model import TileDefinition
    cat.tiles[9] = TileDefinition(
        tile_id=9,
        model='ttr01_grass_var2',
        image_resref=None,
        corners=('Grass', 'Grass', 'Grass', 'Grass'),
        corner_heights=(0, 0, 0, 0),
        sides=('', '', '', ''),
        in_group=False,
    )
    cat.build_indices()

    area = _empty_area(3, 3)
    # Set neighbor (0, 0) to Grass variant 9, orientation 2
    _apply_edits(area, paint_raw_tile(area, 0, 0, 9, orientation=2))

    rng = random.Random(42)
    edits = paint_terrain(area, cat, 1, 1, 'Grass', rng=rng)
    _apply_edits(area, edits)

    # Neighbor (0, 0) was already valid Grass -> must NOT be re-randomized
    assert area.tiles[0].tile_id == 9
    assert area.tiles[0].orientation == 2

    # Re-clicking (1, 1) with rng picks a different (tile_id, orientation)
    before = (area.tiles[4].tile_id, area.tiles[4].orientation)
    edits2 = paint_terrain(area, cat, 1, 1, 'Grass', rng=rng)
    _apply_edits(area, edits2)
    after = (area.tiles[4].tile_id, area.tiles[4].orientation)
    assert after != before
    assert after[0] in (0, 9)


def test_cursor_mode_enum_and_mapping():
    import wx
    from neveredit.modernui.viewer_3d import (
        CURSOR_MODE_STOCK_MAP,
        CursorMode,
        cursor_mode_for_tool,
    )

    assert cursor_mode_for_tool('select') is CursorMode.SELECT
    assert cursor_mode_for_tool('paint_object') is CursorMode.PLACE_OBJECT
    assert cursor_mode_for_tool('marquee') is CursorMode.BOX_SELECT
    assert cursor_mode_for_tool('select', drag_kind='pan') is CursorMode.PAN
    assert cursor_mode_for_tool('select', drag_kind='rmb_pan') is CursorMode.PAN
    assert cursor_mode_for_tool('select', drag_kind='orbit') is CursorMode.ORBIT
    assert cursor_mode_for_tool('draw_polygon') is CursorMode.DRAW_POLYGON
    assert cursor_mode_for_tool('paint_tile') is CursorMode.PAINT_TILE
    assert cursor_mode_for_tool('eyedropper') is CursorMode.EYEDROPPER
    assert cursor_mode_for_tool('unknown') is CursorMode.SELECT
    assert CURSOR_MODE_STOCK_MAP[CursorMode.PAN] == wx.CURSOR_HAND
    assert CURSOR_MODE_STOCK_MAP[CursorMode.ORBIT] == wx.CURSOR_SIZING
    assert CURSOR_MODE_STOCK_MAP[CursorMode.BOX_SELECT] == wx.CURSOR_CROSS
    assert CURSOR_MODE_STOCK_MAP[CursorMode.PLACE_OBJECT] == getattr(wx, 'CURSOR_COPY_ARROW', wx.CURSOR_ARROW)
