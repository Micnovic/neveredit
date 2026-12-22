"""Tests for Aurora Toolset Phase 1 features (previews, editors, DLG, ITP, refs, HAK reload)."""

import io
import os
import tempfile
import wx
import pytest

from neveredit.edit import EditWorkspace
from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.modernui.blueprint_editor import BlueprintEditorPanel
from neveredit.modernui.conversation_editor import (
    ConversationEditorPanel,
    DialogSimulatorDialog,
)
from neveredit.modernui.conversation_model import build_conversation_model
from neveredit.modernui.creature_editor import CreatureEditorPanel
from neveredit.modernui.entity_widgets import LocStringCtrl
from neveredit.modernui.extra_viewers import MDLViewerPanel
from neveredit.modernui.item_editor import ItemEditorPanel
from neveredit.modernui.itp_editor import (
    ITPPaletteEditorPanel,
    build_itp_structs,
    parse_itp_tree,
)
from neveredit.modernui.merchant_editor import MerchantEditorPanel
from neveredit.modernui.module_maintenance_dialogs import (
    FindReferencesDialog,
    OrphanResourcesDialog,
)
from neveredit.modernui.preview_widgets import (
    BitmapPreviewBox,
    CREATURE_PLT_FIELDS,
    PLTColorPickerPanel,
    list_available_portraits,
    resolve_creature_model_resref,
    resolve_door_model_resref,
    resolve_item_model_resref,
    resolve_placeable_model_resref,
    sample_plt_palette_rgb,
)
from neveredit.modernui.resource_kinds import kind_for_extension
from neveredit.modernui.resource_model import ResourceEntry, ResourceLibrary
from neveredit.modernui.twoda_resolver import TwoDAResolver
from neveredit.modernui.viewer_registry import ViewerRegistry


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    yield app


def _make_gff(ext='UTC ', fields=None):
    gff = GFFFile()
    gff.type = ext.ljust(4)[:4]
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    for name, val, gtype in (fields or ()):
        root.add(name, val, gtype)
    gff.rootStructure = root
    return gff


def _gff_bytes(gff):
    buf = io.BytesIO()
    gff.toFile(buf)
    return buf.getvalue()


def _make_entry(resref, ext):
    return ResourceEntry(
        key=(resref, 0),
        name='{}.{}'.format(resref, ext),
        resref=resref,
        ext=ext,
        kind=kind_for_extension(ext),
        type_id=0,
        size=0,
        source='module',
        reader=lambda: b'',
    )


def _open_in_workspace(gff, resref, ext):
    ws = EditWorkspace()
    entry = _make_entry(resref, ext)
    ws.open_document(entry, _gff_bytes(gff))
    return ws, entry, ws.get_document(entry.key).model


class _FakeResources:
    def __init__(self, tables=None, entries=None):
        self._tables = dict(tables or {})
        self.entries = list(entries or [])
        self.strrefs = None

    def get_parsed_resource(self, resref, ext):
        if str(ext).upper() == '2DA':
            return self._tables.get(str(resref).lower())
        return None

    def find_entry(self, resref, ext, source=None):
        rr = str(resref).lower()
        ex = str(ext).upper()
        for e in self.entries:
            if e.resref.lower() == rr and e.ext.upper() == ex:
                if source is None or e.source == source:
                    return e
        return None

    def list_entries(self, extension=None, source=None):
        out = []
        for e in self.entries:
            if extension and e.ext.upper() != str(extension).upper():
                continue
            if source and e.source != source:
                continue
            out.append(e)
        return out


def _make_twoda(columns, rows):
    t = TwoDAFile()
    t.columnLabels = list(columns)
    t.rows = [list(r) for r in rows]
    return t


def test_preview_resolvers_and_portraits():
    tables = {
        'appearance': _make_twoda(['LABEL', 'RACE', 'MODELTYPE'], [['Human', 'pmh0', 'P'], ['Goblin', 'c_goblin', 'F']]),
        'placeables': _make_twoda(['Label', 'ModelName'], [['Chest', 'plc_chest01']]),
        'genericdoors': _make_twoda(['Label', 'ModelName'], [['WoodDoor', 'door_wood01']]),
        'baseitems': _make_twoda(['label', 'ItemClass', 'DefaultModel'], [['Sword', 'wswls', '****'], ['Potion', 'it_mpotion', 'it_mpotion001']]),
    }
    res = _FakeResources(
        tables=tables,
        entries=[
            _make_entry('po_hu_m_01_m', 'TGA'),
            _make_entry('po_hu_m_01_s', 'TGA'),
            _make_entry('po_el_f_02_l', 'DDS'),
            _make_entry('not_a_portrait', 'TGA'),
        ],
    )
    twoda = TwoDAResolver(res)
    assert resolve_creature_model_resref(twoda, 1) == 'c_goblin'
    assert resolve_placeable_model_resref(twoda, 0) == 'plc_chest01'
    assert resolve_door_model_resref(twoda, 0) == 'door_wood01'
    assert resolve_item_model_resref(twoda, 0, 2) == 'wswls_002'
    assert resolve_item_model_resref(twoda, 1, 1) == 'it_mpotion001'
    assert list_available_portraits(res) == ['el_f_02_', 'hu_m_01_']
    r, g, b = sample_plt_palette_rgb(None, 'pal_skin01', 5)
    assert 0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255


def test_creature_editor_spells_abilities_plt_and_locstring(wx_app):
    cls_st = GFFStruct(2)
    cls_st.add('Class', 10, 'INT')
    cls_st.add('ClassLevel', 5, 'SHORT')
    gff = _make_gff('UTC ', [
        ('FirstName', (-1, [(0, 'Elminster'), (2, 'Elminster FR')]), 'CExoLocString'),
        ('LastName', (-1, [(0, 'Aumar')]), 'CExoLocString'),
        ('Tag', 'ELMINSTER', 'CExoString'),
        ('TemplateResRef', 'elminster', 'ResRef'),
        ('ClassList', [cls_st], 'List'),
        ('Color_Skin', 12, 'BYTE'),
    ])
    ws, entry, model = _open_in_workspace(gff, 'elminster', 'UTC')
    frame = wx.Frame(None)
    try:
        panel = CreatureEditorPanel(frame, model, entry=entry, workspace=ws)
        assert isinstance(panel.first_ctrl, LocStringCtrl)
        assert panel.first_ctrl.GetValue() == 'Elminster'
        assert hasattr(panel, 'portrait_preview')
        assert hasattr(panel, 'model_preview')
        assert panel.plt_picker.get_values()['Color_Skin'] == 12

        panel.add_spell(58, class_index=0, level=3, kind='memorized')
        panel.add_special_ability(100, caster_level=7, flags=1)
        panel.apply_changes()

        root = model.getRoot()
        # Verify French variant preserved by LocStringCtrl
        _sr, pairs = root.entries['FirstName'][0]
        assert dict(pairs)[2] == 'Elminster FR'
        # Verify spell & special ability persisted
        mem3 = root.entries['ClassList'][0][0].entries['MemorizedList3'][0]
        assert len(mem3) == 1 and mem3[0].entries['Spell'][0] == 58
        spec = root.entries['SpecAbilityList'][0]
        assert len(spec) == 1 and spec[0].entries['Spell'][0] == 100
        assert spec[0].entries['SpellCasterLevel'][0] == 7
    finally:
        frame.Destroy()


def test_item_blueprint_and_mdl_previews(wx_app):
    frame = wx.Frame(None)
    try:
        item_gff = _make_gff('UTI ', [
            ('LocalizedName', (-1, [(0, 'Longsword +1')]), 'CExoLocString'),
            ('Tag', 'SWD_01', 'CExoString'),
            ('BaseItem', 1, 'INT'),
            ('ModelPart1', 2, 'BYTE'),
            ('Metal1Color', 7, 'BYTE'),
        ])
        ws, entry, model = _open_in_workspace(item_gff, 'swd_01', 'UTI')
        item_panel = ItemEditorPanel(frame, model, entry=entry, workspace=ws)
        assert hasattr(item_panel, 'icon_preview')
        assert hasattr(item_panel, 'model_preview')
        assert item_panel.plt_picker.get_values()['Metal1Color'] == 7

        utp_gff = _make_gff('UTP ', [
            ('LocName', (-1, [(0, 'Chest')]), 'CExoLocString'),
            ('Appearance', 3, 'DWORD'),
        ])
        ws2, entry2, model2 = _open_in_workspace(utp_gff, 'chest01', 'UTP')
        bp_panel = BlueprintEditorPanel(frame, model2, entry=entry2, workspace=ws2)
        assert bp_panel.model_preview is not None

        mdl_panel = MDLViewerPanel(frame, 'newmodel test_mdl\nnode dummy root\n', resref='test_mdl')
        assert mdl_panel.model_preview is not None
    finally:
        frame.Destroy()


def test_merchant_editor_interactive_items_and_restrictions(wx_app):
    gff = _make_gff('UTM ', [
        ('LocName', (-1, [(0, 'Blacksmith')]), 'CExoLocString'),
        ('Tag', 'STORE_SMITH', 'CExoString'),
        ('MarkUp', 120, 'INT'),
        ('MarkDown', 40, 'INT'),
        ('StoreGold', 5000, 'INT'),
        ('MaxBuyPrice', -1, 'INT'),
        ('BlackMarket', 0, 'BYTE'),
        ('StoreList', [], 'List'),
    ])
    ws, entry, model = _open_in_workspace(gff, 'store_smith', 'UTM')
    frame = wx.Frame(None)
    try:
        panel = MerchantEditorPanel(frame, model, entry=entry, workspace=ws)
        assert panel.add_store_item(4, 'nw_wswls001', infinite=True)
        assert panel._tab_lists[4].GetItemCount() == 1
        assert panel._tab_lists[4].GetItemText(0, 1) == 'Yes'

        assert panel.toggle_store_item_infinite(4, 0)
        assert panel._tab_lists[4].GetItemText(0, 1) == 'No'

        assert panel.remove_store_item(4, 0)
        assert panel._tab_lists[4].GetItemCount() == 0

        # Undo should restore the removed item
        ws.undo(entry.key)
        store_list = model.getRoot().entries['StoreList'][0]
        weapons_panel = [s for s in store_list if getattr(s, 'type', None) == 4][0]
        assert len(weapons_panel.entries['ItemList'][0]) == 1
    finally:
        frame.Destroy()


def test_dlg_simulator_dialog_and_search(wx_app):
    entry0 = GFFStruct(0)
    entry0.add('Text', (-1, [(0, 'Hello adventurer!')]), 'CExoLocString')
    entry0.add('Speaker', 'GUARD', 'CExoString')
    rlink = GFFStruct(0)
    rlink.add('Index', 0, 'DWORD')
    rlink.add('Active', '', 'ResRef')
    entry0.add('RepliesList', [rlink], 'List')

    reply0 = GFFStruct(0)
    reply0.add('Text', (-1, [(0, 'Goodbye.')]), 'CExoLocString')
    reply0.add('EntriesList', [], 'List')

    slink = GFFStruct(0)
    slink.add('Index', 0, 'DWORD')
    slink.add('Active', '', 'ResRef')

    dlg_gff = _make_gff('DLG ', [
        ('StartingList', [slink], 'List'),
        ('EntryList', [entry0], 'List'),
        ('ReplyList', [reply0], 'List'),
    ])
    ws, entry, model = _open_in_workspace(dlg_gff, 'guard_dlg', 'DLG')
    cmodel = build_conversation_model(model, None, 'guard_dlg')
    frame = wx.Frame(None)
    try:
        panel = ConversationEditorPanel(frame, cmodel, gff=model, entry=entry, workspace=ws)
        assert hasattr(panel, 'act_wizard_btn')
        assert hasattr(panel, 'cond_wizard_btn')
        assert hasattr(panel, 'play_sound_btn')
        assert hasattr(panel, 'test_dlg_btn')
        assert panel.find_next_node('adventurer')
        assert panel.find_next_node('goodbye')

        sim_dlg = DialogSimulatorDialog(frame, model)
        try:
            assert 'Hello adventurer!' in sim_dlg.transcript.GetValue()
            assert sim_dlg.choices_list.GetCount() == 1
            sim_dlg._on_choose()
            assert 'Goodbye.' in sim_dlg.transcript.GetValue()
        finally:
            sim_dlg.Destroy()
    finally:
        frame.Destroy()


def test_itp_palette_editor_and_registry(wx_app):
    gff = _make_gff('ITP ', [('MAIN', [], 'List')])
    ws, entry, model = _open_in_workspace(gff, 'creaturepalcus', 'ITP')
    frame = wx.Frame(None)
    try:
        panel = ITPPaletteEditorPanel(frame, model, entry=entry, workspace=ws)
        cat = panel.add_category('Bosses')
        bp = panel.add_blueprint('boss_dragon', name='Red Dragon', parent_node=cat)
        parsed = parse_itp_tree(model)
        assert len(parsed) == 1
        assert parsed[0].name == 'Bosses'
        assert len(parsed[0].children) == 1
        assert parsed[0].children[0].resref == 'boss_dragon'

        assert panel.delete_node(bp)
        assert len(parse_itp_tree(model)[0].children) == 0

        # Registry dispatches ITP to Palette page first
        reg = ViewerRegistry()
        pages = reg.create_pages(frame, entry, model)
        assert pages[0].title == 'Palette'
    finally:
        frame.Destroy()


def test_maintenance_dialogs_and_live_hak_reload(wx_app, tmp_path):
    lib = ResourceLibrary()
    erf = ERFFile()
    lib.erf = erf
    lib.archive_path = str(tmp_path / 'test.mod')
    lib.add_module_resource('used_scr', 'NSS', b'void main() {}\n')
    lib.add_module_resource('orphan_scr', 'NSS', b'void main() {}\n')
    utc = _make_gff('UTC ', [('ScriptSpawn', 'used_scr', 'ResRef')])
    lib.add_module_resource('npc_one', 'UTC', _gff_bytes(utc))

    frame = wx.Frame(None)
    try:
        ref_dlg = FindReferencesDialog(frame, lib, initial_target='used_scr')
        try:
            assert ref_dlg.list_ctrl.GetItemCount() >= 1
        finally:
            ref_dlg.Destroy()

        orph_dlg = OrphanResourcesDialog(frame, lib)
        try:
            names = [e.resref for e in orph_dlg._orphans]
            assert 'orphan_scr' in names
            assert 'used_scr' not in names
        finally:
            orph_dlg.Destroy()
    finally:
        frame.Destroy()

    # Without an attached ResourceManager, reload_haks reports missing cleanly
    loaded, missing = lib.reload_haks(['cep2_top'])
    assert loaded == [] and missing == ['cep2_top']


def test_reload_haks_populates_hak_entries(tmp_path):
    from neveredit.file.ERFFile import ERFFile
    from neveredit.game.ResourceManager import ResourceManager

    game_dir = tmp_path / 'nwn'
    hak_dir = game_dir / 'hak'
    hak_dir.mkdir(parents=True)

    hak = ERFFile()
    hak.type = 'HAK '
    hak.addRawResourceByName('hak_test_scr.nss', b'void main() {}')
    hak_path = hak_dir / 'test_pack.hak'
    hak.toFile(str(hak_path))

    mod_path = tmp_path / 'sample.mod'
    mod = ERFFile()
    mod.type = 'MOD '
    mod.addRawResourceByName('mod_scr.nss', b'void main() {}')
    mod.toFile(str(mod_path))

    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    lib.manager = ResourceManager()
    lib.game_dir = str(game_dir)

    loaded, missing = lib.reload_haks(['test_pack'])
    assert loaded == ['test_pack']
    assert missing == []

    hak_entries = lib.list_entries(source='hak')
    assert [e.name for e in hak_entries] == ['hak_test_scr.NSS']
    assert hak_entries[0].size == len(b'void main() {}')

    # Removing HAK clears its entries from the HAK tab
    loaded, missing = lib.reload_haks([])
    assert loaded == [] and missing == []
    assert lib.list_entries(source='hak') == []


def test_decode_bioware_dds():
    import struct
    from neveredit.modernui.resource_model import _open_image_bytes

    # 4x4 DXT1 (3 channels, 8-byte block)
    dxt1_data = struct.pack('<5I', 4, 4, 3, 0, 0) + (b'\x00' * 8)
    img1 = _open_image_bytes(dxt1_data, 'DDS')
    assert img1.size == (4, 4)

    # 4x4 DXT5 (4 channels, 16-byte block)
    dxt5_data = struct.pack('<5I', 4, 4, 4, 0, 0) + (b'\x00' * 16)
    img5 = _open_image_bytes(dxt5_data, 'DDS')
    assert img5.size == (4, 4)


def test_model_preview_zoom_and_audio_headers(wx_app):
    from neveredit.modernui.media_viewers import prepare_nwn_audio_bytes
    from neveredit.modernui.model_preview import ModelPreview3D

    # 1. ModelPreview3D allows zooming in close after zooming out
    frame = wx.Frame(None)
    try:
        preview = ModelPreview3D(frame)
        start_dist = preview.camera.distance
        for _ in range(10):
            preview.camera.zoom(1.14)
        assert preview.camera.distance > start_dist
        for _ in range(30):
            preview.camera.zoom(0.88)
        assert preview.camera.distance < 1.0
        assert preview.camera.min_distance <= 0.5
    finally:
        frame.Destroy()

    # 2. BioWare BMU V1.0 and fake-RIFF MP3-in-WAV stripping
    bmu_payload, bmu_ext = prepare_nwn_audio_bytes(b'BMU V1.0\xff\xfb\x90\x00', 'bmu')
    assert bmu_ext == 'mp3' and bmu_payload == b'\xff\xfb\x90\x00'

    fake_riff = b'RIFF\x00\x00\x00\x00' + (b'\x00' * 50) + b'\xff\xf3\x48\x00'
    wav_payload, wav_ext = prepare_nwn_audio_bytes(fake_riff, 'wav')
    assert wav_ext == 'mp3' and wav_payload == b'\xff\xf3\x48\x00'

    real_wav = b'RIFF\x24\x00\x00\x00WAVEfmt '
    real_payload, real_ext = prepare_nwn_audio_bytes(real_wav, 'wav')
    assert real_ext == 'wav' and real_payload == real_wav

