"""wx-free Area Wizard factory for creating ARE + GIT + GIC area triplets."""

import io
import random

from neveredit.edit.commands import AddFieldCommand, InsertListItemCommand
from neveredit.edit.gff_path import FieldStep, GFFPath
from neveredit.edit.module_factory import validate_resref
from neveredit.file.GFFFile import GFFFile, GFFStruct


COMMON_TILESETS = (
    ('ttr01', 'Rural (ttr01)'),
    ('ttf01', 'Forest (ttf01)'),
    ('tcn01', 'City Exterior (tcn01)'),
    ('tic01', 'City Interior (tic01)'),
    ('tds01', 'Dungeon (tds01)'),
    ('tdc01', 'Crypt (tdc01)'),
    ('tcm01', 'Castle Interior (tcm01)'),
    ('tde01', 'Cavern (tde01)'),
    ('tti01', 'Microset / Inn (tti01)'),
    ('tin01', 'Castle Exterior (tin01)'),
    ('tts01', 'Winter Rural (tts01)'),
    ('ttd01', 'Desert (ttd01)'),
    ('tno01', 'Rural Winter (tno01)'),
)

_GIT_LIST_NAMES = (
    'Creature List',
    'Door List',
    'Encounter List',
    'List',
    'Placeable List',
    'SoundList',
    'StoreList',
    'TriggerList',
    'WaypointList',
)


def make_default_tile_struct(tile_id=0, orientation=0):
    """Create a valid NWN ARE ``Tile_List`` struct."""
    s = GFFStruct(1)
    s.add('Tile_ID', int(tile_id), 'INT')
    s.add('Tile_Orientation', int(orientation) % 4, 'INT')
    s.add('Tile_Height', 0, 'INT')
    s.add('Tile_MainLight1', 0, 'BYTE')
    s.add('Tile_MainLight2', 0, 'BYTE')
    s.add('Tile_SrcLight1', 0, 'BYTE')
    s.add('Tile_SrcLight2', 0, 'BYTE')
    s.add('Tile_AnimLoop1', 1, 'BYTE')
    s.add('Tile_AnimLoop2', 1, 'BYTE')
    s.add('Tile_AnimLoop3', 1, 'BYTE')
    return s


def create_area_gffs(
    resref,
    name='New Area',
    tileset='ttr01',
    width=4,
    height=4,
    interior=False,
    underground=False,
    natural=True,
    default_tile_id=0,
    tile_candidates=None,
    rng=None,
):
    """Build valid ``(are_gff, git_gff, gic_gff)`` for a new NWN area."""
    clean_resref = validate_resref(resref)
    clean_tileset = validate_resref(tileset)
    w = max(1, min(32, int(width)))
    h = max(1, min(32, int(height)))
    flags = (1 if interior else 0) | (2 if underground else 0) | (4 if natural else 0)

    # ARE
    are = GFFFile()
    are.type = 'ARE '
    are.version = 'V3.2'
    are_root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = are_root
    are_root.add('ID', -1, 'INT')
    are_root.add('Creator_ID', -1, 'INT')
    are_root.add('Version', 1, 'DWORD')
    are_root.add('Tag', clean_resref.upper(), 'CExoString')
    are_root.add('ResRef', clean_resref, 'ResRef')
    are_root.add('Name', (-1, [(0, str(name or clean_resref))]), 'CExoLocString')
    are_root.add('Comments', '', 'CExoString')
    are_root.add('Tileset', clean_tileset, 'ResRef')
    are_root.add('Width', w, 'INT')
    are_root.add('Height', h, 'INT')
    are_root.add('Flags', flags, 'DWORD')
    are_root.add('ModSpotCheck', 0, 'INT')
    are_root.add('ModListenCheck', 0, 'INT')
    are_root.add('MoonAmbientColor', 0x404060, 'DWORD')
    are_root.add('MoonDiffuseColor', 0x8080A0, 'DWORD')
    are_root.add('MoonFogAmount', 0, 'BYTE')
    are_root.add('MoonFogColor', 0x202040, 'DWORD')
    are_root.add('MoonShadows', 1, 'BYTE')
    are_root.add('SunAmbientColor', 0x808080, 'DWORD')
    are_root.add('SunDiffuseColor', 0xFFFFFF, 'DWORD')
    are_root.add('SunFogAmount', 0, 'BYTE')
    are_root.add('SunFogColor', 0x808080, 'DWORD')
    are_root.add('SunShadows', 1, 'BYTE')
    are_root.add('IsNight', 0, 'BYTE')
    are_root.add('DayNightCycle', 1, 'BYTE')
    are_root.add('LightingScheme', 0, 'BYTE')
    are_root.add('ShadowOpacity', 50, 'BYTE')
    are_root.add('ChanceRain', 0, 'INT')
    are_root.add('ChanceSnow', 0, 'INT')
    are_root.add('ChanceLightning', 0, 'INT')
    are_root.add('WindPower', 0, 'INT')
    are_root.add('LoadScreenID', 0, 'WORD')
    are_root.add('PlayerVsPlayer', 2, 'BYTE')
    are_root.add('NoRest', 0, 'BYTE')
    are_root.add('SkyBox', 0, 'BYTE')
    are_root.add('OnEnter', '', 'ResRef')
    are_root.add('OnExit', '', 'ResRef')
    are_root.add('OnHeartbeat', '', 'ResRef')
    are_root.add('OnUserDefined', '', 'ResRef')
    if tile_candidates:
        picker = rng if rng is not None else random
        tile_list = [
            make_default_tile_struct(*picker.choice(tile_candidates))
            for _ in range(w * h)
        ]
    else:
        tile_list = [make_default_tile_struct(default_tile_id) for _ in range(w * h)]
    are_root.add('Tile_List', tile_list, 'List')

    # GIT
    git = GFFFile()
    git.type = 'GIT '
    git.version = 'V3.2'
    git_root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = git_root
    props = GFFStruct(100)
    props.add('AmbientSndDay', 0, 'INT')
    props.add('AmbientSndNight', 0, 'INT')
    props.add('AmbientSndDayVol', 32, 'INT')
    props.add('AmbientSndNightVol', 32, 'INT')
    props.add('EnvAudio', 0, 'INT')
    props.add('MusicBattle', 0, 'INT')
    props.add('MusicDay', 0, 'INT')
    props.add('MusicNight', 0, 'INT')
    props.add('MusicDelay', 30000, 'INT')
    git_root.add('AreaProperties', props, 'Struct')
    for lname in _GIT_LIST_NAMES:
        git_root.add(lname, [], 'List')

    # GIC
    gic = GFFFile()
    gic.type = 'GIC '
    gic.version = 'V3.2'
    gic_root = GFFStruct(0xFFFFFFFF)
    gic.rootStructure = gic_root
    for lname in _GIT_LIST_NAMES:
        gic_root.add(lname, [], 'List')

    return are, git, gic


def _serialize_gff(gff):
    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def add_area_to_module(
    library,
    resref,
    name='New Area',
    tileset='ttr01',
    width=4,
    height=4,
    interior=False,
    underground=False,
    natural=True,
    default_tile_id=0,
    source=None,
    rng=None,
):
    """Create ARE/GIT/GIC, stage them in *library*, and register in ``module.ifo``."""
    clean_resref = validate_resref(resref)
    clean_tileset = validate_resref(tileset)
    tile_candidates = None
    if hasattr(library, 'get_tileset'):
        try:
            parser = library.get_tileset(clean_tileset)
            if parser is not None:
                from neveredit.modernui.tileset_model import build_tileset_catalog
                catalog = build_tileset_catalog(parser, resref=clean_tileset)
                if catalog.default_terrain:
                    def_c = (catalog.default_terrain,) * 4
                    empty_s = ('', '', '', '')
                    tile_candidates = (
                        catalog.find_exact(def_c, (0, 0, 0, 0), empty_s)
                        or catalog.find_ignoring_heights(def_c, empty_s)
                    )
        except Exception:
            tile_candidates = None
    are, git, gic = create_area_gffs(
        clean_resref,
        name=name,
        tileset=clean_tileset,
        width=width,
        height=height,
        interior=interior,
        underground=underground,
        natural=natural,
        default_tile_id=default_tile_id,
        tile_candidates=tile_candidates,
        rng=rng,
    )
    are_entry = library.add_module_resource(clean_resref, 'ARE', _serialize_gff(are), source=source)
    git_entry = library.add_module_resource(clean_resref, 'GIT', _serialize_gff(git), source=source)
    gic_entry = library.add_module_resource(clean_resref, 'GIC', _serialize_gff(gic), source=source)

    # Register in module.ifo Mod_Area_list if present
    ifo_entry = library.find_entry('module', 'IFO')
    if ifo_entry is not None and getattr(ifo_entry, 'source', None) == 'module':
        doc = library.workspace.get_document(ifo_entry.key)
        if doc is None:
            doc = library.workspace.open_document(ifo_entry, library.read_bytes(ifo_entry))
        if doc is not None:
            root = doc.model.getRoot()
            area_item = GFFStruct(6)
            area_item.add('Area_Name', clean_resref, 'ResRef')
            if 'Mod_Area_list' not in root.entries:
                cmd = AddFieldCommand(doc.model, GFFPath(()), 'Mod_Area_list', 'List', [area_item])
                library.workspace.execute_command(ifo_entry.key, cmd, source=source)
            else:
                existing = [
                    str(s.entries.get('Area_Name', ('',))[0] or '').lower()
                    for s in (root.entries['Mod_Area_list'][0] or [])
                    if isinstance(s, GFFStruct)
                ]
                if clean_resref not in existing:
                    list_path = GFFPath((FieldStep('Mod_Area_list'),))
                    cmd = InsertListItemCommand(doc.model, list_path, item=area_item)
                    library.workspace.execute_command(ifo_entry.key, cmd, source=source)

    return are_entry, git_entry, gic_entry


def duplicate_area_in_library(library, source_resref, new_resref, new_name=None, source=None):
    """Clone an existing area's ARE + GIT + GIC under *new_resref* and register in ``module.ifo``."""
    src = str(source_resref or '').strip().lower()
    clean_new = validate_resref(new_resref)
    if not src:
        raise ValueError('Source area ResRef is empty')
    if clean_new == src:
        raise ValueError('New area ResRef must differ from {!r}'.format(src))
    existing_are = library.find_entry(clean_new, 'ARE')
    if existing_are is not None and getattr(existing_are, 'source', None) == 'module':
        raise ValueError('Area {!r} already exists in the module'.format(clean_new))

    src_are_entry = library.find_entry(src, 'ARE')
    if src_are_entry is None:
        raise ValueError('Source area {!r}.are not found'.format(src))

    def _read_current_bytes(resref, ext):
        ent = library.find_entry(resref, ext)
        if ent is None:
            return None
        doc = library.workspace.get_document(ent.key) if hasattr(library, 'workspace') else None
        if doc is not None and hasattr(doc, 'serialize'):
            return doc.serialize()
        return library.read_bytes(ent)

    are_raw = _read_current_bytes(src, 'ARE')
    are_gff = GFFFile()
    are_gff.fromFile(io.BytesIO(are_raw))
    are_root = are_gff.getRoot()
    if are_root is not None:
        if 'ResRef' in are_root.entries:
            are_root.entries['ResRef'] = (clean_new, are_root.entries['ResRef'][1])
        else:
            are_root.add('ResRef', clean_new, 'ResRef')
        if 'Tag' in are_root.entries:
            are_root.entries['Tag'] = (clean_new.upper(), are_root.entries['Tag'][1])
        else:
            are_root.add('Tag', clean_new.upper(), 'CExoString')
        if new_name is not None and str(new_name).strip():
            nm = str(new_name).strip()
            if 'Name' in are_root.entries:
                are_root.entries['Name'] = ((-1, [(0, nm)]), are_root.entries['Name'][1])
            else:
                are_root.add('Name', (-1, [(0, nm)]), 'CExoLocString')

    git_raw = _read_current_bytes(src, 'GIT')
    if git_raw is None:
        _, default_git, _ = create_area_gffs(clean_new)
        git_raw = _serialize_gff(default_git)

    gic_raw = _read_current_bytes(src, 'GIC')
    if gic_raw is None:
        _, _, default_gic = create_area_gffs(clean_new)
        gic_raw = _serialize_gff(default_gic)

    are_entry = library.add_module_resource(clean_new, 'ARE', _serialize_gff(are_gff), source=source)
    git_entry = library.add_module_resource(clean_new, 'GIT', git_raw, source=source)
    gic_entry = library.add_module_resource(clean_new, 'GIC', gic_raw, source=source)

    ifo_entry = library.find_entry('module', 'IFO')
    if ifo_entry is not None and getattr(ifo_entry, 'source', None) == 'module':
        doc = library.workspace.get_document(ifo_entry.key)
        if doc is None:
            doc = library.workspace.open_document(ifo_entry, library.read_bytes(ifo_entry))
        if doc is not None:
            root = doc.model.getRoot()
            area_item = GFFStruct(6)
            area_item.add('Area_Name', clean_new, 'ResRef')
            if 'Mod_Area_list' not in root.entries:
                cmd = AddFieldCommand(doc.model, GFFPath(()), 'Mod_Area_list', 'List', [area_item])
                library.workspace.execute_command(ifo_entry.key, cmd, source=source)
            else:
                existing = [
                    str(s.entries.get('Area_Name', ('',))[0] or '').lower()
                    for s in (root.entries['Mod_Area_list'][0] or [])
                    if isinstance(s, GFFStruct)
                ]
                if clean_new not in existing:
                    list_path = GFFPath((FieldStep('Mod_Area_list'),))
                    cmd = InsertListItemCommand(doc.model, list_path, item=area_item)
                    library.workspace.execute_command(ifo_entry.key, cmd, source=source)

    return are_entry, git_entry, gic_entry
