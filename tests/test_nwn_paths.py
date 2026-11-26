"""Tests for locating classic and Enhanced Edition NWN installations."""

from neveredit.util.nwn_paths import find_nwn_dir, find_nwn_key


def test_find_nwn_key_accepts_classic_chitin(tmp_path):
    key = tmp_path / 'chitin.key'
    key.write_bytes(b'')

    assert find_nwn_key(str(tmp_path)) == str(key)
    assert find_nwn_dir(candidates=[str(tmp_path)]) == str(tmp_path)


def test_find_nwn_key_accepts_enhanced_edition_data_dir(tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    key = data / 'nwn_base.key'
    key.write_bytes(b'')

    assert find_nwn_key(str(tmp_path)) == str(key)
    assert find_nwn_dir(candidates=[str(tmp_path)]) == str(tmp_path)


def test_find_nwn_key_ignores_missing_directories(tmp_path):
    assert find_nwn_key(str(tmp_path)) == ''
