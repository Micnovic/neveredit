"""Tests for GFFEditorPanel Find bar and Collapse All button."""

import pytest
import wx

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.gff_editor import GFFEditorPanel


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get()
    if app is None:
        app = wx.App(False)
    return app


def _nested_gff():
    gff = GFFFile()
    gff.type = 'UTC '
    gff.version = 'V3.2'
    root = GFFStruct()
    root.add('Tag', 'HERO_TAG', 'CExoString')

    inner = GFFStruct(1)
    inner.add('SecretKey', 'deep_value', 'CExoString')
    root.add('NestedStruct', inner, 'Struct')

    item0 = GFFStruct(2)
    item0.add('ItemName', 'Sword', 'CExoString')
    item1 = GFFStruct(2)
    item1.add('ItemName', 'Shield_Secret', 'CExoString')
    root.add('ItemList', [item0, item1], 'List')

    gff.rootStructure = root
    return gff


def test_gff_find_expands_ancestors_and_cycles(wx_app):
    frame = wx.Frame(None)
    try:
        panel = GFFEditorPanel(frame, _nested_gff())
        assert panel.find_toggle_btn is not None
        assert panel.collapse_all_btn is not None
        assert not panel.find_bar.IsShown()

        # Collapse everything first so ancestors are guaranteed collapsed
        panel.collapse_all()
        root_item = panel._path_map[next(p for p in panel._path_map if not p.steps)]
        assert not panel.tree.IsExpanded(root_item)

        # Find a deeply nested field by name
        found1 = panel.open_find('secret')
        assert panel.find_bar.IsShown()
        assert found1 is not None
        assert found1.display() in ('NestedStruct.SecretKey', 'ItemList[1].ItemName')

        # Ancestors of the found node must be expanded
        cur = found1.parent
        while cur is not None:
            anc_item = panel._path_map[cur]
            assert panel.tree.IsExpanded(anc_item)
            cur = cur.parent

        # Find next cycles to the second match
        found2 = panel.find_next()
        assert found2 is not None
        assert found2 != found1

        # Find prev goes back to the first match
        found_back = panel.find_prev()
        assert found_back == found1

        # Collapse All collapses the whole tree again
        panel.collapse_all()
        assert not panel.tree.IsExpanded(root_item)
        # Expanding root should reveal that previously expanded children are collapsed too
        panel.tree.Expand(root_item)
        for path, item in panel._path_map.items():
            if len(path.steps) == 1 and panel.tree.GetFirstChild(item).IsOk():
                assert not panel.tree.IsExpanded(item)
    finally:
        frame.Destroy()
