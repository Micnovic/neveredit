"""Tests for explicit strref/localized-string resolution."""

from neveredit.file.CExoLocString import CExoLocString
from neveredit.modernui.gff_tree import _format_value
from neveredit.modernui.strrefs import StrRefResolver


class FakeTlk:
    def __init__(self, strings):
        self.strings = strings

    def getString(self, strref):
        return self.strings.get(strref)


def make_resolver():
    return StrRefResolver(
        main_tlk=FakeTlk({5: 'Main five', 7: 'Main seven'}),
        custom_tlk=FakeTlk({5: 'Custom five', 9: 'Custom nine'}),
    )


def test_lookup_prefers_main_tlk():
    assert make_resolver().lookup(5) == 'Main five'


def test_lookup_uses_custom_tlk_for_alternate_strrefs():
    resolver = make_resolver()
    assert resolver.lookup(0x01000005) == 'Custom five'
    assert resolver.lookup(0x01000009) == 'Custom nine'


def test_lookup_falls_back_to_main_tlk_for_alternate_strrefs():
    assert make_resolver().lookup(0x01000007) == 'Main seven'


def test_lookup_rejects_invalid_strrefs():
    resolver = make_resolver()
    for value in (None, -1, 0xFFFFFFFF, 'x'):
        assert resolver.lookup(value) is None


def test_format_loc_string_prefers_embedded_text():
    loc = CExoLocString((5, [(0, 'Embedded name')]))
    assert make_resolver().format_loc_string(loc) == 'Embedded name'


def test_format_loc_string_falls_back_to_tlk():
    loc = CExoLocString((5, []))
    assert make_resolver().format_loc_string(loc) == 'Main five'


def test_format_loc_string_shows_unresolved_strref():
    loc = CExoLocString((1234, []))
    assert make_resolver().format_loc_string(loc) == '<strref 1234>'


def test_gff_tree_uses_resolver_for_loc_strings():
    loc = CExoLocString((5, []))
    assert _format_value(loc, 'CExoLocString', make_resolver()) == 'Main five'


def test_from_manager_reads_tlk_attributes():
    manager = type('Manager', (), {
        'mainDialogFile': FakeTlk({1: 'One'}),
        'customTlkFile': FakeTlk({2: 'Two'}),
    })()
    resolver = StrRefResolver.from_manager(manager)

    assert resolver.lookup(1) == 'One'
    assert resolver.lookup(0x01000002) == 'Two'
