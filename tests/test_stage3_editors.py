"""Tests for Stage 3 domain editors (JRL, FAC, UTI, UTC, blueprints) and blueprint sync."""

import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import (
    add_area_to_module,
    create_new_module_file,
    create_template_resource,
    update_blueprint_instances,
)
from neveredit.file.GFFFile import GFFStruct
from neveredit.modernui.blueprint_editor import BlueprintEditorPanel
from neveredit.modernui.creature_editor import CreatureEditorPanel
from neveredit.modernui.faction_editor import FactionEditorPanel
from neveredit.modernui.item_editor import ItemEditorPanel
from neveredit.modernui.journal_editor import JournalEditorPanel
from neveredit.modernui.resource_model import ResourceLibrary


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def test_journal_and_faction_editors(wx_app, tmp_path):
    mod_path = tmp_path / 'jrl_fac.mod'
    create_new_module_file(mod_path, name='JRL FAC')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    jrl_e = lib.add_module_resource('module', 'JRL', create_template_resource('module', 'JRL'))
    jrl_doc = lib.workspace.open_document(jrl_e, lib.read_bytes(jrl_e))

    fac_e = lib.add_module_resource('repute', 'FAC', create_template_resource('repute', 'FAC'))
    fac_doc = lib.workspace.open_document(fac_e, lib.read_bytes(fac_e))

    frame = wx.Frame(None)
    try:
        jpanel = JournalEditorPanel(frame, jrl_doc.model, entry=jrl_e, workspace=lib.workspace)
        jpanel.add_category(name='Main Quest', tag='q_main')
        jpanel.add_entry(0, entry_id=10, text='Find the key', end=False)
        cats = jrl_doc.model.getRoot()['Categories']
        assert len(cats) == 1
        assert cats[0]['Tag'] == 'q_main'
        assert len(cats[0]['EntryList']) == 1

        fpanel = FactionEditorPanel(frame, fac_doc.model, entry=fac_e, workspace=lib.workspace)
        fpanel.add_faction('PC')
        fpanel.add_faction('Hostile')
        fpanel.set_reputation(0, 1, 0)
        assert len(fac_doc.model.getRoot()['FactionList']) == 2
        assert any(
            r['FactionID1'] == 0 and r['FactionID2'] == 1 and r['FactionRep'] == 0
            for r in fac_doc.model.getRoot()['RepList']
        )
    finally:
        frame.Destroy()
    lib.close()


def test_item_creature_blueprint_editors_and_sync(wx_app, tmp_path):
    mod_path = tmp_path / 'entities.mod'
    create_new_module_file(mod_path, name='Entities')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    uti_e = lib.add_module_resource('magic_sword', 'UTI', create_template_resource('magic_sword', 'UTI'))
    uti_doc = lib.workspace.open_document(uti_e, lib.read_bytes(uti_e))

    utc_e = lib.add_module_resource('goblin_01', 'UTC', create_template_resource('goblin_01', 'UTC'))
    utc_doc = lib.workspace.open_document(utc_e, lib.read_bytes(utc_e))

    utp_e = lib.add_module_resource('chest_01', 'UTP', create_template_resource('chest_01', 'UTP'))
    utp_doc = lib.workspace.open_document(utp_e, lib.read_bytes(utp_e))

    # Add an area with a placed instance of chest_01
    _are_e, git_e, _ = add_area_to_module(lib, 'room_01', name='Room', width=2, height=2)
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))
    inst = GFFStruct(9)
    inst.add('TemplateResRef', 'chest_01', 'ResRef')
    inst.add('Tag', 'OLD_CHEST', 'CExoString')
    inst.add('X', 3.5, 'FLOAT')
    inst.add('Y', 4.5, 'FLOAT')
    inst.add('Z', 0.0, 'FLOAT')
    git_doc.model.getRoot()['Placeable List'].append(inst)

    frame = wx.Frame(None)
    try:
        ipanel = ItemEditorPanel(frame, uti_doc.model, entry=uti_e, workspace=lib.workspace, resources=lib)
        ipanel.tag_ctrl.SetValue('SWORD_PLUS1')
        ipanel.add_item_property(6, subtype=0, cost_table=2, cost_value=1)
        ipanel.apply_changes()
        assert uti_doc.model.getRoot()['Tag'] == 'SWORD_PLUS1'
        assert len(uti_doc.model.getRoot()['PropertiesList']) == 1

        cpanel = CreatureEditorPanel(frame, utc_doc.model, entry=utc_e, workspace=lib.workspace, resources=lib)
        cpanel.tag_ctrl.SetValue('GOBLIN_BOSS')
        cpanel.stat_ctrls['Str'].SetValue(18)
        cpanel.apply_changes()
        assert utc_doc.model.getRoot()['Tag'] == 'GOBLIN_BOSS'
        assert utc_doc.model.getRoot()['Str'] == 18

        bpanel = BlueprintEditorPanel(frame, utp_doc.model, entry=utp_e, workspace=lib.workspace, resources=lib)
        bpanel.tag_ctrl.SetValue('NEW_CHEST_TAG')
        bpanel.apply_changes()
        assert utp_doc.model.getRoot()['Tag'] == 'NEW_CHEST_TAG'

        updated = update_blueprint_instances(lib, utp_e)
        assert updated == 1
        assert inst['Tag'] == 'NEW_CHEST_TAG'
        # Transform preserved
        assert inst['X'] == pytest.approx(3.5)
        assert inst['Y'] == pytest.approx(4.5)
    finally:
        frame.Destroy()
    lib.close()
