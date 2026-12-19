"""Unit tests for Phase 1 3D editor helpers: CompoundCommand, world_to_screen, minimap."""

from types import SimpleNamespace

from PIL import Image

from neveredit.edit import Command, CompoundCommand
from neveredit.modernui.area_scene_model import (
    SceneCamera,
    project_gizmo_axis_delta,
    screen_to_world_on_plane,
    world_to_screen,
)
from neveredit.modernui.minimap_preview import build_area_minimap_image


class _CounterCommand(Command):
    def __init__(self, log, name, structural=False):
        self.log = log
        self.name = name
        self.structural = structural
        self.label = name

    def execute(self):
        self.log.append(('do', self.name))

    def undo(self):
        self.log.append(('undo', self.name))


def test_compound_command_executes_and_undoes_in_reverse():
    log = []
    cmd = CompoundCommand([
        _CounterCommand(log, 'a'),
        _CounterCommand(log, 'b', structural=True),
        _CounterCommand(log, 'c'),
    ], label='Batch 3')
    assert not cmd.is_empty
    assert cmd.structural is True
    assert cmd.label == 'Batch 3'

    cmd.execute()
    assert log == [('do', 'a'), ('do', 'b'), ('do', 'c')]

    cmd.undo()
    assert log == [
        ('do', 'a'), ('do', 'b'), ('do', 'c'),
        ('undo', 'c'), ('undo', 'b'), ('undo', 'a'),
    ]


def test_world_to_screen_roundtrips_with_screen_to_world():
    cam = SceneCamera(target_x=10.0, target_y=10.0, target_z=0.0, distance=30.0, yaw=-45.0, pitch=55.0)
    w, h = 800, 600
    pt = screen_to_world_on_plane(cam, 400, 300, w, h, plane_z=0.0)
    assert pt is not None
    proj = world_to_screen(cam, pt[0], pt[1], pt[2], w, h)
    assert proj is not None
    assert abs(proj[0] - 400.0) < 1e-3
    assert abs(proj[1] - 300.0) < 1e-3


def test_world_to_screen_returns_none_behind_camera():
    cam = SceneCamera(target_x=0.0, target_y=0.0, target_z=0.0, distance=20.0, yaw=0.0, pitch=45.0)
    eye = cam.eye()
    # Point behind the eye along the opposite of view direction
    behind = (eye[0] * 2.0, eye[1] * 2.0, eye[2] * 2.0)
    assert world_to_screen(cam, behind[0], behind[1], behind[2], 800, 600) is None


def test_build_area_minimap_image_fallback_and_objects():
    from neveredit.modernui.area_map_model import TileCell
    area = SimpleNamespace(
        width=2,
        height=3,
        tiles=[
            TileCell(tile_id=1, orientation=0, height=0, tile_index=0),
            TileCell(tile_id=5, orientation=1, height=0, tile_index=5),
        ],
        objects=[
            SimpleNamespace(x=5.0, y=5.0, kind='creature'),
            SimpleNamespace(x=15.0, y=25.0, kind='door'),
        ],
    )
    img = build_area_minimap_image(area, resources=None, tile_px=16, draw_objects=True)
    assert isinstance(img, Image.Image)
    assert img.size == (32, 48)
    assert img.mode == 'RGB'


def test_project_gizmo_axis_delta_matches_screen_direction():
    for yaw in (0.0, 45.0, 135.0, -120.0):
        cam = SceneCamera(target_x=10.0, target_y=10.0, target_z=0.0, distance=25.0, yaw=yaw, pitch=45.0)
        origin = (10.0, 10.0, 0.0)
        p0 = world_to_screen(cam, *origin, 800, 600)
        p1 = world_to_screen(cam, origin[0] + 1.0, origin[1], origin[2], 800, 600)
        assert p0 is not None and p1 is not None
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        dist = project_gizmo_axis_delta(cam, origin, (1.0, 0.0, 0.0), dx, dy, 800, 600)
        assert abs(dist - 1.0) < 1e-4
