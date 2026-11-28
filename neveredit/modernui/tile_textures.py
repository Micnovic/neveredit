"""wx-free cache for tile textures used by the 2D and 3D map viewers.

Loading is deliberately lazy: game data can be attached after a module was
opened, and an area can contain thousands of tiles. Empty or undecodable TGA
resources resolve to ``None`` so callers can fall back to a deterministic base
colour instead of drawing a large black square.
"""

import logging

from PIL import Image

from .resource_model import is_blank_image

logger = logging.getLogger('neveredit.modernui')

_ROTATE_90_CW = getattr(Image, 'Transpose', Image).ROTATE_270


class TileTextureCache:
    """Cache PIL tile images and their orientation variants."""

    def __init__(self, resources=None):
        self.resources = resources
        self._images = {}
        self._rotated = {}

    def get(self, resref):
        """Return the decoded PIL image for *resref*, or ``None``."""
        if resref in self._images:
            return self._images[resref]
        image = None
        if self.resources is not None and resref:
            try:
                entry = self.resources.find_entry(resref, 'TGA')
                parsed = self.resources.parse_entry(entry) if entry else None
                if isinstance(parsed, Image.Image) and not is_blank_image(parsed):
                    image = parsed
                elif parsed is not None:
                    logger.debug('empty tile texture %s, using base colour', resref)
            except Exception:
                logger.warning('could not load tile image %s', resref, exc_info=True)
        self._images[resref] = image
        return image

    def rotated(self, resref, orientation=0):
        """Return *resref* rotated clockwise by ``orientation`` quarters."""
        quarters = int(orientation or 0) % 4
        key = (resref, quarters)
        if key in self._rotated:
            return self._rotated[key]
        image = self.get(resref)
        if image is not None:
            for _ in range(quarters):
                image = image.transpose(_ROTATE_90_CW)
        self._rotated[key] = image
        return image
