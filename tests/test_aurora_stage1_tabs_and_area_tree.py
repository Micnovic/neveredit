"""Headless tests for Stage 1 Aurora parity: multi-tab document bar, Area tab, and lazy Module Tree."""

from neveredit.modernui.document_tabs import DocumentTabsModel
from neveredit.modernui.resource_kinds import kind_for_extension
from neveredit.modernui.resource_model import ResourceEntry


def _make_entry(resref, ext='NSS', source='module'):
    ext_u = ext.upper()
    return ResourceEntry(
        key=(resref.lower(), ext_u),
        name='{}.{}'.format(resref.lower(), ext_u.lower()),
        resref=resref.lower(),
        ext=ext_u,
        kind=kind_for_extension(ext_u),
        type_id=0,
        size=10,
        source=source,
        reader=lambda: b'',
    )


def test_document_tabs_model_auto_hide_and_new_tab():
    model = DocumentTabsModel()

    assert model.tab_count == 1
    assert model.is_tab_bar_visible() is False
    assert model.active_entry is None

    e1 = _make_entry('script_one', 'NSS')
    e2 = _make_entry('script_two', 'NSS')
    e3 = _make_entry('script_three', 'NSS')

    # Default open replaces active tab and keeps tab bar hidden
    assert model.open_entry(e1, new_tab=False) == ('replace', 0)
    assert model.tab_count == 1
    assert model.is_tab_bar_visible() is False
    assert model.active_entry == e1

    # Opening another file normally (new_tab=False) reuses the active tab
    assert model.open_entry(e2, new_tab=False) == ('replace', 0)
    assert model.tab_count == 1
    assert model.is_tab_bar_visible() is False
    assert model.active_entry == e2

    # Explicitly opening in a new tab creates a 2nd tab and shows the tab bar
    assert model.open_entry(e1, new_tab=True) == ('create', 1)
    assert model.tab_count == 2
    assert model.is_tab_bar_visible() is True
    assert model.active_entry == e1

    # Default open (new_tab=False) while 2 tabs exist reuses the active tab (does not open 3rd)
    assert model.open_entry(e3, new_tab=False) == ('replace', 1)
    assert model.tab_count == 2
    assert model.active_entry == e3

    # Opening an already-open entry switches to its tab without duplicating
    assert model.open_entry(e2, new_tab=True) == ('switch', 0)
    assert model.tab_count == 2
    assert model.active_entry == e2

    # Dirty marker on tab label
    assert model.tab_label(0, is_dirty_cb=lambda k: k == e2.key) == '* script_two.nss'
    assert model.tab_label(1, is_dirty_cb=lambda k: k == e2.key) == 'script_three.nss'

    # Closing one tab returns to 1 tab and auto-hides the tab bar
    assert model.close_tab(0) is True
    assert model.tab_count == 1
    assert model.is_tab_bar_visible() is False
    assert model.active_entry == e3


def test_document_tabs_active_area_tracking():
    model = DocumentTabsModel()
    a1 = _make_entry('tavern_01', 'ARE')
    a2 = _make_entry('dungeon_02', 'ARE')
    s1 = _make_entry('on_enter', 'NSS')

    model.open_entry(a1, new_tab=False)
    assert model.active_area_resref() == 'tavern_01'

    model.open_entry(a2, new_tab=True)
    assert model.active_area_resref() == 'dungeon_02'

    model.open_entry(s1, new_tab=True)
    assert model.active_area_resref() is None

    model.select_tab(0)
    assert model.active_area_resref() == 'tavern_01'

    model.reset()
    assert model.tab_count == 1
    assert model.is_tab_bar_visible() is False
    assert model.active_area_resref() is None


def test_main_frame_and_document_tabs_import():
    import neveredit.modernui.document_tabs as dt
    import neveredit.modernui.main_frame as mf
    import neveredit.modernui.viewer_3d as v3d

    assert hasattr(dt, 'DocumentTabsPanel')
    assert hasattr(mf, 'MainFrame')
    assert hasattr(v3d.Area3DViewer, 'focus_object')
    assert hasattr(v3d.Area3DViewer, 'open_object_properties')


def test_document_tabs_panel_force_reload_rebuilds_existing_tab():
    """Regression test for 1d5643b: reloading an already-open area after NWN data attaches."""
    from neveredit.modernui.document_tabs import DocumentTabsModel, DocumentTabsPanel

    class _FakeNotebook:
        def __init__(self):
            self.strrefs = None
            self.shown = []

        def set_strrefs(self, resolver):
            self.strrefs = resolver

        def show_entry(self, entry, parsed):
            self.shown.append((entry, parsed))

        def Show(self, flag):
            pass

    class _Harness:
        open_entry = DocumentTabsPanel.open_entry

        def __init__(self):
            self.model = DocumentTabsModel()
            self._tabs = [_FakeNotebook()]
            self._strrefs = 'resolver-1'
            self._on_active_changed = None

        def _sync_visibility(self):
            pass

        def _rebuild_tab_bar(self):
            pass

    harness = _Harness()
    area = _make_entry('area001', 'ARE')

    # Initial open before NWN data is attached
    harness.open_entry(area, 'parsed-initial', new_tab=False)
    assert len(harness._tabs[0].shown) == 1

    # Re-opening the same entry without force_reload switches without rebuilding
    harness.open_entry(area, 'parsed-ignored', new_tab=False)
    assert len(harness._tabs[0].shown) == 1

    # Reload after NWN data attaches must rebuild the already-open tab
    harness._strrefs = 'resolver-2'
    harness.open_entry(area, 'parsed-with-nwn-data', new_tab=False, force_reload=True)
    assert len(harness._tabs[0].shown) == 2
    assert harness._tabs[0].shown[-1] == (area, 'parsed-with-nwn-data')
    assert harness._tabs[0].strrefs == 'resolver-2'


def test_extract_area_contents_and_find_object_index():
    from neveredit.file.GFFFile import GFFFile, GFFStruct
    from neveredit.modernui.area_contents_model import (
        extract_area_contents,
        find_object_index,
    )
    from neveredit.modernui.area_map_model import MapObject

    git = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = root

    cre = GFFStruct(4)
    cre.add('TemplateResRef', 'nw_goblin', 'ResRef')
    cre.add('Tag', 'GOBLIN_BOSS', 'CExoString')
    cre.add('FirstName', (-1, [(0, 'Grik')]), 'CExoLocString')
    cre.add('LastName', (-1, [(0, 'Chief')]), 'CExoLocString')
    root.add('Creature List', [cre], 'List')

    door = GFFStruct(8)
    door.add('TemplateResRef', 'nw_door_normal', 'ResRef')
    door.add('Tag', 'TAVERN_DOOR', 'CExoString')
    door.add('LocName', (-1, [(0, 'Tavern Door')]), 'CExoLocString')
    root.add('Door List', [door], 'List')

    wp = GFFStruct(5)
    wp.add('TemplateResRef', 'nw_waypoint001', 'ResRef')
    wp.add('Tag', 'WP_START', 'CExoString')
    root.add('WaypointList', [wp], 'List')

    cats = extract_area_contents(git, 'tavern_01')
    assert [c[0] for c in cats] == ['Creatures', 'Doors', 'Waypoints']

    cre_ref = cats[0][1][0]
    assert cre_ref.area_resref == 'tavern_01'
    assert cre_ref.list_name == 'Creature List'
    assert cre_ref.list_index == 0
    assert cre_ref.blueprint_ext == 'UTC'
    assert cre_ref.template_resref == 'nw_goblin'
    assert cre_ref.display_text == 'Grik Chief [GOBLIN_BOSS]'

    door_ref = cats[1][1][0]
    assert door_ref.display_text == 'Tavern Door [TAVERN_DOOR]'

    wp_ref = cats[2][1][0]
    assert wp_ref.display_text == 'nw_waypoint001 [WP_START]'

    map_objs = [
        MapObject(kind='creature', label='Grik Chief', tag='GOBLIN_BOSS', template='nw_goblin',
                  x=1.0, y=2.0, list_name='Creature List', list_index=0),
        MapObject(kind='door', label='Tavern Door', tag='TAVERN_DOOR', template='nw_door_normal',
                  x=3.0, y=4.0, list_name='Door List', list_index=0),
    ]
    assert find_object_index(map_objs, 'Creature List', 0) == 0
    assert find_object_index(map_objs, 'Door List', 0) == 1
    assert find_object_index(map_objs, 'WaypointList', 0) == -1


def test_add_module_resource_rebuilds_entries_before_ui_subscribers(tmp_path):
    from neveredit.edit.module_factory import (
        create_new_module_file,
        create_template_resource,
        default_resref_for_type,
    )
    from neveredit.modernui.resource_model import ResourceLibrary

    assert default_resref_for_type('NSS') == 'new_script'
    assert default_resref_for_type('UTT') == 'new_trigger'
    assert default_resref_for_type('UTS') == 'new_sound'

    mod_path = tmp_path / 'new_res_sync.mod'
    create_new_module_file(mod_path, name='SyncTest')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)

    seen_in_subscriber = []
    lib.workspace.subscribe(
        lambda ev: seen_in_subscriber.append(
            (ev.kind, lib.find_entry('my_trigger', 'UTT') is not None)
        )
    )

    raw = create_template_resource('my_trigger', 'UTT')
    entry = lib.add_module_resource('my_trigger', 'UTT', raw)
    assert entry is not None
    assert ('resource_added', True) in seen_in_subscriber
    lib.close()


def test_document_tabs_panel_shows_nonzero_tab_bar_height_on_second_tab():
    import wx
    from neveredit.modernui.document_tabs import DocumentTabsPanel

    app = wx.GetApp() or wx.App(False)
    frame = wx.Frame(None, size=(600, 400))
    panel = DocumentTabsPanel(frame)
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(panel, 1, wx.EXPAND)
    frame.SetSizer(sizer)
    frame.Layout()
    frame.Show()
    wx.Yield()
    try:
        e1 = _make_entry('script_one', 'NSS')
        e2 = _make_entry('script_two', 'NSS')
        panel.open_entry(e1, 'void main() {}', new_tab=False)
        assert panel.tab_count == 1
        assert panel.is_tab_bar_visible() is False

        panel.open_entry(e2, 'void main() { int x = 1; }', new_tab=True)
        wx.Yield()
        assert panel.tab_count == 2
        assert panel.is_tab_bar_visible() is True
        assert panel._aui.GetPageCount() == 2
    finally:
        frame.Destroy()


def test_format_window_title_and_tab_switch_updates_active_entry():
    import wx
    from neveredit.modernui.document_tabs import DocumentTabsPanel
    from neveredit.modernui.main_frame import format_window_title

    assert format_window_title('') == 'NeverEdit — No module'
    assert format_window_title('/tmp/Currentmod.mod') == 'NeverEdit — Currentmod.mod'

    area_entry = ResourceEntry(
        key=('currentfile', 'ARE'),
        name='CurrentFile.ARE',
        resref='CurrentFile',
        ext='ARE',
        kind=kind_for_extension('ARE'),
        type_id=0,
        size=10,
        source='module',
        reader=lambda: b'',
    )
    script_entry = _make_entry('on_enter', 'NSS')

    assert (
        format_window_title('/tmp/Currentmod.mod', active_entry=area_entry)
        == 'NeverEdit — Currentmod.mod — CurrentFile.ARE'
    )
    assert (
        format_window_title('/tmp/my.hak', active_entry=script_entry, archive_kind='HAK', has_dirty=True, active_dirty=True)
        == 'NeverEdit — my.hak [HAK] * — on_enter.nss *'
    )
    assert (
        format_window_title('/tmp/Currentmod.mod', active_entry=area_entry, has_dirty=True, active_dirty=False)
        == 'NeverEdit — Currentmod.mod * — CurrentFile.ARE'
    )

    app = wx.GetApp() or wx.App(False)
    frame = wx.Frame(None, size=(600, 400))
    titles = []
    panel = DocumentTabsPanel(
        frame,
        on_active_changed=lambda: titles.append(
            format_window_title('/tmp/Currentmod.mod', active_entry=panel.active_entry)
        ),
    )
    try:
        panel.open_entry(area_entry, b'', new_tab=False)
        assert titles[-1] == 'NeverEdit — Currentmod.mod — CurrentFile.ARE'

        panel.open_entry(script_entry, 'void main() {}', new_tab=True)
        assert titles[-1] == 'NeverEdit — Currentmod.mod — on_enter.nss'

        panel.select_tab(0)
        assert titles[-1] == 'NeverEdit — Currentmod.mod — CurrentFile.ARE'

        panel.close_tab(0)
        assert titles[-1] == 'NeverEdit — Currentmod.mod — on_enter.nss'
    finally:
        frame.Destroy()


def test_focus_area_object_defers_until_new_area_loads():
    from neveredit.modernui.area_contents_model import AreaObjectRef
    from neveredit.modernui.main_frame import MainFrame

    class _FakeViewer:
        def __init__(self):
            self.focused = []
            self.props = []

        def focus_object(self, list_name, list_index):
            self.focused.append((list_name, list_index))

        def open_object_properties(self, list_name, list_index):
            self.props.append((list_name, list_index))

    class _FakeNotebook:
        def __init__(self):
            self.selection = 0

        def GetSelection(self):
            return self.selection

        def SetSelection(self, idx):
            self.selection = idx

    class _FakeDocTabs:
        def __init__(self):
            self.active = 'area001'
            self.viewers = {'area001': (_FakeViewer(), _FakeNotebook(), 0)}

        def active_area_resref(self):
            return self.active

        def find_3d_viewer_for_area(self, area_resref=None):
            key = str(area_resref).lower() if area_resref else self.active
            return self.viewers.get(key, (None, None, -1))

    class _FakeLibrary:
        def __init__(self, entries):
            self._entries = entries

        def find_entry(self, resref, ext):
            return self._entries.get((resref.lower(), ext.upper()))

    area2 = _make_entry('area002', 'ARE')
    script = _make_entry('on_enter', 'NSS')

    class _Harness:
        _focus_area_object = MainFrame._focus_area_object
        _apply_pending_focus = MainFrame._apply_pending_focus

        def __init__(self):
            self._pending_focus_ref = None
            self.doc_tabs = _FakeDocTabs()
            self.library = _FakeLibrary({('area002', 'ARE'): area2})
            self.opened = []

        def _open_resource_entry(self, entry, new_tab=False, force_reload=False):
            self.opened.append((entry, new_tab, force_reload))

    harness = _Harness()
    ref = AreaObjectRef(
        area_resref='area002',
        list_name='Creature List',
        list_index=3,
        label='Goblin',
        template_resref='nw_goblin',
        tag='GOBLIN',
        blueprint_ext='UTC',
    )

    # Clicking an object in an unopened area triggers async load and defers focus.
    harness._focus_area_object(ref, open_props=False)
    assert len(harness.opened) == 1
    assert harness.opened[0][0] is area2
    assert harness._pending_focus_ref == (ref, False)

    # Unrelated parse result must not consume the pending focus.
    harness._apply_pending_focus(script)
    assert harness._pending_focus_ref == (ref, False)

    # Once area002 finishes loading, its 3D viewer is focused on the deferred object.
    viewer2 = _FakeViewer()
    nb2 = _FakeNotebook()
    nb2.selection = 0
    harness.doc_tabs.active = 'area002'
    harness.doc_tabs.viewers['area002'] = (viewer2, nb2, 1)
    harness._apply_pending_focus(area2)

    assert harness._pending_focus_ref is None
    assert nb2.selection == 1
    assert viewer2.focused == [('Creature List', 3)]
    assert viewer2.props == []

    # Same-area focus runs immediately and does not leave pending state.
    ref_same = AreaObjectRef(
        area_resref='area002',
        list_name='Door List',
        list_index=1,
        label='Front Door',
        template_resref='nw_door',
        tag='DOOR_1',
        blueprint_ext='UTD',
    )
    harness._focus_area_object(ref_same, open_props=True)
    assert harness._pending_focus_ref is None
    assert viewer2.props == [('Door List', 1)]

