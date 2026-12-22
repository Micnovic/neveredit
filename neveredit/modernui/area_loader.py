"""wx-free, OpenGL-free background preloader for NWN areas (ARE/GIT).

All heavy CPU/IO work — parsing ARE/GIT GFFs, loading the tileset ``.set``,
building ``AreaMapModel``, ``AreaSceneModel`` and ``TilesetCatalog``,
decompiling/parsing MDL models, preparing mesh arrays and decoding TGA/PLT
textures — runs here on a worker thread.

Nothing in this module touches ``wx`` or OpenGL, so it is portable across
macOS, Windows and Linux.
"""

from dataclasses import dataclass
from typing import Any, Optional

from neveredit.file.GFFFile import GFFFile

from .area_map_model import build_area_map_model, tileset_resref
from .area_scene_model import build_area_scene_model
from .model_loader import ModelLoader, normalise_resref
from .object_models import ObjectModelResolver
from .tile_textures import TileTextureCache
from .tileset_model import build_tileset_catalog


class AreaLoadCancelled(Exception):
    """Raised when a background area load is superseded by a newer request."""


@dataclass
class AreaLoadPayload:
    """Precomputed area data handed back to the GUI thread."""

    entry: Any
    parsed: Any
    are_gff: Any
    git_gff: Any
    are_key: Any = None
    git_key: Any = None
    area_model: Any = None
    scene: Any = None
    tileset_catalog: Any = None
    models: Optional[ModelLoader] = None
    textures: Optional[TileTextureCache] = None


def is_area_entry(entry) -> bool:
    """Return True if *entry* is an ARE or GIT area resource."""
    if entry is None:
        return False
    return str(getattr(entry, 'ext', '') or '').upper() in ('ARE', 'GIT')


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise AreaLoadCancelled()


def _report(progress_cb, current, total, message=''):
    if progress_cb is not None:
        try:
            progress_cb(current, total, message)
        except Exception:
            pass


def _read_sibling_readonly(resources, workspace, resref, sib_ext):
    """Read a sibling ARE/GIT resource without mutating *workspace*."""
    if resources is None:
        return None, None
    find_entry = getattr(resources, 'find_entry', None)
    sib_entry = find_entry(resref, sib_ext) if find_entry is not None else None
    if sib_entry is None:
        return None, None
    sib_key = None
    if workspace is not None and workspace.is_editable(sib_entry):
        sib_key = sib_entry.key
        doc = workspace.get_document(sib_entry.key)
        if doc is not None:
            return doc.model, sib_key
    return resources.parse_entry(sib_entry), sib_key


def prepare_area_payload(
    cancel_event,
    entry,
    resources,
    workspace=None,
    resolver=None,
    progress_cb=None,
):
    """Prepare an :class:`AreaLoadPayload` on a background thread.

    Returns ``None`` if *entry* cannot be opened as a 3D/2D area (e.g. non-GFF
    or missing ARE), in which case the caller should fall back to standard
    viewer creation.
    """
    _check_cancel(cancel_event)
    if resources is None or entry is None:
        return None

    resref = getattr(entry, 'resref', '') or getattr(entry, 'name', '')
    ext = str(getattr(entry, 'ext', '') or '').upper()
    entry_key = getattr(entry, 'key', None)

    _report(progress_cb, 5, 100, 'Loading area {}...'.format(resref))
    parsed = resources.parse_entry(entry)
    _check_cancel(cancel_event)

    if not isinstance(parsed, GFFFile):
        return None

    are = parsed if ext == 'ARE' else None
    git = parsed if ext == 'GIT' else None
    are_key = entry_key if ext == 'ARE' else None
    git_key = entry_key if ext == 'GIT' else None

    if are is None:
        are, are_key = _read_sibling_readonly(resources, workspace, resref, 'ARE')
    _check_cancel(cancel_event)
    if git is None:
        git, git_key = _read_sibling_readonly(resources, workspace, resref, 'GIT')
    _check_cancel(cancel_event)

    if are is None:
        return None

    ts_resref = tileset_resref(are)
    _report(progress_cb, 12, 100, 'Loading tileset {}...'.format(ts_resref or resref))
    tileset = resources.get_tileset(ts_resref) if ts_resref else None
    _check_cancel(cancel_event)

    name = getattr(entry, 'name', '') or resref
    area_model = build_area_map_model(
        are, git, tileset,
        name=name, resref=resref, resolver=resolver,
        object_models=ObjectModelResolver(resources),
    )
    _check_cancel(cancel_event)

    scene = build_area_scene_model(area_model)
    tileset_catalog = build_tileset_catalog(tileset, resref=ts_resref, resolver=resolver)
    _check_cancel(cancel_event)

    models = getattr(resources, 'models', None)
    if models is None:
        models = ModelLoader(resources)
    textures = TileTextureCache(resources)

    # Collect unique model resrefs (tiles + placed objects + creature bases).
    model_resrefs = []
    seen_models = set()

    def _add_model(ref):
        key = normalise_resref(ref)
        if key and key not in seen_models:
            seen_models.add(key)
            model_resrefs.append(key)

    for tile in getattr(scene, 'tiles', ()):
        _add_model(getattr(tile, 'model_resref', None))
    for inst in getattr(scene, 'models', ()):
        _add_model(getattr(inst, 'resref', None))
        _add_model(getattr(inst, 'base_resref', None))

    # Collect unique textures (2D tile images + 3D mesh textures + PLT).
    mesh_textures = []
    seen_mesh_textures = set()
    tile_textures = []
    seen_tile_textures = set()
    plt_requests = []
    seen_plt = set()

    for tile in getattr(scene, 'tiles', ()):
        img = getattr(tile, 'image_resref', None)
        if img and img not in seen_tile_textures:
            seen_tile_textures.add(img)
            tile_textures.append(img)

    # Map model resref -> palettes used by part-based instances.
    model_palettes = {}
    for inst in getattr(scene, 'models', ()):
        pal = getattr(inst, 'palette', None)
        if pal:
            key = normalise_resref(getattr(inst, 'resref', None))
            if key:
                model_palettes.setdefault(key, set()).add(tuple(pal))

    total_models = len(model_resrefs)
    for idx, mref in enumerate(model_resrefs):
        _check_cancel(cancel_event)
        if total_models:
            pct = 20 + int((idx / total_models) * 55)
            _report(progress_cb, pct, 100, 'Loading models ({}/{})...'.format(idx + 1, total_models))
        prepared = models.get_prepared(mref)
        palettes = model_palettes.get(mref)
        for mesh in getattr(prepared, 'meshes', ()):
            tex = getattr(mesh, 'texture', None)
            if not tex:
                continue
            if tex not in seen_mesh_textures:
                seen_mesh_textures.add(tex)
                mesh_textures.append(tex)
            if palettes:
                for pal in palettes:
                    plt_key = (tex, pal)
                    if plt_key not in seen_plt:
                        seen_plt.add(plt_key)
                        plt_requests.append(plt_key)

    total_tex = len(mesh_textures) + len(tile_textures) + len(plt_requests)
    done_tex = 0

    for tex in mesh_textures:
        _check_cancel(cancel_event)
        if total_tex:
            pct = 75 + int((done_tex / total_tex) * 23)
            _report(progress_cb, pct, 100, 'Loading textures ({}/{})...'.format(done_tex + 1, total_tex))
        textures.get(tex, allow_blank=True)
        done_tex += 1

    for tex in tile_textures:
        _check_cancel(cancel_event)
        if total_tex:
            pct = 75 + int((done_tex / total_tex) * 23)
            _report(progress_cb, pct, 100, 'Loading textures ({}/{})...'.format(done_tex + 1, total_tex))
        textures.get(tex)
        done_tex += 1

    for tex, pal in plt_requests:
        _check_cancel(cancel_event)
        if total_tex:
            pct = 75 + int((done_tex / total_tex) * 23)
            _report(progress_cb, pct, 100, 'Loading textures ({}/{})...'.format(done_tex + 1, total_tex))
        textures.get_plt(tex, pal)
        done_tex += 1

    _report(progress_cb, 99, 100, 'Opening {}...'.format(resref))
    return AreaLoadPayload(
        entry=entry,
        parsed=parsed,
        are_gff=are,
        git_gff=git,
        are_key=are_key,
        git_key=git_key,
        area_model=area_model,
        scene=scene,
        tileset_catalog=tileset_catalog,
        models=models,
        textures=textures,
    )
