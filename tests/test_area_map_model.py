"""Tests for the wx-free 2D area map model."""

import math

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import (
    build_area_map_model,
    object_detail,
    tile_detail,
)
from neveredit.modernui.object_models import CreatureModel, CreaturePart
from neveredit.modernui.strrefs import StrRefResolver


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


def instance(
        x, y, tag, template, position_fields=True,
        loc_strings=None, **extra):
    struct = GFFStruct()
    prefix = 'Position' if position_fields else ''
    struct.add('X' + prefix, x, 'FLOAT')
    struct.add('Y' + prefix, y, 'FLOAT')
    struct.add('Z' + prefix, 1.5, 'FLOAT')
    struct.add('Tag', tag, 'CExoString')
    struct.add('TemplateResRef', template, 'ResRef')
    for label, value in extra.items():
        struct.add(label, value, 'CExoString')
    for label, value in (loc_strings or {}).items():
        struct.add(label, value, 'CExoLocString')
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
        'Goblin Warrior', 3, 1,
    )
    assert creature.tag == 'NW_GOBLIN'
    assert (door.tile_x, door.tile_y) == (3, 0)
    assert (placeable.tile_x, placeable.tile_y) == (1, 1)
    assert creature.z == 1.5


def test_tileset_images_are_resolved_by_tile_id():
    tileset = {'TILE5': {'Imagemap2D': 'TTR01_5', 'model': 'TTR01_5'}}
    gff = make_are(1, 1, [tile(5)])

    model = build_area_map_model(gff, tileset=tileset)

    assert model.tiles[0].image_resref == 'ttr01_5'
    assert model.tiles[0].model_resref == 'ttr01_5'
    assert model.tiles[0].has_image


def test_detail_helpers_format_tiles_and_objects():
    tileset = {'TILE5': {'Imagemap2D': 'TTR01_5', 'model': 'TTR01_5'}}
    are = make_are(1, 1, [tile(5, 1, 2)])
    git = make_git(**{
        'Creature List': [instance(
            35.0, 14.5, 'NW_GOBLIN', 'nw_goblin',
            FirstName='Goblin', LastName='Warrior',
        )],
    })

    model = build_area_map_model(are, git, tileset)

    tile_text = tile_detail(model, 0, 0)
    assert 'Tile (0, 0)' in tile_text
    assert 'Tile ID: 5' in tile_text
    assert 'Orientation: 1' in tile_text
    assert 'Height: 2' in tile_text
    assert 'Image: ttr01_5' in tile_text
    assert 'Model: ttr01_5' in tile_text

    object_text = object_detail(model.objects[0])
    assert 'Creature: Goblin Warrior' in object_text
    assert 'Tag: NW_GOBLIN' in object_text
    assert 'Template: nw_goblin' in object_text
    assert 'Position: (35.00, 14.50, 1.50)' in object_text
    assert 'Tile: (0, 0)' in object_text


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


class StubTlk:
    def getString(self, strref):
        return 'Strref Name' if strref == 7 else None


def test_object_labels_use_localized_names_before_tags():
    are = make_are(1, 1, [tile(1)])
    git = make_git(**{
        'Creature List': [instance(
            5.0, 5.0, 'NW_GOBLIN', 'nw_goblin',
            loc_strings={
                'FirstName': (12525, [(0, 'Mysterious')]),
                'LastName': (-1, []),
            },
        )],
        'Door List': [instance(
            10.0, 10.0, 'DOOR_TAG', 'nw_door', position_fields=False,
            loc_strings={'LocName': (8, [(0, 'Sealed Door')])},
        )],
    })

    model = build_area_map_model(are, git)

    assert model.objects[0].label == 'Mysterious'
    assert model.objects[0].tag == 'NW_GOBLIN'
    assert model.objects[1].label == 'Sealed Door'


def test_object_labels_resolve_strrefs_through_resolver():
    are = make_are(1, 1, [tile(1)])
    git = make_git(**{
        'Creature List': [instance(
            5.0, 5.0, 'NW_GOBLIN', 'nw_goblin',
            loc_strings={'FirstName': (7, []), 'LastName': (-1, [])},
        )],
    })
    resolver = StrRefResolver(main_tlk=StubTlk())

    model = build_area_map_model(are, git, resolver=resolver)

    assert model.objects[0].label == 'Strref Name'


def test_object_bearings_become_degrees_and_models_are_resolved():
    are = make_are(2, 1, [tile(1), tile(2)])

    door = GFFStruct()
    for label, value, type_name in (
            ('XPosition', 15.0, 'FLOAT'), ('YPosition', 5.0, 'FLOAT'),
            ('ZPosition', 0.0, 'FLOAT'), ('Tag', 'DOOR', 'CExoString'),
            ('TemplateResRef', 'nw_door', 'ResRef'),
            ('Bearing', math.pi / 2, 'FLOAT')):
        door.add(label, value, type_name)

    creature = GFFStruct()
    for label, value, type_name in (
            ('XPosition', 5.0, 'FLOAT'), ('YPosition', 5.0, 'FLOAT'),
            ('ZPosition', 0.0, 'FLOAT'), ('Tag', 'NPC', 'CExoString'),
            ('TemplateResRef', 'nw_goblin', 'ResRef'),
            ('XOrientation', 0.0, 'FLOAT'), ('YOrientation', 1.0, 'FLOAT')):
        creature.add(label, value, type_name)

    class StubObjectModels:
        def resolve_models(self, kind, struct, template):
            model = {
                'door': 't_door01', 'creature': 'nw_goblin',
            }.get(kind)
            return (model,) if model else ()

    model = build_area_map_model(
        are, make_git(**{
            'Door List': [door], 'Creature List': [creature],
        }), object_models=StubObjectModels(),
    )

    assert [obj.bearing for obj in model.objects] == [90.0, 90.0]
    assert [obj.model_resref for obj in model.objects] == [
        'nw_goblin', 't_door01',
    ]
    assert [obj.model_resrefs for obj in model.objects] == [
        ('nw_goblin',), ('t_door01',),
    ]


def test_creature_resolution_is_kept_on_the_map_object():
    creature = CreatureModel(
        base_resref='pfh0',
        parts=(CreaturePart('pfh0_chest001', 'torso_g'),),
        palette=(1, 3, 0, 0, 0, 0, 0, 0, 0, 0),
    )

    class StubObjectModels:
        def resolve_models(self, kind, struct, template):
            return ()

        def resolve_creature(self, struct, template):
            return creature if template == 'nw_human' else None

    are = make_are(2, 2, [tile(i) for i in range(4)])
    git = make_git(**{'Creature List': [
        instance(5.0, 5.0, 'NPC', 'nw_human'),
        instance(5.0, 5.0, 'GOBLIN', 'nw_goblin'),
    ]})

    model = build_area_map_model(are, git, object_models=StubObjectModels())

    assert model.objects[0].creature is creature
    assert model.objects[1].creature is None


def geometry_points(points, prefix='Point'):
    structs = []
    for x, y, z in points:
        point = GFFStruct()
        for axis, value in zip('XYZ', (x, y, z)):
            point.add(prefix + axis, value, 'FLOAT')
        structs.append(point)
    return structs


def test_trigger_geometry_is_stored_as_world_space_footprint():
    are = make_are(4, 4, [tile(i) for i in range(16)])
    trigger = instance(10.0, 20.0, 'TRIG', 'trig')
    trigger.add('Geometry', geometry_points([
        (0.0, 0.0, 0.0), (4.0, 0.0, 0.0),
        (4.0, 4.0, 0.0), (0.0, 4.0, 0.0),
    ]), 'List')
    git = make_git(**{'TriggerList': [trigger]})

    model = build_area_map_model(are, git)

    assert model.objects[0].kind == 'trigger'
    assert model.objects[0].footprint == (
        (10.0, 20.0, 1.5), (14.0, 20.0, 1.5),
        (14.0, 24.0, 1.5), (10.0, 24.0, 1.5),
    )


def test_encounter_geometry_uses_plain_axis_fields():
    are = make_are(4, 4, [tile(i) for i in range(16)])
    encounter = instance(5.0, 6.0, 'ENC', 'enc')
    encounter.add('Geometry', geometry_points([
        (0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 2.0, 0.0),
    ], prefix=''), 'List')
    git = make_git(**{'Encounter List': [encounter]})

    model = build_area_map_model(are, git)

    assert model.objects[0].footprint == (
        (5.0, 6.0, 1.5), (7.0, 6.0, 1.5), (7.0, 8.0, 1.5),
    )


def test_objects_without_geometry_keep_an_empty_footprint():
    are = make_are(4, 4, [tile(i) for i in range(16)])
    trigger = instance(10.0, 20.0, 'TRIG', 'trig')
    git = make_git(**{'TriggerList': [trigger]})

    model = build_area_map_model(are, git)

    assert model.objects[0].footprint == ()
