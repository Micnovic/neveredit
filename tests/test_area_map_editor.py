"""Tests for reusable area editing commands and editable AreaMapViewer."""

import io
from types import SimpleNamespace

import pytest

from neveredit.edit import (
    DeleteAreaObjectCommand,
    EditAreaTileCommand,
    EditWorkspace,
    MoveAreaObjectCommand,
    RotateAreaObjectCommand,
)
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import build_area_map_model
from neveredit.modernui.resource_kinds import kind_for_extension


def _make_are_bytes():
    gff = GFFFile()
    gff.type = 'ARE '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root
    root.add('Width', 2, 'INT')
    root.add('Height', 2, 'INT')
    root.add('Tileset', 'tcn01', 'ResRef')

    tiles = []
    for i in range(4):
        t = GFFStruct(1)
        t.add('Tile_ID', i, 'INT')
        t.add('Tile_Orientation', 0, 'INT')
        t.add('Tile_Height', 0, 'INT')
        tiles.append(t)
    root.add('Tile_List', tiles, 'List')

    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def _make_git_bytes():
    gff = GFFFile()
    gff.type = 'GIT '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    creature = GFFStruct(4)
    creature.add('Tag', 'GUARD_1', 'CExoString')
    creature.add('TemplateResRef', 'nw_guard', 'ResRef')
    creature.add('XPosition', 5.0, 'FLOAT')
    creature.add('YPosition', 6.0, 'FLOAT')
    creature.add('ZPosition', 0.0, 'FLOAT')
    creature.add('XOrientation', 1.0, 'FLOAT')
    creature.add('YOrientation', 0.0, 'FLOAT')
    root.add('Creature List', [creature], 'List')

    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def _make_entry(resref, ext):
    return SimpleNamespace(
        key=(resref, ext),
        name='{}.{}'.format(resref, ext.lower()),
        resref=resref,
        ext=ext,
        source='module',
        kind=kind_for_extension(ext),
    )


def test_area_commands_execute_and_undo():
    ws = EditWorkspace()
    are_entry = _make_entry('area01', 'ARE')
    git_entry = _make_entry('area01', 'GIT')
    are_doc = ws.open_document(are_entry, _make_are_bytes())
    git_doc = ws.open_document(git_entry, _make_git_bytes())

    # Move object
    ws.execute_command(
        git_entry.key,
        MoveAreaObjectCommand(git_doc.model, 'Creature List', 0, 12.5, 14.0, 1.0),
    )
    c0 = git_doc.model.getRoot().entries['Creature List'][0][0]
    assert c0.entries['XPosition'][0] == pytest.approx(12.5)
    assert c0.entries['YPosition'][0] == pytest.approx(14.0)
    assert c0.entries['ZPosition'][0] == pytest.approx(1.0)

    ws.undo(git_entry.key)
    assert c0.entries['XPosition'][0] == pytest.approx(5.0)

    # Rotate object
    ws.execute_command(
        git_entry.key,
        RotateAreaObjectCommand(git_doc.model, 'Creature List', 0, 90.0),
    )
    assert c0.entries['XOrientation'][0] == pytest.approx(0.0, abs=1e-5)
    assert c0.entries['YOrientation'][0] == pytest.approx(1.0, abs=1e-5)

    # Delete object + undo
    ws.execute_command(
        git_entry.key,
        DeleteAreaObjectCommand(git_doc.model, 'Creature List', 0),
    )
    assert len(git_doc.model.getRoot().entries['Creature List'][0]) == 0
    ws.undo(git_entry.key)
    assert len(git_doc.model.getRoot().entries['Creature List'][0]) == 1

    # Edit tile + undo
    ws.execute_command(
        are_entry.key,
        EditAreaTileCommand(are_doc.model, 0, orientation=2, height=3),
    )
    t0 = are_doc.model.getRoot().entries['Tile_List'][0][0]
    assert t0.entries['Tile_Orientation'][0] == 2
    assert t0.entries['Tile_Height'][0] == 3
    ws.undo(are_entry.key)
    assert t0.entries['Tile_Orientation'][0] == 0
    assert t0.entries['Tile_Height'][0] == 0


def test_area_map_viewer_editing_and_live_sync():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.viewers import AreaMapViewer

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        are_entry = _make_entry('area01', 'ARE')
        git_entry = _make_entry('area01', 'GIT')
        are_doc = ws.open_document(are_entry, _make_are_bytes())
        git_doc = ws.open_document(git_entry, _make_git_bytes())
        model = build_area_map_model(are_doc.model, git_doc.model, name='area01', resref='area01')

        viewer = AreaMapViewer(
            frame, model,
            are_gff=are_doc.model, git_gff=git_doc.model,
            are_key=are_entry.key, git_key=git_entry.key,
            workspace=ws,
        )
        assert viewer.can_edit_are is True
        assert viewer.can_edit_git is True

        # Move object via viewer
        assert viewer.move_object(0, 15.0, 16.0) is True
        assert viewer.model.objects[0].x == pytest.approx(15.0)
        assert viewer.model.objects[0].y == pytest.approx(16.0)

        # Edit tile via viewer
        assert viewer.edit_tile(0, 0, orientation=1, height=2) is True
        assert viewer.model.tiles[0].orientation == 1
        assert viewer.model.tiles[0].height == 2

        # Undo syncs viewer model
        ws.undo(git_entry.key)
        assert viewer.model.objects[0].x == pytest.approx(5.0)

        # Delete object via viewer
        assert viewer.delete_object(0) is True
        assert len(viewer.model.objects) == 0

        # Revert restores everything
        ws.revert_document(git_entry.key)
        assert len(viewer.model.objects) == 1
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()


def test_area_3d_viewer_editing_and_live_sync():
    wx = pytest.importorskip('wx')
    pytest.importorskip('wx.glcanvas')
    from neveredit.modernui.viewer_3d import Area3DViewer

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        are_entry = _make_entry('area01', 'ARE')
        git_entry = _make_entry('area01', 'GIT')
        are_doc = ws.open_document(are_entry, _make_are_bytes())
        git_doc = ws.open_document(git_entry, _make_git_bytes())
        model = build_area_map_model(are_doc.model, git_doc.model, name='area01', resref='area01')

        viewer = Area3DViewer(
            frame, model,
            are_gff=are_doc.model, git_gff=git_doc.model,
            are_key=are_entry.key, git_key=git_entry.key,
            workspace=ws,
        )
        assert viewer.can_edit_are is True
        assert viewer.can_edit_git is True

        # Move object in 3D (X/Y/Z)
        assert viewer.move_object(0, 8.0, 9.0, 2.5) is True
        assert viewer.area_model.objects[0].x == pytest.approx(8.0)
        assert viewer.area_model.objects[0].z == pytest.approx(2.5)
        assert viewer.scene.objects[0].z == pytest.approx(2.5)

        # Edit tile height in 3D
        assert viewer.edit_tile(0, orientation=3, height=4) is True
        assert viewer.area_model.tiles[0].orientation == 3
        assert viewer.area_model.tiles[0].height == 4

        # Undo syncs 3D scene
        ws.undo(git_entry.key)
        assert viewer.area_model.objects[0].x == pytest.approx(5.0)
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()


def test_joint_are_git_opening_and_chronological_undo_redo():
    """Opening ARE auto-opens sibling GIT; undo/redo follows chronological order across both."""
    from neveredit.modernui.viewer_registry import ViewerRegistry

    wx = pytest.importorskip('wx')
    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        are_entry = _make_entry('area01', 'ARE')
        git_entry = _make_entry('area01', 'GIT')
        are_bytes = _make_are_bytes()
        git_bytes = _make_git_bytes()

        class StubResources:
            workspace = ws

            def find_entry(self, resref, ext):
                if resref != 'area01':
                    return None
                return {'ARE': are_entry, 'GIT': git_entry}.get(ext.upper())

            def read_bytes(self, entry):
                return are_bytes if entry.ext == 'ARE' else git_bytes

            def get_parsed_resource(self, resref, ext):
                return None

            def get_tileset(self, resref):
                return None

        # Open ONLY ARE first (as when user clicks area01.are)
        are_doc = ws.open_document(are_entry, are_bytes)
        assert ws.get_document(git_entry.key) is None

        registry = ViewerRegistry(resources=StubResources())
        pages = registry.create_pages(frame, are_entry, are_doc.model)

        # Sibling GIT was automatically opened in EditWorkspace!
        assert ws.get_document(git_entry.key) is not None

        map_page = next(p for p in pages if p.title == 'Map')
        map_viewer = map_page.window
        assert map_viewer.can_edit_are is True
        assert map_viewer.can_edit_git is True
        keys = map_viewer.editable_keys()
        assert set(keys) == {are_entry.key, git_entry.key}

        # 1) Edit tile in ARE, then 2) Move object in GIT
        assert map_viewer.edit_tile(0, 0, height=3) is True
        assert map_viewer.move_object(0, 11.0, 12.0) is True
        assert set(ws.collect_save_payload().keys()) == {are_entry.key, git_entry.key}

        # Chronological Undo #1 -> undoes GIT move (most recent)
        cmd1 = ws.undo_any(keys)
        assert cmd1 is not None and 'Move' in cmd1.label
        assert ws.is_dirty(git_entry.key) is False
        assert ws.is_dirty(are_entry.key) is True

        # Chronological Undo #2 -> undoes ARE tile edit
        cmd2 = ws.undo_any(keys)
        assert cmd2 is not None and 'tile' in cmd2.label
        assert ws.is_dirty(are_entry.key) is False

        # Chronological Redo #1 -> redoes ARE tile edit first
        rcmd1 = ws.redo_any(keys)
        assert rcmd1 is not None and 'tile' in rcmd1.label
        assert ws.is_dirty(are_entry.key) is True
        assert ws.is_dirty(git_entry.key) is False

        # Chronological Redo #2 -> redoes GIT move
        rcmd2 = ws.redo_any(keys)
        assert rcmd2 is not None and 'Move' in rcmd2.label
        assert ws.is_dirty(git_entry.key) is True
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
