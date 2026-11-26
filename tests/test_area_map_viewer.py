"""Headless smoke tests for the read-only 2D area map viewer."""

import wx
from PIL import Image

from neveredit.modernui.area_map_model import AreaMapModel, MapObject, TileCell
from neveredit.modernui.viewers import AreaMapViewer


class StubResources:
    def __init__(self, image):
        self.image = image

    def find_entry(self, resref, ext):
        return object() if (resref, ext) == ('ttr01_5', 'TGA') else None

    def parse_entry(self, entry):
        return self.image


def _click(viewer, x, y):
    event = wx.MouseEvent(wx.wxEVT_LEFT_DOWN)
    event.SetPosition(wx.Point(int(x), int(y)))
    viewer.on_click(event)


def test_area_map_viewer_renders_and_expands_tile_and_object():
    app = wx.App(False)
    frame = wx.Frame(None, size=(640, 480))
    try:
        model = AreaMapModel(
            name='demo', resref='demo', width=2, height=2, tileset='ttr01',
            tiles=[TileCell(5, 1), TileCell(6), TileCell(7), TileCell(8)],
            objects=[MapObject(
                'creature', 'Goblin', 'GOB', 'nw_goblin',
                15.0, 5.0, 1.5, tile_x=1, tile_y=0,
            )],
        )
        viewer = AreaMapViewer(frame, model)
        frame.Layout()
        frame.Show()
        wx.Yield()

        cell, offset_x, offset_y = viewer._metrics()
        _click(viewer, offset_x + 5, offset_y + 5)
        assert viewer.detail.IsShown()
        assert 'Tile (0, 0)' in viewer.detail.GetValue()
        assert 'Tile ID: 5' in viewer.detail.GetValue()

        # The detail pane changes the canvas size, so recompute the mapping.
        cell, offset_x, offset_y = viewer._metrics()
        _click(
            viewer,
            offset_x + 15.0 / 10.0 * cell,
            offset_y + 5.0 / 10.0 * cell,
        )
        assert 'Creature: Goblin' in viewer.detail.GetValue()
        assert 'Position: (15.00, 5.00, 1.50)' in viewer.detail.GetValue()

        viewer.canvas.Refresh()
        wx.Yield()
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()


def test_tile_images_are_rotated_and_scaled():
    app = wx.App(False)
    frame = wx.Frame(None, size=(320, 240))
    try:
        image = Image.new('RGBA', (64, 64), (200, 100, 50, 255))
        model = AreaMapModel(
            name='demo', width=1, height=1, tileset='ttr01',
            tiles=[TileCell(5, 1, image_resref='ttr01_5')],
        )
        viewer = AreaMapViewer(frame, model, StubResources(image))

        for orientation in range(4):
            bitmap = viewer._bitmap('ttr01_5', orientation, 48)
            assert bitmap.GetWidth() == 48
            assert bitmap.GetHeight() == 48
        assert viewer._bitmap('missing', 0, 48) is None
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()


def test_blank_tile_texture_falls_back_to_base_colour():
    app = wx.App(False)
    frame = wx.Frame(None)
    try:
        blank = Image.new('RGB', (16, 16), (0, 0, 0))
        model = AreaMapModel(
            name='demo', width=1, height=1,
            tiles=[TileCell(5, image_resref='ttr01_5')],
        )
        viewer = AreaMapViewer(frame, model, StubResources(blank))

        assert viewer._bitmap('ttr01_5', 0, 48) is None
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()


def test_empty_area_shows_placeholder():
    app = wx.App(False)
    frame = wx.Frame(None, size=(320, 240))
    try:
        viewer = AreaMapViewer(frame, AreaMapModel(name='empty'))
        frame.Layout()
        frame.Show()
        wx.Yield()

        assert viewer.model.is_empty
        _click(viewer, 10, 10)
        assert not viewer.detail.IsShown()
        viewer.canvas.Refresh()
        wx.Yield()
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()
