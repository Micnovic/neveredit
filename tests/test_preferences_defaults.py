"""Defaults that determine where game data is found on macOS."""

import sys

import pytest

from neveredit.util import Preferences


@pytest.mark.skipif(sys.platform != 'darwin', reason='macOS default')
def test_default_nwn_dir_is_enhanced_edition(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    prefs = Preferences.Preferences()

    prefs.load()

    assert prefs['NWNAppDir'] == (
        '/Applications/Neverwinter Nights Enhanced Edition'
    )
