"""Decode Neverwinter Nights PLT body-part textures.

A PLT file stores one byte of palette intensity plus one byte of layer index per
pixel. The layer selects a palette TGA (skin, hair, metal, cloth, leather or
tattoo) and the creature's ``Color_*`` fields select the palette row, so the
same body-part mesh can be tinted per creature. Both the palette images and the
PLT pixel rows use a bottom-left origin, while PIL wants top-down rows, so the
decoder reverses them.

The implementation mirrors xoreos' ``PLTFile``: ten layers, palette row
``height - 1 - color``, and an intensity-coloured magenta fallback when a
palette resource is missing.
"""

import struct

import numpy as np
from PIL import Image

# Layer order used by every NWN body-part texture (xoreos kPalettes).
PLT_PALETTES = (
    'pal_skin01',
    'pal_hair01',
    'pal_armor01',
    'pal_armor02',
    'pal_cloth01',
    'pal_cloth01',
    'pal_leath01',
    'pal_leath01',
    'pal_tattoo01',
    'pal_tattoo01',
)

PLT_LAYER_COUNT = len(PLT_PALETTES)
PLT_HEADER_SIZE = 24


def _palette_row(palette, color):
    """Return a 256-pixel RGBA row for palette *color*, or pink fallback."""
    if isinstance(palette, Image.Image):
        image = palette.convert('RGBA')
        if image.width >= 256 and image.height > 0:
            index = max(0, min(image.height - 1, int(color)))
            row = image.height - 1 - index
            array = np.asarray(image, dtype=np.uint8)
            return array[row, :256, :]
    intensity = np.arange(256, dtype=np.uint8)
    fallback = np.empty((256, 4), dtype=np.uint8)
    fallback[:, 0] = intensity
    fallback[:, 1] = 0
    fallback[:, 2] = intensity
    fallback[:, 3] = 255
    return fallback


def decode_plt(data, palettes, colors=None):
    """Decode PLT *data* into an RGBA :class:`PIL.Image.Image`.

    *palettes* is a sequence of ten palette images (or ``None`` entries) in
    :data:`PLT_PALETTES` order. *colors* holds the ten creature colour indexes
    used to pick a palette row.
    """
    if not data or len(data) < PLT_HEADER_SIZE:
        raise ValueError('PLT data is too short')
    if data[:4] != b'PLT ':
        raise ValueError('not a PLT file')

    layers, _unknown, width, height = struct.unpack_from('<IIII', data, 8)
    if layers == 0 or layers > PLT_LAYER_COUNT:
        raise ValueError('unsupported PLT layer count {}'.format(layers))
    if width <= 0 or height <= 0:
        raise ValueError('invalid PLT dimensions {}x{}'.format(width, height))

    expected = PLT_HEADER_SIZE + 2 * width * height
    if len(data) < expected:
        raise ValueError('PLT pixel data is truncated')

    colors = tuple(colors or ())
    rows = np.empty((PLT_LAYER_COUNT, 256, 4), dtype=np.uint8)
    for layer, palette in enumerate(palettes or ()):
        if layer >= PLT_LAYER_COUNT:
            break
        color = colors[layer] if layer < len(colors) else 0
        rows[layer] = _palette_row(palette, color)
    if len(palettes or ()) < PLT_LAYER_COUNT:
        for layer in range(len(palettes or ()), PLT_LAYER_COUNT):
            color = colors[layer] if layer < len(colors) else 0
            rows[layer] = _palette_row(None, color)

    pixels = np.frombuffer(
        data[PLT_HEADER_SIZE:expected], dtype=np.uint8,
    ).reshape(-1, 2)
    intensity = pixels[:, 0].astype(np.intp)
    layer_index = np.minimum(pixels[:, 1], PLT_LAYER_COUNT - 1)
    rgba = rows[layer_index, intensity]
    # PLT rows run bottom-to-top, like an origin-bottom-left TGA. PIL images
    # (and the renderer's upload flip) expect top-to-bottom rows, so reverse
    # them here; without this every body part samples its texture upside down.
    rgba = rgba.reshape(height, width, 4)[::-1]
    return Image.fromarray(np.ascontiguousarray(rgba), 'RGBA')
