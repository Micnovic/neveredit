"""Tests for the wx-free 2D area map model."""

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import build_area_map_model


def tile(tile_id, orientation=0, height=0):
    struct = GFFStruct()
    struct.add('Tile_ID', tile_id, 'INT')
    struct.add('Tile_Orientation', orientation, 'INT')
    struct.add('Tile_Height', height, 'INT')
    return struct


def make_are(width, height, tiles, tileset='ttr01'):
    gff = GFFFile()
    gff.type = 'ARE '
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    gff.add('Width', width, 'INT')
    gff.add('Height', height, 'INT')
    gff.add('Tileset', tileset, 'ResRef')
    gff.add('Tile_List', tiles, 'List')
    return gff


def make_git(**lists):
    gff = GFFFile()
    gff.type = 'GIT '
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    for label, structs in lists.items():
        gff.add(label, structs, 'List')
    return gff


def instance(x, y, tag, template, position_fields=True, **extra):
    struct = GFFStruct()
    prefix = 'Position' if position_fields else ''
    struct.add('X' + prefix, x, 'FLOAT')
    struct.add('Y' + prefix, y, 'FLOAT')
    struct.add('Z' + prefix, 1.5, 'FLOAT')
    struct.add('Tag', tag, 'CExoString')
    struct.add('TemplateResRef', template, 'ResRef')
    for label, value in extra.items():
        struct.add(label, value, 'CExoString')
    return struct


def test_tiles_are_indexed_row_major_and_padded():
    gff = make_are(2, 2, [tile(5, 1), tile(6), tile(7)])

    model = build_area_map_model(gff, name='demo')

    assert (model.width, model.height) == (2, 2)
    assert model.tileset == 'ttr01'
    assert [cell.tile_id for cell in model.tiles] == [5, 6, 7, -1]
    assert model.tiles[0].orientation == 1
    assert model.summary == '2x2 tiles, 0 objects'


def test_git_objects_normalize_both_position_field_names():
    are = make_are(4, 2, [tile(i) for i in range(8)])
    git = make_git(**{
        'Creature List': [instance(
            35.0, 14.5, 'NW_GOBLIN', 'nw_goblin',
            FirstName='Goblin', LastName='Warrior',
        )],
        'Door List': [instance(
            40.0, 0.0, 'EdgeDoor', 'nw_door', position_fields=False,
        )],
        'Placeable List': [instance(
            13.7, 22.8, 'Wagon', 'plc_wagon', position_fields=False,
        )],
    })

    model = build_area_map_model(are, git, name='demo')

    assert [obj.kind for obj in model.objects] == [
        'creature', 'door', 'placeable',
    ]
    creature, door, placeable = model.objects
    assert (creature.label, creature.tile_x, creature.tile_y) == (
        'NW_GOBLIN', 3, 1,
    )
    assert (door.tile_x, door.tile_y) == (3, 0)
    assert (placeable.tile_x, placeable.tile_y) == (1, 1)
    assert creature.z == 1.5


def test_tileset_images_are_resolved_by_tile_id():
    tileset = {'TILE5': {'Imagemap2D': 'TTR01_5'}}
    gff = make_are(1, 1, [tile(5)])

    model = build_area_map_model(gff, tileset=tileset)

    assert model.tiles[0].image_resref == 'ttr01_5'
    assert model.tiles[0].has_image


def test_missing_git_and_tileset_keep_the_grid_usable():
    model = build_area_map_model(
        make_are(2, 2, [tile(1), tile(2), tile(3), tile(4)]),
        resref='demo',
    )

    assert model.objects == []
    assert all(cell.image_resref is None for cell in model.tiles)
    assert model.resref == 'demo'
    assert not model.is_empty


def test_invalid_input_returns_empty_model():
    model = build_area_map_model(b'not a gff', name='raw')

    assert model.name == 'raw'
    assert model.is_empty
    assert model.tiles == []
    assert model.objects == []
