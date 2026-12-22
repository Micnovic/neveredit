"""Tests for Faction dropdown in Inspector -> Properties and locked repute.fac creation."""

import pytest
import wx

from neveredit.edit.module_factory import (
    create_new_module_file,
    create_template_resource,
    default_resref_for_type,
)
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.blueprint_editor import collect_faction_choices
from neveredit.modernui.faction_editor import FactionEditorPanel
from neveredit.modernui.instance_props_dialog import InstancePropertiesView
from neveredit.modernui.resource_model import ResourceLibrary


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get()
    if app is None:
        app = wx.App(False)
    yield app


def test_default_resref_for_fac_is_repute():
    assert default_resref_for_type('FAC') == 'repute'
    assert default_resref_for_type('fac') == 'repute'


def test_collect_faction_choices_includes_defaults_and_live_workspace(wx_app, tmp_path):
    mod_path = tmp_path / 'fac_test.mod'
    create_new_module_file(mod_path, name='FacTest')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    # Without repute.fac, standard 4 factions are returned.
    assert collect_faction_choices(lib, workspace=lib.workspace) == [
        '0: Hostile',
        '1: Commoner',
        '2: Merchant',
        '3: Defender',
    ]

    # Add repute.fac and add a custom faction via FactionEditorPanel.
    fac_bytes = create_template_resource('repute', 'FAC')
    fac_entry = lib.add_module_resource('repute', 'FAC', fac_bytes)
    fac_doc = lib.workspace.open_document(fac_entry, lib.read_bytes(fac_entry))

    frame = wx.Frame(None)
    try:
        editor = FactionEditorPanel(frame, fac_doc.model, entry=fac_entry, workspace=lib.workspace)
        editor.add_faction('Thieves Guild')
        choices = collect_faction_choices(lib, workspace=lib.workspace)
        assert '0: Hostile' in choices
        assert '1: Commoner' in choices
        assert '2: Merchant' in choices
        assert '3: Defender' in choices
        assert any('Thieves Guild' in c for c in choices)
    finally:
        frame.Destroy()


def test_inspector_properties_faction_dropdown_and_live_refresh(wx_app, tmp_path):
    mod_path = tmp_path / 'inspector_fac.mod'
    create_new_module_file(mod_path, name='InspectorFac')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    fac_bytes = create_template_resource('repute', 'FAC')
    fac_entry = lib.add_module_resource('repute', 'FAC', fac_bytes)
    fac_doc = lib.workspace.open_document(fac_entry, lib.read_bytes(fac_entry))

    git_gff = GFFFile()
    root = GFFStruct()
    creature = GFFStruct(4)
    creature.add('Tag', 'GUARD_1', 'CExoString')
    creature.add('XPosition', 1.0, 'FLOAT')
    creature.add('YPosition', 2.0, 'FLOAT')
    creature.add('ZPosition', 0.0, 'FLOAT')
    creature.add('XOrientation', 1.0, 'FLOAT')
    creature.add('YOrientation', 0.0, 'FLOAT')
    creature.add('FactionID', 3, 'WORD')
    root.add('Creature List', [creature], 'List')
    git_gff.rootStructure = root

    frame = wx.Frame(None)
    try:
        view = InstancePropertiesView(
            frame,
            git_gff,
            'Creature List',
            0,
            workspace=lib.workspace,
            resources=lib,
        )
        assert 'FactionID' in view._extra_factions
        ch, gff_type = view._extra_factions['FactionID']
        assert isinstance(ch, wx.Choice)
        assert gff_type == 'WORD'
        assert ch.GetStringSelection() == '3: Defender'

        # Add a new faction in FactionEditorPanel -> Inspector dropdown refreshes live.
        editor = FactionEditorPanel(frame, fac_doc.model, entry=fac_entry, workspace=lib.workspace)
        editor.add_faction('Town Watch')
        items = list(ch.GetItems())
        assert any('Town Watch' in item for item in items)
        assert ch.GetStringSelection() == '3: Defender'

        # Select the new faction and apply changes.
        watch_idx = next(i for i, item in enumerate(items) if 'Town Watch' in item)
        ch.SetSelection(watch_idx)
        view.apply_changes()
        expected_id = int(items[watch_idx].split(':', 1)[0].strip())
        assert creature.entries['FactionID'][0] == expected_id
    finally:
        frame.Destroy()


def test_creature_blueprint_basic_faction_dropdown(wx_app, tmp_path):
    from neveredit.modernui.creature_editor import CreatureEditorPanel

    mod_path = tmp_path / 'creature_fac.mod'
    create_new_module_file(mod_path, name='CreatureFac')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    fac_bytes = create_template_resource('repute', 'FAC')
    fac_entry = lib.add_module_resource('repute', 'FAC', fac_bytes)
    fac_doc = lib.workspace.open_document(fac_entry, lib.read_bytes(fac_entry))

    utc_bytes = create_template_resource('guard_bp', 'UTC')
    utc_entry = lib.add_module_resource('guard_bp', 'UTC', utc_bytes)
    utc_doc = lib.workspace.open_document(utc_entry, lib.read_bytes(utc_entry))
    utc_doc.model.getRoot().entries['FactionID'] = (3, 'WORD')

    frame = wx.Frame(None)
    try:
        fac_editor = FactionEditorPanel(frame, fac_doc.model, entry=fac_entry, workspace=lib.workspace)
        fac_editor.add_faction('Town Watch')

        editor = CreatureEditorPanel(
            frame, utc_doc.model, entry=utc_entry, workspace=lib.workspace, resources=lib,
        )
        assert isinstance(editor.faction_ctrl, wx.ComboBox)
        items = list(editor.faction_ctrl.GetItems())
        assert '0: Hostile' in items
        assert '3: Defender' in items
        assert any('Town Watch' in item for item in items)
        assert editor.faction_ctrl.GetValue() == '3: Defender'

        watch_item = next(item for item in items if 'Town Watch' in item)
        editor.faction_ctrl.SetValue(watch_item)
        editor.apply_changes()
        expected_id = int(watch_item.split(':', 1)[0].strip())
        assert utc_doc.model.getRoot().entries['FactionID'][0] == expected_id
    finally:
        frame.Destroy()
