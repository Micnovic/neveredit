"""Tests for Stage 6: walkmesh height lookup, polygon vertex editing, tile lights dialog."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import (
    EditObjectGeometryCommand,
    add_area_to_module,
    create_new_module_file,
)
from neveredit.file.GFFFile import GFFStruct
from neveredit.file.WalkmeshFile import WalkmeshTriangle, walkmesh_height_at
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.tile_lights_dialog import PolygonVerticesDialog, TileLightsDialog


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def test_walkmesh_height_at():
    tri = WalkmeshTriangle(
        v0=(0.0, 0.0, 2.0),
        v1=(10.0, 0.0, 2.0),
        v2=(0.0, 10.0, 6.0),
        material_id=3,
        walkable=True,
    )
    assert walkmesh_height_at([tri], 0.0, 0.0) == pytest.approx(2.0)
    assert walkmesh_height_at([tri], 0.0, 5.0) == pytest.approx(4.0)
    assert walkmesh_height_at([tri], 20.0, 20.0) is None


def test_tile_lights_and_polygon_vertices_dialogs(wx_app, tmp_path):
    mod_path = tmp_path / 'stage6.mod'
    create_new_module_file(mod_path, name='Stage6')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    are_e, git_e, _ = add_area_to_module(lib, 'area_6', name='Area 6', width=2, height=2)
    are_doc = lib.workspace.open_document(are_e, lib.read_bytes(are_e))
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))

    trig = GFFStruct(1)
    trig.add('Tag', 'TRIG_1', 'CExoString')
    trig.add('XPosition', 5.0, 'FLOAT')
    trig.add('YPosition', 5.0, 'FLOAT')
    trig.add('ZPosition', 0.0, 'FLOAT')
    pts = []
    for i, (px, py) in enumerate(((0.0, 0.0), (2.0, 0.0), (2.0, 2.0))):
        p = GFFStruct(i)
        p.add('PointX', px, 'FLOAT')
        p.add('PointY', py, 'FLOAT')
        p.add('PointZ', 0.0, 'FLOAT')
        pts.append(p)
    trig.add('Geometry', pts, 'List')
    git_doc.model.getRoot()['TriggerList'].append(trig)

    frame = wx.Frame(None)
    try:
        tdlg = TileLightsDialog(frame, are_doc.model, 0, workspace=lib.workspace, are_key=are_e.key)
        tdlg.ctrls['Tile_MainLight1'].SetSelection(7)
        tdlg.ctrls['Tile_SrcLight2'].SetSelection(4)
        tdlg.apply_changes()
        tdlg.Destroy()
        assert are_doc.model.getRoot()['Tile_List'][0]['Tile_MainLight1'] == 7
        assert are_doc.model.getRoot()['Tile_List'][0]['Tile_SrcLight2'] == 4

        pdlg = PolygonVerticesDialog(
            frame, git_doc.model, 'TriggerList', 0,
            workspace=lib.workspace, git_key=git_e.key,
        )
        pdlg._points.append([0.0, 2.0, 0.0])
        pdlg.apply_changes()
        pdlg.Destroy()
        assert len(trig['Geometry']) == 4

        lib.workspace.undo(git_e.key)
        assert len(trig['Geometry']) == 3
    finally:
        frame.Destroy()
    lib.close()
