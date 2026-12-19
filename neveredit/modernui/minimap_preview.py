"""wx-free in-game minimap preview generator for NWN areas."""

from PIL import Image, ImageDraw

from .area_scene_model import object_colour, tile_colour


def _rgb_255(colour):
    return tuple(max(0, min(255, int(round(c * 255.0)))) for c in colour)


def build_area_minimap_image(area_model, resources=None, tile_px=32, draw_objects=True):
    """Render a PIL RGB image preview of *area_model*'s in-game minimap.

    Uses ``mi_<tile_model>`` textures when available in *resources*, falling
    back to deterministic tile colours. Tile ``(0, 0)`` is at bottom-left in
    NWN coordinates, so Y is flipped for image space.
    """
    width = max(1, int(getattr(area_model, 'width', 0) or 0))
    height = max(1, int(getattr(area_model, 'height', 0) or 0))
    tile_px = max(8, int(tile_px))
    img = Image.new('RGB', (width * tile_px, height * tile_px), (20, 22, 28))
    draw = ImageDraw.Draw(img)

    for idx, tile in enumerate(getattr(area_model, 'tiles', ()) or ()):
        if hasattr(tile, 'x') and hasattr(tile, 'y'):
            gx, gy = int(tile.x), int(tile.y)
        else:
            t_idx = getattr(tile, 'tile_index', -1)
            pos_idx = t_idx if t_idx >= 0 else idx
            gx, gy = pos_idx % width, pos_idx // width
        if not (0 <= gx < width and 0 <= gy < height):
            continue
        px = gx * tile_px
        py = (height - 1 - gy) * tile_px

        tile_img = None
        if resources is not None:
            img_name = getattr(tile, 'image_resref', None) or ''
            model_name = getattr(tile, 'model_resref', None) or getattr(tile, 'model', None) or ''
            candidates = []
            if img_name:
                candidates.append(img_name)
            if model_name:
                candidates.extend(('mi_' + model_name, model_name))
            for cand in candidates:
                entry = resources.find_entry(cand, 'TGA') or resources.find_entry(cand, 'DDS')
                if entry is not None:
                    try:
                        parsed = resources.parse_entry(entry)
                        if isinstance(parsed, Image.Image):
                            tile_img = parsed.convert('RGB').resize(
                                (tile_px, tile_px), Image.BILINEAR,
                            )
                            break
                    except Exception:
                        pass

        if tile_img is not None:
            ori = int(getattr(tile, 'orientation', 0) or 0) % 4
            if ori:
                tile_img = tile_img.rotate(ori * 90)
            img.paste(tile_img, (px, py))
        else:
            col = _rgb_255(tile_colour(getattr(tile, 'tile_id', 0)))
            draw.rectangle([px, py, px + tile_px - 1, py + tile_px - 1], fill=col, outline=(40, 44, 52))

    if draw_objects:
        scale = tile_px / 10.0
        for obj in getattr(area_model, 'objects', ()) or ():
            ox = int(round(float(obj.x) * scale))
            oy = int(round((height * 10.0 - float(obj.y)) * scale))
            col = _rgb_255(object_colour(getattr(obj, 'kind', 'other')))
            r = max(2, tile_px // 12)
            draw.ellipse([ox - r, oy - r, ox + r, oy + r], fill=col, outline=(0, 0, 0))

    return img
