"""Tests for built-in HAK archive editor (create, add files, edit/save, switch MOD <-> HAK)."""

from neveredit.edit.module_factory import (
    add_files_to_archive,
    create_new_hak_file,
    create_new_module_file,
)
from neveredit.file.ERFFile import ERFFile
from neveredit.modernui.main_frame import MainFrame
from neveredit.modernui.resource_model import ResourceLibrary


def test_create_hak_add_files_and_save_roundtrip(tmp_path):
    hak_path = tmp_path / 'my_pack.hak'
    create_new_hak_file(hak_path)

    # Verify raw ERF header is HAK V1.0
    erf = ERFFile()
    erf.fromFile(str(hak_path))
    raw_type = getattr(erf, 'type', b'')
    if isinstance(raw_type, bytes):
        raw_type = raw_type.decode('latin1', errors='replace')
    assert str(raw_type).strip().upper() == 'HAK'
    erf.close()

    # Open in ResourceLibrary, import raw files from disk, save, and reopen
    lib = ResourceLibrary()
    lib.open_archive(hak_path)
    assert lib.active_archive_kind == 'HAK'

    f_2da = tmp_path / 'custom_tbl.2da'
    f_2da.write_bytes(b'2DA V2.0\r\n\r\n    Label\r\n0   Test\r\n')
    f_nss = tmp_path / 'hak_script.nss'
    f_nss.write_bytes(b'void main() {}\n')

    added = add_files_to_archive(lib, [f_2da, f_nss])
    assert len(added) == 2

    payload = lib.workspace.collect_save_payload()
    lib.save_archive(overrides=payload)
    lib.close_archive()

    # Reopen and verify persistence + HAK type preserved
    lib2 = ResourceLibrary()
    lib2.open_archive(hak_path)
    assert lib2.active_archive_kind == 'HAK'
    assert lib2.find_entry('custom_tbl', '2DA') is not None
    assert lib2.find_entry('hak_script', 'NSS') is not None
    assert b'Test' in lib2.read_bytes(lib2.find_entry('custom_tbl', '2DA'))
    lib2.close_archive()


def test_main_frame_switch_between_mod_and_hak(tmp_path):
    mod_path = tmp_path / 'campaign.mod'
    hak_path = tmp_path / 'assets.hak'
    create_new_module_file(mod_path, name='Campaign')
    create_new_hak_file(hak_path)

    class _DummyFrame:
        def __init__(self):
            self.library = ResourceLibrary()
            self._last_module_path = None
            self._known_hak_paths = []
            self.switch_archive_menu = None

        def _confirm_discard_dirty(self):
            return True

        def open_module(self, p):
            self.library.open_archive(p)

        def _rebuild_switch_archive_menu(self):
            pass

    dummy = _DummyFrame()
    dummy.library.open_archive(mod_path)
    assert MainFrame.switch_to_archive(dummy, hak_path) is True
    assert dummy._last_module_path == str(mod_path.resolve())
    assert str(hak_path.resolve()) in dummy._known_hak_paths
    assert dummy.library.active_archive_kind == 'HAK'
    assert MainFrame.switch_to_archive(dummy, mod_path) is True
    assert dummy.library.active_archive_kind == 'MOD'
    dummy.library.close_archive()
