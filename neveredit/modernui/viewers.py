"""Read-only viewer pages for the modern resource browser."""

import math
import os

import wx
import wx.dataview
import wx.grid
import wx.propgrid
import wx.stc
from wx.lib.wordwrap import wordwrap

from neveredit.edit import (
    DeleteAreaObjectCommand,
    EditAreaTileCommand,
    MoveAreaObjectCommand,
    RotateAreaObjectCommand,
)
from .area_map_model import (
    TILE_SIZE,
    build_area_map_model,
    object_detail,
    tile_detail,
    tileset_resref,
)
from .area_scene_model import (
    object_colour as scene_object_colour,
    tile_colour as scene_tile_colour,
)
from .conversation_editor import ConversationEditorPanel
from .gff_editor import GFFEditorPanel
from .property_editor import PropertyEditorPanel
from .text_editor import TextEditorPanel
from .twoda_editor import TwoDAEditorPanel
from .gff_tree import populate_gff_tree
from .strrefs import StrRefResolver
from .tile_textures import TileTextureCache
from .viewer_registry import ViewerRegistry, arrange_viewer_pages


def _mono_font():
    return wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)


def _pil_to_wx_image(image):
    rgba = image.convert('RGBA')
    wx_image = wx.Image(*rgba.size)
    wx_image.SetDataRGBA(rgba.tobytes())
    return wx_image


def _wx_rgb(rgb):
    return wx.Colour(*(int(round(component * 255)) for component in rgb))


def hex_dump(data, limit=65536):
    data = bytes(data[:limit])
    lines = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        hex_part = ' '.join('{:02X}'.format(byte) for byte in chunk)
        ascii_part = ''.join(chr(byte) if 32 <= byte < 127 else '.' for byte in chunk)
        lines.append('{:08X}  {:<47}  {}'.format(offset, hex_part, ascii_part))
    return '\n'.join(lines)


class InfoPanel(wx.Panel):
    def __init__(self, parent, entry):
        super().__init__(parent)
        sizer = wx.FlexGridSizer(cols=2, vgap=6, hgap=14)
        sizer.AddGrowableCol(1, 1)
        fields = [
            ('Name', entry.name),
            ('ResRef', entry.resref or '(empty)'),
            ('Type', '{} ({})'.format(entry.ext, entry.type_id)),
            ('Size', '{} bytes'.format(entry.size)),
            ('Source', entry.source),
        ]
        for label, value in fields:
            caption = wx.StaticText(self, -1, label + ':')
            caption.SetFont(caption.GetFont().Bold())
            sizer.Add(caption, 0, wx.ALIGN_RIGHT | wx.ALIGN_TOP)
            sizer.Add(wx.StaticText(self, -1, str(value)), 1, wx.EXPAND)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(sizer, 0, wx.EXPAND | wx.ALL, 12)
        self.SetSizer(outer)


class TextViewer(TextEditorPanel):
    """Editable text / NWScript editor (read-only when no editable workspace is attached)."""

    def __init__(self, parent, text, entry=None, workspace=None, resources=None):
        super().__init__(parent, text, entry=entry, workspace=workspace, resources=resources)


class HexViewer(wx.Panel):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.text = wx.TextCtrl(
            self, -1, '',
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
        )
        self.text.SetFont(_mono_font())
        self.text.SetValue(hex_dump(data))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 1, wx.EXPAND)
        self.SetSizer(sizer)


class MessageViewer(wx.Panel):
    """Read-only message shown when a viewer cannot be constructed."""

    def __init__(self, parent, message):
        super().__init__(parent)
        label = wx.StaticText(self, -1, message)
        label.Wrap(420)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(label, 0, wx.ALL, 12)
        self.SetSizer(sizer)


class GridViewer(TwoDAEditorPanel):
    """Editable 2DA grid (read-only when no editable workspace is attached)."""

    def __init__(self, parent, parsed, entry=None, workspace=None):
        super().__init__(parent, parsed, entry=entry, workspace=workspace)


class GFFViewer(GFFEditorPanel):
    """Editable GFF tree + inspector (read-only when no editable workspace is attached)."""

    def __init__(self, parent, parsed, resolver=None, entry=None, workspace=None):
        super().__init__(
            parent, parsed, resolver=resolver, entry=entry, workspace=workspace,
        )


class ConversationViewer(ConversationEditorPanel):
    """Editable DLG conversation tree (read-only when no editable workspace is attached)."""

    def __init__(self, parent, model, gff=None, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
        super().__init__(
            parent, model, gff=gff, resolver=resolver, entry=entry, workspace=workspace,
            resources=resources, on_open_resource=on_open_resource,
        )


# DEPRECATED (may be used for debug): Properties tab is no longer shown in the UI
# because it duplicates the GFF tree view.
class PropertyViewer(PropertyEditorPanel):
    """DEPRECATED (may be used for debug): editable semantic property grid."""

    def __init__(self, parent, rows, gff=None, resolver=None, entry=None, workspace=None):
        super().__init__(
            parent, rows, gff=gff, resolver=resolver, entry=entry, workspace=workspace,
        )


class ImageViewer(wx.ScrolledWindow):
    def __init__(self, parent, image):
        super().__init__(parent)
        self.SetScrollRate(10, 10)
        self.bitmap = wx.StaticBitmap(self, -1)
        self.image = self._to_wx_image(image)
        self.Bind(wx.EVT_SIZE, self.on_size)
        self._render()

    @staticmethod
    def _to_wx_image(pil_image):
        return _pil_to_wx_image(pil_image)

    def on_size(self, event):
        self._render()
        event.Skip()

    def _render(self):
        width, height = self.image.GetSize()
        if width <= 0 or height <= 0:
            return
        client_width, client_height = self.GetClientSize()
        if client_width < 20 or client_height < 20:
            client_width, client_height = 800, 600
        scale = min(1.0, (client_width - 20) / width, (client_height - 20) / height)
        target_width = max(1, int(width * scale))
        target_height = max(1, int(height * scale))
        quality = getattr(wx, 'IMAGE_QUALITY_HIGH', wx.IMAGE_QUALITY_BICUBIC)
        scaled = self.image.Scale(target_width, target_height, quality)
        self.bitmap.SetBitmap(scaled.ConvertToBitmap())
        self.SetVirtualSize((target_width, target_height))
        self.Layout()


class AreaMapViewer(wx.Panel):
    """Read-only 2D top-down map of an ARE/GIT pair.

    The whole grid is fitted into the available area. Tiles without a loaded
    TGA are drawn as a colour grid derived deterministically from ``Tile_ID``;
    tiles with textures use the matching ``Imagemap2D`` from the tileset,
    rotated by ``Tile_Orientation``. Clicking a tile or object opens a
    read-only detail pane, mirroring :class:`ConversationViewer`.
    """

    MIN_DETAIL_HEIGHT = 80
    MAX_DETAIL_HEIGHT = 180
    ZOOM_STEP = 1.25
    MAX_ZOOM = 16.0
    # Experimental and empirical: mirror the whole 2D map horizontally. This
    # affects tile placement and object positions, not the individual tile
    # bitmaps (those come from TileTextureCache.rotated()). We do not yet
    # understand why the 2D view needs X reversed, but with it the 2D and 3D
    # views visibly agree on where every tile sits, so keep it documented
    # rather than pretending this is a known game convention.
    MIRROR_X = True

    def __init__(self, parent, model, resources=None, are_gff=None, git_gff=None,
                 are_key=None, git_key=None, workspace=None, resolver=None):
        super().__init__(parent)
        self.model = model
        self.resources = resources
        self.are_gff = are_gff
        self.git_gff = git_gff
        self.are_key = are_key
        self.git_key = git_key
        self.workspace = workspace
        self.resolver = resolver
        self.textures = TileTextureCache(resources)
        self._scaled = {}
        self._selection = None
        self.zoom = 1.0
        self._base_cell = None
        self._pan_start = None
        self._drag_obj_index = None
        self._show_walkmesh = False
        self._walkmesh_tris = None

        self.canvas = wx.ScrolledWindow(
            self, -1, style=wx.HSCROLL | wx.VSCROLL,
        )
        self.canvas.SetScrollRate(1, 1)
        self.canvas.SetBackgroundColour(wx.Colour(24, 24, 28))
        self.detail = wx.TextCtrl(
            self, -1,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
        )
        self.detail.SetMinSize((-1, self.MIN_DETAIL_HEIGHT))
        self.detail.SetBackgroundColour(self.GetBackgroundColour())
        self.detail.Hide()

        self.zoom_out = wx.Button(self, -1, 'Zoom -')
        self.zoom_in = wx.Button(self, -1, 'Zoom +')
        self.zoom_fit = wx.Button(self, -1, 'Zoom to fit')
        self.walkmesh_btn = wx.ToggleButton(self, -1, 'Walkmesh', style=wx.BU_EXACTFIT)
        self.walkmesh_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_walkmesh)
        self.zoom_label = wx.StaticText(self, -1, '100%')
        self.zoom_label.SetMinSize((60, -1))
        zoom_sizer = wx.BoxSizer(wx.HORIZONTAL)
        zoom_sizer.Add(self.zoom_out, 0, wx.ALL, 2)
        zoom_sizer.Add(self.zoom_in, 0, wx.ALL, 2)
        zoom_sizer.Add(self.zoom_fit, 0, wx.ALL, 2)
        zoom_sizer.Add(self.walkmesh_btn, 0, wx.ALL, 2)

        self._edit_buttons = {}
        if self.can_edit_git or self.can_edit_are:
            zoom_sizer.AddSpacer(10)
            for key, label, handler in (
                ('rot_obj', 'Rotate +45°', self._on_rotate_selected_object),
                ('del_obj', 'Delete Obj', self._on_delete_selected_object),
                ('rot_tile', 'Rotate Tile', self._on_rotate_selected_tile),
                ('tile_up', 'Height +1', lambda _e: self._on_adjust_tile_height(1)),
                ('tile_dn', 'Height -1', lambda _e: self._on_adjust_tile_height(-1)),
            ):
                btn = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
                btn.Bind(wx.EVT_BUTTON, handler)
                zoom_sizer.Add(btn, 0, wx.ALL, 2)
                self._edit_buttons[key] = btn

        zoom_sizer.AddStretchSpacer(1)
        zoom_sizer.Add(self.zoom_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 4)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(zoom_sizer, 0, wx.EXPAND)
        sizer.Add(self.canvas, 1, wx.EXPAND)
        self._detail_item = sizer.Add(
            self.detail, 0, wx.EXPAND | wx.TOP, 4,
        )
        self.SetSizer(sizer)
        self._detail_item.Show(False)

        self.canvas.Bind(wx.EVT_PAINT, self.on_paint)
        self.canvas.Bind(wx.EVT_SIZE, self.on_size)
        self.canvas.Bind(wx.EVT_LEFT_DOWN, self.on_click)
        self.canvas.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.canvas.Bind(wx.EVT_MIDDLE_DOWN, self.on_pan_start)
        self.canvas.Bind(wx.EVT_MOTION, self.on_pan_move)
        self.canvas.Bind(wx.EVT_MIDDLE_UP, self.on_pan_end)
        self.canvas.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self._on_capture_lost)
        self.zoom_out.Bind(wx.EVT_BUTTON, self.on_zoom_out)
        self.zoom_in.Bind(wx.EVT_BUTTON, self.on_zoom_in)
        self.zoom_fit.Bind(wx.EVT_BUTTON, self.on_zoom_fit)
        self._update_zoom_ui()
        self._update_edit_buttons()

        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)

    @property
    def can_edit_git(self):
        return bool(
            self.workspace is not None
            and self.git_gff is not None
            and self.git_key is not None
            and self.workspace.get_document(self.git_key) is not None
        )

    @property
    def can_edit_are(self):
        return bool(
            self.workspace is not None
            and self.are_gff is not None
            and self.are_key is not None
            and self.workspace.get_document(self.are_key) is not None
        )

    def editable_keys(self):
        return [k for k in (self.are_key, self.git_key) if k is not None]

    # Image loading is intentionally lazy: game data may be attached after the
    # module was opened, and only visible tiles need a bitmap.
    def _source_image(self, resref):
        return self.textures.get(resref)

    def _rotated_image(self, resref, orientation):
        return self.textures.rotated(resref, orientation)

    def _bitmap(self, resref, orientation, size):
        if not resref or size <= 0:
            return None
        key = (resref, orientation, size)
        if key in self._scaled:
            return self._scaled[key]
        image = self._rotated_image(resref, orientation)
        bitmap = None
        if image is not None:
            bitmap = _pil_to_wx_image(image).Scale(size, size).ConvertToBitmap()
        self._scaled[key] = bitmap
        return bitmap

    @staticmethod
    def _tile_colour(tile_id):
        return _wx_rgb(scene_tile_colour(tile_id))

    def _display_tile_x(self, tile_x):
        """Column where model column *tile_x* is drawn in the 2D map.

        Empirical mirror: ``width - 1 - tile_x``. The reason it is required is
        not understood; it is here because it makes 2D tile placement match
        the 3D scene.
        """
        if not self.MIRROR_X:
            return tile_x
        return self.model.width - 1 - int(tile_x)

    def _model_tile_x(self, display_x):
        """Inverse of :meth:`_display_tile_x` for hit-testing.

        Mirrors back into model coordinates so clicking a displayed tile still
        reports the tile the 3D view shows at that position.
        """
        if not self.MIRROR_X:
            return display_x
        return self.model.width - 1 - int(display_x)

    def _display_world_x(self, world_x):
        """World X mapped into the horizontally mirrored 2D view.

        Same unexplained mirror as the tile grid, applied to continuous object
        positions so objects stay aligned with their tiles.
        """
        if not self.MIRROR_X:
            return world_x
        return self.model.width * TILE_SIZE - float(world_x)

    def _fit_cell(self, width, height):
        """Pixel size of one tile when the whole map is fitted into the view."""
        if self.model.is_empty or width <= 0 or height <= 0:
            return 1.0
        return max(
            1.0, min(width / self.model.width, height / self.model.height),
        )

    def _metrics(self, width=None, height=None):
        """Return ``(cell, offset_x, offset_y)`` in unscrolled canvas space."""
        if width is None or height is None:
            width, height = self.canvas.GetClientSize()
        if self.model.is_empty or width <= 0 or height <= 0:
            return 1.0, 0, 0
        # Keep the fitted tile size stable across canvas resizes (e.g. when
        # the detail pane opens), otherwise a zoomed map would silently
        # rescale and lose the panned position.
        if self._base_cell is None:
            self._base_cell = self._fit_cell(width, height)
        cell = self._base_cell * self.zoom
        map_width = int(math.ceil(cell * self.model.width))
        map_height = int(math.ceil(cell * self.model.height))
        # A small map is centred; a zoomed map starts at the virtual origin
        # and is reached with the scrollbars or middle-button panning.
        offset_x = max(0, (width - map_width) // 2)
        offset_y = max(0, (height - map_height) // 2)
        return cell, offset_x, offset_y

    def _update_scrollbars(self):
        width, height = self.canvas.GetClientSize()
        if self.model.is_empty or width <= 0 or height <= 0:
            self.canvas.SetScrollbars(1, 1, 0, 0)
            return
        # SetScrollbars resets the view start. This is called whenever the
        # detail pane changes the canvas size, so restore the current position
        # (clamped to the new range) instead of jumping to the top left.
        start_x, start_y = self._view_start()
        cell, offset_x, offset_y = self._metrics(width, height)
        virtual_width = max(
            width, offset_x + int(math.ceil(cell * self.model.width)),
        )
        virtual_height = max(
            height, offset_y + int(math.ceil(cell * self.model.height)),
        )
        size = self.canvas.GetVirtualSize()
        current = (
            (size[0], size[1]) if isinstance(size, tuple)
            else (size.GetWidth(), size.GetHeight())
        )
        # Re-applying identical scrollbars resets the view start. Showing the
        # detail pane changes the canvas size but usually not the virtual map
        # size, so leave the scrollbars alone in that case.
        if current == (virtual_width, virtual_height):
            return
        self.canvas.SetScrollbars(1, 1, virtual_width, virtual_height)
        self.canvas.Scroll(
            min(start_x, max(0, virtual_width - width)),
            min(start_y, max(0, virtual_height - height)),
        )

    def _update_zoom_ui(self):
        ready = not self.model.is_empty
        self.zoom_out.Enable(ready and self.zoom > 1.0)
        self.zoom_in.Enable(ready and self.zoom < self.MAX_ZOOM)
        self.zoom_fit.Enable(ready)
        self.zoom_label.SetLabel('{}%'.format(int(round(self.zoom * 100))))

    def _view_start(self):
        start = self.canvas.GetViewStart()
        if isinstance(start, tuple):
            return start
        return (start.x, start.y)

    def _view_center_model(self):
        width, height = self.canvas.GetClientSize()
        if self.model.is_empty or width <= 0 or height <= 0:
            return None, None
        start_x, start_y = self._view_start()
        cell, offset_x, offset_y = self._metrics(width, height)
        return (
            (start_x + width / 2 - offset_x) / cell,
            (start_y + height / 2 - offset_y) / cell,
        )

    def _set_zoom(self, zoom):
        zoom = min(self.MAX_ZOOM, max(1.0, zoom))
        if zoom == self.zoom:
            return
        center_x, center_y = self._view_center_model()
        width, height = self.canvas.GetClientSize()
        self._base_cell = self._fit_cell(width, height)
        self.zoom = zoom
        self._update_scrollbars()
        if center_x is not None:
            width, height = self.canvas.GetClientSize()
            cell, offset_x, offset_y = self._metrics(width, height)
            self.canvas.Scroll(
                max(0, int(offset_x + center_x * cell - width / 2)),
                max(0, int(offset_y + center_y * cell - height / 2)),
            )
        self._update_zoom_ui()
        self.canvas.Refresh()

    def on_zoom_in(self, event):
        self._set_zoom(self.zoom * self.ZOOM_STEP)

    def on_zoom_out(self, event):
        # Zoom 1 means "fit", so the map can never become smaller than the view.
        self._set_zoom(self.zoom / self.ZOOM_STEP)

    def on_zoom_fit(self, event):
        self.zoom = 1.0
        self._base_cell = self._fit_cell(*self.canvas.GetClientSize())
        self._update_scrollbars()
        self.canvas.Scroll(0, 0)
        self._update_zoom_ui()
        self.canvas.Refresh()

    def on_pan_start(self, event):
        position = event.GetPosition()
        start_x, start_y = self._view_start()
        self._pan_start = (position.x, position.y, start_x, start_y)
        if self.canvas.IsShownOnScreen() and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE'):
            self.canvas.CaptureMouse()

    def on_pan_move(self, event):
        if self._pan_start and event.Dragging() and event.MiddleIsDown():
            pos = event.GetPosition()
            _, _, start_x, start_y = self._pan_start
            self.canvas.Scroll(
                start_x - (pos.x - self._pan_start[0]),
                start_y - (pos.y - self._pan_start[1]),
            )

    def on_pan_end(self, event):
        if self._pan_start and self.canvas.HasCapture():
            self.canvas.ReleaseMouse()
        self._pan_start = None

    def _on_capture_lost(self, event):
        self._pan_start = None

    def _draw_tiles(self, dc, cell, offset_x, offset_y):
        size = max(1, int(round(cell)))
        for y in range(self.model.height):
            for x in range(self.model.width):
                index = y * self.model.width + x
                tile = (
                    self.model.tiles[index]
                    if index < len(self.model.tiles) else None
                )
                # Empirical X mirror; see MIRROR_X. Why the 2D view needs it
                # is unknown, but it matches the 3D tile arrangement.
                left = offset_x + self._display_tile_x(x) * size
                top = offset_y + y * size
                bitmap = self._bitmap(
                    tile.image_resref, tile.orientation, size,
                ) if tile and tile.image_resref else None
                if bitmap is not None:
                    dc.DrawBitmap(bitmap, left, top, False)
                    dc.SetBrush(wx.TRANSPARENT_BRUSH)
                    dc.SetPen(wx.Pen(wx.Colour(18, 18, 22), 1))
                    dc.DrawRectangle(left, top, size, size)
                else:
                    tile_id = tile.tile_id if tile else -1
                    dc.SetBrush(wx.Brush(self._tile_colour(tile_id)))
                    dc.SetPen(wx.Pen(wx.Colour(16, 16, 20), 1))
                    dc.DrawRectangle(left, top, size, size)
                    if size >= 28:
                        dc.SetTextForeground(wx.Colour(220, 220, 230))
                        dc.DrawText(str(tile_id), left + 3, top + 3)

    def _object_radius(self, cell):
        return max(3, min(8, int(cell / 3)))

    def _object_position(self, obj, cell, offset_x, offset_y):
        # Keep objects under the empirically mirrored tile grid. The reason
        # the mirror helps is still unknown; see MIRROR_X.
        return (
            offset_x + self._display_world_x(obj.x) / TILE_SIZE * cell,
            offset_y + obj.y / TILE_SIZE * cell,
        )

    def _on_toggle_walkmesh(self, _event):
        self._show_walkmesh = bool(self.walkmesh_btn.GetValue())
        if self._show_walkmesh and self._walkmesh_tris is None:
            from neveredit.file.WalkmeshFile import build_area_walkmesh
            self._walkmesh_tris = build_area_walkmesh(self.model, self.resources)
        self.canvas.Refresh()

    def _draw_walkmesh_2d(self, dc, cell, offset_x, offset_y):
        if not self._show_walkmesh or not self._walkmesh_tris:
            return
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        walk_pen = wx.Pen(wx.Colour(50, 220, 90), 1)
        block_pen = wx.Pen(wx.Colour(235, 65, 65), 1)
        for tri in self._walkmesh_tris:
            dc.SetPen(walk_pen if tri.walkable else block_pen)
            pts = [
                wx.Point(
                    int(round(offset_x + self._display_world_x(v[0]) / TILE_SIZE * cell)),
                    int(round(offset_y + v[1] / TILE_SIZE * cell)),
                )
                for v in (tri.v0, tri.v1, tri.v2)
            ]
            dc.DrawPolygon(pts)

    def _draw_objects(self, dc, cell, offset_x, offset_y):
        self._draw_walkmesh_2d(dc, cell, offset_x, offset_y)
        radius = self._object_radius(cell)
        for obj in self.model.objects:
            px, py = self._object_position(obj, cell, offset_x, offset_y)
            dc.SetBrush(wx.Brush(_wx_rgb(scene_object_colour(obj.kind))))
            dc.SetPen(wx.Pen(wx.Colour(10, 10, 14), 1))
            dc.DrawCircle(int(round(px)), int(round(py)), radius)

    def _draw_selection(self, dc, cell, offset_x, offset_y):
        if not self._selection:
            return
        kind, value = self._selection
        size = max(1, int(round(cell)))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        dc.SetPen(wx.Pen(wx.Colour(255, 255, 255), 2))
        if kind == 'tile':
            x, y = value
            dc.DrawRectangle(
                offset_x + self._display_tile_x(x) * size,
                offset_y + y * size, size, size,
            )
        elif kind == 'object' and value < len(self.model.objects):
            obj = self.model.objects[value]
            px, py = self._object_position(obj, cell, offset_x, offset_y)
            radius = self._object_radius(cell) + 3
            dc.DrawCircle(int(round(px)), int(round(py)), radius)

    def on_paint(self, event):
        dc = wx.BufferedPaintDC(self.canvas)
        self.canvas.PrepareDC(dc)
        dc.Clear()
        if self.model.is_empty:
            dc.SetTextForeground(wx.Colour(150, 150, 160))
            dc.DrawText('No area geometry available.', 12, 12)
            return
        cell, offset_x, offset_y = self._metrics()
        self._draw_tiles(dc, cell, offset_x, offset_y)
        self._draw_objects(dc, cell, offset_x, offset_y)
        self._draw_selection(dc, cell, offset_x, offset_y)

    def on_size(self, event):
        width, height = self.canvas.GetClientSize()
        # While fitted, adapt to a resized window; while zoomed, keep the
        # scale so panning survives layout changes such as the detail pane.
        if self._base_cell is None or self.zoom == 1.0:
            self._base_cell = self._fit_cell(width, height)
        self._update_scrollbars()
        self.canvas.Refresh()
        event.Skip()

    def _find_object(self, mouse_x, mouse_y, cell, offset_x, offset_y):
        best = None
        best_distance = None
        tolerance = self._object_radius(cell) + 4
        for index, obj in enumerate(self.model.objects):
            px, py = self._object_position(obj, cell, offset_x, offset_y)
            distance = ((mouse_x - px) ** 2 + (mouse_y - py) ** 2) ** 0.5
            if distance <= tolerance and (best_distance is None or distance < best_distance):
                best = index
                best_distance = distance
        return best

    def on_click(self, event):
        position = self.canvas.CalcUnscrolledPosition(event.GetPosition())
        cell, offset_x, offset_y = self._metrics()
        obj_index = self._find_object(
            position.x, position.y, cell, offset_x, offset_y,
        )
        if obj_index is not None:
            self._selection = ('object', obj_index)
            self._show_detail(object_detail(self.model.objects[obj_index]))
            if self.can_edit_git:
                self._drag_obj_index = obj_index
        else:
            self._drag_obj_index = None
            size = max(1, int(round(cell)))
            display_x = int((position.x - offset_x) // size)
            tile_x = self._model_tile_x(display_x)
            tile_y = int((position.y - offset_y) // size)
            if 0 <= tile_x < self.model.width and 0 <= tile_y < self.model.height:
                self._selection = ('tile', (tile_x, tile_y))
                self._show_detail(tile_detail(self.model, tile_x, tile_y))
            else:
                self._selection = None
                self._hide_detail()
        self._update_edit_buttons()
        self.canvas.Refresh()
        event.Skip()

    def _canvas_to_world(self, pos_x, pos_y):
        cell, offset_x, offset_y = self._metrics()
        if cell <= 0:
            return 0.0, 0.0
        disp_world_x = (pos_x - offset_x) / cell * TILE_SIZE
        world_x = (self.model.width * TILE_SIZE - disp_world_x) if self.MIRROR_X else disp_world_x
        world_y = (pos_y - offset_y) / cell * TILE_SIZE
        return world_x, world_y

    def _on_left_up(self, event):
        if self._drag_obj_index is not None and self.can_edit_git:
            idx = self._drag_obj_index
            self._drag_obj_index = None
            if 0 <= idx < len(self.model.objects):
                position = self.canvas.CalcUnscrolledPosition(event.GetPosition())
                wx_pos, wy_pos = self._canvas_to_world(position.x, position.y)
                obj = self.model.objects[idx]
                if abs(wx_pos - obj.x) > 0.05 or abs(wy_pos - obj.y) > 0.05:
                    self.move_object(idx, wx_pos, wy_pos)
        event.Skip()

    def _update_edit_buttons(self):
        if not self._edit_buttons:
            return
        is_obj = self._selection is not None and self._selection[0] == 'object'
        is_tile = self._selection is not None and self._selection[0] == 'tile'
        self._edit_buttons['rot_obj'].Enable(self.can_edit_git and is_obj)
        self._edit_buttons['del_obj'].Enable(self.can_edit_git and is_obj)
        self._edit_buttons['rot_tile'].Enable(self.can_edit_are and is_tile)
        self._edit_buttons['tile_up'].Enable(self.can_edit_are and is_tile)
        self._edit_buttons['tile_dn'].Enable(self.can_edit_are and is_tile)

    def move_object(self, obj_index, new_x, new_y, new_z=None):
        if not self.can_edit_git or not (0 <= obj_index < len(self.model.objects)):
            return False
        obj = self.model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = MoveAreaObjectCommand(
            self.git_gff, obj.list_name, obj.list_index, new_x, new_y, new_z,
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def rotate_object(self, obj_index, new_bearing_deg):
        if not self.can_edit_git or not (0 <= obj_index < len(self.model.objects)):
            return False
        obj = self.model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = RotateAreaObjectCommand(
            self.git_gff, obj.list_name, obj.list_index, new_bearing_deg,
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def delete_object(self, obj_index):
        if not self.can_edit_git or not (0 <= obj_index < len(self.model.objects)):
            return False
        obj = self.model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = DeleteAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index)
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def edit_tile(self, tile_x, tile_y, tile_id=None, orientation=None, height=None):
        if not self.can_edit_are:
            return False
        index = tile_y * self.model.width + tile_x
        if not (0 <= index < len(self.model.tiles)):
            return False
        cmd = EditAreaTileCommand(
            self.are_gff, index, tile_id=tile_id, orientation=orientation, height=height,
        )
        self.workspace.execute_command(self.are_key, cmd, source=self)
        return True

    def _on_rotate_selected_object(self, _event):
        if self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.model.objects):
                self.rotate_object(idx, (self.model.objects[idx].bearing + 45.0) % 360.0)

    def _on_delete_selected_object(self, _event):
        if self._selection and self._selection[0] == 'object':
            self.delete_object(self._selection[1])

    def _on_rotate_selected_tile(self, _event):
        if self._selection and self._selection[0] == 'tile':
            tx, ty = self._selection[1]
            idx = ty * self.model.width + tx
            if 0 <= idx < len(self.model.tiles):
                self.edit_tile(tx, ty, orientation=(self.model.tiles[idx].orientation + 1) % 4)

    def _on_adjust_tile_height(self, delta):
        if self._selection and self._selection[0] == 'tile':
            tx, ty = self._selection[1]
            idx = ty * self.model.width + tx
            if 0 <= idx < len(self.model.tiles):
                self.edit_tile(tx, ty, height=self.model.tiles[idx].height + delta)

    def active_editable_keys(self):
        """Return the workspace document keys edited by the currently visible tab."""
        sel = self.GetSelection()
        if sel != wx.NOT_FOUND:
            page = self.GetPage(sel)
            getter = getattr(page, 'editable_keys', None)
            if callable(getter):
                keys = list(getter())
                if keys:
                    return keys
        if self.current_entry is not None:
            return [self.current_entry.key]
        return []

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            canvas = getattr(self, 'canvas', None)
            if canvas is not None:
                try:
                    while canvas.HasCapture():
                        canvas.ReleaseMouse()
                except Exception:
                    pass
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if event.key not in (self.are_key, self.git_key) or event.key is None:
            return
        if event.kind not in ('document_changed', 'reverted'):
            return
        if event.kind == 'reverted':
            if event.key == self.are_key:
                doc = self.workspace.get_document(self.are_key)
                if doc is not None:
                    self.are_gff = doc.model
            elif event.key == self.git_key:
                doc = self.workspace.get_document(self.git_key)
                if doc is not None:
                    self.git_gff = doc.model
        if self.are_gff is None:
            return
        from .object_models import ObjectModelResolver
        tileset = (
            self.resources.get_tileset(tileset_resref(self.are_gff))
            if self.resources is not None else None
        )
        self.model = build_area_map_model(
            self.are_gff, self.git_gff, tileset,
            name=self.model.name, resref=self.model.resref,
            resolver=self.resolver,
            object_models=ObjectModelResolver(self.resources) if self.resources is not None else None,
        )
        if self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.model.objects):
                self._show_detail(object_detail(self.model.objects[idx]))
            else:
                self._selection = None
                self._hide_detail()
        elif self._selection and self._selection[0] == 'tile':
            tx, ty = self._selection[1]
            self._show_detail(tile_detail(self.model, tx, ty))
        self._update_edit_buttons()
        self.canvas.Refresh()

    def _set_detail_height(self, text):
        width = self.detail.GetClientSize().GetWidth()
        if width <= 0:
            width = max(self.GetClientSize().GetWidth() - 20, 300)
        dc = wx.ClientDC(self.detail)
        dc.SetFont(self.detail.GetFont())
        wrapped = wordwrap(text, max(width - 12, 120), dc)
        height = dc.GetMultiLineTextExtent(wrapped).GetHeight() + 20
        height = min(
            max(height, self.MIN_DETAIL_HEIGHT), self.MAX_DETAIL_HEIGHT,
        )
        self.detail.SetMinSize((-1, height))

    def _show_detail(self, text):
        self.detail.SetValue(text)
        self.detail.SetInsertionPoint(0)
        self._set_detail_height(text)
        self.detail.Show()
        self._detail_item.Show(True)
        self.Layout()

    def _hide_detail(self):
        if self.detail.IsShown():
            self.detail.Hide()
            self._detail_item.Show(False)
            self.Layout()


def release_mouse_capture_for(root_window):
    """Release wx mouse capture if held by *root_window* or any descendant.

    wxWidgets asserts (and can segfault) if a window is destroyed while it is
    still in the mouse capture stack. Calling this before ``DeletePage`` avoids
    crashes when an async load finishes while the user is dragging/orbiting.
    """
    if root_window is None:
        return False
    try:
        captured = wx.Window.GetCapture()
    except Exception:
        return False
    if captured is None:
        return False
    win = captured
    belongs = False
    while win is not None:
        if win is root_window:
            belongs = True
            break
        try:
            win = win.GetParent()
        except Exception:
            break
    if not belongs:
        return False
    released = False
    try:
        while captured.HasCapture():
            captured.ReleaseMouse()
            released = True
    except Exception:
        pass
    return released


class ViewerNotebook(wx.Notebook):
    def __init__(self, parent, registry=None, strrefs=None, resources=None, on_open_resource=None):
        super().__init__(parent, -1)
        self.strrefs = strrefs or StrRefResolver()
        # Injectable so tests and future specialized viewers can customize
        # dispatch without touching this widget.
        self.registry = registry or ViewerRegistry(
            self.strrefs, resources, on_open_resource=on_open_resource,
        )
        if registry is not None:
            if strrefs is not None:
                self.strrefs = strrefs
                self.registry.strrefs = strrefs
            else:
                self.strrefs = getattr(self.registry, 'strrefs', self.strrefs)
            if resources is not None:
                self.registry.resources = resources
        self.current_entry = None
        self._current_parsed = None
        self._stale_titles = set()
        self._rebuilding = False
        self._workspace = getattr(self.registry.resources, 'workspace', None)
        if self._workspace is not None:
            self._workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._on_page_changed)

    def active_editable_keys(self):
        """Return the workspace document keys edited by the currently visible tab."""
        sel = self.GetSelection()
        if sel != wx.NOT_FOUND:
            page = self.GetPage(sel)
            getter = getattr(page, 'editable_keys', None)
            if callable(getter):
                keys = list(getter())
                if keys:
                    return keys
        if self.current_entry is not None:
            return [self.current_entry.key]
        return []

    def _on_destroy(self, event):
        if event.GetEventObject() is self and self._workspace is not None:
            self._workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if self.current_entry is None or event.key != self.current_entry.key:
            return
        if event.kind not in ('document_changed', 'reverted'):
            return
        if event.kind == 'reverted' and self._workspace is not None:
            doc = self._workspace.get_document(self.current_entry.key)
            if doc is not None:
                self._current_parsed = doc.model
        active_idx = self.GetSelection()
        active_page = self.GetPage(active_idx) if active_idx != wx.NOT_FOUND else None
        for idx in range(self.GetPageCount()):
            page = self.GetPage(idx)
            if event.source is not None and page is event.source:
                continue
            if page is active_page and event.kind == 'document_changed' and event.source is active_page:
                continue
            self._stale_titles.add(self.GetPageText(idx))

    def _on_page_changed(self, event):
        if event.GetEventObject() is not self:
            event.Skip()
            return
        if self._rebuilding or self.current_entry is None:
            event.Skip()
            return
        idx = event.GetSelection()
        if idx == wx.NOT_FOUND or not (0 <= idx < self.GetPageCount()):
            event.Skip()
            return
        title = self.GetPageText(idx)
        if title in self._stale_titles:
            self._stale_titles.clear()
            self._rebuild_preserving_tab(title)
        event.Skip()

    def _rebuild_preserving_tab(self, preferred_title):
        entry = self.current_entry
        parsed = self._current_parsed
        if entry is None:
            return
        self._rebuilding = True
        try:
            self.show_entry(entry, parsed)
            for idx in range(self.GetPageCount()):
                if self.GetPageText(idx) == preferred_title:
                    self.SetSelection(idx)
                    break
        finally:
            self._rebuilding = False

    def set_strrefs(self, resolver):
        """Update the resolver used by current and future viewer pages."""
        self.strrefs = resolver or StrRefResolver()
        self.registry.strrefs = self.strrefs

    def clear(self):
        release_mouse_capture_for(self)
        while self.GetPageCount():
            release_mouse_capture_for(self.GetPage(0))
            self.DeletePage(0)
        self.current_entry = None
        self._current_parsed = None
        self._stale_titles.clear()

    def show_entry(self, entry, parsed, area_payload=None, creature_payload=None):
        self.clear()
        self.current_entry = entry

        if (self._workspace is not None
                and self._workspace.is_editable(entry)
                and self.registry.resources is not None):
            doc = self._workspace.get_document(entry.key)
            if doc is None:
                raw = self.registry.resources.read_bytes(entry)
                doc = self._workspace.open_document(entry, raw)
            if doc is not None:
                parsed = doc.model

        self._current_parsed = parsed

        if creature_payload is not None:
            pages = self.registry.create_pages(
                self, entry, parsed,
                area_payload=area_payload,
                creature_payload=creature_payload,
            )
        else:
            pages = self.registry.create_pages(
                self, entry, parsed, area_payload=area_payload,
            )
        context_pages, hex_pages = arrange_viewer_pages(pages)
        for page in context_pages:
            self.AddPage(page.window, page.title)
        self.AddPage(InfoPanel(self, entry), 'Info')
        for page in hex_pages:
            self.AddPage(page.window, page.title)

        self.Layout()
