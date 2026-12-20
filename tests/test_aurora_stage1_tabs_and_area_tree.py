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

    assert hasattr(dt, 'DocumentTabsPanel')
    assert hasattr(mf, 'MainFrame')
