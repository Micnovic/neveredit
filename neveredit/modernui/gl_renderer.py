"""OpenGL renderer for :mod:`area_scene_model`.

This module is intentionally wx-free. It owns only GL resources and knows how
to draw a scene/camera pair; the wx widget creates the context and forwards
input. Fixed-function OpenGL 2.1 calls are used to stay compatible with the
classic macOS wx canvas and with later Windows/Linux ports.
"""

import logging
import math
from dataclasses import dataclass

import numpy as np
from PIL import Image
from OpenGL.GL import (
    GL_AMBIENT, GL_AMBIENT_AND_DIFFUSE, GL_ARRAY_BUFFER, GL_BLEND,
    GL_COLOR_BUFFER_BIT, GL_COLOR_MATERIAL, GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST, GL_DEPTH_WRITEMASK, GL_DIFFUSE, GL_ELEMENT_ARRAY_BUFFER, GL_EXP2,
    GL_FLOAT, GL_FOG, GL_FOG_COLOR, GL_FOG_DENSITY, GL_FOG_END, GL_FOG_MODE, GL_FOG_START,
    GL_FRONT_AND_BACK, GL_LIGHT0, GL_LIGHTING, GL_LINEAR_ATTENUATION,
    GL_LINES, GL_LINE_LOOP, GL_LINE_STRIP, GL_LINEAR, GL_MODELVIEW, GL_NORMALIZE,
    GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_POINTS, GL_POSITION, GL_PROJECTION,
    GL_FALSE, GL_QUADS, GL_REPEAT, GL_RENDER, GL_RGBA, GL_SELECT,
    GL_SRC_ALPHA, GL_STATIC_DRAW, GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_MIN_FILTER, GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_TRIANGLES,
    GL_TRIANGLE_FAN, GL_TRUE, GL_UNPACK_ALIGNMENT, GL_UNSIGNED_BYTE, GL_UNSIGNED_INT,
    GL_VERTEX_ARRAY,
    GL_NORMAL_ARRAY, GL_TEXTURE_COORD_ARRAY, glBegin, glBindBuffer,
    glBindTexture, glBlendFunc, glBufferData, glClear, glClearColor,
    glColor3f, glColor3fv, glColor4f, glColorMaterial, glDeleteBuffers, glDeleteTextures,
    glDepthMask,
    glDisable, glDisableClientState, glDrawElements, glEnable,
    glEnableClientState, glEnd, glFogf, glFogfv, glFogi, glGenBuffers, glGenTextures, glGetBoolean,
    glInitNames, glIsEnabled, glLightf, glLightfv, glLineWidth, glLoadIdentity, glLoadName, glMatrixMode,
    glNormalPointer, glOrtho, glPixelStorei, glPointSize, glPopMatrix, glPushMatrix, glPushName,
    glRenderMode, glRotatef, glScalef, glSelectBuffer, glTexCoord2f, glTexCoordPointer,
    glTexImage2D, glTexParameteri, glTranslatef, glVertex2f, glVertex3f, glVertexPointer,
    glViewport,
)
from OpenGL.GLU import gluLookAt, gluPerspective, gluPickMatrix

from .area_scene_model import DEFAULT_FOV, TILE_SIZE, triangulate_footprint
from .model_loader import ModelLoader
from .model_scene import (
    ModelMesh, model_proxy, node_world_matrices, prepare_model,
)
from .tile_textures import TileTextureCache

logger = logging.getLogger('neveredit.modernui')

PICK_SQUARE = 6.0
PICK_BUFFER_SIZE = 512


@dataclass(frozen=True)
class UploadedMesh:
    """A model mesh stored in GL buffer objects."""

    mesh: ModelMesh
    vertices: int
    normals: int
    texcoords: int
    indices: int
    centre: tuple = (0.0, 0.0, 0.0)

    @property
    def index_count(self):
        return len(self.mesh.indices)


@dataclass
class UploadedModel:
    """GL buffers for one prepared model resource."""

    meshes: list = None
    bounds: tuple = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    centre: tuple = (0.0, 0.0, 0.0)
    radius: float = 0.0

    def __post_init__(self):
        if self.meshes is None:
            self.meshes = []
        lower = np.asarray(self.bounds[:3], dtype=np.float64)
        upper = np.asarray(self.bounds[3:], dtype=np.float64)
        centre = (lower + upper) * 0.5
        self.centre = tuple(float(value) for value in centre)
        self.radius = float(np.linalg.norm(upper - centre))


_WATER_TOKENS = ('water', 'wat_', 'river', 'stream', 'ocean', 'pond')


def is_water_mesh(item):
    """Return True if an uploaded mesh or prepared mesh looks like a water surface."""
    mesh = getattr(item, 'mesh', item)
    for attr in ('name', 'texture'):
        val = str(getattr(mesh, attr, '') or '').lower()
        if val and any(tok in val for tok in _WATER_TOKENS):
            return True
    return False


def shade(colour, factor):
    """Return *colour* scaled by *factor*, clamped to the GL colour range."""
    return tuple(max(0.0, min(1.0, component * factor)) for component in colour)


def encode_pick_name(kind, index, tile_count):
    """Encode a tile/object index into a GL selection name."""
    if kind == 'tile' and 0 <= index < tile_count:
        return index + 1
    if kind == 'object' and index >= 0:
        return tile_count + index + 1
    return 0


def decode_pick_name(name, tile_count, object_count):
    """Decode a GL selection name into ``(kind, index)``."""
    if 1 <= name <= tile_count:
        return ('tile', name - 1)
    index = name - tile_count - 1
    if 0 <= index < object_count:
        return ('object', index)
    return None


def parse_selection_hits(buffer, hits, tile_count, object_count):
    """Return the nearest decoded hit from a GL selection buffer."""
    if hits <= 0:
        return None
    offset = 0
    best = None
    for _ in range(hits):
        name_count = int(buffer[offset])
        min_depth = float(buffer[offset + 1])
        names = [int(buffer[offset + 3 + i]) for i in range(name_count)]
        offset += 3 + name_count
        if not names:
            continue
        decoded = decode_pick_name(names[-1], tile_count, object_count)
        if decoded is not None and (best is None or min_depth < best[0]):
            best = (min_depth, decoded)
    return best[1] if best is not None else None


class GLRenderer:
    """Rendering and picking for a read-only area scene."""

    def __init__(self, texture_cache=None, model_loader=None):
        self.texture_cache = texture_cache or TileTextureCache()
        self.models = model_loader or ModelLoader()
        self._textures = {}
        self._texture_alpha = {}
        self._model_cache = {}
        self._node_cache = {}
        self._proxy_cache = {}

    def setup(self):
        """Set persistent GL state; the caller must have a current context."""
        glClearColor(0.08, 0.08, 0.10, 1.0)
        glEnable(GL_DEPTH_TEST)
        glDisable(GL_TEXTURE_2D)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1)

    def resize(self, width, height):
        glViewport(0, 0, max(1, int(width)), max(1, int(height)))

    def render(self, scene, camera, width, height, textures=True, models=False,
               draft_polygon=None, walkmesh=None, overlays=None, atmosphere=None,
               hidden_categories=None, tilefade=False, anim_time=0.0, shadows=False):
        """Draw *scene* from *camera* into the current GL context."""
        self._anim_time = float(anim_time or 0.0)
        hidden_cats = set(hidden_categories or ())
        if atmosphere and atmosphere.get('clear_rgb'):
            r, g, b = atmosphere['clear_rgb']
            glClearColor(float(r), float(g), float(b), 1.0)
        else:
            glClearColor(0.08, 0.08, 0.10, 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        if atmosphere and atmosphere.get('skybox_colors'):
            self._draw_skybox_backdrop(atmosphere['skybox_colors'])
        fog_active = bool(atmosphere and (atmosphere.get('fog_amount') or 0) > 0)
        if fog_active:
            fr, fg, fb = atmosphere.get('fog_color', (0.5, 0.5, 0.55))
            glEnable(GL_FOG)
            glFogfv(GL_FOG_COLOR, (float(fr), float(fg), float(fb), 1.0))
            clip_dist = float(atmosphere.get('fog_clip_dist') or 0.0)
            if clip_dist > 1.0:
                glFogi(GL_FOG_MODE, GL_LINEAR)
                glFogf(GL_FOG_START, max(1.0, clip_dist * 0.25))
                glFogf(GL_FOG_END, clip_dist)
            else:
                glFogi(GL_FOG_MODE, GL_EXP2)
                glFogf(GL_FOG_DENSITY, min(0.05, float(atmosphere['fog_amount']) * 0.0025))
        else:
            glDisable(GL_FOG)
        self._setup_camera(camera, width, height)
        lighting_active = self._begin_lighting(atmosphere)
        model_backed_objects = set()
        if models:
            model_backed_objects = self._draw_models(
                scene, textures=textures, camera=camera, width=width, height=height,
                hidden_categories=hidden_cats, tilefade=tilefade,
            )
        else:
            self._draw_tiles(scene, textures=textures)
        self._draw_walls(scene)
        if atmosphere and 'grass' not in hidden_cats and (atmosphere.get('grass_density') or 0.0) > 0.0:
            self._draw_grass(scene, atmosphere)
        if lighting_active:
            self._end_lighting()
        if walkmesh:
            self._draw_walkmesh(walkmesh)
        aspect = max(1, width) / max(1, height)
        if shadows:
            self._draw_projected_shadows(getattr(scene, 'models', ()), atmosphere=atmosphere)
        self._draw_objects(
            scene, skip=model_backed_objects, camera=camera, aspect=aspect,
            hidden_categories=hidden_cats,
        )
        if atmosphere and 'weather' not in hidden_cats:
            if (atmosphere.get('chance_rain') or 0) > 0 or (atmosphere.get('chance_snow') or 0) > 0:
                self._draw_weather(scene, camera, atmosphere, self._anim_time)
        if overlays:
            self._draw_overlays(overlays)
            self._draw_sound_radii(scene, hidden_cats)
            self._draw_waypoint_routes(scene, hidden_cats)
        if draft_polygon:
            self._draw_draft_polygon(draft_polygon)
        if fog_active:
            glDisable(GL_FOG)

    @staticmethod
    def _draw_sound_radii(scene, hidden_cats):
        if 'sound' in (hidden_cats or ()):
            return
        glDisable(GL_TEXTURE_2D)
        glLineWidth(1.5)
        segments = 32
        for obj in getattr(scene, 'objects', ()) or ():
            if getattr(obj, 'kind', '') != 'sound':
                continue
            rmin = float(getattr(obj, 'sound_min_dist', 0.0) or 0.0)
            rmax = float(getattr(obj, 'sound_max_dist', 0.0) or 0.0)
            z = float(obj.z) + 0.12
            for radius, col in ((rmin, (0.35, 0.95, 0.95)), (rmax, (0.15, 0.55, 0.75))):
                if radius <= 0.05:
                    continue
                glColor3f(*col)
                glBegin(GL_LINE_LOOP)
                for i in range(segments):
                    ang = 2.0 * math.pi * i / segments
                    glVertex3f(obj.x + radius * math.cos(ang), obj.y + radius * math.sin(ang), z)
                glEnd()
        glLineWidth(1.0)

    @staticmethod
    def _draw_waypoint_routes(scene, hidden_cats):
        if 'waypoint' in (hidden_cats or ()):
            return
        from .area_scene_model import build_waypoint_patrol_paths
        paths = build_waypoint_patrol_paths(getattr(scene, 'objects', ()) or ())
        if not paths:
            return
        glDisable(GL_TEXTURE_2D)
        glLineWidth(2.0)
        glColor3f(0.55, 0.95, 0.45)
        for _group, pts in paths:
            glBegin(GL_LINE_STRIP)
            for px, py, pz in pts:
                glVertex3f(px, py, pz + 0.2)
            glEnd()
        glLineWidth(1.0)

    @staticmethod
    def _draw_skybox_backdrop(skybox_colors):
        """Draw a full-screen vertical sky gradient behind the 3D scene."""
        top_rgb, bot_rgb = skybox_colors
        glDisable(GL_DEPTH_TEST)
        glDepthMask(GL_FALSE)
        glDisable(GL_LIGHTING)
        glDisable(GL_TEXTURE_2D)
        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        glBegin(GL_QUADS)
        glColor3f(float(bot_rgb[0]), float(bot_rgb[1]), float(bot_rgb[2]))
        glVertex2f(-1.0, -1.0)
        glVertex2f(1.0, -1.0)
        glColor3f(float(top_rgb[0]), float(top_rgb[1]), float(top_rgb[2]))
        glVertex2f(1.0, 1.0)
        glVertex2f(-1.0, 1.0)
        glEnd()
        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glDepthMask(GL_TRUE)
        glEnable(GL_DEPTH_TEST)

    @staticmethod
    def _begin_lighting(atmosphere):
        if not atmosphere or not atmosphere.get('lighting_mode'):
            return False
        mode = atmosphere['lighting_mode']
        glEnable(GL_LIGHTING)
        glEnable(GL_NORMALIZE)
        glEnable(GL_COLOR_MATERIAL)
        glColorMaterial(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE)
        glEnable(GL_LIGHT0)
        if mode == 'night':
            amb = atmosphere.get('ambient_color', (0.18, 0.22, 0.35))
            dif = atmosphere.get('diffuse_color', (0.35, 0.42, 0.65))
            direction = (-0.4, -0.5, 0.8, 0.0)
        else:
            amb = atmosphere.get('ambient_color', (0.42, 0.42, 0.40))
            dif = atmosphere.get('diffuse_color', (0.95, 0.92, 0.84))
            direction = (0.5, 0.4, 0.85, 0.0)
        glLightfv(GL_LIGHT0, GL_AMBIENT, (float(amb[0]), float(amb[1]), float(amb[2]), 1.0))
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (float(dif[0]), float(dif[1]), float(dif[2]), 1.0))
        glLightfv(GL_LIGHT0, GL_POSITION, direction)

        # Up to 7 tile point lights (GL_LIGHT1..GL_LIGHT7)
        tile_lights = atmosphere.get('tile_lights') or ()
        for i, (lx, ly, lz, lr, lg, lb) in enumerate(tile_lights[:7]):
            lid = GL_LIGHT0 + 1 + i
            glEnable(lid)
            glLightfv(lid, GL_POSITION, (float(lx), float(ly), float(lz), 1.0))
            glLightfv(lid, GL_DIFFUSE, (float(lr), float(lg), float(lb), 1.0))
            glLightfv(lid, GL_AMBIENT, (0.0, 0.0, 0.0, 1.0))
            glLightf(lid, GL_LINEAR_ATTENUATION, 0.12)
        return True

    @staticmethod
    def _end_lighting():
        for i in range(8):
            glDisable(GL_LIGHT0 + i)
        glDisable(GL_COLOR_MATERIAL)
        glDisable(GL_NORMALIZE)
        glDisable(GL_LIGHTING)

    @staticmethod
    def _draw_grass(scene, atmosphere):
        """Draw lightweight crossed grass blades on area tiles when Grass_Density > 0."""
        density = min(1.0, max(0.0, float(atmosphere.get('grass_density', 0.0) or 0.0)))
        if density <= 0.0:
            return
        quad_size = max(0.2, min(2.0, float(atmosphere.get('grass_quad_size', 0.5) or 0.5)))
        r, g, b = atmosphere.get('grass_diffuse', (0.28, 0.52, 0.22))
        blades_per_tile = max(1, min(6, int(round(density * 5))))
        glDisable(GL_TEXTURE_2D)
        glColor3f(float(r), float(g), float(b))
        glBegin(GL_LINES)
        for tile in (getattr(scene, 'tiles', ()) or ())[:256]:
            cx, cy, cz = tile.centre
            for i in range(blades_per_tile):
                h1 = ((tile.x * 73856093) ^ (tile.y * 19349663) ^ (i * 83492791)) & 0xFFFF
                h2 = ((tile.x * 2654435761) ^ (tile.y * 1597334677) ^ (i * 2246822519)) & 0xFFFF
                ox = ((h1 / 65535.0) - 0.5) * 8.0
                oy = ((h2 / 65535.0) - 0.5) * 8.0
                bx, by = cx + ox, cy + oy
                glVertex3f(bx, by, cz)
                glVertex3f(bx + quad_size * 0.2, by, cz + quad_size)
                glVertex3f(bx, by, cz)
                glVertex3f(bx, by + quad_size * 0.2, cz + quad_size * 0.9)
        glEnd()

    @staticmethod
    def _draw_weather(scene, camera, atmosphere, anim_time=0.0):
        """Draw deterministic rain streaks or snow flakes around the camera target."""
        rain = int(atmosphere.get('chance_rain', 0) or 0)
        snow = int(atmosphere.get('chance_snow', 0) or 0)
        if rain <= 0 and snow <= 0:
            return
        tx = float(getattr(camera, 'target_x', 0.0))
        ty = float(getattr(camera, 'target_y', 0.0))
        tz = float(getattr(camera, 'target_z', 0.0))
        is_snow = snow > rain
        count = min(220, max(40, int(max(rain, snow) * 2)))
        radius = 25.0
        height = 20.0
        glDisable(GL_TEXTURE_2D)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        if is_snow:
            glPointSize(3.0)
            glColor4f(0.92, 0.96, 1.0, 0.78)
            glBegin(GL_POINTS)
            for i in range(count):
                hx = ((i * 73856093) & 0xFFFF) / 65535.0
                hy = ((i * 19349663) & 0xFFFF) / 65535.0
                hz = ((i * 83492791) & 0xFFFF) / 65535.0
                px = tx + (hx - 0.5) * 2.0 * radius + math.sin(anim_time + i) * 0.6
                py = ty + (hy - 0.5) * 2.0 * radius + math.cos(anim_time + i) * 0.6
                pz = tz + ((hz * height - anim_time * 3.0) % height)
                glVertex3f(px, py, pz)
            glEnd()
        else:
            glColor4f(0.70, 0.80, 0.95, 0.55)
            glBegin(GL_LINES)
            for i in range(count):
                hx = ((i * 73856093) & 0xFFFF) / 65535.0
                hy = ((i * 19349663) & 0xFFFF) / 65535.0
                hz = ((i * 83492791) & 0xFFFF) / 65535.0
                px = tx + (hx - 0.5) * 2.0 * radius
                py = ty + (hy - 0.5) * 2.0 * radius
                pz = tz + ((hz * height - anim_time * 16.0) % height)
                glVertex3f(px, py, pz)
                glVertex3f(px + 0.15, py, pz - 1.2)
            glEnd()
        glDisable(GL_BLEND)

    @staticmethod
    def _draw_emitters(emitters, instance, camera, anim_time=0.0):
        """Draw deterministic billboard particles for MDL VFX emitters."""
        if not emitters:
            return
        from .model_animation import simulate_emitter_particles
        glDisable(GL_TEXTURE_2D)
        glEnable(GL_BLEND)
        glDepthMask(GL_FALSE)
        glPushMatrix()
        glTranslatef(instance.x, instance.y, instance.z)
        glRotatef(instance.bearing, 0.0, 0.0, 1.0)
        for spec in emitters:
            if str(spec.blend).lower() == 'lighten':
                glBlendFunc(GL_SRC_ALPHA, GL_ONE)
            else:
                glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            particles = simulate_emitter_particles(spec, anim_time=anim_time)
            glBegin(GL_QUADS)
            for px, py, pz, size, r, g, b, alpha in particles:
                if alpha <= 0.01:
                    continue
                hs = size * 0.5
                glColor4f(float(r), float(g), float(b), float(alpha))
                glVertex3f(px - hs, py, pz - hs)
                glVertex3f(px + hs, py, pz - hs)
                glVertex3f(px + hs, py, pz + hs)
                glVertex3f(px - hs, py, pz + hs)
            glEnd()
        glPopMatrix()
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)

    @staticmethod
    def _draw_walkmesh(triangles):
        glDisable(GL_TEXTURE_2D)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDepthMask(GL_FALSE)
        z_off = 0.08
        glBegin(GL_TRIANGLES)
        for tri in triangles:
            if tri.walkable:
                glColor4f(0.15, 0.85, 0.30, 0.32)
            else:
                glColor4f(0.90, 0.20, 0.20, 0.35)
            glVertex3f(tri.v0[0], tri.v0[1], tri.v0[2] + z_off)
            glVertex3f(tri.v1[0], tri.v1[1], tri.v1[2] + z_off)
            glVertex3f(tri.v2[0], tri.v2[1], tri.v2[2] + z_off)
        glEnd()
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)

    @staticmethod
    def _draw_projected_shadows(instances, atmosphere=None):
        """Render soft translucent ground shadow discs under placed scene objects."""
        if not instances:
            return
        is_night = bool(atmosphere and atmosphere.get('lighting_mode') == 'night')
        ox_off, oy_off = (0.35, 0.35) if is_night else (-0.30, -0.25)
        alpha = 0.22 if is_night else 0.30
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDepthMask(GL_FALSE)
        glColor4f(0.02, 0.02, 0.05, alpha)
        segs = 14
        for inst in instances:
            if inst.object_index is None:
                continue
            sx = float(getattr(inst, 'vt_scale', (1.0, 1.0, 1.0))[0] or 1.0)
            r = 0.65 * max(0.3, sx)
            cx, cy, cz = inst.x + ox_off, inst.y + oy_off, inst.z + 0.04
            glBegin(GL_TRIANGLE_FAN)
            glVertex3f(cx, cy, cz)
            for i in range(segs + 1):
                a = 2.0 * math.pi * i / segs
                glVertex3f(cx + r * math.cos(a), cy + r * math.sin(a), cz)
            glEnd()
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)

    @staticmethod
    def _draw_circle_xy(cx, cy, cz, radius, segments=28):
        if radius <= 0.0:
            return
        glBegin(GL_LINE_LOOP)
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            glVertex3f(cx + radius * math.cos(ang), cy + radius * math.sin(ang), cz)
        glEnd()

    def _draw_overlays(self, overlays):
        glDisable(GL_TEXTURE_2D)
        # Sound radii (UTS)
        for sx, sy, sz, min_d, max_d in overlays.get('sound_radii') or ():
            glColor3f(0.25, 0.85, 1.0)
            self._draw_circle_xy(sx, sy, sz + 0.15, float(max_d))
            if min_d > 0.0:
                glColor3f(0.65, 0.95, 1.0)
                self._draw_circle_xy(sx, sy, sz + 0.16, float(min_d))

        # Waypoint patrol paths
        for path_pts in overlays.get('waypoint_paths') or ():
            if len(path_pts) < 2:
                continue
            glColor3f(1.0, 0.80, 0.15)
            glBegin(GL_LINE_STRIP)
            for px, py, pz in path_pts:
                glVertex3f(float(px), float(py), float(pz) + 0.25)
            glEnd()

        # Tile light source markers (glowing diamond + radius ring)
        for lx, ly, lz, lr, lg, lb, radius in (overlays.get('tile_lights') or ()):
            glColor3f(float(lr), float(lg), float(lb))
            s = 0.45
            glBegin(GL_LINES)
            glVertex3f(lx - s, ly, lz); glVertex3f(lx + s, ly, lz)
            glVertex3f(lx, ly - s, lz); glVertex3f(lx, ly + s, lz)
            glVertex3f(lx, ly, lz - s); glVertex3f(lx, ly, lz + s)
            glEnd()
            self._draw_circle_xy(lx, ly, max(0.15, lz - 3.0), float(radius or 4.5), segments=24)

        # Starting location beacon
        start_loc = overlays.get('start_location')
        if start_loc is not None:
            sx, sy, sz = start_loc
            glColor3f(0.15, 1.0, 0.35)
            self._draw_circle_xy(sx, sy, sz + 0.18, 0.9)
            glBegin(GL_LINES)
            glVertex3f(sx, sy, sz + 0.18)
            glVertex3f(sx, sy, sz + 3.2)
            glEnd()

        # Multi-select highlight rings
        for ox, oy, oz in overlays.get('selected_objects') or ():
            glColor3f(1.0, 0.95, 0.20)
            self._draw_circle_xy(ox, oy, oz + 0.14, 0.85)

        # Tile grid (10x10m)
        grid = overlays.get('grid')
        if grid:
            gw = int(grid.get('width', 0))
            gh = int(grid.get('height', 0))
            gz = float(grid.get('z', 0.06))
            if gw > 0 and gh > 0:
                glEnable(GL_BLEND)
                glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
                glColor4f(0.85, 0.90, 1.0, 0.35)
                glBegin(GL_LINES)
                for ix in range(gw + 1):
                    x = ix * TILE_SIZE
                    glVertex3f(x, 0.0, gz)
                    glVertex3f(x, gh * TILE_SIZE, gz)
                for iy in range(gh + 1):
                    y = iy * TILE_SIZE
                    glVertex3f(0.0, y, gz)
                    glVertex3f(gw * TILE_SIZE, y, gz)
                glEnd()
                glDisable(GL_BLEND)

        # Selected tile white border highlight (brighter/thicker when Grid is on)
        sel_tile = overlays.get('selected_tile')
        if sel_tile:
            gx = int(sel_tile.get('gx', 0))
            gy = int(sel_tile.get('gy', 0))
            tz = float(sel_tile.get('z', 0.08))
            grid_on = bool(sel_tile.get('grid_on', False))
            x0, x1 = gx * TILE_SIZE, (gx + 1) * TILE_SIZE
            y0, y1 = gy * TILE_SIZE, (gy + 1) * TILE_SIZE
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glLineWidth(2.8 if grid_on else 2.0)
            glColor4f(1.0, 1.0, 1.0, 1.0 if grid_on else 0.9)
            glBegin(GL_LINE_LOOP)
            glVertex3f(x0, y0, tz)
            glVertex3f(x1, y0, tz)
            glVertex3f(x1, y1, tz)
            glVertex3f(x0, y1, tz)
            glEnd()
            glLineWidth(1.0)
            glDisable(GL_BLEND)

        # Interactive Set Start preview beacon under cursor
        start_prev = overlays.get('start_preview')
        if start_prev is not None:
            sx, sy, sz = start_prev
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glColor4f(0.20, 1.0, 0.75, 0.9)
            self._draw_circle_xy(sx, sy, sz + 0.20, 1.1)
            self._draw_circle_xy(sx, sy, sz + 0.20, 0.45)
            glBegin(GL_LINES)
            glVertex3f(sx, sy, sz + 0.20)
            glVertex3f(sx, sy, sz + 3.6)
            glVertex3f(sx, sy, sz + 3.6)
            glVertex3f(sx + 0.7, sy, sz + 2.8)
            glVertex3f(sx, sy, sz + 3.6)
            glVertex3f(sx - 0.7, sy, sz + 2.8)
            glEnd()
            glDisable(GL_BLEND)

        # Polygon vertex handles for selected Trigger/Encounter
        poly_verts = overlays.get('polygon_vertices')
        if poly_verts:
            for (vx, vy, vz), active in poly_verts:
                r = 0.45 if active else 0.30
                if active:
                    glColor3f(1.0, 0.35, 0.15)
                else:
                    glColor3f(1.0, 0.92, 0.20)
                glBegin(GL_LINE_LOOP)
                glVertex3f(vx - r, vy, vz + 0.25)
                glVertex3f(vx, vy + r, vz + 0.25)
                glVertex3f(vx + r, vy, vz + 0.25)
                glVertex3f(vx, vy - r, vz + 0.25)
                glEnd()

        # 3D Transform Gizmo (Move / Rotate / Scale)
        gizmo = overlays.get('gizmo')
        if gizmo:
            self._draw_gizmo(gizmo)

        # 2D Marquee selection rectangle in screen space
        marquee = overlays.get('marquee')
        if marquee is not None:
            self._draw_marquee(*marquee)

    def _draw_gizmo(self, gizmo):
        mode = gizmo.get('mode')
        origin = gizmo.get('origin')
        if not mode or not origin:
            return
        style = gizmo.get('style', 'classic')
        ox, oy, oz = (float(origin[0]), float(origin[1]), float(origin[2]))
        size = float(gizmo.get('size', 2.5))
        active = gizmo.get('active_axis')
        basis = gizmo.get('basis') or (
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        )
        ux, uy, uz = basis

        def _draw_ring(u, v, center_z_off=0.0, segments=36):
            glBegin(GL_LINE_LOOP)
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                ca = math.cos(a) * size
                sa = math.sin(a) * size
                glVertex3f(
                    ox + u[0] * ca + v[0] * sa,
                    oy + u[1] * ca + v[1] * sa,
                    oz + center_z_off + u[2] * ca + v[2] * sa,
                )
            glEnd()

        glDisable(GL_DEPTH_TEST)
        glLineWidth(2.5)
        if mode == 'move' or (mode == 'scale' and style == 'visual_transform'):
            axes = (
                ('x', (1.0, 0.25, 0.25), (ux[0] * size, ux[1] * size, ux[2] * size)),
                ('y', (0.25, 1.0, 0.35), (uy[0] * size, uy[1] * size, uy[2] * size)),
                ('z', (0.30, 0.60, 1.0), (uz[0] * size, uz[1] * size, uz[2] * size)),
            )
            for axis_name, col, (dx, dy, dz) in axes:
                glColor3f(1.0, 1.0, 0.35) if active == axis_name else glColor3f(*col)
                glBegin(GL_LINES)
                glVertex3f(ox, oy, oz)
                glVertex3f(ox + dx, oy + dy, oz + dz)
                glEnd()
                tip = 0.22 * (size / 2.5)
                tx, ty, tz = ox + dx, oy + dy, oz + dz
                glBegin(GL_LINES)
                glVertex3f(tx - ux[0] * tip, ty - ux[1] * tip, tz - ux[2] * tip)
                glVertex3f(tx + ux[0] * tip, ty + ux[1] * tip, tz + ux[2] * tip)
                glVertex3f(tx - uy[0] * tip, ty - uy[1] * tip, tz - uy[2] * tip)
                glVertex3f(tx + uy[0] * tip, ty + uy[1] * tip, tz + uy[2] * tip)
                glVertex3f(tx - uz[0] * tip, ty - uz[1] * tip, tz - uz[2] * tip)
                glVertex3f(tx + uz[0] * tip, ty + uz[1] * tip, tz + uz[2] * tip)
                glEnd()
        elif mode == 'scale' and style == 'classic':
            # Classic uniform scale: single diagonal handle + central diamond
            glColor3f(1.0, 1.0, 0.35) if active == 'uniform' else glColor3f(0.95, 0.78, 0.25)
            d = size * 0.65
            glBegin(GL_LINES)
            glVertex3f(ox, oy, oz)
            glVertex3f(ox + d, oy + d, oz + d)
            glEnd()
            tip = 0.30 * (size / 2.5)
            for cx, cy, cz in ((ox, oy, oz), (ox + d, oy + d, oz + d)):
                glBegin(GL_LINES)
                glVertex3f(cx - tip, cy, cz); glVertex3f(cx + tip, cy, cz)
                glVertex3f(cx, cy - tip, cz); glVertex3f(cx, cy + tip, cz)
                glVertex3f(cx, cy, cz - tip); glVertex3f(cx, cy, cz + tip)
                glEnd()
        elif mode == 'rotate' and style == 'visual_transform':
            # 3-axis rotation rings: rz (XY blue), rx (YZ red), ry (XZ green)
            glColor3f(1.0, 1.0, 0.35) if active == 'rz' else glColor3f(0.30, 0.60, 1.0)
            _draw_ring(ux, uy, center_z_off=0.15)
            glColor3f(1.0, 1.0, 0.35) if active == 'rx' else glColor3f(1.0, 0.25, 0.25)
            _draw_ring(uy, uz, center_z_off=0.15)
            glColor3f(1.0, 1.0, 0.35) if active == 'ry' else glColor3f(0.25, 1.0, 0.35)
            _draw_ring(uz, ux, center_z_off=0.15)
        elif mode == 'rotate':
            # Classic single Z-axis rotation ring
            glColor3f(1.0, 1.0, 0.35) if active == 'ring' else glColor3f(0.35, 0.80, 1.0)
            _draw_ring(ux, uy, center_z_off=0.15)
        glLineWidth(1.0)
        glEnable(GL_DEPTH_TEST)

    @staticmethod
    def _draw_marquee(x0, y0, x1, y1, width, height):
        if width <= 0 or height <= 0:
            return
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_TEXTURE_2D)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)

        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glOrtho(0.0, float(width), float(height), 0.0, -1.0, 1.0)
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()

        left, right = min(x0, x1), max(x0, x1)
        top, bottom = min(y0, y1), max(y0, y1)
        glColor4f(0.25, 0.65, 1.0, 0.18)
        glBegin(GL_QUADS)
        glVertex3f(left, top, 0.0)
        glVertex3f(right, top, 0.0)
        glVertex3f(right, bottom, 0.0)
        glVertex3f(left, bottom, 0.0)
        glEnd()

        glColor4f(0.40, 0.80, 1.0, 0.90)
        glBegin(GL_LINE_LOOP)
        glVertex3f(left, top, 0.0)
        glVertex3f(right, top, 0.0)
        glVertex3f(right, bottom, 0.0)
        glVertex3f(left, bottom, 0.0)
        glEnd()

        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glDisable(GL_BLEND)
        glEnable(GL_DEPTH_TEST)

    @staticmethod
    def _draw_draft_polygon(points):
        glDisable(GL_TEXTURE_2D)
        glColor3f(1.0, 0.92, 0.25)
        mode = GL_LINE_LOOP if len(points) >= 3 else GL_LINE_STRIP
        glBegin(mode)
        for px, py, pz in points:
            glVertex3f(float(px), float(py), float(pz) + 0.2)
        glEnd()

    def pick(self, scene, camera, x, y, width, height, models=False,
             hidden_categories=None, tilefade=False):
        """Return ``('tile'|'object', index)`` under a top-left pixel."""
        hidden_cats = set(hidden_categories or ())
        if scene is None or scene.is_empty or width <= 0 or height <= 0:
            return None
        viewport = np.array([0, 0, width, height], dtype=np.int32)
        buffer = np.empty(PICK_BUFFER_SIZE, dtype=np.uint32)

        glSelectBuffer(buffer.size, buffer)
        glRenderMode(GL_SELECT)
        glInitNames()
        glPushName(0)

        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        gluPickMatrix(
            float(x), float(height - y), PICK_SQUARE, PICK_SQUARE, viewport,
        )
        self._projection(camera, width, height)

        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        self._look_at(camera)

        glDisable(GL_TEXTURE_2D)
        self._draw_tiles(scene, picking=True)
        model_backed_objects = set()
        if models:
            model_backed_objects = self._draw_models(
                scene, textures=False, picking=True, camera=camera,
                width=width, height=height,
                hidden_categories=hidden_cats, tilefade=tilefade,
            )
        aspect = max(1, width) / max(1, height)
        self._draw_objects(
            scene, picking=True, skip=model_backed_objects,
            camera=camera, aspect=aspect,
            hidden_categories=hidden_cats,
        )

        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glPopMatrix()

        hits = glRenderMode(GL_RENDER)
        # PyOpenGL returns a list of GLSelectRecord objects, while some older
        # bindings return the raw hit count. The buffer is valid in both cases.
        if isinstance(hits, (list, tuple, np.ndarray)):
            hits = len(hits)
        if hits < 0:
            return None
        return parse_selection_hits(
            buffer, hits, len(scene.tiles), len(scene.objects),
        )

    def destroy(self):
        """Release GL textures and buffers; call with the context current."""
        textures = [texture for texture in self._textures.values() if texture]
        if textures:
            glDeleteTextures(textures)
        self._textures.clear()
        self._texture_alpha.clear()
        buffers = []
        for uploaded in self._model_cache.values():
            if uploaded is None:
                continue
            for mesh in uploaded.meshes:
                buffers.extend((mesh.vertices, mesh.normals,
                                mesh.texcoords, mesh.indices))
        if buffers:
            glDeleteBuffers(len(buffers), buffers)
        self._model_cache.clear()
        self._node_cache.clear()
        self._proxy_cache.clear()

    def _setup_camera(self, camera, width, height):
        self.resize(width, height)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        self._projection(camera, width, height)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        self._look_at(camera)

    @staticmethod
    def _projection(camera, width, height):
        min_x, min_y, max_x, max_y = getattr(
            camera, 'bounds', (0.0, 0.0, TILE_SIZE, TILE_SIZE),
        )
        extent = max(max_x - min_x, max_y - min_y, TILE_SIZE)
        near = max(0.1, getattr(camera, 'min_distance', TILE_SIZE) * 0.01)
        far = getattr(camera, 'max_distance', 1000.0) + extent * 2.0
        aspect = float(width) / max(1, height)
        if getattr(camera, 'orthographic', False):
            half_h = float(getattr(camera, 'distance', 100.0)) * math.tan(math.radians(DEFAULT_FOV * 0.5))
            half_w = half_h * aspect
            glOrtho(-half_w, half_w, -half_h, half_h, -far, far)
        else:
            gluPerspective(DEFAULT_FOV, aspect, near, far)

    @staticmethod
    def _look_at(camera):
        eye = camera.eye()
        up = camera.up()
        gluLookAt(
            eye[0], eye[1], eye[2],
            camera.target_x, camera.target_y, camera.target_z,
            up[0], up[1], up[2],
        )

    def _texture(self, resref, allow_blank=False):
        key = (resref, allow_blank)
        if key in self._textures:
            return self._textures[key]
        image = None
        if (isinstance(resref, tuple) and len(resref) == 3
                and resref[0] == 'plt'):
            image = self.texture_cache.get_plt(resref[1], resref[2])
            if image is None:
                image = self.texture_cache.get(
                    resref[1], allow_blank=allow_blank,
                )
        else:
            image = self.texture_cache.get(resref, allow_blank=allow_blank)
        texture = 0
        has_alpha = False
        if image is not None:
            # TGA rows run top-to-bottom, GL texture rows run bottom-to-top.
            # Flip on upload so authored V coordinates sample the same pixels
            # as the game and the legacy GL viewer.
            rgba_image = image.convert('RGBA').transpose(
                Image.Transpose.FLIP_TOP_BOTTOM
            )
            rgba = np.frombuffer(rgba_image.tobytes(), dtype=np.uint8)
            has_alpha = bool(np.any(rgba[3::4] < 255))
            generated = glGenTextures(1)
            texture = int(generated[0]) if hasattr(generated, '__len__') else int(generated)
            glBindTexture(GL_TEXTURE_2D, texture)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT)
            glTexImage2D(
                GL_TEXTURE_2D, 0, GL_RGBA, image.width, image.height, 0,
                GL_RGBA, GL_UNSIGNED_BYTE, rgba,
            )
            glBindTexture(GL_TEXTURE_2D, 0)
        self._textures[key] = texture
        self._texture_alpha[key] = has_alpha
        return texture

    @staticmethod
    def _buffer_id(generated):
        return int(generated[0]) if hasattr(generated, '__len__') else int(generated)

    def _upload_model(self, prepared):
        uploaded = UploadedModel(bounds=prepared.bounds)
        for mesh in prepared.meshes:
            vertices = self._buffer_id(glGenBuffers(1))
            glBindBuffer(GL_ARRAY_BUFFER, vertices)
            glBufferData(GL_ARRAY_BUFFER, mesh.vertices, GL_STATIC_DRAW)

            normals = self._buffer_id(glGenBuffers(1))
            glBindBuffer(GL_ARRAY_BUFFER, normals)
            glBufferData(GL_ARRAY_BUFFER, mesh.normals, GL_STATIC_DRAW)

            texcoords = self._buffer_id(glGenBuffers(1))
            glBindBuffer(GL_ARRAY_BUFFER, texcoords)
            glBufferData(GL_ARRAY_BUFFER, mesh.uvs, GL_STATIC_DRAW)

            indices = self._buffer_id(glGenBuffers(1))
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, indices)
            glBufferData(GL_ELEMENT_ARRAY_BUFFER, mesh.indices, GL_STATIC_DRAW)
            lower = mesh.vertices.min(axis=0)
            upper = mesh.vertices.max(axis=0)
            uploaded.meshes.append(UploadedMesh(
                mesh, vertices, normals, texcoords, indices,
                tuple(float(value) for value in (lower + upper) * 0.5),
            ))
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0)
        return uploaded

    @staticmethod
    def _model_key(resref):
        return str(resref or '').rstrip('\0').strip().casefold()

    def _uploaded_model(self, resref):
        key = self._model_key(resref)
        if not key:
            return None
        if key in self._model_cache:
            return self._model_cache[key]

        uploaded = None
        try:
            get_prepared = getattr(self.models, 'get_prepared', None)
            if get_prepared is not None:
                prepared = get_prepared(key)
            else:
                prepared = prepare_model(self.models.get(key))
            if not prepared.is_empty:
                uploaded = self._upload_model(prepared)
        except Exception:
            logger.warning('could not prepare model %s', key, exc_info=True)
        self._model_cache[key] = uploaded
        return uploaded

    def _model_proxy(self, resref):
        """Return the cached effect-volume metadata for *resref*, if any."""
        key = self._model_key(resref)
        if not key:
            return None
        if key not in self._proxy_cache:
            proxy = None
            try:
                proxy = model_proxy(self.models.get(key))
            except Exception:
                logger.warning('could not build proxy for %s', key, exc_info=True)
            self._proxy_cache[key] = proxy
        return self._proxy_cache[key]

    @staticmethod
    def _bounds_centre_radius(bounds):
        lower = np.asarray(bounds[:3], dtype=np.float64)
        upper = np.asarray(bounds[3:], dtype=np.float64)
        centre = (lower + upper) * 0.5
        return (
            tuple(float(value) for value in centre),
            float(np.linalg.norm(upper - centre)),
        )

    @staticmethod
    def _draw_volume_box(bounds, colour, picking=False):
        """Draw a translucent editor volume with bright edges."""
        x0, y0, z0, x1, y1, z1 = bounds
        z0 += 0.02
        z1 = max(z1, z0 + 0.02)
        faces = (
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)),
            ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)),
            ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)),
            ((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)),
            ((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)),
            ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
        )
        edges = (
            ((x0, y0, z0), (x1, y0, z0)), ((x1, y0, z0), (x1, y1, z0)),
            ((x1, y1, z0), (x0, y1, z0)), ((x0, y1, z0), (x0, y0, z0)),
            ((x0, y0, z1), (x1, y0, z1)), ((x1, y0, z1), (x1, y1, z1)),
            ((x1, y1, z1), (x0, y1, z1)), ((x0, y1, z1), (x0, y0, z1)),
            ((x0, y0, z0), (x0, y0, z1)), ((x1, y0, z0), (x1, y0, z1)),
            ((x1, y1, z0), (x1, y1, z1)), ((x0, y1, z0), (x0, y1, z1)),
        )

        blend_was_enabled = bool(glIsEnabled(GL_BLEND))
        depth_was_enabled = bool(glGetBoolean(GL_DEPTH_WRITEMASK))
        if picking:
            glColor3fv(colour)
            glBegin(GL_QUADS)
            for face in faces:
                for vertex in face:
                    glVertex3f(*vertex)
            glEnd()
            return
        try:
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glDepthMask(GL_FALSE)
            glColor4f(*colour, 0.16)
            glBegin(GL_QUADS)
            for face in faces:
                for vertex in face:
                    glVertex3f(*vertex)
            glEnd()
            glColor4f(*shade(colour, 1.0), 0.85)
            glBegin(GL_LINES)
            for start, end in edges:
                glVertex3f(*start)
                glVertex3f(*end)
            glEnd()
        finally:
            glDepthMask(GL_TRUE if depth_was_enabled else GL_FALSE)
            if not blend_was_enabled:
                glDisable(GL_BLEND)

    @classmethod
    def _draw_prism(cls, points, bounds, colour, picking=False):
        """Draw an extruded trigger/encounter polygon as a translucent prism."""
        if len(points) < 3:
            return
        top = bounds[5]
        sides = []
        for index, point in enumerate(points):
            following = points[(index + 1) % len(points)]
            x0, y0, z0 = point
            x1, y1, z1 = following
            sides.append((
                (x0, y0, z0), (x1, y1, z1),
                (x1, y1, top), (x0, y0, top),
            ))
        triangles = triangulate_footprint(points)

        if picking:
            glColor3fv(colour)
            glBegin(GL_QUADS)
            for face in sides:
                for vertex in face:
                    glVertex3f(*vertex)
            glEnd()
            if triangles:
                glBegin(GL_TRIANGLES)
                for first, second, third in triangles:
                    for index in (first, second, third):
                        x, y, _ = points[index]
                        glVertex3f(x, y, top)
                glEnd()
            return

        blend_was_enabled = bool(glIsEnabled(GL_BLEND))
        depth_was_enabled = bool(glGetBoolean(GL_DEPTH_WRITEMASK))
        try:
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glDepthMask(GL_FALSE)
            glColor4f(*colour, 0.14)
            glBegin(GL_QUADS)
            for face in sides:
                for vertex in face:
                    glVertex3f(*vertex)
            glEnd()
            if triangles:
                glColor4f(*colour, 0.10)
                glBegin(GL_TRIANGLES)
                for first, second, third in triangles:
                    for index in (first, second, third):
                        x, y, _ = points[index]
                        glVertex3f(x, y, top)
                glEnd()
            glColor4f(*shade(colour, 1.0), 0.9)
            glBegin(GL_LINE_LOOP)
            for x, y, z in points:
                glVertex3f(x, y, z + 0.04)
            glEnd()
            glBegin(GL_LINE_LOOP)
            for x, y, _ in points:
                glVertex3f(x, y, top + 0.04)
            glEnd()
            glBegin(GL_LINES)
            for x, y, z in points:
                glVertex3f(x, y, z + 0.04)
                glVertex3f(x, y, top + 0.04)
            glEnd()
        finally:
            glDepthMask(GL_TRUE if depth_was_enabled else GL_FALSE)
            if not blend_was_enabled:
                glDisable(GL_BLEND)

    def _skeleton_transform(self, base_resref, node_name):
        """Return the world matrix of *node_name* on a creature skeleton."""
        key = self._model_key(base_resref)
        node = str(node_name or '').strip().casefold()
        if not key or not node:
            return None
        if key not in self._node_cache:
            matrices = {}
            try:
                matrices = node_world_matrices(self.models.get(key))
            except Exception:
                logger.warning('could not read skeleton %s', key, exc_info=True)
            self._node_cache[key] = matrices
        return self._node_cache[key].get(node)

    def _uploaded_part_model(self, instance):
        """Upload a body part pre-transformed onto its skeleton attachment."""
        base = getattr(instance, 'base_resref', None)
        node = getattr(instance, 'attach_node', None)
        if not base or not node:
            return self._uploaded_model(instance.resref)

        transform = self._skeleton_transform(base, node)
        if transform is None:
            return None

        palette = tuple(getattr(instance, 'palette', ()) or ())
        key = (
            'part', self._model_key(base), self._model_key(instance.resref),
            str(node).strip().casefold(), palette,
        )
        if key in self._model_cache:
            return self._model_cache[key]

        uploaded = None
        try:
            model = self.models.get(self._model_key(instance.resref))
            prepared = prepare_model(model, transform)
            if not prepared.is_empty:
                if palette:
                    for mesh in getattr(prepared, 'meshes', ()):
                        if mesh.texture:
                            mesh.texture = ('plt', mesh.texture, palette)
                uploaded = self._upload_model(prepared)
        except Exception:
            logger.warning(
                'could not prepare part model %s for %s',
                instance.resref, base, exc_info=True,
            )
        self._model_cache[key] = uploaded
        return uploaded

    def _uploaded_instance_model(self, instance):
        """Upload the model for *instance*, attaching creature body parts."""
        if getattr(instance, 'base_resref', None) and getattr(
                instance, 'attach_node', None):
            return self._uploaded_part_model(instance)
        return self._uploaded_model(instance.resref)

    def _mesh_transparency(self, item, textures=True):
        """Return ``(is_transparent, texture_id)`` for one uploaded mesh."""
        mesh = item.mesh
        texture = self._texture(
            mesh.texture, allow_blank=True,
        ) if textures and mesh.texture else 0
        texture_alpha = bool(
            texture and self._texture_alpha.get((mesh.texture, True), False)
        )
        return (mesh.alpha < 1.0 or texture_alpha or is_water_mesh(item)), texture

    def _draw_uploaded_meshes(self, draws):
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_NORMAL_ARRAY)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        blend_was_enabled = bool(glIsEnabled(GL_BLEND))
        depth_mask_was_enabled = bool(glGetBoolean(GL_DEPTH_WRITEMASK))
        lighting_was_enabled = bool(glIsEnabled(GL_LIGHTING))
        fallback_lighting_on = False
        try:
            for transparent, item, texture in draws:
                mesh = item.mesh
                if texture:
                    if fallback_lighting_on:
                        glDisable(GL_LIGHT0)
                        glDisable(GL_COLOR_MATERIAL)
                        glDisable(GL_NORMALIZE)
                        glDisable(GL_LIGHTING)
                        fallback_lighting_on = False
                    glEnable(GL_TEXTURE_2D)
                    glBindTexture(GL_TEXTURE_2D, texture)
                    glColor3f(1.0, 1.0, 1.0)
                else:
                    glDisable(GL_TEXTURE_2D)
                    glBindTexture(GL_TEXTURE_2D, 0)
                    glColor3fv(mesh.colour)
                    if not lighting_was_enabled and not fallback_lighting_on:
                        glEnable(GL_LIGHTING)
                        glEnable(GL_NORMALIZE)
                        glEnable(GL_COLOR_MATERIAL)
                        glColorMaterial(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE)
                        glEnable(GL_LIGHT0)
                        glLightfv(GL_LIGHT0, GL_AMBIENT, (0.30, 0.30, 0.32, 1.0))
                        glLightfv(GL_LIGHT0, GL_DIFFUSE, (0.85, 0.85, 0.82, 1.0))
                        glLightfv(GL_LIGHT0, GL_POSITION, (0.45, 0.55, 0.80, 0.0))
                        fallback_lighting_on = True

                if transparent:
                    glEnable(GL_BLEND)
                    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
                    glDepthMask(GL_FALSE)
                else:
                    glDisable(GL_BLEND)
                    glDepthMask(GL_TRUE)

                glBindBuffer(GL_ARRAY_BUFFER, item.vertices)
                glVertexPointer(3, GL_FLOAT, 0, None)
                glBindBuffer(GL_ARRAY_BUFFER, item.normals)
                glNormalPointer(GL_FLOAT, 0, None)
                glBindBuffer(GL_ARRAY_BUFFER, item.texcoords)
                glTexCoordPointer(2, GL_FLOAT, 0, None)
                glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, item.indices)
                glDrawElements(GL_TRIANGLES, item.index_count, GL_UNSIGNED_INT, None)
        finally:
            if fallback_lighting_on:
                glDisable(GL_LIGHT0)
                glDisable(GL_COLOR_MATERIAL)
                glDisable(GL_NORMALIZE)
                glDisable(GL_LIGHTING)
            glBindBuffer(GL_ARRAY_BUFFER, 0)
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0)
            glDisableClientState(GL_TEXTURE_COORD_ARRAY)
            glDisableClientState(GL_NORMAL_ARRAY)
            glDisableClientState(GL_VERTEX_ARRAY)
            glBindTexture(GL_TEXTURE_2D, 0)
            glDisable(GL_TEXTURE_2D)
            glDepthMask(GL_TRUE if depth_mask_was_enabled else GL_FALSE)
            if not blend_was_enabled:
                glDisable(GL_BLEND)

    def _draw_uploaded_model(self, uploaded, textures=True, items=None):
        """Draw one model instance, opaque meshes before transparent ones."""
        draws = []
        for item in (uploaded.meshes if items is None else items):
            transparent, texture = self._mesh_transparency(item, textures)
            draws.append((transparent, item, texture))
        draws.sort(key=lambda draw: draw[0])
        self._draw_uploaded_meshes(draws)

    @staticmethod
    def _sphere_visible(centre, radius, camera, aspect):
        """Conservative bounding-sphere test against the current view."""
        if camera is None or radius <= 0.0:
            return True
        eye = np.asarray(camera.eye(), dtype=np.float64)
        target = np.asarray(
            (camera.target_x, camera.target_y, camera.target_z), dtype=np.float64,
        )
        forward = target - eye
        distance = float(np.linalg.norm(forward))
        if distance < 1e-8:
            return True
        forward /= distance
        right = np.cross(forward, (0.0, 0.0, 1.0))
        right_norm = float(np.linalg.norm(right))
        right = right / right_norm if right_norm > 1e-8 else np.array((1.0, 0.0, 0.0))
        up = np.cross(right, forward)
        up_norm = float(np.linalg.norm(up))
        up = up / up_norm if up_norm > 1e-8 else np.array((0.0, 0.0, 1.0))

        offset = np.asarray(centre, dtype=np.float64) - eye
        depth = float(np.dot(offset, forward))
        if depth < -radius:
            return False
        half_height = math.tan(math.radians(DEFAULT_FOV) * 0.5) * max(depth, 0.1)
        half_width = half_height * aspect
        return (
            abs(float(np.dot(offset, right))) <= half_width + radius
            and abs(float(np.dot(offset, up))) <= half_height + radius
        )

    @classmethod
    def _instance_visible(cls, instance, uploaded, camera, aspect):
        """Test a model instance using its rotated world-space bounds."""
        angle = math.radians(instance.bearing)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        cx, cy, cz = uploaded.centre
        centre = (
            instance.x + cx * cos_a - cy * sin_a,
            instance.y + cx * sin_a + cy * cos_a,
            instance.z + cz,
        )
        return cls._sphere_visible(centre, uploaded.radius, camera, aspect)

    @classmethod
    def _instance_bounds_visible(cls, instance, bounds, camera, aspect):
        """Test an instance whose drawable geometry is a proxy AABB."""
        centre, radius = cls._bounds_centre_radius(bounds)
        angle = math.radians(instance.bearing)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        cx, cy, cz = centre
        world = (
            instance.x + cx * cos_a - cy * sin_a,
            instance.y + cx * sin_a + cy * cos_a,
            instance.z + cz,
        )
        return cls._sphere_visible(world, radius, camera, aspect)

    @staticmethod
    def _object_colour(scene, object_index, fallback=(0.35, 0.6, 1.0)):
        objects = getattr(scene, 'objects', ()) or ()
        try:
            return tuple(getattr(objects[object_index], 'colour', fallback))
        except (IndexError, KeyError, TypeError):
            return fallback

    @staticmethod
    def _covered_tile_indices(scene, instance, uploaded):
        """Tile centres covered by an instance's near-floor geometry."""
        angle = math.radians(instance.bearing)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        covered = set()
        for item in uploaded.meshes:
            vertices = item.mesh.vertices
            if len(vertices) < 3:
                continue
            lower = vertices.min(axis=0)
            upper = vertices.max(axis=0)
            span_x = float(upper[0] - lower[0])
            span_y = float(upper[1] - lower[1])
            if span_x * span_y < TILE_SIZE * TILE_SIZE * 0.5:
                continue
            if abs(float(lower[2])) > 1.0 or abs(float(upper[2])) > 1.0:
                continue
            xs = []
            ys = []
            for x in (lower[0], upper[0]):
                for y in (lower[1], upper[1]):
                    xs.append(instance.x + float(x) * cos_a - float(y) * sin_a)
                    ys.append(instance.y + float(x) * sin_a + float(y) * cos_a)
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            for tile_y in range(scene.height):
                centre_y = (tile_y + 0.5) * TILE_SIZE
                if not y0 <= centre_y <= y1:
                    continue
                for tile_x in range(scene.width):
                    centre_x = (tile_x + 0.5) * TILE_SIZE
                    if x0 <= centre_x <= x1:
                        covered.add(tile_y * scene.width + tile_x)
        return covered

    def _draw_models(self, scene, textures=True, camera=None, width=0, height=0,
                     picking=False, hidden_categories=None, tilefade=False):
        """Draw MDL instances; return object indices backed by a loaded model.

        Culled objects are still returned. Otherwise ``render()`` would treat
        an off-screen model as "no model" and draw its marker cube, which is
        not frustum-culled and pops into view at the screen edge. Objects whose
        MDL failed to load are absent, so their marker fallback remains.
        """
        hidden_cats = set(hidden_categories or ())
        instances = []
        scene_objects = getattr(scene, 'objects', ()) or ()
        for instance in getattr(scene, 'models', ()) or ():
            object_index = getattr(instance, 'object_index', None)
            if object_index is not None and hidden_cats:
                if 0 <= object_index < len(scene_objects):
                    obj_kind = getattr(scene_objects[object_index], 'kind', getattr(scene_objects[object_index], 'category', None))
                    if obj_kind in hidden_cats:
                        continue
            # Tile picking still uses the flat quads; only objects need names.
            if picking and object_index is None:
                continue
            if tilefade and object_index is None:
                res_l = str(getattr(instance, 'resref', '') or '').lower()
                if 'roof' in res_l or 'canopy' in res_l:
                    continue
            instances.append(instance)

        records = []
        for instance in instances:
            uploaded = self._uploaded_instance_model(instance)
            flags = None
            if uploaded is not None:
                flags = [
                    False if picking else self._mesh_transparency(
                        item, textures,
                    )[0]
                    for item in uploaded.meshes
                ]
            proxy = None
            object_index = getattr(instance, 'object_index', None)
            if (uploaded is None and object_index is not None
                    and not getattr(instance, 'base_resref', None)):
                proxy = self._model_proxy(instance.resref)
            records.append((instance, uploaded, flags, proxy))

        tile_records = [
            record for record in records
            if getattr(record[0], 'object_index', None) is None
        ]
        covered = set()
        for instance, uploaded, _flags, _proxy in tile_records:
            if uploaded is not None:
                covered.update(
                    self._covered_tile_indices(scene, instance, uploaded)
                )

        # Tile models frequently leave small gaps in their floor geometry. A
        # flat tile image under those gaps gives alpha decals something real to
        # blend over. Tiles already covered by 3D floors stay untouched, so
        # null meshes remain holes. Placed objects must not suppress backdrops.
        if textures and not picking and tile_records:
            backdrop = [
                index for index, tile in enumerate(getattr(scene, 'tiles', ()) or ())
                if index not in covered and tile.image_resref
                and self._texture(tile.image_resref)
            ]
            if backdrop:
                drawn_any = True
                glPushMatrix()
                glTranslatef(0.0, 0.0, -0.05)
                self._draw_tiles(scene, textures=True, indices=backdrop)
                glPopMatrix()

        if camera is not None and not picking:
            eye = np.asarray(camera.eye(), dtype=np.float64)
            target = np.asarray(
                (camera.target_x, camera.target_y, camera.target_z),
                dtype=np.float64,
            )
            forward = target - eye
            distance = float(np.linalg.norm(forward))
            forward = forward / distance if distance > 1e-8 else np.zeros(3)
        else:
            eye = np.zeros(3)
            forward = np.zeros(3)

        aspect = max(1, width) / max(1, height)
        tile_count = len(getattr(scene, 'tiles', ()) or ())
        model_backed_objects = set()
        drawn_any = False
        transparent_draws = []
        for instance, uploaded, flags, proxy in records:
            object_index = getattr(instance, 'object_index', None)
            if uploaded is None:
                if proxy is None:
                    continue
                if object_index is not None:
                    model_backed_objects.add(object_index)
                if not self._instance_bounds_visible(
                        instance, proxy.bounds, camera, aspect):
                    continue
                glPushMatrix()
                glTranslatef(instance.x, instance.y, instance.z)
                glRotatef(instance.bearing, 0.0, 0.0, 1.0)
                if picking and object_index is not None:
                    glLoadName(encode_pick_name(
                        'object', object_index, tile_count,
                    ))
                drawn_any = True
                self._draw_volume_box(
                    proxy.bounds,
                    self._object_colour(scene, object_index),
                    picking=picking,
                )
                glPopMatrix()
                continue
            if object_index is not None:
                model_backed_objects.add(object_index)
            if not self._instance_visible(instance, uploaded, camera, aspect):
                continue
            opaque = [
                item for item, is_transparent in zip(uploaded.meshes, flags)
                if not is_transparent
            ]
            if opaque:
                glPushMatrix()
                vtx, vty, vtz = getattr(instance, 'vt_translate', (0.0, 0.0, 0.0))
                glTranslatef(instance.x + vtx, instance.y + vty, instance.z + vtz)
                door_state = int(getattr(instance, 'door_state', 0) or 0)
                door_angle = 85.0 if door_state == 1 else (-85.0 if door_state == 2 else 0.0)
                vrx, vry, vrz = getattr(instance, 'vt_rotate', (0.0, 0.0, 0.0))
                glRotatef(instance.bearing + door_angle + vrz, 0.0, 0.0, 1.0)
                if abs(vry) > 1e-4:
                    glRotatef(vry, 0.0, 1.0, 0.0)
                if abs(vrx) > 1e-4:
                    glRotatef(vrx, 1.0, 0.0, 0.0)
                vsx, vsy, vsz = getattr(instance, 'vt_scale', (1.0, 1.0, 1.0))
                if abs(vsx - 1.0) > 1e-4 or abs(vsy - 1.0) > 1e-4 or abs(vsz - 1.0) > 1e-4:
                    glScalef(vsx, vsy, vsz)
                if picking and object_index is not None:
                    glLoadName(encode_pick_name(
                        'object', object_index, tile_count,
                    ))
                drawn_any = True
                self._draw_uploaded_model(
                    uploaded, textures=textures and not picking, items=opaque,
                )
                glPopMatrix()
                if door_state in (1, 2) and not picking:
                    glPushMatrix()
                    glTranslatef(instance.x, instance.y, instance.z)
                    glRotatef(instance.bearing, 0.0, 0.0, 1.0)
                    glDisable(GL_TEXTURE_2D)
                    glColor3f(0.95, 0.78, 0.32)
                    glBegin(GL_LINE_LOOP)
                    glVertex3f(-0.9, 0.0, 0.05)
                    glVertex3f(0.9, 0.0, 0.05)
                    glVertex3f(0.9, 0.0, 2.6)
                    glVertex3f(-0.9, 0.0, 2.6)
                    glEnd()
                    glPopMatrix()

            angle = math.radians(instance.bearing)
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            for item, is_transparent in zip(uploaded.meshes, flags):
                if not is_transparent:
                    continue
                cx, cy, cz = item.centre
                centre = np.asarray((
                    instance.x + cx * cos_a - cy * sin_a,
                    instance.y + cx * sin_a + cy * cos_a,
                    instance.z + cz,
                ), dtype=np.float64)
                depth = float(np.dot(centre - eye, forward))
                transparent_draws.append((
                    depth, instance, uploaded, item, object_index,
                ))

        # Transparent surfaces do not write depth, so their draw order decides
        # what blends over what. Sort every transparent mesh in the whole scene
        # back-to-front; otherwise overlapping water tiles change appearance
        # as the camera rotates.
        transparent_draws.sort(key=lambda draw: draw[0], reverse=True)
        for _, instance, uploaded, item, object_index in transparent_draws:
            glPushMatrix()
            glTranslatef(instance.x, instance.y, instance.z)
            glRotatef(instance.bearing, 0.0, 0.0, 1.0)
            if picking and object_index is not None:
                glLoadName(encode_pick_name(
                    'object', object_index, tile_count,
                ))
            drawn_any = True
            self._draw_uploaded_model(
                uploaded, textures=textures and not picking, items=[item],
            )
            glPopMatrix()
        if drawn_any:
            glBindTexture(GL_TEXTURE_2D, 0)
            glDisable(GL_TEXTURE_2D)
        return model_backed_objects

    def _draw_tiles(self, scene, picking=False, textures=True, indices=None):
        groups = {}
        selected = (
            enumerate(scene.tiles) if indices is None
            else ((index, scene.tiles[index]) for index in indices)
        )
        for index, tile in selected:
            key = tile.image_resref or ('colour', tile.colour)
            groups.setdefault(key, []).append((index, tile))

        for key, items in groups.items():
            texture = 0
            if textures and not picking and isinstance(key, str) and key:
                texture = self._texture(key)
            if texture:
                glEnable(GL_TEXTURE_2D)
                glBindTexture(GL_TEXTURE_2D, texture)
                glColor3f(1.0, 1.0, 1.0)
            else:
                glDisable(GL_TEXTURE_2D)
                glBindTexture(GL_TEXTURE_2D, 0)
                colour = key[1] if isinstance(key, tuple) else items[0][1].colour
                glColor3f(*colour)

            if picking:
                # glLoadName must be called outside glBegin/glEnd.
                for index, tile in items:
                    glLoadName(encode_pick_name(
                        'tile', index, len(scene.tiles),
                    ))
                    glBegin(GL_QUADS)
                    self._tile_quad(tile)
                    glEnd()
            else:
                glBegin(GL_QUADS)
                for _, tile in items:
                    self._tile_quad(tile)
                glEnd()

        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    @staticmethod
    def _tile_quad(tile):
        for (x, y, z), (u, v) in tile.textured_corners:
            glTexCoord2f(u, v)
            glVertex3f(x, y, z)

    def _draw_walls(self, scene):
        for tile in scene.tiles:
            if tile.z <= 0.0:
                continue
            glColor3fv(shade(tile.colour, 0.65))
            glBegin(GL_QUADS)
            for bottom_a, bottom_b, top_b, top_a in tile.wall_quads:
                for x, y, z in (bottom_a, bottom_b, top_b, top_a):
                    glVertex3f(x, y, z)
            glEnd()

    def _draw_objects(self, scene, picking=False, skip=None,
                      camera=None, aspect=1.0, hidden_categories=None):
        size = 1.0
        height = 2.0
        radius = math.hypot(size * 1.6, height * 0.5)
        skip = skip or set()
        hidden_cats = set(hidden_categories or ())
        glDisable(GL_TEXTURE_2D)
        for index, obj in enumerate(scene.objects):
            if index in skip:
                continue
            obj_kind = getattr(obj, 'kind', getattr(obj, 'category', None))
            if hidden_cats and obj_kind in hidden_cats:
                continue
            bounds = getattr(obj, 'volume_bounds', None)
            if bounds is not None:
                centre, bounds_radius = self._bounds_centre_radius(bounds)
                if not self._sphere_visible(
                        centre, bounds_radius, camera, aspect):
                    continue
                if picking:
                    glLoadName(encode_pick_name(
                        'object', index, len(scene.tiles),
                    ))
                self._draw_prism(
                    getattr(obj, 'footprint', ()), bounds, obj.colour,
                    picking=picking,
                )
                continue
            centre = (obj.x, obj.y, obj.z + height * 0.5)
            if not self._sphere_visible(centre, radius, camera, aspect):
                continue
            if picking:
                glLoadName(encode_pick_name(
                    'object', index, len(scene.tiles),
                ))
            self._draw_marker(obj, size, height, picking=picking)

    @staticmethod
    def _draw_marker(obj, size, height, picking=False):
        x0 = obj.x - size
        x1 = obj.x + size
        y0 = obj.y - size
        y1 = obj.y + size
        z0 = obj.z
        z1 = obj.z + height
        colour = obj.colour
        quads = (
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)),
            ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)),
            ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)),
            ((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)),
            ((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)),
            ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
        )

        if picking:
            glColor3fv(colour)
            glBegin(GL_QUADS)
            for quad in quads:
                for x, y, z in quad:
                    glVertex3f(x, y, z)
            glEnd()
            return

        blend_was_enabled = bool(glIsEnabled(GL_BLEND))
        depth_was_enabled = bool(glGetBoolean(GL_DEPTH_WRITEMASK))
        try:
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glDepthMask(GL_FALSE)
            glColor4f(*colour, 0.25)
            glBegin(GL_QUADS)
            for quad in quads:
                for x, y, z in quad:
                    glVertex3f(x, y, z)
            glEnd()

            glLineWidth(1.0)
            glColor4f(*colour, 0.9)
            glBegin(GL_LINES)
            for a, b in (
                # bottom edges
                ((x0, y0, z0), (x1, y0, z0)),
                ((x1, y0, z0), (x1, y1, z0)),
                ((x1, y1, z0), (x0, y1, z0)),
                ((x0, y1, z0), (x0, y0, z0)),
                # top edges
                ((x0, y0, z1), (x1, y0, z1)),
                ((x1, y0, z1), (x1, y1, z1)),
                ((x1, y1, z1), (x0, y1, z1)),
                ((x0, y1, z1), (x0, y0, z1)),
                # vertical edges
                ((x0, y0, z0), (x0, y0, z1)),
                ((x1, y0, z0), (x1, y0, z1)),
                ((x1, y1, z0), (x1, y1, z1)),
                ((x0, y1, z0), (x0, y1, z1)),
            ):
                glVertex3f(*a)
                glVertex3f(*b)
            glEnd()
        finally:
            glDepthMask(GL_TRUE if depth_was_enabled else GL_FALSE)
            if not blend_was_enabled:
                glDisable(GL_BLEND)

        bearing = math.radians(obj.bearing)
        length = size * 1.6
        tip = (
            obj.x + math.cos(bearing) * length,
            obj.y + math.sin(bearing) * length,
            z1,
        )
        glColor3fv(shade(colour, 0.5))
        glBegin(GL_LINES)
        glVertex3f(obj.x, obj.y, z1)
        glVertex3f(*tip)
        glEnd()
