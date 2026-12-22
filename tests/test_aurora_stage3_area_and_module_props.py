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


def test_module_props_discovery_expansions_and_command_undo(tmp_path):
    from neveredit.modernui.module_props_dialog import (
        ApplyModulePropertiesCommand,
        decode_expansion_pack,
        discover_nwn_files,
        encode_expansion_pack,
    )

    assert encode_expansion_pack(False, False) == 0
    assert encode_expansion_pack(True, False) == 1
    assert encode_expansion_pack(False, True) == 2
    assert encode_expansion_pack(True, True) == 3
    assert decode_expansion_pack(3) == (True, True)
    assert decode_expansion_pack(1) == (True, False)

    hak_dir = tmp_path / 'hak'
    tlk_dir = tmp_path / 'tlk'
    hak_dir.mkdir()
    tlk_dir.mkdir()
    (hak_dir / 'cep2_top.hak').write_bytes(b'')
    (hak_dir / 'my_tiles.HAK').write_bytes(b'')
    (tlk_dir / 'cep2_custom.tlk').write_bytes(b'')

    haks = discover_nwn_files('hak', nwn_dir=str(tmp_path))
    assert 'cep2_top' in haks and 'my_tiles' in haks
    tlks = discover_nwn_files('tlk', nwn_dir=str(tmp_path))
    assert 'cep2_custom' in tlks

    ifo = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    ifo.rootStructure = root
    root.add('Expansion_Pack', 0, 'WORD')

    cmd = ApplyModulePropertiesCommand(ifo, [
        ('Expansion_Pack', 'WORD', 3),
        ('Mod_StartMovie', 'ResRef', 'intro_bik'),
        ('Mod_Entry_X', 'FLOAT', 12.5),
        ('Mod_Entry_Y', 'FLOAT', 24.0),
        ('Mod_Entry_Z', 'FLOAT', 1.0),
    ])
    cmd.execute()
    assert root.entries['Expansion_Pack'][0] == 3
    assert root.entries['Mod_StartMovie'][0] == 'intro_bik'
    assert abs(root.entries['Mod_Entry_X'][0] - 12.5) < 1e-4

    cmd.undo()
    assert root.entries['Expansion_Pack'][0] == 0
    assert 'Mod_StartMovie' not in root.entries


def test_load_2da_entries_real_twodafile_and_strrefs():
    from neveredit.file.TwoDAFile import TwoDAFile
    from neveredit.modernui.area_props_dialog import load_2da_entries

    tda = TwoDAFile()
    tda.fromFile(
        b'2DA V2.0\n\n'
        b'    Description Resource DisplayName\n'
        b'0   ****        ****     ****\n'
        b'1   63218       mus_rural_day1 ****\n'
        b'2   ****        mus_tavern     Tavern_Theme\n'
    )
    fake_strrefs = SimpleNamespace(lookup=lambda idx: 'Rural Day 1' if idx == 63218 else '')
    fake_res = SimpleNamespace(
        find_entry=lambda r, e: object() if (r, e) == ('ambientmusic', '2DA') else None,
        parse_entry=lambda _ent: tda,
        strrefs=fake_strrefs,
    )
    entries = load_2da_entries(
        fake_res, 'ambientmusic',
        label_cols=('DisplayName', 'Description', 'Resource'),
        res_col='Resource',
    )
    assert entries == [
        (1, 'Rural Day 1', 'mus_rural_day1'),
        (2, 'Tavern_Theme', 'mus_tavern'),
    ]


def test_play_resource_audio_finds_disk_bmu_in_music_dir(tmp_path, monkeypatch):
    from neveredit.modernui import media_viewers

    music_dir = tmp_path / 'music'
    music_dir.mkdir()
    (music_dir / 'mus_rural_day1.bmu').write_bytes(b'BMU V1.0ID3fake_mp3_data')

    launched = []

    class _FakeProc:
        def __init__(self, cmd):
            self.cmd = cmd
            self.terminated = False

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    def _fake_popen(cmd, **_kw):
        p = _FakeProc(cmd)
        launched.append(p)
        return p

    monkeypatch.setattr(media_viewers, 'audio_player_command', lambda path, ext='wav': ['/usr/bin/afplay', path])
    monkeypatch.setattr(media_viewers.subprocess, 'Popen', _fake_popen)

    fake_res = SimpleNamespace(
        find_entry=lambda _r, _e: None,
        game_dir=str(tmp_path),
    )
    ok, msg = media_viewers.play_resource_audio(fake_res, 'mus_rural_day1')
    assert ok is True
    assert 'mus_rural_day1' in msg
    assert len(launched) == 1
    assert launched[0].cmd[1].endswith('.mp3')

    media_viewers.stop_resource_audio()
    assert launched[0].terminated is True
