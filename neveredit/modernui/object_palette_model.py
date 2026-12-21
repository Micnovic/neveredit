"""wx-free object palette model and blueprint-to-GIT instance converter.

Loads standard NWN ``*palstd.itp`` palette trees from :class:`ResourceLibrary`
and combines them with module/HAK custom blueprints for the core 3D object
categories (Creatures, Placeables, Doors, Waypoints, Items).
"""

import copy
import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from neveredit.file.GFFFile import GFFStruct


@dataclass(frozen=True)
class ObjectCategorySpec:
    """Metadata for one object category in the Object Palette."""

    key: str             # 'creature', 'placeable', 'door', 'waypoint', 'item', 'trigger', 'encounter', 'sound', 'store'
    label: str           # Display name in dropdown
    palette_resref: str  # e.g. 'creaturepalstd'
    blueprint_ext: str   # e.g. 'UTC'
    git_list_name: str   # e.g. 'Creature List'
    git_struct_id: int   # GFF struct ID inside the GIT list
    use_bearing: bool    # True -> X/Y/Z/Bearing; False -> XPosition/YPosition/ZPosition/XOrientation/YOrientation
    is_polygon: bool = False  # True for Triggers and Encounters (drawn by vertices)


CORE_OBJECT_CATEGORIES: Tuple[ObjectCategorySpec, ...] = (
    ObjectCategorySpec(
        key='creature',
        label='Creatures',
        palette_resref='creaturepalstd',
        blueprint_ext='UTC',
        git_list_name='Creature List',
        git_struct_id=4,
        use_bearing=False,
    ),
    ObjectCategorySpec(
        key='placeable',
        label='Placeables',
        palette_resref='placeablepalstd',
        blueprint_ext='UTP',
        git_list_name='Placeable List',
        git_struct_id=9,
        use_bearing=True,
    ),
    ObjectCategorySpec(
        key='door',
        label='Doors',
        palette_resref='doorpalstd',
        blueprint_ext='UTD',
        git_list_name='Door List',
        git_struct_id=8,
        use_bearing=True,
    ),
    ObjectCategorySpec(
        key='waypoint',
        label='Waypoints',
        palette_resref='waypointpalstd',
        blueprint_ext='UTW',
        git_list_name='WaypointList',
        git_struct_id=5,
        use_bearing=False,
    ),
    ObjectCategorySpec(
        key='item',
        label='Items',
        palette_resref='itempalstd',
        blueprint_ext='UTI',
        git_list_name='List',
        git_struct_id=0,
        use_bearing=False,
    ),
    ObjectCategorySpec(
        key='trigger',
        label='Triggers',
        palette_resref='triggerpalstd',
        blueprint_ext='UTT',
        git_list_name='TriggerList',
        git_struct_id=1,
        use_bearing=False,
        is_polygon=True,
    ),
    ObjectCategorySpec(
        key='encounter',
        label='Encounters',
        palette_resref='encounterpalstd',
        blueprint_ext='UTE',
        git_list_name='Encounter List',
        git_struct_id=7,
        use_bearing=False,
        is_polygon=True,
    ),
    ObjectCategorySpec(
        key='sound',
        label='Sounds',
        palette_resref='soundpalstd',
        blueprint_ext='UTS',
        git_list_name='SoundList',
        git_struct_id=6,
        use_bearing=False,
    ),
    ObjectCategorySpec(
        key='store',
        label='Stores',
        palette_resref='storepalstd',
        blueprint_ext='UTM',
        git_list_name='StoreList',
        git_struct_id=11,
        use_bearing=False,
    ),
)

CATEGORY_BY_KEY = {spec.key: spec for spec in CORE_OBJECT_CATEGORIES}


@dataclass
class PaletteNode:
    """One category folder or blueprint leaf in an object palette tree."""

    name: str
    category_key: str
    resref: Optional[str] = None
    source: str = 'game'
    children: List['PaletteNode'] = field(default_factory=list)

    @property
    def is_blueprint(self):
        return bool(self.resref)


def _struct_entry(struct, label, default=None):
    if struct is None or not hasattr(struct, 'entries'):
        return default
    if label in struct.entries:
        return struct.entries[label][0]
    return default


def _resolve_node_name(struct, resolver=None):
    strref = _struct_entry(struct, 'STRREF', None)
    if strref is not None and strref != 0xFFFFFFFF and resolver is not None:
        try:
            lookup_fn = getattr(resolver, 'lookup', None) or getattr(resolver, 'resolve', None)
            if lookup_fn is not None:
                text = lookup_fn(int(strref))
                if text:
                    return text
        except Exception:
            pass
    for field_name in ('NAME', 'DELETE_ME'):
        val = _struct_entry(struct, field_name, None)
        if val:
            if isinstance(val, (bytes, bytearray)):
                return bytes(val).decode('latin1', errors='replace').strip()
            return str(val).strip()
    resref = _struct_entry(struct, 'RESREF', None)
    if resref:
        return str(resref).rstrip('\0').strip()
    return '(unnamed)'


def _parse_itp_node(struct, category_key, resolver=None):
    name = _resolve_node_name(struct, resolver)
    raw_resref = _struct_entry(struct, 'RESREF', None)
    resref = None
    if raw_resref:
        if isinstance(raw_resref, (bytes, bytearray)):
            raw_resref = bytes(raw_resref).decode('latin1', errors='replace')
        resref = str(raw_resref).rstrip('\0').strip().lower() or None

    raw_children = _struct_entry(struct, 'LIST', None) or []
    children = [
        _parse_itp_node(child, category_key, resolver)
        for child in raw_children
    ]
    return PaletteNode(
        name=name,
        category_key=category_key,
        resref=resref,
        source='game',
        children=children,
    )


def parse_itp_palette(itp_gff, category_key, resolver=None):
    """Parse an ``.itp`` :class:`GFFFile` into a list of root :class:`PaletteNode`."""
    if itp_gff is None:
        return []
    root = itp_gff.getRoot() if hasattr(itp_gff, 'getRoot') else itp_gff
    main_list = _struct_entry(root, 'MAIN', None) or []
    return [_parse_itp_node(s, category_key, resolver) for s in main_list]


def build_object_palette(resources, category_key, resolver=None):
    """Build the palette tree for *category_key* from *resources*.

    Combines:
    1. Custom blueprints in the open module / HAKs (shown in a ``Custom`` folder).
    2. Standard NWN palette tree from ``<category>palstd.itp`` when game data is attached.
    """
    spec = CATEGORY_BY_KEY.get(category_key)
    if spec is None or resources is None:
        return []

    roots: List[PaletteNode] = []

    # 1. Custom blueprints from module / HAK
    custom_nodes: List[PaletteNode] = []
    if hasattr(resources, 'entries'):
        seen = set()
        for entry in resources.entries:
            if getattr(entry, 'ext', '').upper() != spec.blueprint_ext:
                continue
            source = str(getattr(entry, 'source', '')).casefold()
            if source not in ('module', 'hak'):
                continue
            resref = str(getattr(entry, 'resref', '')).rstrip('\0').strip().lower()
            if not resref or resref in seen:
                continue
            seen.add(resref)
            custom_nodes.append(PaletteNode(
                name=resref,
                category_key=category_key,
                resref=resref,
                source=source,
            ))
    if custom_nodes:
        custom_nodes.sort(key=lambda n: n.name.casefold())
        roots.append(PaletteNode(
            name='Custom ({})'.format(len(custom_nodes)),
            category_key=category_key,
            resref=None,
            source='module',
            children=custom_nodes,
        ))

    # 2. Standard game palette (.itp)
    if hasattr(resources, 'get_parsed_resource'):
        itp_gff = resources.get_parsed_resource(spec.palette_resref, 'ITP')
        if itp_gff is not None:
            roots.extend(parse_itp_palette(itp_gff, category_key, resolver=resolver))

    return roots


def filter_palette_by_origin(nodes, mode='all'):
    """Filter palette tree by origin: ``'all'``, ``'standard'`` (game), or ``'custom'`` (module/hak)."""
    clean = str(mode or 'all').strip().casefold()
    if clean not in ('standard', 'custom'):
        return list(nodes or ())

    def _keep_leaf(node):
        src = str(getattr(node, 'source', 'game') or 'game').casefold()
        if clean == 'standard':
            return src == 'game'
        return src != 'game'

    out = []
    for node in (nodes or ()):
        if node.is_blueprint:
            if _keep_leaf(node):
                out.append(node)
        else:
            kids = filter_palette_by_origin(node.children, clean)
            if kids:
                out.append(PaletteNode(
                    name=node.name,
                    category_key=node.category_key,
                    resref=None,
                    source=node.source,
                    children=kids,
                ))
    return out


def filter_palette_nodes(nodes, query):
    """Return a pruned copy of *nodes* keeping branches matching *query*."""
    terms = str(query or '').casefold().split()
    if not terms:
        return list(nodes)

    result = []
    for node in nodes:
        if node.is_blueprint:
            haystack = '{} {}'.format(node.name, node.resref or '').casefold()
            if all(term in haystack for term in terms):
                result.append(node)
        else:
            matched_children = filter_palette_nodes(node.children, query)
            if matched_children:
                result.append(PaletteNode(
                    name=node.name,
                    category_key=node.category_key,
                    resref=None,
                    source=node.source,
                    children=matched_children,
                ))
    return result


def _set_or_add(struct, name, value, gff_type):
    if name in struct.entries:
        struct.entries[name] = (value, struct.entries[name][1])
    else:
        struct.add(name, value, gff_type)


def blueprint_to_git_struct(blueprint_gff, category_key, x, y, z=0.0,
                            bearing_deg=0.0, template_resref=None,
                            polygon_points=None):
    """Convert a blueprint ``GFFFile`` (or root ``GFFStruct``) into a GIT instance struct."""
    spec = CATEGORY_BY_KEY[category_key]
    if blueprint_gff is not None:
        src_root = (
            blueprint_gff.getRoot()
            if hasattr(blueprint_gff, 'getRoot')
            else blueprint_gff
        )
        inst = copy.deepcopy(src_root)
    else:
        inst = GFFStruct(spec.git_struct_id)

    inst.type = spec.git_struct_id

    # Strip blueprint-only fields
    for field_name in ('Comment', 'PaletteID'):
        if field_name in inst.entries:
            del inst.entries[field_name]

    if template_resref:
        _set_or_add(inst, 'TemplateResRef', str(template_resref).strip().lower(), 'ResRef')

    if spec.is_polygon:
        pts = list(polygon_points or ())
        if pts:
            ox, oy, oz = float(pts[0][0]), float(pts[0][1]), float(pts[0][2])
        else:
            ox, oy, oz = float(x), float(y), float(z)
            pts = [
                (ox - 2.0, oy - 2.0, oz),
                (ox + 2.0, oy - 2.0, oz),
                (ox + 2.0, oy + 2.0, oz),
                (ox - 2.0, oy + 2.0, oz),
            ]
        _set_or_add(inst, 'XPosition', ox, 'FLOAT')
        _set_or_add(inst, 'YPosition', oy, 'FLOAT')
        _set_or_add(inst, 'ZPosition', oz, 'FLOAT')

        geom = []
        if category_key == 'trigger':
            for px, py, pz in pts:
                s = GFFStruct(3)
                s.add('PointX', float(px) - ox, 'FLOAT')
                s.add('PointY', float(py) - oy, 'FLOAT')
                s.add('PointZ', float(pz) - oz, 'FLOAT')
                geom.append(s)
        else:
            # Encounter
            for px, py, pz in pts:
                s = GFFStruct(1)
                s.add('X', float(px) - ox, 'FLOAT')
                s.add('Y', float(py) - oy, 'FLOAT')
                s.add('Z', float(pz) - oz, 'FLOAT')
                geom.append(s)
            if 'SpawnPointList' not in inst.entries:
                inst.add('SpawnPointList', [], 'List')
        _set_or_add(inst, 'Geometry', geom, 'List')
        return inst

    rad = math.radians(float(bearing_deg) % 360.0)
    if spec.use_bearing:
        _set_or_add(inst, 'X', float(x), 'FLOAT')
        _set_or_add(inst, 'Y', float(y), 'FLOAT')
        _set_or_add(inst, 'Z', float(z), 'FLOAT')
        _set_or_add(inst, 'Bearing', float(rad), 'FLOAT')
    else:
        _set_or_add(inst, 'XPosition', float(x), 'FLOAT')
        _set_or_add(inst, 'YPosition', float(y), 'FLOAT')
        _set_or_add(inst, 'ZPosition', float(z), 'FLOAT')
        _set_or_add(inst, 'XOrientation', float(math.cos(rad)), 'FLOAT')
        _set_or_add(inst, 'YOrientation', float(math.sin(rad)), 'FLOAT')

    return inst
