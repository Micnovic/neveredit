"""Tests for Phase 4B: deep entity editors (UTC, UTI, UTE, FAC, JRL)."""

import pytest
wx = pytest.importorskip('wx')

from neveredit.edit.workspace import EditWorkspace
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.blueprint_editor import BlueprintEditorPanel, estimate_encounter_cr
from neveredit.modernui.creature_editor import CreatureEditorPanel
from neveredit.modernui.faction_editor import FactionEditorPanel
from neveredit.modernui.item_editor import ItemEditorPanel
from neveredit.modernui.journal_editor import JournalEditorPanel


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    yield app


def _make_gff(file_type):
    import io
    from neveredit.edit.module_factory import create_template_resource
    ext = file_type.strip().upper()
    raw = create_template_resource('test_res', ext)
    gff = GFFFile()
    gff.fromFile(io.BytesIO(raw))
    return gff, raw


def _setup_workspace(raw, gff, resref, ext):
    ws = EditWorkspace()
    from types import SimpleNamespace
    entry = SimpleNamespace(key=(resref, ext), resref=resref, ext=ext, source='module', name='{}.{}'.format(resref, ext.lower()))
    doc = ws.open_document(entry, raw)
    doc.model = gff
    return ws, entry


def test_creature_editor_body_parts_and_auto_level(wx_app):
    gff, raw = _make_gff('UTC ')
    root = gff.getRoot()
    cls = GFFStruct(2)
    cls.add('Class', 4, 'INT')
    cls.add('ClassLevel', 1, 'SHORT')
    root.entries['ClassList'] = ([cls], 'List')

    ws, entry = _setup_workspace(raw, gff, 'guard_1', 'UTC')
    frame = wx.Frame(None)
    try:
        panel = CreatureEditorPanel(frame, gff, entry=entry, workspace=ws)
        assert 'BodyPart_Torso' in panel.body_part_ctrls
        assert 'Wings_New' in panel.body_part_ctrls
        panel.body_part_ctrls['BodyPart_Torso'].SetValue(7)
        panel.body_part_ctrls['Wings_New'].SetValue(2)
        panel.auto_level_to(5)
        assert sum(lvl for _, lvl in panel._classes) == 5
        panel.apply_changes()
        assert int(gff.getRoot().entries['BodyPart_Torso'][0]) == 7
        assert int(gff.getRoot().entries['Wings_New'][0]) == 2
    finally:
        frame.Destroy()


def test_item_editor_full_7_field_property_add_and_update(wx_app):
    gff, raw = _make_gff('UTI ')
    ws, entry = _setup_workspace(raw, gff, 'flame_sword', 'UTI')
    frame = wx.Frame(None)
    try:
        panel = ItemEditorPanel(frame, gff, entry=entry, workspace=ws)
        panel.add_item_property(6, subtype=1, cost_table=2, cost_value=3, param1=4, param1_val=5, chance=80)
        assert panel._props[0] == (6, 1, 2, 3, 4, 5, 80)
        assert panel.update_item_property(0, 6, subtype=2, cost_table=2, cost_value=5, param1=255, param1_val=0, chance=100)
        assert panel._props[0] == (6, 2, 2, 5, 255, 0, 100)
        panel.apply_changes()
        saved = gff.getRoot().entries['PropertiesList'][0][0]
        assert int(saved.entries['Subtype'][0]) == 2
        assert int(saved.entries['ChanceAppear'][0]) == 100
    finally:
        frame.Destroy()


def test_encounter_cr_estimation_and_respawn(wx_app):
    assert estimate_encounter_cr([]) == 0.0
    assert estimate_encounter_cr([('goblin', 1.0, False), ('orc', 2.0, False)]) == 2.5

    gff, raw = _make_gff('UTE ')
    ws, entry = _setup_workspace(raw, gff, 'enc_ambush', 'UTE')
    frame = wx.Frame(None)
    try:
        panel = BlueprintEditorPanel(frame, gff, entry=entry, workspace=ws)
        panel.add_encounter_creature('nw_goblin', 1.0, False)
        panel.enc_reset_cb.SetValue(True)
        panel.enc_reset_time.SetValue(120)
        panel.apply_changes()
        assert int(gff.getRoot().entries['Reset'][0]) == 1
        assert int(gff.getRoot().entries['ResetTime'][0]) == 120
    finally:
        frame.Destroy()


def test_faction_editor_custom_remove_remap_and_properties(wx_app):
    gff, raw = _make_gff('FAC ')
    root = gff.getRoot()
    factions = []
    for name in ('PC', 'Hostile', 'Commoner', 'Merchant', 'Defender', 'Bandits', 'Cult'):
        f = GFFStruct(0)
        f.add('FactionName', name, 'CExoString')
        f.add('FactionGlobal', 1, 'WORD')
        f.add('FactionParentID', 0xFFFFFFFF, 'DWORD')
        factions.append(f)
    root.entries['FactionList'] = (factions, 'List')
    root.entries['RepList'] = ([], 'List')

    ws, entry = _setup_workspace(raw, gff, 'repute', 'FAC')
    frame = wx.Frame(None)
    try:
        panel = FactionEditorPanel(frame, gff, entry=entry, workspace=ws)
        assert not panel.remove_faction(1)  # protected built-in
        assert panel.set_faction_properties(6, global_effect=0, parent_id=1)
        assert int(panel._factions()[6].entries['FactionGlobal'][0]) == 0
        assert int(panel._factions()[6].entries['FactionParentID'][0]) == 1
        assert panel.remove_faction(5)  # removes Bandits; Cult shifts to index 5
        assert len(panel._factions()) == 6
        assert str(panel._factions()[5].entries['FactionName'][0]) == 'Cult'
    finally:
        frame.Destroy()


def test_journal_editor_locstring_and_reordering(wx_app):
    gff, raw = _make_gff('JRL ')
    gff.getRoot().entries['Categories'] = ([], 'List')
    ws, entry = _setup_workspace(raw, gff, 'module', 'JRL')
    frame = wx.Frame(None)
    try:
        panel = JournalEditorPanel(frame, gff, entry=entry, workspace=ws)
        panel.add_category('Quest A', 'q_a')
        panel.add_category('Quest B', 'q_b')
        assert panel.move_category(0, 1)
        cats = panel._categories()
        assert str(cats[0].entries['Tag'][0]) == 'q_b'
        assert str(cats[1].entries['Tag'][0]) == 'q_a'

        panel.add_entry(0, entry_id=10, text='First')
        panel.add_entry(0, entry_id=20, text='Second', end=True)
        assert panel.move_entry(0, 1, -1)
        entries = panel._categories()[0].entries['EntryList'][0]
        assert int(entries[0].entries['ID'][0]) == 20
        assert int(entries[1].entries['ID'][0]) == 10

        root_item = panel.tree.GetRootItem()
        cat_item, _cookie = panel.tree.GetFirstChild(root_item)
        assert cat_item.IsOk()
        panel.tree.SelectItem(cat_item)
        wx.YieldIfNeeded()
        assert panel.name_ctrl.GetValue() == 'Quest B'
        assert panel.tag_ctrl.GetValue() == 'q_b'

        entry_item, _cookie2 = panel.tree.GetFirstChild(cat_item)
        assert entry_item.IsOk()
        panel.tree.SelectItem(entry_item)
        wx.YieldIfNeeded()
        assert panel.num_ctrl.GetValue() == 20
        assert panel.end_cb.GetValue() is True
        assert panel.text_ctrl.GetValue() == 'Second'
    finally:
        frame.Destroy()


def test_model_preview_collects_super_model_animations(wx_app):
    from types import SimpleNamespace
    from neveredit.modernui.area_scene_model import SceneModelInstance
    from neveredit.modernui.model_preview import ModelPreview3D

    fake_models = {
        'pmh0': SimpleNamespace(name='pmh0', super_model='a_ba', animations=[]),
        'a_ba': SimpleNamespace(
            name='a_ba',
            super_model='NULL',
            animations=[
                SimpleNamespace(name='pause1'),
                SimpleNamespace(name='walk'),
                SimpleNamespace(name='tlknorm'),
            ],
        ),
    }

    frame = wx.Frame(None, size=(260, 260))
    try:
        preview = ModelPreview3D(frame, resources=None)
        preview.models = SimpleNamespace(get=lambda name: fake_models.get(str(name).casefold()))
        preview.set_model_instances([
            SceneModelInstance(
                resref='pmh0_chest001', x=0.0, y=0.0, z=0.0, bearing=0.0,
                base_resref='pmh0', attach_node='torso_g',
            ),
        ])
        if preview.anim_choice is not None:
            assert preview.anim_choice.GetCount() == 4  # (Bind Pose) + 3 super_model animations
            assert preview.anim_choice.GetStrings() == ['(Bind Pose)', 'pause1', 'tlknorm', 'walk']
        else:
            assert preview._collect_animation_names('pmh0') == ['pause1', 'tlknorm', 'walk']
    finally:
        frame.Destroy()


def test_creature_create_clothing_item_and_equip_chest(wx_app, tmp_path):
    from neveredit.edit.module_factory import create_new_module_file, create_template_resource
    from neveredit.modernui.resource_model import ResourceLibrary

    mod_path = tmp_path / 'cloth_test.mod'
    create_new_module_file(mod_path, name='ClothTest')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    raw = create_template_resource('hero', 'UTC')
    utc_entry = lib.add_module_resource('hero', 'UTC', raw)
    utc_doc = lib.workspace.open_document(utc_entry, lib.read_bytes(utc_entry))

    frame = wx.Frame(None)
    try:
        panel = CreatureEditorPanel(
            frame, utc_doc.model, entry=utc_entry, workspace=lib.workspace, resources=lib,
        )
        panel.body_part_ctrls['BodyPart_Torso'].SetValue(7)
        panel.armor_plt_picker._ctrls['Cloth1Color'].SetValue(18)
        panel.armor_plt_picker._ctrls['Metal1Color'].SetValue(5)
        panel.equip_ctrls[2].SetValue('old_armor')

        created = panel.create_clothing_item()
        assert created is not None
        assert created.resref == 'hero_body_part'
        assert created.ext.upper() == 'UTI'
        assert panel.equip_ctrls[2].GetValue() == 'hero_body_part'

        uti_gff = lib.parse_entry(created)
        uroot = uti_gff.getRoot()
        assert int(uroot['BaseItem']) == 16
        assert int(uroot['ArmorPart_Torso']) == 7
        assert int(uroot['Cloth1Color']) == 18
        assert int(uroot['Metal1Color']) == 5

        # Chest slot in UTC Equip_ItemList replaced old_armor with hero_body_part
        eq_list = utc_doc.model.getRoot()['Equip_ItemList']
        chest = [s for s in eq_list if int(s.getType()) == 2]
        assert len(chest) == 1
        assert str(chest[0]['EquippedRes']) == 'hero_body_part'
    finally:
        frame.Destroy()
    lib.close()
