"""Tests for semantic viewer dispatch (without constructing wx widgets)."""

from types import SimpleNamespace

import neveredit.modernui.viewer_registry as registry_module
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.resource_kinds import ResourceKind
from neveredit.modernui.strrefs import StrRefResolver
from neveredit.modernui.viewer_registry import (
    ViewerPage,
    ViewerRegistry,
    arrange_viewer_pages,
)


def _entry(kind, ext='XYZ'):
    return SimpleNamespace(kind=kind, ext=ext)


def _gff(ext, fields):
    gff = GFFFile()
    gff.type = ext
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    for label, value, type_name in fields:
        gff.add(label, value, type_name)
    return gff


def _tile(tile_id):
    struct = GFFStruct()
    struct.add('Tile_ID', tile_id, 'INT')
    struct.add('Tile_Orientation', 1, 'INT')
    struct.add('Tile_Height', 0, 'INT')
    return struct


def _creature(x, y):
    struct = GFFStruct()
    struct.add('XPosition', x, 'FLOAT')
    struct.add('YPosition', y, 'FLOAT')
    struct.add('Tag', 'GOBLIN', 'CExoString')
    struct.add('TemplateResRef', 'nw_goblin', 'ResRef')
    return struct


def test_default_hints_are_registered():
    hints = ViewerRegistry().supported_hints()
    for hint in (
            'gff', 'grid', 'image', 'strings', 'text', 'script', 'hex',
            'module', 'area', 'creature', 'item', 'door', 'placeable',
            'waypoint', 'trigger', 'dialog', 'faction'):
        assert hint in hints


def test_dialog_hint_uses_the_conversation_factory():
    factory = ViewerRegistry()._factories['dialog']
    assert factory[0] == 'Conversation'
    assert factory[1].__name__ == '<lambda>'


def test_arrange_pages_puts_context_first_and_hex_last():
    properties = ViewerPage('Properties', object(), role='properties')
    gff = ViewerPage('GFF', object())
    text = ViewerPage('Text', object())
    hex_page = ViewerPage('Hex', object(), role='hex')

    context, hex_pages = arrange_viewer_pages(
        [gff, hex_page, properties, text],
    )

    assert context == [gff, properties, text]
    assert hex_pages == [hex_page]


def test_arrange_pages_sorts_context_by_order():
    gff = ViewerPage('GFF', object(), order=40)
    properties = ViewerPage('Properties', object(), order=30)
    map3d = ViewerPage('3D', object(), order=10)
    map2d = ViewerPage('Map', object(), order=20)
    text = ViewerPage('Text', object())
    hex_page = ViewerPage('Hex', object(), role='hex')

    context, hex_pages = arrange_viewer_pages([
        gff, map2d, hex_page, text, properties, map3d,
    ])

    assert context == [map3d, map2d, properties, gff, text]
    assert hex_pages == [hex_page]


def test_registry_keeps_the_strref_resolver():
    resolver = StrRefResolver()
    assert ViewerRegistry(strrefs=resolver).strrefs is resolver


def test_registry_keeps_injected_resources():
    resources = object()
    assert ViewerRegistry(resources=resources).resources is resources


def test_area_factory_uses_injected_sibling_resources(monkeypatch):
    are = _gff('ARE ', [
        ('Width', 2, 'INT'),
        ('Height', 1, 'INT'),
        ('Tileset', 'ttr01', 'ResRef'),
        ('Tile_List', [_tile(5), _tile(6)], 'List'),
    ])
    git = _gff('GIT ', [
        ('Creature List', [_creature(15.0, 5.0)], 'List'),
    ])
    tileset = {'TILE5': {'Imagemap2D': 'TTR01_5'}}

    class StubResources:
        def get_parsed_resource(self, resref, ext):
            if resref != 'demo':
                return None
            return {'ARE': are, 'GIT': git}.get(ext.upper())

        def find_entry(self, resref, ext):
            return None

        def get_tileset(self, resref):
            assert resref == 'ttr01'
            return tileset

    monkeypatch.setattr(
        registry_module, '_make_area_3d',
        lambda parent, model, resources=None: ViewerPage('3D', model, order=10),
    )
    monkeypatch.setattr(
        registry_module, '_make_area',
        lambda parent, model, resources=None: ViewerPage('Map', model, order=20),
    )
    monkeypatch.setattr(
        registry_module, '_property_factory',
        lambda parent, entry, parsed, resolver=None: [
            ViewerPage('Properties', object()),
            ViewerPage('GFF', object()),
        ],
    )

    registry = ViewerRegistry(resources=StubResources())
    entry = SimpleNamespace(
        kind=ResourceKind.AREA, ext='GIT', resref='demo', name='demo.GIT',
    )
    pages = registry.create_pages(None, entry, git)

    assert [page.title for page in pages] == ['3D', 'Map', 'Properties', 'GFF']
    model = pages[1].window
    assert model.width == 2
    assert model.height == 1
    assert [obj.kind for obj in model.objects] == ['creature']
    assert model.tiles[0].image_resref == 'ttr01_5'
    assert model.tiles[0].orientation == 1


def test_area_factory_skips_map_for_gic(monkeypatch):
    gic = _gff('GIC ', [('ScriptHeartbeat', 'nw_script', 'ResRef')])

    def unexpected_map(*args, **kwargs):
        raise AssertionError('GIC must not open a map viewer')

    monkeypatch.setattr(registry_module, '_make_area_3d', unexpected_map)
    monkeypatch.setattr(registry_module, '_make_area', unexpected_map)
    monkeypatch.setattr(
        registry_module, '_property_factory',
        lambda parent, entry, parsed, resolver=None: [
            ViewerPage('Properties', object()),
        ],
    )

    registry = ViewerRegistry()
    entry = SimpleNamespace(
        kind=ResourceKind.AREA, ext='GIC', resref='demo', name='demo.GIC',
    )
    pages = registry.create_pages(None, entry, gic)

    assert [page.title for page in pages] == ['Properties']


def test_registered_factory_overrides_default():
    registry = ViewerRegistry()
    marker = object()
    registry.register(
        'script', 'NWScript',
        lambda parent, entry, parsed: ViewerPage('NWScript', marker),
    )

    page = registry.create_page(None, _entry(ResourceKind.SCRIPT), None)

    assert page.title == 'NWScript'
    assert page.window is marker


def test_factory_can_return_multiple_pages():
    registry = ViewerRegistry()
    pages = (ViewerPage('One', object()), ViewerPage('Two', object()))
    registry.register(
        'area', 'Area',
        lambda parent, entry, parsed: pages,
    )

    created = registry.create_pages(
        None, _entry(ResourceKind.AREA), object(),
    )

    assert created == list(pages)
    assert registry.create_page(
        None, _entry(ResourceKind.AREA), object(),
    ) is pages[0]


def test_factory_returning_none_uses_fallback():
    registry = ViewerRegistry()
    fallback = ViewerPage('Fallback', object())
    registry._fallback = lambda parent, entry, parsed: fallback
    registry.register('dialog', 'Dialog', lambda parent, entry, parsed: None)

    assert registry.create_page(None, _entry(ResourceKind.DIALOG), None) is fallback


def test_unregistered_hint_uses_fallback():
    registry = ViewerRegistry()
    fallback = ViewerPage('Fallback', object())
    registry._fallback = lambda parent, entry, parsed: fallback

    page = registry.create_page(None, _entry(ResourceKind.CREATURE), None)

    assert page is fallback


def test_custom_hint_registration_is_case_insensitive():
    registry = ViewerRegistry()
    marker = object()
    registry.register('MyHint', 'Custom', lambda *args: ViewerPage('Custom', marker))

    kind = SimpleNamespace(viewer_hint='myhint')
    page = registry.create_page(None, SimpleNamespace(kind=kind), None)
    assert page.title == 'Custom'
    assert page.window is marker


def test_property_factory_omits_deprecated_properties_tab(monkeypatch):
    gff = _gff('IFO ', [('Mod_Tag', 'TEST', 'CExoString')])
    monkeypatch.setattr(
        registry_module, '_make_gff',
        lambda parent, parsed, resolver=None, entry=None, workspace=None: ViewerPage('GFF', object(), order=40),
    )

    pages = registry_module._property_factory(None, _entry(ResourceKind.MODULE, 'IFO'), gff)
    assert [p.title for p in pages] == ['GFF']
