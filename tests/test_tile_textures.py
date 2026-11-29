"""Headless tests for the wx-free tile texture cache."""

from PIL import Image

from neveredit.modernui.tile_textures import TileTextureCache


class StubResources:
    def __init__(self, images):
        self.images = images
        self.lookups = []

    def find_entry(self, resref, ext):
        self.lookups.append((resref, ext))
        return resref if resref in self.images else None

    def parse_entry(self, entry):
        return self.images[entry]


def test_texture_cache_skips_blank_and_missing_images():
    image = Image.new('RGBA', (2, 2), (80, 90, 100, 255))
    blank = Image.new('RGBA', (2, 2), (0, 0, 0, 255))
    resources = StubResources({'ok': image, 'blank': blank})
    cache = TileTextureCache(resources)

    assert cache.get('ok') is image
    assert cache.get('blank') is None
    assert cache.get('missing') is None
    assert cache.get('ok') is image
    assert resources.lookups == [
        ('ok', 'TGA'), ('blank', 'TGA'), ('missing', 'TGA'),
    ]


def test_blank_images_can_be_kept_for_model_textures():
    blank = Image.new('RGBA', (2, 2), (0, 0, 0, 255))
    resources = StubResources({'black': blank})
    cache = TileTextureCache(resources)

    assert cache.get('black') is None
    assert cache.get('black', allow_blank=True) is blank
    assert cache.get('black', allow_blank=True) is blank
    assert resources.lookups == [('black', 'TGA'), ('black', 'TGA')]


def test_rotated_textures_match_clockwise_orientation_and_are_cached():
    image = Image.new('RGBA', (2, 1))
    image.putpixel((0, 0), (255, 0, 0, 255))
    image.putpixel((1, 0), (0, 0, 255, 255))
    cache = TileTextureCache(StubResources({'ok': image}))

    rotated = cache.rotated('ok', 1)

    assert rotated.size == (1, 2)
    assert rotated.getpixel((0, 0))[:3] == (255, 0, 0)
    assert rotated.getpixel((0, 1))[:3] == (0, 0, 255)
    assert cache.rotated('ok', 1) is rotated
    assert cache.rotated('ok', 0) is image
    assert cache.rotated('ok', 4) is image
