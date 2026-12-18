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
        # Display column 0 holds model column 1 in the mirrored 2D map.
        assert 'Tile (1, 0)' in viewer.detail.GetValue()
        assert 'Tile ID: 6' in viewer.detail.GetValue()

        # The detail pane changes the canvas size, so recompute the mapping.
        cell, offset_x, offset_y = viewer._metrics()
        _click(
            viewer,
            offset_x + 5.0 / 10.0 * cell,
            offset_y + 5.0 / 10.0 * cell,
        )
        assert 'Creature: Goblin' in viewer.detail.GetValue()
        assert 'Position: (15.00, 5.00, 1.50)' in viewer.detail.GetValue()

        viewer.canvas.Refresh()
        wx.Yield()
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()


def test_tile_layout_is_mirrored_horizontally():
    app = wx.App(False)
    frame = wx.Frame(None, size=(640, 480))
    try:
        model = AreaMapModel(
            name='demo', width=3, height=1, tileset='ttr01',
            tiles=[TileCell(10), TileCell(11), TileCell(12)],
        )
        viewer = AreaMapViewer(frame, model)

        assert [viewer._display_tile_x(x) for x in range(3)] == [2, 1, 0]
        assert [viewer._model_tile_x(x) for x in range(3)] == [2, 1, 0]

        obj = MapObject(
            'creature', 'Goblin', 'GOB', 'nw_goblin',
            5.0, 5.0, 0.0, tile_x=0, tile_y=0,
        )
        cell, offset_x, offset_y = viewer._metrics()
        px, _ = viewer._object_position(obj, cell, offset_x, offset_y)
        assert px == offset_x + 25.0 / 10.0 * cell

        for display_x, expected_id in enumerate((12, 11, 10)):
            cell, offset_x, offset_y = viewer._metrics()
            _click(
                viewer,
                offset_x + (display_x + 0.5) * cell,
                offset_y + 0.5 * cell,
            )
            assert 'Tile ID: {}'.format(expected_id) in viewer.detail.GetValue()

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


def _grid_model(width=4, height=4):
    return AreaMapModel(
        name='demo', width=width, height=height,
        tiles=[TileCell(index % 8) for index in range(width * height)],
    )


def test_zoom_in_out_and_fit_keep_map_at_least_as_large_as_view():
    app = wx.App(False)
    frame = wx.Frame(None, size=(240, 200))
    try:
        viewer = AreaMapViewer(frame, _grid_model())
        frame.Layout()
        frame.Show()
        wx.Yield()

        fit_cell = viewer._metrics()[0]
        assert viewer.zoom == 1.0
        assert viewer.zoom_label.GetLabel() == '100%'
        assert not viewer.zoom_out.IsEnabled()

        viewer.on_zoom_out(None)
        assert viewer.zoom == 1.0
        assert viewer._metrics()[0] == fit_cell

        viewer.on_zoom_in(None)
        assert viewer.zoom == viewer.ZOOM_STEP
        assert viewer._metrics()[0] > fit_cell
        assert viewer.zoom_out.IsEnabled()
        assert viewer.zoom_label.GetLabel() == '125%'

        viewer.on_zoom_out(None)
        assert viewer.zoom == 1.0
        assert viewer._metrics()[0] == fit_cell

        for _ in range(40):
            viewer.on_zoom_in(None)
        assert viewer.zoom == viewer.MAX_ZOOM
        assert viewer.zoom_label.GetLabel() == '1600%'
        assert not viewer.zoom_in.IsEnabled()

        viewer.canvas.Scroll(3, 2)
        viewer.on_zoom_fit(None)
        assert viewer.zoom == 1.0
        assert viewer._view_start() == (0, 0)
        assert app.IsMainLoopRunning() is False
    finally:
        frame.Destroy()


def test_zoomed_map_pans_with_middle_button_and_clicks_use_scrolled_coords():
    app = wx.App(False)
    frame = wx.Frame(None, size=(240, 200))
    try:
        viewer = AreaMapViewer(frame, _grid_model(width=8, height=4))
        frame.Layout()
        frame.Show()
        wx.Yield()

        viewer.on_zoom_in(None)
        viewer.on_zoom_in(None)
        wx.Yield()
        viewer.canvas.Scroll(0, 0)

        down = wx.MouseEvent(wx.wxEVT_MIDDLE_DOWN)
        down.SetPosition(wx.Point(120, 100))
        viewer.on_pan_start(down)

        class _Motion:
            def __init__(self, x, y):
                self.position = wx.Point(x, y)

            def GetPosition(self):
                return self.position

            def Dragging(self):
                return True

            def MiddleIsDown(self):
                return True

        viewer.on_pan_move(_Motion(100, 90))
        up = wx.MouseEvent(wx.wxEVT_MIDDLE_UP)
        viewer.on_pan_end(up)
        assert viewer._pan_start is None
        assert viewer._view_start() == (20, 10)

        cell, offset_x, offset_y = viewer._metrics()
        virtual = wx.Point(
            int(offset_x + cell * 2.5), int(offset_y + cell * 1.5),
        )
        screen = viewer.canvas.CalcScrolledPosition(virtual)
        click = wx.MouseEvent(wx.wxEVT_LEFT_DOWN)
        click.SetPosition(screen)
        before_click = viewer._view_start()
        viewer.on_click(click)
        assert 'Tile (5, 1)' in viewer.detail.GetValue()
        assert viewer._view_start() == before_click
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
