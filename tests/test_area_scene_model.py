"""Headless tests for the wx-free 3D area scene model."""

import math
from dataclasses import replace

from neveredit.modernui.area_map_model import AreaMapModel, MapObject, TileCell
from neveredit.modernui.area_scene_model import (
    MAX_PITCH,
    MIN_PITCH,
    SceneCamera,
    build_area_scene_model,
    object_colour,
    tile_colour,
    triangulate_footprint,
    uv_corners,
)
from neveredit.modernui.object_models import CreatureModel, CreaturePart


def _model():
    return AreaMapModel(
        name='demo',
        resref='demo',
        width=2,
        height=2,
        tileset='ttr01',
        tiles=[
            TileCell(5, 1, 2, image_resref='ttr01_5', model_resref='ttr01_5'),
            TileCell(6),
            TileCell(7),
            TileCell(-1),
        ],
        objects=[
            MapObject(
                kind='creature',
                label='Goblin',
                tag='NW_GOBLIN',
                template='nw_goblin',
                x=15.0,
                y=5.0,
                z=1.5,
                bearing=90.0,
                tile_x=1,
                tile_y=0,
            ),
        ],
    )


def test_scene_tiles_keep_height_orientation_and_textures():
    scene = build_area_scene_model(_model())

    assert (scene.name, scene.resref, scene.tileset) == ('demo', 'demo', 'ttr01')
    assert (scene.width, scene.height) == (2, 2)
    assert scene.bounds == (0.0, 0.0, 20.0, 20.0)
    assert len(scene.tiles) == 4

    tile = scene.tiles[0]
    assert (tile.x, tile.y, tile.tile_id) == (0, 0, 5)
    assert tile.orientation == 1
    assert tile.z == 10.0
    assert tile.image_resref == 'ttr01_5'
    assert tile.model_resref == 'ttr01_5'
    assert tile.centre == (5.0, 5.0, 10.0)
    assert tile.corners == ((0.0, 0.0, 10.0), (10.0, 0.0, 10.0),
                            (10.0, 10.0, 10.0), (0.0, 10.0, 10.0))
    assert tile.textured_corners[0][1] == uv_corners(1)[0]
    assert len(tile.wall_quads) == 4
    assert tile.wall_quads[0][0][2] == 0.0
    assert tile.colour == tile_colour(5)

    assert len(scene.models) == 1
    instance = scene.models[0]
    assert instance.resref == 'ttr01_5'
    assert instance.position == (5.0, 5.0, 10.0)
    assert instance.bearing == 90.0


def test_scene_objects_keep_world_positions_and_kind_colours():
    scene = build_area_scene_model(_model())

    assert len(scene.objects) == 1
    obj = scene.objects[0]
    assert obj.position == (15.0, 5.0, 1.5)
    assert (obj.kind, obj.label, obj.tag) == (
        'creature', 'Goblin', 'NW_GOBLIN',
    )
    assert obj.bearing == 90.0
    assert obj.colour == object_colour('creature')


def test_object_models_become_instances_at_the_object_transform():
    area = _model()
    area.objects = [replace(
        area.objects[0], model_resrefs=('nw_goblin', 'nw_goblin_head'),
    )]

    scene = build_area_scene_model(area)

    assert len(scene.models) == 3
    assert scene.objects[0].model_resref == 'nw_goblin'
    for instance in scene.models[1:]:
        assert instance.object_index == 0
        assert instance.position == (15.0, 5.0, 1.5)
        assert instance.bearing == 90.0
    assert [instance.resref for instance in scene.models[1:]] == [
        'nw_goblin', 'nw_goblin_head',
    ]


def test_creature_parts_become_attached_instances():
    creature = CreatureModel(
        base_resref='pfh0',
        parts=(
            CreaturePart('pfh0_chest001', 'torso_g'),
            CreaturePart('pfh0_head001', 'head_g'),
        ),
        palette=(1, 3, 0, 0, 0, 0, 0, 0, 0, 0),
    )
    area = _model()
    area.objects = [replace(area.objects[0], creature=creature)]

    scene = build_area_scene_model(area)

    assert scene.objects[0].creature is creature
    creature_models = scene.models[1:]
    assert [instance.resref for instance in creature_models] == [
        'pfh0', 'pfh0_chest001', 'pfh0_head001',
    ]
    base, chest, head = creature_models
    assert base.object_index == 0
    assert base.base_resref is None
    assert base.attach_node is None
    assert base.palette == creature.palette
    assert (chest.base_resref, chest.attach_node) == ('pfh0', 'torso_g')
    assert (head.base_resref, head.attach_node) == ('pfh0', 'head_g')
    for instance in creature_models:
        assert instance.object_index == 0
        assert instance.position == (15.0, 5.0, 1.5)
        assert instance.bearing == 90.0
        assert instance.palette == creature.palette


def test_tile_lookup_uses_world_coordinates():
    scene = build_area_scene_model(_model())

    assert scene.tile_at(15.0, 5.0) is scene.tiles[1]
    assert scene.tile_at(5.0, 15.0) is scene.tiles[2]
    assert scene.tile_at(-1.0, 0.0) is None
    assert scene.tile_at(20.0, 0.0) is None


def test_uv_corners_rotate_with_tile_orientation():
    assert uv_corners(0) == ((0.0, 0.0), (1.0, 0.0),
                             (1.0, 1.0), (0.0, 1.0))
    assert uv_corners(1) == ((0.0, 1.0), (0.0, 0.0),
                             (1.0, 0.0), (1.0, 1.0))
    assert uv_corners(4) == uv_corners(0)


def test_camera_fit_zoom_and_reset_are_clamped():
    camera = SceneCamera.for_model(build_area_scene_model(_model()))

    assert (camera.target_x, camera.target_y, camera.target_z) == (
        10.0, 10.0, 0.0,
    )
    assert camera.min_distance < camera.fit_distance < camera.max_distance
    assert camera.distance == camera.fit_distance

    camera.zoom(0.0001)
    assert camera.distance == camera.min_distance
    camera.zoom(100000.0)
    assert camera.distance == camera.max_distance

    camera.fit()
    assert camera.distance == camera.fit_distance
    assert (camera.target_x, camera.target_y) == (10.0, 10.0)


def test_camera_orbit_clamps_elevation():
    camera = SceneCamera.for_model(build_area_scene_model(_model()))

    camera.orbit(30.0, 1000.0)
    assert camera.yaw == 345.0
    assert camera.pitch == MAX_PITCH

    camera.orbit(0.0, -1000.0)
    assert camera.pitch == MIN_PITCH


def test_camera_pan_stays_inside_map_bounds():
    camera = SceneCamera.for_model(build_area_scene_model(_model()))

    camera.pan(10000.0, 0.0)
    assert 0.0 <= camera.target_x <= 20.0
    assert 0.0 <= camera.target_y <= 20.0

    camera.pan(-10000.0, 0.0)
    assert 0.0 <= camera.target_x <= 20.0


def test_camera_eye_is_above_target_at_fit_distance():
    camera = SceneCamera.for_model(build_area_scene_model(_model()))
    eye = camera.eye()

    assert eye[2] > camera.target_z
    assert math.isclose(
        math.dist(eye, (camera.target_x, camera.target_y, camera.target_z)),
        camera.distance,
        rel_tol=1e-9,
    )
    assert camera.up() == (0.0, 0.0, 1.0)


def test_empty_input_produces_empty_scene_and_camera():
    scene = build_area_scene_model(None)
    camera = SceneCamera.for_model(scene)

    assert scene.is_empty
    assert scene.tiles == []
    assert scene.objects == []
    assert camera.min_distance < camera.distance < camera.max_distance


def test_trigger_footprint_becomes_an_extruded_volume():
    area = _model()
    area.objects = [replace(
        area.objects[0],
        kind='trigger',
        footprint=((10.0, 10.0, 0.0), (20.0, 10.0, 0.0),
                   (20.0, 15.0, 0.0), (10.0, 15.0, 0.0)),
    )]

    scene = build_area_scene_model(area)
    obj = scene.objects[0]

    assert obj.footprint == (
        (10.0, 10.0, 0.0), (20.0, 10.0, 0.0),
        (20.0, 15.0, 0.0), (10.0, 15.0, 0.0),
    )
    assert obj.volume_bounds == (10.0, 10.0, 0.0, 20.0, 15.0, 2.5)


def test_volume_bounds_need_a_usable_polygon():
    area = _model()
    area.objects = [replace(
        area.objects[0],
        footprint=((10.0, 10.0, 0.0), (20.0, 10.0, 0.0)),
    )]

    assert build_area_scene_model(area).objects[0].volume_bounds is None
    assert build_area_scene_model(_model()).objects[0].volume_bounds is None


def test_volume_bounds_keep_raised_polygon_heights():
    area = _model()
    area.objects = [replace(
        area.objects[0],
        footprint=((0.0, 0.0, 5.0), (2.0, 0.0, 5.0), (2.0, 2.0, 6.0)),
    )]

    assert build_area_scene_model(area).objects[0].volume_bounds == (
        0.0, 0.0, 5.0, 2.0, 2.0, 7.5,
    )


def _triangle_area(points, triangle):
    (x0, y0), (x1, y1), (x2, y2) = (points[index][:2] for index in triangle)
    return abs((x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)) * 0.5


def test_trigger_footprints_triangulate_into_a_top_cap():
    points = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
              (10.0, 10.0, 0.0), (0.0, 10.0, 0.0))

    triangles = triangulate_footprint(points)

    assert len(triangles) == 2
    assert sum(_triangle_area(points, item) for item in triangles) == 100.0


def test_concave_footprints_triangulate_without_spilling_outside():
    points = ((0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 2.0, 0.0),
              (2.0, 2.0, 0.0), (2.0, 4.0, 0.0), (0.0, 4.0, 0.0))

    triangles = triangulate_footprint(points)

    assert len(triangles) == 4
    assert sum(_triangle_area(points, item) for item in triangles) == 12.0


def test_footprint_triangulation_accepts_clockwise_outlines():
    points = ((0.0, 0.0, 0.0), (0.0, 10.0, 0.0),
              (10.0, 10.0, 0.0), (10.0, 0.0, 0.0))

    triangles = triangulate_footprint(points)

    assert len(triangles) == 2
    assert sum(_triangle_area(points, item) for item in triangles) == 100.0


def test_degenerate_footprints_have_no_top_cap():
    assert triangulate_footprint(()) == ()
    assert triangulate_footprint(((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))) == ()
    assert triangulate_footprint((
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0),
    )) == ()
