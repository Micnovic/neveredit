"""wx-free tileset metadata model for NWN ``.set`` files.

Reads ``[GENERAL]``, ``[TERRAINS]``, ``[CROSSERS]``, ``[GROUPS]``,
``[PRIMARY RULES]``, ``[SECONDARY RULES]``, and ``[TILE*]`` sections from a
parsed ``ConfigParser`` (as returned by :meth:`ResourceLibrary.get_tileset`)
so the Tile Palette and auto-tiling solver can present Aurora-style brushes
(Terrains, Crossers, Groups, and raw Tiles) for the active area's tileset.
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple

CORNERS = ('TopLeft', 'TopRight', 'BottomRight', 'BottomLeft')
CORNER_HEIGHTS = (
    'TopLeftHeight', 'TopRightHeight', 'BottomRightHeight', 'BottomLeftHeight',
)
SIDES = ('Top', 'Right', 'Bottom', 'Left')


def _get(parser, section, option, default=''):
    if parser is None:
        return default
    try:
        if parser.has_option(section, option):
            return parser.get(section, option).strip()
    except Exception:
        pass
    return default


def _get_int(parser, section, option, default=0):
    raw = _get(parser, section, option, '')
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        try:
            return int(float(raw))
        except ValueError:
            return default


def _get_float(parser, section, option, default=0.0):
    raw = _get(parser, section, option, '')
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _resolve_label(name, strref, resolver=None):
    if resolver is not None and strref is not None and strref >= 0:
        try:
            resolved = resolver.resolve(strref)
            if resolved:
                return resolved
        except Exception:
            pass
    return name or ''


def rotate_quad(values, orientation):
    """Rotate a 4-tuple (corners or sides) CCW by ``orientation * 90`` deg."""
    o = int(orientation) % 4
    if o == 0:
        return tuple(values)
    return tuple(values[o:]) + tuple(values[:o])


@dataclass(frozen=True)
class TerrainBrush:
    """One terrain brush from ``[TERRAIN*]`` (e.g. Grass, Trees, Water)."""

    name: str
    label: str
    strref: int = -1
    preview_tile_id: Optional[int] = None
    preview_image: Optional[str] = None


@dataclass(frozen=True)
class CrosserBrush:
    """One linear crosser brush from ``[CROSSER*]`` (e.g. Road, Stream)."""

    name: str
    label: str
    strref: int = -1
    preview_tile_id: Optional[int] = None
    preview_image: Optional[str] = None


@dataclass(frozen=True)
class GroupBrush:
    """One multi-tile feature from ``[GROUP*]`` (e.g. Tavern, Gate)."""

    index: int
    name: str
    label: str
    rows: int
    cols: int
    tile_ids: Tuple[int, ...]
    strref: int = -1
    preview_tile_id: Optional[int] = None
    preview_image: Optional[str] = None


@dataclass(frozen=True)
class TileDoorSlot:
    """A doorway anchor defined in ``[TILE<n>DOOR<d>]`` of a ``.set`` file."""

    x: float
    y: float
    z: float = 0.0
    orientation: float = 0.0  # degrees


@dataclass(frozen=True)
class TileDefinition:
    """Metadata for one ``[TILE*]`` entry in a ``.set`` file."""

    tile_id: int
    model: str
    image_resref: Optional[str]
    corners: Tuple[str, str, str, str]
    corner_heights: Tuple[int, int, int, int]
    sides: Tuple[str, str, str, str]
    in_group: bool = False
    doors: Tuple[TileDoorSlot, ...] = ()

    def rotated_corners(self, orientation):
        return rotate_quad(self.corners, orientation)

    def rotated_heights(self, orientation):
        return rotate_quad(self.corner_heights, orientation)

    def rotated_sides(self, orientation):
        return rotate_quad(self.sides, orientation)


@dataclass(frozen=True)
class TileRule:
    """Placement/transition rule from ``[PRIMARY RULES]`` / ``[SECONDARY RULES]``."""

    placed: str
    adjacent: str
    changed: str


@dataclass
class TilesetCatalog:
    """Parsed tileset catalog with fast signature lookup for auto-tiling."""

    resref: str
    name: str = ''
    display_name: str = ''
    tileset_type: str = ''
    height_transition: float = 5.0
    default_terrain: str = ''
    terrains: List[TerrainBrush] = field(default_factory=list)
    crossers: List[CrosserBrush] = field(default_factory=list)
    groups: List[GroupBrush] = field(default_factory=list)
    tiles: Dict[int, TileDefinition] = field(default_factory=dict)
    rules: List[TileRule] = field(default_factory=list)

    # Cached index: (corners, heights, sides) -> list of (tile_id, orientation)
    _sig_index: Dict[tuple, List[Tuple[int, int]]] = field(
        default_factory=dict, repr=False,
    )
    # Relaxed index ignoring corner_heights: (corners, sides) -> list of (tile_id, orientation)
    _flat_index: Dict[tuple, List[Tuple[int, int]]] = field(
        default_factory=dict, repr=False,
    )

    def build_indices(self):
        """Index all non-group tiles across all 4 orientations."""
        self._sig_index.clear()
        self._flat_index.clear()
        for tid, tdef in sorted(self.tiles.items()):
            if tdef.in_group:
                continue
            for ori in range(4):
                rc = tuple(c.casefold() for c in tdef.rotated_corners(ori))
                rh = tdef.rotated_heights(ori)
                rs = tuple(s.casefold() for s in tdef.rotated_sides(ori))
                self._sig_index.setdefault((rc, rh, rs), []).append((tid, ori))
                self._flat_index.setdefault((rc, rs), []).append((tid, ori))

    def find_exact(self, corners, heights, sides):
        """Return matching ``(tile_id, orientation)`` candidates for exact signature."""
        key = (
            tuple(str(c or '').casefold() for c in corners),
            tuple(int(h) for h in heights),
            tuple(str(s or '').casefold() for s in sides),
        )
        return list(self._sig_index.get(key, ()))

    def find_ignoring_heights(self, corners, sides):
        """Return matching ``(tile_id, orientation)`` candidates ignoring corner heights."""
        key = (
            tuple(str(c or '').casefold() for c in corners),
            tuple(str(s or '').casefold() for s in sides),
        )
        return list(self._flat_index.get(key, ()))

    def rule_fallback(self, placed, adjacent):
        """Return the ``Changed`` terrain/crosser from rules, or ``None``."""
        p = str(placed or '').casefold()
        a = str(adjacent or '').casefold()
        for rule in self.rules:
            if rule.placed.casefold() == p and rule.adjacent.casefold() == a:
                return rule.changed
        return None

    @property
    def standard_tiles(self):
        """All non-group tiles sorted by ``tile_id``."""
        return [
            t for _, t in sorted(self.tiles.items()) if not t.in_group
        ]

    @property
    def all_tiles(self):
        """All tiles (including group tiles) sorted by ``tile_id``."""
        return [t for _, t in sorted(self.tiles.items())]


def build_tileset_catalog(parser, resref='', resolver=None):
    """Build a :class:`TilesetCatalog` from a parsed ``.set`` ``ConfigParser``."""
    if parser is None:
        return TilesetCatalog(resref=resref or '', display_name=resref or '')

    gen_name = _get(parser, 'GENERAL', 'Name', resref or '')
    gen_strref = _get_int(parser, 'GENERAL', 'DisplayName', -1)
    display_name = _resolve_label(gen_name, gen_strref, resolver) or resref or ''
    tileset_type = _get(parser, 'GENERAL', 'Type', '')
    height_transition = _get_float(parser, 'GENERAL', 'HeightTransition', 5.0)
    default_terrain = (
        _get(parser, 'GENERAL', 'Default', '')
        or _get(parser, 'GENERAL', 'DefaultTerrain', '')
        or _get(parser, 'GENERAL', 'Floor', '')
    )

    # 1. Groups (collect group tile IDs first so we can mark TileDefinition.in_group)
    group_count = _get_int(parser, 'GROUPS', 'Count', 0)
    group_tile_ids = set()
    raw_groups = []
    for gi in range(group_count):
        sec = 'GROUP{}'.format(gi)
        if not parser.has_section(sec):
            continue
        rows = max(1, _get_int(parser, sec, 'Rows', 1))
        cols = max(1, _get_int(parser, sec, 'Columns', 1))
        tids = []
        for k in range(rows * cols):
            tid = _get_int(parser, sec, 'Tile{}'.format(k), -1)
            tids.append(tid)
            if tid >= 0:
                group_tile_ids.add(tid)
        gname = _get(parser, sec, 'Name', 'Group {}'.format(gi))
        gstrref = _get_int(parser, sec, 'StrRef', -1)
        glabel = _resolve_label(gname, gstrref, resolver) or gname
        raw_groups.append((gi, gname, glabel, rows, cols, tuple(tids), gstrref))

    # 2. Tiles
    tile_count = _get_int(parser, 'TILES', 'Count', 0)
    tiles: Dict[int, TileDefinition] = {}
    for tid in range(tile_count):
        sec = 'TILE{}'.format(tid)
        if not parser.has_section(sec):
            continue
        model = _get(parser, sec, 'Model', '').lower()
        img = _get(parser, sec, 'ImageMap2D', '').lower() or None
        corners = tuple(_get(parser, sec, c, '') for c in CORNERS)
        heights = tuple(_get_int(parser, sec, h, 0) for h in CORNER_HEIGHTS)
        sides = tuple(_get(parser, sec, s, '') for s in SIDES)
        door_count = _get_int(parser, sec, 'Doors', 0)
        door_slots: List[TileDoorSlot] = []
        for di in range(door_count):
            dsec = 'TILE{}DOOR{}'.format(tid, di)
            if not parser.has_section(dsec):
                continue
            door_slots.append(TileDoorSlot(
                x=_get_float(parser, dsec, 'X', 0.0),
                y=_get_float(parser, dsec, 'Y', 0.0),
                z=_get_float(parser, dsec, 'Z', 0.0),
                orientation=_get_float(parser, dsec, 'Orientation', 0.0),
            ))
        tiles[tid] = TileDefinition(
            tile_id=tid,
            model=model,
            image_resref=img,
            corners=corners,
            corner_heights=heights,
            sides=sides,
            in_group=tid in group_tile_ids,
            doors=tuple(door_slots),
        )

    # 3. Terrains with representative preview tile
    terrain_count = (
        _get_int(parser, 'TERRAIN TYPES', 'Count', 0)
        or _get_int(parser, 'TERRAINS', 'Count', 0)
    )
    terrains: List[TerrainBrush] = []
    for ti in range(terrain_count):
        sec = 'TERRAIN{}'.format(ti)
        if not parser.has_section(sec):
            continue
        tname = _get(parser, sec, 'Name', '')
        if not tname:
            continue
        tstrref = _get_int(parser, sec, 'StrRef', -1)
        tlabel = _resolve_label(tname, tstrref, resolver) or tname
        preview_tid, preview_img = _find_terrain_preview(tiles, tname)
        terrains.append(TerrainBrush(
            name=tname,
            label=tlabel,
            strref=tstrref,
            preview_tile_id=preview_tid,
            preview_image=preview_img,
        ))

    if not default_terrain and terrains:
        default_terrain = terrains[0].name

    # 4. Crossers with representative preview tile
    crosser_count = (
        _get_int(parser, 'CROSSER TYPES', 'Count', 0)
        or _get_int(parser, 'CROSSERS', 'Count', 0)
    )
    crossers: List[CrosserBrush] = []
    for ci in range(crosser_count):
        sec = 'CROSSER{}'.format(ci)
        if not parser.has_section(sec):
            continue
        cname = _get(parser, sec, 'Name', '')
        if not cname:
            continue
        cstrref = _get_int(parser, sec, 'StrRef', -1)
        clabel = _resolve_label(cname, cstrref, resolver) or cname
        preview_tid, preview_img = _find_crosser_preview(tiles, cname)
        crossers.append(CrosserBrush(
            name=cname,
            label=clabel,
            strref=cstrref,
            preview_tile_id=preview_tid,
            preview_image=preview_img,
        ))

    # 5. Groups with preview tile
    groups: List[GroupBrush] = []
    for gi, gname, glabel, rows, cols, tids, gstrref in raw_groups:
        preview_tid = next((t for t in tids if t in tiles), None)
        preview_img = tiles[preview_tid].image_resref if preview_tid is not None else None
        groups.append(GroupBrush(
            index=gi,
            name=gname,
            label=glabel,
            rows=rows,
            cols=cols,
            tile_ids=tids,
            strref=gstrref,
            preview_tile_id=preview_tid,
            preview_image=preview_img,
        ))

    # 6. Rules
    rules: List[TileRule] = []
    for section_name, prefix in (
        ('PRIMARY RULES', 'PRIMARY RULE'),
        ('SECONDARY RULES', 'SECONDARY RULE'),
    ):
        rcount = _get_int(parser, section_name, 'Count', 0)
        for ri in range(rcount):
            sec = '{}{}'.format(prefix, ri)
            if not parser.has_section(sec):
                continue
            placed = _get(parser, sec, 'Placed', '')
            adjacent = _get(parser, sec, 'Adjacent', '')
            changed = _get(parser, sec, 'Changed', '')
            if placed and adjacent and changed:
                rules.append(TileRule(placed=placed, adjacent=adjacent, changed=changed))

    catalog = TilesetCatalog(
        resref=resref or '',
        name=gen_name,
        display_name=display_name,
        tileset_type=tileset_type,
        height_transition=height_transition,
        default_terrain=default_terrain,
        terrains=terrains,
        crossers=crossers,
        groups=groups,
        tiles=tiles,
        rules=rules,
    )
    catalog.build_indices()
    return catalog


def _find_terrain_preview(tiles, terrain_name):
    wanted = terrain_name.casefold()
    # Prefer a flat, non-group tile with all 4 corners == terrain and no crossers.
    fallback = None
    for tid, tdef in sorted(tiles.items()):
        if tdef.in_group:
            continue
        all_match = all(c.casefold() == wanted for c in tdef.corners)
        if all_match and all(not s for s in tdef.sides):
            return tid, tdef.image_resref
        if fallback is None and any(c.casefold() == wanted for c in tdef.corners):
            fallback = (tid, tdef.image_resref)
    return fallback if fallback is not None else (None, None)


def _find_crosser_preview(tiles, crosser_name):
    wanted = crosser_name.casefold()
    # Prefer a straight crosser tile (2 opposite sides), otherwise any tile with it.
    fallback = None
    for tid, tdef in sorted(tiles.items()):
        if tdef.in_group:
            continue
        matches = [s.casefold() == wanted for s in tdef.sides]
        if (matches[0] and matches[2] and not matches[1] and not matches[3]) or (
            matches[1] and matches[3] and not matches[0] and not matches[2]
        ):
            return tid, tdef.image_resref
        if fallback is None and any(matches):
            fallback = (tid, tdef.image_resref)
    return fallback if fallback is not None else (None, None)


def snap_door_to_tile_doorway(tile_x, tile_y, world_x, world_y, tile_z,
                              tile_orientation, tile_def, max_snap_dist=3.5):
    """Snap ``(world_x, world_y)`` to the nearest ``TileDoorSlot`` on *tile_def*.

    Returns ``(wx, wy, wz, bearing_deg)`` or ``None`` if no doorway is within
    *max_snap_dist* meters.
    """
    if tile_def is None or not getattr(tile_def, 'doors', ()):
        return None
    cx = (int(tile_x) + 0.5) * 10.0
    cy = (int(tile_y) + 0.5) * 10.0
    ori_deg = (int(tile_orientation) % 4) * 90.0
    rad = math.radians(ori_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    best = None
    best_d2 = float(max_snap_dist) ** 2
    for slot in tile_def.doors:
        rx = slot.x * cos_a - slot.y * sin_a
        ry = slot.x * sin_a + slot.y * cos_a
        wx = cx + rx
        wy = cy + ry
        wz = float(tile_z) + float(slot.z)
        d2 = (wx - world_x) ** 2 + (wy - world_y) ** 2
        if d2 <= best_d2:
            best_d2 = d2
            best = (wx, wy, wz, (float(slot.orientation) + ori_deg) % 360.0)
    return best
