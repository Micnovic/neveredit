"""wx-free cache for tile textures used by the 2D and 3D map viewers.

Loading is deliberately lazy: game data can be attached after a module was
opened, and an area can contain thousands of tiles. Empty or undecodable TGA
resources resolve to ``None`` so callers can fall back to a deterministic base
colour instead of drawing a large black square.
"""

import logging
import threading

from PIL import Image

from .plt_texture import PLT_PALETTES, decode_plt
from .resource_model import is_blank_image

logger = logging.getLogger('neveredit.modernui')

# NWN's Tile_Orientation rotates a tile counter-clockwise on the 2D map:
# orientation 1 puts the source's top-right corner at the displayed top-left.
_ROTATE_90_CCW = getattr(Image, 'Transpose', Image).ROTATE_90
# Experimental and empirical: both flips are applied even though we do not yet
# understand why they are needed. Together they make the 2D minimap visibly
# agree with the 3D view on tile placement. Only the 2D path uses them; the 3D
# renderer reads the untouched source image through TileTextureCache.get().
_FLIP_VERTICAL = getattr(Image, 'Transpose', Image).FLIP_TOP_BOTTOM
_FLIP_HORIZONTAL = getattr(Image, 'Transpose', Image).FLIP_LEFT_RIGHT


class TileTextureCache:
    """Cache PIL tile images and their orientation variants."""

    def __init__(self, resources=None):
        self.resources = resources
        self._lock = threading.RLock()
        self._images = {}
        self._rotated = {}
        self._plt_images = {}

    def get(self, resref, allow_blank=False):
        """Return the decoded PIL image for *resref*, or ``None``.

        All-black TGAs are common empty tiles, so 2D callers get ``None`` and
        fall back to a base colour.  Model meshes legitimately use textures
        such as ``black`` (and alpha gradients whose RGB is black), so they
        pass ``allow_blank=True`` to keep those pixels instead.
        """
        key = (resref, allow_blank)
        with self._lock:
            if key in self._images:
                return self._images[key]
        image = None
        if self.resources is not None and resref:
            try:
                entry = self.resources.find_entry(resref, 'TGA')
                parsed = self.resources.parse_entry(entry) if entry else None
                if isinstance(parsed, Image.Image) and (allow_blank or not is_blank_image(parsed)):
                    image = parsed
                elif parsed is not None:
                    logger.debug('empty tile texture %s, using base colour', resref)
            except Exception:
                logger.warning('could not load tile image %s', resref, exc_info=True)
        with self._lock:
            self._images[key] = image
        return image

    def get_plt(self, resref, colors=None):
        """Return a tinted PLT image for *resref* and ten palette *colors*.

        PLT decoding is lazy and cached by resref plus palette, so many
        creatures can share an untinted part while each colour variant keeps
        its own texture. Missing or invalid PLT resources return ``None`` and
        the renderer falls back to a regular TGA lookup.
        """
        key = (
            str(resref or '').rstrip('\0').strip().casefold(),
            tuple(int(value) for value in (colors or ())),
        )
        with self._lock:
            if key in self._plt_images:
                return self._plt_images[key]

        image = None
        if self.resources is not None and key[0]:
            try:
                entry = self.resources.find_entry(key[0], 'PLT')
                if entry is not None:
                    palettes = [
                        self.get(name, allow_blank=True)
                        for name in PLT_PALETTES
                    ]
                    image = decode_plt(
                        self.resources.read_bytes(entry), palettes, key[1],
                    )
            except Exception:
                logger.warning('could not load PLT texture %s', key[0], exc_info=True)
        with self._lock:
            self._plt_images[key] = image
        return image

    def rotated(self, resref, orientation=0):
        """Return the 2D-map variant of *resref* for ``orientation``.

        The image is rotated counter-clockwise by ``orientation`` quarters,
        then mirrored vertically and horizontally. The two mirrors are an
        unexplained empirical fix: we do not know why they are required, but
        with them the 2D and 3D views match externally on tile placement.
        Only this 2D path is flipped; :meth:`get` still returns the source
        image unchanged for the 3D renderer.
        """
        quarters = int(orientation or 0) % 4
        key = (resref, quarters)
        with self._lock:
            if key in self._rotated:
                return self._rotated[key]
        image = self.get(resref)
        if image is not None:
            for _ in range(quarters):
                image = image.transpose(_ROTATE_90_CCW)
            image = image.transpose(_FLIP_VERTICAL)
            image = image.transpose(_FLIP_HORIZONTAL)
        with self._lock:
            self._rotated[key] = image
        return image
