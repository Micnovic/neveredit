"""wx-free 2D portrait and item icon loader for NWN TGA/DDS resources."""

from PIL import Image


def load_tga_or_dds_image(resources, resref):
    """Return a PIL RGB/RGBA Image for *resref* (TGA or DDS), or ``None``."""
    if resources is None or not resref:
        return None
    name = str(resref).strip().casefold()
    if not name:
        return None
    for ext in ('TGA', 'DDS', 'BMP'):
        entry = resources.find_entry(name, ext)
        if entry is not None:
            try:
                parsed = resources.parse_entry(entry)
                if isinstance(parsed, Image.Image):
                    return parsed
            except Exception:
                pass
    return None


def load_portrait_image(resources, portrait_resref, size_suffix='m'):
    """Load an NWN portrait image (e.g. ``po_hu_m_01_m``) from *resources*."""
    if resources is None or not portrait_resref:
        return None
    base = str(portrait_resref).strip().casefold()
    if not base:
        return None
    if not base.startswith('po_'):
        candidates = [
            'po_' + base + size_suffix,
            'po_' + base + 's',
            'po_' + base + 'l',
            'po_' + base,
            base + size_suffix,
            base,
        ]
    else:
        candidates = [
            base + size_suffix,
            base + 's',
            base + 'l',
            base,
        ]
    for cand in candidates:
        img = load_tga_or_dds_image(resources, cand)
        if img is not None:
            return img
    return None


def load_item_icon_image(resources, base_item_class, model_part1=1):
    """Load an NWN item icon (e.g. ``iit_swd_001``) from *resources*."""
    if resources is None or not base_item_class:
        return None
    cls = str(base_item_class).strip().casefold()
    if not cls:
        return None
    part = max(1, int(model_part1 or 1))
    candidates = [
        'iit_{}_{:03d}'.format(cls, part),
        'iit_{}_{:02d}'.format(cls, part),
        'iit_{}_001'.format(cls),
        'i{}_{:03d}'.format(cls, part),
        cls,
    ]
    for cand in candidates:
        img = load_tga_or_dds_image(resources, cand)
        if img is not None:
            return img
    return None
