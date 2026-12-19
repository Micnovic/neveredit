"""Unit tests for Phase 2: icon/portrait preview loaders and ModelPreview3D."""

from types import SimpleNamespace

from PIL import Image

from neveredit.modernui.icon_preview import (
    load_item_icon_image,
    load_portrait_image,
    load_tga_or_dds_image,
)


class _FakeResources:
    def __init__(self, images):
        self._images = {(k.lower(), ext.upper()): img for (k, ext), img in images.items()}

    def find_entry(self, name, ext):
        key = (str(name).lower(), str(ext).upper())
        return key if key in self._images else None

    def parse_entry(self, entry):
        return self._images.get(entry)


def test_load_portrait_image_resolves_prefix_and_size():
    img = Image.new('RGB', (32, 48), (120, 80, 40))
    res = _FakeResources({('po_hu_m_01_m', 'TGA'): img})
    got = load_portrait_image(res, 'hu_m_01_', size_suffix='m')
    assert got is img
    assert load_portrait_image(res, 'missing') is None


def test_load_item_icon_image_resolves_part_index():
    img = Image.new('RGB', (32, 64), (200, 200, 220))
    res = _FakeResources({('iit_swd_003', 'TGA'): img})
    got = load_item_icon_image(res, 'swd', model_part1=3)
    assert got is img
    assert load_tga_or_dds_image(res, 'iit_swd_003') is img
    assert load_item_icon_image(res, 'axe', model_part1=1) is None
