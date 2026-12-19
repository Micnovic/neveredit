"""Reusable interactive 3D model preview widget for UTC/UTI/UTP/UTD/MDL editors."""

import logging

import wx
import wx.glcanvas
from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, glClear, glClearColor,
)

from .area_scene_model import SceneCamera
from .gl_renderer import GLRenderer
from .model_loader import ModelLoader
from .tile_textures import TileTextureCache

logger = logging.getLogger('neveredit.modernui')


class ModelPreview3D(wx.Panel):
    """Compact interactive OpenGL viewport for previewing a single MDL resource."""

    def __init__(self, parent, resources=None, resref=None, size=(240, 240)):
        super().__init__(parent, size=size)
        self.resources = resources
        self._resref = None
        self._gl_ready = False
        self._drag = None
        self.camera = SceneCamera(
            target_x=0.0, target_y=0.0, target_z=0.9,
            distance=4.0, yaw=-35.0, pitch=20.0,
        )
        self.textures = TileTextureCache(resources)
        self.models = ModelLoader(resources)
        self.renderer = GLRenderer(self.textures, self.models)

        attribs = [
            wx.glcanvas.WX_GL_RGBA,
            wx.glcanvas.WX_GL_DOUBLEBUFFER,
            wx.glcanvas.WX_GL_DEPTH_SIZE, 24,
        ]
        try:
            self.canvas = wx.glcanvas.GLCanvas(self, -1, attribList=attribs)
            self.context = wx.glcanvas.GLContext(self.canvas)
            self.canvas.Bind(wx.EVT_PAINT, self._on_paint)
            self.canvas.Bind(wx.EVT_SIZE, self._on_size)
            self.canvas.Bind(wx.EVT_ERASE_BACKGROUND, lambda _e: None)
            self.canvas.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
            self.canvas.Bind(wx.EVT_LEFT_UP, self._on_left_up)
            self.canvas.Bind(wx.EVT_MOTION, self._on_motion)
            self.canvas.Bind(wx.EVT_MOUSEWHEEL, self._on_wheel)
        except Exception:
            self.canvas = None
            self.context = None

        sizer = wx.BoxSizer(wx.VERTICAL)
        if self.canvas is not None:
            sizer.Add(self.canvas, 1, wx.EXPAND)
        else:
            sizer.Add(wx.StaticText(self, -1, '3D preview unavailable'), 1, wx.ALL | wx.ALIGN_CENTER, 8)
        self.SetSizer(sizer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        if resref:
            self.set_model(resref)

    def set_model(self, resref):
        """Switch the displayed MDL resref and re-frame the camera."""
        self._resref = str(resref).strip().casefold() if resref else None
        if self.canvas is not None:
            self.canvas.Refresh()

    def _ensure_context(self):
        if self.canvas is None or self.context is None or not self.canvas.IsShownOnScreen():
            return False
        try:
            if self.context.SetCurrent(self.canvas) is False:
                return False
            if not self._gl_ready:
                self.renderer.setup()
                self._gl_ready = True
            return True
        except Exception:
            return False

    def _on_size(self, event):
        if self._gl_ready and self.canvas is not None:
            w, h = self.canvas.GetClientSize()
            if w > 0 and h > 0:
                self.context.SetCurrent(self.canvas)
                self.renderer.resize(w, h)
        event.Skip()

    def _on_paint(self, event):
        if not self._ensure_context():
            event.Skip()
            return
        w, h = self.canvas.GetClientSize()
        if w > 0 and h > 0:
            glClearColor(0.11, 0.12, 0.15, 1.0)
            glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
            self.renderer._setup_camera(self.camera, w, h)
            if self._resref:
                uploaded = self.renderer._uploaded_model(self._resref)
                if uploaded is not None:
                    self.renderer._draw_uploaded_model(uploaded, textures=True)
            self.canvas.SwapBuffers()
        event.Skip()

    def _on_left_down(self, event):
        self._drag = (event.GetX(), event.GetY())
        event.Skip()

    def _on_left_up(self, event):
        self._drag = None
        event.Skip()

    def _on_motion(self, event):
        if self._drag is not None:
            x, y = event.GetX(), event.GetY()
            dx, dy = x - self._drag[0], y - self._drag[1]
            self.camera.orbit(-dx * 0.6, dy * 0.6)
            self._drag = (x, y)
            self.canvas.Refresh()
        event.Skip()

    def _on_wheel(self, event):
        rot = event.GetWheelRotation()
        if rot > 0:
            self.camera.zoom(0.88)
        elif rot < 0:
            self.camera.zoom(1.14)
        self.canvas.Refresh()
        event.Skip()

    def _on_destroy(self, event):
        if self._gl_ready and self.canvas is not None and self.context is not None:
            try:
                self.context.SetCurrent(self.canvas)
                self.renderer.destroy()
            except Exception:
                pass
            self._gl_ready = False
        event.Skip()
