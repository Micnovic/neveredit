"""Tests for ModulePropertiesDialog (editing module.ifo via EditWorkspace)."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import create_new_module_file
from neveredit.modernui.module_props_dialog import ModulePropertiesDialog
from neveredit.modernui.resource_model import ResourceLibrary


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    return app


def test_module_properties_dialog_apply_and_undo(wx_app, tmp_path):
    mod_path = tmp_path / 'props.mod'
    create_new_module_file(mod_path, name='Original Name', tag='orig_tag')

    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    ifo_entry = lib.find_entry('module', 'IFO')
    doc = lib.workspace.open_document(ifo_entry, lib.read_bytes(ifo_entry))

    frame = wx.Frame(None)
    dlg = ModulePropertiesDialog(frame, lib, ifo_entry, doc.model)
    try:
        dlg.name_ctrl.SetValue('Updated Module')
        dlg.tag_ctrl.SetValue('new_tag')
        dlg.custom_tlk_ctrl.SetValue('my_custom')
        dlg.hak_list.Append('cep_top')
        dlg.hak_list.Append('cep_base')
        dlg.event_ctrls['Mod_OnModLoad'].SetValue('on_mod_load')
        dlg._var_rows.append(('quest_stage', 1, '3'))

        dlg.apply_changes()
    finally:
        dlg.Destroy()
        frame.Destroy()

    root = doc.model.getRoot()
    assert root['Mod_Tag'] == 'new_tag'
    assert root['Mod_CustomTlk'] == 'my_custom'
    assert root['Mod_OnModLoad'] == 'on_mod_load'
    assert [s['Mod_Hak'] for s in root['Mod_HakList']] == ['cep_top', 'cep_base']
    assert len(root['VarTable']) == 1
    assert root['VarTable'][0]['Name'] == 'quest_stage'
    assert root['VarTable'][0]['Value'] == 3
    assert lib.workspace.is_dirty(ifo_entry.key)

    # Undo restores original values
    lib.workspace.undo(ifo_entry.key)
    assert root['Mod_Tag'] == 'orig_tag'
    assert root['Mod_HakList'] == []
    assert root['VarTable'] == []
    lib.close()
