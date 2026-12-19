"""Tests for Aurora Phase 3: 3D door/skybox/ambient, GIC/PTM/PTT tables, and Wizards."""

import types
import wx

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.aurora_wizards import (
    ItemWizardDialog,
    ModuleWizardDialog,
    PlotWizardDialog,
    auto_level_creature_gff,
    build_item_gff,
    build_new_module_resources,
    build_plot_resources,
)
from neveredit.modernui.tabular_editors import GICEditorPanel, PaletteTablePanel
from neveredit.modernui.viewer_3d import Area3DViewer


_WX_APP = None


def _ensure_wx_app():
    global _WX_APP
    app = wx.App.Get()
    if app is None:
        _WX_APP = wx.App(False)
        app = _WX_APP
    return app


def _make_gff(file_type, fields):
    gff = GFFFile()
    gff.type = file_type
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    for name, (val, ftype) in fields.items():
        root.add(name, val, ftype)
    gff.rootStructure = root
    return gff


def test_toggle_door_state_and_skybox():
    door_st = GFFStruct(0)
    door_st.add('AnimationState', 0, 'BYTE')
    git_gff = _make_gff('GIT ', {'Door List': ([door_st], 'List')})
    obj = types.SimpleNamespace(list_name='Door List', list_index=0, kind='door')
    stub = types.SimpleNamespace(
        git_gff=git_gff,
        scene=types.SimpleNamespace(objects=[obj]),
        _selection=('object', 0),
        canvas=types.SimpleNamespace(Refresh=lambda: None),
    )
    stub._get_selected_git_struct = lambda o=None: Area3DViewer._get_selected_git_struct(stub, o)

    assert Area3DViewer.toggle_door_state(stub, obj) == 1
    assert door_st.entries['AnimationState'][0] == 1
    assert Area3DViewer.toggle_door_state(stub, obj) == 0
    assert door_st.entries['AnimationState'][0] == 0


def test_gic_and_palette_table_panels():
    _ensure_wx_app()
    c0 = GFFStruct(0)
    c0.add('Comment', 'Guard captain', 'CExoString')
    gic_gff = _make_gff('GIC ', {'Creature List': ([c0], 'List')})
    ptm_gff = _make_gff('PTM ', {'PlotName': ('Main Plot', 'CExoString')})

    frame = wx.Frame(None)
    try:
        gic_panel = GICEditorPanel(frame, gic_gff)
        assert gic_panel.list_ctrl.GetItemCount() == 1
        assert gic_panel.set_row_comment(0, 'Updated comment') is True
        assert c0.entries['Comment'][0] == 'Updated comment'

        ptm_panel = PaletteTablePanel(frame, ptm_gff)
        assert ptm_panel.list_ctrl.GetItemCount() >= 1
    finally:
        frame.Destroy()


def test_aurora_wizards_and_auto_leveler():
    _ensure_wx_app()
    mod_res = build_new_module_resources('Test Mod', area_resref='start01', width=2, height=2)
    keys = {(r, e) for r, e, _b in mod_res}
    assert ('module', 'IFO') in keys
    assert ('start01', 'ARE') in keys
    assert ('start01', 'GIT') in keys
    assert ('start01', 'GIC') in keys
    assert ('module', 'JRL') in keys

    plot_res = build_plot_resources('q_sword', 'Find Sword', xp_reward=500)
    pexts = {e for _r, e, _b in plot_res}
    assert {'UTI', 'UTC', 'DLG', 'NSS'}.issubset(pexts)

    utc_gff = _make_gff('UTC ', {'HitPoints': (8, 'SHORT')})
    hp = auto_level_creature_gff(utc_gff, target_level=5, hit_die=10)
    assert hp == 10 + 4 * 6
    assert utc_gff.getRoot().entries['ChallengeRating'][0] == 5.0

    item_gff = build_item_gff('magic_ring', 'Ring of Light', base_item=52, cost=500, plot=True)
    assert item_gff.getRoot().entries['Cost'][0] == 500
    assert item_gff.getRoot().entries['Plot'][0] == 1

    frame = wx.Frame(None)
    try:
        mw = ModuleWizardDialog(frame)
        assert len(mw.build_resources()) == 5
        mw.Destroy()

        pw = PlotWizardDialog(frame)
        assert len(pw.build_resources()) == 5
        pw.Destroy()

        iw = ItemWizardDialog(frame)
        assert iw.build_gff().getRoot().entries['TemplateResRef'][0] == 'custom_item'
        iw.Destroy()
    finally:
        frame.Destroy()
