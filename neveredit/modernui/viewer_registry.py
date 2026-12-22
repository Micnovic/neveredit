"""Registry that maps semantic resource hints to read-only viewer pages.

The registry is wx-free at import time: viewer widgets are imported lazily by
the factories. Specialized viewers (module, area, dialog, creature, ...) can be
registered later without changing :class:`ViewerNotebook` or the resource
model. Until a hint has a specialized factory, the registry falls back to the
existing format-based viewers.
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional

from PIL import Image

from neveredit.edit import BinaryDocument, TextDocument
from neveredit.file.GFFFile import GFFFile
from neveredit.file.TwoDAFile import TwoDAFile

from .strrefs import StrRefResolver


PageFactory = Callable[[Any, Any, Any], Optional['ViewerPage']]
"""Callable signature: ``(parent, entry, parsed) -> ViewerPage | None``."""


@dataclass(frozen=True)
class ViewerPage:
    """A titled wx window to add to the viewer notebook.

    ``role`` marks pages whose position relative to the Info page matters:
    property pages open first, hex dumps stay last.
    """

    title: str
    window: Any
    role: str = 'viewer'
    order: int = 50


def _make_gff(parent, parsed, resolver=None, entry=None, workspace=None):
    from .viewers import GFFViewer
    return ViewerPage(
        'GFF',
        GFFViewer(parent, parsed, resolver, entry=entry, workspace=workspace),
        order=40,
    )


# DEPRECATED (may be used for debug): Properties tab is hidden from the UI
# because it duplicates the GFF tree view.
def _make_property(parent, entry, parsed, resolver=None, workspace=None):
    """DEPRECATED (may be used for debug): build a PropertyViewer page."""
    from .properties import build_property_rows
    from .viewers import PropertyViewer
    rows = build_property_rows(entry, parsed, resolver)
    return ViewerPage(
        'Properties',
        PropertyViewer(
            parent, rows, gff=parsed, resolver=resolver,
            entry=entry, workspace=workspace,
        ),
        role='properties', order=30,
    )


def _make_grid(parent, parsed, entry=None, workspace=None):
    from .viewers import GridViewer
    return ViewerPage('2DA', GridViewer(parent, parsed, entry=entry, workspace=workspace))


def _make_image(parent, parsed, entry=None, workspace=None):
    from .media_viewers import ReplaceableImageViewer
    return ViewerPage(
        'Image',
        ReplaceableImageViewer(parent, parsed, entry=entry, workspace=workspace),
    )


def _make_audio(parent, parsed, entry=None, workspace=None):
    from .media_viewers import AudioViewer
    return ViewerPage(
        'Audio',
        AudioViewer(parent, parsed, entry=entry, workspace=workspace),
    )


def _make_strings(parent, parsed):
    from .tlk_editor import TLKEditorPanel
    return ViewerPage('Strings', TLKEditorPanel(parent, parsed))


def _make_text(parent, parsed, entry=None, workspace=None, resources=None):
    from .viewers import TextViewer
    return ViewerPage(
        'Text',
        TextViewer(parent, parsed, entry=entry, workspace=workspace, resources=resources),
    )


def _make_hex(parent, parsed):
    from .viewers import HexViewer
    return ViewerPage(
        'Hex', HexViewer(parent, parsed if parsed is not None else b''),
        role='hex', order=100,
    )


def _gff_factory(parent, entry, parsed):
    if isinstance(parsed, GFFFile):
        return _make_gff(parent, parsed)
    return None


def _grid_factory(parent, entry, parsed, workspace=None):
    if isinstance(parsed, TwoDAFile):
        return _make_grid(parent, parsed, entry=entry, workspace=workspace)
    return None


def _image_factory(parent, entry, parsed, workspace=None):
    if isinstance(parsed, (Image.Image, BinaryDocument)):
        return _make_image(parent, parsed, entry=entry, workspace=workspace)
    return None


def _audio_factory(parent, entry, parsed, workspace=None):
    if isinstance(parsed, (bytes, bytearray, BinaryDocument)):
        return _make_audio(parent, parsed, entry=entry, workspace=workspace)
    return None


def _strings_factory(parent, entry, parsed):
    if isinstance(parsed, list):
        return _make_strings(parent, parsed)
    return None


def _text_factory(parent, entry, parsed, workspace=None, resources=None):
    if isinstance(parsed, (str, TextDocument)):
        return _make_text(
            parent, parsed, entry=entry, workspace=workspace, resources=resources,
        )
    return None


def _hex_factory(parent, entry, parsed):
    return _make_hex(parent, parsed)


def _property_factory(parent, entry, parsed, resolver=None, workspace=None):
    """Return the raw GFF tree (Properties tab is deprecated; may be used for debug)."""
    if not isinstance(parsed, GFFFile):
        return None
    return [
        _make_gff(parent, parsed, resolver, entry=entry, workspace=workspace),
    ]


def _make_conversation(parent, entry, parsed, resolver=None, workspace=None,
                       resources=None, on_open_resource=None):
    from .conversation_model import build_conversation_model
    from .viewers import ConversationViewer
    name = getattr(entry, 'resref', '') or getattr(entry, 'name', '')
    model = build_conversation_model(parsed, resolver, name)
    return ViewerPage(
        'Conversation',
        ConversationViewer(
            parent, model, gff=parsed, resolver=resolver,
            entry=entry, workspace=workspace,
            resources=resources, on_open_resource=on_open_resource,
        ),
        order=10,
    )


def _call_property_factory(parent, entry, parsed, resolver=None, workspace=None):
    if workspace is None:
        return _property_factory(parent, entry, parsed, resolver)
    return _property_factory(parent, entry, parsed, resolver, workspace=workspace)


def _conversation_factory(parent, entry, parsed, resolver=None, workspace=None,
                          resources=None, on_open_resource=None):
    """Open the dialogue tree first, then its properties and raw GFF."""
    if not isinstance(parsed, GFFFile):
        return None
    return [
        _make_conversation(
            parent, entry, parsed, resolver, workspace=workspace,
            resources=resources, on_open_resource=on_open_resource,
        ),
    ] + _call_property_factory(parent, entry, parsed, resolver, workspace=workspace)


def _make_message(parent, title, message, order=10):
    from .viewers import MessageViewer
    return ViewerPage(title, MessageViewer(parent, message), order=order)


def _make_area_3d(parent, model, resources=None, **kwargs):
    """Open the 3D map before the 2D map."""
    try:
        from .viewer_3d import create_area_3d_viewer
    except Exception as exc:
        return _make_message(
            parent, '3D', '3D view is unavailable in this build: {}'.format(exc),
            order=10,
        )
    return ViewerPage('3D', create_area_3d_viewer(parent, model, resources, **kwargs), order=10)


def _make_area(parent, model, resources=None, are_gff=None, git_gff=None,
               are_key=None, git_key=None, workspace=None, resolver=None):
    from .viewers import AreaMapViewer
    return ViewerPage(
        'Map',
        AreaMapViewer(
            parent, model, resources,
            are_gff=are_gff, git_gff=git_gff,
            are_key=are_key, git_key=git_key,
            workspace=workspace, resolver=resolver,
        ),
        order=20,
    )


def _area_factory(parent, entry, parsed, resolver=None, resources=None, workspace=None,
                  area_payload=None):
    """Open 3D/2D maps first, then the file's properties and GFF."""
    from .area_map_model import build_area_map_model, tileset_resref
    from .object_models import ObjectModelResolver

    ext = str(getattr(entry, 'ext', '')).upper()
    if not isinstance(parsed, GFFFile):
        return None
    if ext == 'GIC':
        base = _call_property_factory(parent, entry, parsed, resolver, workspace=workspace)
        if parent is None:
            return base
        from .tabular_editors import GICEditorPanel
        pages = list(base) if isinstance(base, (list, tuple)) else ([base] if base else [])
        return [
            ViewerPage(
                'Comments',
                GICEditorPanel(parent, parsed, entry=entry, workspace=workspace),
                order=15,
            ),
        ] + pages

    resref = getattr(entry, 'resref', '') or getattr(entry, 'name', '')
    entry_key = getattr(entry, 'key', None)
    are = parsed if ext == 'ARE' else None
    git = parsed if ext == 'GIT' else None
    are_key = entry_key if ext == 'ARE' else None
    git_key = entry_key if ext == 'GIT' else None

    def _open_sibling(sib_ext):
        if resources is None:
            return None, None
        find_entry = getattr(resources, 'find_entry', None)
        sib_entry = find_entry(resref, sib_ext) if find_entry is not None else None
        if sib_entry is not None and workspace is not None and workspace.is_editable(sib_entry):
            doc = workspace.get_document(sib_entry.key)
            if doc is None:
                doc = workspace.open_document(sib_entry, resources.read_bytes(sib_entry))
            if doc is not None:
                return doc.model, sib_entry.key
        return resources.get_parsed_resource(resref, sib_ext), None

    if area_payload is not None and area_payload.area_model is not None:
        if are is None:
            are, are_key = _open_sibling('ARE')
            if are is None:
                are, are_key = area_payload.are_gff, area_payload.are_key
        if git is None:
            git, git_key = _open_sibling('GIT')
            if git is None:
                git, git_key = area_payload.git_gff, area_payload.git_key
        if are is None:
            return _call_property_factory(parent, entry, parsed, resolver, workspace=workspace)
        model = area_payload.area_model
        extra_3d = {
            'scene': area_payload.scene,
            'tileset_catalog': area_payload.tileset_catalog,
            'textures': area_payload.textures,
            'models': area_payload.models,
        }
    else:
        if are is None:
            are, are_key = _open_sibling('ARE')
        if git is None:
            git, git_key = _open_sibling('GIT')

        if are is None:
            return _call_property_factory(parent, entry, parsed, resolver, workspace=workspace)

        tileset = None
        if resources is not None:
            tileset = resources.get_tileset(tileset_resref(are))
        name = getattr(entry, 'name', '') or resref
        model = build_area_map_model(
            are, git, tileset, name=name, resref=resref, resolver=resolver,
            object_models=ObjectModelResolver(resources),
        )
        extra_3d = {}

    if workspace is None:
        area_3d_page = _make_area_3d(parent, model, resources, **extra_3d)
        area_page = _make_area(parent, model, resources)
    else:
        area_3d_page = _make_area_3d(
            parent, model, resources,
            are_gff=are, git_gff=git,
            are_key=are_key, git_key=git_key,
            workspace=workspace, resolver=resolver,
            **extra_3d,
        )
        area_page = _make_area(
            parent, model, resources,
            are_gff=are, git_gff=git,
            are_key=are_key, git_key=git_key,
            workspace=workspace, resolver=resolver,
        )
    return [
        area_3d_page,
        area_page,
    ] + _call_property_factory(parent, entry, parsed, resolver, workspace=workspace)


def _as_pages(result):
    if result is None:
        return []
    if isinstance(result, ViewerPage):
        return [result]
    return list(result)


def arrange_viewer_pages(pages):
    """Return ``(context_pages, hex_pages)`` in display order.

    Every context viewer (text, grid, image, properties, GFF tree, ...) opens
    before the Info tab so the user immediately sees the resource content.
    Context pages are sorted by ``order``; hex dumps are kept separate so the
    notebook can place them last.
    """
    context_pages = []
    hex_pages = []
    for page in pages:
        if getattr(page, 'role', 'viewer') == 'hex':
            hex_pages.append(page)
        else:
            context_pages.append(page)
    context_pages.sort(key=lambda page: getattr(page, 'order', 50))
    return context_pages, hex_pages


def _fallback_page(parent, entry, parsed, resolver=None, workspace=None):
    """Preserve the previous format-based viewer selection."""
    if isinstance(parsed, GFFFile):
        return _make_gff(parent, parsed, resolver, entry=entry, workspace=workspace)
    if isinstance(parsed, TwoDAFile):
        return _make_grid(parent, parsed, entry=entry, workspace=workspace)
    if isinstance(parsed, Image.Image):
        return _make_image(parent, parsed, entry=entry, workspace=workspace)
    if isinstance(parsed, BinaryDocument):
        return _make_hex(parent, parsed.data)
    if isinstance(parsed, list) and getattr(entry, 'ext', '').upper() == 'TLK':
        return _make_strings(parent, parsed)
    if isinstance(parsed, (str, TextDocument)):
        return _make_text(parent, parsed, entry=entry, workspace=workspace)
    return _make_hex(parent, parsed)


class ViewerRegistry:
    """Registry of viewer factories keyed by ``ResourceKind.viewer_hint``."""

    def __init__(self, strrefs=None, resources=None, on_open_resource=None):
        self.strrefs = strrefs or StrRefResolver()
        # Optional wx-free ResourceLibrary used by viewers that need sibling
        # resources (for example an area's GIT or tileset).
        self.resources = resources
        self.on_open_resource = on_open_resource
        self._factories = {}
        self._fallback = lambda parent, entry, parsed: _fallback_page(
            parent, entry, parsed, self.strrefs,
            workspace=getattr(self.resources, 'workspace', None),
        )
        self._register_defaults()

    def register(self, hint, title, factory):
        """Register or replace the factory for a viewer hint."""
        self._factories[str(hint).lower()] = (str(title), factory)

    def supported_hints(self):
        """Return the hints that have an explicit factory."""
        return tuple(sorted(self._factories))

    def create_pages(self, parent, entry, parsed, area_payload=None, creature_payload=None):
        """Create all viewer pages for *entry*, or use the fallback."""
        kind = getattr(entry, 'kind', None)
        hint = getattr(kind, 'viewer_hint', None)
        hint_key = str(hint).lower() if hint else ''
        if hint_key == 'area' and area_payload is not None:
            ws = getattr(self.resources, 'workspace', None)
            pages = _as_pages(_area_factory(
                parent, entry, parsed,
                resolver=self.strrefs,
                resources=self.resources,
                workspace=ws,
                area_payload=area_payload,
            ))
            if pages:
                return pages
        if hint_key == 'creature' and creature_payload is not None and isinstance(parsed, GFFFile):
            from .creature_editor import CreatureEditorPanel
            ws = getattr(self.resources, 'workspace', None)
            return [
                ViewerPage(
                    'Creature',
                    CreatureEditorPanel(
                        parent, parsed,
                        resolver=self.strrefs,
                        entry=entry,
                        workspace=ws,
                        resources=self.resources,
                        on_open_resource=self.on_open_resource,
                        creature_payload=creature_payload,
                    ),
                    order=15,
                ),
                _make_gff(parent, parsed, self.strrefs, entry=entry, workspace=ws),
            ]
        registered = self._factories.get(hint_key) if hint_key else None
        if registered is not None:
            title, factory = registered
            pages = _as_pages(factory(parent, entry, parsed))
            if pages:
                return pages
        return _as_pages(self._fallback(parent, entry, parsed))

    def create_page(self, parent, entry, parsed):
        """Create the first viewer page for *entry*, or use the fallback."""
        pages = self.create_pages(parent, entry, parsed)
        return pages[0] if pages else None

    def _register_defaults(self):
        def _ws():
            return getattr(self.resources, 'workspace', None)

        # These hints already have a matching view of the parsed data.
        self.register(
            'gff', 'GFF',
            lambda parent, entry, parsed: _make_gff(
                parent, parsed, self.strrefs, entry=entry, workspace=_ws(),
            ),
        )
        self.register(
            'grid', '2DA',
            lambda parent, entry, parsed: _grid_factory(
                parent, entry, parsed, workspace=_ws(),
            ),
        )
        self.register(
            'image', 'Image',
            lambda parent, entry, parsed: _image_factory(
                parent, entry, parsed, workspace=_ws(),
            ),
        )
        self.register(
            'audio', 'Audio',
            lambda parent, entry, parsed: _audio_factory(
                parent, entry, parsed, workspace=_ws(),
            ),
        )
        def _soundset_factory(parent, entry, parsed):
            ext = str(getattr(entry, 'ext', '')).upper()
            if ext == 'SSF' and isinstance(parsed, (bytes, bytearray)):
                from .extra_viewers import SSFViewerPanel
                return [
                    ViewerPage(
                    'SoundSet',
                    SSFViewerPanel(parent, parsed, resolver=self.strrefs, resources=self.resources),
                    order=20,
                ),
                    _make_hex(parent, parsed),
                ]
            return _audio_factory(parent, entry, parsed, workspace=_ws())

        def _text_or_extra_factory(parent, entry, parsed):
            ext = str(getattr(entry, 'ext', '')).upper()
            pages = []
            if ext == 'SET':
                from .extra_viewers import SETViewerPanel
                raw_txt = parsed.text if isinstance(parsed, TextDocument) else str(parsed or '')
                pages.append(ViewerPage('Tileset', SETViewerPanel(parent, raw_txt), order=20))
            elif ext == 'MDL':
                from .extra_viewers import MDLViewerPanel
                raw_txt = parsed.text if isinstance(parsed, TextDocument) else parsed
                pages.append(ViewerPage(
                    'Model',
                    MDLViewerPanel(
                        parent, raw_txt,
                        resources=self.resources,
                        resref=getattr(entry, 'resref', None),
                    ),
                    order=20,
                ))
            base = _text_factory(parent, entry, parsed, workspace=_ws(), resources=self.resources)
            if base is not None:
                pages.append(base)
            return pages or None

        def _hex_or_ncs_factory(parent, entry, parsed):
            ext = str(getattr(entry, 'ext', '')).upper()
            if ext == 'NCS' and isinstance(parsed, (bytes, bytearray)):
                from .extra_viewers import NCSViewerPanel
                return [
                    ViewerPage('Disassembly', NCSViewerPanel(parent, parsed), order=20),
                    _make_hex(parent, parsed),
                ]
            return _hex_factory(parent, entry, parsed)

        def _model_factory(parent, entry, parsed):
            from .extra_viewers import MDLViewerPanel
            raw_txt = parsed.text if isinstance(parsed, TextDocument) else parsed
            pages = [
                ViewerPage(
                    'Model',
                    MDLViewerPanel(
                        parent, raw_txt,
                        resources=self.resources,
                        resref=getattr(entry, 'resref', None),
                    ),
                    order=20,
                ),
            ]
            base = _text_factory(parent, entry, parsed, workspace=_ws(), resources=self.resources)
            if base is not None:
                pages.append(base)
            return pages

        self.register('model', 'Model', _model_factory)
        self.register('soundset', 'SoundSet', _soundset_factory)
        self.register('strings', 'Strings', _strings_factory)
        self.register('text', 'Text', _text_or_extra_factory)
        self.register(
            'script', 'Text',
            lambda parent, entry, parsed: _text_factory(
                parent, entry, parsed, workspace=_ws(), resources=self.resources,
            ),
        )
        self.register('hex', 'Hex', _hex_or_ncs_factory)

        # GFF-backed semantic kinds get the raw GFF tree (Properties tab is deprecated).
        property_hints = (
            'module', 'gui',
        )
        for hint in property_hints:
            self.register(
                hint, 'GFF',
                lambda parent, entry, parsed: _property_factory(
                    parent, entry, parsed, self.strrefs, workspace=_ws(),
                ),
            )

        def _palette_factory(parent, entry, parsed):
            ext = str(getattr(entry, 'ext', '')).upper()
            if ext in ('PTM', 'PTT'):
                from .tabular_editors import PaletteTablePanel
                return _with_domain_page('Table', PaletteTablePanel, parent, entry, parsed)
            from .itp_editor import ITPPaletteEditorPanel
            return _with_domain_page('Palette', ITPPaletteEditorPanel, parent, entry, parsed)

        self.register('palette', 'Palette', _palette_factory)

        def _with_domain_page(title, panel_cls, parent, entry, parsed, pass_resources=False):
            if not isinstance(parsed, GFFFile):
                return None
            kwargs = {'entry': entry, 'workspace': _ws()}
            if pass_resources:
                kwargs['resources'] = self.resources
            if panel_cls.__name__ in ('CreatureEditorPanel', 'BlueprintEditorPanel'):
                kwargs['on_open_resource'] = self.on_open_resource
            if panel_cls.__name__ != 'FactionEditorPanel':
                kwargs['resolver'] = self.strrefs
            return [
                ViewerPage(title, panel_cls(parent, parsed, **kwargs), order=15),
                _make_gff(parent, parsed, self.strrefs, entry=entry, workspace=_ws()),
            ]

        def _journal_factory(parent, entry, parsed):
            from .journal_editor import JournalEditorPanel
            return _with_domain_page('Journal', JournalEditorPanel, parent, entry, parsed)

        def _faction_factory(parent, entry, parsed):
            from .faction_editor import FactionEditorPanel
            return _with_domain_page('Factions', FactionEditorPanel, parent, entry, parsed)

        def _item_factory(parent, entry, parsed):
            from .item_editor import ItemEditorPanel
            return _with_domain_page('Item', ItemEditorPanel, parent, entry, parsed, pass_resources=True)

        def _creature_factory(parent, entry, parsed):
            from .creature_editor import CreatureEditorPanel
            return _with_domain_page('Creature', CreatureEditorPanel, parent, entry, parsed, pass_resources=True)

        def _waypoint_factory(parent, entry, parsed):
            from .waypoint_editor import WaypointEditorPanel
            return _with_domain_page('Waypoint', WaypointEditorPanel, parent, entry, parsed)

        def _merchant_factory(parent, entry, parsed):
            from .merchant_editor import MerchantEditorPanel
            return _with_domain_page('Merchant', MerchantEditorPanel, parent, entry, parsed, pass_resources=True)

        def _blueprint_factory(parent, entry, parsed):
            from .blueprint_editor import BlueprintEditorPanel
            return _with_domain_page('Blueprint', BlueprintEditorPanel, parent, entry, parsed, pass_resources=True)

        self.register('journal', 'Journal', _journal_factory)
        self.register('faction', 'Factions', _faction_factory)
        self.register('item', 'Item', _item_factory)
        self.register('creature', 'Creature', _creature_factory)
        self.register('waypoint', 'Waypoint', _waypoint_factory)
        self.register('merchant', 'Merchant', _merchant_factory)
        for bp_hint in ('placeable', 'door', 'trigger', 'encounter', 'sound_object'):
            self.register(bp_hint, 'Blueprint', _blueprint_factory)

        # ARE and GIT resources get a 2D map backed by their sibling file.
        # GIC has no geometry, so it gets the tabular Comments editor + generic property pages.
        self.register(
            'area', 'Map',
            lambda parent, entry, parsed: _area_factory(
                parent, entry, parsed, self.strrefs, self.resources,
                workspace=_ws(),
            ),
        )

        # DLG resources get a dedicated dialogue tree in addition to the
        # generic property and GFF pages.
        self.register(
            'dialog', 'Conversation',
            lambda parent, entry, parsed: _conversation_factory(
                parent, entry, parsed, self.strrefs, workspace=_ws(),
                resources=self.resources, on_open_resource=self.on_open_resource,
            ),
        )
