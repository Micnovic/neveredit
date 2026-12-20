"""Headless tests for Aurora Toolset v3 1-to-1 parity features."""

from neveredit.edit.area_commands import build_visual_transform_struct
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import build_area_map_model
from neveredit.modernui.area_scene_model import build_area_scene_model


def test_area_map_and_scene_propagate_visual_transform():
    are = GFFFile()
    are_root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = are_root
    are_root.add('Width', 2, 'INT')
    are_root.add('Height', 2, 'INT')
    are_root.add('Tileset', 'ttr01', 'ResRef')
    are_root.add('Tile_List', [], 'List')

    git = GFFFile()
    git_root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = git_root
    plc = GFFStruct(0)
    plc.add('Tag', 'PILLAR_01', 'CExoString')
    plc.add('TemplateResRef', 'plc_pillar', 'ResRef')
    plc.add('X', 5.0, 'FLOAT')
    plc.add('Y', 6.0, 'FLOAT')
    plc.add('Z', 0.0, 'FLOAT')
    plc.add('Bearing', 0.0, 'FLOAT')
    plc.add('ObjectVisualTransform', build_visual_transform_struct({
        'scale_x': 1.2, 'scale_y': 1.5, 'scale_z': 2.0,
        'rotate_x': 10.0, 'rotate_y': 20.0, 'rotate_z': 30.0,
        'translate_x': 0.1, 'translate_y': 0.2, 'translate_z': 0.3,
    }), 'Struct')
    git_root.add('Placeable List', [plc], 'List')

    area = build_area_map_model(are, git)
    assert len(area.objects) == 1
    obj = area.objects[0]
    assert abs(obj.vt_scale[2] - 2.0) < 1e-5
    assert abs(obj.vt_rotate[1] - 20.0) < 1e-5
    assert abs(obj.vt_translate[2] - 0.3) < 1e-5

    scene = build_area_scene_model(area)
    assert scene is not None
