"""Headless tests for Stage 3 Aurora parity: Area Properties & Module Properties."""

from types import SimpleNamespace

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_color_helpers_hex_and_rgb():
    from neveredit.modernui.area_props_dialog import (
        int_to_hex,
        int_to_rgb,
        parse_rgb_color,
        rgb_to_int,
    )

    assert rgb_to_int(255, 128, 16) == 0xFF8010
    assert rgb_to_int(300, -5, 1) == 0xFF0001
    assert int_to_rgb(0xFF8010) == (255, 128, 16)
    assert int_to_hex(0xFF8010) == '#FF8010'

    assert parse_rgb_color('#112233') == 0x112233
    assert parse_rgb_color('0xAABBCC') == 0xAABBCC
    assert parse_rgb_color('10, 20, 30') == rgb_to_int(10, 20, 30)
    assert parse_rgb_color('bad', default=0x123456) == 0x123456


def test_area_props_2da_entries_and_command_undo():
    from neveredit.modernui.area_props_dialog import (
        ApplyAreaPropertiesCommand,
        load_2da_entries,
    )

    fake_2da = SimpleNamespace(
        columns=['DisplayName', 'Resource'],
        rows=[
            ['****', '****'],
            ['Rural Day 1', 'mus_rural_day1'],
            ['Tavern', 'mus_tavern'],
        ],
    )
    fake_res = SimpleNamespace(
        find_entry=lambda r, e: object() if (r, e) == ('ambientmusic', '2DA') else None,
        parse_entry=lambda _ent: fake_2da,
    )
    entries = load_2da_entries(
        fake_res, 'ambientmusic', label_cols=('DisplayName',), res_col='Resource',
    )
    assert entries == [
        (1, 'Rural Day 1', 'mus_rural_day1'),
        (2, 'Tavern', 'mus_tavern'),
    ]

    are = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = root
    root.add('SunFogColor', 0x000000, 'DWORD')
    root.add('PlayerVsPlayer', 0, 'BYTE')

    cmd = ApplyAreaPropertiesCommand(are, [
        ('SunFogColor', 'DWORD', 0x334455),
        ('MoonFogColor', 'DWORD', 0x112233),
        ('SunShadows', 'BYTE', 1),
        ('MoonShadows', 'BYTE', 0),
        ('LoadScreenID', 'WORD', 12),
        ('ModSpotCheck', 'INT', -2),
        ('ModListenCheck', 'INT', 4),
        ('PlayerVsPlayer', 'BYTE', 2),
        ('Comments', 'CExoString', 'Main town square'),
    ])
    cmd.execute()
    assert root.entries['SunFogColor'][0] == 0x334455
    assert root.entries['MoonFogColor'][0] == 0x112233
    assert root.entries['LoadScreenID'][0] == 12
    assert root.entries['ModSpotCheck'][0] == -2
    assert root.entries['PlayerVsPlayer'][0] == 2
    assert root.entries['Comments'][0] == 'Main town square'

    cmd.undo()
    assert root.entries['SunFogColor'][0] == 0x000000
    assert root.entries['PlayerVsPlayer'][0] == 0
    assert 'MoonFogColor' not in root.entries
    assert 'Comments' not in root.entries
