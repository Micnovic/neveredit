"""Headless smoke tests for the read-only 3D area viewer."""

import pytest

import wx

from neveredit.modernui.area_map_model import AreaMapModel, TileCell
from neveredit.modernui.viewer_3d import Area3DViewer


def _model():
    return AreaMapModel(
        name='demo',
        width=4,
        height=4,
        tiles=[TileCell(index % 8) for index in range(16)],
    )


_APP = None


def _viewer():
    global _APP
    if _APP is None:
        _APP = wx.GetApp() or wx.App(False)
    app = _APP
    frame = wx.Frame(None, size=(240, 200))
    try:
        viewer = Area3DViewer(frame, _model())
    except Exception as exc:
        frame.Destroy()
        pytest.skip('3D viewer is unavailable: {}'.format(exc))
    frame.Layout()
    frame.Show()
    wx.Yield()
    if not viewer._ensure_context():
        frame.Destroy()
        pytest.skip('GL context is unavailable')
    return app, frame, viewer


def test_3d_viewer_fits_camera_and_controls_textures():
    app, frame, viewer = _viewer()
    try:
        assert viewer.camera.yaw == -45.0
        assert viewer.camera.pitch == 55.0
        assert viewer.camera.distance == viewer.camera.fit_distance
        assert viewer.texture_button.GetValue() is True
        assert viewer._textures_enabled is True

        viewer.texture_button.SetValue(False)
        viewer.on_textures(wx.CommandEvent(wx.wxEVT_TOGGLEBUTTON))
        assert viewer._textures_enabled is False
    finally:
        frame.Destroy()


def test_3d_viewer_orbits_pans_and_zooms():
    app, frame, viewer = _viewer()
    try:
        before_yaw = viewer.camera.yaw
        before_target = (viewer.camera.target_x, viewer.camera.target_y)
        before_distance = viewer.camera.distance

        down = wx.MouseEvent(wx.wxEVT_LEFT_DOWN)
        down.SetPosition(wx.Point(120, 100))
        viewer.on_left_down(down)
        motion = wx.MouseEvent(wx.wxEVT_MOTION)
        motion.SetPosition(wx.Point(170, 130))
        motion.SetLeftDown(True)
        viewer.on_motion(motion)
        up = wx.MouseEvent(wx.wxEVT_LEFT_UP)
        up.SetPosition(wx.Point(170, 130))
        viewer.on_left_up(up)

        mdown = wx.MouseEvent(wx.wxEVT_MIDDLE_DOWN)
        mdown.SetPosition(wx.Point(120, 100))
        viewer.on_pan_start(mdown)
        mmotion = wx.MouseEvent(wx.wxEVT_MOTION)
        mmotion.SetPosition(wx.Point(150, 120))
        mmotion.SetMiddleDown(True)
        viewer.on_motion(mmotion)
        mup = wx.MouseEvent(wx.wxEVT_MIDDLE_UP)
        viewer.on_pan_end(mup)

        wheel = wx.MouseEvent(wx.wxEVT_MOUSEWHEEL)
        wheel.SetWheelRotation(120)
        viewer.on_wheel(wheel)

        assert viewer.camera.yaw != before_yaw
        assert (viewer.camera.target_x, viewer.camera.target_y) != before_target
        assert viewer.camera.distance < before_distance
    finally:
        frame.Destroy()


def test_3d_viewer_reset_and_top_views():
    app, frame, viewer = _viewer()
    try:
        viewer.camera.zoom(0.5)
        viewer.camera.orbit(30.0, 10.0)

        viewer.on_reset(wx.CommandEvent(wx.wxEVT_BUTTON))
        assert viewer.camera.distance == viewer.camera.fit_distance

        viewer.on_top(wx.CommandEvent(wx.wxEVT_BUTTON))
        assert viewer.camera.yaw == 0.0
        assert viewer.camera.pitch == 85.0
    finally:
        frame.Destroy()


def test_3d_viewer_click_shows_tile_detail():
    app, frame, viewer = _viewer()
    try:
        width, height = viewer.canvas.GetClientSize()
        down = wx.MouseEvent(wx.wxEVT_LEFT_DOWN)
        down.SetPosition(wx.Point(width // 2, height // 2))
        viewer.on_left_down(down)
        up = wx.MouseEvent(wx.wxEVT_LEFT_UP)
        up.SetPosition(wx.Point(width // 2, height // 2))
        viewer.on_left_up(up)

        assert viewer.detail.IsShown()
        assert viewer.detail.GetValue().startswith('Tile (')

    finally:
        frame.Destroy()


def test_3d_viewer_detail_and_resize_preserve_camera():
    app, frame, viewer = _viewer()
    try:
        before = (
            viewer.camera.yaw, viewer.camera.pitch, viewer.camera.distance,
            viewer.camera.target_x, viewer.camera.target_y,
        )
        viewer._show_detail('Tile (1, 1)\n\nTile ID: 1')
        assert viewer.detail.IsShown()
        assert (
            viewer.camera.yaw, viewer.camera.pitch, viewer.camera.distance,
            viewer.camera.target_x, viewer.camera.target_y,
        ) == before

        viewer.canvas.SetSize((260, 180))
        viewer.on_size(wx.SizeEvent(wx.Size(260, 180)))
        assert (
            viewer.camera.yaw, viewer.camera.pitch, viewer.camera.distance,
            viewer.camera.target_x, viewer.camera.target_y,
        ) == before

        viewer._hide_detail()
        assert not viewer.detail.IsShown()
    finally:
        frame.Destroy()


def test_3d_viewer_focus_object_and_f_hotkey():
    from neveredit.modernui.area_map_model import MapObject

    tiles = [TileCell(index % 8) for index in range(16)]
    objs = [
        MapObject(
            kind='creature', label='Goblin', tag='GOBLIN_1', template='nw_goblin',
            x=12.5, y=27.5, z=1.5, list_name='Creature List', list_index=0,
        ),
    ]
    model = AreaMapModel(name='focus_demo', width=4, height=4, tiles=tiles, objects=objs)
    app = wx.GetApp() or wx.App(False)
    frame = wx.Frame(None, size=(320, 240))
    viewer = Area3DViewer(frame, model)
    frame.Show()
    wx.Yield()
    try:
        # Focus via Focus in 3D API
        assert viewer.focus_object('Creature List', 0) is True
        assert viewer.camera.target_x == pytest.approx(12.5)
        assert viewer.camera.target_y == pytest.approx(27.5)
        assert viewer.camera.target_z == pytest.approx(1.5)
        assert viewer.camera.distance <= 18.0

        # Pan away, then press F to refocus on selected object
        viewer.camera.fit()
        assert viewer.camera.target_x != pytest.approx(12.5)
        evt = wx.KeyEvent(wx.wxEVT_KEY_DOWN)
        evt.KeyCode = ord('F')
        viewer.on_key_down(evt)
        assert viewer.camera.target_x == pytest.approx(12.5)
        assert viewer.camera.target_y == pytest.approx(27.5)
        assert viewer.camera.target_z == pytest.approx(1.5)
    finally:
        frame.Destroy()


def test_visual_transform_gizmo_live_preview():
    from neveredit.modernui.area_scene_model import SceneModelInstance

    app, frame, viewer = _viewer()
    try:
        orig_mi = SceneModelInstance(
            resref='plc_chair', x=5.0, y=6.0, z=0.0, bearing=45.0, object_index=0,
            vt_scale=(1.0, 1.0, 1.0), vt_rotate=(10.0, 20.0, 30.0), vt_translate=(0.0, 0.0, 0.0),
        )
        viewer.scene.models.append(orig_mi)
        mi_idx = len(viewer.scene.models) - 1
        viewer._gizmo_style = 'visual_transform'

        # Rotate around X (rx): must update vt_rotate[0], NOT bearing
        drag = {
            'mode': 'rotate', 'axis': 'rx', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag, 150, 100)  # dx=50 -> +30 deg
        cur = viewer.scene.models[mi_idx]
        assert cur.bearing == pytest.approx(45.0)
        assert cur.vt_rotate == pytest.approx((40.0, 20.0, 30.0))

        # Rotate around Y (ry): must update vt_rotate[1], NOT bearing
        drag['axis'] = 'ry'
        viewer._update_live_gizmo_drag(drag, 150, 100)
        cur = viewer.scene.models[mi_idx]
        assert cur.bearing == pytest.approx(45.0)
        assert cur.vt_rotate == pytest.approx((10.0, 50.0, 30.0))

        # Scale along Y: must update vt_scale[1]
        drag_s = {
            'mode': 'scale', 'axis': 'y', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_s, 200, 100)  # dx=100 -> factor=1.5
        cur = viewer.scene.models[mi_idx]
        assert cur.vt_scale == pytest.approx((1.0, 1.5, 1.0))

        # Translate along Z: must update vt_translate[2], NOT world z
        drag_m = {
            'mode': 'move', 'axis': 'z', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_m, 150, 100)  # dx=50 -> +1.0
        cur = viewer.scene.models[mi_idx]
        assert cur.z == pytest.approx(0.0)
        assert cur.vt_translate == pytest.approx((0.0, 0.0, 1.0))
    finally:
        frame.Destroy()
