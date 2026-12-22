"""Tests for Aurora High-Priority Phase 2 features."""

import struct
import types
import wx

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.blueprint_editor import (
    BlueprintEditorPanel,
    collect_faction_choices,
    collect_module_tags,
)
from neveredit.modernui.conversation_editor import ConversationEditorPanel
from neveredit.modernui.conversation_model import build_conversation_model
from neveredit.modernui.extra_viewers import SSFViewerPanel
from neveredit.modernui.module_maintenance_dialogs import (
    BuildModuleDialog,
    SmartExportERFDialog,
    collect_erf_dependencies,
)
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


class _FakeEntry:
    def __init__(self, resref, ext, origin='module'):
        self.resref = resref.lower()
        self.ext = ext.upper()
        self.origin = origin
        self.key = (self.resref, self.ext)


class _FakeResources:
    def __init__(self, gffs=None, raw_map=None):
        self._gffs = gffs or {}
        self._raw = raw_map or {}
        self._entries = []
        for (resref, ext) in self._gffs:
            self._entries.append(_FakeEntry(resref, ext))
        for (resref, ext) in self._raw:
            if (resref, ext) not in self._gffs:
                self._entries.append(_FakeEntry(resref, ext))

    def list_entries(self, extension=None, source=None):
        if extension is None:
            return list(self._entries)
        ext_u = extension.upper()
        return [e for e in self._entries if e.ext == ext_u]

    def find_entry(self, resref, ext):
        key = (resref.lower(), ext.upper())
        for e in self._entries:
            if e.key == key:
                return e
        return None

    def parse_resource(self, entry):
        return self._gffs.get(entry.key)

    def get_parsed_resource(self, resref, ext):
        return self._gffs.get((resref.lower(), ext.upper()))

    def read_bytes(self, entry):
        return self._raw.get(entry.key, b'')


def test_blueprint_pickers_and_utp_has_inventory():
    _ensure_wx_app()
    key_uti = _make_gff('UTI ', {'Tag': ('dungeon_key', 'CExoString')})
    door_utd = _make_gff('UTD ', {'Tag': ('exit_door', 'CExoString')})
    fac_gff = _make_gff('FAC ', {
        'FactionList': ([
            GFFStruct(0),
        ], 'List'),
    })
    fac_gff.getRoot().entries['FactionList'][0][0].add('FactionName', 'Guild', 'CExoString')

    res = _FakeResources({
        ('dungeon_key', 'UTI'): key_uti,
        ('exit_door', 'UTD'): door_utd,
        ('repute', 'FAC'): fac_gff,
    })

    assert collect_module_tags(res, extensions=('UTI',)) == ['dungeon_key']
    assert collect_faction_choices(res) == [
        '0: Guild', '1: Commoner', '2: Merchant', '3: Defender',
    ]

    utp_gff = _make_gff('UTP ', {
        'LocName': ((-1, [(0, 'Chest')]), 'CExoLocString'),
        'Tag': ('chest_01', 'CExoString'),
        'HasInventory': (0, 'BYTE'),
    })
    frame = wx.Frame(None)
    try:
        panel = BlueprintEditorPanel(frame, utp_gff, entry=_FakeEntry('chest_01', 'UTP'), resources=res)
        assert 'HasInventory' in panel.flag_cbs
        assert panel.faction_ctrl is not None
        assert panel.key_name_ctrl is not None
        assert 'dungeon_key' in panel.key_name_ctrl.GetItems()
        panel.flag_cbs['HasInventory'].SetValue(True)
        panel.key_name_ctrl.SetValue('dungeon_key')
        panel.apply_changes()
        assert utp_gff.getRoot().entries['HasInventory'][0] == 1
        assert utp_gff.getRoot().entries['KeyName'][0] == 'dungeon_key'
    finally:
        frame.Destroy()


def test_ssf_and_uts_audio_playback_hooks(monkeypatch):
    _ensure_wx_app()
    played = []
    monkeypatch.setattr(
        'neveredit.modernui.media_viewers.play_resource_audio',
        lambda resources, resref: (played.append(resref) or True, 'Playing ' + resref),
    )
    monkeypatch.setattr(
        'neveredit.modernui.blueprint_editor.play_resource_audio',
        lambda resources, resref: (played.append(resref) or True, 'Playing ' + resref),
    )

    # Build minimal SSF V1.0 with 1 entry pointing to 'vs_hello'
    header = b'SSF V1.0' + struct.pack('<II', 1, 16) + struct.pack('<I', 20)
    entry = b'vs_hello'.ljust(16, b'\x00') + struct.pack('<i', -1)
    ssf_bytes = header + entry

    frame = wx.Frame(None)
    try:
        ssf_panel = SSFViewerPanel(frame, ssf_bytes, resources=_FakeResources())
        ok, _msg = ssf_panel.play_slot(0)
        assert ok is True
        assert played[-1] == 'vs_hello'

        s_struct = GFFStruct(0)
        s_struct.add('Sound', 'al_an_birds', 'ResRef')
        uts_gff = _make_gff('UTS ', {'Sounds': ([s_struct], 'List')})
        uts_panel = BlueprintEditorPanel(frame, uts_gff, entry=_FakeEntry('birds', 'UTS'), resources=_FakeResources())
        uts_panel.snd_list.SetSelection(0)
        ok2, _msg2 = uts_panel.play_selected_sound()
        assert ok2 is True
        assert played[-1] == 'al_an_birds'
    finally:
        frame.Destroy()


def test_viewer_3d_point_in_polygon_and_gic_and_spawn_points():
    from neveredit.modernui.area_scene_model import SceneCamera
    # Pure geometry test for overlapping trigger polygon detection
    poly = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert Area3DViewer._point_in_polygon_2d(50.0, 50.0, poly) is True
    assert Area3DViewer._point_in_polygon_2d(150.0, 50.0, poly) is False

    # Test find_pick_candidates with 3D footprint tuples and hidden_categories using obj.kind
    cam = SceneCamera(target_x=5.0, target_y=5.0, target_z=0.0, distance=15.0, pitch=45.0, yaw=0.0)
    trig = types.SimpleNamespace(
        kind='trigger', label='Trap', tag='t1', template='t1',
        x=5.0, y=5.0, z=0.0,
        footprint=[(3.0, 3.0, 0.0), (7.0, 3.0, 0.0), (7.0, 7.0, 0.0), (3.0, 7.0, 0.0)],
    )
    plc = types.SimpleNamespace(
        kind='placeable', label='Chest', tag='c1', template='c1',
        x=5.0, y=5.0, z=0.0, footprint=(),
    )
    pick_stub = types.SimpleNamespace(
        scene=types.SimpleNamespace(objects=[trig, plc]),
        camera=cam,
        _hidden_categories=set(),
        canvas=types.SimpleNamespace(GetClientSize=lambda: (800, 600)),
        _point_in_polygon_2d=Area3DViewer._point_in_polygon_2d,
    )
    cands = Area3DViewer.find_pick_candidates(pick_stub, 400, 300, width=800, height=600)
    assert len(cands) == 2
    pick_stub._hidden_categories.add('trigger')
    cands_filtered = Area3DViewer.find_pick_candidates(pick_stub, 400, 300, width=800, height=600)
    assert [c[2].kind for c in cands_filtered] == ['placeable']

    # Test add_encounter_spawn_point & GIC comment helpers on a lightweight stub
    enc_struct = GFFStruct(0)
    enc_struct.add('Tag', 'enc_1', 'CExoString')
    git_gff = _make_gff('GIT ', {'Encounter List': ([enc_struct], 'List')})
    gic_gff = _make_gff('GIC ', {'Encounter List': ([], 'List')})
    res = _FakeResources({('area001', 'GIC'): gic_gff})

    obj = types.SimpleNamespace(list_name='Encounter List', list_index=0, category='encounter')
    stub = types.SimpleNamespace(
        git_gff=git_gff,
        resources=res,
        area_model=types.SimpleNamespace(resref='area001'),
        scene=types.SimpleNamespace(objects=[obj]),
        _selection=('object', 0),
        canvas=types.SimpleNamespace(Refresh=lambda: None),
    )
    stub._get_selected_git_struct = lambda o=None: Area3DViewer._get_selected_git_struct(stub, o)
    stub._find_gic_entry = lambda: Area3DViewer._find_gic_entry(stub)

    assert Area3DViewer.add_encounter_spawn_point(stub, obj, 12.5, 8.0, 0.0) is True
    assert len(enc_struct.entries['SpawnPointList'][0]) == 1

    assert Area3DViewer.set_gic_comment(stub, obj, 'Ambush encounter') is True
    assert Area3DViewer.get_gic_comment(stub, obj) == 'Ambush encounter'


def test_conversation_expand_collapse_and_aurora_colors():
    _ensure_wx_app()
    entry0 = GFFStruct(0)
    entry0.add('Text', (-1, [(0, 'Hello adventurer')]), 'CExoLocString')
    entry0.add('RepliesList', [], 'List')
    start0 = GFFStruct(0)
    start0.add('Index', 0, 'DWORD')
    dlg_gff = _make_gff('DLG ', {
        'EntryList': ([entry0], 'List'),
        'ReplyList': ([], 'List'),
        'StartingList': ([start0], 'List'),
    })
    model = build_conversation_model(dlg_gff, name='test_dlg')
    frame = wx.Frame(None)
    try:
        panel = ConversationEditorPanel(frame, model, gff=dlg_gff)
        panel.collapse_all()
        panel.expand_all()
        npc_node = types.SimpleNamespace(role='NPC', is_link=False)
        pc_node = types.SimpleNamespace(role='PC', is_link=False)
        link_node = types.SimpleNamespace(role='NPC', is_link=True)
        assert panel.aurora_node_colour(npc_node) == (190, 45, 45)
        assert panel.aurora_node_colour(pc_node) == (35, 95, 190)
        assert panel.aurora_node_colour(link_node) == (120, 120, 130)
    finally:
        frame.Destroy()


def test_smart_export_erf_dependencies_and_build_dialog():
    _ensure_wx_app()
    utc_gff = _make_gff('UTC ', {
        'Conversation': ('npc_talk', 'ResRef'),
        'ScriptHeartbeat': ('hb_npc', 'ResRef'),
    })
    dlg_gff = _make_gff('DLG ', {})
    res = _FakeResources(
        gffs={('npc_01', 'UTC'): utc_gff, ('npc_talk', 'DLG'): dlg_gff},
        raw_map={('hb_npc', 'NSS'): b'void main() {}'},
    )
    seed = [res.find_entry('npc_01', 'UTC')]
    seeds, extras = collect_erf_dependencies(res, seed)
    assert len(seeds) == 1
    extra_keys = {e.key for e in extras}
    assert ('npc_talk', 'DLG') in extra_keys
    assert ('hb_npc', 'NSS') in extra_keys

    frame = wx.Frame(None)
    try:
        dlg = SmartExportERFDialog(frame, res, seed)
        selected = dlg.get_selected_entries()
        assert len(selected) == 3
        dlg.Destroy()

        bdlg = BuildModuleDialog(frame, res)
        assert bdlg.cb_compile.GetValue() is True
        assert bdlg.cb_refs.GetValue() is True
        bdlg.Destroy()
    finally:
        frame.Destroy()
