"""Tests for cross-platform paths, preferences, audio playback, and build scripts."""

import sys
from pathlib import Path

from neveredit.util import Preferences, nwn_paths
from neveredit.modernui.media_viewers import audio_player_command


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / 'scripts'


def test_default_pref_path_per_platform(tmp_path):
    mac = Preferences.default_pref_path(platform='darwin', env={}, home='/Users/alice')
    assert mac.replace('\\', '/').endswith('Library/Application Support/Neveredit/preferences.plist')

    win = Preferences.default_pref_path(
        platform='win32',
        env={'APPDATA': r'C:\Users\alice\AppData\Roaming'},
        home=r'C:\Users\alice',
    )
    assert 'AppData' in win and win.endswith('preferences.plist')

    linux_xdg = Preferences.default_pref_path(
        platform='linux',
        env={'XDG_CONFIG_HOME': str(tmp_path / 'xdg')},
        home=str(tmp_path / 'home'),
    )
    assert linux_xdg == str(tmp_path / 'xdg' / 'neveredit' / 'preferences.plist')

    # Legacy ~/.neveredit is respected when present
    legacy_home = tmp_path / 'legacy_home'
    legacy_home.mkdir()
    legacy_file = legacy_home / '.neveredit'
    legacy_file.write_text('', encoding='utf-8')
    assert Preferences.default_pref_path(
        platform='linux', env={}, home=str(legacy_home),
    ) == str(legacy_file)


def test_default_nwn_dir_candidates_per_platform():
    mac = nwn_paths.default_nwn_dir_candidates(platform='darwin')
    assert any('/Applications/' in p for p in mac)

    win = nwn_paths.default_nwn_dir_candidates(
        platform='win32',
        env={'ProgramFiles(x86)': r'C:\Program Files (x86)', 'ProgramFiles': r'C:\Program Files'},
    )
    assert any('Steam' in p and 'Neverwinter Nights' in p for p in win)
    assert any('Beamdog' in p for p in win)

    linux = nwn_paths.default_nwn_dir_candidates(platform='linux')
    assert any('.local/share/Steam' in p for p in linux)


def test_find_nwn_key_case_insensitive(tmp_path):
    data_dir = tmp_path / 'Data'
    data_dir.mkdir()
    key_file = data_dir / 'Chitin.KEY'
    key_file.write_bytes(b'KEY ')
    found = nwn_paths.find_nwn_key(str(tmp_path))
    assert found and Path(found).samefile(key_file)


def test_audio_player_command_per_platform():
    cmd_mac = audio_player_command('/tmp/a.wav', ext='wav', platform='darwin',
                                   which=lambda name: '/usr/bin/afplay' if name == 'afplay' else None)
    assert cmd_mac == ['/usr/bin/afplay', '/tmp/a.wav']

    cmd_win_wav = audio_player_command(r'C:\tmp\a.wav', ext='wav', platform='win32',
                                       which=lambda _name: None)
    assert cmd_win_wav == ['__winsound__', r'C:\tmp\a.wav']

    cmd_win_mp3 = audio_player_command(r'C:\tmp\a.mp3', ext='mp3', platform='win32',
                                       which=lambda name: r'C:\ffmpeg\ffplay.exe' if name == 'ffplay' else None)
    assert cmd_win_mp3[0] == r'C:\ffmpeg\ffplay.exe'

    cmd_linux = audio_player_command('/tmp/a.wav', ext='wav', platform='linux',
                                     which=lambda name: '/usr/bin/paplay' if name == 'paplay' else None)
    assert cmd_linux == ['/usr/bin/paplay', '/tmp/a.wav']


def test_build_scripts_pyinstaller_commands():
    sys.path.insert(0, str(SCRIPTS_DIR))
    try:
        import build_app_macos
        import build_app_windows
        import build_app_linux

        mac_args = build_app_macos.parse_args(['--dry-run'])
        mac_cmd = build_app_macos.pyinstaller_command(mac_args)
        assert '--osx-bundle-identifier' in mac_cmd
        assert '--onedir' in mac_cmd

        win_args = build_app_windows.parse_args(['--dry-run'])
        win_cmd = build_app_windows.pyinstaller_command(win_args)
        assert '--onedir' in win_cmd
        assert '--osx-bundle-identifier' not in win_cmd

        lin_args = build_app_linux.parse_args(['--dry-run'])
        lin_cmd = build_app_linux.pyinstaller_command(lin_args)
        assert '--onedir' in lin_cmd
        assert '--icon' not in lin_cmd
    finally:
        if str(SCRIPTS_DIR) in sys.path:
            sys.path.remove(str(SCRIPTS_DIR))
