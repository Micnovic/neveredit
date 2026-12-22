"""Tests for Stage 2 area commands, instance/area dialogs, and enhanced DLG editor."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import (
    EditAreaTileCommand,
    ScaleAreaObjectCommand,
    SetStartingLocationCommand,
    add_area_to_module,
    create_new_module_file,
    create_template_resource,
)
from neveredit.file.GFFFile import GFFStruct
from neveredit.modernui.area_props_dialog import AreaPropertiesDialog
from neveredit.modernui.conversation_editor import ConversationEditorPanel
from neveredit.modernui.conversation_model import build_conversation_model
from neveredit.modernui.instance_props_dialog import InstancePropertiesDialog
from neveredit.modernui.resource_model import ResourceLibrary


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def test_scale_start_location_and_tile_lights(tmp_path):
    mod_path = tmp_path / 'stage2.mod'
    create_new_module_file(mod_path, name='Stage2')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    are_e, git_e, _ = add_area_to_module(lib, 'area_a', name='Area A', width=2, height=2)

    are_doc = lib.workspace.open_document(are_e, lib.read_bytes(are_e))
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))
    ifo_e = lib.find_entry('module', 'IFO')
    ifo_doc = lib.workspace.open_document(ifo_e, lib.read_bytes(ifo_e))

    # Add a door struct to GIT
    door = GFFStruct(8)
    door.add('Tag', 'DOOR_1', 'CExoString')
    door.add('X', 5.0, 'FLOAT')
    door.add('Y', 5.0, 'FLOAT')
    door.add('Z', 0.0, 'FLOAT')
    door.add('Bearing', 0.0, 'FLOAT')
    git_doc.model.getRoot()['Door List'].append(door)

    # Scale command + undo
    scale_cmd = ScaleAreaObjectCommand(git_doc.model, 'Door List', 0, 1.5)
    lib.workspace.execute_command(git_e.key, scale_cmd)
    assert git_doc.model.getRoot()['Door List'][0]['Scale'] == pytest.approx(1.5)
    lib.workspace.undo(git_e.key)
    assert 'Scale' not in git_doc.model.getRoot()['Door List'][0].entries

    # Starting location command + undo
    start_cmd = SetStartingLocationCommand(ifo_doc.model, 'area_a', 12.0, 14.0, 1.0)
    lib.workspace.execute_command(ifo_e.key, start_cmd)
    assert ifo_doc.model.getRoot()['Mod_Entry_Area'] == 'area_a'
    assert ifo_doc.model.getRoot()['Mod_Entry_X'] == pytest.approx(12.0)
    lib.workspace.undo(ifo_e.key)
    assert ifo_doc.model.getRoot()['Mod_Entry_Area'] == ''

    # Tile lights command + undo
    light_cmd = EditAreaTileCommand(are_doc.model, 0, main_light1=5, src_light1=3)
    lib.workspace.execute_command(are_e.key, light_cmd)
    assert are_doc.model.getRoot()['Tile_List'][0]['Tile_MainLight1'] == 5
    assert are_doc.model.getRoot()['Tile_List'][0]['Tile_SrcLight1'] == 3
    lib.workspace.undo(are_e.key)
    assert are_doc.model.getRoot()['Tile_List'][0]['Tile_MainLight1'] == 0
    lib.close()


def test_instance_and_area_properties_dialogs(wx_app, tmp_path):
    mod_path = tmp_path / 'dialogs.mod'
    create_new_module_file(mod_path, name='Dialogs')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    are_e, git_e, _ = add_area_to_module(lib, 'area_b', name='Area B', width=2, height=2)
    are_doc = lib.workspace.open_document(are_e, lib.read_bytes(are_e))
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))

    door = GFFStruct(8)
    door.add('Tag', 'OLD_DOOR', 'CExoString')
    door.add('XPosition', 1.0, 'FLOAT')
    door.add('YPosition', 2.0, 'FLOAT')
    door.add('ZPosition', 0.0, 'FLOAT')
    door.add('Bearing', 0.0, 'FLOAT')
    git_doc.model.getRoot()['Door List'].append(door)

    frame = wx.Frame(None)
    try:
        idlg = InstancePropertiesDialog(
            frame, git_doc.model, 'Door List', 0,
            workspace=lib.workspace, git_key=git_e.key,
        )
        idlg.tag_ctrl.SetValue('NEW_DOOR')
        idlg.linked_to_ctrl.SetValue('WP_EXIT')
        idlg.linked_flags_ctrl.SetSelection(2)
        idlg.apply_changes()
        idlg.Destroy()

        assert door['Tag'] == 'NEW_DOOR'
        assert door['LinkedTo'] == 'WP_EXIT'
        assert door['LinkedToFlags'] == 2

        adlg = AreaPropertiesDialog(
            frame, are_doc.model, git_doc.model,
            workspace=lib.workspace, are_key=are_e.key, git_key=git_e.key,
        )
        adlg.tag_ctrl.SetValue('AREA_B_TAG')
        adlg.weather_ctrls['ChanceRain'].SetValue(45)
        adlg.audio_ctrls['MusicDay'].SetValue('12')
        adlg.apply_changes()
        adlg.Destroy()

        assert are_doc.model.getRoot()['Tag'] == 'AREA_B_TAG'
        assert are_doc.model.getRoot()['ChanceRain'] == 45
        assert git_doc.model.getRoot()['AreaProperties']['MusicDay'] == 12
    finally:
        frame.Destroy()
    lib.close()


def test_conversation_editor_paste_link_reorder_and_quest(wx_app, tmp_path):
    mod_path = tmp_path / 'dlg.mod'
    create_new_module_file(mod_path, name='DLG')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    dlg_bytes = create_template_resource('hello_dlg', 'DLG')
    dlg_e = lib.add_module_resource('hello_dlg', 'DLG', dlg_bytes)
    dlg_doc = lib.workspace.open_document(dlg_e, lib.read_bytes(dlg_e))

    frame = wx.Frame(None)
    try:
        model = build_conversation_model(dlg_doc.model, name='hello_dlg')
        panel = ConversationEditorPanel(
            frame, model, gff=dlg_doc.model, entry=dlg_e,
            workspace=lib.workspace, resources=lib,
        )
        # Add two NPC roots
        panel.add_child_node(None, initial_text='First Greeting')
        panel.add_child_node(None, initial_text='Second Greeting')
        assert len(panel.model.roots) == 2
        assert panel.model.roots[0].text == 'First Greeting'

        # Move second root up -> becomes first
        assert panel.move_node(panel.model.roots[1], -1) is True
        assert panel.model.roots[0].text == 'Second Greeting'

        # Edit quest, sound, animation on first root
        panel.apply_node_edits(
            panel.model.roots[0],
            sound='vo_hello', animation=28, quest='q_main', quest_entry=10,
        )
        assert panel.model.roots[0].sound == 'vo_hello'
        assert panel.model.roots[0].animation == 28
        assert panel.model.roots[0].quest == 'q_main'
        assert panel.model.roots[0].quest_entry == 10

        # Add a PC reply under root 0, then copy root 1 (NPC) and paste as link under PC reply
        panel.add_child_node(panel.model.roots[0], initial_text='PC Reply')
        pc_node = panel.model.roots[0].children[0]
        assert panel.copy_node(panel.model.roots[1]) is True
        assert panel.paste_as_link(pc_node) is True
        pc_node_updated = panel.model.roots[0].children[0]
        assert len(pc_node_updated.children) == 1
        assert pc_node_updated.children[0].role == 'LINK'
    finally:
        frame.Destroy()
    lib.close()


def test_instance_properties_script_arrow_open_and_create(wx_app, tmp_path, monkeypatch):
    from neveredit.modernui import instance_props_dialog as ipd

    mod_path = tmp_path / 'scripts_test.mod'
    create_new_module_file(mod_path, name='ScriptsTest')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    add_area_to_module(lib, resref='area_sc', name='Area SC', tileset='ttr01')
    git_e = lib.find_entry('area_sc', 'GIT')
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))
    lib.add_module_resource('existing_sc', 'NSS', b'void main() {}\n')

    door = GFFStruct(8)
    door.add('Tag', 'SC_DOOR', 'CExoString')
    door.add('XPosition', 1.0, 'FLOAT')
    door.add('YPosition', 2.0, 'FLOAT')
    door.add('ZPosition', 0.0, 'FLOAT')
    door.add('Bearing', 0.0, 'FLOAT')
    door.add('OnOpen', 'existing_sc', 'ResRef')
    git_doc.model.getRoot()['Door List'].append(door)

    opened = []
    frame = wx.Frame(None)
    frame.library = lib
    frame._open_resource_entry = lambda entry, new_tab=False, force_reload=False: opened.append((entry.resref, entry.ext, new_tab))

    try:
        idlg = InstancePropertiesDialog(
            frame, git_doc.model, 'Door List', 0,
            workspace=lib.workspace, git_key=git_e.key,
        )
        assert 'OnOpen' in idlg._script_btns

        # 1. Existing script opens in a new tab without prompting
        prompts = []
        monkeypatch.setattr(ipd.wx, 'MessageBox', lambda msg, *a, **kw: (prompts.append(msg), wx.OK)[1])
        idlg.view._on_open_or_create_script(idlg._script_ctrls['OnOpen'])
        assert prompts == []
        assert opened == [('existing_sc', 'NSS', True)]

        # 2. Missing script + Cancel -> does not create or open
        idlg._script_ctrls['OnOpen'].SetValue('missing_cancel')
        monkeypatch.setattr(ipd.wx, 'MessageBox', lambda msg, *a, **kw: (prompts.append(msg), wx.CANCEL)[1])
        idlg.view._on_open_or_create_script(idlg._script_ctrls['OnOpen'])
        assert prompts == ['Script not found. Create?']
        assert lib.find_entry('missing_cancel', 'NSS') is None
        assert len(opened) == 1

        # 3. Missing script + OK -> creates script and opens in a new tab
        idlg._script_ctrls['OnOpen'].SetValue('new_door_sc')
        monkeypatch.setattr(ipd.wx, 'MessageBox', lambda msg, *a, **kw: (prompts.append(msg), wx.OK)[1])
        idlg.view._on_open_or_create_script(idlg._script_ctrls['OnOpen'])
        assert prompts == ['Script not found. Create?', 'Script not found. Create?']
        assert lib.find_entry('new_door_sc', 'NSS') is not None
        assert opened[-1] == ('new_door_sc', 'NSS', True)

        idlg.Destroy()
    finally:
        frame.Destroy()
    lib.close()
