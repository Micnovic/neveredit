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
    from neveredit.modernui.area_scene_model import (
        SceneModelInstance,
        compose_visual_rotation,
        object_gizmo_basis,
        project_gizmo_rotation_delta,
        rotation_matrix_zyx,
        world_to_screen,
    )

    app, frame, viewer = _viewer()
    try:
        orig_mi = SceneModelInstance(
            resref='plc_chair', x=5.0, y=6.0, z=0.0, bearing=45.0, object_index=0,
            vt_scale=(1.0, 1.0, 1.0), vt_rotate=(10.0, 20.0, 30.0), vt_translate=(0.0, 0.0, 0.0),
        )
        viewer.scene.models.append(orig_mi)
        mi_idx = len(viewer.scene.models) - 1
        viewer._gizmo_style = 'visual_transform'
        viewer._gizmo_space = 'local'

        # Rotate around local X (rx): must update vt_rotate, NOT bearing
        drag_rx = {
            'mode': 'rotate', 'axis': 'rx', 'space': 'local', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_rx, 150, 100)  # dx=50 -> +30 deg
        cur = viewer.scene.models[mi_idx]
        assert cur.bearing == pytest.approx(45.0)
        assert cur.vt_rotate == pytest.approx(
            compose_visual_rotation(45.0, (10.0, 20.0, 30.0), 'rx', 30.0, space='local'),
        )

        # Rotate around global Y (ry): must match R_y(delta) @ R_obj
        drag_ry = {
            'mode': 'rotate', 'axis': 'ry', 'space': 'global', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_ry, 150, 100)
        cur = viewer.scene.models[mi_idx]
        assert cur.bearing == pytest.approx(45.0)
        assert cur.vt_rotate == pytest.approx(
            compose_visual_rotation(45.0, (10.0, 20.0, 30.0), 'ry', 30.0, space='global'),
        )

        # Scale along Y: must update vt_scale[1]
        drag_s = {
            'mode': 'scale', 'axis': 'y', 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_s, 200, 100)
        cur = viewer.scene.models[mi_idx]
        assert cur.vt_scale[0] == pytest.approx(1.0)
        assert cur.vt_scale[1] == pytest.approx(1.5)
        assert cur.vt_scale[2] == pytest.approx(1.0)

        # Translate along Z with origin: must update vt_translate, NOT world z
        drag_m = {
            'mode': 'move', 'axis': 'z', 'origin': (5.0, 6.0, 0.0),
            'basis': object_gizmo_basis(space='global'), 'start': (100, 100),
            'orig_scene_objects': {}, 'orig_model_instances': [(mi_idx, orig_mi)],
        }
        viewer._update_live_gizmo_drag(drag_m, 100, 60)  # drag up on screen -> +Z
        cur = viewer.scene.models[mi_idx]
        assert cur.z == pytest.approx(0.0)
        assert cur.vt_translate[2] > 0.0

        # Local vs Global gizmo space toggle
        assert viewer._gizmo_space == 'local'
        viewer._on_toggle_gizmo_space()
        assert viewer._gizmo_space == 'global'
        viewer._on_toggle_gizmo_space()
        assert viewer._gizmo_space == 'local'

        # Local basis rotates with object bearing=90 deg
        ux, uy, uz = object_gizmo_basis(bearing_deg=90.0, space='local')
        assert ux == pytest.approx((0.0, 1.0, 0.0), abs=1e-6)
        assert uy == pytest.approx((-1.0, 0.0, 0.0), abs=1e-6)
        assert uz == pytest.approx((0.0, 0.0, 1.0), abs=1e-6)

        # Classic gizmo always uses global axes even when _gizmo_space == 'local'
        viewer._gizmo_style = 'classic'
        viewer._gizmo_space = 'local'
        _orig, classic_basis = viewer._gizmo_frame([0])
        assert classic_basis == object_gizmo_basis(space='global')
        viewer._gizmo_style = 'visual_transform'

        # View-consistent rotation direction: top-down camera looking at +Z ring
        # Dragging clockwise on screen (top -> right) must give negative Z rotation (CW in Z-up)
        viewer.camera.pitch = 85.0
        viewer.camera.yaw = -90.0
        viewer.camera.distance = 30.0
        origin = (20.0, 20.0, 0.0)
        p0 = world_to_screen(viewer.camera, *origin, 800, 600)
        assert p0 is not None
        # Top of ring (p0_x, p0_y - 60) dragged clockwise to (p0_x + 30, p0_y - 52)
        deg_cw = project_gizmo_rotation_delta(
            viewer.camera, origin, (0.0, 0.0, 1.0),
            p0[0], p0[1] - 60.0, p0[0] + 30.0, p0[1] - 52.0, 800, 600,
        )
        assert deg_cw < 0.0
        # Bottom of ring (p0_x, p0_y + 60) dragged right (counter-clockwise) must give positive Z rotation
        deg_ccw = project_gizmo_rotation_delta(
            viewer.camera, origin, (0.0, 0.0, 1.0),
            p0[0], p0[1] + 60.0, p0[0] + 30.0, p0[1] + 52.0, 800, 600,
        )
        assert deg_ccw > 0.0

        # Matrix roundtrip check for compose_visual_rotation
        nrx, nry, nrz = compose_visual_rotation(30.0, (15.0, 25.0, 40.0), 'rx', 20.0, space='local')
        m_got = rotation_matrix_zyx(nrx, nry, 30.0 + nrz)
        m_exp = rotation_matrix_zyx(35.0, 25.0, 70.0)
        for r in range(3):
            for c in range(3):
                assert m_got[r][c] == pytest.approx(m_exp[r][c], abs=1e-5)

        # Multi-object rotation around group midpoint (Classic & Visual Transform)
        mi_a = SceneModelInstance(resref='plc_a', x=10.0, y=10.0, z=0.0, bearing=0.0, object_index=10)
        mi_b = SceneModelInstance(resref='plc_b', x=20.0, y=10.0, z=0.0, bearing=0.0, object_index=11)
        viewer.scene.models.extend([mi_a, mi_b])
        idx_a, idx_b = len(viewer.scene.models) - 2, len(viewer.scene.models) - 1
        pivot = (15.0, 10.0, 0.0)

        # Classic multi-object live preview rotates positions around midpoint
        viewer._gizmo_style = 'classic'
        drag_classic_multi = {
            'mode': 'rotate', 'axis': 'ring', 'origin': pivot, 'indices': [10, 11],
            'start': (100, 100), 'prev_pos': (100, 100), 'accum_rot': 90.0,
            'orig_scene_objects': {}, 'orig_model_instances': [(idx_a, mi_a), (idx_b, mi_b)],
        }
        viewer._update_live_gizmo_drag(drag_classic_multi, 100, 100)  # step=0, uses accum_rot=90
        assert (viewer.scene.models[idx_a].x, viewer.scene.models[idx_a].y) == pytest.approx((15.0, 5.0), abs=1e-4)
        assert (viewer.scene.models[idx_b].x, viewer.scene.models[idx_b].y) == pytest.approx((15.0, 15.0), abs=1e-4)

        # Visual Transform multi-object live preview rotates vt_translate + vt_rotate around midpoint in global space
        viewer._gizmo_style = 'visual_transform'
        drag_vt_multi = {
            'mode': 'rotate', 'axis': 'rz', 'space': 'local', 'origin': pivot, 'indices': [10, 11],
            'start': (100, 100), 'prev_pos': (100, 100), 'accum_rot': 90.0,
            'orig_scene_objects': {}, 'orig_model_instances': [(idx_a, mi_a), (idx_b, mi_b)],
        }
        viewer._update_live_gizmo_drag(drag_vt_multi, 100, 100)
        cur_a, cur_b = viewer.scene.models[idx_a], viewer.scene.models[idx_b]
        assert (cur_a.x + cur_a.vt_translate[0], cur_a.y + cur_a.vt_translate[1]) == pytest.approx((15.0, 5.0), abs=1e-4)
        assert (cur_b.x + cur_b.vt_translate[0], cur_b.y + cur_b.vt_translate[1]) == pytest.approx((15.0, 15.0), abs=1e-4)
        assert cur_a.vt_rotate[2] == pytest.approx(90.0, abs=1e-4)
        assert cur_b.vt_rotate[2] == pytest.approx(90.0, abs=1e-4)
    finally:
        frame.Destroy()


def test_tile_lights_use_real_lightcolor_rgb():
    from neveredit.file.GFFFile import GFFFile, GFFStruct

    are = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = root
    t0 = GFFStruct(1)
    t0.add('Tile_ID', 0, 'INT')
    t0.add('Tile_Height', 0, 'INT')
    t0.add('Tile_MainLight1', 25, 'BYTE')  # Red (255, 64, 64)
    t0.add('Tile_MainLight2', 0, 'BYTE')
    t0.add('Tile_SrcLight1', 0, 'BYTE')
    t0.add('Tile_SrcLight2', 0, 'BYTE')
    root.add('Tile_List', [t0], 'List')

    app, frame, viewer = _viewer()
    try:
        viewer.are_gff = are
        viewer._atmosphere_enabled = True
        viewer._lighting_mode = 'day'

        atmo_red = viewer._build_atmosphere()
        assert len(atmo_red['tile_lights']) == 1
        _x, _y, _z, r, g, b = atmo_red['tile_lights'][0]
        assert r > 0.9 and g < 0.35 and b < 0.35

        # Switch tile light to Blue (ID 13: 64, 128, 255)
        t0['Tile_MainLight1'] = 13
        atmo_blue = viewer._build_atmosphere()
        _x, _y, _z, r2, g2, b2 = atmo_blue['tile_lights'][0]
        assert b2 > 0.8 and r2 < 0.45

        # Light markers layer is off by default
        assert viewer._build_overlays()['tile_lights'] == []
        viewer._light_markers_enabled = True
        overlays = viewer._build_overlays()
        assert len(overlays['tile_lights']) == 1
        assert overlays['tile_lights'][0][5] > 0.8
    finally:
        frame.Destroy()
