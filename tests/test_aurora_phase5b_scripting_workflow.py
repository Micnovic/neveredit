"""Tests for Phase 5B: script editor Show info/Go to Definition, incremental builds, backups."""

import os
from types import SimpleNamespace
import pytest
wx = pytest.importorskip('wx')

from neveredit.edit.module_backup import create_module_backup
from neveredit.edit.module_builder import build_module_report
from neveredit.edit.module_factory import create_new_module_file
from neveredit.edit.script_compiler import compile_all_scripts, compute_script_fingerprint
from neveredit.modernui.module_maintenance_dialogs import BuildModuleDialog
from neveredit.modernui.nwscript_index import NWScriptIndex, ScriptSymbol
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.text_editor import TextEditorPanel


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    yield app


def test_script_editor_show_token_info_and_goto_definition(wx_app):
    source = (
        '#include "my_inc"\n'
        'void MyHelper(int x) {\n'
        '}\n'
        'void main() {\n'
        '    GetFirstPC();\n'
        '    MyHelper(1);\n'
        '}\n'
    )
    entry = SimpleNamespace(key=('test_sc', 'NSS'), resref='test_sc', ext='NSS', name='test_sc.nss', source='module')
    navigated = []
    frame = wx.Frame(None)
    try:
        panel = TextEditorPanel(
            frame, source, entry=entry,
            on_navigate_resource=lambda res, ext: navigated.append((res, ext)),
        )
        # Seed a known symbol in the script index
        panel._script_index = NWScriptIndex([
            ScriptSymbol(name='GetFirstPC', kind='function', return_type='object', signature='object GetFirstPC()', doc='Returns first PC.'),
        ])
        assert panel._token_at_pos(source.index('GetFirstPC') + 3) == 'GetFirstPC'
        assert panel._include_at_line('#include "my_inc"') == 'my_inc'

        # Show info opens Reference side panel, sets search query, selects symbol, populates doc
        assert panel.show_token_info('GetFirstPC') is True
        assert panel.ref_panel.IsShown() is True
        assert panel.ref_search.GetValue() == 'GetFirstPC'
        assert 'GetFirstPC' in panel.ref_doc.GetValue()
        assert 'Returns first PC.' in panel.ref_doc.GetValue()

        # Open #include
        assert panel.open_include_at_cursor('my_inc') is True
        assert navigated == [('my_inc', 'NSS')]

        # Go to Definition finds local function
        assert panel.goto_definition('MyHelper') is True
    finally:
        frame.Destroy()


def test_incremental_script_compilation_and_build_dialog(wx_app, tmp_path):
    mod_path = tmp_path / 'inc_build.mod'
    create_new_module_file(mod_path, name='Inc Build')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource('sc_main', 'NSS', b'void main() {\n    return;\n}\n')

    # First build compiles the script
    r1 = build_module_report(lib, compile_scripts=True, compiler_mode='builtin', incremental=True)
    assert r1.compiled_ok == 1
    assert r1.compiled_skipped == 0

    # Second build with incremental=True skips unchanged script
    r2 = build_module_report(lib, compile_scripts=True, compiler_mode='builtin', incremental=True)
    assert r2.compiled_ok == 0
    assert r2.compiled_skipped == 1

    # Modify script -> recompiles
    lib.add_module_resource('sc_main', 'NSS', b'void main() {\n    // changed\n    return;\n}\n')
    r3 = build_module_report(lib, compile_scripts=True, compiler_mode='builtin', incremental=True)
    assert r3.compiled_ok == 1
    assert r3.compiled_skipped == 0

    # BuildModuleDialog.run_build works (verifies module_builder import fix)
    frame = wx.Frame(None)
    try:
        dlg = BuildModuleDialog(frame, lib, compiler_mode='builtin')
        rep = dlg.run_build()
        assert rep.compiled_skipped == 1
        dlg.Destroy()
    finally:
        frame.Destroy()


def test_create_module_backup_and_rotation(tmp_path):
    mod = tmp_path / 'demo.mod'
    mod.write_bytes(b'MOD V1.0')
    bak_dir = tmp_path / 'backups'
    created = []
    for _ in range(5):
        b = create_module_backup(mod, backup_dir=bak_dir, max_backups=3)
        assert b is not None and os.path.isfile(b)
        created.append(b)
    remaining = [f for f in os.listdir(bak_dir) if f.endswith('.bak')]
    assert len(remaining) == 3
