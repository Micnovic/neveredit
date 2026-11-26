"""Tests for locating classic and Enhanced Edition NWN installations."""

from neveredit.util import Preferences
from neveredit.util.nwn_paths import (
    configured_nwn_dir,
    find_nwn_dir,
    find_nwn_key,
)


class StubPreferences:
    def __init__(self, path):
        self.path = path

    def __getitem__(self, key):
        return self.path


def _no_configured_path(monkeypatch):
    monkeypatch.setattr(Preferences, 'getPreferences', lambda: StubPreferences(''))


def test_find_nwn_key_accepts_classic_chitin(monkeypatch, tmp_path):
    _no_configured_path(monkeypatch)
    key = tmp_path / 'chitin.key'
    key.write_bytes(b'')

    assert find_nwn_key(str(tmp_path)) == str(key)
    assert find_nwn_dir(candidates=[str(tmp_path)]) == str(tmp_path)


def test_find_nwn_key_accepts_enhanced_edition_data_dir(monkeypatch, tmp_path):
    _no_configured_path(monkeypatch)
    data = tmp_path / 'data'
    data.mkdir()
    key = data / 'nwn_base.key'
    key.write_bytes(b'')

    assert find_nwn_key(str(tmp_path)) == str(key)
    assert find_nwn_dir(candidates=[str(tmp_path)]) == str(tmp_path)


def test_find_nwn_key_ignores_missing_directories(tmp_path):
    assert find_nwn_key(str(tmp_path)) == ''


def test_configured_nwn_dir_uses_enhanced_edition_path(monkeypatch, tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'nwn_base.key').write_bytes(b'')
    monkeypatch.setattr(
        Preferences, 'getPreferences', lambda: StubPreferences(str(tmp_path)),
    )

    assert configured_nwn_dir() == str(tmp_path)


def test_configured_nwn_dir_ignores_path_without_key_files(monkeypatch, tmp_path):
    monkeypatch.setattr(
        Preferences, 'getPreferences', lambda: StubPreferences(str(tmp_path)),
    )

    assert configured_nwn_dir() == ''
