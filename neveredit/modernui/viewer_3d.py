"""Read-only wx widget for the 3D area map."""

import logging
import math

import wx
import wx.glcanvas

from .area_map_model import object_detail, tile_detail
from .area_scene_model import (
    MAX_PITCH,
    SceneCamera,
    build_area_scene_model,
)
from .gl_renderer import GLRenderer
from .model_loader import ModelLoader
from .tile_textures import TileTextureCache

logger = logging.getLogger('neveredit.modernui')

MIN_DETAIL_HEIGHT = 80
MAX_DETAIL_HEIGHT = 180


class Area3DViewer(wx.Panel):
    """View-only 3D rendering of an ARE/GIT area."""

    def __init__(self, parent, model, resources=None):
        super().__init__(parent)
        self.area_model = model
        self.scene = build_area_scene_model(model)
        self.camera = SceneCamera.for_model(self.scene)
        self.textures = TileTextureCache(resources)
        self.models = ModelLoader(resources)
        self.renderer = GLRenderer(self.textures, self.models)
        self._textures_enabled = True
        self._models_enabled = True
        self._selection = None
        self._drag = None
        self._gl_ready = False
        self._fallback = None

        attribs = [
            wx.glcanvas.WX_GL_RGBA,
            wx.glcanvas.WX_GL_DOUBLEBUFFER,
            wx.glcanvas.WX_GL_DEPTH_SIZE, 24,
        ]
        self.canvas = wx.glcanvas.GLCanvas(self, -1, attribList=attribs)
        self.context = wx.glcanvas.GLContext(self.canvas)
        self.detail = wx.TextCtrl(
            self, -1,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
        )
        self.detail.SetMinSize((-1, MIN_DETAIL_HEIGHT))
        self.detail.SetBackgroundColour(self.GetBackgroundColour())
        self.detail.Hide()

        self.reset_button = wx.Button(self, -1, 'Reset view')
        self.top_button = wx.Button(self, -1, 'Top view')
        self.texture_button = wx.ToggleButton(self, -1, 'Textures')
        self.texture_button.SetValue(True)
        self.model_button = wx.ToggleButton(self, -1, 'Models')
        self.model_button.SetValue(True)
        self.hint = wx.StaticText(
            self, -1, 'LMB: orbit  MMB/RMB: pan  wheel: zoom',
        )

        toolbar = wx.BoxSizer(wx.HORIZONTAL)
        toolbar.Add(self.reset_button, 0, wx.ALL, 2)
        toolbar.Add(self.top_button, 0, wx.ALL, 2)
        toolbar.Add(self.texture_button, 0, wx.ALL, 2)
        toolbar.Add(self.model_button, 0, wx.ALL, 2)
        toolbar.AddStretchSpacer(1)
        toolbar.Add(self.hint, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 4)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(toolbar, 0, wx.EXPAND)
        sizer.Add(self.canvas, 1, wx.EXPAND)
        self._detail_item = sizer.Add(
            self.detail, 0, wx.EXPAND | wx.TOP, 4,
        )
        self.SetSizer(sizer)
        self._detail_item.Show(False)

        self._fallback = wx.StaticText(
            self, -1, '3D view is unavailable in this build.',
        )
        self._fallback.Wrap(360)
        self._fallback.Hide()
        sizer.Add(self._fallback, 0, wx.ALL, 12)

        self.canvas.Bind(wx.EVT_PAINT, self.on_paint)
        self.canvas.Bind(wx.EVT_SIZE, self.on_size)
        self.canvas.Bind(wx.EVT_ERASE_BACKGROUND, lambda event: None)
        self.canvas.Bind(wx.EVT_LEFT_DOWN, self.on_left_down)
        self.canvas.Bind(wx.EVT_LEFT_UP, self.on_left_up)
        self.canvas.Bind(wx.EVT_MIDDLE_DOWN, self.on_pan_start)
        self.canvas.Bind(wx.EVT_MIDDLE_UP, self.on_pan_end)
        self.canvas.Bind(wx.EVT_RIGHT_DOWN, self.on_right_down)
        self.canvas.Bind(wx.EVT_RIGHT_UP, self.on_pan_end)
        self.canvas.Bind(wx.EVT_MOTION, self.on_motion)
        self.canvas.Bind(wx.EVT_MOUSEWHEEL, self.on_wheel)
        self.reset_button.Bind(wx.EVT_BUTTON, self.on_reset)
        self.top_button.Bind(wx.EVT_BUTTON, self.on_top)
        self.texture_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_textures)
        self.model_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_models)
        self.Bind(wx.EVT_WINDOW_DESTROY, self.on_destroy)

    def _ensure_context(self):
        if self._gl_ready:
            try:
                self.context.SetCurrent(self.canvas)
            except Exception:
                pass
            return True
        try:
            if self.context.SetCurrent(self.canvas) is False:
                return False
        except Exception:
            logger.warning('could not make the GL context current', exc_info=True)
            return False
        try:
            self.renderer.setup()
            self._gl_ready = True
            self._fallback.Hide()
            self.Layout()
            return True
        except Exception:
            logger.warning('could not initialise OpenGL', exc_info=True)
            self._show_unavailable('3D view is unavailable in this build.')
            return False

    def _show_unavailable(self, message):
        self._fallback.SetLabel(message)
        self._fallback.Wrap(360)
        self._fallback.Show()
        self.canvas.Hide()
        self.Layout()

    def on_paint(self, event):
        if not self._ensure_context():
            event.Skip()
            return
        self.context.SetCurrent(self.canvas)
        width, height = self.canvas.GetClientSize()
        if width > 0 and height > 0:
            self.renderer.render(
                self.scene, self.camera, width, height,
                textures=self._textures_enabled,
                models=self._models_enabled,
            )
            self.canvas.SwapBuffers()
        event.Skip()

    def on_size(self, event):
        if self._gl_ready:
            try:
                self.context.SetCurrent(self.canvas)
            except Exception:
                pass
            width, height = self.canvas.GetClientSize()
            if width > 0 and height > 0:
                self.renderer.resize(width, height)
        self.canvas.Refresh()
        event.Skip()

    def on_destroy(self, event):
        if self._gl_ready:
            try:
                self.context.SetCurrent(self.canvas)
                self.renderer.destroy()
            except Exception:
                logger.debug('could not release GL resources', exc_info=True)
            self._gl_ready = False
        event.Skip()

    def on_reset(self, event):
        self.camera.fit()
        self.canvas.Refresh()
        event.Skip()

    def on_top(self, event):
        self.camera.fit()
        self.camera.yaw = 0.0
        self.camera.pitch = 85.0
        self.canvas.Refresh()
        event.Skip()

    def on_textures(self, event):
        self._textures_enabled = bool(self.texture_button.GetValue())
        self.canvas.Refresh()
        event.Skip()

    def on_models(self, event):
        self._models_enabled = bool(self.model_button.GetValue())
        self.canvas.Refresh()
        event.Skip()

    def on_wheel(self, event):
        rotation = event.GetWheelRotation()
        if rotation > 0:
            self.camera.zoom(1.0 / 1.15)
        elif rotation < 0:
            self.camera.zoom(1.15)
        self.canvas.Refresh()
        event.Skip()

    def _pan_scale(self):
        width = max(1, self.canvas.GetClientSize().GetWidth())
        return max(0.05, self.camera.distance / width * 2.0)

    def on_left_down(self, event):
        self.SetFocus()
        kind = 'pan' if event.ShiftDown() or event.AltDown() else 'orbit'
        self._drag = {
            'kind': kind,
            'start': (event.GetX(), event.GetY()),
            'last': (event.GetX(), event.GetY()),
            'moved': False,
        }
        if not self.canvas.HasCapture():
            self.canvas.CaptureMouse()
        event.Skip()

    def on_pan_start(self, event):
        self.SetFocus()
        self._drag = {
            'kind': 'pan',
            'start': (event.GetX(), event.GetY()),
            'last': (event.GetX(), event.GetY()),
            'moved': False,
        }
        if not self.canvas.HasCapture():
            self.canvas.CaptureMouse()
        event.Skip()

    def on_right_down(self, event):
        self.SetFocus()
        self._drag = {
            'kind': 'pan',
            'start': (event.GetX(), event.GetY()),
            'last': (event.GetX(), event.GetY()),
            'moved': False,
        }
        if not self.canvas.HasCapture():
            self.canvas.CaptureMouse()
        event.Skip()

    def on_motion(self, event):
        if self._drag is None:
            event.Skip()
            return
        drag = self._drag
        x, y = event.GetX(), event.GetY()
        last_x, last_y = drag['last']
        dx = x - last_x
        dy = y - last_y
        moved = drag['moved'] or abs(x - drag['start'][0]) > 3 or abs(
            y - drag['start'][1],
        ) > 3
        if drag['kind'] == 'orbit':
            self.camera.orbit(-dx * 0.4, dy * 0.4)
        else:
            scale = self._pan_scale()
            self.camera.pan(-dx * scale, dy * scale)
        drag['last'] = (x, y)
        drag['moved'] = moved
        self.canvas.Refresh()
        event.Skip()

    def on_left_up(self, event):
        drag = self._drag
        if drag is not None and drag['kind'] == 'orbit' and not drag['moved']:
            self._pick_at(drag['start'][0], drag['start'][1])
        self._finish_drag()
        event.Skip()

    def on_pan_end(self, event):
        self._finish_drag()
        event.Skip()

    def _finish_drag(self):
        if self._drag is not None:
            self._drag = None
        if self.canvas.HasCapture():
            self.canvas.ReleaseMouse()

    def _pick_at(self, x, y):
        if not self._ensure_context():
            return
        width, height = self.canvas.GetClientSize()
        hit = self.renderer.pick(
            self.scene, self.camera, x, y, width, height,
            models=self._models_enabled,
        )
        if hit is None:
            self._hide_detail()
            return
        kind, index = hit
        self._selection = (kind, index)
        if kind == 'tile':
            tile = self.scene.tiles[index]
            self._show_detail(tile_detail(self.area_model, tile.x, tile.y))
        else:
            self._show_detail(object_detail(self.scene.objects[index]))

    def _set_detail_height(self, text):
        width = self.detail.GetClientSize().GetWidth()
        if width <= 0:
            width = max(self.GetClientSize().GetWidth() - 20, 300)
        dc = wx.ClientDC(self.detail)
        dc.SetFont(self.detail.GetFont())
        from wx.lib.wordwrap import wordwrap
        wrapped = wordwrap(text, max(width - 12, 120), dc)
        height = dc.GetMultiLineTextExtent(wrapped).GetHeight() + 20
        height = min(
            max(height, MIN_DETAIL_HEIGHT), MAX_DETAIL_HEIGHT,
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


def create_area_3d_viewer(parent, model, resources=None):
    """Construct a 3D viewer, or a read-only fallback if GL is unavailable."""
    try:
        return Area3DViewer(parent, model, resources)
    except Exception as exc:
        logger.warning('could not create 3D viewer', exc_info=True)
        from .viewers import MessageViewer
        return MessageViewer(
            parent, '3D view is unavailable in this build: {}'.format(exc),
        )
