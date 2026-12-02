"""Headless tests for PLT body-part texture decoding."""

import struct

import numpy as np
import pytest
from PIL import Image

from neveredit.modernui.plt_texture import PLT_PALETTES, decode_plt
from neveredit.modernui.tile_textures import TileTextureCache


def _palette(marker, height=4):
    image = Image.new('RGBA', (256, height))
    for row in range(height):
        image.paste(
            (marker * 40, row * 10, marker * 20, 255),
            (0, row, 256, row + 1),
        )
    return image


def _plt(pixels, width=2, height=2, layers=10):
    header = b'PLT V1  ' + struct.pack('<IIII', layers, 0, width, height)
    body = b''.join(bytes((intensity, layer)) for intensity, layer in pixels)
    return header + body


def test_decode_plt_uses_layer_bottom_up_palette_and_bottom_up_rows():
    palettes = [_palette(index + 1) for index in range(10)]
    colors = [1] * 10
    pixels = [(10, 0), (20, 3), (30, 9), (40, 4)]

    image = decode_plt(_plt(pixels), palettes, colors)

    assert image.size == (2, 2)
    assert image.mode == 'RGBA'
    # Pixel rows in the file run bottom-to-top, so the second source row
    # becomes the first image row.
    expected = [
        palettes[layer].getpixel((intensity, 2))
        for intensity, layer in pixels[2:] + pixels[:2]
    ]
    assert [tuple(pixel) for pixel in np.asarray(image).reshape(-1, 4)] == expected


def test_decode_plt_falls_back_to_pink_for_missing_palettes():
    image = decode_plt(
        _plt([(7, 3)], width=1, height=1), [None] * 10, [0] * 10,
    )

    assert image.getpixel((0, 0)) == (7, 0, 7, 255)


def test_decode_plt_rejects_invalid_or_truncated_data():
    with pytest.raises(ValueError):
        decode_plt(b'nope', [], [])
    with pytest.raises(ValueError):
        decode_plt(_plt([(1, 0)], layers=0), [], [])
    with pytest.raises(ValueError):
        decode_plt(_plt([])[:-1], [], [])


class StubResources:
    def __init__(self, images, plt):
        self.images = images
        self.data = plt
        self.lookups = []

    def find_entry(self, resref, ext):
        ext = ext.upper()
        self.lookups.append((resref, ext))
        if ext == 'PLT':
            return ('plt', resref) if self.data is not None else None
        return resref if resref in self.images else None

    def parse_entry(self, entry):
        return self.images[entry]

    def read_bytes(self, entry):
        return self.data


def test_texture_cache_decodes_and_caches_tinted_plt_images():
    images = {name: _palette(index + 1) for index, name in enumerate(PLT_PALETTES)}
    plt = _plt([(10, 0), (20, 3), (30, 9), (40, 4)])
    resources = StubResources(images, plt)
    cache = TileTextureCache(resources)
    colors = (1,) * 10

    image = cache.get_plt('pmh0_chest001', colors)

    assert image is not None
    # Rows are flipped, so the last source row is the first image row.
    assert image.getpixel((0, 0)) == images['pal_tattoo01'].getpixel((30, 2))
    assert image.getpixel((1, 0)) == images['pal_cloth01'].getpixel((40, 2))
    assert image.getpixel((0, 1)) == images['pal_skin01'].getpixel((10, 2))
    assert image.getpixel((1, 1)) == images['pal_armor02'].getpixel((20, 2))
    palette_lookups = 1 + len(set(PLT_PALETTES))
    assert len(resources.lookups) == palette_lookups
    assert cache.get_plt('pmh0_chest001', colors) is image
    assert len(resources.lookups) == palette_lookups

    other = cache.get_plt('pmh0_chest001', (3,) * 10)
    assert other is not image
    assert other.getpixel((0, 0)) == images['pal_tattoo01'].getpixel((30, 0))


def test_texture_cache_returns_none_when_plt_is_absent():
    cache = TileTextureCache(StubResources({}, None))

    assert cache.get_plt('missing_part', (0,) * 10) is None
