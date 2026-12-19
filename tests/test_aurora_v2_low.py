"""Headless tests for Aurora Toolset v2 low-priority / NWN:EE features."""

from neveredit.edit.area_commands import (
    EditVisualTransformCommand,
    build_visual_transform_struct,
    read_visual_transform,
)
from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_visual_transform_command_execute_and_undo():
    gff = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root
    inst = GFFStruct(0)
    inst.add('Tag', 'STATUE_01', 'CExoString')
    root.add('Placeable List', [inst], 'List')

    assert read_visual_transform(inst)['scale_x'] == 1.0
    vt = {
        'scale_x': 1.5, 'scale_y': 2.0, 'scale_z': 0.75,
        'rotate_x': 15.0, 'rotate_y': 30.0, 'rotate_z': 90.0,
        'translate_x': 0.1, 'translate_y': -0.2, 'translate_z': 0.5,
    }
    cmd = EditVisualTransformCommand(gff, 'Placeable List', 0, vt)
    cmd.execute()
    got = read_visual_transform(inst)
    assert abs(got['scale_x'] - 1.5) < 1e-5
    assert abs(got['scale_y'] - 2.0) < 1e-5
    assert abs(got['scale_z'] - 0.75) < 1e-5
    assert abs(got['rotate_x'] - 15.0) < 1e-5
    assert abs(got['rotate_y'] - 30.0) < 1e-5
    assert abs(got['rotate_z'] - 90.0) < 1e-5
    assert abs(got['translate_z'] - 0.5) < 1e-5

    cmd.undo()
    assert 'ObjectVisualTransform' not in inst.entries
    assert build_visual_transform_struct(vt).entries['ScaleY'][0] == 2.0
