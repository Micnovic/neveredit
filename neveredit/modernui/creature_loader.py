"""wx-free, OpenGL-free background preloader for NWN creatures (UTC/BIC).

All heavy CPU/IO work — parsing the GFF, loading and indexing 2DA tables
(``racialtypes``, ``appearance``, ``soundset``, ``classes``, ``spells``,
``feat``, ``skills``, ``portraits``, etc.), decoding the portrait image,
resolving the 3D composite creature model, decompiling/preparing MDL meshes,
and decoding TGA/PLT textures — runs here on a worker thread.

Nothing in this module touches ``wx`` or OpenGL, so it is portable across
macOS, Windows and Linux.
"""

from dataclasses import dataclass
import time
from typing import Any, List, Optional, Tuple

from neveredit.file.GFFFile import GFFFile, GFFStruct

from .area_scene_model import SceneModelInstance
from .icon_preview import load_portrait_image
from .model_loader import ModelLoader, normalise_resref
from .object_models import ARMOR_COLOR_INDEX_MAP, ObjectModelResolver
from .preview_widgets import resolve_creature_model_resref
from .tile_textures import TileTextureCache
from .twoda_resolver import TwoDAResolver


class CreatureLoadCancelled(Exception):
    """Raised when a background creature load is superseded by a newer request."""


@dataclass
class CreatureLoadPayload:
    """Precomputed creature data handed back to the GUI thread."""

    entry: Any
    parsed: Any
    twoda: Optional[TwoDAResolver] = None
    portrait_resref: str = ''
    portrait_image: Any = None
    preview_instances: Optional[List[SceneModelInstance]] = None
    preview_mdl_resref: Optional[str] = None
    defaulted_base_parts: bool = False
    models: Optional[ModelLoader] = None
    textures: Optional[TileTextureCache] = None


_BASE_PART_FIELDS = (
    'Appearance_Head', 'BodyPart_Torso', 'BodyPart_Pelvis', 'BodyPart_Neck',
    'BodyPart_RBicep', 'BodyPart_LBicep', 'BodyPart_RFArm', 'BodyPart_LFArm',
    'BodyPart_RHand', 'BodyPart_LHand', 'BodyPart_RThigh', 'BodyPart_LThigh',
    'BodyPart_RShin', 'BodyPart_LShin', 'BodyPart_RFoot', 'BodyPart_LFoot',
)

# (table_name, name_col, label_col) pairs used during CreatureEditorPanel build.
_CREATURE_2DA_OPTIONS = (
    ('racialtypes', 'Name', 'Label'),
    ('appearance', 'STRING_REF', 'LABEL'),
    ('soundset', 'STRREF', 'LABEL'),
    ('ranges', 'Label', 'Name'),
    ('creaturespeed', 'Name', 'Label'),
    ('packages', 'Label', 'Name'),
    ('classes', 'Name', 'Label'),
    ('spells', 'Name', 'Label'),
    ('feat', 'FEAT', 'LABEL'),
    ('skills', 'Name', 'Label'),
)


def is_creature_entry(entry) -> bool:
    """Return True if *entry* is a UTC or BIC creature resource."""
    if entry is None:
        return False
    return str(getattr(entry, 'ext', '') or '').upper() in ('UTC', 'BIC')


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise CreatureLoadCancelled()


def _report(progress_cb, current, total, message=''):
    if progress_cb is not None:
        try:
            progress_cb(current, total, message)
        except Exception:
            pass


def _entry_val(root, key, default=None):
    if root is None:
        return default
    raw = root.entries.get(key)
    if raw is None:
        return default
    val = raw[0]
    return default if val is None else val


def _resolve_preview_data(root, resources, twoda):
    """Resolve creature 3D preview instances (or single MDL resref) without wx."""
    app_id = int(_entry_val(root, 'Appearance_Type', 6) or 0)
    defaulted = False
    if resources is not None and root is not None:
        try:
            preview_struct = GFFStruct(getattr(root, 'type', 0) or 0)
            preview_struct.entries = dict(root.entries)
            preview_struct.entries['Appearance_Type'] = (int(app_id), 'WORD')
            if not any(int(preview_struct.entries.get(f, (0,))[0] or 0) > 0 for f in _BASE_PART_FIELDS):
                defaulted = True
                for f in _BASE_PART_FIELDS:
                    preview_struct.entries[f] = (1, 'BYTE')
            resolver = ObjectModelResolver(resources)
            creature_model = resolver.resolve_creature(struct=preview_struct)
            if creature_model is not None and creature_model.parts:
                palette_list = list(creature_model.palette)
                palette_tuple = tuple(palette_list)
                instances = [
                    SceneModelInstance(
                        resref=part.resref,
                        x=0.0, y=0.0, z=0.0, bearing=0.0,
                        base_resref=creature_model.base_resref,
                        attach_node=part.node,
                        palette=palette_tuple,
                    )
                    for part in creature_model.parts
                ]
                return instances, None, defaulted
        except Exception:
            pass
    mdl = resolve_creature_model_resref(twoda, app_id)
    return None, (mdl or None), defaulted


def prepare_creature_payload(
    cancel_event,
    entry,
    resources,
    resolver=None,
    progress_cb=None,
):
    """Prepare a :class:`CreatureLoadPayload` on a background thread.

    Returns ``None`` if *entry* is not a valid GFF creature resource.
    """
    _check_cancel(cancel_event)
    if resources is None or entry is None:
        return None

    resref = getattr(entry, 'resref', '') or getattr(entry, 'name', '')
    _report(progress_cb, 5, 100, 'Loading creature {}...'.format(resref))
    parsed = resources.parse_entry(entry)
    _check_cancel(cancel_event)

    if not isinstance(parsed, GFFFile):
        return None

    root = parsed.getRoot()
    twoda = getattr(resources, 'twoda', None)
    if twoda is None:
        twoda = TwoDAResolver(resources, resolver)

    total_tables = len(_CREATURE_2DA_OPTIONS)
    for idx, (tbl, name_col, label_col) in enumerate(_CREATURE_2DA_OPTIONS):
        _check_cancel(cancel_event)
        pct = 10 + int((idx / max(1, total_tables)) * 45)
        _report(progress_cb, pct, 100, 'Loading {} 2DA...'.format(tbl))
        try:
            twoda.options(tbl, name_col=name_col, label_col=label_col)
        except Exception:
            pass
        # Yield the GIL briefly so the wx main thread stays responsive
        # (e.g. rotating the 3D viewport) while heavy 2DA tables parse.
        time.sleep(0.002)

    # Resolve & decode portrait image.
    _check_cancel(cancel_event)
    _report(progress_cb, 58, 100, 'Loading portrait...')
    portrait_resref = str(_entry_val(root, 'Portrait', '') or '').strip()
    if not portrait_resref:
        pid = _entry_val(root, 'PortraitId', None)
        if pid is not None:
            try:
                base = twoda.cell('portraits', int(pid), 'BaseResRef')
                if base:
                    portrait_resref = base
            except Exception:
                pass
    portrait_image = (
        load_portrait_image(resources, portrait_resref)
        if portrait_resref else None
    )
    _check_cancel(cancel_event)

    # Resolve 3D preview model(s) and preload geometry + textures.
    _report(progress_cb, 65, 100, 'Loading creature 3D model...')
    instances, mdl_resref, defaulted = _resolve_preview_data(root, resources, twoda)
    _check_cancel(cancel_event)

    models = getattr(resources, 'models', None)
    if models is None:
        models = ModelLoader(resources)
    textures = TileTextureCache(resources)

    model_resrefs: List[str] = []
    seen_models = set()
    model_palettes = {}

    def _add_model(ref):
        key = normalise_resref(ref)
        if key and key not in seen_models:
            seen_models.add(key)
            model_resrefs.append(key)

    if instances:
        for inst in instances:
            _add_model(inst.resref)
            _add_model(inst.base_resref)
            if inst.palette:
                k = normalise_resref(inst.resref)
                if k:
                    model_palettes.setdefault(k, set()).add(tuple(inst.palette))
    elif mdl_resref:
        _add_model(mdl_resref)

    mesh_textures: List[str] = []
    seen_tex = set()
    plt_requests: List[Tuple[str, Tuple[int, ...]]] = []
    seen_plt = set()

    total_models = len(model_resrefs)
    for idx, mref in enumerate(model_resrefs):
        _check_cancel(cancel_event)
        if total_models:
            pct = 68 + int((idx / total_models) * 17)
            _report(progress_cb, pct, 100, 'Loading models ({}/{})...'.format(idx + 1, total_models))
        prepared = models.get_prepared(mref)
        time.sleep(0.002)
        palettes = model_palettes.get(mref)
        for mesh in getattr(prepared, 'meshes', ()):
            tex = getattr(mesh, 'texture', None)
            if not tex:
                continue
            if tex not in seen_tex:
                seen_tex.add(tex)
                mesh_textures.append(tex)
            if palettes:
                for pal in palettes:
                    plt_key = (tex, pal)
                    if plt_key not in seen_plt:
                        seen_plt.add(plt_key)
                        plt_requests.append(plt_key)

    # Also preload the supermodel chain (e.g. a_ba.mdl) on the background thread
    # so ModelPreview3D._collect_animation_names() does not decompile huge
    # animation supermodels synchronously on the GUI thread.
    primary_resref = None
    if instances:
        primary_resref = instances[0].base_resref or instances[0].resref
    elif mdl_resref:
        primary_resref = mdl_resref
    if primary_resref:
        seen_sup = set()
        cur = normalise_resref(primary_resref)
        for _ in range(8):
            _check_cancel(cancel_event)
            if not cur or cur == 'null' or cur in seen_sup:
                break
            seen_sup.add(cur)
            mdl = models.get(cur)
            time.sleep(0.002)
            if mdl is None:
                break
            sup = getattr(mdl, 'super_model', None) or getattr(mdl, 'supermodel', None) or ''
            cur = normalise_resref(sup)

    total_tex = len(mesh_textures) + len(plt_requests)
    done_tex = 0
    for tex in mesh_textures:
        _check_cancel(cancel_event)
        if total_tex:
            pct = 85 + int((done_tex / total_tex) * 13)
            _report(progress_cb, pct, 100, 'Loading textures ({}/{})...'.format(done_tex + 1, total_tex))
        textures.get(tex, allow_blank=True)
        done_tex += 1

    for tex, pal in plt_requests:
        _check_cancel(cancel_event)
        if total_tex:
            pct = 85 + int((done_tex / total_tex) * 13)
            _report(progress_cb, pct, 100, 'Loading textures ({}/{})...'.format(done_tex + 1, total_tex))
        textures.get_plt(tex, pal)
        done_tex += 1

    _report(progress_cb, 99, 100, 'Opening {}...'.format(resref))
    return CreatureLoadPayload(
        entry=entry,
        parsed=parsed,
        twoda=twoda,
        portrait_resref=portrait_resref,
        portrait_image=portrait_image,
        preview_instances=instances,
        preview_mdl_resref=mdl_resref,
        defaulted_base_parts=defaulted,
        models=models,
        textures=textures,
    )
