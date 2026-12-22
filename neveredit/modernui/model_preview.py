"""Reusable interactive 3D model preview widget for UTC/UTI/UTP/UTD/MDL editors."""

import logging

import numpy as np
import wx
import wx.glcanvas
from OpenGL.GL import (
    GL_BACK, GL_CCW, GL_COLOR_BUFFER_BIT, GL_CULL_FACE, GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST, GL_LESS, GL_TRUE, glClear, glClearColor, glClearDepth,
    glCullFace, glDepthFunc, glDepthMask, glDisable, glEnable, glFrontFace,
    glMultMatrixf, glPopMatrix, glPushMatrix, glViewport,
)

from .area_scene_model import SceneCamera
from .gl_renderer import GLRenderer
from .model_animation import animated_node_world_matrices
from .model_loader import ModelLoader
from .model_scene import node_world_matrices
from .tile_textures import TileTextureCache

logger = logging.getLogger('neveredit.modernui')


def list_model_animation_names(mdl):
    """Return sorted animation names from a parsed ``cleanmodels`` ``Model``."""
    anims = getattr(mdl, 'animations', None) or ()
    names = []
    for a in anims:
        nm = str(getattr(a, 'name', '') or '').strip()
        if nm:
            names.append(nm)
    return sorted(set(names))


class ModelPreview3D(wx.Panel):
    """Compact interactive OpenGL viewport for previewing a single MDL resource."""

    def __init__(self, parent, resources=None, resref=None, size=(240, 240),
                 show_anim_controls=True, textures=None, models=None):
        super().__init__(parent, size=size)
        self.resources = resources
        self._resref = None
        self._instances = None
        self._framed_resref = None
        self._gl_ready = False
        self._drag = None
        self._anim_name = None
        self._anim_obj = None
        self._anim_base_mdl = None
        self._anim_bind_inv = {}
        self._anim_time = 0.0
        self._anim_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_anim_tick, self._anim_timer)
        self.camera = SceneCamera(
            target_x=0.0, target_y=0.0, target_z=0.9,
            distance=3.2, yaw=-35.0, pitch=20.0,
            min_distance=0.35, max_distance=45.0,
        )
        self.textures = textures if textures is not None else TileTextureCache(resources)
        self.models = models if models is not None else ModelLoader(resources)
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
            if show_anim_controls:
                ctrl_row = wx.BoxSizer(wx.HORIZONTAL)
                self.anim_choice = wx.Choice(self, -1, choices=['(Bind Pose)'])
                self.anim_choice.SetSelection(0)
                self.anim_choice.Bind(wx.EVT_CHOICE, self._on_anim_selected)
                self.play_btn = wx.ToggleButton(self, -1, 'Play', style=wx.BU_EXACTFIT)
                self.play_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_play)
                ctrl_row.Add(self.anim_choice, 1, wx.EXPAND | wx.RIGHT, 4)
                ctrl_row.Add(self.play_btn, 0)
                sizer.Add(ctrl_row, 0, wx.EXPAND | wx.ALL, 2)
            else:
                self.anim_choice = None
                self.play_btn = None
        else:
            self.anim_choice = None
            self.play_btn = None
            sizer.Add(wx.StaticText(self, -1, '3D preview unavailable'), 1, wx.ALL | wx.ALIGN_CENTER, 8)
        self.SetSizer(sizer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        if resref:
            self.set_model(resref)

    def _collect_animation_names(self, resref):
        """Collect sorted animation names from *resref* and its supermodel chain."""
        if not resref or self.models is None:
            return []
        names = set()
        seen = set()
        cur = str(resref).strip().casefold()
        for _ in range(8):
            if not cur or cur == 'null' or cur in seen:
                break
            seen.add(cur)
            try:
                mdl = self.models.get(cur)
            except Exception:
                break
            if mdl is None:
                break
            names.update(list_model_animation_names(mdl))
            sup = getattr(mdl, 'super_model', None) or getattr(mdl, 'supermodel', None) or ''
            cur = str(sup).strip().casefold()
        return sorted(names)

    def set_resources(self, resources):
        """Attach a new :class:`ResourceLibrary` and reset caches."""
        self.resources = resources
        self.textures = TileTextureCache(resources)
        self.models = ModelLoader(resources)
        self.renderer = GLRenderer(self.textures, self.models)
        self.set_model(None)

    def set_model(self, resref):
        """Switch the displayed MDL resref and re-frame the camera."""
        self._resref = str(resref).strip().casefold() if resref else None
        self._instances = None
        self._framed_resref = None
        self._anim_name = None
        self._anim_obj = None
        self._anim_base_mdl = None
        self._anim_bind_inv = {}
        self._anim_time = 0.0
        if self._anim_timer.IsRunning():
            self._anim_timer.Stop()
        if self.play_btn is not None:
            self.play_btn.SetValue(False)
        if self.anim_choice is not None:
            choices = ['(Bind Pose)'] + self._collect_animation_names(self._resref)
            self.anim_choice.SetItems(choices)
            self.anim_choice.SetSelection(0)
        if self.canvas is not None:
            self.canvas.Refresh()

    def set_model_instances(self, instances):
        """Display a composite multi-part model (e.g. part-based NWN creature)."""
        items = list(instances or ())
        if not items:
            self.set_model(None)
            return
        self._instances = items
        self._resref = items[0].base_resref or items[0].resref
        self._framed_resref = None
        self._anim_name = None
        self._anim_obj = None
        self._anim_base_mdl = None
        self._anim_bind_inv = {}
        self._anim_time = 0.0
        if self._anim_timer.IsRunning():
            self._anim_timer.Stop()
        if self.play_btn is not None:
            self.play_btn.SetValue(False)
        if self.anim_choice is not None:
            choices = ['(Bind Pose)'] + self._collect_animation_names(self._resref)
            self.anim_choice.SetItems(choices)
            self.anim_choice.SetSelection(0)
        if self.canvas is not None:
            self.canvas.Refresh()

    def select_animation_by_keyword(self, keyword):
        """Select the first animation whose name contains *keyword* (case-insensitive)."""
        if self.anim_choice is None or not keyword:
            return False
        needle = str(keyword).strip().lower()
        for idx in range(1, self.anim_choice.GetCount()):
            name = self.anim_choice.GetString(idx)
            if needle in name.lower():
                self.anim_choice.SetSelection(idx)
                self._anim_name = name
                self._anim_time = 0.0
                if self.canvas is not None:
                    self.canvas.Refresh()
                return True
        return False

    def _find_animation(self, resref, anim_name):
        """Return ``(base_model, anim_obj)`` for *anim_name* along the super_model chain."""
        if not resref or not anim_name or self.models is None:
            return (None, None)
        needle = str(anim_name).strip().casefold()
        base_mdl = None
        seen = set()
        cur = str(resref).strip().casefold()
        for _ in range(8):
            if not cur or cur == 'null' or cur in seen:
                break
            seen.add(cur)
            try:
                mdl = self.models.get(cur)
            except Exception:
                break
            if mdl is None:
                break
            if base_mdl is None:
                base_mdl = mdl
            for anim in (getattr(mdl, 'animations', None) or ()):
                if str(getattr(anim, 'name', '') or '').strip().casefold() == needle:
                    return (base_mdl, anim)
            sup = getattr(mdl, 'super_model', None) or getattr(mdl, 'supermodel', None) or ''
            cur = str(sup).strip().casefold()
        return (base_mdl, None)

    def _prepare_animation(self, anim_name):
        self._anim_name = anim_name
        self._anim_time = 0.0
        self._anim_obj = None
        self._anim_base_mdl = None
        self._anim_bind_inv = {}
        if not anim_name or not self._resref:
            return
        base_mdl, anim_obj = self._find_animation(self._resref, anim_name)
        if base_mdl is not None and anim_obj is not None:
            self._anim_base_mdl = base_mdl
            self._anim_obj = anim_obj
            bind_mats = node_world_matrices(base_mdl)
            inv_map = {}
            for k, mat in bind_mats.items():
                try:
                    inv_map[k] = np.linalg.inv(mat)
                except Exception:
                    pass
            self._anim_bind_inv = inv_map

    def _on_anim_selected(self, _event=None):
        if self.anim_choice is None:
            return
        sel = self.anim_choice.GetSelection()
        name = None if sel <= 0 else self.anim_choice.GetString(sel)
        self._prepare_animation(name)
        if self.canvas is not None:
            self.canvas.Refresh()

    def _on_toggle_play(self, _event=None):
        if self.play_btn is not None and self.play_btn.GetValue():
            if not self._anim_timer.IsRunning():
                self._anim_timer.Start(33)
        else:
            if self._anim_timer.IsRunning():
                self._anim_timer.Stop()

    def _on_anim_tick(self, _event=None):
        self._anim_time += 0.033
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
                scale = float(self.canvas.GetContentScaleFactor() or 1.0)
                self.context.SetCurrent(self.canvas)
                self.renderer.resize(int(w * scale), int(h * scale))
        event.Skip()

    def _frame_uploaded_model(self, uploaded):
        if uploaded is None or self._framed_resref == self._resref:
            return
        self._framed_resref = self._resref
        cx, cy, cz = uploaded.centre
        radius = max(0.25, float(uploaded.radius or 0.9))
        self.camera.target_x = cx
        self.camera.target_y = cy
        self.camera.target_z = cz
        self.camera.distance = max(self.camera.min_distance, min(self.camera.max_distance, radius * 2.6))

    def _on_paint(self, event):
        if not self._ensure_context():
            event.Skip()
            return
        w, h = self.canvas.GetClientSize()
        if w > 0 and h > 0:
            scale = float(self.canvas.GetContentScaleFactor() or 1.0)
            glViewport(0, 0, max(1, int(w * scale)), max(1, int(h * scale)))
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LESS)
            glDepthMask(GL_TRUE)
            glEnable(GL_CULL_FACE)
            glCullFace(GL_BACK)
            glFrontFace(GL_CCW)
            glClearColor(0.11, 0.12, 0.15, 1.0)
            glClearDepth(1.0)
            glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
            if self._instances:
                uploaded_pairs = []
                for inst in self._instances:
                    up = self.renderer._uploaded_instance_model(inst)
                    if up is not None and up.meshes:
                        uploaded_pairs.append((inst, up))
                if uploaded_pairs:
                    uploaded_list = [up for _i, up in uploaded_pairs]
                    frame_key = ('parts', tuple(getattr(i, 'resref', '') for i in self._instances))
                    if self._framed_resref != frame_key:
                        self._framed_resref = frame_key
                        xs = [u.centre[0] for u in uploaded_list]
                        ys = [u.centre[1] for u in uploaded_list]
                        zs = [u.centre[2] for u in uploaded_list]
                        cx = sum(xs) / len(xs)
                        cy = sum(ys) / len(ys)
                        cz = sum(zs) / len(zs)
                        radius = max(
                            0.45,
                            max(
                                (((u.centre[0] - cx) ** 2 + (u.centre[1] - cy) ** 2 + (u.centre[2] - cz) ** 2) ** 0.5
                                 + float(u.radius or 0.5))
                                for u in uploaded_list
                            ),
                        )
                        self.camera.target_x = cx
                        self.camera.target_y = cy
                        self.camera.target_z = cz
                        self.camera.distance = max(
                            self.camera.min_distance, min(self.camera.max_distance, radius * 2.4),
                        )
                    self.renderer._setup_camera(self.camera, w, h)
                    anim_mats = (
                        animated_node_world_matrices(self._anim_base_mdl, self._anim_obj, self._anim_time)
                        if (self._anim_base_mdl is not None and self._anim_obj is not None) else None
                    )
                    for inst, up in uploaded_pairs:
                        draws = []
                        for item in up.meshes:
                            _tex_trans, texture = self.renderer._mesh_transparency(item, textures=True)
                            draws.append((item.mesh.alpha < 1.0, item, texture))
                        draws.sort(key=lambda draw: draw[0])
                        node_key = str(getattr(inst, 'attach_node', '') or '').strip().casefold()
                        if anim_mats and node_key in anim_mats and node_key in self._anim_bind_inv:
                            delta = anim_mats[node_key] @ self._anim_bind_inv[node_key]
                            glPushMatrix()
                            glMultMatrixf(delta.T.astype(np.float32))
                            self.renderer._draw_uploaded_meshes(draws)
                            glPopMatrix()
                        else:
                            self.renderer._draw_uploaded_meshes(draws)
            elif self._resref:
                uploaded = self.renderer._uploaded_model(self._resref)
                if uploaded is not None:
                    self._frame_uploaded_model(uploaded)
                    self.renderer._setup_camera(self.camera, w, h)
                    draws = []
                    for item in uploaded.meshes:
                        _tex_trans, texture = self.renderer._mesh_transparency(item, textures=True)
                        # NWN creature/object textures often use alpha for envmap
                        # reflectivity rather than opacity; treat only explicit
                        # mesh alpha < 1.0 as transparent so depth writes stay on.
                        draws.append((item.mesh.alpha < 1.0, item, texture))
                    draws.sort(key=lambda draw: draw[0])
                    self.renderer._draw_uploaded_meshes(draws)
            glDisable(GL_CULL_FACE)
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
        if hasattr(self, '_anim_timer') and self._anim_timer.IsRunning():
            self._anim_timer.Stop()
        if self._gl_ready and self.canvas is not None and self.context is not None:
            try:
                self.context.SetCurrent(self.canvas)
                self.renderer.destroy()
            except Exception:
                pass
            self._gl_ready = False
        event.Skip()
