"""wx-free read-only 3D scene model for an ARE/GIT area.

The 2D :class:`~neveredit.modernui.area_map_model.AreaMapModel` already reads
the grid, tile metadata and placed instances. This module turns that inert data
into geometry and camera state without importing wx or OpenGL, so it can be
tested headlessly and reused by a future renderer or editor.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .area_map_model import TILE_SIZE, AreaMapModel
from .object_models import CreatureModel

TILE_HEIGHT_STEP = 5.0
DEFAULT_FOV = 45.0
MIN_PITCH = 5.0
MAX_PITCH = 85.0
OBJECT_VOLUME_HEIGHT = 2.5

TILE_COLOURS = (
    (48, 52, 60), (58, 70, 62), (72, 62, 52), (52, 66, 76),
    (66, 54, 70), (74, 70, 48), (44, 62, 68), (62, 60, 72),
)
OBJECT_COLOURS = {
    'creature': (224, 92, 92),
    'door': (240, 184, 72),
    'placeable': (112, 184, 240),
    'waypoint': (150, 226, 150),
    'encounter': (188, 132, 224),
    'trigger': (240, 132, 192),
    'sound': (96, 214, 214),
    'store': (244, 152, 76),
    'item': (200, 200, 212),
}
DEFAULT_OBJECT_COLOUR = (180, 180, 190)

_BASE_UVS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


def _normalised(rgb):
    return tuple(component / 255.0 for component in rgb)


def tile_colour(tile_id):
    """Return a deterministic base colour for *tile_id* in GL RGB floats."""
    if tile_id < 0:
        return _normalised((30, 30, 34))
    base = TILE_COLOURS[tile_id % len(TILE_COLOURS)]
    shade = (tile_id // len(TILE_COLOURS)) % 3
    return _normalised(tuple(
        min(255, component + shade * 8) for component in base
    ))


def object_colour(kind):
    """Return the marker colour for an object kind in GL RGB floats."""
    return _normalised(OBJECT_COLOURS.get(kind, DEFAULT_OBJECT_COLOUR))


def uv_corners(orientation):
    """Return texture coordinates matching ``Tile_Orientation``."""
    corners = list(_BASE_UVS)
    for _ in range(orientation % 4):
        corners = [corners[-1]] + corners[:-1]
    return tuple(corners)


def _signed_area(points):
    total = 0.0
    for index, point in enumerate(points):
        following = points[(index + 1) % len(points)]
        total += point[0] * following[1] - following[0] * point[1]
    return total * 0.5


def _point_in_triangle(point, a, b, c, epsilon=1e-9):
    d1 = ((point[0] - b[0]) * (a[1] - b[1])
          - (a[0] - b[0]) * (point[1] - b[1]))
    d2 = ((point[0] - c[0]) * (b[1] - c[1])
          - (b[0] - c[0]) * (point[1] - c[1]))
    d3 = ((point[0] - a[0]) * (c[1] - a[1])
          - (c[0] - a[0]) * (point[1] - a[1]))
    has_negative = d1 < -epsilon or d2 < -epsilon or d3 < -epsilon
    has_positive = d1 > epsilon or d2 > epsilon or d3 > epsilon
    return not (has_negative and has_positive)


def triangulate_footprint(points):
    """Triangulate a trigger/encounter footprint using ear clipping.

    Returns index triples into *points*. Concave polygons are supported; a
    self-intersecting or degenerate outline returns an empty tuple so the
    renderer can still show its walls and contour without a cap.
    """
    count = len(points)
    if count < 3:
        return ()
    indices = list(range(count))
    area = _signed_area(points)
    if abs(area) <= 1e-9:
        return ()
    if area < 0.0:
        indices.reverse()

    triangles = []
    while len(indices) > 3:
        ear = None
        remaining = len(indices)
        for position in range(remaining):
            previous = indices[position - 1]
            current = indices[position]
            following = indices[(position + 1) % remaining]
            ax, ay = points[previous][:2]
            bx, by = points[current][:2]
            cx, cy = points[following][:2]
            if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) <= 1e-9:
                continue
            if any(
                _point_in_triangle(
                    points[other][:2],
                    points[previous][:2],
                    points[current][:2],
                    points[following][:2],
                )
                for other in indices
                if other not in (previous, current, following)
            ):
                continue
            ear = (previous, current, following)
            indices.pop(position)
            break
        if ear is None:
            return ()
        triangles.append(ear)
    if len(indices) == 3:
        triangles.append(tuple(indices))
    return tuple(triangles)


def _clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class SceneTile:
    """One renderable tile quad in world coordinates."""

    x: int
    y: int
    tile_id: int
    orientation: int
    z: float
    image_resref: Optional[str]
    model_resref: Optional[str]
    colour: Tuple[float, float, float]

    @property
    def centre(self):
        return (
            (self.x + 0.5) * TILE_SIZE,
            (self.y + 0.5) * TILE_SIZE,
            self.z,
        )

    @property
    def corners(self):
        x0 = self.x * TILE_SIZE
        y0 = self.y * TILE_SIZE
        x1 = x0 + TILE_SIZE
        y1 = y0 + TILE_SIZE
        return ((x0, y0, self.z), (x1, y0, self.z),
                (x1, y1, self.z), (x0, y1, self.z))

    @property
    def base_corners(self):
        return tuple((x, y, 0.0) for x, y, _ in self.corners)

    @property
    def textured_corners(self):
        return tuple(zip(self.corners, uv_corners(self.orientation)))

    @property
    def wall_quads(self):
        """Four side quads from the base plane up to the tile height."""
        top = self.corners
        bottom = self.base_corners
        return tuple(
            (bottom[i], bottom[(i + 1) % 4], top[(i + 1) % 4], top[i])
            for i in range(4)
        )


@dataclass(frozen=True)
class SceneModelInstance:
    """One MDL instance placed in world coordinates.

    ``object_index`` is ``None`` for tile models and refers to
    ``AreaSceneModel.objects`` for placed objects.
    """

    resref: str
    x: float
    y: float
    z: float
    bearing: float
    object_index: Optional[int] = None
    # Part-based creatures: ``base_resref`` names the meshless skeleton whose
    # node ``attach_node`` carries this part. ``palette`` holds the ten PLT
    # colour indexes shared by every part of the creature.
    base_resref: Optional[str] = None
    attach_node: Optional[str] = None
    palette: Optional[Tuple[int, ...]] = None
    door_state: int = 0
    is_door: bool = False
    vt_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    vt_rotate: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    vt_translate: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def position(self):
        return (self.x, self.y, self.z)


@dataclass(frozen=True)
class SceneObject:
    """A placed instance in world coordinates, with optional MDL geometry."""

    kind: str
    label: str
    tag: str
    template: str
    x: float
    y: float
    z: float
    bearing: float
    tile_x: int
    tile_y: int
    colour: Tuple[float, float, float]
    model_resrefs: Tuple[str, ...] = ()
    creature: Optional[CreatureModel] = None
    footprint: Tuple[Tuple[float, float, float], ...] = ()
    animation_state: int = 0
    sound_min_dist: float = 0.0
    sound_max_dist: float = 0.0

    @property
    def model_resref(self):
        """First MDL resref, for callers that only need a single model."""
        return self.model_resrefs[0] if self.model_resrefs else None

    @property
    def position(self):
        return (self.x, self.y, self.z)

    @property
    def volume_bounds(self):
        """AABB for a trigger/encounter polygon, extruded upward.

        ``None`` keeps the ordinary marker fallback for objects without a
        usable polygon.
        """
        if len(self.footprint) < 3:
            return None
        lower = tuple(min(point[axis] for point in self.footprint) for axis in range(3))
        upper = tuple(max(point[axis] for point in self.footprint) for axis in range(3))
        top = max(upper[2], lower[2] + OBJECT_VOLUME_HEIGHT)
        return (*lower, upper[0], upper[1], top)


@dataclass
class AreaSceneModel:
    """Renderable geometry derived from an area map model."""

    name: str
    resref: str = ''
    width: int = 0
    height: int = 0
    tileset: str = ''
    tiles: List[SceneTile] = field(default_factory=list)
    objects: List[SceneObject] = field(default_factory=list)
    models: List[SceneModelInstance] = field(default_factory=list)

    @property
    def is_empty(self):
        return self.width <= 0 or self.height <= 0

    @property
    def bounds(self):
        return (
            0.0, 0.0,
            max(0, self.width) * TILE_SIZE,
            max(0, self.height) * TILE_SIZE,
        )

    @property
    def max_height(self):
        return max((tile.z for tile in self.tiles), default=0.0)

    def tile_at(self, x, y):
        """Return the tile containing world coordinates *x*, *y*."""
        if self.is_empty:
            return None
        tile_x = int(math.floor(float(x) / TILE_SIZE))
        tile_y = int(math.floor(float(y) / TILE_SIZE))
        if not (0 <= tile_x < self.width and 0 <= tile_y < self.height):
            return None
        index = tile_y * self.width + tile_x
        return self.tiles[index] if index < len(self.tiles) else None


def build_area_scene_model(area):
    """Build an :class:`AreaSceneModel` from an ``AreaMapModel``-like object."""
    if area is None:
        return AreaSceneModel(name='')

    width = max(0, int(getattr(area, 'width', 0) or 0))
    height = max(0, int(getattr(area, 'height', 0) or 0))
    tiles = []
    if width and height:
        for index, cell in enumerate(getattr(area, 'tiles', [])[:width * height]):
            tiles.append(SceneTile(
                x=index % width,
                y=index // width,
                tile_id=int(getattr(cell, 'tile_id', -1)),
                orientation=int(getattr(cell, 'orientation', 0)) % 4,
                z=float(getattr(cell, 'height', 0)) * TILE_HEIGHT_STEP,
                image_resref=getattr(cell, 'image_resref', None),
                model_resref=getattr(cell, 'model_resref', None),
                colour=tile_colour(getattr(cell, 'tile_id', -1)),
            ))

    models = [
        SceneModelInstance(
            resref=tile.model_resref,
            x=tile.centre[0],
            y=tile.centre[1],
            z=tile.centre[2],
            bearing=float(tile.orientation * 90),
        )
        for tile in tiles if tile.model_resref
    ]

    objects = []
    for index, obj in enumerate(getattr(area, 'objects', [])):
        x = float(getattr(obj, 'x', 0.0))
        y = float(getattr(obj, 'y', 0.0))
        z = float(getattr(obj, 'z', 0.0))
        bearing = float(getattr(obj, 'bearing', 0.0))
        model_resrefs = tuple(getattr(obj, 'model_resrefs', ()) or ())
        creature = getattr(obj, 'creature', None)
        anim_state = int(getattr(obj, 'animation_state', 0) or 0)
        kind_str = str(getattr(obj, 'kind', ''))
        objects.append(SceneObject(
            kind=kind_str,
            label=str(getattr(obj, 'label', '')),
            tag=str(getattr(obj, 'tag', '')),
            template=str(getattr(obj, 'template', '')),
            x=x,
            y=y,
            z=z,
            bearing=bearing,
            tile_x=int(getattr(obj, 'tile_x', 0)),
            tile_y=int(getattr(obj, 'tile_y', 0)),
            colour=object_colour(kind_str),
            model_resrefs=model_resrefs,
            creature=creature,
            footprint=tuple(getattr(obj, 'footprint', ()) or ()),
            animation_state=anim_state,
            sound_min_dist=float(getattr(obj, 'sound_min_dist', 0.0) or 0.0),
            sound_max_dist=float(getattr(obj, 'sound_max_dist', 0.0) or 0.0),
        ))
        if creature is not None:
            # The skeleton itself is usually meshless but keeping it as an
            # instance lets the renderer own one attachment transform tree.
            models.append(SceneModelInstance(
                resref=creature.base_resref,
                x=x,
                y=y,
                z=z,
                bearing=bearing,
                object_index=index,
                palette=creature.palette,
            ))
            for part in creature.parts:
                models.append(SceneModelInstance(
                    resref=part.resref,
                    x=x,
                    y=y,
                    z=z,
                    bearing=bearing,
                    object_index=index,
                    base_resref=creature.base_resref,
                    attach_node=part.node,
                    palette=creature.palette,
                ))
            continue
        for resref in model_resrefs:
            models.append(SceneModelInstance(
                resref=resref,
                x=x,
                y=y,
                z=z,
                bearing=bearing,
                object_index=index,
                door_state=anim_state if kind_str == 'door' else 0,
                is_door=(kind_str == 'door'),
                vt_scale=getattr(obj, 'vt_scale', (1.0, 1.0, 1.0)),
                vt_rotate=getattr(obj, 'vt_rotate', (0.0, 0.0, 0.0)),
                vt_translate=getattr(obj, 'vt_translate', (0.0, 0.0, 0.0)),
            ))

    return AreaSceneModel(
        name=str(getattr(area, 'name', '') or ''),
        resref=str(getattr(area, 'resref', '') or ''),
        width=width,
        height=height,
        tileset=str(getattr(area, 'tileset', '') or ''),
        tiles=tiles,
        objects=objects,
        models=models,
    )


@dataclass
class SceneCamera:
    """Orbit camera state, independent of wx and OpenGL."""

    target_x: float = 0.0
    target_y: float = 0.0
    target_z: float = 0.0
    yaw: float = -45.0
    pitch: float = 55.0
    distance: float = 400.0
    fit_distance: float = 400.0
    min_distance: float = 10.0
    max_distance: float = 4000.0
    bounds: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    orthographic: bool = False

    def set_preset(self, name):
        """Apply a named camera preset ('isometric', 'top', 'ortho_top', 'north', 'east')."""
        key = str(name or '').strip().lower()
        if key == 'ortho_top':
            self.orthographic = True
            self.yaw = -90.0
            self.pitch = MAX_PITCH
        elif key == 'top':
            self.orthographic = False
            self.yaw = -90.0
            self.pitch = MAX_PITCH
        elif key == 'north':
            self.orthographic = False
            self.yaw = -90.0
            self.pitch = 35.0
        elif key == 'east':
            self.orthographic = False
            self.yaw = 0.0
            self.pitch = 35.0
        else:  # isometric
            self.orthographic = False
            self.yaw = -45.0
            self.pitch = 55.0

    @classmethod
    def for_model(cls, model, fov=DEFAULT_FOV, yaw=-45.0, pitch=55.0):
        """Return a camera fitted to *model* with sane zoom limits."""
        extent = max(getattr(model, 'width', 0), getattr(model, 'height', 0))
        extent = max(1, int(extent)) * TILE_SIZE
        fit = (extent * 0.5) / math.tan(math.radians(fov * 0.5)) * 1.25
        camera = cls(
            yaw=float(yaw),
            pitch=_clamp(float(pitch), MIN_PITCH, MAX_PITCH),
            distance=fit,
            fit_distance=fit,
            min_distance=max(TILE_SIZE, fit * 0.1),
            max_distance=max(fit * 4.0, TILE_SIZE * 10.0),
            bounds=getattr(model, 'bounds', (0.0, 0.0, 0.0, 0.0)),
        )
        camera.fit()
        return camera

    def fit(self):
        """Reset target and distance to the whole map."""
        min_x, min_y, max_x, max_y = self.bounds
        self.target_x = (min_x + max_x) * 0.5
        self.target_y = (min_y + max_y) * 0.5
        self.target_z = 0.0
        self.distance = self.fit_distance

    def focus_point(self, x, y, z=0.0, distance=None):
        """Center the camera target on ``(x, y, z)`` and optionally zoom closer."""
        self.target_x = float(x)
        self.target_y = float(y)
        self.target_z = float(z)
        self._clamp_target()
        if distance is not None:
            self.distance = _clamp(float(distance), self.min_distance, self.max_distance)

    def orbit(self, dx, dy):
        """Rotate by *dx*/*dy* degrees and clamp the elevation."""
        self.yaw = (self.yaw + float(dx)) % 360.0
        self.pitch = _clamp(self.pitch + float(dy), MIN_PITCH, MAX_PITCH)

    def pan(self, dx, dy):
        """Move the target by *dx*/*dy* world units along screen axes."""
        yaw = math.radians(self.yaw)
        pitch = math.radians(self.pitch)
        right = (-math.sin(yaw), math.cos(yaw), 0.0)
        up = (
            -math.cos(yaw) * math.sin(pitch),
            -math.sin(yaw) * math.sin(pitch),
            math.cos(pitch),
        )
        self.target_x += float(dx) * right[0] + float(dy) * up[0]
        self.target_y += float(dx) * right[1] + float(dy) * up[1]
        self.target_z = max(0.0, self.target_z + float(dy) * up[2])
        self._clamp_target()

    def zoom(self, factor):
        """Multiply distance by *factor*; values below 1 zoom in."""
        self.distance = _clamp(
            self.distance * float(factor), self.min_distance, self.max_distance,
        )

    def eye(self):
        """Return the camera position for a Z-up world."""
        pitch = math.radians(self.pitch)
        yaw = math.radians(self.yaw)
        horizontal = math.cos(pitch) * self.distance
        return (
            self.target_x + math.cos(yaw) * horizontal,
            self.target_y + math.sin(yaw) * horizontal,
            self.target_z + math.sin(pitch) * self.distance,
        )

    @staticmethod
    def up():
        return (0.0, 0.0, 1.0)

    def _clamp_target(self):
        min_x, min_y, max_x, max_y = self.bounds
        if max_x > min_x:
            self.target_x = _clamp(self.target_x, min_x, max_x)
        if max_y > min_y:
            self.target_y = _clamp(self.target_y, min_y, max_y)


def _norm3(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length <= 1e-12:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def screen_to_world_on_plane(camera, x, y, width, height, plane_z=0.0, fov=DEFAULT_FOV):
    """Intersect a ray from top-left pixel ``(x, y)`` with the horizontal plane ``z = plane_z``.

    Returns ``(world_x, world_y, plane_z)`` or ``None`` if the ray is parallel
    to or points away from the plane.
    """
    if width <= 0 or height <= 0:
        return None
    eye = camera.eye()
    forward = _norm3((
        camera.target_x - eye[0],
        camera.target_y - eye[1],
        camera.target_z - eye[2],
    ))
    right = _norm3(_cross3(forward, camera.up()))
    up = _cross3(right, forward)

    ndc_x = (2.0 * float(x) / float(width)) - 1.0
    ndc_y = 1.0 - (2.0 * float(y) / float(height))
    tan_half = math.tan(math.radians(float(fov) * 0.5))
    aspect = float(width) / float(height)

    if getattr(camera, 'orthographic', False):
        half_h = float(camera.distance) * tan_half
        half_w = half_h * aspect
        origin = (
            eye[0] + ndc_x * half_w * right[0] + ndc_y * half_h * up[0],
            eye[1] + ndc_x * half_w * right[1] + ndc_y * half_h * up[1],
            eye[2] + ndc_x * half_w * right[2] + ndc_y * half_h * up[2],
        )
        ray_dir = forward
        if abs(ray_dir[2]) <= 1e-9:
            return None
        t = (float(plane_z) - origin[2]) / ray_dir[2]
        return (
            origin[0] + ray_dir[0] * t,
            origin[1] + ray_dir[1] * t,
            float(plane_z),
        )

    ray_dir = _norm3((
        forward[0] + ndc_x * aspect * tan_half * right[0] + ndc_y * tan_half * up[0],
        forward[1] + ndc_x * aspect * tan_half * right[1] + ndc_y * tan_half * up[1],
        forward[2] + ndc_x * aspect * tan_half * right[2] + ndc_y * tan_half * up[2],
    ))
    if abs(ray_dir[2]) <= 1e-9:
        return None
    t = (float(plane_z) - eye[2]) / ray_dir[2]
    if t < 0.0:
        return None
    return (
        eye[0] + ray_dir[0] * t,
        eye[1] + ray_dir[1] * t,
        float(plane_z),
    )


def _dot3(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def world_to_screen(camera, wx, wy, wz, width, height, fov=DEFAULT_FOV):
    """Project world point ``(wx, wy, wz)`` to top-left pixel ``(sx, sy)``.

    Returns ``None`` if the point is behind the camera or viewport is empty.
    """
    if width <= 0 or height <= 0:
        return None
    eye = camera.eye()
    forward = _norm3((
        camera.target_x - eye[0],
        camera.target_y - eye[1],
        camera.target_z - eye[2],
    ))
    right = _norm3(_cross3(forward, camera.up()))
    up = _cross3(right, forward)

    rel = (float(wx) - eye[0], float(wy) - eye[1], float(wz) - eye[2])
    depth = _dot3(rel, forward)
    if depth <= 1e-6:
        return None

    tan_half = math.tan(math.radians(float(fov) * 0.5))
    aspect = float(width) / float(height)
    if getattr(camera, 'orthographic', False):
        half_h = max(1e-6, float(camera.distance) * tan_half)
        half_w = half_h * aspect
        ndc_x = _dot3(rel, right) / half_w
        ndc_y = _dot3(rel, up) / half_h
    else:
        ndc_x = _dot3(rel, right) / (depth * tan_half * aspect)
        ndc_y = _dot3(rel, up) / (depth * tan_half)
    sx = (ndc_x + 1.0) * 0.5 * float(width)
    sy = (1.0 - ndc_y) * 0.5 * float(height)
    return (sx, sy)


def project_gizmo_axis_delta(camera, origin, axis_vec, dx, dy, width, height, fov=DEFAULT_FOV):
    """Project screen-space mouse delta ``(dx, dy)`` onto a 3D world axis.

    Returns the signed world-space distance to move along ``axis_vec`` so the
    dragged handle tracks the mouse cursor under any camera yaw/pitch.
    """
    p0 = world_to_screen(camera, origin[0], origin[1], origin[2], width, height, fov=fov)
    p1 = world_to_screen(
        camera,
        origin[0] + axis_vec[0],
        origin[1] + axis_vec[1],
        origin[2] + axis_vec[2],
        width, height, fov=fov,
    )
    if p0 is None or p1 is None:
        return 0.0
    ax = p1[0] - p0[0]
    ay = p1[1] - p0[1]
    len2 = ax * ax + ay * ay
    if len2 <= 1e-6:
        return 0.0
    axis_len = math.sqrt(axis_vec[0] ** 2 + axis_vec[1] ** 2 + axis_vec[2] ** 2)
    return ((float(dx) * ax + float(dy) * ay) / len2) * axis_len


def _mat3_mul(a, b):
    return tuple(
        tuple(
            a[r][0] * b[0][c] + a[r][1] * b[1][c] + a[r][2] * b[2][c]
            for c in range(3)
        )
        for r in range(3)
    )


def rotation_matrix_zyx(rx_deg, ry_deg, rz_deg):
    """Return 3x3 rotation matrix ``Rz(rz) @ Ry(ry) @ Rx(rx)`` matching GLRenderer."""
    ax = math.radians(float(rx_deg))
    ay = math.radians(float(ry_deg))
    az = math.radians(float(rz_deg))
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    return (
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
        (-sy,     cy * sx,                cy * cx),
    )


def matrix_to_euler_zyx(mat):
    """Extract ``(rx_deg, ry_deg, rz_deg)`` in ``[0, 360)`` from ``Rz @ Ry @ Rx``."""
    sy = _clamp(-mat[2][0], -1.0, 1.0)
    ry = math.asin(sy)
    cy = math.cos(ry)
    if abs(cy) > 1e-6:
        rx = math.atan2(mat[2][1], mat[2][2])
        rz = math.atan2(mat[1][0], mat[0][0])
    else:
        rx = 0.0
        rz = math.atan2(-mat[0][1], mat[1][1])
    return (
        math.degrees(rx) % 360.0,
        math.degrees(ry) % 360.0,
        math.degrees(rz) % 360.0,
    )


def object_gizmo_basis(bearing_deg=0.0, vt_rotate=(0.0, 0.0, 0.0), space='local'):
    """Return orthonormal ``(ux, uy, uz)`` axes for a gizmo in local or global space."""
    if space != 'local':
        return (
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        )
    vrx, vry, vrz = vt_rotate or (0.0, 0.0, 0.0)
    mat = rotation_matrix_zyx(vrx, vry, float(bearing_deg or 0.0) + float(vrz))
    return (
        (mat[0][0], mat[1][0], mat[2][0]),
        (mat[0][1], mat[1][1], mat[2][1]),
        (mat[0][2], mat[1][2], mat[2][2]),
    )


def compose_visual_rotation(bearing_deg, vt_rotate, axis_name, delta_deg, space='local'):
    """Compose a rotation of *delta_deg* around *axis_name* in local or global space.

    Returns the updated ``(rotate_x, rotate_y, rotate_z)`` VisualTransform Euler tuple.
    """
    vrx, vry, vrz = vt_rotate or (0.0, 0.0, 0.0)
    bearing = float(bearing_deg or 0.0)
    r_obj = rotation_matrix_zyx(vrx, vry, bearing + float(vrz))
    if axis_name == 'rx':
        r_delta = rotation_matrix_zyx(delta_deg, 0.0, 0.0)
    elif axis_name == 'ry':
        r_delta = rotation_matrix_zyx(0.0, delta_deg, 0.0)
    else:
        r_delta = rotation_matrix_zyx(0.0, 0.0, delta_deg)
    r_new = _mat3_mul(r_obj, r_delta) if space == 'local' else _mat3_mul(r_delta, r_obj)
    r_unbear = rotation_matrix_zyx(0.0, 0.0, -bearing)
    r_vt = _mat3_mul(r_unbear, r_new)
    return matrix_to_euler_zyx(r_vt)


def rotate_point_around_axis(point, pivot, axis_name, delta_deg):
    """Rotate 3D *point* around *pivot* by *delta_deg* about world axis *axis_name*."""
    if axis_name == 'rx':
        mat = rotation_matrix_zyx(delta_deg, 0.0, 0.0)
    elif axis_name == 'ry':
        mat = rotation_matrix_zyx(0.0, delta_deg, 0.0)
    else:
        mat = rotation_matrix_zyx(0.0, 0.0, delta_deg)
    rx = float(point[0]) - float(pivot[0])
    ry = float(point[1]) - float(pivot[1])
    rz = float(point[2]) - float(pivot[2])
    return (
        float(pivot[0]) + mat[0][0] * rx + mat[0][1] * ry + mat[0][2] * rz,
        float(pivot[1]) + mat[1][0] * rx + mat[1][1] * ry + mat[1][2] * rz,
        float(pivot[2]) + mat[2][0] * rx + mat[2][1] * ry + mat[2][2] * rz,
    )


def project_gizmo_rotation_delta(
    camera, origin, axis_vec, prev_x, prev_y, cur_x, cur_y, width, height, fov=DEFAULT_FOV,
):
    """Compute view-consistent incremental rotation (degrees) around *axis_vec*.

    Matches the visual direction of the cursor around the gizmo ring from any
    camera angle (including looking from either side of the rotation plane or
    nearly edge-on).
    """
    p0 = world_to_screen(camera, origin[0], origin[1], origin[2], width, height, fov=fov)
    if p0 is None:
        return (float(cur_x) - float(prev_x)) * 0.6
    eye = camera.eye()
    to_cam = _norm3((
        eye[0] - float(origin[0]),
        eye[1] - float(origin[1]),
        eye[2] - float(origin[2]),
    ))
    axis_n = _norm3(axis_vec)
    facing = _dot3(axis_n, to_cam)

    rx0 = float(prev_x) - p0[0]
    ry0 = float(prev_y) - p0[1]
    rx1 = float(cur_x) - p0[0]
    ry1 = float(cur_y) - p0[1]
    r0 = math.hypot(rx0, ry0)
    r1 = math.hypot(rx1, ry1)

    if abs(facing) >= 0.15 and r0 >= 6.0 and r1 >= 6.0:
        a0 = math.atan2(ry0, rx0)
        a1 = math.atan2(ry1, rx1)
        diff = (a1 - a0 + math.pi) % (2.0 * math.pi) - math.pi
        # Screen Y points downward so +diff is clockwise on screen.
        # In right-handed 3D, +angle around an axis facing the camera is CCW.
        sign = -1.0 if facing > 0.0 else 1.0
        return sign * math.degrees(diff)

    # Nearly edge-on ring or cursor near center: project onto front-edge tangent
    tangent_3d = _cross3(axis_n, to_cam)
    p1 = world_to_screen(
        camera,
        origin[0] + tangent_3d[0],
        origin[1] + tangent_3d[1],
        origin[2] + tangent_3d[2],
        width, height, fov=fov,
    )
    if p1 is not None:
        tx = p1[0] - p0[0]
        ty = p1[1] - p0[1]
        t_len = math.hypot(tx, ty)
        if t_len > 1e-4:
            proj = ((float(cur_x) - float(prev_x)) * tx + (float(cur_y) - float(prev_y)) * ty) / t_len
            return proj * 0.6
    return (float(cur_x) - float(prev_x)) * 0.6


def build_waypoint_patrol_paths(objects):
    """Group ``WP_<group>_<nn>`` and ``POST_<group>`` waypoints into ordered patrol polylines.

    Returns ``[(group_name, [(x, y, z), ...]), ...]`` for groups with >= 2 waypoints.
    """
    import re
    wp_re = re.compile(r'^wp_(.+?)_(\d+)$', re.IGNORECASE)
    post_re = re.compile(r'^post_(.+)$', re.IGNORECASE)
    groups = {}
    for obj in (objects or ()):
        if getattr(obj, 'kind', '') != 'waypoint':
            continue
        tag = str(getattr(obj, 'tag', '') or '').strip()
        if not tag:
            continue
        m_wp = wp_re.match(tag)
        if m_wp:
            key = m_wp.group(1).lower()
            order = (1, int(m_wp.group(2)))
            groups.setdefault(key, []).append((order, (float(obj.x), float(obj.y), float(obj.z))))
            continue
        m_post = post_re.match(tag)
        if m_post:
            key = m_post.group(1).lower()
            groups.setdefault(key, []).append(((0, 0), (float(obj.x), float(obj.y), float(obj.z))))
    out = []
    for key in sorted(groups.keys()):
        pts = [pt for _ord, pt in sorted(groups[key], key=lambda item: item[0])]
        if len(pts) >= 2:
            out.append((key, pts))
    return out
