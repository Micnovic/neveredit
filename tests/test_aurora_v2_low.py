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


def test_inventory_grid_model_packing_and_move():
    from neveredit.modernui.inventory_grid import InventoryGridModel

    grid = InventoryGridModel(cols=10, rows=6, pages=6)
    i0 = grid.add_item('nw_wswls001', w=1, h=3)
    i1 = grid.add_item('nw_aarcl001', w=2, h=3)
    assert i0 == 0 and i1 == 1
    assert (grid.items[0].x, grid.items[0].y) == (0, 0)
    assert (grid.items[1].x, grid.items[1].y) == (1, 0)
    # Cannot overlap item 0
    assert grid.move_item(1, 0, 0, 0) is False
    # Can move to free area
    assert grid.move_item(1, 0, 5, 2) is True
    assert grid.item_at(0, 5, 2) == 1
    assert grid.item_at(0, 6, 4) == 1


def test_dwk_pwk_object_walkmeshes_and_line_of_sight():
    from types import SimpleNamespace
    from neveredit.file.WalkmeshFile import build_object_walkmeshes, check_line_of_sight

    dwk_text = (
        'verts 3\n'
        '0.0 -1.0 0.0\n'
        '0.0 1.0 0.0\n'
        '0.5 0.0 0.0\n'
        'faces 1\n'
        '0 1 2 7\n'  # material 7 = NonWalk (blocking)
    )
    fake_res = SimpleNamespace(
        find_entry=lambda r, e: SimpleNamespace(resref=r, ext=e) if (r, e) == ('door01', 'DWK') else None,
        read_bytes=lambda ent: dwk_text.encode('latin1'),
    )
    fake_area = SimpleNamespace(objects=[
        SimpleNamespace(list_name='Door List', resref='door01', x=5.0, y=5.0, z=0.0, bearing=0.0),
    ])
    tris = build_object_walkmeshes(fake_area, fake_res)
    assert len(tris) == 1
    assert tris[0].walkable is False
    # Segment crossing x=5.0 at y=5.0 is blocked
    assert check_line_of_sight(tris, (4.0, 5.0), (6.0, 5.0)) is False
    # Segment far away is clear
    assert check_line_of_sight(tris, (0.0, 0.0), (2.0, 0.0)) is True


def test_hak_conflicts_and_campaign_db_roundtrip():
    from neveredit.edit.campaign_db import CampaignDatabase, CampaignVariable
    from neveredit.edit.hak_conflicts import analyze_hak_conflicts
    from neveredit.file.ERFFile import ERFFile

    hak1 = ERFFile('HAK')
    hak1.addRawResourceByName('appearance.2da', b'2DA V2.0\n\nLABEL RACE\n0 Goblin 1\n1 Orc 2\n')
    hak2 = ERFFile('HAK')
    hak2.addRawResourceByName('appearance.2da', b'2DA V2.0\n\nLABEL RACE\n0 Goblin 1\n1 Troll 3\n')

    report = analyze_hak_conflicts([('hak1.hak', hak1), ('hak2.hak', hak2)], custom_tlk_count=0)
    assert len(report.resource_collisions) == 1
    assert report.resource_collisions[0].winner == 'hak1.hak'
    assert len(report.twoda_collisions) == 1
    assert report.twoda_collisions[0].row_index == 1
    assert 'LABEL' in report.twoda_collisions[0].columns
    assert len(report.tlk_warnings) == 1

    db = CampaignDatabase([
        CampaignVariable('QUEST_STAGE', 'INT', 'PLAYER_01', '5'),
        CampaignVariable('HERO_TITLE', 'STR', 'PLAYER_01', 'Champion'),
    ])
    raw = db.to_bytes()
    db2 = CampaignDatabase.from_bytes(raw)
    assert len(db2.variables) == 2
    assert db2.variables[0].name == 'QUEST_STAGE' and db2.variables[0].value == '5'
    assert db2.variables[1].name == 'HERO_TITLE' and db2.variables[1].value == 'Champion'
