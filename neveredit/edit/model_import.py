"""wx-free MDL model inspection, compilation (cleanmodels), and HAK import helpers."""

from dataclasses import dataclass, field
import io
import os
import re
from typing import List, Optional, Tuple

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.vendor.cleanmodels import (
    CompileError,
    DecompileError,
    NotModelError,
    compile as cm_compile,
    decompile as cm_decompile,
    is_binary_mdl,
    parse as cm_parse,
)

from .codecs import TwoDACodec
from .module_factory import validate_resref

_SIBLING_TEX_EXTS = ('dds', 'tga', 'plt', 'mtr', 'txi')
_SAFE_STEM_RE = re.compile(r'[^a-z0-9_]+')


def suggest_resref(raw_name: str) -> str:
    """Normalize an arbitrary filename stem into a valid 1..16 char NWN ResRef."""
    text = str(raw_name or '').strip().lower()
    text = _SAFE_STEM_RE.sub('_', text).strip('_')
    if not text:
        text = 'custom_model'
    return text[:16]


@dataclass(frozen=True)
class SiblingAsset:
    """A companion file discovered next to an imported ``.mdl``."""

    path: str
    resref: str
    ext: str
    kind: str  # 'pwk', 'texture', 'material', 'txi'

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)


@dataclass
class ModelInspection:
    """Metadata gathered from an ``.mdl`` file before importing it."""

    path: str
    raw_bytes: bytes
    is_binary: bool
    model_name: str
    suggested_resref: str
    parse_warnings: List[str] = field(default_factory=list)
    texture_refs: List[str] = field(default_factory=list)
    siblings: List[SiblingAsset] = field(default_factory=list)

    @property
    def pwk_asset(self) -> Optional[SiblingAsset]:
        for asset in self.siblings:
            if asset.kind == 'pwk':
                return asset
        return None


@dataclass
class ModelImportOptions:
    """User-selected options for :func:`import_model_into_hak`."""

    resref: str
    label: str = ''
    compile_mdl: bool = True
    register_placeable: bool = True
    shadow_size: int = 1
    static: int = 0
    body_bag: int = 0
    overwrite_2da_row: bool = True
    include_siblings: List[SiblingAsset] = field(default_factory=list)
    create_utp: bool = False


@dataclass
class ModelImportResult:
    """Summary returned by :func:`import_model_into_hak`."""

    model_resref: str
    compiled: bool = False
    added_resources: List[str] = field(default_factory=list)
    appearance_id: Optional[int] = None
    placeable_updated: bool = False
    utp_created: bool = False
    warnings: List[str] = field(default_factory=list)


def _lookup_dirs(model_dir: str, game_dir: Optional[str] = None) -> Tuple[List[str], List[str]]:
    sup = [model_dir] if model_dir else []
    res = [model_dir] if model_dir else []
    if game_dir:
        sup.append(game_dir)
        res.append(game_dir)
    return sup, res


def _extract_texture_refs(model) -> List[str]:
    """Collect unique referenced texture/material names from a cleanmodels Model."""
    refs: List[str] = []
    seen = set()

    def _add(name):
        if not name:
            return
        cleaned = str(name).strip().lower()
        if not cleaned or cleaned == 'null':
            return
        stem, _ = os.path.splitext(cleaned)
        if not stem or stem == 'null' or stem in seen:
            return
        seen.add(stem)
        refs.append(stem)

    def _walk_nodes(nodes):
        for node in nodes or ():
            mesh = getattr(node, 'mesh', None)
            if mesh is not None:
                _add(getattr(mesh, 'bitmap', ''))
                _add(getattr(mesh, 'texture1', ''))
                _add(getattr(mesh, 'texture2', ''))
                _add(getattr(mesh, 'material_name', ''))
                for extra in getattr(mesh, 'multimaterial', ()) or ():
                    _add(extra)
            emitter = getattr(node, 'emitter', None)
            if emitter is not None:
                _add(getattr(emitter, 'texture', ''))

    _walk_nodes(getattr(model, 'nodes', ()))
    for anim in getattr(model, 'animations', ()) or ():
        _walk_nodes(getattr(anim, 'nodes', ()))
    return refs


def _discover_siblings(model_dir: str, stem: str, texture_refs: List[str]) -> List[SiblingAsset]:
    """Find ``<stem>.pwk`` and referenced texture/material files in *model_dir*."""
    if not model_dir or not os.path.isdir(model_dir):
        return []
    try:
        entries = os.listdir(model_dir)
    except OSError:
        return []

    by_lower = {name.lower(): name for name in entries}
    siblings: List[SiblingAsset] = []
    seen_paths = set()

    def _try_add(filename_lower: str, resref_hint: str, kind: str):
        real_name = by_lower.get(filename_lower)
        if not real_name:
            return
        full_path = os.path.join(model_dir, real_name)
        if full_path in seen_paths or not os.path.isfile(full_path):
            return
        seen_paths.add(full_path)
        _s, dot_ext = os.path.splitext(real_name)
        ext = dot_ext.lstrip('.').upper()
        siblings.append(SiblingAsset(
            path=full_path,
            resref=suggest_resref(resref_hint),
            ext=ext,
            kind=kind,
        ))

    # Walkmesh next to the model.
    _try_add('{}.pwk'.format(stem.lower()), stem, 'pwk')

    for ref in texture_refs:
        for ext in _SIBLING_TEX_EXTS:
            if ext == 'mtr':
                kind = 'material'
            elif ext == 'txi':
                kind = 'txi'
            else:
                kind = 'texture'
            _try_add('{}.{}'.format(ref, ext), ref, kind)

    return siblings


def inspect_mdl_file(path: str, game_dir: Optional[str] = None) -> ModelInspection:
    """Read and inspect an ASCII or binary ``.mdl`` file without mutating any archive."""
    full_path = os.path.abspath(os.fspath(path))
    model_dir = os.path.dirname(full_path)
    stem = os.path.splitext(os.path.basename(full_path))[0]
    with open(full_path, 'rb') as fh:
        raw_bytes = fh.read()

    binary = is_binary_mdl(raw_bytes)
    warnings: List[str] = []
    texture_refs: List[str] = []
    model_name = stem

    sup, res = _lookup_dirs(model_dir, game_dir)
    try:
        if binary:
            model = cm_decompile(raw_bytes, sup, material_dirs=res)
            for w in getattr(model, 'warnings', ()) or ():
                node = getattr(w, 'node', '')
                msg = getattr(w, 'message', str(w))
                warnings.append('{}{}'.format((node + ': ') if node else '', msg))
        else:
            parsed = cm_parse(raw_bytes)
            model = parsed.model
            warnings.extend(str(e) for e in getattr(parsed, 'errors', ()) or ())
        if getattr(model, 'name', ''):
            model_name = str(model.name).strip() or stem
        texture_refs = _extract_texture_refs(model)
    except (DecompileError, NotModelError, ValueError) as exc:
        warnings.append('Could not inspect MDL contents: {}'.format(exc))

    siblings = _discover_siblings(model_dir, stem, texture_refs)
    return ModelInspection(
        path=full_path,
        raw_bytes=raw_bytes,
        is_binary=binary,
        model_name=model_name,
        suggested_resref=suggest_resref(model_name or stem),
        parse_warnings=warnings,
        texture_refs=texture_refs,
        siblings=siblings,
    )


def compile_mdl_bytes(
    raw_bytes: bytes,
    model_dir: str = '',
    game_dir: Optional[str] = None,
) -> Tuple[bytes, List[str]]:
    """Compile ASCII ``.mdl`` bytes to binary ``.mdl`` using vendored ``cleanmodels``."""
    warnings: List[str] = []
    sup, res = _lookup_dirs(model_dir, game_dir)
    if is_binary_mdl(raw_bytes):
        return bytes(raw_bytes), warnings
    parsed = cm_parse(raw_bytes)
    warnings.extend(str(e) for e in getattr(parsed, 'errors', ()) or ())
    parsed.model.file_type = 'ascii'
    out = cm_compile(parsed.model, sup, res, warnings.append)
    return out, warnings


def _find_col_index(labels: List[str], name: str) -> Optional[int]:
    wanted = name.lower()
    for idx, col in enumerate(labels):
        if str(col).lower() == wanted:
            return idx
    return None


def register_placeable_2da(
    library,
    model_resref: str,
    label: str = '',
    shadow_size: int = 1,
    static: int = 0,
    body_bag: int = 0,
    overwrite: bool = True,
) -> Tuple[int, bool]:
    """Register *model_resref* in ``placeables.2da`` inside the open HAK.

    If the HAK does not yet contain ``placeables.2da``, the base game table is
    copied into the HAK first so existing placeables are preserved.

    Returns ``(row_index, updated_existing)``.
    """
    if library is None or library.erf is None:
        raise IOError('No archive is currently open')

    clean_resref = validate_resref(model_resref)
    display_label = (label or clean_resref).strip().replace(' ', '_')

    entry = library.find_entry('placeables', '2DA', source='module')
    if entry is None:
        entry = library.find_entry('placeables', '2DA')
    if entry is None:
        raise ValueError(
            'placeables.2da was not found in the open HAK or in game resources.'
        )

    codec = TwoDACodec()
    twoda = codec.decode(library.read_bytes(entry))
    labels = list(getattr(twoda, 'columnLabels', []) or [])
    rows = list(getattr(twoda, 'rows', []) or [])

    model_col = _find_col_index(labels, 'ModelName')
    if model_col is None:
        raise ValueError('placeables.2da is missing the ModelName column.')
    label_col = _find_col_index(labels, 'Label')
    strref_col = _find_col_index(labels, 'StrRef')
    shadow_col = _find_col_index(labels, 'ShadowSize')
    static_col = _find_col_index(labels, 'Static')
    bodybag_col = _find_col_index(labels, 'BodyBag')

    target_idx = None
    updated = False
    if overwrite:
        for idx, row in enumerate(rows):
            if model_col < len(row) and str(row[model_col]).strip().lower() == clean_resref:
                target_idx = idx
                updated = True
                break

    if target_idx is None:
        target_idx = len(rows)
        new_row = ['****'] * len(labels)
        if labels and labels[0] == 'RowNumber':
            new_row[0] = str(target_idx)
        rows.append(new_row)
    else:
        while len(rows[target_idx]) < len(labels):
            rows[target_idx].append('****')

    row = rows[target_idx]
    row[model_col] = clean_resref
    if label_col is not None:
        row[label_col] = display_label
    if strref_col is not None and not updated:
        row[strref_col] = '****'
    if shadow_col is not None:
        row[shadow_col] = str(int(shadow_size))
    if static_col is not None:
        row[static_col] = str(int(static))
    if bodybag_col is not None:
        row[bodybag_col] = str(int(body_bag))

    twoda.rows = rows
    encoded = codec.encode(twoda)
    library.add_module_resource('placeables', '2DA', encoded)
    return target_idx, updated


def create_placeable_utp_bytes(resref: str, label: str, appearance_id: int) -> bytes:
    """Create a minimal valid ``.utp`` placeable blueprint referencing *appearance_id*."""
    clean_resref = validate_resref(resref)
    display_name = (label or clean_resref).strip()

    gff = GFFFile()
    gff.type = 'UTP '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    root.add('TemplateResRef', clean_resref, 'ResRef')
    root.add('Tag', clean_resref.upper(), 'CExoString')
    root.add('LocName', (-1, [(0, display_name)]), 'CExoLocString')
    root.add('Description', (-1, [(0, '')]), 'CExoLocString')
    root.add('Comment', '', 'CExoString')
    root.add('Appearance', int(appearance_id), 'DWORD')
    root.add('PaletteID', 1, 'BYTE')
    root.add('Faction', 1, 'DWORD')
    root.add('Plot', 0, 'BYTE')
    root.add('Static', 0, 'BYTE')
    root.add('Useable', 1, 'BYTE')
    root.add('HasInventory', 0, 'BYTE')
    root.add('BodyBag', 0, 'BYTE')
    root.add('HP', 10, 'SHORT')
    root.add('CurrentHP', 10, 'SHORT')
    root.add('Hardness', 5, 'BYTE')
    root.add('Fort', 16, 'BYTE')
    root.add('Ref', 0, 'BYTE')
    root.add('Will', 0, 'BYTE')

    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def import_model_into_hak(
    library,
    inspection_or_path,
    options: ModelImportOptions,
) -> ModelImportResult:
    """Compile (if requested), import an ``.mdl`` and siblings, and update ``placeables.2da``."""
    if library is None or library.erf is None:
        raise IOError('No archive is currently open')
    if getattr(library, 'active_archive_kind', None) != 'HAK':
        raise ValueError('Model import is only available when a .hak archive is open.')

    game_dir = getattr(library, 'game_dir', None)
    if isinstance(inspection_or_path, ModelInspection):
        inspection = inspection_or_path
    else:
        inspection = inspect_mdl_file(inspection_or_path, game_dir=game_dir)

    resref = validate_resref(options.resref)
    label = (options.label or resref).strip()
    result = ModelImportResult(model_resref=resref)

    mdl_bytes = inspection.raw_bytes
    if options.compile_mdl and not inspection.is_binary:
        model_dir = os.path.dirname(inspection.path)
        mdl_bytes, comp_warnings = compile_mdl_bytes(mdl_bytes, model_dir=model_dir, game_dir=game_dir)
        result.compiled = True
        result.warnings.extend(comp_warnings)
    else:
        result.warnings.extend(inspection.parse_warnings)

    library.add_module_resource(resref, 'MDL', mdl_bytes)
    result.added_resources.append('{}.mdl'.format(resref))

    for asset in options.include_siblings or ():
        with open(asset.path, 'rb') as fh:
            raw = fh.read()
        asset_resref = resref if asset.kind == 'pwk' else validate_resref(asset.resref)
        library.add_module_resource(asset_resref, asset.ext, raw)
        result.added_resources.append('{}.{}'.format(asset_resref, asset.ext.lower()))

    if options.register_placeable:
        row_idx, updated = register_placeable_2da(
            library,
            resref,
            label=label,
            shadow_size=options.shadow_size,
            static=options.static,
            body_bag=options.body_bag,
            overwrite=options.overwrite_2da_row,
        )
        result.appearance_id = row_idx
        result.placeable_updated = updated
        result.added_resources.append('placeables.2da')

    if options.create_utp:
        appearance_id = result.appearance_id if result.appearance_id is not None else 0
        utp_bytes = create_placeable_utp_bytes(resref, label, appearance_id)
        library.add_module_resource(resref, 'UTP', utp_bytes)
        result.utp_created = True
        result.added_resources.append('{}.utp'.format(resref))

    if hasattr(library, 'twoda') and library.twoda is not None:
        library.twoda.clear()
    if hasattr(library, 'models') and library.models is not None:
        library.models.clear()

    return result
