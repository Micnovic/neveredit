"""Tests for wx-free semantic property extraction."""

from types import SimpleNamespace

from neveredit.file.CExoLocString import CExoLocString
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.properties import (
    PropertyRow,
    build_property_rows,
    format_property_value,
)
from neveredit.modernui.resource_kinds import ResourceKind
from neveredit.modernui.strrefs import StrRefResolver


class FakeTlk:
    def getString(self, strref):
        return {5: 'Resolved module name'}.get(strref)


def make_gff():
    gff = GFFFile()
    gff.type = 'FOMD'
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    # GFF fields store the raw (strref, local strings) tuple.
    gff.add('Mod_Name', (5, []), 'CExoLocString')
    gff.add('Mod_DawnHour', 6, 'INT')
    gff.add('Mod_Tag', 'demo', 'CExoString')

    area_props = GFFStruct()
    area_props.add('AmbientSndDayVol', 64, 'INT')
    gff.add('AreaProperties', area_props, 'Struct')
    return gff


def make_entry(kind, ext):
    return SimpleNamespace(kind=kind, ext=ext, name='demo.' + ext.lower())


def _row(rows, name):
    return next(row for row in rows if row.name == name)


def test_module_uses_legacy_property_dictionary():
    rows = build_property_rows(
        make_entry(ResourceKind.MODULE, 'IFO'),
        make_gff(),
        StrRefResolver(main_tlk=FakeTlk()),
    )

    name = _row(rows, 'Mod_Name')
    assert name.section == 'Module'
    assert name.spec == 'CExoLocString'
    assert name.type_name == 'CExoLocString'
    assert name.display == 'Resolved module name'
    assert _row(rows, 'Mod_DawnHour').display == '6'
    assert _row(rows, 'Mod_Tag').spec == 'CExoString'


def test_nested_field_with_dotted_spec_is_resolved():
    kind = SimpleNamespace(viewer_hint='area')
    rows = build_property_rows(make_entry(kind, 'GIT'), make_gff())

    field = _row(rows, 'AreaProperties.AmbientSndDayVol')
    assert field.section == 'Area instances'
    assert field.display == '64'
    assert field.spec.startswith('Integer')


def test_dialog_properties_use_node_property_lists():
    gff = GFFFile()
    gff.type = 'DLG '
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    gff.add('DelayEntry', 0, 'INT')
    gff.add('Active', 'cond', 'ResRef')
    kind = SimpleNamespace(viewer_hint='dialog')

    rows = build_property_rows(make_entry(kind, 'DLG'), gff)

    assert _row(rows, 'DelayEntry').section == 'Conversation'
    assert _row(rows, 'Active').spec == 'ResRef,NSS'


def test_unknown_semantic_kind_falls_back_to_all_root_fields():
    rows = build_property_rows(
        make_entry(ResourceKind.GENERIC_GFF, 'GFF'), make_gff(),
    )

    assert rows
    assert all(row.section == 'Other' for row in rows)
    assert {row.name for row in rows} >= {
        'Mod_Name', 'Mod_DawnHour', 'Mod_Tag', 'AreaProperties',
    }


def test_non_gff_input_has_no_rows():
    assert build_property_rows(make_entry(ResourceKind.MODULE, 'IFO'), b'data') == []


def test_format_property_value_handles_legacy_types():
    resolver = StrRefResolver(main_tlk=FakeTlk())
    assert format_property_value(CExoLocString((5, [])), resolver) == 'Resolved module name'
    assert format_property_value(b'\x01\x02') == '0102'
    assert format_property_value([1, 2, 3]) == '[3 items]'
    assert format_property_value(1.5) == '1.5'
    assert format_property_value(None) == ''
    assert isinstance(
        PropertyRow('S', 'n', 1, '1', 'Integer', 'INT'),
        PropertyRow,
    )
