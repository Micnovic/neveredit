"""wx-free parser for BioWare NWN walkmesh files (WOK, DWK, PWK)."""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Tuple


# Standard NWN surfacemat.2da non-walkable material IDs:
# 0=NotDefined, 2=Obscuring, 7=NonWalk, 8=Transparent, 12=Lava,
# 15=DeepWater, 17=Trigger, 19=Lava2
NON_WALKABLE_MATERIALS = frozenset({0, 2, 7, 8, 12, 15, 17, 19})

TILE_SIZE = 10.0
TILE_HEIGHT_STEP = 5.0


@dataclass(frozen=True)
class WalkmeshTriangle:
    """One world- or local-space walkmesh triangle."""

    v0: Tuple[float, float, float]
    v1: Tuple[float, float, float]
    v2: Tuple[float, float, float]
    material_id: int
    walkable: bool


@dataclass
class WalkmeshData:
    """Parsed walkmesh geometry."""

    name: str = ''
    triangles: List[WalkmeshTriangle] = field(default_factory=list)


def is_walkable_material(material_id):
    return int(material_id) not in NON_WALKABLE_MATERIALS


def parse_walkmesh_text(text, name=''):
    """Parse BioWare ASCII walkmesh text (``.wok``, ``.dwk``, ``.pwk``)."""
    triangles: List[WalkmeshTriangle] = []
    lines = str(text or '').splitlines()
    idx = 0
    total = len(lines)
    current_verts: List[Tuple[float, float, float]] = []

    while idx < total:
        raw = lines[idx].strip()
        idx += 1
        if not raw or raw.startswith('#'):
            continue
        parts = raw.split()
        key = parts[0].lower()

        if key == 'verts' and len(parts) >= 2:
            try:
                count = int(parts[1])
            except ValueError:
                continue
            current_verts = []
            for _ in range(count):
                if idx >= total:
                    break
                vparts = lines[idx].strip().split()
                idx += 1
                if len(vparts) >= 3:
                    try:
                        current_verts.append((
                            float(vparts[0]), float(vparts[1]), float(vparts[2]),
                        ))
                    except ValueError:
                        current_verts.append((0.0, 0.0, 0.0))

        elif key == 'faces' and len(parts) >= 2:
            try:
                count = int(parts[1])
            except ValueError:
                continue
            for _ in range(count):
                if idx >= total:
                    break
                fparts = lines[idx].strip().split()
                idx += 1
                if len(fparts) < 4:
                    continue
                try:
                    i0, i1, i2 = int(fparts[0]), int(fparts[1]), int(fparts[2])
                    # Standard WOK face: i0 i1 i2 adj0 adj1 adj2 mat (7+ cols)
                    # Compact face: i0 i1 i2 mat (4 cols)
                    mat_id = int(fparts[6]) if len(fparts) >= 7 else int(fparts[3])
                except ValueError:
                    continue
                n_verts = len(current_verts)
                if 0 <= i0 < n_verts and 0 <= i1 < n_verts and 0 <= i2 < n_verts:
                    triangles.append(WalkmeshTriangle(
                        v0=current_verts[i0],
                        v1=current_verts[i1],
                        v2=current_verts[i2],
                        material_id=mat_id,
                        walkable=is_walkable_material(mat_id),
                    ))

    return WalkmeshData(name=name, triangles=triangles)


def _rotate_z(x, y, orientation):
    """Rotate local tile coordinates by ``orientation * 90`` degrees CCW."""
    ori = int(orientation) % 4
    if ori == 0:
        return x, y
    if ori == 1:
        return -y, x
    if ori == 2:
        return -x, -y
    return y, -x


def build_area_walkmesh(area_model, resources):
    """Assemble world-space walkmesh triangles for all tiles in *area_model*."""
    if area_model is None or resources is None or area_model.is_empty:
        return []

    cache: Dict[str, WalkmeshData] = {}
    world_tris: List[WalkmeshTriangle] = []
    width = area_model.width

    for tile_idx, tile in enumerate(area_model.tiles):
        model_ref = getattr(tile, 'model_resref', None)
        if not model_ref:
            continue
        key = str(model_ref).lower()
        if key not in cache:
            entry = resources.find_entry(key, 'WOK')
            if entry is not None:
                try:
                    raw = resources.read_bytes(entry)
                    text = raw.decode('latin1', errors='replace')
                    cache[key] = parse_walkmesh_text(text, name=key)
                except Exception:
                    cache[key] = WalkmeshData(name=key)
            else:
                cache[key] = WalkmeshData(name=key)

        wm = cache[key]
        if not wm.triangles:
            continue
        tx = tile_idx % width
        ty = tile_idx // width
        cx = (tx + 0.5) * TILE_SIZE
        cy = (ty + 0.5) * TILE_SIZE
        cz = tile.height * TILE_HEIGHT_STEP
        ori = tile.orientation

        for tri in wm.triangles:
            v0x, v0y = _rotate_z(tri.v0[0], tri.v0[1], ori)
            v1x, v1y = _rotate_z(tri.v1[0], tri.v1[1], ori)
            v2x, v2y = _rotate_z(tri.v2[0], tri.v2[1], ori)
            world_tris.append(WalkmeshTriangle(
                v0=(cx + v0x, cy + v0y, cz + tri.v0[2]),
                v1=(cx + v1x, cy + v1y, cz + tri.v1[2]),
                v2=(cx + v2x, cy + v2y, cz + tri.v2[2]),
                material_id=tri.material_id,
                walkable=tri.walkable,
            ))

    return world_tris


def walkmesh_height_at(triangles, x, y):
    """Return the interpolated walkable Z height at ``(x, y)``, or ``None``."""
    px, py = float(x), float(y)
    best_z = None
    for tri in triangles or ():
        x0, y0, z0 = tri.v0
        x1, y1, z1 = tri.v1
        x2, y2, z2 = tri.v2
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-9:
            continue
        w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / denom
        w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / denom
        w2 = 1.0 - w0 - w1
        if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
            z = w0 * z0 + w1 * z1 + w2 * z2
            if best_z is None or z > best_z:
                best_z = z
    return best_z
