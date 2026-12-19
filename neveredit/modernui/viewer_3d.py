"""Read-only wx widget for the 3D area map."""

import copy
import logging
import math
import os
import random
import re

import wx
import wx.glcanvas

from neveredit.edit import (
    AddAreaObjectCommand,
    BatchEditAreaTilesCommand,
    DeleteAreaObjectCommand,
    EditAreaTileCommand,
    FieldStep,
    GFFPath,
    ListItemStep,
    MoveAreaObjectCommand,
    RotateAreaObjectCommand,
    ScaleAreaObjectCommand,
    SetStartingLocationCommand,
    resolve_node,
)
from neveredit.file.WalkmeshFile import build_area_walkmesh, walkmesh_height_at
from .area_props_dialog import AreaPropertiesDialog
from .instance_props_dialog import InstancePropertiesDialog
from .tile_lights_dialog import PolygonVerticesDialog, TileLightsDialog
from .area_map_model import (
    build_area_map_model,
    object_detail,
    tile_detail,
    tileset_resref,
)
from .area_palettes import AreaPalettePanel
from .area_scene_model import (
    MAX_PITCH,
    SceneCamera,
    build_area_scene_model,
    screen_to_world_on_plane,
)
from .autotile import (
    paint_crosser,
    paint_group,
    paint_raw_tile,
    paint_terrain,
)
from .gl_renderer import GLRenderer
from .model_loader import ModelLoader
from .object_palette_model import (
    CATEGORY_BY_KEY,
    blueprint_to_git_struct,
)
from .tile_textures import TileTextureCache
from .tileset_model import build_tileset_catalog

logger = logging.getLogger('neveredit.modernui')

MIN_DETAIL_HEIGHT = 80
MAX_DETAIL_HEIGHT = 180


class Area3DViewer(wx.Panel):
    """View-only 3D rendering of an ARE/GIT area."""

    def __init__(self, parent, model, resources=None, are_gff=None, git_gff=None,
                 are_key=None, git_key=None, workspace=None, resolver=None):
        super().__init__(parent)
        self.area_model = model
        self.resources = resources
        self.are_gff = are_gff
        self.git_gff = git_gff
        self.are_key = are_key
        self.git_key = git_key
        self.workspace = workspace
        self.resolver = resolver
        self.scene = build_area_scene_model(model)
        self.camera = SceneCamera.for_model(self.scene)
        self.textures = TileTextureCache(resources)
        self.models = ModelLoader(resources)
        self.renderer = GLRenderer(self.textures, self.models)
        self._textures_enabled = True
        self._models_enabled = True
        self._walkmesh_enabled = False
        self._overlays_enabled = True
        self._snap_enabled = False
        self._atmosphere_enabled = False
        self._walkmesh_tris = None
        self._selection = None
        self._selected_objects = set()
        self._clipboard_object = None
        self._drag = None
        self._gl_ready = False
        self._fallback = None
        self._tool_mode = 'select'
        self._active_tile_brush = None
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        self._tileset_catalog = self._load_tileset_catalog()
        self.palette_panel = None
        self.palette_button = None
        self._splitter = None

        self._editable = self.can_edit_git or self.can_edit_are
        if self._editable:
            self._splitter = wx.SplitterWindow(self, -1, style=wx.SP_LIVE_UPDATE)
            self._splitter.SetMinimumPaneSize(180)
            viewport_parent = wx.Panel(self._splitter)
        else:
            viewport_parent = self

        attribs = [
            wx.glcanvas.WX_GL_RGBA,
            wx.glcanvas.WX_GL_DOUBLEBUFFER,
            wx.glcanvas.WX_GL_DEPTH_SIZE, 24,
        ]
        self.canvas = wx.glcanvas.GLCanvas(viewport_parent, -1, attribList=attribs)
        self.context = wx.glcanvas.GLContext(self.canvas)
        self.detail = wx.TextCtrl(
            viewport_parent, -1,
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
        self.walkmesh_button = wx.ToggleButton(self, -1, 'Walkmesh')
        self.walkmesh_button.SetValue(False)
        self.overlays_button = wx.ToggleButton(self, -1, 'Overlays')
        self.overlays_button.SetValue(True)
        self.snap_button = wx.ToggleButton(self, -1, 'Snap')
        self.snap_button.SetValue(False)
        self.atmo_button = wx.ToggleButton(self, -1, 'Atmo')
        self.atmo_button.SetValue(False)
        self.hint = wx.StaticText(
            self, -1, 'LMB: orbit  MMB/RMB: pan  wheel: zoom',
        )

        toolbar = wx.BoxSizer(wx.HORIZONTAL)
        toolbar.Add(self.reset_button, 0, wx.ALL, 2)
        toolbar.Add(self.top_button, 0, wx.ALL, 2)
        toolbar.Add(self.texture_button, 0, wx.ALL, 2)
        toolbar.Add(self.model_button, 0, wx.ALL, 2)
        toolbar.Add(self.walkmesh_button, 0, wx.ALL, 2)
        toolbar.Add(self.overlays_button, 0, wx.ALL, 2)
        toolbar.Add(self.snap_button, 0, wx.ALL, 2)
        toolbar.Add(self.atmo_button, 0, wx.ALL, 2)

        self._edit_buttons = {}
        if self.can_edit_git or self.can_edit_are:
            toolbar.AddSpacer(8)
            for key, label, handler in (
                ('nudge_x_m', 'X-', lambda _e: self._nudge_selected_object(-1.0, 0.0, 0.0)),
                ('nudge_x_p', 'X+', lambda _e: self._nudge_selected_object(1.0, 0.0, 0.0)),
                ('nudge_y_m', 'Y-', lambda _e: self._nudge_selected_object(0.0, -1.0, 0.0)),
                ('nudge_y_p', 'Y+', lambda _e: self._nudge_selected_object(0.0, 1.0, 0.0)),
                ('nudge_z_m', 'Z-', lambda _e: self._nudge_selected_object(0.0, 0.0, -0.5)),
                ('nudge_z_p', 'Z+', lambda _e: self._nudge_selected_object(0.0, 0.0, 0.5)),
                ('rot_obj', 'Rot +45°', self._on_rotate_selected_object),
                ('scale_dn', 'S-', lambda _e: self._on_scale_selected_object(0.9)),
                ('scale_up', 'S+', lambda _e: self._on_scale_selected_object(1.1)),
                ('obj_props', 'Props', self._on_edit_selected_object_props),
                ('edit_poly', 'Poly', self._on_edit_polygon_vertices),
                ('copy_obj', 'Copy', self._on_copy_selected_object),
                ('paste_obj', 'Paste', self._on_paste_object),
                ('del_obj', 'Del Obj', self._on_delete_selected_object),
                ('rot_tile', 'Rot Tile', self._on_rotate_selected_tile),
                ('tile_up', 'H+', lambda _e: self._on_adjust_tile_height(1)),
                ('tile_dn', 'H-', lambda _e: self._on_adjust_tile_height(-1)),
                ('tile_lights', 'Lights', self._on_edit_tile_lights),
                ('set_start', 'Set Start', self._on_set_starting_location),
                ('area_props', 'Area Props', self._on_edit_area_props),
            ):
                btn = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
                btn.Bind(wx.EVT_BUTTON, handler)
                toolbar.Add(btn, 0, wx.ALL, 2)
                self._edit_buttons[key] = btn

        if self._editable:
            self.palette_button = wx.ToggleButton(self, -1, 'Palettes')
            self.palette_button.SetValue(True)
            self.palette_button.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_palettes)
            toolbar.AddSpacer(8)
            toolbar.Add(self.palette_button, 0, wx.ALL, 2)

        toolbar.AddStretchSpacer(1)
        toolbar.Add(self.hint, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 4)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(toolbar, 0, wx.EXPAND)
        if self._editable:
            vp_sizer = wx.BoxSizer(wx.VERTICAL)
            vp_sizer.Add(self.canvas, 1, wx.EXPAND)
            self._detail_item = vp_sizer.Add(
                self.detail, 0, wx.EXPAND | wx.TOP, 4,
            )
            viewport_parent.SetSizer(vp_sizer)
            self._detail_item.Show(False)
            self._viewport_panel = viewport_parent

            self.palette_panel = AreaPalettePanel(
                self._splitter,
                catalog=self._tileset_catalog,
                resources=self.resources,
                resolver=self.resolver,
                on_select_tile=self._on_palette_tile_selected,
                on_select_object=self._on_palette_object_selected,
                on_select_mode=self.set_select_mode,
            )
            self._splitter.SplitVertically(self._viewport_panel, self.palette_panel, -260)
            self._splitter.SetSashGravity(1.0)
            self._splitter.Bind(wx.EVT_SPLITTER_UNSPLIT, self._on_splitter_unsplit)
            sizer.Add(self._splitter, 1, wx.EXPAND)
        else:
            self._viewport_panel = self
            sizer.Add(self.canvas, 1, wx.EXPAND)
            self._detail_item = sizer.Add(
                self.detail, 0, wx.EXPAND | wx.TOP, 4,
            )
            self._detail_item.Show(False)
        self.SetSizer(sizer)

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
        self.canvas.Bind(wx.EVT_LEFT_DCLICK, self.on_left_dclick)
        self.canvas.Bind(wx.EVT_MIDDLE_DOWN, self.on_pan_start)
        self.canvas.Bind(wx.EVT_MIDDLE_UP, self.on_pan_end)
        self.canvas.Bind(wx.EVT_RIGHT_DOWN, self.on_right_down)
        self.canvas.Bind(wx.EVT_RIGHT_UP, self.on_pan_end)
        self.canvas.Bind(wx.EVT_MOTION, self.on_motion)
        self.canvas.Bind(wx.EVT_LEAVE_WINDOW, self.on_leave_window)
        self.canvas.Bind(wx.EVT_MOUSEWHEEL, self.on_wheel)
        self.canvas.Bind(wx.EVT_KEY_DOWN, self.on_key_down)
        self.reset_button.Bind(wx.EVT_BUTTON, self.on_reset)
        self.top_button.Bind(wx.EVT_BUTTON, self.on_top)
        self.texture_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_textures)
        self.model_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_models)
        self.walkmesh_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_walkmesh)
        self.overlays_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_overlays)
        self.snap_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_snap)
        self.atmo_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_atmosphere)
        self.Bind(wx.EVT_WINDOW_DESTROY, self.on_destroy)
        self._update_edit_buttons()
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

    def _update_edit_buttons(self):
        if not self._edit_buttons:
            return
        is_obj = self._selection is not None and self._selection[0] == 'object'
        is_tile = self._selection is not None and self._selection[0] == 'tile'
        for k in ('nudge_x_m', 'nudge_x_p', 'nudge_y_m', 'nudge_y_p',
                  'nudge_z_m', 'nudge_z_p', 'rot_obj', 'scale_dn', 'scale_up',
                  'obj_props', 'copy_obj', 'del_obj'):
            if k in self._edit_buttons:
                self._edit_buttons[k].Enable(self.can_edit_git and is_obj)
        if 'paste_obj' in self._edit_buttons:
            self._edit_buttons['paste_obj'].Enable(
                self.can_edit_git and self._clipboard_object is not None
            )
        for k in ('rot_tile', 'tile_up', 'tile_dn', 'tile_lights'):
            if k in self._edit_buttons:
                self._edit_buttons[k].Enable(self.can_edit_are and is_tile)
        if 'edit_poly' in self._edit_buttons:
            is_poly = (
                is_obj
                and 0 <= self._selection[1] < len(self.area_model.objects)
                and self.area_model.objects[self._selection[1]].list_name in ('TriggerList', 'Encounter List')
            )
            self._edit_buttons['edit_poly'].Enable(self.can_edit_git and is_poly)
        if 'set_start' in self._edit_buttons:
            self._edit_buttons['set_start'].Enable(
                self.resources is not None and (is_obj or is_tile)
            )
        if 'area_props' in self._edit_buttons:
            self._edit_buttons['area_props'].Enable(self.can_edit_are)

    def move_object(self, obj_index, new_x, new_y, new_z=None):
        if not self.can_edit_git or not (0 <= obj_index < len(self.area_model.objects)):
            return False
        obj = self.area_model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = MoveAreaObjectCommand(
            self.git_gff, obj.list_name, obj.list_index, new_x, new_y, new_z,
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def rotate_object(self, obj_index, new_bearing_deg):
        if not self.can_edit_git or not (0 <= obj_index < len(self.area_model.objects)):
            return False
        obj = self.area_model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = RotateAreaObjectCommand(
            self.git_gff, obj.list_name, obj.list_index, new_bearing_deg,
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def delete_object(self, obj_index):
        if not self.can_edit_git or not (0 <= obj_index < len(self.area_model.objects)):
            return False
        obj = self.area_model.objects[obj_index]
        if not obj.list_name or obj.list_index < 0:
            return False
        cmd = DeleteAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index)
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def edit_tile(self, tile_index, tile_id=None, orientation=None, height=None):
        if not self.can_edit_are or not (0 <= tile_index < len(self.area_model.tiles)):
            return False
        cmd = EditAreaTileCommand(
            self.are_gff, tile_index, tile_id=tile_id, orientation=orientation, height=height,
        )
        self.workspace.execute_command(self.are_key, cmd, source=self)
        return True

    def _load_tileset_catalog(self):
        resref = ''
        if self.are_gff is not None:
            resref = tileset_resref(self.are_gff) or ''
        if not resref:
            resref = getattr(self.area_model, 'tileset', '') or ''
        tileset = (
            self.resources.get_tileset(resref)
            if self.resources is not None and resref else None
        )
        return build_tileset_catalog(tileset, resref=resref, resolver=self.resolver)

    def _is_palette_open(self):
        return bool(
            self._splitter is not None
            and self.palette_panel is not None
            and self._splitter.IsSplit()
            and self.palette_panel.IsShown()
        )

    def _on_splitter_unsplit(self, event):
        if self.palette_button is not None:
            self.palette_button.SetValue(False)
        if self.palette_panel is not None:
            self.palette_panel.clear_brush_selections()
        self.set_select_mode()
        event.Skip()

    def _on_toggle_palettes(self, _event):
        if self._splitter is None or self.palette_panel is None:
            return
        show = bool(self.palette_button.GetValue())
        if show and not self._splitter.IsSplit():
            self.palette_panel.Show()
            self._splitter.SplitVertically(self._viewport_panel, self.palette_panel, -260)
        elif not show and self._splitter.IsSplit():
            self._splitter.Unsplit(self.palette_panel)
            self.palette_panel.Hide()
            self.palette_panel.clear_brush_selections()
            self.set_select_mode()
        elif not show:
            self.palette_panel.clear_brush_selections()
            self.set_select_mode()
        self.Layout()

    def set_select_mode(self):
        self._tool_mode = 'select'
        self._active_tile_brush = None
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        if self.palette_panel is not None:
            self.palette_panel.set_tool_label('Tool: Select')
        self.canvas.Refresh()

    def _on_palette_tile_selected(self, kind, brush_obj, orientation, height):
        if not self._is_palette_open():
            return
        self._tool_mode = 'paint_tile'
        self._active_tile_brush = (kind, brush_obj, orientation, height)
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        if self.palette_panel is not None:
            self.palette_panel.object_palette.clear_selection()
            label = getattr(brush_obj, 'label', None) or getattr(brush_obj, 'model', None) or str(kind)
            self.palette_panel.set_tool_label('Tile: {}'.format(label))
        self.canvas.Refresh()

    def _on_palette_object_selected(self, category_key, resref, name):
        if not self._is_palette_open():
            return
        spec = CATEGORY_BY_KEY.get(category_key)
        self._active_object_brush = (category_key, resref, name)
        self._active_tile_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        if spec is not None and spec.is_polygon:
            self._tool_mode = 'draw_polygon'
        else:
            self._tool_mode = 'paint_object'
        if self.palette_panel is not None:
            self.palette_panel.tile_palette.clear_selection()
            self._update_polygon_label()
        self.canvas.Refresh()

    def _update_polygon_label(self):
        if self.palette_panel is None or self._active_object_brush is None:
            return
        _cat, resref, name = self._active_object_brush
        label = name or resref
        if self._tool_mode == 'draw_polygon':
            self.palette_panel.set_tool_label(
                'Draw: {} ({} pts — Enter/DblClick)'.format(label, len(self._polygon_points)),
            )
        else:
            self.palette_panel.set_tool_label('Place: {}'.format(label))

    def paint_tile_at(self, gx, gy, brush_kind, brush_obj, orientation=0, height=None):
        """Apply a tile brush at grid cell ``(gx, gy)`` via ``BatchEditAreaTilesCommand``."""
        if not self.can_edit_are:
            return False
        catalog = self._tileset_catalog
        if brush_kind == 'terrain':
            edits = paint_terrain(
                self.area_model, catalog, gx, gy, brush_obj.name,
                tile_height=height, rng=random,
            )
            label = 'Paint terrain {}'.format(brush_obj.label or brush_obj.name)
        elif brush_kind == 'crosser':
            edits = paint_crosser(
                self.area_model, catalog, gx, gy, brush_obj.name, rng=random,
            )
            label = 'Paint {}'.format(brush_obj.label or brush_obj.name)
        elif brush_kind == 'group':
            edits = paint_group(
                self.area_model, catalog, gx, gy, brush_obj,
                orientation=orientation, tile_height=height,
            )
            label = 'Place group {}'.format(brush_obj.label or brush_obj.name)
        elif brush_kind == 'raw':
            tid = brush_obj.tile_id if hasattr(brush_obj, 'tile_id') else int(brush_obj)
            edits = paint_raw_tile(
                self.area_model, gx, gy, tid, orientation=orientation, tile_height=height,
            )
            label = 'Place tile #{}'.format(tid)
        else:
            return False

        if not edits:
            return False
        cmd = BatchEditAreaTilesCommand(self.are_gff, edits, label=label)
        if cmd.is_empty:
            return False
        self.workspace.execute_command(self.are_key, cmd, source=self)
        return True

    def place_object_at(self, category_key, resref, world_x, world_y, world_z=0.0, bearing_deg=0.0):
        """Instantiate blueprint *resref* into the area GIT at ``(world_x, world_y, world_z)``."""
        if not self.can_edit_git:
            return False
        spec = CATEGORY_BY_KEY.get(category_key)
        if spec is None:
            return False
        bp_gff = (
            self.resources.get_parsed_resource(resref, spec.blueprint_ext)
            if self.resources is not None else None
        )
        inst = blueprint_to_git_struct(
            bp_gff, category_key, world_x, world_y, world_z,
            bearing_deg=bearing_deg, template_resref=resref,
        )
        cmd = AddAreaObjectCommand(
            self.git_gff, spec.git_list_name, inst,
            label='Add {} {}'.format(spec.key, resref),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def place_polygon_object(self, category_key, resref, polygon_points):
        """Instantiate a polygon object (Trigger/Encounter) from *polygon_points*."""
        if not self.can_edit_git or len(polygon_points) < 3:
            return False
        spec = CATEGORY_BY_KEY.get(category_key)
        if spec is None or not spec.is_polygon:
            return False
        bp_gff = (
            self.resources.get_parsed_resource(resref, spec.blueprint_ext)
            if self.resources is not None else None
        )
        p0 = polygon_points[0]
        inst = blueprint_to_git_struct(
            bp_gff, category_key, p0[0], p0[1], p0[2],
            template_resref=resref, polygon_points=polygon_points,
        )
        cmd = AddAreaObjectCommand(
            self.git_gff, spec.git_list_name, inst,
            label='Add {} {}'.format(spec.key, resref),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def finish_draft_polygon(self):
        """Commit the current draft polygon if it has at least 3 vertices."""
        if self._tool_mode != 'draw_polygon' or self._active_object_brush is None:
            return False
        if len(self._polygon_points) < 3:
            return False
        cat_key, resref, _name = self._active_object_brush
        pts = list(self._polygon_points)
        self._polygon_points = []
        self._polygon_hover_point = None
        self._update_polygon_label()
        ok = self.place_polygon_object(cat_key, resref, pts)
        self.canvas.Refresh()
        return ok

    def on_left_dclick(self, event):
        if self._tool_mode == 'draw_polygon' and len(self._polygon_points) >= 3:
            self.finish_draft_polygon()
            return
        event.Skip()

    def on_key_down(self, event):
        code = event.GetKeyCode()
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and self._tool_mode == 'draw_polygon':
            self.finish_draft_polygon()
            return
        if code == wx.WXK_BACK and self._tool_mode == 'draw_polygon' and self._polygon_points:
            self._polygon_points.pop()
            self._update_polygon_label()
            self.canvas.Refresh()
            return
        if code == wx.WXK_ESCAPE and self._tool_mode != 'select':
            if self._tool_mode == 'draw_polygon' and self._polygon_points:
                self._polygon_points = []
                self._update_polygon_label()
                self.canvas.Refresh()
                return
            if self.palette_panel is not None:
                self.palette_panel.clear_brush_selections()
            self.set_select_mode()
            return
        if code in (ord('R'), ord('r')) and self._tool_mode == 'paint_tile':
            if self.palette_panel is not None:
                self.palette_panel.tile_palette.rotate_cw()
            return
        event.Skip()

    def _nudge_selected_object(self, dx, dy, dz):
        if self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.area_model.objects):
                obj = self.area_model.objects[idx]
                self.move_object(idx, obj.x + dx, obj.y + dy, obj.z + dz)

    def _on_rotate_selected_object(self, _event):
        if self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.area_model.objects):
                self.rotate_object(idx, (self.area_model.objects[idx].bearing + 45.0) % 360.0)

    def _on_delete_selected_object(self, _event):
        if self._selection and self._selection[0] == 'object':
            self.delete_object(self._selection[1])

    def _on_rotate_selected_tile(self, _event):
        if self._selection and self._selection[0] == 'tile':
            idx = self._selection[1]
            if 0 <= idx < len(self.area_model.tiles):
                self.edit_tile(idx, orientation=(self.area_model.tiles[idx].orientation + 1) % 4)

    def _on_adjust_tile_height(self, delta):
        if self._selection and self._selection[0] == 'tile':
            idx = self._selection[1]
            if 0 <= idx < len(self.area_model.tiles):
                self.edit_tile(idx, height=self.area_model.tiles[idx].height + delta)

    def _on_workspace_event(self, event):
        if not self or not self.detail:
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
            return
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
        self.area_model = build_area_map_model(
            self.are_gff, self.git_gff, tileset,
            name=self.area_model.name, resref=self.area_model.resref,
            resolver=self.resolver,
            object_models=ObjectModelResolver(self.resources) if self.resources is not None else None,
        )
        self.scene = build_area_scene_model(self.area_model)
        if self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.scene.objects):
                self._show_detail(object_detail(self.scene.objects[idx]))
            else:
                self._selection = None
                self._hide_detail()
        elif self._selection and self._selection[0] == 'tile':
            idx = self._selection[1]
            if 0 <= idx < len(self.scene.tiles):
                tile = self.scene.tiles[idx]
                self._show_detail(tile_detail(self.area_model, tile.x, tile.y))
        self._update_edit_buttons()
        self.canvas.Refresh()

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
            draft = None
            if self._polygon_points:
                draft = list(self._polygon_points)
                if self._polygon_hover_point is not None:
                    draft.append(self._polygon_hover_point)
            self.renderer.render(
                self.scene, self.camera, width, height,
                textures=self._textures_enabled,
                models=self._models_enabled,
                draft_polygon=draft,
                walkmesh=self._walkmesh_tris if self._walkmesh_enabled else None,
                overlays=self._build_overlays() if self._overlays_enabled else None,
                atmosphere=self._build_atmosphere() if self._atmosphere_enabled else None,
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
        if event.GetEventObject() is self and self.workspace is not None:
            self.workspace.unsubscribe(self._on_workspace_event)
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

    def on_walkmesh(self, event):
        self._walkmesh_enabled = bool(self.walkmesh_button.GetValue())
        if self._walkmesh_enabled and self._walkmesh_tris is None:
            self._walkmesh_tris = build_area_walkmesh(self.area_model, self.resources)
        self.canvas.Refresh()
        event.Skip()

    def on_overlays(self, event):
        self._overlays_enabled = bool(self.overlays_button.GetValue())
        self.canvas.Refresh()
        event.Skip()

    def on_snap(self, event):
        self._snap_enabled = bool(self.snap_button.GetValue())
        event.Skip()

    def on_atmosphere(self, event):
        self._atmosphere_enabled = bool(self.atmo_button.GetValue())
        self.canvas.Refresh()
        event.Skip()

    def _build_atmosphere(self):
        if self.are_gff is None or self.are_gff.getRoot() is None:
            return None
        root = self.are_gff.getRoot()
        is_night = bool(int(root.entries.get('IsNight', (0,))[0] or 0))
        fog_amt = int(root.entries.get('MoonFogAmount' if is_night else 'SunFogAmount', (0,))[0] or 0)
        fog_raw = int(root.entries.get('MoonFogColor' if is_night else 'SunFogColor', (0x404050,))[0] or 0)
        amb_raw = int(root.entries.get('MoonAmbientColor' if is_night else 'SunAmbientColor', (0x181820,))[0] or 0)
        def _rgb(v):
            return ((v & 0xFF) / 255.0, ((v >> 8) & 0xFF) / 255.0, ((v >> 16) & 0xFF) / 255.0)
        return {
            'clear_rgb': _rgb(fog_raw if fog_amt > 0 else amb_raw),
            'fog_color': _rgb(fog_raw),
            'fog_amount': fog_amt,
        }

    def move_object_snapped(self, obj_index, new_x, new_y, new_z=None, grid_step=1.0):
        """Move object, snapping X/Y to *grid_step* and Z to walkmesh when Snap is on."""
        x, y, z = float(new_x), float(new_y), new_z
        if self._snap_enabled and grid_step > 0:
            x = round(x / grid_step) * grid_step
            y = round(y / grid_step) * grid_step
            if self._walkmesh_tris is None and self.resources is not None:
                self._walkmesh_tris = build_area_walkmesh(self.area_model, self.resources)
            if self._walkmesh_tris:
                wz = walkmesh_height_at(self._walkmesh_tris, x, y)
                if wz is not None:
                    z = wz
        return self.move_object(obj_index, x, y, z)

    def _on_edit_tile_lights(self, _event=None):
        if not self.can_edit_are or not self._selection or self._selection[0] != 'tile':
            return
        tile_idx = self._selection[1]
        dlg = TileLightsDialog(
            self, self.are_gff, tile_idx, workspace=self.workspace, are_key=self.are_key,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def _on_edit_polygon_vertices(self, _event=None):
        if not self.can_edit_git or not self._selection or self._selection[0] != 'object':
            return
        idx = self._selection[1]
        if not (0 <= idx < len(self.area_model.objects)):
            return
        obj = self.area_model.objects[idx]
        if obj.list_name not in ('TriggerList', 'Encounter List') or obj.list_index < 0:
            return
        dlg = PolygonVerticesDialog(
            self, self.git_gff, obj.list_name, obj.list_index,
            workspace=self.workspace, git_key=self.git_key,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def _build_overlays(self):
        """Build 3D overlay data: sound radii, WP_* paths, starting location, selection."""
        sound_radii = []
        wp_groups = {}
        wp_pat = re.compile(r'^(WP_.+?)_(\d+)$', re.IGNORECASE)
        for obj in self.area_model.objects:
            if obj.kind == 'sound' and self.git_gff is not None and obj.list_name and obj.list_index >= 0:
                try:
                    path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
                    st = resolve_node(self.git_gff, path).value
                    min_d = float(st.entries.get('MinDistance', (0.0,))[0] or 0.0)
                    max_d = float(st.entries.get('MaxDistance', (0.0,))[0] or 0.0)
                    if max_d > 0.0:
                        sound_radii.append((obj.x, obj.y, obj.z, min_d, max_d))
                except Exception:
                    pass
            elif obj.kind == 'waypoint' and obj.tag:
                m = wp_pat.match(obj.tag.strip())
                if m:
                    prefix = m.group(1).upper()
                    wp_groups.setdefault(prefix, []).append((int(m.group(2)), (obj.x, obj.y, obj.z)))

        waypoint_paths = []
        for pts in wp_groups.values():
            if len(pts) >= 2:
                pts.sort(key=lambda item: item[0])
                waypoint_paths.append([pt for _, pt in pts])

        start_loc = None
        if self.resources is not None and self.area_model.resref:
            ifo_entry = self.resources.find_entry('module', 'IFO')
            if ifo_entry is not None:
                try:
                    ifo_gff = self.resources.parse_entry(ifo_entry)
                    root = ifo_gff.getRoot()
                    entry_area = str(root.entries.get('Mod_Entry_Area', ('',))[0] or '').lower()
                    if entry_area == self.area_model.resref.lower():
                        sx = float(root.entries.get('Mod_Entry_X', (0.0,))[0] or 0.0)
                        sy = float(root.entries.get('Mod_Entry_Y', (0.0,))[0] or 0.0)
                        sz = float(root.entries.get('Mod_Entry_Z', (0.0,))[0] or 0.0)
                        start_loc = (sx, sy, sz)
                except Exception:
                    pass

        selected_pts = []
        for idx in sorted(self._selected_objects):
            if 0 <= idx < len(self.area_model.objects):
                o = self.area_model.objects[idx]
                selected_pts.append((o.x, o.y, o.z))

        return {
            'sound_radii': sound_radii,
            'waypoint_paths': waypoint_paths,
            'start_location': start_loc,
            'selected_objects': selected_pts,
        }

    def _on_scale_selected_object(self, factor):
        if not self.can_edit_git or not self._selection or self._selection[0] != 'object':
            return
        idx = self._selection[1]
        if not (0 <= idx < len(self.area_model.objects)):
            return
        obj = self.area_model.objects[idx]
        if not obj.list_name or obj.list_index < 0:
            return
        path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
        st = resolve_node(self.git_gff, path).value
        cur = float(st.entries.get('Scale', (1.0,))[0] or 1.0)
        cmd = ScaleAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index, cur * factor)
        self.workspace.execute_command(self.git_key, cmd, source=self)

    def _on_edit_selected_object_props(self, _event=None):
        if not self.can_edit_git or not self._selection or self._selection[0] != 'object':
            return
        idx = self._selection[1]
        if not (0 <= idx < len(self.area_model.objects)):
            return
        obj = self.area_model.objects[idx]
        if not obj.list_name or obj.list_index < 0:
            return
        dlg = InstancePropertiesDialog(
            self, self.git_gff, obj.list_name, obj.list_index,
            workspace=self.workspace, git_key=self.git_key,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def _on_copy_selected_object(self, _event=None):
        if not self.can_edit_git or not self._selection or self._selection[0] != 'object':
            return
        idx = self._selection[1]
        if not (0 <= idx < len(self.area_model.objects)):
            return
        obj = self.area_model.objects[idx]
        if not obj.list_name or obj.list_index < 0:
            return
        path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
        st = resolve_node(self.git_gff, path).value
        self._clipboard_object = (obj.list_name, copy.deepcopy(st))
        self._update_edit_buttons()

    def _on_paste_object(self, _event=None):
        if not self.can_edit_git or self._clipboard_object is None:
            return
        list_name, struct_copy = self._clipboard_object
        new_struct = copy.deepcopy(struct_copy)
        for fx, fy in (('PositionX', 'PositionY'), ('XPosition', 'YPosition')):
            if fx in new_struct.entries and fy in new_struct.entries:
                new_struct.entries[fx] = (float(new_struct.entries[fx][0]) + 1.0, new_struct.entries[fx][1])
                new_struct.entries[fy] = (float(new_struct.entries[fy][0]) + 1.0, new_struct.entries[fy][1])
                break
        cmd = AddAreaObjectCommand(self.git_gff, list_name, new_struct, label='Paste object')
        self.workspace.execute_command(self.git_key, cmd, source=self)

    def _on_set_starting_location(self, _event=None):
        if self.resources is None or self._selection is None:
            return
        ifo_entry = self.resources.find_entry('module', 'IFO')
        if ifo_entry is None:
            return
        doc = self.workspace.get_document(ifo_entry.key)
        if doc is None:
            doc = self.workspace.open_document(ifo_entry, self.resources.read_bytes(ifo_entry))
        if doc is None:
            return
        kind, index = self._selection
        if kind == 'object' and 0 <= index < len(self.area_model.objects):
            o = self.area_model.objects[index]
            x, y, z = o.x, o.y, o.z
        elif kind == 'tile' and 0 <= index < len(self.scene.tiles):
            t = self.scene.tiles[index]
            x, y, z = (t.x + 0.5) * 10.0, (t.y + 0.5) * 10.0, t.z
        else:
            return
        cmd = SetStartingLocationCommand(doc.model, self.area_model.resref, x, y, z)
        self.workspace.execute_command(ifo_entry.key, cmd, source=self)
        self.canvas.Refresh()

    def _on_edit_area_props(self, _event=None):
        if not self.can_edit_are:
            return
        dlg = AreaPropertiesDialog(
            self, self.are_gff, self.git_gff,
            workspace=self.workspace, are_key=self.are_key, git_key=self.git_key,
        )
        dlg.ShowModal()
        dlg.Destroy()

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
        if (
            self.canvas.IsShownOnScreen()
            and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE')
            and not self.canvas.HasCapture()
        ):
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
        if (
            self.canvas.IsShownOnScreen()
            and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE')
            and not self.canvas.HasCapture()
        ):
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
        if (
            self.canvas.IsShownOnScreen()
            and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE')
            and not self.canvas.HasCapture()
        ):
            self.canvas.CaptureMouse()
        event.Skip()

    def on_leave_window(self, event):
        if self._polygon_hover_point is not None:
            self._polygon_hover_point = None
            self.canvas.Refresh()
        event.Skip()

    def on_motion(self, event):
        if self._drag is None:
            if self._tool_mode == 'draw_polygon' and self._polygon_points:
                width, height = self.canvas.GetClientSize()
                plane_z = self._polygon_points[-1][2]
                pt = screen_to_world_on_plane(
                    self.camera, event.GetX(), event.GetY(), width, height,
                    plane_z=plane_z,
                )
                if pt != self._polygon_hover_point:
                    self._polygon_hover_point = pt
                    self.canvas.Refresh()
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
        if self._is_palette_open():
            if self._tool_mode == 'paint_tile' and self._active_tile_brush is not None:
                if hit is not None and hit[0] == 'tile':
                    tile = self.scene.tiles[hit[1]]
                    kind, brush_obj, ori, h = self._active_tile_brush
                    self.paint_tile_at(tile.x, tile.y, kind, brush_obj, orientation=ori, height=h)
                return
            if self._tool_mode == 'draw_polygon' and self._active_object_brush is not None:
                plane_z = 0.0
                if hit is not None and hit[0] == 'tile':
                    plane_z = self.scene.tiles[hit[1]].z
                elif hit is not None and hit[0] == 'object':
                    plane_z = self.scene.objects[hit[1]].z
                world_pt = screen_to_world_on_plane(
                    self.camera, x, y, width, height, plane_z=plane_z,
                )
                if world_pt is not None:
                    self._polygon_points.append(world_pt)
                    self._update_polygon_label()
                    self.canvas.Refresh()
                return
            if self._tool_mode == 'paint_object' and self._active_object_brush is not None:
                cat_key, resref, _name = self._active_object_brush
                plane_z = 0.0
                if hit is not None and hit[0] == 'tile':
                    plane_z = self.scene.tiles[hit[1]].z
                elif hit is not None and hit[0] == 'object':
                    plane_z = self.scene.objects[hit[1]].z
                world_pt = screen_to_world_on_plane(
                    self.camera, x, y, width, height, plane_z=plane_z,
                )
                if world_pt is not None:
                    self.place_object_at(cat_key, resref, world_pt[0], world_pt[1], world_pt[2])
                return
        if hit is None:
            self._selection = None
            self._hide_detail()
            self._update_edit_buttons()
            return
        kind, index = hit
        self._selection = (kind, index)
        if kind == 'tile':
            tile = self.scene.tiles[index]
            self._show_detail(tile_detail(self.area_model, tile.x, tile.y))
        else:
            self._show_detail(object_detail(self.scene.objects[index]))
        self._update_edit_buttons()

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
        self._viewport_panel.Layout()
        self.Layout()

    def _hide_detail(self):
        if self.detail.IsShown():
            self.detail.Hide()
            self._detail_item.Show(False)
            self._viewport_panel.Layout()
            self.Layout()


def create_area_3d_viewer(parent, model, resources=None, **kwargs):
    """Construct a 3D viewer, or a read-only fallback if GL is unavailable."""
    try:
        return Area3DViewer(parent, model, resources, **kwargs)
    except Exception as exc:
        logger.warning('could not create 3D viewer', exc_info=True)
        from .viewers import MessageViewer
        return MessageViewer(
            parent, '3D view is unavailable in this build: {}'.format(exc),
        )
