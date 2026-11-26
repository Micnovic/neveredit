"""Tests for semantic viewer dispatch (without constructing wx widgets)."""

from types import SimpleNamespace

from neveredit.modernui.resource_kinds import ResourceKind
from neveredit.modernui.strrefs import StrRefResolver
from neveredit.modernui.viewer_registry import (
    ViewerPage,
    ViewerRegistry,
    arrange_viewer_pages,
)


def _entry(kind, ext='XYZ'):
    return SimpleNamespace(kind=kind, ext=ext)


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


def test_registry_keeps_the_strref_resolver():
    resolver = StrRefResolver()
    assert ViewerRegistry(strrefs=resolver).strrefs is resolver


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
