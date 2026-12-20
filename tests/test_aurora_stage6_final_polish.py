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
