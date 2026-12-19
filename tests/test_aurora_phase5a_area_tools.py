"""Tests for Phase 5A: advanced 3D area tools (ortho/presets, eyedropper, copy/paste, stamp, drop/align)."""

import pytest
wx = pytest.importorskip('wx')

from neveredit.edit.area_factory import add_area_to_module
from neveredit.edit.module_factory import create_new_module_file
from neveredit.modernui.area_map_model import build_area_map_model
from neveredit.modernui.area_scene_model import (
    SceneCamera,
    screen_to_world_on_plane,
    world_to_screen,
)
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.viewer_3d import Area3DViewer


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    yield app


def test_camera_presets_and_orthographic_projection():
    cam = SceneCamera(target_x=10.0, target_y=10.0, target_z=0.0, distance=50.0)
    cam.set_preset('ortho_top')
    assert cam.orthographic is True
    assert cam.pitch == 85.0

    # Round-trip world -> screen -> world on z=0 plane in orthographic mode
    sx, sy = world_to_screen(cam, 12.0, 14.0, 0.0, 400, 300)
    wx_pt = screen_to_world_on_plane(cam, sx, sy, 400, 300, plane_z=0.0)
    assert wx_pt is not None
    assert abs(wx_pt[0] - 12.0) < 0.05
    assert abs(wx_pt[1] - 14.0) < 0.05

    cam.set_preset('isometric')
    assert cam.orthographic is False
    assert cam.yaw == -45.0


def test_eyedropper_tile_copy_paste_stamp_drop_and_align(wx_app, tmp_path):
    mod_path = tmp_path / 'area_tools.mod'
    create_new_module_file(mod_path, name='Area Tools')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    add_area_to_module(lib, 'area_t', 'Tools Area', width=4, height=4)
    are_e = lib.find_entry('area_t', 'ARE')
    git_e = lib.find_entry('area_t', 'GIT')

    are_doc = lib.workspace.open_document(are_e, lib.read_bytes(are_e))
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))
    area_model = build_area_map_model(are_doc.model, git_doc.model)

    frame = wx.Frame(None, size=(400, 300))
    try:
        viewer = Area3DViewer(
            frame, area_model, resources=lib,
            are_gff=are_doc.model, git_gff=git_doc.model,
            are_key=are_e.key, git_key=git_e.key, workspace=lib.workspace,
        )
        # Edit tile 0 then eyedropper it
        viewer.edit_tile(0, tile_id=7, orientation=2, height=1)
        picked = viewer.pick_tile_eyedropper(0)
        assert picked == {'tile_id': 7, 'orientation': 2, 'height': 1}

        # Copy 2x1 fragment and paste at (2, 2)
        clip = viewer.copy_tile_fragment(0, 0, 1, 0)
        assert clip['width'] == 2 and clip['height'] == 1
        pasted = viewer.paste_tile_fragment(2, 2)
        assert pasted == 2
        t_dest = are_doc.model.getRoot().entries['Tile_List'][0][2 * 4 + 2]
        assert int(t_dest.entries['Tile_ID'][0]) == 7

        # Stamp mode with spacing
        viewer.set_stamp_mode(True, random_rot=True, random_scale=False, min_spacing=3.0)
        assert viewer.stamp_object_at('placeable', 'plc_barrel', 5.0, 5.0, 2.5) is True
        # Too close -> skipped
        assert viewer.stamp_object_at('placeable', 'plc_barrel', 6.0, 5.0, 2.5) is False
        # Far enough -> placed
        assert viewer.stamp_object_at('placeable', 'plc_barrel', 12.0, 8.0, 3.0) is True
        assert len(viewer.area_model.objects) == 2

        # Drop to ground & Align
        viewer._selected_objects = {0, 1}
        viewer._selection = ('object', 0)
        assert viewer.drop_selected_to_ground() == 2
        assert viewer.align_selected_objects('x') == 1
        assert abs(viewer.area_model.objects[0].x - viewer.area_model.objects[1].x) < 1e-4
    finally:
        frame.Destroy()
