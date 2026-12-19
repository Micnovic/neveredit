"""Tests for Area Wizard (ARE+GIT+GIC creation) and ResizeAreaCommand."""

import io

from neveredit.edit import (
    ResizeAreaCommand,
    add_area_to_module,
    create_area_gffs,
    create_new_module_file,
)
from neveredit.file.GFFFile import GFFFile
from neveredit.modernui.resource_model import ResourceLibrary


def test_create_area_gffs_roundtrip():
    are, git, gic = create_area_gffs(
        'town_sq', name='Town Square', tileset='tcn01', width=3, height=2,
        interior=False, underground=False, natural=True,
    )
    for gff in (are, git, gic):
        buf = io.BytesIO()
        gff.toFile(buf, 0)
        buf.seek(0)
        parsed = GFFFile()
        parsed.fromFile(buf, 0)
        assert parsed.getRoot() is not None

    are_root = are.getRoot()
    assert are_root['Width'] == 3
    assert are_root['Height'] == 2
    assert len(are_root['Tile_List']) == 6
    assert are_root['Tileset'] == 'tcn01'
    assert are_root['Flags'] == 4


def test_add_area_to_module_and_resize_undo(tmp_path):
    mod_path = tmp_path / 'areas.mod'
    create_new_module_file(mod_path, name='Areas Test')

    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    are_e, git_e, gic_e = add_area_to_module(lib, 'forest_01', name='Dark Forest', width=2, height=2)
    assert are_e is not None and git_e is not None and gic_e is not None

    # Verify registered in module.ifo Mod_Area_list
    ifo_e = lib.find_entry('module', 'IFO')
    ifo_doc = lib.workspace.get_document(ifo_e.key)
    area_names = [s['Area_Name'] for s in ifo_doc.model.getRoot()['Mod_Area_list']]
    assert 'forest_01' in area_names

    # Open ARE and mark tile (1, 1) with Tile_ID=7, then resize 2x2 -> 3x3 -> undo
    are_doc = lib.workspace.open_document(are_e, lib.read_bytes(are_e))
    are_root = are_doc.model.getRoot()
    are_root['Tile_List'][3].entries['Tile_ID'] = (7, are_root['Tile_List'][3].entries['Tile_ID'][1])

    cmd = ResizeAreaCommand(are_doc.model, 3, 3)
    lib.workspace.execute_command(are_e.key, cmd)
    assert are_root['Width'] == 3
    assert are_root['Height'] == 3
    assert len(are_root['Tile_List']) == 9
    # Old (1, 1) is now at index 1*3 + 1 = 4
    assert are_root['Tile_List'][4]['Tile_ID'] == 7

    lib.workspace.undo(are_e.key)
    assert are_root['Width'] == 2
    assert are_root['Height'] == 2
    assert len(are_root['Tile_List']) == 4
    assert are_root['Tile_List'][3]['Tile_ID'] == 7
    lib.close()


def test_create_area_gffs_randomizes_from_tile_candidates():
    import random

    candidates = [(0, 0), (0, 1), (5, 2), (5, 3)]
    are, _git, _gic = create_area_gffs(
        'rand_area', width=4, height=4,
        tile_candidates=candidates, rng=random.Random(123),
    )
    tiles = [
        (t['Tile_ID'], t['Tile_Orientation'])
        for t in are.getRoot()['Tile_List']
    ]
    assert len(tiles) == 16
    assert all(pair in candidates for pair in tiles)
    assert len(set(tiles)) > 1
