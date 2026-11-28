"""OpenGL renderer for :mod:`area_scene_model`.

This module is intentionally wx-free. It owns only GL resources and knows how
to draw a scene/camera pair; the wx widget creates the context and forwards
input. Fixed-function OpenGL 2.1 calls are used to stay compatible with the
classic macOS wx canvas and with later Windows/Linux ports.
"""

import math

import numpy as np
from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_LINES,
    GL_LINEAR, GL_MODELVIEW, GL_PROJECTION, GL_QUADS, GL_RGBA,
    GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE,
    GL_RENDER, GL_SELECT, GL_UNPACK_ALIGNMENT, GL_UNSIGNED_BYTE,
    glBegin, glBindTexture, glClear, glClearColor,
    glColor3f, glColor3fv, glDeleteTextures, glDisable, glEnable, glEnd,
    glGenTextures, glInitNames, glLoadIdentity, glLoadName, glMatrixMode,
    glPixelStorei, glPopMatrix, glPushMatrix, glPushName, glRenderMode,
    glSelectBuffer, glTexCoord2f, glTexImage2D, glTexParameteri, glVertex3f,
    glViewport,
)
from OpenGL.GLU import gluLookAt, gluPerspective, gluPickMatrix

from .area_scene_model import DEFAULT_FOV, TILE_SIZE
from .tile_textures import TileTextureCache

PICK_SQUARE = 6.0
PICK_BUFFER_SIZE = 512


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

    def __init__(self, texture_cache=None):
        self.texture_cache = texture_cache or TileTextureCache()
        self._textures = {}

    def setup(self):
        """Set persistent GL state; the caller must have a current context."""
        glClearColor(0.08, 0.08, 0.10, 1.0)
        glEnable(GL_DEPTH_TEST)
        glDisable(GL_TEXTURE_2D)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1)

    def resize(self, width, height):
        glViewport(0, 0, max(1, int(width)), max(1, int(height)))

    def render(self, scene, camera, width, height, textures=True):
        """Draw *scene* from *camera* into the current GL context."""
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self._setup_camera(camera, width, height)
        self._draw_tiles(scene, textures=textures)
        self._draw_walls(scene)
        self._draw_objects(scene)

    def pick(self, scene, camera, x, y, width, height):
        """Return ``('tile'|'object', index)`` under a top-left pixel."""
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
        self._draw_objects(scene, picking=True)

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
        """Release GL textures; call with the context still current."""
        textures = [texture for texture in self._textures.values() if texture]
        if textures:
            glDeleteTextures(textures)
        self._textures.clear()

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
        gluPerspective(
            DEFAULT_FOV, float(width) / max(1, height), near, far,
        )

    @staticmethod
    def _look_at(camera):
        eye = camera.eye()
        up = camera.up()
        gluLookAt(
            eye[0], eye[1], eye[2],
            camera.target_x, camera.target_y, camera.target_z,
            up[0], up[1], up[2],
        )

    def _texture(self, resref):
        if resref in self._textures:
            return self._textures[resref]
        image = self.texture_cache.get(resref)
        texture = 0
        if image is not None:
            rgba = np.frombuffer(
                image.convert('RGBA').tobytes(), dtype=np.uint8,
            )
            generated = glGenTextures(1)
            texture = int(generated[0]) if hasattr(generated, '__len__') else int(generated)
            glBindTexture(GL_TEXTURE_2D, texture)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
            glTexImage2D(
                GL_TEXTURE_2D, 0, GL_RGBA, image.width, image.height, 0,
                GL_RGBA, GL_UNSIGNED_BYTE, rgba,
            )
            glBindTexture(GL_TEXTURE_2D, 0)
        self._textures[resref] = texture
        return texture

    def _draw_tiles(self, scene, picking=False, textures=True):
        groups = {}
        for index, tile in enumerate(scene.tiles):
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

    def _draw_objects(self, scene, picking=False):
        size = TILE_SIZE * 0.18
        height = TILE_SIZE * 0.35
        glDisable(GL_TEXTURE_2D)
        for index, obj in enumerate(scene.objects):
            if picking:
                glLoadName(encode_pick_name(
                    'object', index, len(scene.tiles),
                ))
            self._draw_marker(obj, size, height)

    @staticmethod
    def _draw_marker(obj, size, height):
        x0 = obj.x - size
        x1 = obj.x + size
        y0 = obj.y - size
        y1 = obj.y + size
        z0 = obj.z
        z1 = obj.z + height
        colour = obj.colour

        glColor3fv(colour)
        glBegin(GL_QUADS)
        for quad in (
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)),
            ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)),
            ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)),
            ((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)),
            ((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)),
            ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
        ):
            for x, y, z in quad:
                glVertex3f(x, y, z)
        glEnd()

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
