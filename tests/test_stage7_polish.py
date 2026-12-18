"""Tests for Stage 7: TLK V3.0 writer round-trip, DLG props/tokens, TextEditor find/replace."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import create_new_module_file, create_template_resource
from neveredit.file.TLKWriter import write_tlk_bytes
from neveredit.file.TalkTableFile import TalkTableFile
from neveredit.modernui.conversation_editor import _DialogPropsDialog
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.text_editor import TextEditorPanel


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def test_write_tlk_bytes_roundtrip(tmp_path):
    raw = write_tlk_bytes([(0, 'Hello Neverwinter'), (1, ''), (2, 'Farewell')], language_id=0)
    assert raw[:8] == b'TLK V3.0'
    tlk_path = tmp_path / 'custom.tlk'
    tlk_path.write_bytes(raw)

    tlk = TalkTableFile()
    tlk.fromFile(str(tlk_path))
    assert tlk.stringCount == 3
    assert tlk.getString(0) == 'Hello Neverwinter'
    assert tlk.getString(1) == ''
    assert tlk.getString(2) == 'Farewell'
    tlk.tlkFile.close()


def test_text_editor_find_replace_and_dialog_props(wx_app, tmp_path):
    mod_path = tmp_path / 'stage7.mod'
    create_new_module_file(mod_path, name='Stage7')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    nss_e = lib.add_module_resource('find_test', 'NSS', b'void main() { int foo = 1; foo = 2; }\n')
    nss_doc = lib.workspace.open_document(nss_e, lib.read_bytes(nss_e))

    dlg_e = lib.add_module_resource('props_dlg', 'DLG', create_template_resource('props_dlg', 'DLG'))
    dlg_doc = lib.workspace.open_document(dlg_e, lib.read_bytes(dlg_e))

    frame = wx.Frame(None)
    try:
        editor = TextEditorPanel(frame, nss_doc.model, entry=nss_e, workspace=lib.workspace, resources=lib)
        assert editor.find_next('foo') > 0
        replaced = editor.replace_all('foo', 'bar')
        assert replaced == 2
        assert 'bar = 1; bar = 2;' in nss_doc.model.text

        ddlg = _DialogPropsDialog(frame, dlg_doc.model, dlg_e, lib.workspace)
        ddlg.end_ctrl.SetValue('on_dlg_end')
        ddlg.no_zoom_cb.SetValue(True)
        ddlg.apply_changes()
        ddlg.Destroy()
        assert dlg_doc.model.getRoot()['EndConversation'] == 'on_dlg_end'
        assert dlg_doc.model.getRoot()['PreventZoomIn'] == 1
    finally:
        frame.Destroy()
    lib.close()
