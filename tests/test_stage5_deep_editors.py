"""Tests for Stage 5: TwoDAResolver and deep UTC/UTI/UTE/UTS/UTD editors."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import create_new_module_file, create_template_resource
from neveredit.modernui.blueprint_editor import BlueprintEditorPanel
from neveredit.modernui.creature_editor import CreatureEditorPanel
from neveredit.modernui.item_editor import ItemEditorPanel, estimate_item_cost
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.twoda_resolver import TwoDAResolver


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def test_twoda_resolver_and_item_cost(tmp_path):
    mod_path = tmp_path / 'twoda.mod'
    create_new_module_file(mod_path, name='2DA')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource(
        'classes', '2DA',
        b'2DA V2.0\r\n\r\n    Label      Name\r\n0   Barbarian  ****\r\n1   Bard       ****\r\n',
    )
    resolver = TwoDAResolver(lib)
    opts = resolver.options('classes')
    assert opts == [(0, '0: Barbarian'), (1, '1: Bard')]
    assert resolver.label_for('classes', 1) == '1: Bard'
    assert resolver.cell('classes', 0, 'Label') == 'Barbarian'
    assert estimate_item_cost(100, [(6, 0, 2, 1, 255, 0, 100)], add_cost=50) == 650
    lib.close()


def test_stage5_deep_creature_encounter_sound_door(wx_app, tmp_path):
    mod_path = tmp_path / 'deep.mod'
    create_new_module_file(mod_path, name='Deep')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    utc_e = lib.add_module_resource('hero_01', 'UTC', create_template_resource('hero_01', 'UTC'))
    utc_doc = lib.workspace.open_document(utc_e, lib.read_bytes(utc_e))

    ute_e = lib.add_module_resource('enc_01', 'UTE', create_template_resource('enc_01', 'UTE'))
    ute_doc = lib.workspace.open_document(ute_e, lib.read_bytes(ute_e))

    uts_e = lib.add_module_resource('snd_01', 'UTS', create_template_resource('snd_01', 'UTS'))
    uts_doc = lib.workspace.open_document(uts_e, lib.read_bytes(uts_e))

    utd_e = lib.add_module_resource('door_01', 'UTD', create_template_resource('door_01', 'UTD'))
    utd_doc = lib.workspace.open_document(utd_e, lib.read_bytes(utd_e))

    frame = wx.Frame(None)
    try:
        cpanel = CreatureEditorPanel(frame, utc_doc.model, entry=utc_e, workspace=lib.workspace, resources=lib)
        cpanel.add_class(4, level=5)
        cpanel.add_feat(28)
        cpanel.equip_ctrls[16].SetValue('nw_wswls001')
        cpanel.apply_changes()
        assert len(utc_doc.model.getRoot()['ClassList']) == 1
        assert utc_doc.model.getRoot()['ClassList'][0]['ClassLevel'] == 5
        assert utc_doc.model.getRoot()['FeatList'][0]['Feat'] == 28
        assert utc_doc.model.getRoot()['Equip_ItemList'][0]['EquippedRes'] == 'nw_wswls001'

        epanel = BlueprintEditorPanel(frame, ute_doc.model, entry=ute_e, workspace=lib.workspace, resources=lib)
        epanel.add_encounter_creature('nw_goblin', cr=0.5, unique=True)
        epanel.apply_changes()
        assert ute_doc.model.getRoot()['CreatureList'][0]['ResRef'] == 'nw_goblin'

        spanel = BlueprintEditorPanel(frame, uts_doc.model, entry=uts_e, workspace=lib.workspace, resources=lib)
        spanel._sound_resrefs.append('as_na_wind1')
        spanel.flag_cbs['Looping'].SetValue(True)
        spanel.apply_changes()
        assert uts_doc.model.getRoot()['Sounds'][0]['Sound'] == 'as_na_wind1'
        assert uts_doc.model.getRoot()['Looping'] == 1

        dpanel = BlueprintEditorPanel(frame, utd_doc.model, entry=utd_e, workspace=lib.workspace, resources=lib)
        dpanel.lock_trap_cbs['Locked'].SetValue(True)
        dpanel.key_name_ctrl.SetValue('KEY_CRYPT')
        dpanel.lock_trap_cbs['TrapFlag'].SetValue(True)
        dpanel.apply_changes()
        assert utd_doc.model.getRoot()['Locked'] == 1
        assert utd_doc.model.getRoot()['KeyName'] == 'KEY_CRYPT'
        assert utd_doc.model.getRoot()['TrapFlag'] == 1
    finally:
        frame.Destroy()
    lib.close()
