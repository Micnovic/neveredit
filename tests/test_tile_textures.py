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


def test_rotated_textures_match_tile_orientation_and_are_cached():
    # NWN maps displayed corner i to source corner (i + orientation) % 4.
    # The experimental 2D path rotates counter-clockwise and then mirrors the
    # result on both axes; get() must still expose the unmodified source image.
    image = Image.new('RGBA', (2, 2))
    image.putpixel((0, 0), (255, 0, 0, 255))    # source top-left
    image.putpixel((1, 0), (0, 255, 0, 255))    # source top-right
    image.putpixel((0, 1), (0, 0, 255, 255))    # source bottom-left
    image.putpixel((1, 1), (255, 255, 0, 255))  # source bottom-right
    cache = TileTextureCache(StubResources({'ok': image}))

    rotated = cache.rotated('ok', 1)

    # CCW gives green/yellow over red/blue; both flips turn that into
    # blue/red over yellow/green.
    assert rotated.getpixel((0, 0))[:3] == (0, 0, 255)
    assert rotated.getpixel((1, 0))[:3] == (255, 0, 0)
    assert rotated.getpixel((0, 1))[:3] == (255, 255, 0)
    assert rotated.getpixel((1, 1))[:3] == (0, 255, 0)
    assert cache.rotated('ok', 1) is rotated

    unrotated = cache.rotated('ok', 0)
    assert unrotated.getpixel((0, 0))[:3] == (255, 255, 0)
    assert unrotated.getpixel((1, 0))[:3] == (0, 0, 255)
    assert unrotated.getpixel((0, 1))[:3] == (0, 255, 0)
    assert unrotated.getpixel((1, 1))[:3] == (255, 0, 0)
    assert cache.rotated('ok', 4) is unrotated

    # The 3D path keeps the original pixels.
    assert cache.get('ok') is image
    assert image.getpixel((0, 0))[:3] == (255, 0, 0)
