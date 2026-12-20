"""wx-free read-only model of a Neverwinter Nights area map.

The legacy :class:`neveredit.game.Area` and :mod:`neveredit.ui.MapWindow` tie
tile and object data to a global ResourceManager and an OpenGL window. Viewers
only need the grid, tile metadata and object positions, so this module reads
ARE/GIT GFFs directly and keeps the result plain and inert.
"""

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from neveredit.file.GFFFile import GFFFile

from .object_models import CreatureModel
from .strrefs import StrRefResolver


TILE_SIZE = 10.0

OBJECT_LISTS = (
    ('Creature List', 'creature'),
    ('Door List', 'door'),
    ('Placeable List', 'placeable'),
    ('WaypointList', 'waypoint'),
    ('Encounter List', 'encounter'),
    ('TriggerList', 'trigger'),
    ('SoundList', 'sound'),
    ('StoreList', 'store'),
    ('List', 'item'),
)


@dataclass(frozen=True)
class TileCell:
    """One tile in an ARE ``Tile_List``."""

    tile_id: int = -1
    orientation: int = 0
    height: int = 0
    image_resref: Optional[str] = None
    model_resref: Optional[str] = None
    tile_index: int = -1

    @property
    def has_image(self):
        return bool(self.image_resref)


@dataclass(frozen=True)
class MapObject:
    """An object instance placed in a GIT file."""

    kind: str
    label: str
    tag: str
    template: str
    x: float
    y: float
    z: float = 0.0
    bearing: float = 0.0
    tile_x: int = 0
    tile_y: int = 0
    # A tuple keeps room for part-based creatures, which will expand to several
    # body-part MDLs without changing the scene or renderer.
    model_resrefs: Tuple[str, ...] = ()
    # Resolved part-based creature; ``None`` unless the appearance uses
    # ``MODELTYPE=P`` and every part could be resolved.
    creature: Optional[CreatureModel] = None
    # World-space trigger/encounter polygon, stored as local offsets in GIT.
    footprint: Tuple[Tuple[float, float, float], ...] = ()
    list_name: str = ''
    list_index: int = -1
    animation_state: int = 0
    vt_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    vt_rotate: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    vt_translate: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    sound_min_dist: float = 0.0
    sound_max_dist: float = 0.0

    @property
    def model_resref(self):
        """The first MDL resref, or ``None`` for marker-only objects."""
        return self.model_resrefs[0] if self.model_resrefs else None


@dataclass
class AreaMapModel:
    """Read-only area geometry and placed instances."""

    name: str
    resref: str = ''
    width: int = 0
    height: int = 0
    tileset: str = ''
    tiles: List[TileCell] = field(default_factory=list)
    objects: List[MapObject] = field(default_factory=list)

    @property
    def summary(self):
        return '{}x{} tiles, {} objects'.format(
            self.width, self.height, len(self.objects),
        )

    @property
    def is_empty(self):
        return self.width <= 0 or self.height <= 0


def _field(struct, label, default=None):
    # getInterpretedEntry() turns CExoLocString tuples into objects the
    # StrRefResolver can format; __getitem__ would expose the raw tuple.
    try:
        value = struct.getInterpretedEntry(label)
    except Exception:
        try:
            value = struct[label]
        except Exception:
            return default
    return default if value is None else value


def _entries(struct, label):
    value = _field(struct, label)
    if value is None:
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _as_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _text(value, resolver=None):
    if value is None:
        return ''
    is_loc_string = hasattr(value, 'locStrings') or (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[1], (list, tuple))
    )
    if resolver is not None and is_loc_string:
        return resolver.format_loc_string(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('latin1', errors='replace')
    if hasattr(value, 'getString'):
        try:
            return value.getString()
        except Exception:
            return ''
    return str(value)


def _tileset_option(tileset, section, option):
    """Read one option from a ConfigParser-like or dict-like tileset."""
    if tileset is None:
        return None
    if hasattr(tileset, 'has_section') and hasattr(tileset, 'get'):
        try:
            return tileset.get(section, option)
        except Exception:
            return None
    if isinstance(tileset, dict):
        values = tileset.get(section)
        if isinstance(values, dict):
            for key in (option, option.lower(), option.upper()):
                if key in values:
                    return values[key]
    return None


def _tile_images(tileset, tile_structs):
    result: Dict[int, str] = {}
    for struct in tile_structs:
        tile_id = _as_int(_field(struct, 'Tile_ID'), -1)
        if tile_id < 0 or tile_id in result:
            continue
        image = _tileset_option(
            tileset, 'TILE{}'.format(tile_id), 'Imagemap2D',
        )
        if image:
            result[tile_id] = str(image).strip().lower()
    return result


def _tile_models(tileset, tile_structs):
    result: Dict[int, str] = {}
    for struct in tile_structs:
        tile_id = _as_int(_field(struct, 'Tile_ID'), -1)
        if tile_id < 0 or tile_id in result:
            continue
        model = _tileset_option(tileset, 'TILE{}'.format(tile_id), 'model')
        if model:
            result[tile_id] = str(model).strip().lower()
    return result


def _tile_cells(root, width, height, tileset):
    structs = _entries(root, 'Tile_List')
    images = _tile_images(tileset, structs)
    models = _tile_models(tileset, structs)
    cells = []
    for struct in structs[:width * height]:
        tile_id = _as_int(_field(struct, 'Tile_ID'), -1)
        cells.append(TileCell(
            tile_id=tile_id,
            orientation=_as_int(_field(struct, 'Tile_Orientation'), 0) % 4,
            height=_as_int(_field(struct, 'Tile_Height'), 0),
            image_resref=images.get(tile_id),
            model_resref=models.get(tile_id),
        ))
    while len(cells) < width * height:
        cells.append(TileCell())
    return cells


def _position(struct):
    x = _field(struct, 'XPosition')
    y = _field(struct, 'YPosition')
    z = _field(struct, 'ZPosition')
    if x is None:
        x = _field(struct, 'X')
    if y is None:
        y = _field(struct, 'Y')
    if z is None:
        z = _field(struct, 'Z')
    return _as_float(x), _as_float(y), _as_float(z)


def _footprint(struct, x, y, z):
    """Read a GIT ``Geometry`` list as world-space points.

    Triggers write ``PointX/Y/Z`` and encounters write ``X/Y/Z``. Both store
    offsets relative to the instance's own position.
    """
    points = []
    for point in _entries(struct, 'Geometry'):
        px = _field(point, 'PointX')
        py = _field(point, 'PointY')
        pz = _field(point, 'PointZ')
        if px is None:
            px = _field(point, 'X')
        if py is None:
            py = _field(point, 'Y')
        if pz is None:
            pz = _field(point, 'Z')
        if px is None or py is None:
            continue
        points.append((
            x + _as_float(px),
            y + _as_float(py),
            z + _as_float(pz),
        ))
    return tuple(points)


def _bearing(struct):
    """Return an object bearing in degrees.

    NWN stores situated-object ``Bearing`` in radians and creatures/waypoints
    as an ``XOrientation``/``YOrientation`` unit vector. Normalising here keeps
    the 2D detail text and both 3D markers and models consistent.
    """
    bearing = _field(struct, 'Bearing')
    if bearing is not None:
        return math.degrees(_as_float(bearing))
    x = _field(struct, 'XOrientation')
    y = _field(struct, 'YOrientation')
    if x is not None or y is not None:
        return math.degrees(math.atan2(_as_float(y), _as_float(x)))
    return 0.0


def _object_label(struct, kind, tag, template, resolver):
    def label_field(name):
        return _text(_field(struct, name), resolver)

    if kind == 'creature':
        name = ' '.join(filter(None, (
            label_field('FirstName'), label_field('LastName'),
        )))
    else:
        name = label_field('LocName') or label_field('LocalizedName')
    return name or tag or template or kind


def _map_objects(root, width, height, resolver, object_models=None):
    objects = []
    for label, kind in OBJECT_LISTS:
        for list_index, struct in enumerate(_entries(root, label)):
            x, y, z = _position(struct)
            tag = _text(_field(struct, 'Tag'), resolver)
            template = _text(_field(struct, 'TemplateResRef'), resolver)
            model_resrefs = ()
            creature = None
            footprint = _footprint(struct, x, y, z) if kind in (
                'trigger', 'encounter',
            ) else ()
            if object_models is not None:
                model_resrefs = tuple(
                    object_models.resolve_models(kind, struct, template)
                )
                resolve_creature = getattr(object_models, 'resolve_creature', None)
                if kind == 'creature' and resolve_creature is not None:
                    creature = resolve_creature(struct, template)
            anim_state = 0
            try:
                anim_state = int(_field(struct, 'AnimationState', 0) or 0)
            except (TypeError, ValueError):
                anim_state = 0
            sound_min = 0.0
            sound_max = 0.0
            if kind == 'sound':
                try:
                    sound_min = max(0.0, float(_field(struct, 'MinDistance', 0.0) or 0.0))
                    sound_max = max(0.0, float(_field(struct, 'MaxDistance', 0.0) or 0.0))
                except (TypeError, ValueError):
                    sound_min, sound_max = 0.0, 0.0
            objects.append(MapObject(
                kind=kind,
                label=_object_label(struct, kind, tag, template, resolver),
                tag=tag,
                template=template,
                x=x,
                y=y,
                z=z,
                bearing=_bearing(struct),
                tile_x=_clamp_tile(x, width),
                tile_y=_clamp_tile(y, height),
                model_resrefs=model_resrefs,
                creature=creature,
                footprint=footprint,
                list_name=label,
                list_index=list_index,
                animation_state=anim_state,
                sound_min_dist=sound_min,
                sound_max_dist=sound_max,
                **_extract_vt_kwargs(struct),
            ))
    return objects


def _extract_vt_kwargs(struct):
    from neveredit.edit.area_commands import read_visual_transform
    vt = read_visual_transform(struct)
    return {
        'vt_scale': (vt['scale_x'], vt['scale_y'], vt['scale_z']),
        'vt_rotate': (vt['rotate_x'], vt['rotate_y'], vt['rotate_z']),
        'vt_translate': (vt['translate_x'], vt['translate_y'], vt['translate_z']),
    }


def _clamp_tile(position, size):
    if size <= 0:
        return 0
    index = int(math.floor(position / TILE_SIZE))
    return max(0, min(size - 1, index))


def tile_detail(model, x, y):
    """Return read-only detail text for tile *(x, y)* of *model*."""
    index = y * model.width + x
    tile = model.tiles[index] if index < len(model.tiles) else None
    lines = ['Tile ({}, {})'.format(x, y), '']
    if tile is None:
        lines.append('(no tile data)')
        return '\n'.join(lines)
    lines.extend((
        'Tile ID: {}'.format(tile.tile_id),
        'Orientation: {}'.format(tile.orientation),
        'Height: {}'.format(tile.height),
    ))
    if tile.image_resref:
        lines.append('Image: {}'.format(tile.image_resref))
    if getattr(tile, 'model_resref', None):
        lines.append('Model: {}'.format(tile.model_resref))
    return '\n'.join(lines)


def object_detail(obj):
    """Return read-only detail text for a placed object."""
    lines = [
        '{}: {}'.format(obj.kind.capitalize(), obj.label),
        '',
        'Tag: {}'.format(obj.tag or '(none)'),
        'Template: {}'.format(obj.template or '(none)'),
        'Position: ({:.2f}, {:.2f}, {:.2f})'.format(obj.x, obj.y, obj.z),
        'Tile: ({}, {})'.format(obj.tile_x, obj.tile_y),
    ]
    if obj.bearing:
        lines.append('Bearing: {:.2f} deg'.format(obj.bearing))
    footprint = getattr(obj, 'footprint', ())
    if footprint:
        lines.append('Geometry: {} points'.format(len(footprint)))
    if getattr(obj, 'model_resref', None):
        lines.append('Model: {}'.format(obj.model_resref))
    return '\n'.join(lines)


def tileset_resref(gff):
    """Return the ``Tileset`` resref of ARE GFF *gff*, or an empty string."""
    if not isinstance(gff, GFFFile) or gff.getRoot() is None:
        return ''
    return _text(_field(gff.getRoot(), 'Tileset'))


def build_area_map_model(
        gff, git=None, tileset=None, name='', resref='', resolver=None,
        object_models=None):
    """Return a read-only :class:`AreaMapModel` for ARE GFF *gff*.

    *git* supplies placed instances; *tileset* is an optional parsed ``.set``
    used to resolve tile image resrefs. *resolver* formats localized names of
    placed objects and *object_models* optionally resolves their MDL resrefs.
    Missing companions yield a still-usable grid rather than an exception.
    """
    resolver = resolver or StrRefResolver()
    name = name or resref
    if not isinstance(gff, GFFFile) or gff.getRoot() is None:
        return AreaMapModel(name=name, resref=resref)

    root = gff.getRoot()
    width = max(0, _as_int(_field(root, 'Width'), 0))
    height = max(0, _as_int(_field(root, 'Height'), 0))
    tileset_name = _text(_field(root, 'Tileset'))

    git_root = git.getRoot() if isinstance(git, GFFFile) else None
    objects = (_map_objects(
        git_root, width, height, resolver, object_models=object_models,
    ) if git_root is not None else [])

    return AreaMapModel(
        name=name,
        resref=resref,
        width=width,
        height=height,
        tileset=tileset_name,
        tiles=_tile_cells(root, width, height, tileset),
        objects=objects,
    )
