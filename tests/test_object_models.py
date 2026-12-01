"""Tests for resolving placed objects to MDL resources."""

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.modernui.object_models import ObjectModelResolver


def _table(rows, columns):
    table = TwoDAFile()
    table.columnLabels = ['RowNumber'] + columns
    table.rows = rows
    return table


def _template(fields):
    gff = GFFFile()
    gff.type = 'UTP '
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    for label, value, type_name in fields:
        gff.add(label, value, type_name)
    return gff


def _struct(**fields):
    struct = GFFStruct()
    for label, value in fields.items():
        struct.add(label, value, 'INT' if isinstance(value, int) else 'CExoString')
    return struct


class StubResources:
    def __init__(self, tables=None, templates=None, models=()):
        self.tables = tables or {}
        self.templates = templates or {}
        self.models = {name.casefold() for name in models}
        self.table_calls = []

    def get_parsed_resource(self, resref, ext):
        ext = ext.upper()
        key = str(resref).casefold()
        if ext == '2DA':
            self.table_calls.append(key)
            return self.tables.get(key)
        return self.templates.get((key, ext))

    def find_entry(self, resref, ext):
        assert ext.upper() == 'MDL'
        return object() if str(resref).casefold() in self.models else None


def test_placeable_uses_appearance_table_and_checks_mdl_exists():
    resources = StubResources(
        tables={'placeables.2da': _table(
            [['0', '****'], ['1', 'PLC_WAGON']], ['ModelName'],
        )},
        models=['plc_wagon'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve(
        'placeable', _struct(Appearance=1), 'plc_wagon',
    ) == 'plc_wagon'
    assert resolver.resolve(
        'placeable', _struct(Appearance=0), 'plc_wagon',
    ) is None


def test_door_prefers_explicit_appearance_then_generic_type():
    resources = StubResources(
        tables={
            'doortypes.2da': _table(
                [[str(i), 'T_DOOR07' if i == 7 else '****'] for i in range(8)],
                ['Model'],
            ),
            'genericdoors.2da': _table(
                [['0', 'T_DOOR01'], ['1', 'T_DOOR02']], ['MODELNAME'],
            ),
        },
        models=['t_door07', 't_door02'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve('door', _struct(Appearance=7), 'nw_door') == 't_door07'
    assert resolver.resolve(
        'door', _struct(Appearance=0, GenericType=1), 'nw_door',
    ) == 't_door02'


def test_creature_uses_race_and_skips_part_based_models():
    resources = StubResources(
        tables={'appearance.2da': _table(
            [['0', 'P', '****'], ['1', 'S', 'NW_GOBLIN']],
            ['MODELTYPE', 'RACE'],
        )},
        models=['nw_goblin'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve(
        'creature', _struct(Appearance_Type=1), 'nw_goblin',
    ) == 'nw_goblin'
    assert resolver.resolve(
        'creature', _struct(Appearance_Type=0), 'nw_goblin',
    ) is None


def test_resolve_models_is_the_extension_point_for_part_based_creatures():
    resources = StubResources(
        tables={'appearance.2da': _table(
            [['0', 'S', 'NW_GOBLIN'], ['1', 'P', 'NW_HUMAN']],
            ['MODELTYPE', 'RACE'],
        )},
        models=['nw_goblin'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve_models(
        'creature', _struct(Appearance_Type=0), 'nw_goblin',
    ) == ('nw_goblin',)
    # Part-based creatures are recognised now; body.2da expansion will be a
    # resolver-only change, so scene/renderer need no further work.
    assert resolver.resolve_models(
        'creature', _struct(Appearance_Type=1), 'nw_human',
    ) == ()
    assert resolver.resolve(
        'creature', _struct(Appearance_Type=1), 'nw_human',
    ) is None


def test_template_fields_are_used_when_instance_omits_appearance():
    template = _template([('Appearance', 1, 'INT')])
    resources = StubResources(
        tables={'placeables.2da': _table(
            [['0', '****'], ['1', 'PLC_CHEST']], ['modelname'],
        )},
        templates={('plc_chest', 'UTP'): template},
        models=['plc_chest'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve('placeable', None, 'plc_chest') == 'plc_chest'


def test_waypoint_defaults_to_first_appearance_row():
    resources = StubResources(
        tables={'waypoint.2da': _table(
            [['0', 'wp_marker'], ['1', 'wp_other']], ['RESREF'],
        )},
        models=['wp_marker'],
    )
    resolver = ObjectModelResolver(resources)

    assert resolver.resolve('waypoint', _struct(Appearance=0), 'utw') == 'wp_marker'


def test_missing_resources_and_unsupported_kinds_are_safe():
    assert ObjectModelResolver().resolve('placeable', _struct(Appearance=1)) is None
    resolver = ObjectModelResolver(StubResources())
    assert resolver.resolve('trigger', _struct(), 'nw_script') is None


def test_lookups_are_cached():
    resources = StubResources(
        tables={'placeables.2da': _table(
            [['0', '****'], ['1', 'PLC_WAGON']], ['ModelName'],
        )},
        models=['plc_wagon'],
    )
    resolver = ObjectModelResolver(resources)
    struct = _struct(Appearance=1)

    assert resolver.resolve('placeable', struct, 'plc_wagon') == 'plc_wagon'
    assert resolver.resolve('placeable', struct, 'plc_wagon') == 'plc_wagon'
    assert resources.table_calls == ['placeables.2da']
    assert len(resolver._cache) == 1
