"""Aurora-style context-aware auto-tiling solver (wx-free).

Given an :class:`AreaMapModel`, a :class:`TilesetCatalog`, and a brush action
(Terrain, Crosser, Group, or Raw Tile) at grid coordinate ``(x, y)``, computes
the list of ``(tile_index, tile_id, orientation, height)`` edits to apply
atomically via :class:`BatchEditAreaTilesCommand`.
"""

import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .tileset_model import TilesetCatalog


# Orthogonal neighbors: (side_index, dx, dy, opposite_side_index)
# SIDES order: 0=Top (+y), 1=Right (+x), 2=Bottom (-y), 3=Left (-x)
_SIDE_NEIGHBORS = (
    (0, 0, 1, 2),
    (1, 1, 0, 3),
    (2, 0, -1, 0),
    (3, -1, 0, 1),
)

# For each corner of (x, y) [0=TL, 1=TR, 2=BR, 3=BL], list of
# (dx, dy, neighbor_corner_index) sharing that vertex.
_CORNER_NEIGHBORS = (
    ((-1, 0, 1), (0, 1, 3), (-1, 1, 2)),   # TopLeft
    ((1, 0, 0), (0, 1, 2), (1, 1, 3)),     # TopRight
    ((1, 0, 3), (0, -1, 1), (1, -1, 0)),   # BottomRight
    ((-1, 0, 2), (0, -1, 0), (-1, -1, 1)), # BottomLeft
)


@dataclass(frozen=True)
class TileEdit:
    """One tile update produced by the auto-tiler."""

    tile_index: int
    tile_id: int
    orientation: int
    height: int


def _grid_index(width, x, y):
    return y * width + x


def _in_bounds(width, height, x, y):
    return 0 <= x < width and 0 <= y < height


def _tile_state(area_model, catalog, x, y):
    """Return ``(corners, corner_heights, sides, tile_height)`` in world space."""
    idx = _grid_index(area_model.width, x, y)
    cell = area_model.tiles[idx]
    tdef = catalog.tiles.get(cell.tile_id)
    if tdef is None:
        default_t = catalog.default_terrain
        return (
            [default_t, default_t, default_t, default_t],
            [0, 0, 0, 0],
            ['', '', '', ''],
            int(cell.height),
        )
    return (
        list(tdef.rotated_corners(cell.orientation)),
        list(tdef.rotated_heights(cell.orientation)),
        list(tdef.rotated_sides(cell.orientation)),
        int(cell.height),
    )


def _pick_candidate(
    candidates, current_tid=None, current_ori=None, rng=None, prefer_current=False,
):
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    if rng is not None:
        if prefer_current and current_tid is not None:
            if current_ori is not None and (current_tid, current_ori) in candidates:
                return (current_tid, current_ori)
            for tid, ori in candidates:
                if tid == current_tid:
                    return (tid, ori)
        if not prefer_current and current_tid is not None and current_ori is not None:
            others = [c for c in candidates if c != (current_tid, current_ori)]
            if others:
                return rng.choice(others)
        return rng.choice(candidates)
    # Deterministic default: prefer keeping current tile_id if it still fits,
    # otherwise pick the first candidate.
    if current_tid is not None:
        for tid, ori in candidates:
            if tid == current_tid:
                return (tid, ori)
    return candidates[0]


def _resolve_tile(
    catalog, corners, heights, sides,
    current_tid=None, current_ori=None, rng=None, prefer_current=False,
):
    """Find best ``(tile_id, orientation)`` for desired world-space signature."""
    # 1. Exact match (corners + heights + sides)
    hit = _pick_candidate(
        catalog.find_exact(corners, heights, sides),
        current_tid=current_tid, current_ori=current_ori,
        rng=rng, prefer_current=prefer_current,
    )
    if hit is not None:
        return hit

    # 2. Ignore corner heights (keep corners + sides)
    hit = _pick_candidate(
        catalog.find_ignoring_heights(corners, sides),
        current_tid=current_tid, current_ori=current_ori,
        rng=rng, prefer_current=prefer_current,
    )
    if hit is not None:
        return hit

    # 3. Drop crossers if terrain transition doesn't have a crosser variant
    if any(sides):
        empty_sides = ('', '', '', '')
        hit = _pick_candidate(
            catalog.find_exact(corners, heights, empty_sides),
            current_tid=current_tid, current_ori=current_ori,
            rng=rng, prefer_current=prefer_current,
        )
        if hit is not None:
            return hit
        hit = _pick_candidate(
            catalog.find_ignoring_heights(corners, empty_sides),
            current_tid=current_tid, current_ori=current_ori,
            rng=rng, prefer_current=prefer_current,
        )
        if hit is not None:
            return hit

    return None


def paint_crosser(area_model, catalog, x, y, crosser_name, rng=None):
    """Paint a linear crosser (e.g. Road, Stream) at ``(x, y)``.

    Connects ``(x, y)`` to any orthogonal neighbor that already contains
    *crosser_name*, updating both ``(x, y)`` and those neighbors so straights,
    corners, T-junctions, and crossroads form automatically.
    """
    if not _in_bounds(area_model.width, area_model.height, x, y):
        return []
    wanted = str(crosser_name or '').strip()
    if not wanted:
        return []
    wanted_cf = wanted.casefold()

    target_corners, target_heights, target_sides, target_h = _tile_state(
        area_model, catalog, x, y,
    )

    neighbor_updates: Dict[Tuple[int, int], tuple] = {}
    connected_sides = []

    for side_idx, dx, dy, opp_idx in _SIDE_NEIGHBORS:
        nx, ny = x + dx, y + dy
        if not _in_bounds(area_model.width, area_model.height, nx, ny):
            continue
        nc, nh, ns, nth = _tile_state(area_model, catalog, nx, ny)
        # Does this neighbor already have the same crosser on any side?
        if any(s.casefold() == wanted_cf for s in ns):
            target_sides[side_idx] = wanted
            connected_sides.append(side_idx)
            if ns[opp_idx].casefold() != wanted_cf:
                ns[opp_idx] = wanted
                neighbor_updates[(nx, ny)] = (nc, nh, ns, nth)

    # If no neighbor has this crosser yet, place a default straight or single-side segment.
    if not connected_sides and not any(s.casefold() == wanted_cf for s in target_sides):
        # Try straight (Top + Bottom) first, then single side (Top).
        candidate_sides_list = [
            [wanted, '', wanted, ''],
            ['', wanted, '', wanted],
            [wanted, '', '', ''],
        ]
        chosen_sides = None
        for cand_sides in candidate_sides_list:
            if _resolve_tile(catalog, target_corners, target_heights, cand_sides) is not None:
                chosen_sides = cand_sides
                break
        if chosen_sides is not None:
            target_sides = chosen_sides
        else:
            target_sides[0] = wanted

    edits: List[TileEdit] = []
    idx = _grid_index(area_model.width, x, y)
    cur_cell = area_model.tiles[idx]
    cur_tid = cur_cell.tile_id
    cur_ori = cur_cell.orientation
    resolved = _resolve_tile(
        catalog, target_corners, target_heights, target_sides,
        current_tid=cur_tid, current_ori=cur_ori, rng=rng, prefer_current=False,
    )
    if resolved is None:
        # Fallback: try matching crosser on default terrain if current terrain lacks it.
        if catalog.default_terrain:
            def_c = [catalog.default_terrain] * 4
            resolved = _resolve_tile(
                catalog, def_c, [0, 0, 0, 0], target_sides, rng=rng, prefer_current=False,
            )
    if resolved is not None:
        edits.append(TileEdit(idx, resolved[0], resolved[1], target_h))

    for (nx, ny), (nc, nh, ns, nth) in neighbor_updates.items():
        nidx = _grid_index(area_model.width, nx, ny)
        ncell = area_model.tiles[nidx]
        nres = _resolve_tile(
            catalog, nc, nh, ns,
            current_tid=ncell.tile_id, current_ori=ncell.orientation,
            rng=rng, prefer_current=True,
        )
        if nres is not None:
            edits.append(TileEdit(nidx, nres[0], nres[1], nth))

    return edits


def paint_terrain(area_model, catalog, x, y, terrain_name, tile_height=None, rng=None):
    """Paint a terrain brush (e.g. Grass, Trees, Water) at ``(x, y)``.

    Sets all 4 corners of ``(x, y)`` to *terrain_name* and propagates the
    shared corners to the surrounding 8 neighbors, re-solving each affected
    tile so smooth transitions appear automatically.
    """
    if not _in_bounds(area_model.width, area_model.height, x, y):
        return []
    wanted = str(terrain_name or '').strip()
    if not wanted:
        return []

    affected: Dict[Tuple[int, int], tuple] = {}

    def _ensure(gx, gy):
        if (gx, gy) not in affected:
            affected[(gx, gy)] = _tile_state(area_model, catalog, gx, gy)
        return affected[(gx, gy)]

    tc, th, ts, t_tile_h = _ensure(x, y)
    for ci in range(4):
        tc[ci] = wanted
        th[ci] = 0
    if tile_height is not None:
        t_tile_h = int(tile_height)
        affected[(x, y)] = (tc, th, ts, t_tile_h)

    # Propagate all 4 corners of (x, y) to touching neighbor corners.
    for ci in range(4):
        for dx, dy, n_ci in _CORNER_NEIGHBORS[ci]:
            nx, ny = x + dx, y + dy
            if not _in_bounds(area_model.width, area_model.height, nx, ny):
                continue
            nc, nh, ns, n_tile_h = _ensure(nx, ny)
            nc[n_ci] = wanted

    edits: List[TileEdit] = []
    for (gx, gy), (gc, gh, gs, g_tile_h) in affected.items():
        gidx = _grid_index(area_model.width, gx, gy)
        cur_cell = area_model.tiles[gidx]
        cur_tid = cur_cell.tile_id
        cur_ori = cur_cell.orientation
        is_neighbor = (gx, gy) != (x, y)
        res = _resolve_tile(
            catalog, gc, gh, gs,
            current_tid=cur_tid, current_ori=cur_ori,
            rng=rng, prefer_current=is_neighbor,
        )
        if res is None and is_neighbor:
            # Try rule fallback for neighbors whose remaining corners conflict.
            fallback_corners = list(gc)
            for ci in range(4):
                if fallback_corners[ci].casefold() != wanted.casefold():
                    changed = catalog.rule_fallback(wanted, fallback_corners[ci])
                    if changed:
                        fallback_corners[ci] = changed
            res = _resolve_tile(
                catalog, fallback_corners, gh, gs,
                current_tid=cur_tid, current_ori=cur_ori,
                rng=rng, prefer_current=True,
            )
        if res is not None:
            edits.append(TileEdit(gidx, res[0], res[1], g_tile_h))

    return edits


def paint_group(area_model, catalog, x, y, group_brush, orientation=0, tile_height=None):
    """Stamp a multi-tile ``GroupBrush`` with its bottom-left at ``(x, y)``."""
    ori = int(orientation) % 4
    rows = group_brush.rows
    cols = group_brush.cols
    edits: List[TileEdit] = []
    for r in range(rows):
        for c in range(cols):
            tid = group_brush.tile_ids[r * cols + c]
            if tid < 0:
                continue
            # Rotate local (c, r) inside the group footprint
            if ori == 0:
                gx, gy = x + c, y + r
            elif ori == 1:
                gx, gy = x - r, y + c
            elif ori == 2:
                gx, gy = x - c, y - r
            else:
                gx, gy = x + r, y - c
            if not _in_bounds(area_model.width, area_model.height, gx, gy):
                return []
            gidx = _grid_index(area_model.width, gx, gy)
            h = int(tile_height) if tile_height is not None else int(area_model.tiles[gidx].height)
            edits.append(TileEdit(gidx, tid, ori, h))
    return edits


def paint_raw_tile(area_model, x, y, tile_id, orientation=0, tile_height=None):
    """Place a specific ``tile_id`` directly without auto-tiling."""
    if not _in_bounds(area_model.width, area_model.height, x, y):
        return []
    gidx = _grid_index(area_model.width, x, y)
    h = int(tile_height) if tile_height is not None else int(area_model.tiles[gidx].height)
    return [TileEdit(gidx, int(tile_id), int(orientation) % 4, h)]


def expand_brush_footprint(gx, gy, brush_size, width, height):
    """Return all valid ``(tx, ty)`` tile coordinates for a ``brush_size x brush_size`` brush."""
    size = max(1, min(3, int(brush_size or 1)))
    if size == 1:
        coords = [(int(gx), int(gy))]
    elif size == 2:
        coords = [(int(gx) + dx, int(gy) + dy) for dy in (0, 1) for dx in (0, 1)]
    else:
        coords = [(int(gx) + dx, int(gy) + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    return [
        (tx, ty) for tx, ty in coords
        if 0 <= tx < int(width) and 0 <= ty < int(height)
    ]
