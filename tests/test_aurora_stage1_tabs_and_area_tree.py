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
