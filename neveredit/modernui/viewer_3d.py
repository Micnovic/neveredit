"""Read-only wx widget for the 3D area map."""

import copy
from enum import Enum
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
    CompoundCommand,
    DeleteAreaObjectCommand,
    EditAreaTileCommand,
    EditObjectGeometryCommand,
    FieldStep,
    GFFPath,
    ListItemStep,
    MoveAreaObjectCommand,
    RotateAreaObjectCommand,
    ScaleAreaObjectCommand,
    SetStartingLocationCommand,
    resolve_node,
)
from neveredit.file.WalkmeshFile import (
    build_area_walkmesh,
    build_object_walkmeshes,
    walkmesh_height_at,
)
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
    compose_visual_rotation,
    object_gizmo_basis,
    project_gizmo_axis_delta,
    project_gizmo_rotation_delta,
    rotate_point_around_axis,
    screen_to_world_on_plane,
    world_to_screen,
)
from .minimap_preview import build_area_minimap_image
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


def select_nearest_tile_lights(tile_lights, cx, cy, limit=7):
    """Return up to *limit* tile lights closest to ``(cx, cy)``."""
    lights = list(tile_lights or ())
    if len(lights) <= limit:
        return lights
    lights.sort(key=lambda item: (item[0] - cx) ** 2 + (item[1] - cy) ** 2)
    return lights[:limit]

MIN_DETAIL_HEIGHT = 80
MAX_DETAIL_HEIGHT = 180
ORBIT_CURSOR_DELAY_MS = 120


class CursorMode(Enum):
    """Canvas cursor states for the 3D area editor."""

    SELECT = 'select'
    PLACE_OBJECT = 'place_object'
    BOX_SELECT = 'box_select'
    PAN = 'pan'
    ORBIT = 'orbit'
    DRAW_POLYGON = 'draw_polygon'
    PAINT_TILE = 'paint_tile'
    EYEDROPPER = 'eyedropper'


CURSOR_MODE_STOCK_MAP = {
    CursorMode.SELECT: wx.CURSOR_ARROW,
    CursorMode.PLACE_OBJECT: getattr(wx, 'CURSOR_COPY_ARROW', wx.CURSOR_ARROW),
    CursorMode.BOX_SELECT: wx.CURSOR_CROSS,
    CursorMode.PAN: wx.CURSOR_HAND,
    CursorMode.ORBIT: wx.CURSOR_SIZING,
    CursorMode.DRAW_POLYGON: wx.CURSOR_PENCIL,
    CursorMode.PAINT_TILE: wx.CURSOR_PAINT_BRUSH,
    CursorMode.EYEDROPPER: wx.CURSOR_MAGNIFIER,
}


def cursor_mode_for_tool(tool_mode, drag_kind=None):
    """Map an :class:`Area3DViewer` tool/drag state to a :class:`CursorMode`."""
    if drag_kind in ('pan', 'rmb_pan'):
        return CursorMode.PAN
    if drag_kind == 'orbit':
        return CursorMode.ORBIT
    if tool_mode == 'paint_object':
        return CursorMode.PLACE_OBJECT
    if tool_mode == 'marquee':
        return CursorMode.BOX_SELECT
    if tool_mode == 'draw_polygon':
        return CursorMode.DRAW_POLYGON
    if tool_mode in ('paint_tile', 'tile_light', 'tile_raise', 'tile_lower', 'set_start'):
        return CursorMode.PAINT_TILE
    if tool_mode == 'eyedropper':
        return CursorMode.EYEDROPPER
    return CursorMode.SELECT


_CUSTOM_CURSOR_CACHE = {}


def _pil_to_wx_cursor(pil_img, hotspot_x, hotspot_y):
    """Convert an RGBA PIL image to a ``wx.Cursor`` with the given hotspot."""
    rgba = pil_img.convert('RGBA')
    w, h = rgba.size
    rgb_bytes = rgba.convert('RGB').tobytes()
    alpha_bytes = rgba.getchannel('A').tobytes()
    wx_img = wx.Image(w, h, rgb_bytes)
    wx_img.SetAlpha(alpha_bytes)
    wx_img.SetOption(wx.IMAGE_OPTION_CUR_HOTSPOT_X, int(hotspot_x))
    wx_img.SetOption(wx.IMAGE_OPTION_CUR_HOTSPOT_Y, int(hotspot_y))
    cursor = wx.Cursor(wx_img)
    return cursor if (cursor is not None and cursor.IsOk()) else None


def _build_open_hand_cursor():
    """Build a crisp 24x24 open-hand (grab/pan) cursor."""
    from PIL import Image, ImageDraw

    img = Image.new('RGBA', (24, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (20, 20, 20, 255)
    fill = (255, 255, 255, 255)
    # Palm
    draw.rounded_rectangle((7, 10, 18, 21), radius=4, fill=fill, outline=outline, width=1)
    # Four fingers (index, middle, ring, pinky)
    fingers = (
        (7, 3, 10, 12),
        (10, 2, 13, 12),
        (13, 3, 16, 12),
        (16, 5, 19, 13),
    )
    for box in fingers:
        draw.rounded_rectangle(box, radius=1, fill=fill, outline=outline, width=1)
    # Thumb on the left
    draw.polygon([(4, 11), (7, 10), (8, 16), (5, 15)], fill=fill, outline=outline)
    # Cover inner seams on the palm for a clean silhouette
    draw.rectangle((8, 11, 17, 19), fill=fill)
    return _pil_to_wx_cursor(img, 12, 12)


def _build_copy_arrow_cursor():
    """Build a crisp 24x24 pointer arrow with a green '+' badge (copy/add cursor)."""
    from PIL import Image, ImageDraw

    img = Image.new('RGBA', (24, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Standard pointer arrow
    arrow = [(2, 2), (2, 16), (6, 12), (9, 18), (11, 17), (8, 11), (13, 11)]
    draw.polygon(arrow, fill=(255, 255, 255, 255), outline=(20, 20, 20, 255))
    # Green '+' badge in bottom-right
    draw.ellipse((12, 12, 22, 22), fill=(46, 170, 70, 255), outline=(255, 255, 255, 255), width=1)
    draw.line((17, 14, 17, 20), fill=(255, 255, 255, 255), width=2)
    draw.line((14, 17, 20, 17), fill=(255, 255, 255, 255), width=2)
    return _pil_to_wx_cursor(img, 2, 2)


def _make_cursor(mode):
    """Create a wx.Cursor for *mode*, falling back to the standard arrow."""
    if mode in (CursorMode.PAN, CursorMode.PLACE_OBJECT):
        cached = _CUSTOM_CURSOR_CACHE.get(mode)
        if cached is not None and cached.IsOk():
            return cached
        try:
            builder = _build_open_hand_cursor if mode is CursorMode.PAN else _build_copy_arrow_cursor
            custom = builder()
            if custom is not None and custom.IsOk():
                _CUSTOM_CURSOR_CACHE[mode] = custom
                return custom
        except Exception:
            pass
    stock_id = CURSOR_MODE_STOCK_MAP.get(mode, wx.CURSOR_ARROW)
    try:
        cursor = wx.Cursor(stock_id)
        if cursor is not None and cursor.IsOk():
            return cursor
    except Exception:
        pass
    return wx.Cursor(wx.CURSOR_ARROW)


class Area3DViewer(wx.Panel):
    """View-only 3D rendering of an ARE/GIT area."""

    _SHARED_OBJECT_CLIPBOARD = []

    def __init__(self, parent, model, resources=None, are_gff=None, git_gff=None,
                 are_key=None, git_key=None, workspace=None, resolver=None,
                 scene=None, tileset_catalog=None, textures=None, models=None):
        super().__init__(parent)
        self.area_model = model
        self.resources = resources
        self.are_gff = are_gff
        self.git_gff = git_gff
        self.are_key = are_key
        self.git_key = git_key
        self.workspace = workspace
        self.resolver = resolver
        self.scene = scene if scene is not None else build_area_scene_model(model)
        self.camera = SceneCamera.for_model(self.scene)
        self.textures = textures if textures is not None else TileTextureCache(resources)
        self.models = models if models is not None else ModelLoader(resources)
        self.renderer = GLRenderer(self.textures, self.models)
        self._textures_enabled = True
        self._models_enabled = True
        self._walkmesh_enabled = False
        self._overlays_enabled = True
        self._show_sound_radii = True
        self._show_waypoint_paths = True
        self._show_start_location = True
        self._snap_enabled = False
        self._atmosphere_enabled = False
        self._lighting_mode = None  # None | 'day' | 'night'
        self._live_are_override = None
        self._grid_enabled = False
        self._hidden_categories = set()
        self._tilefade_enabled = False
        self._shadows_enabled = False
        self._light_markers_enabled = False
        self._tile_light_palette = None
        self._walkmesh_tris = None
        self._selection = None
        self._selected_objects = set()
        self._clipboard_object = None
        self._clipboard_objects = Area3DViewer._SHARED_OBJECT_CLIPBOARD
        self._drag = None
        self._gl_ready = False
        self._fallback = None
        self._tool_mode = 'select'
        self._cursor_mode = CursorMode.SELECT
        self._orbit_cursor_ready = False
        self._orbit_cursor_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_orbit_cursor_timer, self._orbit_cursor_timer)
        self._gizmo_mode = None  # None | 'move' | 'rotate' | 'scale'
        self._gizmo_style = 'classic'  # 'classic' | 'visual_transform'
        self._gizmo_space = 'local'  # 'local' | 'global'
        self._active_gizmo_axis = None
        self._marquee_rect = None
        self._start_preview_point = None
        self._active_poly_vertex = None
        self._active_tile_brush = None
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        self._tileset_catalog = (
            tileset_catalog if tileset_catalog is not None
            else self._load_tileset_catalog()
        )
        self.palette_panel = None
        self.palette_button = None
        # Toggleable sidebar flag; kept False so the Palettes/Inspector sidebar stays open.
        self._allow_hide_palettes = False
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

        self.view_button = wx.Button(self, -1, 'View ▾', style=wx.BU_EXACTFIT)
        self.view_button.Bind(wx.EVT_BUTTON, self._on_view_menu)
        self.walkmesh_button = wx.ToggleButton(self, -1, 'Walkmesh')
        self.walkmesh_button.SetValue(False)
        self.snap_button = wx.ToggleButton(self, -1, 'Snap')
        self.snap_button.SetValue(False)
        self.atmo_button = wx.Button(self, -1, 'Light: Off', style=wx.BU_EXACTFIT)
        self.layers_button = wx.Button(self, -1, 'Display Options', style=wx.BU_EXACTFIT)
        self.layers_button.Bind(wx.EVT_BUTTON, self._on_layers_menu)
        self.minimap_button = wx.Button(self, -1, 'Minimap', style=wx.BU_EXACTFIT)

        self._toolbar = wx.WrapSizer(wx.HORIZONTAL)
        toolbar = self._toolbar
        toolbar.Add(self.view_button, 0, wx.ALL, 2)
        toolbar.Add(self.walkmesh_button, 0, wx.ALL, 2)
        toolbar.Add(self.snap_button, 0, wx.ALL, 2)
        toolbar.Add(self.atmo_button, 0, wx.ALL, 2)
        toolbar.Add(self.layers_button, 0, wx.ALL, 2)
        toolbar.Add(self.minimap_button, 0, wx.ALL, 2)

        self._edit_buttons = {}
        self._tool_toggle_buttons = {}
        if self.can_edit_git or self.can_edit_are:
            toolbar.AddSpacer(6)
            self.select_tool_button = wx.Button(self, -1, 'Select', style=wx.BU_EXACTFIT)
            self.select_tool_button.Bind(wx.EVT_BUTTON, self._on_select_tool_clicked)
            toolbar.Add(self.select_tool_button, 0, wx.ALL, 2)
            self._edit_buttons['select'] = self.select_tool_button

            for tkey, tlabel, thandler in (
                ('marquee', 'Box Sel', self._on_toggle_marquee),
                ('set_start', 'Set Start', self._on_toggle_set_start),
                ('tile_raise', 'Raise', lambda e: self._on_toggle_tile_height_brush('tile_raise', e)),
                ('tile_lower', 'Lower', lambda e: self._on_toggle_tile_height_brush('tile_lower', e)),
                ('eyedropper', 'Eyedropper', self._on_toggle_eyedropper),
                ('stamp', 'Stamp', self._on_toggle_stamp),
            ):
                tbtn = wx.ToggleButton(self, -1, tlabel, style=wx.BU_EXACTFIT)
                tbtn.Bind(wx.EVT_TOGGLEBUTTON, thandler)
                toolbar.Add(tbtn, 0, wx.ALL, 2)
                self._tool_toggle_buttons[tkey] = tbtn

            self.gizmo_choice = wx.Choice(
                self, -1, choices=['Gizmo: Off', 'Gizmo: Move', 'Gizmo: Rotate', 'Gizmo: Scale'],
            )
            self.gizmo_choice.SetSelection(0)
            self.gizmo_choice.Bind(wx.EVT_CHOICE, self._on_gizmo_mode_changed)
            toolbar.Add(self.gizmo_choice, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 2)
            self._edit_buttons['gizmo'] = self.gizmo_choice

            self.gizmo_style_choice = wx.Choice(
                self, -1, choices=['Classic Gizmo', 'Visual Transform (EE)'],
            )
            self.gizmo_style_choice.SetSelection(0)
            self.gizmo_style_choice.Bind(wx.EVT_CHOICE, self._on_gizmo_style_changed)
            toolbar.Add(self.gizmo_style_choice, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 2)

            self.gizmo_space_button = wx.Button(self, -1, 'Space: Local', style=wx.BU_EXACTFIT)
            self.gizmo_space_button.SetToolTip('Toggle Visual Transform gizmo axes between Local (object) and Global (world) space')
            self.gizmo_space_button.Bind(wx.EVT_BUTTON, self._on_toggle_gizmo_space)
            self.gizmo_space_button.Enable(False)
            toolbar.Add(self.gizmo_space_button, 0, wx.ALL, 2)
            self._edit_buttons['gizmo_space'] = self.gizmo_space_button

            toolbar.AddSpacer(6)
            for key, label, handler in (
                ('drop_ground', 'Drop to Ground', lambda _e: self.drop_selected_to_ground()),
                ('align', 'Align ▾', self._on_align_menu),
                ('tile_up', 'H+', lambda _e: self._on_adjust_tile_height(1)),
                ('tile_dn', 'H-', lambda _e: self._on_adjust_tile_height(-1)),
                ('tile_lights', 'Lights', self._on_edit_tile_lights),
                ('area_props', 'Area Props', self._on_edit_area_props),
            ):
                btn = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
                btn.Bind(wx.EVT_BUTTON, handler)
                toolbar.Add(btn, 0, wx.ALL, 2)
                self._edit_buttons[key] = btn

        if self._editable and self._allow_hide_palettes:
            self.palette_button = wx.ToggleButton(self, -1, 'Palettes')
            self.palette_button.SetValue(True)
            self.palette_button.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_palettes)
            toolbar.AddSpacer(6)
            toolbar.Add(self.palette_button, 0, wx.ALL, 2)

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
                on_blueprint_action=self._on_palette_blueprint_action,
                git_gff=self.git_gff,
                workspace=self.workspace,
                git_key=self.git_key,
            )
            self._splitter.SplitVertically(self._viewport_panel, self.palette_panel, -380)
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
        self.canvas.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self._on_capture_lost)
        self.canvas.Bind(wx.EVT_MOUSEWHEEL, self.on_wheel)
        self.canvas.Bind(wx.EVT_KEY_DOWN, self.on_key_down)
        self.canvas.Bind(wx.EVT_KEY_UP, self.on_key_up)
        self.walkmesh_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_walkmesh)
        self.snap_button.Bind(wx.EVT_TOGGLEBUTTON, self.on_snap)
        self.atmo_button.Bind(wx.EVT_BUTTON, self.on_atmosphere)
        self.minimap_button.Bind(wx.EVT_BUTTON, self._on_show_minimap)
        self.Bind(wx.EVT_SIZE, self._on_panel_size)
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

    def _active_object_indices(self):
        """Return sorted list of currently selected object indices."""
        valid = [
            idx for idx in sorted(self._selected_objects)
            if 0 <= idx < len(self.area_model.objects)
        ]
        if valid:
            return valid
        if (
            self._selection is not None
            and self._selection[0] == 'object'
            and 0 <= self._selection[1] < len(self.area_model.objects)
        ):
            return [self._selection[1]]
        return []

    @staticmethod
    def _context_buttons_enabled():
        try:
            from neveredit.util import Preferences
            return bool(Preferences.getPreferences().values.get('ContextButtons', True))
        except Exception:
            return True

    def _apply_context_button_visibility(self):
        ctx_only = self._context_buttons_enabled()
        changed = False
        for btn in list(self._edit_buttons.values()) + list(self._tool_toggle_buttons.values()):
            want = bool(btn.IsEnabled()) if ctx_only else True
            if btn.IsShown() != want:
                btn.Show(want)
                changed = True
        if changed:
            self.Layout()

    def _update_edit_buttons(self):
        if not self._edit_buttons:
            return
        active_objs = self._active_object_indices()
        has_obj = bool(active_objs)
        is_single_obj = len(active_objs) == 1
        is_tile = self._selection is not None and self._selection[0] == 'tile'
        for k in ('copy_obj', 'del_obj', 'drop_ground'):
            if k in self._edit_buttons:
                self._edit_buttons[k].Enable(self.can_edit_git and has_obj)
        if 'align' in self._edit_buttons:
            self._edit_buttons['align'].Enable(self.can_edit_git and len(active_objs) >= 2)
        if 'paste_obj' in self._edit_buttons:
            has_clip = bool(self._clipboard_objects) or self._clipboard_object is not None
            self._edit_buttons['paste_obj'].Enable(self.can_edit_git and has_clip)
        for k in ('rot_tile', 'tile_up', 'tile_dn', 'tile_lights'):
            if k in self._edit_buttons:
                self._edit_buttons[k].Enable(self.can_edit_are and is_tile)
        if 'edit_poly' in self._edit_buttons:
            is_poly = (
                is_single_obj
                and self.area_model.objects[active_objs[0]].list_name in ('TriggerList', 'Encounter List')
            )
            self._edit_buttons['edit_poly'].Enable(self.can_edit_git and is_poly)
        if 'gizmo_space' in self._edit_buttons:
            can_local = self._gizmo_style == 'visual_transform' and len(active_objs) <= 1
            self._edit_buttons['gizmo_space'].Enable(can_local)
            label = 'Space: ' + (self._gizmo_space.title() if can_local else 'Global')
            self._edit_buttons['gizmo_space'].SetLabel(label)
        if 'tile_raise' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['tile_raise'].Enable(self.can_edit_are)
        if 'tile_lower' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['tile_lower'].Enable(self.can_edit_are)
        if 'set_start' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['set_start'].Enable(self.resources is not None)
        if 'marquee' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['marquee'].Enable(self.can_edit_git)
        if 'eyedropper' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['eyedropper'].Enable(self.can_edit_are)
        if 'stamp' in self._tool_toggle_buttons:
            self._tool_toggle_buttons['stamp'].Enable(self.can_edit_git)
        if self.palette_panel is not None and hasattr(self.palette_panel, 'inspector'):
            if is_single_obj:
                self.palette_panel.inspector.set_object(self.area_model.objects[active_objs[0]])
            else:
                self.palette_panel.inspector.set_object(None, multi_count=len(active_objs))
        if 'area_props' in self._edit_buttons:
            self._edit_buttons['area_props'].Enable(self.can_edit_are)
        self._apply_context_button_visibility()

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
        if not getattr(self, '_allow_hide_palettes', False):
            event.Veto()
            return
        if self.palette_button is not None:
            self.palette_button.SetValue(False)
        if self.palette_panel is not None:
            self.palette_panel.clear_brush_selections()
        self.set_select_mode()
        event.Skip()

    def set_palettes_visible(self, show):
        """Show or hide the right-hand Palettes/Inspector sidebar."""
        if self._splitter is None or self.palette_panel is None:
            return
        show = bool(show)
        if not show and not getattr(self, '_allow_hide_palettes', False):
            return
        if self.palette_button is not None:
            self.palette_button.SetValue(show)
        if show and not self._splitter.IsSplit():
            self.palette_panel.Show()
            self._splitter.SplitVertically(self._viewport_panel, self.palette_panel, -380)
        elif not show and self._splitter.IsSplit():
            self._splitter.Unsplit(self.palette_panel)
            self.palette_panel.Hide()
            self.palette_panel.clear_brush_selections()
            self.set_select_mode()
        elif not show:
            self.palette_panel.clear_brush_selections()
            self.set_select_mode()
        self.Layout()

    def _on_toggle_palettes(self, _event=None):
        show = bool(self.palette_button.GetValue()) if self.palette_button is not None else (not self._is_palette_open())
        self.set_palettes_visible(show)

    def _on_panel_size(self, event):
        self.Layout()
        event.Skip()

    def _sync_tool_buttons(self):
        for key, btn in self._tool_toggle_buttons.items():
            if key == 'stamp':
                btn.SetValue(bool(getattr(self, '_stamp_mode', False)))
            else:
                btn.SetValue(self._tool_mode == key)
        self._update_canvas_cursor()

    @property
    def cursor_mode(self):
        return self._cursor_mode

    def _on_orbit_cursor_timer(self, _event=None):
        drag = getattr(self, '_drag', None)
        if isinstance(drag, dict) and drag.get('kind') in ('orbit', 'rmb_pan'):
            self._orbit_cursor_ready = True
            self._update_canvas_cursor()

    def _update_canvas_cursor(self):
        drag = getattr(self, '_drag', None)
        drag_kind = drag.get('kind') if isinstance(drag, dict) else None
        if drag_kind in ('orbit', 'rmb_pan') and not getattr(self, '_orbit_cursor_ready', False):
            drag_kind = None
        effective_tool = (
            'eyedropper'
            if (self._tool_mode == 'select' and getattr(self, '_alt_eyedropper_active', False) and drag_kind is None)
            else self._tool_mode
        )
        self._cursor_mode = cursor_mode_for_tool(effective_tool, drag_kind=drag_kind)
        canvas = getattr(self, 'canvas', None)
        if canvas is None:
            return
        try:
            canvas.SetCursor(_make_cursor(self._cursor_mode))
        except Exception:
            pass

    def _on_toggle_grid(self, event):
        self._grid_enabled = bool(event.IsChecked())
        self.canvas.Refresh()

    def _on_show_minimap(self, _event=None):
        img = build_area_minimap_image(self.area_model, resources=self.resources, tile_px=32)
        wx_img = wx.Image(img.width, img.height, img.tobytes())
        bmp = wx.Bitmap(wx_img)
        dlg = wx.Dialog(
            self, -1,
            'Minimap — {}'.format(self.area_model.resref or 'Area'),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        sizer = wx.BoxSizer(wx.VERTICAL)
        ctrl = wx.StaticBitmap(dlg, -1, bmp)
        sizer.Add(ctrl, 1, wx.ALL | wx.ALIGN_CENTER, 8)
        btn = wx.Button(dlg, wx.ID_CLOSE, 'Close')
        btn.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(wx.ID_CLOSE))
        sizer.Add(btn, 0, wx.ALL | wx.ALIGN_RIGHT, 6)
        dlg.SetSizerAndFit(sizer)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_gizmo_style_changed(self, _event=None):
        sel = self.gizmo_style_choice.GetSelection() if hasattr(self, 'gizmo_style_choice') else 0
        self._gizmo_style = 'visual_transform' if sel == 1 else 'classic'
        self._update_edit_buttons()
        self._active_gizmo_axis = None
        self.Layout()
        self.canvas.Refresh()

    def _on_toggle_gizmo_space(self, _event=None):
        self._gizmo_space = 'global' if self._gizmo_space == 'local' else 'local'
        if hasattr(self, 'gizmo_space_button'):
            self.gizmo_space_button.SetLabel('Space: ' + self._gizmo_space.title())
        self._active_gizmo_axis = None
        self.Layout()
        self.canvas.Refresh()

    def _on_gizmo_mode_changed(self, _event=None):
        order = (None, 'move', 'rotate', 'scale')
        if hasattr(self, 'gizmo_choice'):
            idx = max(0, min(self.gizmo_choice.GetSelection(), len(order) - 1))
            self._gizmo_mode = order[idx]
        self._active_gizmo_axis = None
        self.canvas.Refresh()

    def _on_cycle_gizmo(self, _event=None):
        order = (None, 'move', 'rotate', 'scale')
        idx = (order.index(self._gizmo_mode) + 1) % len(order)
        self._gizmo_mode = order[idx]
        if hasattr(self, 'gizmo_choice'):
            self.gizmo_choice.SetSelection(idx)
        self.Layout()
        self.canvas.Refresh()

    def _on_select_tool_clicked(self, _event=None):
        self.set_stamp_mode(False)
        if self.palette_panel is not None:
            self.palette_panel.clear_brush_selections()
        self.set_select_mode()

    def _on_toggle_eyedropper(self, event):
        if event.IsChecked():
            self._activate_eyedropper()
        else:
            self.set_select_mode()

    def _on_toggle_stamp(self, event):
        enabled = bool(event.IsChecked())
        if enabled:
            cur = float(getattr(self, '_stamp_min_spacing', 2.5))
            dlg = wx.TextEntryDialog(
                self,
                'Stamp spacing distance (meters):',
                'Object Stamp Distance',
                '{:.2f}'.format(cur),
            )
            if dlg.ShowModal() != wx.ID_OK:
                dlg.Destroy()
                self.set_stamp_mode(False)
                self._sync_tool_buttons()
                return
            raw = dlg.GetValue().strip()
            dlg.Destroy()
            try:
                spacing = max(0.0, float(raw))
            except ValueError:
                spacing = cur
            self.set_stamp_mode(True, min_spacing=spacing)
            if self._active_object_brush is not None:
                _cat, _resref, name = self._active_object_brush
                self._set_tool_status('Tool: Stamp {} ({:.1f}m, drag to paint)'.format(name, spacing))
            else:
                self._set_tool_status('Tool: Stamp ({:.1f}m — select an object in Objects palette)'.format(spacing))
        else:
            self.set_stamp_mode(False)
            self._set_tool_status('Tool: Select')
        self._sync_tool_buttons()

    def _on_align_menu(self, _event=None):
        menu = wx.Menu()
        for ax in ('x', 'y', 'z'):
            item = menu.Append(wx.ID_ANY, 'Align {}'.format(ax.upper()))
            menu.Bind(wx.EVT_MENU, lambda _e, a=ax: self.align_selected_objects(a), item)
        self.PopupMenu(menu)
        menu.Destroy()

    def _on_view_menu(self, _event=None):
        menu = wx.Menu()
        reset_item = menu.Append(wx.ID_ANY, 'Reset View')
        menu.Bind(wx.EVT_MENU, self.on_reset, reset_item)
        presets_menu = wx.Menu()
        for preset_key, preset_lbl in (
            ('isometric', 'Isometric (Perspective)'),
            ('ortho_top', 'Orthographic Top-Down'),
            ('top', 'Perspective Top-Down'),
            ('north', 'North Elevation'),
            ('east', 'East Elevation'),
        ):
            p_item = presets_menu.Append(wx.ID_ANY, preset_lbl)
            menu.Bind(wx.EVT_MENU, lambda _e, k=preset_key: self.set_camera_preset(k), p_item)
        menu.AppendSubMenu(presets_menu, 'View Presets')
        self.PopupMenu(menu)
        menu.Destroy()

    def _set_tool_status(self, text):
        if self.palette_panel is not None:
            self.palette_panel.set_tool_label(text)
        else:
            top = wx.GetTopLevelParent(self)
            if top is not None and hasattr(top, 'set_status'):
                top.set_status(text, 0)

    def _on_toggle_marquee(self, event):
        if event.IsChecked():
            self._tool_mode = 'marquee'
            self._active_tile_brush = None
            self._active_object_brush = None
            self._start_preview_point = None
            if self.palette_panel is not None:
                self.palette_panel.clear_brush_selections()
                self.palette_panel.set_tool_label('Tool: Box Select (drag)')
        else:
            self.set_select_mode()
            return
        self._sync_tool_buttons()
        self.canvas.Refresh()

    def _on_toggle_set_start(self, event):
        if event.IsChecked():
            self._tool_mode = 'set_start'
            self._active_tile_brush = None
            self._active_object_brush = None
            self._start_preview_point = None
            if self.palette_panel is not None:
                self.palette_panel.clear_brush_selections()
                self.palette_panel.set_tool_label('Tool: Set Start (click to place)')
        else:
            self.set_select_mode()
            return
        self._sync_tool_buttons()
        self.canvas.Refresh()

    def _on_toggle_tile_height_brush(self, mode, event):
        if event.IsChecked():
            self._tool_mode = mode
            self._active_tile_brush = None
            self._active_object_brush = None
            self._start_preview_point = None
            if self.palette_panel is not None:
                self.palette_panel.clear_brush_selections()
                verb = 'Raise Tile' if mode == 'tile_raise' else 'Lower Tile'
                self.palette_panel.set_tool_label('Tool: {} (click tile)'.format(verb))
        else:
            self.set_select_mode()
            return
        self._sync_tool_buttons()
        self.canvas.Refresh()

    def set_select_mode(self):
        self._tool_mode = 'select'
        self._cursor_mode = CursorMode.SELECT
        self._orbit_cursor_ready = False
        self._orbit_cursor_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_orbit_cursor_timer, self._orbit_cursor_timer)
        self._active_tile_brush = None
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        self._start_preview_point = None
        self._marquee_rect = None
        self._sync_tool_buttons()
        if self.palette_panel is not None:
            self.palette_panel.set_tool_label('Tool: Select')
        self.canvas.Refresh()

    def _on_palette_tile_selected(self, kind, brush_obj, orientation, height):
        if not self._is_palette_open():
            return
        if kind == 'tile_light':
            slot_kwarg, color_id, color_name = brush_obj
            self._tool_mode = 'tile_light'
            self._active_tile_brush = ('tile_light', slot_kwarg, int(color_id), str(color_name))
            self._active_object_brush = None
            self._polygon_points = []
            self._polygon_hover_point = None
            self._start_preview_point = None
            self._sync_tool_buttons()
            if self.palette_panel is not None:
                self.palette_panel.object_palette.clear_selection()
                self.palette_panel.set_tool_label('Light: {} -> {}'.format(slot_kwarg, color_name))
            self.canvas.Refresh()
            return
        self._tool_mode = 'paint_tile'
        self._active_tile_brush = (kind, brush_obj, orientation, height)
        self._active_object_brush = None
        self._polygon_points = []
        self._polygon_hover_point = None
        self._start_preview_point = None
        self._sync_tool_buttons()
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
        self._sync_tool_buttons()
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

    def _on_palette_blueprint_action(self, action, category_key, resref):
        spec = CATEGORY_BY_KEY.get(category_key)
        if spec is None or self.resources is None:
            return
        top = self.GetTopLevelParent()
        open_fn = getattr(top, '_open_resource_entry', None)
        if action == 'new':
            dlg = wx.TextEntryDialog(self, 'New {} ResRef (<=16 chars):'.format(spec.label), 'New Blueprint', 'new_' + spec.key)
            if dlg.ShowModal() == wx.ID_OK:
                from neveredit.edit import create_template_resource, validate_resref
                try:
                    clean = validate_resref(dlg.GetValue())
                    raw = create_template_resource(clean, spec.blueprint_ext)
                    entry = self.resources.add_module_resource(clean, spec.blueprint_ext, raw)
                    if self.palette_panel is not None:
                        self.palette_panel.object_palette.set_resources(self.resources, self.resolver)
                    if callable(open_fn) and entry is not None:
                        open_fn(entry)
                except Exception as exc:
                    wx.MessageBox(str(exc), 'New Blueprint Error', wx.OK | wx.ICON_ERROR, self)
            dlg.Destroy()
            return
        if not resref:
            return
        entry = self.resources.find_entry(resref, spec.blueprint_ext)
        if entry is None:
            return
        if action == 'edit':
            if callable(open_fn):
                open_fn(entry)
        elif action == 'copy':
            dlg = wx.TextEntryDialog(self, 'New ResRef for copy of {}:'.format(entry.name), 'Edit Copy', (entry.resref[:12] + '_cpy')[:16])
            if dlg.ShowModal() == wx.ID_OK:
                try:
                    created = self.resources.duplicate_module_resource(entry, dlg.GetValue())
                    if self.palette_panel is not None:
                        self.palette_panel.object_palette.set_resources(self.resources, self.resolver)
                    if callable(open_fn) and created is not None:
                        open_fn(created)
                except Exception as exc:
                    wx.MessageBox(str(exc), 'Edit Copy Error', wx.OK | wx.ICON_ERROR, self)
            dlg.Destroy()
        elif action == 'delete' and getattr(entry, 'source', None) == 'module':
            if wx.MessageBox('Delete blueprint {}?'.format(entry.name), 'Delete Blueprint', wx.YES_NO | wx.ICON_WARNING, self) == wx.YES:
                try:
                    self.resources.delete_module_resource(entry)
                    if self.palette_panel is not None:
                        self.palette_panel.object_palette.set_resources(self.resources, self.resolver)
                except Exception as exc:
                    wx.MessageBox(str(exc), 'Delete Blueprint Error', wx.OK | wx.ICON_ERROR, self)

    def paint_tile_at(self, gx, gy, brush_kind, brush_obj, orientation=0, height=None, brush_size=1):
        """Apply a tile brush at grid cell ``(gx, gy)`` via ``BatchEditAreaTilesCommand``."""
        if not self.can_edit_are:
            return False
        catalog = self._tileset_catalog
        if brush_kind == 'terrain':
            from .autotile import expand_brush_footprint
            bsize = int(brush_size or 1)
            if bsize > 1:
                w = int(self.area_model.width or 0)
                h_map = int(self.area_model.height or 0)
                edits = []
                for tx, ty in expand_brush_footprint(gx, gy, bsize, w, h_map):
                    edits.extend(paint_terrain(
                        self.area_model, catalog, tx, ty, brush_obj.name,
                        tile_height=height, rng=random,
                    ))
            else:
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
        if category_key == 'door' and self._tileset_catalog is not None:
            from .tileset_model import snap_door_to_tile_doorway
            tx = int(math.floor(world_x / 10.0))
            ty = int(math.floor(world_y / 10.0))
            for st in self.scene.tiles:
                if st.x == tx and st.y == ty:
                    tdef = self._tileset_catalog.tiles.get(st.tile_id)
                    snapped = snap_door_to_tile_doorway(
                        st.x, st.y, world_x, world_y, st.z, st.orientation, tdef,
                    )
                    if snapped is not None:
                        world_x, world_y, world_z, bearing_deg = snapped
                    break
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

    def on_key_up(self, event):
        if event.GetKeyCode() == wx.WXK_ALT and getattr(self, '_alt_eyedropper_active', False):
            self._alt_eyedropper_active = False
            self._update_canvas_cursor()
        event.Skip()

    def on_key_down(self, event):
        code = event.GetKeyCode()
        if code == wx.WXK_ALT and self._tool_mode == 'select' and self.can_edit_are:
            self._alt_eyedropper_active = True
            self._update_canvas_cursor()
            event.Skip()
            return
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
        # Aurora hotkeys
        if event.ControlDown() and code in (ord('D'), ord('d')):
            self.duplicate_selected_objects()
            return
        if event.ControlDown() and code in (ord('X'), ord('x')):
            self.cut_selected_objects()
            return
        if code in (wx.WXK_DELETE, wx.WXK_BACK):
            self._on_delete_selected_object(None)
            return
        if code == wx.WXK_PAGEUP and self.can_edit_git:
            self.nudge_selected_z(0.05 if event.ShiftDown() else 0.25)
            return
        if code == wx.WXK_PAGEDOWN and self.can_edit_git:
            self.nudge_selected_z(-0.05 if event.ShiftDown() else -0.25)
            return
        if code == wx.WXK_F7:
            top = wx.GetTopLevelParent(self)
            if top is not None and hasattr(top, 'on_compile_all_scripts'):
                top.on_compile_all_scripts(None)
            return
        if code == wx.WXK_F9:
            top = wx.GetTopLevelParent(self)
            if top is not None and hasattr(top, 'on_test_module'):
                top.on_test_module(None)
            return
        if code in (ord('F'), ord('f')) and not event.ControlDown() and not event.AltDown():
            if self.focus_selected_object():
                return
        # WASD / Arrow camera pan
        step = max(0.5, self.camera.distance * 0.08)
        if code in (ord('W'), ord('w'), wx.WXK_UP):
            self.camera.pan(0.0, -step)
            self.canvas.Refresh()
            return
        if code in (ord('S'), ord('s'), wx.WXK_DOWN):
            self.camera.pan(0.0, step)
            self.canvas.Refresh()
            return
        if code in (ord('A'), ord('a'), wx.WXK_LEFT):
            self.camera.pan(-step, 0.0)
            self.canvas.Refresh()
            return
        if code in (ord('D'), ord('d'), wx.WXK_RIGHT):
            self.camera.pan(step, 0.0)
            self.canvas.Refresh()
            return
        event.Skip()

    def move_selected_objects(self, dx, dy, dz):
        """Move all selected objects by ``(dx, dy, dz)`` in one undoable step."""
        indices = self._active_object_indices()
        if not self.can_edit_git or not indices:
            return False
        cmds = []
        for idx in indices:
            obj = self.area_model.objects[idx]
            if obj.list_name and obj.list_index >= 0:
                cmds.append(MoveAreaObjectCommand(
                    self.git_gff, obj.list_name, obj.list_index,
                    obj.x + dx, obj.y + dy, obj.z + dz,
                ))
        if not cmds:
            return False
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(
            cmds, label='Move {} objects'.format(len(cmds)),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def rotate_selected_objects(self, delta_deg):
        """Rotate all selected objects by *delta_deg* (around group centroid if >1)."""
        indices = self._active_object_indices()
        if not self.can_edit_git or not indices:
            return False
        objs = [self.area_model.objects[i] for i in indices]
        cx = sum(o.x for o in objs) / len(objs)
        cy = sum(o.y for o in objs) / len(objs)
        rad = math.radians(float(delta_deg))
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        cmds = []
        for o in objs:
            if not o.list_name or o.list_index < 0:
                continue
            if len(objs) > 1:
                rx = cx + (o.x - cx) * cos_a - (o.y - cy) * sin_a
                ry = cy + (o.x - cx) * sin_a + (o.y - cy) * cos_a
                cmds.append(MoveAreaObjectCommand(
                    self.git_gff, o.list_name, o.list_index, rx, ry, o.z,
                ))
            cmds.append(RotateAreaObjectCommand(
                self.git_gff, o.list_name, o.list_index,
                (o.bearing + delta_deg) % 360.0,
            ))
        if not cmds:
            return False
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(
            cmds, label='Rotate {} objects'.format(len(objs)),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def scale_selected_objects(self, factor):
        """Scale all selected objects by *factor* in one undoable step."""
        indices = self._active_object_indices()
        if not self.can_edit_git or not indices:
            return False
        cmds = []
        for idx in indices:
            obj = self.area_model.objects[idx]
            if not obj.list_name or obj.list_index < 0:
                continue
            path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
            st = resolve_node(self.git_gff, path).value
            cur = float(st.entries.get('Scale', (1.0,))[0] or 1.0)
            cmds.append(ScaleAreaObjectCommand(
                self.git_gff, obj.list_name, obj.list_index, cur * factor,
            ))
        if not cmds:
            return False
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(
            cmds, label='Scale {} objects'.format(len(cmds)),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)
        return True

    def delete_selected_objects(self):
        """Delete all selected objects in one undoable step."""
        indices = self._active_object_indices()
        if not self.can_edit_git or not indices:
            return False
        targets = []
        for idx in indices:
            obj = self.area_model.objects[idx]
            if obj.list_name and obj.list_index >= 0:
                targets.append((obj.list_name, obj.list_index))
        if not targets:
            return False
        # Sort descending by list_index so popping doesn't invalidate earlier indices
        targets.sort(key=lambda t: (t[0], -t[1]))
        cmds = [
            DeleteAreaObjectCommand(self.git_gff, lname, lidx)
            for lname, lidx in targets
        ]
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(
            cmds, label='Delete {} objects'.format(len(cmds)),
        )
        self._selected_objects.clear()
        self._selection = None
        self.workspace.execute_command(self.git_key, cmd, source=self)
        self._hide_detail()
        self._update_edit_buttons()
        return True

    def duplicate_selected_objects(self):
        """Copy and immediately paste the currently selected object(s)."""
        self._on_copy_selected_object()
        self._on_paste_object()

    def _nudge_selected_object(self, dx, dy, dz):
        self.move_selected_objects(dx, dy, dz)

    def _on_rotate_selected_object(self, _event):
        self.rotate_selected_objects(45.0)

    def _on_delete_selected_object(self, _event):
        self.delete_selected_objects()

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
        self.refresh_from_models(preserve_camera=True)

    def refresh_from_models(self, preserve_camera=True):
        """Rebuild ``area_model`` and ``scene`` from the current ARE/GIT GFF models."""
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
        if not preserve_camera:
            self.camera = SceneCamera.for_model(self.scene)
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
            elif (
                self._drag is not None
                and self._drag.get('kind') == 'poly_vertex'
                and self._drag.get('live_pts')
            ):
                draft = list(self._drag['live_pts'])
            self.renderer.render(
                self.scene, self.camera, width, height,
                textures=self._textures_enabled,
                models=self._models_enabled,
                draft_polygon=draft,
                walkmesh=self._walkmesh_tris if self._walkmesh_enabled else None,
                overlays=self._build_overlays(),
                atmosphere=self._build_atmosphere() if self._atmosphere_enabled else None,
                hidden_categories=self._hidden_categories,
                tilefade=self._tilefade_enabled,
                shadows=self._shadows_enabled,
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

    def _on_capture_lost(self, event):
        self._drag = None
        self._marquee_rect = None
        self._active_gizmo_axis = None
        self._active_poly_vertex = None
        if getattr(self, '_orbit_cursor_timer', None) is not None and self._orbit_cursor_timer.IsRunning():
            self._orbit_cursor_timer.Stop()
        self._orbit_cursor_ready = False

    def on_destroy(self, event):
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
        order = (None, 'day', 'night')
        idx = (order.index(self._lighting_mode) + 1) % len(order)
        self._lighting_mode = order[idx]
        self._atmosphere_enabled = self._lighting_mode is not None
        label = 'Light: ' + (self._lighting_mode.title() if self._lighting_mode else 'Off')
        self.atmo_button.SetLabel(label)
        self.Layout()
        self.canvas.Refresh()
        event.Skip()

    def _build_atmosphere(self):
        if self.are_gff is None or self.are_gff.getRoot() is None:
            return None
        root = self.are_gff.getRoot()
        ov = self._live_are_override or {}

        def _are_val(field, default):
            if field in ov:
                return ov[field]
            return root.entries.get(field, (default,))[0]

        if self._lighting_mode == 'night':
            is_night = True
        elif self._lighting_mode == 'day':
            is_night = False
        else:
            is_night = bool(int(_are_val('IsNight', 0) or 0))
        fog_amt = int(_are_val('MoonFogAmount' if is_night else 'SunFogAmount', 0) or 0)
        fog_raw = int(_are_val('MoonFogColor' if is_night else 'SunFogColor', 0x404050) or 0)
        amb_raw = int(_are_val('MoonAmbientColor' if is_night else 'SunAmbientColor', 0x303038 if is_night else 0x686860) or 0)
        dif_raw = int(_are_val('MoonDiffuseColor' if is_night else 'SunDiffuseColor', 0x556699 if is_night else 0xF0E8D4) or 0)

        def _rgb(v):
            return ((v & 0xFF) / 255.0, ((v >> 8) & 0xFF) / 255.0, ((v >> 16) & 0xFF) / 255.0)

        # Collect active tile lights (MainLight1/2, SrcLight1/2) nearest to camera target
        tile_lights = self._collect_tile_lights(limit=7)

        fog_clip_dist = float(_are_val('FogClipDist', 0.0) or 0.0)
        chance_rain = int(_are_val('ChanceRain', 0) or 0)
        chance_snow = int(_are_val('ChanceSnow', 0) or 0)
        grass_density = float(root.entries.get('Grass_Density', (0.0,))[0] or 0.0)
        grass_quad_size = float(root.entries.get('Grass_QuadSize', (0.5,))[0] or 0.5)
        grass_dif_raw = int(root.entries.get('Grass_Diffuse', (0x388448,))[0] or 0x388448)

        sky_top = (0.04, 0.06, 0.14) if is_night else (0.28, 0.48, 0.78)
        sky_bot = (0.10, 0.12, 0.20) if is_night else (0.68, 0.76, 0.86)
        return {
            'lighting_mode': self._lighting_mode or ('night' if is_night else 'day'),
            'clear_rgb': _rgb(fog_raw if fog_amt > 0 else amb_raw),
            'skybox_colors': (sky_top, sky_bot),
            'fog_color': _rgb(fog_raw),
            'fog_amount': fog_amt,
            'fog_clip_dist': fog_clip_dist,
            'ambient_color': _rgb(amb_raw),
            'diffuse_color': _rgb(dif_raw),
            'tile_lights': tile_lights[:7],
            'chance_rain': chance_rain,
            'chance_snow': chance_snow,
            'grass_density': grass_density,
            'grass_quad_size': grass_quad_size,
            'grass_diffuse': _rgb(grass_dif_raw),
        }

    def move_object_snapped(self, obj_index, new_x, new_y, new_z=None, grid_step=1.0):
        """Move object, snapping X/Y to *grid_step* and Z to walkmesh when Snap is on."""
        x, y, z = float(new_x), float(new_y), new_z
        if self._snap_enabled and grid_step > 0:
            x = round(x / grid_step) * grid_step
            y = round(y / grid_step) * grid_step
            if self._walkmesh_tris is None and self.resources is not None:
                self._walkmesh_tris = (
                    build_area_walkmesh(self.area_model, self.resources)
                    + build_object_walkmeshes(self.area_model, self.resources)
                )
            if self._walkmesh_tris:
                wz = walkmesh_height_at(self._walkmesh_tris, x, y)
                if wz is not None:
                    z = wz
        return self.move_object(obj_index, x, y, z)

    def _tile_light_rgb(self, light_id):
        """Return normalized ``(r, g, b)`` for a ``lightcolor.2da`` ID."""
        if self._tile_light_palette is None:
            from .tile_lights_dialog import load_tile_light_colors
            self._tile_light_palette = {
                int(lid): (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
                for lid, _name, rgb in load_tile_light_colors(self.resources)
            }
        return self._tile_light_palette.get(int(light_id), (1.0, 0.82, 0.55))

    def _collect_tile_lights(self, limit=None):
        """Collect ``(x, y, z, r, g, b)`` for tiles with active MainLight/SrcLight."""
        if self.are_gff is None:
            return []
        root = self.are_gff.getRoot()
        tile_list = root.entries.get('Tile_List')
        if not tile_list or not tile_list[0]:
            return []
        w = max(1, int(self.area_model.width or 1))
        lights = []
        for idx, st in enumerate(tile_list[0]):
            ids = [
                int(st.entries.get(field, (0,))[0] or 0)
                for field in ('Tile_MainLight1', 'Tile_MainLight2', 'Tile_SrcLight1', 'Tile_SrcLight2')
            ]
            active_ids = [lid for lid in ids if lid > 0]
            if not active_ids:
                continue
            rgbs = [self._tile_light_rgb(lid) for lid in active_ids]
            lr = sum(c[0] for c in rgbs) / len(rgbs)
            lg = sum(c[1] for c in rgbs) / len(rgbs)
            lb = sum(c[2] for c in rgbs) / len(rgbs)
            gx, gy = idx % w, idx // w
            h = float(st.entries.get('Tile_Height', (0,))[0] or 0)
            lx = (gx + 0.5) * 10.0
            ly = (gy + 0.5) * 10.0
            lz = h * 5.0 + 3.5
            lights.append((lx, ly, lz, lr, lg, lb))
        if limit is not None:
            return select_nearest_tile_lights(
                lights, self.camera.target_x, self.camera.target_y, limit=limit,
            )
        return lights

    def _on_edit_tile_lights(self, _event=None):
        if not self.can_edit_are or not self._selection or self._selection[0] != 'tile':
            return
        tile_idx = self._selection[1]
        dlg = TileLightsDialog(
            self, self.are_gff, tile_idx, workspace=self.workspace, are_key=self.are_key,
            resources=self.resources,
        )
        ok = dlg.ShowModal() == wx.ID_OK
        dlg.Destroy()
        if ok and not self._atmosphere_enabled:
            self._lighting_mode = 'day'
            self._atmosphere_enabled = True
            self.atmo_button.SetLabel('Light: Day')
            self.Layout()
            self.canvas.Refresh()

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
        active_indices = self._active_object_indices()
        move_live = (
            self._drag.get('live_move')
            if (self._drag is not None and self._drag.get('kind') == 'move_object')
            else None
        )
        for idx in active_indices:
            o = self.area_model.objects[idx]
            if move_live is not None:
                selected_pts.append((o.x + move_live[0], o.y + move_live[1], o.z + move_live[2]))
            else:
                selected_pts.append((o.x, o.y, o.z))

        gizmo = None
        if self._gizmo_mode and active_indices:
            (cx, cy, cz), basis = self._gizmo_frame(active_indices)
            if (
                self._drag is not None
                and self._drag.get('kind') == 'gizmo'
                and self._drag.get('live_move') is not None
            ):
                lmx, lmy, lmz = self._drag['live_move']
                if self._gizmo_style != 'visual_transform':
                    selected_pts = [(x + lmx, y + lmy, z + lmz) for (x, y, z) in selected_pts]
            gizmo = {
                'mode': self._gizmo_mode,
                'style': self._gizmo_style,
                'space': self._gizmo_space,
                'origin': (cx, cy, cz),
                'basis': basis,
                'size': max(1.8, min(6.0, self.camera.distance * 0.12)),
                'active_axis': self._active_gizmo_axis,
            }

        poly_verts = None
        if (
            self._drag is not None
            and self._drag.get('kind') == 'poly_vertex'
            and self._drag.get('live_pts')
        ):
            poly_verts = [
                (pt, i == self._active_poly_vertex)
                for i, pt in enumerate(self._drag['live_pts'])
            ]
        else:
            verts_info = self._selected_polygon_vertices()
            if verts_info is not None:
                _obj, verts = verts_info
                poly_verts = [
                    (pt, i == self._active_poly_vertex)
                    for i, pt in enumerate(verts)
                ]

        marquee = None
        if self._marquee_rect is not None:
            w, h = self.canvas.GetClientSize()
            x0, y0, x1, y1 = self._marquee_rect
            marquee = (x0, y0, x1, y1, w, h)

        grid = None
        if self._grid_enabled:
            grid = {
                'width': self.scene.width,
                'height': self.scene.height,
                'z': 0.06,
            }

        tile_light_markers = []
        if self._light_markers_enabled:
            tile_light_markers = [
                (lx, ly, lz, lr, lg, lb, 4.5)
                for (lx, ly, lz, lr, lg, lb) in self._collect_tile_lights()
            ]

        selected_tile = None
        if (
            self._selection is not None
            and self._selection[0] == 'tile'
            and self.scene is not None
            and 0 <= self._selection[1] < len(self.scene.tiles)
        ):
            t = self.scene.tiles[self._selection[1]]
            selected_tile = {
                'gx': int(t.x),
                'gy': int(t.y),
                'z': float(t.z) + 0.08,
                'grid_on': bool(self._grid_enabled),
            }

        return {
            'sound_radii': sound_radii if (self._overlays_enabled and self._show_sound_radii) else [],
            'waypoint_paths': waypoint_paths if (self._overlays_enabled and self._show_waypoint_paths) else [],
            'tile_lights': tile_light_markers,
            'start_location': start_loc if (self._overlays_enabled and self._show_start_location) else None,
            'selected_objects': selected_pts,
            'selected_tile': selected_tile,
            'grid': grid,
            'start_preview': self._start_preview_point,
            'polygon_vertices': poly_verts,
            'gizmo': gizmo,
            'marquee': marquee,
        }

    def _selected_polygon_vertices(self):
        """Return ``(obj, [(wx, wy, wz), ...])`` if a single polygon object is selected."""
        indices = self._active_object_indices()
        if len(indices) != 1 or self.git_gff is None:
            return None
        obj = self.area_model.objects[indices[0]]
        if obj.list_name not in ('TriggerList', 'Encounter List') or obj.list_index < 0:
            return None
        try:
            path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
            st = resolve_node(self.git_gff, path).value
            geom = st.entries.get('Geometry')
            if not geom or not geom[0]:
                return None
            is_trig = obj.list_name == 'TriggerList'
            fx, fy, fz = ('PointX', 'PointY', 'PointZ') if is_trig else ('X', 'Y', 'Z')
            pts = []
            for v in geom[0]:
                vx = float(v.entries.get(fx, (0.0,))[0] or 0.0)
                vy = float(v.entries.get(fy, (0.0,))[0] or 0.0)
                vz = float(v.entries.get(fz, (0.0,))[0] or 0.0)
                pts.append((obj.x + vx, obj.y + vy, obj.z + vz))
            return (obj, pts)
        except Exception:
            return None

    def _hit_test_polygon_vertex(self, sx, sy, width, height, radius=10.0):
        info = self._selected_polygon_vertices()
        if info is None:
            return None
        _obj, pts = info
        best_idx = None
        best_d2 = radius * radius
        for i, (wx, wy, wz) in enumerate(pts):
            proj = world_to_screen(self.camera, wx, wy, wz + 0.25, width, height)
            if proj is None:
                continue
            d2 = (proj[0] - sx) ** 2 + (proj[1] - sy) ** 2
            if d2 <= best_d2:
                best_d2 = d2
                best_idx = i
        return best_idx

    @staticmethod
    def _point_to_seg_dist2(px, py, ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 <= 1e-9:
            return (px - ax) ** 2 + (py - ay) ** 2
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        cx, cy = ax + t * dx, ay + t * dy
        return (px - cx) ** 2 + (py - cy) ** 2

    def _gizmo_frame(self, indices=None):
        """Return ``(origin, basis)`` for the current gizmo in local or global space."""
        if indices is None:
            indices = self._active_object_indices()
        if not indices:
            return ((0.0, 0.0, 0.0), object_gizmo_basis(space='global'))
        mi_by_obj = {}
        for mi in getattr(self.scene, 'models', ()) or ():
            if mi.object_index in indices and mi.object_index not in mi_by_obj:
                mi_by_obj[mi.object_index] = mi
        xs, ys, zs = [], [], []
        for i in indices:
            mi = mi_by_obj.get(i)
            if mi is not None:
                vtx, vty, vtz = getattr(mi, 'vt_translate', (0.0, 0.0, 0.0))
                xs.append(float(mi.x) + float(vtx))
                ys.append(float(mi.y) + float(vty))
                zs.append(float(mi.z) + float(vtz))
            else:
                obj = self.scene.objects[i] if 0 <= i < len(self.scene.objects) else self.area_model.objects[i]
                vtx, vty, vtz = getattr(obj, 'vt_translate', (0.0, 0.0, 0.0))
                xs.append(float(obj.x) + float(vtx))
                ys.append(float(obj.y) + float(vty))
                zs.append(float(obj.z) + float(vtz))
        origin = (sum(xs) / len(xs), sum(ys) / len(ys), sum(zs) / len(zs))
        if self._gizmo_style == 'visual_transform' and self._gizmo_space == 'local' and len(indices) == 1:
            idx = indices[0]
            mi = mi_by_obj.get(idx)
            if mi is not None:
                bearing = float(mi.bearing)
                vt_rot = getattr(mi, 'vt_rotate', (0.0, 0.0, 0.0))
            else:
                sobj = self.scene.objects[idx] if 0 <= idx < len(self.scene.objects) else self.area_model.objects[idx]
                bearing = float(getattr(sobj, 'bearing', 0.0) or 0.0)
                vt_rot = getattr(self.area_model.objects[idx], 'vt_rotate', (0.0, 0.0, 0.0))
            basis = object_gizmo_basis(bearing, vt_rot, space='local')
        else:
            basis = object_gizmo_basis(space='global')
        return (origin, basis)

    def _hit_test_gizmo(self, sx, sy, width, height, threshold=12.0):
        if not self._gizmo_mode:
            return None
        indices = self._active_object_indices()
        if not indices:
            return None
        (ox, oy, oz), (ux, uy, uz) = self._gizmo_frame(indices)
        size = max(1.8, min(6.0, self.camera.distance * 0.12))
        p0 = world_to_screen(self.camera, ox, oy, oz, width, height)
        if p0 is None:
            return None
        if self._gizmo_mode == 'scale' and self._gizmo_style == 'classic':
            d = size * 0.65
            p1 = world_to_screen(self.camera, ox + d, oy + d, oz + d, width, height)
            if p1 is not None and self._point_to_seg_dist2(sx, sy, p0[0], p0[1], p1[0], p1[1]) <= threshold * threshold:
                return 'uniform'
            return None
        if self._gizmo_mode == 'move' or (self._gizmo_mode == 'scale' and self._gizmo_style == 'visual_transform'):
            best_axis = None
            best_d2 = threshold * threshold
            for axis_name, vec in (('x', ux), ('y', uy), ('z', uz)):
                p1 = world_to_screen(
                    self.camera,
                    ox + vec[0] * size, oy + vec[1] * size, oz + vec[2] * size,
                    width, height,
                )
                if p1 is None:
                    continue
                d2 = self._point_to_seg_dist2(sx, sy, p0[0], p0[1], p1[0], p1[1])
                if d2 <= best_d2:
                    best_d2 = d2
                    best_axis = axis_name
            return best_axis
        if self._gizmo_mode == 'rotate' and self._gizmo_style == 'visual_transform':
            best_ring = None
            best_d2 = threshold * threshold
            for ring_name, u, v in (('rz', ux, uy), ('rx', uy, uz), ('ry', uz, ux)):
                for i in range(36):
                    ang = 2.0 * math.pi * i / 36.0
                    ca = math.cos(ang) * size
                    sa = math.sin(ang) * size
                    wx_ = ox + u[0] * ca + v[0] * sa
                    wy_ = oy + u[1] * ca + v[1] * sa
                    wz_ = oz + 0.15 + u[2] * ca + v[2] * sa
                    pr = world_to_screen(self.camera, wx_, wy_, wz_, width, height)
                    if pr is None:
                        continue
                    d2 = (sx - pr[0]) ** 2 + (sy - pr[1]) ** 2
                    if d2 <= best_d2:
                        best_d2 = d2
                        best_ring = ring_name
            return best_ring
        if self._gizmo_mode == 'rotate':
            best_d2 = threshold * threshold
            for i in range(36):
                ang = 2.0 * math.pi * i / 36.0
                ca = math.cos(ang) * size
                sa = math.sin(ang) * size
                pr = world_to_screen(
                    self.camera,
                    ox + ux[0] * ca + uy[0] * sa,
                    oy + ux[1] * ca + uy[1] * sa,
                    oz + 0.15 + ux[2] * ca + uy[2] * sa,
                    width, height,
                )
                if pr is None:
                    continue
                d2 = (pr[0] - sx) ** 2 + (pr[1] - sy) ** 2
                if d2 <= best_d2:
                    return 'ring'
        return None

    def _on_scale_selected_object(self, factor):
        self.scale_selected_objects(factor)

    def _on_edit_selected_object_props(self, _event=None):
        indices = self._active_object_indices()
        if not self.can_edit_git or len(indices) != 1:
            return
        obj = self.area_model.objects[indices[0]]
        if not obj.list_name or obj.list_index < 0:
            return
        dlg = InstancePropertiesDialog(
            self, self.git_gff, obj.list_name, obj.list_index,
            workspace=self.workspace, git_key=self.git_key,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def _on_copy_selected_object(self, _event=None):
        indices = self._active_object_indices()
        if not self.can_edit_git or not indices:
            return
        copied = []
        for idx in indices:
            obj = self.area_model.objects[idx]
            if not obj.list_name or obj.list_index < 0:
                continue
            path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
            st = resolve_node(self.git_gff, path).value
            copied.append((obj.list_name, copy.deepcopy(st)))
        if not copied:
            return
        self._clipboard_objects = copied
        self._clipboard_object = copied[0]
        self._update_edit_buttons()

    def _on_paste_object(self, _event=None):
        items = self._clipboard_objects or (
            [self._clipboard_object] if self._clipboard_object is not None else []
        )
        if not self.can_edit_git or not items:
            return
        cmds = []
        for list_name, struct_copy in items:
            new_struct = copy.deepcopy(struct_copy)
            for fx, fy in (('PositionX', 'PositionY'), ('XPosition', 'YPosition')):
                if fx in new_struct.entries and fy in new_struct.entries:
                    new_struct.entries[fx] = (float(new_struct.entries[fx][0]) + 1.0, new_struct.entries[fx][1])
                    new_struct.entries[fy] = (float(new_struct.entries[fy][0]) + 1.0, new_struct.entries[fy][1])
                    break
            cmds.append(AddAreaObjectCommand(self.git_gff, list_name, new_struct, label='Paste object'))
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(
            cmds, label='Paste {} objects'.format(len(cmds)),
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)

    def _place_starting_location_at(self, x, y, z):
        if self.resources is None or self.workspace is None:
            return False
        ifo_entry = self.resources.find_entry('module', 'IFO')
        if ifo_entry is None:
            return False
        doc = self.workspace.get_document(ifo_entry.key)
        if doc is None:
            doc = self.workspace.open_document(ifo_entry, self.resources.read_bytes(ifo_entry))
        if doc is None:
            return False
        cmd = SetStartingLocationCommand(doc.model, self.area_model.resref, x, y, z)
        self.workspace.execute_command(ifo_entry.key, cmd, source=self)
        self.canvas.Refresh()
        return True

    def _on_set_starting_location(self, _event=None):
        if self.resources is None or self._selection is None:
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
        self._place_starting_location_at(x, y, z)

    def nudge_selected_z(self, delta_z):
        """Adjust Z elevation of all selected objects by *delta_z* metres."""
        if not self.can_edit_git:
            return 0
        indices = sorted(self._selected_objects) if self._selected_objects else (
            [self._selection[1]] if self._selection and self._selection[0] == 'object' else []
        )
        if not indices:
            return 0
        cmds = []
        for idx in indices:
            if 0 <= idx < len(self.area_model.objects):
                obj = self.area_model.objects[idx]
                cmds.append(MoveAreaObjectCommand(
                    self.git_gff, obj.list_name, obj.list_index,
                    obj.x, obj.y, obj.z + float(delta_z),
                ))
        if not cmds:
            return 0
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Adjust Z ({:+.2f})'.format(delta_z))
        self.workspace.execute_command(self.git_key, cmd, source=self)
        self.refresh_from_models(preserve_camera=True)
        return len(cmds)

    def _on_live_area_preview(self, preview_dict):
        self._live_are_override = dict(preview_dict) if preview_dict else None
        if self._live_are_override is not None and self._lighting_mode is None:
            self._atmosphere_enabled = True
        if hasattr(self, 'canvas') and self.canvas is not None:
            self.canvas.Refresh()

    def _on_edit_area_props(self, _event=None):
        if not self.can_edit_are:
            return
        dlg = AreaPropertiesDialog(
            self, self.are_gff, self.git_gff,
            workspace=self.workspace, are_key=self.are_key, git_key=self.git_key,
            on_live_preview=self._on_live_area_preview,
            resources=self.resources,
        )
        try:
            dlg.ShowModal()
        finally:
            self._live_are_override = None
            dlg.Destroy()
            if hasattr(self, 'canvas') and self.canvas is not None:
                self.canvas.Refresh()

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
        x, y = event.GetX(), event.GetY()
        width, height = self.canvas.GetClientSize()
        shift_down = bool(event.ShiftDown())

        if self._tool_mode == 'select' and event.AltDown() and self.can_edit_are:
            if self._ensure_context():
                hit = self.renderer.pick(
                    self.scene, self.camera, x, y, width, height,
                    models=self._models_enabled,
                    hidden_categories=self._hidden_categories,
                    tilefade=self._tilefade_enabled,
                )
                if hit is not None and hit[0] == 'tile':
                    self._alt_eyedropper_active = False
                    self.pick_tile_eyedropper(hit[1])
                    self.canvas.Refresh()
            event.Skip()
            return

        if (
            getattr(self, '_stamp_mode', False)
            and self._active_object_brush is not None
            and self.can_edit_git
        ):
            self._last_stamp_pos = None
            cat_key, resref, _name = self._active_object_brush
            pt = self._world_point_at_cursor(x, y, default_z=0.0)
            if pt is not None:
                self.stamp_object_at(cat_key, resref, pt[0], pt[1], pt[2])
            self._drag = {
                'kind': 'stamp',
                'start': (x, y),
                'last': (x, y),
                'moved': False,
            }
        elif self._tool_mode == 'marquee':
            self._marquee_rect = (x, y, x, y)
            self._drag = {
                'kind': 'marquee',
                'start': (x, y),
                'last': (x, y),
                'moved': False,
                'shift': shift_down,
            }
        elif self._tool_mode == 'select' and self.can_edit_git:
            v_idx = self._hit_test_polygon_vertex(x, y, width, height)
            if v_idx is not None:
                info = self._selected_polygon_vertices()
                if info is not None:
                    obj, pts = info
                    self._active_poly_vertex = v_idx
                    self._drag = {
                        'kind': 'poly_vertex',
                        'start': (x, y),
                        'last': (x, y),
                        'moved': False,
                        'obj': obj,
                        'vertex_index': v_idx,
                        'orig_pts': list(pts),
                        'plane_z': pts[v_idx][2],
                    }
            if self._drag is None:
                axis = self._hit_test_gizmo(x, y, width, height)
                if axis is not None:
                    indices = self._active_object_indices()
                    origin, basis = self._gizmo_frame(indices)
                    self._active_gizmo_axis = axis
                    self._drag = {
                        'kind': 'gizmo',
                        'axis': axis,
                        'mode': self._gizmo_mode,
                        'space': self._gizmo_space,
                        'origin': origin,
                        'basis': basis,
                        'indices': list(indices),
                        'orig_scene_objects': {
                            i: self.scene.objects[i]
                            for i in indices if 0 <= i < len(self.scene.objects)
                        },
                        'orig_model_instances': [
                            (mi_idx, mi)
                            for mi_idx, mi in enumerate(self.scene.models)
                            if mi.object_index in indices
                        ],
                        'live_move': (0.0, 0.0, 0.0),
                        'accum_rot': 0.0,
                        'start': (x, y),
                        'prev_pos': (x, y),
                        'last': (x, y),
                        'moved': False,
                    }

        if self._drag is None and self._tool_mode == 'select' and self.can_edit_git:
            active_indices = self._active_object_indices()
            if active_indices:
                cands = self.find_pick_candidates(x, y, width, height)
                hit_selected = next((idx for _d, idx, _o in cands if idx in active_indices), None)
                if hit_selected is not None and 0 <= hit_selected < len(self.area_model.objects):
                    ref_obj = self.area_model.objects[hit_selected]
                    start_world = screen_to_world_on_plane(
                        self.camera, x, y, width, height, plane_z=ref_obj.z,
                    )
                    if start_world is not None:
                        self._drag = {
                            'kind': 'move_object',
                            'start': (x, y),
                            'last': (x, y),
                            'moved': False,
                            'shift': shift_down,
                            'indices': list(active_indices),
                            'ref_obj': ref_obj,
                            'plane_z': float(ref_obj.z),
                            'start_world': start_world,
                            'live_move': (0.0, 0.0, 0.0),
                            'orig_scene_objects': {
                                i: self.scene.objects[i]
                                for i in active_indices if 0 <= i < len(self.scene.objects)
                            },
                            'orig_model_instances': [
                                (mi_idx, mi)
                                for mi_idx, mi in enumerate(self.scene.models)
                                if mi.object_index in active_indices
                            ],
                        }
        if self._drag is None:
            kind = 'pan' if shift_down or event.AltDown() else 'orbit'
            self._drag = {
                'kind': kind,
                'start': (x, y),
                'last': (x, y),
                'moved': False,
                'shift': shift_down,
            }
            if kind == 'orbit':
                self._orbit_cursor_ready = False
                if self._orbit_cursor_timer.IsRunning():
                    self._orbit_cursor_timer.Stop()
                self._orbit_cursor_timer.StartOnce(ORBIT_CURSOR_DELAY_MS)
        self._update_canvas_cursor()
        if (
            self.canvas.IsShownOnScreen()
            and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE')
            and not self.canvas.HasCapture()
        ):
            self.canvas.CaptureMouse()
        self.canvas.Refresh()
        event.Skip()

    def on_pan_start(self, event):
        self.SetFocus()
        self._drag = {
            'kind': 'pan',
            'start': (event.GetX(), event.GetY()),
            'last': (event.GetX(), event.GetY()),
            'moved': False,
        }
        self._update_canvas_cursor()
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
            'kind': 'rmb_pan',
            'start': (event.GetX(), event.GetY()),
            'last': (event.GetX(), event.GetY()),
            'moved': False,
        }
        self._orbit_cursor_ready = False
        if self._orbit_cursor_timer.IsRunning():
            self._orbit_cursor_timer.Stop()
        self._orbit_cursor_timer.StartOnce(ORBIT_CURSOR_DELAY_MS)
        self._update_canvas_cursor()
        if (
            self.canvas.IsShownOnScreen()
            and not os.environ.get('NEVEREDIT_NO_MOUSE_CAPTURE')
            and not self.canvas.HasCapture()
        ):
            self.canvas.CaptureMouse()
        event.Skip()

    def on_leave_window(self, event):
        changed = False
        if self._polygon_hover_point is not None:
            self._polygon_hover_point = None
            changed = True
        if self._start_preview_point is not None:
            self._start_preview_point = None
            changed = True
        if changed:
            self.canvas.Refresh()
        event.Skip()

    def _world_point_at_cursor(self, x, y, default_z=0.0):
        width, height = self.canvas.GetClientSize()
        pt = screen_to_world_on_plane(
            self.camera, x, y, width, height, plane_z=default_z,
        )
        if pt is None:
            return None
        wx_p, wy_p, wz_p = pt
        if self._walkmesh_tris is None and self.resources is not None:
            try:
                self._walkmesh_tris = build_area_walkmesh(self.area_model, self.resources)
            except Exception:
                self._walkmesh_tris = []
        if self._walkmesh_tris:
            wz = walkmesh_height_at(self._walkmesh_tris, wx_p, wy_p)
            if wz is not None:
                wz_p = wz
        return (wx_p, wy_p, wz_p)

    def on_motion(self, event):
        x, y = event.GetX(), event.GetY()
        if self._drag is None:
            if self._tool_mode == 'set_start':
                pt = self._world_point_at_cursor(x, y, default_z=0.0)
                if pt != self._start_preview_point:
                    self._start_preview_point = pt
                    self.canvas.Refresh()
            elif self._tool_mode == 'draw_polygon' and self._polygon_points:
                width, height = self.canvas.GetClientSize()
                plane_z = self._polygon_points[-1][2]
                pt = screen_to_world_on_plane(
                    self.camera, x, y, width, height,
                    plane_z=plane_z,
                )
                if pt != self._polygon_hover_point:
                    self._polygon_hover_point = pt
                    self.canvas.Refresh()
            event.Skip()
            return
        drag = self._drag
        # Guard against stuck drag state if mouse-up was lost (e.g. during Layout/focus changes)
        if drag['kind'] in ('orbit', 'pan', 'marquee', 'gizmo', 'poly_vertex', 'stamp', 'move_object'):
            if not event.LeftIsDown() and not event.MiddleIsDown():
                self._finish_drag()
                event.Skip()
                return
        elif drag['kind'] == 'rmb_pan':
            if not event.RightIsDown():
                self._finish_drag()
                event.Skip()
                return
        last_x, last_y = drag['last']
        dx = x - last_x
        dy = y - last_y
        moved = drag['moved'] or abs(x - drag['start'][0]) > 3 or abs(
            y - drag['start'][1],
        ) > 3
        if drag['kind'] == 'stamp':
            if self._active_object_brush is not None and self.can_edit_git:
                cat_key, resref, _name = self._active_object_brush
                pt = self._world_point_at_cursor(x, y, default_z=0.0)
                if pt is not None:
                    self.stamp_object_at(cat_key, resref, pt[0], pt[1], pt[2], interpolate=True)
        elif drag['kind'] == 'move_object':
            width, height = self.canvas.GetClientSize()
            pt = screen_to_world_on_plane(
                self.camera, x, y, width, height, plane_z=drag['plane_z'],
            )
            if pt is not None:
                from dataclasses import replace
                sx, sy, _sz = drag['start_world']
                ref = drag['ref_obj']
                tx = ref.x + (pt[0] - sx)
                ty = ref.y + (pt[1] - sy)
                if self._snap_enabled:
                    tx = round(tx)
                    ty = round(ty)
                mx = tx - ref.x
                my = ty - ref.y
                wz = walkmesh_height_at(self._walkmesh_tris, tx, ty) if self._walkmesh_tris else None
                mz = (wz - ref.z) if wz is not None else 0.0
                drag['live_move'] = (mx, my, mz)
                for i, orig in drag['orig_scene_objects'].items():
                    if 0 <= i < len(self.scene.objects):
                        self.scene.objects[i] = replace(
                            orig, x=orig.x + mx, y=orig.y + my, z=orig.z + mz,
                        )
                for mi_idx, orig_mi in drag.get('orig_model_instances', ()):
                    if 0 <= mi_idx < len(self.scene.models):
                        self.scene.models[mi_idx] = replace(
                            orig_mi, x=orig_mi.x + mx, y=orig_mi.y + my, z=orig_mi.z + mz,
                        )
        elif drag['kind'] == 'marquee':
            x0, y0 = drag['start']
            self._marquee_rect = (x0, y0, x, y)
        elif drag['kind'] == 'poly_vertex':
            width, height = self.canvas.GetClientSize()
            pt = screen_to_world_on_plane(
                self.camera, x, y, width, height, plane_z=drag['plane_z'],
            )
            if pt is not None:
                live = list(drag['orig_pts'])
                live[drag['vertex_index']] = pt
                drag['live_pts'] = live
        elif drag['kind'] == 'gizmo':
            self._update_live_gizmo_drag(drag, x, y)
        elif drag['kind'] == 'orbit':
            self.camera.orbit(-dx * 0.4, dy * 0.4)
        else:
            scale = self._pan_scale()
            self.camera.pan(-dx * scale, dy * scale)
        drag['last'] = (x, y)
        drag['moved'] = moved
        self.canvas.Refresh()
        event.Skip()

    def _apply_marquee_selection(self, x0, y0, x1, y1, additive=False):
        width, height = self.canvas.GetClientSize()
        left, right = min(x0, x1), max(x0, x1)
        top, bottom = min(y0, y1), max(y0, y1)
        matched = set()
        for idx, obj in enumerate(self.area_model.objects):
            proj = world_to_screen(self.camera, obj.x, obj.y, obj.z, width, height)
            if proj is None:
                continue
            if left <= proj[0] <= right and top <= proj[1] <= bottom:
                matched.add(idx)
        if additive:
            self._selected_objects.update(matched)
        else:
            self._selected_objects = matched
        if self._selected_objects:
            first = min(self._selected_objects)
            self._selection = ('object', first)
            if len(self._selected_objects) == 1:
                self._show_detail(object_detail(self.scene.objects[first]))
            else:
                self._show_detail('{} objects selected'.format(len(self._selected_objects)))
        else:
            self._selection = None
            self._hide_detail()
        self._update_edit_buttons()

    @staticmethod
    def _gizmo_axis_vec(drag):
        basis = drag.get('basis') or (
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        )
        ux, uy, uz = basis
        axis = drag.get('axis')
        if axis in ('x', 'rx'):
            return ux
        if axis in ('y', 'ry'):
            return uy
        if axis in ('z', 'rz', 'ring'):
            return uz
        return None

    def _compute_gizmo_move_delta(self, drag, cur_x, cur_y):
        width, height = self.canvas.GetClientSize()
        dx = cur_x - drag['start'][0]
        dy = cur_y - drag['start'][1]
        vec = self._gizmo_axis_vec(drag)
        if vec is None:
            return (0.0, 0.0, 0.0)
        dist = project_gizmo_axis_delta(
            self.camera, drag['origin'], vec, dx, dy, width, height,
        )
        mx, my, mz = vec[0] * dist, vec[1] * dist, vec[2] * dist
        if self._snap_enabled:
            ox, oy, oz = drag['origin']
            if abs(vec[0]) > 1e-6:
                mx = round(ox + mx) - ox
            if abs(vec[1]) > 1e-6:
                my = round(oy + my) - oy
            if abs(vec[2]) > 1e-6:
                mz = round((oz + mz) * 2.0) * 0.5 - oz
        return (mx, my, mz)

    def _compute_gizmo_rot_delta(self, drag, cur_x, cur_y):
        width, height = self.canvas.GetClientSize()
        prev_x, prev_y = drag.get('prev_pos', drag['start'])
        vec = self._gizmo_axis_vec(drag) or (0.0, 0.0, 1.0)
        origin = drag.get('origin')
        if origin is None:
            step = (cur_x - prev_x) * 0.6
        else:
            step = project_gizmo_rotation_delta(
                self.camera, origin, vec, prev_x, prev_y, cur_x, cur_y, width, height,
            )
        drag['prev_pos'] = (cur_x, cur_y)
        drag['accum_rot'] = float(drag.get('accum_rot', 0.0)) + step
        return drag['accum_rot']

    def _compute_gizmo_scale_factor(self, drag, cur_x, cur_y):
        width, height = self.canvas.GetClientSize()
        dx = cur_x - drag['start'][0]
        dy = cur_y - drag['start'][1]
        vec = self._gizmo_axis_vec(drag)
        origin = drag.get('origin')
        if vec is not None and origin is not None and width > 0 and height > 0:
            dist = project_gizmo_axis_delta(
                self.camera, origin, vec, dx, dy, width, height,
            )
            return max(0.1, 1.0 + dist * 0.25)
        return max(0.1, 1.0 + (dx - dy) * 0.005)

    def _update_live_gizmo_drag(self, drag, cur_x, cur_y):
        from dataclasses import replace
        mode = drag['mode']
        if self._gizmo_style == 'visual_transform':
            axis = drag.get('axis') or 'z'
            multi = len(drag.get('indices') or ()) > 1 or len(drag['orig_model_instances']) > 1
            space = 'global' if multi else drag.get('space', self._gizmo_space)
            pivot = drag.get('origin')
            if mode == 'rotate':
                delta_deg = self._compute_gizmo_rot_delta(drag, cur_x, cur_y)
                drag['live_rot'] = delta_deg
                for mi_idx, orig_mi in drag['orig_model_instances']:
                    new_rot = compose_visual_rotation(
                        orig_mi.bearing, orig_mi.vt_rotate, axis, delta_deg, space=space,
                    )
                    if multi and pivot is not None:
                        vtx, vty, vtz = orig_mi.vt_translate
                        vis_pos = (orig_mi.x + vtx, orig_mi.y + vty, orig_mi.z + vtz)
                        nx, ny, nz = rotate_point_around_axis(vis_pos, pivot, axis, delta_deg)
                        new_vt_trans = (nx - orig_mi.x, ny - orig_mi.y, nz - orig_mi.z)
                        self.scene.models[mi_idx] = replace(
                            orig_mi, vt_rotate=new_rot, vt_translate=new_vt_trans,
                        )
                    else:
                        self.scene.models[mi_idx] = replace(orig_mi, vt_rotate=new_rot)
            elif mode == 'scale':
                factor = self._compute_gizmo_scale_factor(drag, cur_x, cur_y)
                drag['live_scale'] = factor
                for mi_idx, orig_mi in drag['orig_model_instances']:
                    vsx, vsy, vsz = orig_mi.vt_scale
                    if axis == 'x':
                        vsx = max(0.05, min(20.0, vsx * factor))
                    elif axis == 'y':
                        vsy = max(0.05, min(20.0, vsy * factor))
                    else:
                        vsz = max(0.05, min(20.0, vsz * factor))
                    self.scene.models[mi_idx] = replace(orig_mi, vt_scale=(vsx, vsy, vsz))
            elif mode == 'move':
                mx, my, mz = self._compute_gizmo_move_delta(drag, cur_x, cur_y)
                drag['live_move'] = (mx, my, mz)
                for mi_idx, orig_mi in drag['orig_model_instances']:
                    vtx, vty, vtz = orig_mi.vt_translate
                    self.scene.models[mi_idx] = replace(
                        orig_mi, vt_translate=(vtx + mx, vty + my, vtz + mz),
                    )
            return
        if mode == 'move':
            mx, my, mz = self._compute_gizmo_move_delta(drag, cur_x, cur_y)
            drag['live_move'] = (mx, my, mz)
            for idx, orig_obj in drag['orig_scene_objects'].items():
                new_fp = (
                    tuple((px + mx, py + my, pz + mz) for (px, py, pz) in orig_obj.footprint)
                    if orig_obj.footprint else ()
                )
                self.scene.objects[idx] = replace(
                    orig_obj,
                    x=orig_obj.x + mx,
                    y=orig_obj.y + my,
                    z=orig_obj.z + mz,
                    footprint=new_fp,
                )
            for mi_idx, orig_mi in drag['orig_model_instances']:
                self.scene.models[mi_idx] = replace(
                    orig_mi,
                    x=orig_mi.x + mx,
                    y=orig_mi.y + my,
                    z=orig_mi.z + mz,
                )
        elif mode == 'rotate':
            delta_deg = self._compute_gizmo_rot_delta(drag, cur_x, cur_y)
            drag['live_rot'] = delta_deg
            multi = len(drag.get('indices') or ()) > 1 or len(drag['orig_scene_objects']) > 1
            pivot = drag.get('origin')
            for idx, orig_obj in drag['orig_scene_objects'].items():
                if multi and pivot is not None:
                    nx, ny, nz = rotate_point_around_axis(
                        (orig_obj.x, orig_obj.y, orig_obj.z), pivot, 'rz', delta_deg,
                    )
                    self.scene.objects[idx] = replace(
                        orig_obj,
                        x=nx, y=ny, z=nz,
                        bearing=(orig_obj.bearing + delta_deg) % 360.0,
                    )
                else:
                    self.scene.objects[idx] = replace(
                        orig_obj,
                        bearing=(orig_obj.bearing + delta_deg) % 360.0,
                    )
            for mi_idx, orig_mi in drag['orig_model_instances']:
                if multi and pivot is not None:
                    nx, ny, nz = rotate_point_around_axis(
                        (orig_mi.x, orig_mi.y, orig_mi.z), pivot, 'rz', delta_deg,
                    )
                    self.scene.models[mi_idx] = replace(
                        orig_mi,
                        x=nx, y=ny, z=nz,
                        bearing=(orig_mi.bearing + delta_deg) % 360.0,
                    )
                else:
                    self.scene.models[mi_idx] = replace(
                        orig_mi,
                        bearing=(orig_mi.bearing + delta_deg) % 360.0,
                    )
        elif mode == 'scale':
            dx = cur_x - drag['start'][0]
            dy = cur_y - drag['start'][1]
            factor = max(0.1, 1.0 + (dx - dy) * 0.005)
            drag['live_scale'] = factor

    def _apply_visual_transform_gizmo(self, drag, dx, dy):
        from neveredit.edit.area_commands import EditVisualTransformCommand, read_visual_transform
        if not self.can_edit_git:
            return
        indices = self._active_object_indices()
        if not indices:
            return
        mode = drag['mode']
        axis = drag.get('axis') or 'z'
        multi = len(indices) > 1
        space = 'global' if multi else drag.get('space', self._gizmo_space)
        pivot = drag.get('origin')
        cmds = []
        for idx in indices:
            obj = self.area_model.objects[idx]
            path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
            struct = resolve_node(self.git_gff, path).value
            vt = read_visual_transform(struct)
            if mode == 'rotate':
                delta_deg = float(drag.get('accum_rot', dx * 0.6))
                nrx, nry, nrz = compose_visual_rotation(
                    getattr(obj, 'bearing', 0.0),
                    (vt['rotate_x'], vt['rotate_y'], vt['rotate_z']),
                    axis, delta_deg, space=space,
                )
                vt['rotate_x'] = nrx
                vt['rotate_y'] = nry
                vt['rotate_z'] = nrz
                if multi and pivot is not None:
                    vis_pos = (
                        float(obj.x) + float(vt['translate_x']),
                        float(obj.y) + float(vt['translate_y']),
                        float(obj.z) + float(vt['translate_z']),
                    )
                    nx, ny, nz = rotate_point_around_axis(vis_pos, pivot, axis, delta_deg)
                    vt['translate_x'] = nx - float(obj.x)
                    vt['translate_y'] = ny - float(obj.y)
                    vt['translate_z'] = nz - float(obj.z)
            elif mode == 'scale':
                factor = float(drag.get('live_scale', max(0.1, 1.0 + (dx - dy) * 0.005)))
                if axis == 'x':
                    vt['scale_x'] = max(0.05, min(20.0, vt['scale_x'] * factor))
                elif axis == 'y':
                    vt['scale_y'] = max(0.05, min(20.0, vt['scale_y'] * factor))
                else:
                    vt['scale_z'] = max(0.05, min(20.0, vt['scale_z'] * factor))
            elif mode == 'move':
                mx, my, mz = drag.get('live_move', (0.0, 0.0, 0.0))
                vt['translate_x'] += float(mx)
                vt['translate_y'] += float(my)
                vt['translate_z'] += float(mz)
            cmds.append(EditVisualTransformCommand(self.git_gff, obj.list_name, obj.list_index, vt))
        if cmds:
            cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Visual Transform')
            self.workspace.execute_command(self.git_key, cmd, source=self)
            self.refresh_from_models(preserve_camera=True)

    def _commit_gizmo_drag(self, drag, end_x, end_y):
        dx = end_x - drag['start'][0]
        dy = end_y - drag['start'][1]
        if abs(dx) <= 2 and abs(dy) <= 2:
            return
        if drag.get('prev_pos') != (end_x, end_y):
            self._update_live_gizmo_drag(drag, end_x, end_y)
        if self._gizmo_style == 'visual_transform':
            self._apply_visual_transform_gizmo(drag, dx, dy)
            return
        mode = drag['mode']
        if mode == 'move':
            mx, my, mz = self._compute_gizmo_move_delta(drag, end_x, end_y)
            if abs(mx) > 1e-4 or abs(my) > 1e-4 or abs(mz) > 1e-4:
                self.move_selected_objects(mx, my, mz)
        elif mode == 'rotate':
            self.rotate_selected_objects(float(drag.get('accum_rot', dx * 0.6)))
        elif mode == 'scale':
            factor = max(0.1, 1.0 + (dx - dy) * 0.005)
            self.scale_selected_objects(factor)

    def insert_polygon_vertex(self, obj_index, after_idx=None):
        """Insert a new midpoint vertex into a trigger/encounter polygon."""
        if not self.can_edit_git or not (0 <= obj_index < len(self.area_model.objects)):
            return False
        obj = self.area_model.objects[obj_index]
        pts = list(obj.footprint or ())
        if len(pts) < 3:
            return False
        idx = (len(pts) - 1) if after_idx is None else max(0, min(len(pts) - 1, int(after_idx)))
        p0 = pts[idx]
        p1 = pts[(idx + 1) % len(pts)]
        mid = ((p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5, (p0[2] + p1[2]) * 0.5)
        pts.insert(idx + 1, mid)
        rel_pts = [(p[0] - obj.x, p[1] - obj.y, p[2] - obj.z) for p in pts]
        cmd = EditObjectGeometryCommand(self.git_gff, obj.list_name, obj.list_index, rel_pts)
        self.workspace.execute_command(self.git_key, cmd, source=self)
        self.refresh_from_models(preserve_camera=True)
        return True

    def delete_polygon_vertex(self, obj_index, vertex_idx=-1):
        """Remove a vertex from a trigger/encounter polygon (minimum 3 vertices kept)."""
        if not self.can_edit_git or not (0 <= obj_index < len(self.area_model.objects)):
            return False
        obj = self.area_model.objects[obj_index]
        pts = list(obj.footprint or ())
        if len(pts) <= 3:
            return False
        vidx = (len(pts) - 1) if vertex_idx < 0 else min(len(pts) - 1, int(vertex_idx))
        pts.pop(vidx)
        rel_pts = [(p[0] - obj.x, p[1] - obj.y, p[2] - obj.z) for p in pts]
        cmd = EditObjectGeometryCommand(self.git_gff, obj.list_name, obj.list_index, rel_pts)
        self.workspace.execute_command(self.git_key, cmd, source=self)
        self.refresh_from_models(preserve_camera=True)
        return True

    def _commit_poly_vertex_drag(self, drag, end_x, end_y):
        width, height = self.canvas.GetClientSize()
        pt = screen_to_world_on_plane(
            self.camera, end_x, end_y, width, height, plane_z=drag['plane_z'],
        )
        if pt is None:
            return
        obj = drag['obj']
        pts = list(drag['orig_pts'])
        pts[drag['vertex_index']] = pt
        rel_pts = [(p[0] - obj.x, p[1] - obj.y, p[2] - obj.z) for p in pts]
        cmd = EditObjectGeometryCommand(
            self.git_gff, obj.list_name, obj.list_index, rel_pts,
        )
        self.workspace.execute_command(self.git_key, cmd, source=self)

    def on_left_up(self, event):
        drag = self._drag
        x, y = event.GetX(), event.GetY()
        # Finish drag and release mouse capture BEFORE picking/layout changes
        self._finish_drag()
        if drag is not None:
            if drag['kind'] == 'stamp':
                self._last_stamp_pos = None
            elif drag['kind'] == 'marquee':
                self._marquee_rect = None
                if drag['moved']:
                    self._apply_marquee_selection(
                        drag['start'][0], drag['start'][1], x, y,
                        additive=drag.get('shift', False),
                    )
            elif drag['kind'] == 'move_object':
                if drag['moved']:
                    mx, my, mz = drag.get('live_move', (0.0, 0.0, 0.0))
                    if abs(mx) > 1e-4 or abs(my) > 1e-4 or abs(mz) > 1e-4:
                        self.move_selected_objects(mx, my, mz)
                else:
                    self._pick_at(drag['start'][0], drag['start'][1], shift=drag.get('shift', False))
            elif drag['kind'] == 'gizmo':
                self._active_gizmo_axis = None
                if drag['moved']:
                    self._commit_gizmo_drag(drag, x, y)
            elif drag['kind'] == 'poly_vertex':
                self._active_poly_vertex = None
                if drag['moved']:
                    self._commit_poly_vertex_drag(drag, x, y)
            elif drag['kind'] in ('orbit', 'pan') and not drag['moved']:
                self._pick_at(drag['start'][0], drag['start'][1], shift=drag.get('shift', False))
        self.canvas.Refresh()
        event.Skip()

    def on_pan_end(self, event):
        drag = self._drag
        show_ctx = False
        ctx_pos = (event.GetX(), event.GetY())
        if drag is not None and drag['kind'] == 'rmb_pan' and not drag['moved']:
            if self._tool_mode == 'paint_tile' and self.palette_panel is not None:
                self.palette_panel.tile_palette.rotate_cw()
            elif self._tool_mode == 'set_start':
                self.set_select_mode()
            else:
                show_ctx = True
        self._finish_drag()
        if show_ctx:
            self._show_context_menu(ctx_pos[0], ctx_pos[1])
        event.Skip()

    def _finish_drag(self):
        timer = getattr(self, '_orbit_cursor_timer', None)
        if timer is not None and timer.IsRunning():
            timer.Stop()
        self._orbit_cursor_ready = False
        if self._drag is not None:
            self._drag = None
        if self.canvas.HasCapture():
            self.canvas.ReleaseMouse()
        self._update_canvas_cursor()

    def _pick_at(self, x, y, shift=False):
        if not self._ensure_context():
            return
        if self._tool_mode == 'set_start':
            pt = self._start_preview_point or self._world_point_at_cursor(x, y, default_z=0.0)
            if pt is not None:
                self._place_starting_location_at(pt[0], pt[1], pt[2])
            self.set_select_mode()
            return
        width, height = self.canvas.GetClientSize()
        hit = self.renderer.pick(
            self.scene, self.camera, x, y, width, height,
            models=self._models_enabled,
            hidden_categories=self._hidden_categories,
            tilefade=self._tilefade_enabled,
        )
        if self._tool_mode == 'eyedropper':
            if hit is not None and hit[0] == 'tile':
                self.pick_tile_eyedropper(hit[1])
            return
        if self._tool_mode == 'paint_tile' and self._active_tile_brush is not None:
            if hit is not None and hit[0] == 'tile':
                tile = self.scene.tiles[hit[1]]
                kind, brush_obj, ori, h = self._active_tile_brush
                bsize = (
                    self.palette_panel.tile_palette.current_brush_size
                    if self.palette_panel is not None else 1
                )
                self.paint_tile_at(tile.x, tile.y, kind, brush_obj, orientation=ori, height=h, brush_size=bsize)
            return
        if self._tool_mode in ('tile_raise', 'tile_lower'):
            if hit is not None and hit[0] == 'tile':
                tile_idx = hit[1]
                if 0 <= tile_idx < len(self.area_model.tiles):
                    delta = 1 if self._tool_mode == 'tile_raise' else -1
                    self.edit_tile(tile_idx, height=self.area_model.tiles[tile_idx].height + delta)
            return
        if self._is_palette_open():
            if self._tool_mode == 'tile_light' and self._active_tile_brush is not None:
                if hit is not None and hit[0] == 'tile':
                    tile_idx = hit[1]
                    _k, slot_kwarg, color_id, _cname = self._active_tile_brush
                    if 0 <= tile_idx < len(self.area_model.tiles):
                        cmd = EditAreaTileCommand(
                            self.are_gff, tile_idx, **{slot_kwarg: int(color_id)},
                        )
                        if cmd._changes:
                            if self.workspace is not None and self.are_key is not None:
                                self.workspace.execute_command(self.are_key, cmd, source=self)
                            else:
                                cmd.execute()
                            self.rebuild_scene()
                return
            if self._tool_mode == 'paint_tile' and self._active_tile_brush is not None:
                if hit is not None and hit[0] == 'tile':
                    tile = self.scene.tiles[hit[1]]
                    kind, brush_obj, ori, h = self._active_tile_brush
                    bsize = (
                        self.palette_panel.tile_palette.current_brush_size
                        if self.palette_panel is not None else 1
                    )
                    self.paint_tile_at(tile.x, tile.y, kind, brush_obj, orientation=ori, height=h, brush_size=bsize)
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
        # Check for overlapping or closely packed objects under cursor.
        candidates = self.find_pick_candidates(x, y, width=width, height=height)
        if hit is not None and hit[0] == 'object':
            hit_idx = hit[1]
            if not any(idx == hit_idx for _d, idx, _o in candidates):
                if 0 <= hit_idx < len(self.scene.objects):
                    candidates.insert(0, (0.0, hit_idx, self.scene.objects[hit_idx]))
        if len(candidates) > 1:
            if self.canvas.IsShownOnScreen():
                self._show_overlap_pick_menu(x, y, candidates, shift=shift)
                return
            hit = ('object', candidates[0][1])
        if len(candidates) == 1 and (hit is None or hit[0] != 'object'):
            hit = ('object', candidates[0][1])

        if hit is None:
            if not shift:
                self._selection = None
                self._selected_objects.clear()
                self._hide_detail()
                self._update_edit_buttons()
            return
        kind, index = hit
        if kind == 'object':
            self._select_object_index(index, shift=shift)
            return
        self._selection = (kind, index)
        if kind == 'tile':
            self._selected_objects.clear()
            tile = self.scene.tiles[index]
            self._show_detail(tile_detail(self.area_model, tile.x, tile.y))
        else:
            self._selected_objects = {index}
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
        if self.palette_panel is not None and hasattr(self.palette_panel, 'inspector'):
            filtered = text
            if self._selection is not None and self._selection[0] == 'object':
                lines = [
                    ln for ln in str(text).splitlines()
                    if not ln.strip().lower().startswith(('position:', 'bearing:'))
                ]
                filtered = '\n'.join(lines)
            self.palette_panel.inspector.set_detail_text(filtered)
            if self.detail.IsShown():
                self.detail.Hide()
                self._detail_item.Show(False)
                self._viewport_panel.Layout()
            return
        self._set_detail_height(text)
        self.detail.Show()
        self._detail_item.Show(True)
        self._viewport_panel.Layout()
        self.Layout()

    def _hide_detail(self):
        if self.palette_panel is not None and hasattr(self.palette_panel, 'inspector'):
            self.palette_panel.inspector.set_detail_text('')
        if self.detail.IsShown():
            self.detail.Hide()
            self._detail_item.Show(False)
            self._viewport_panel.Layout()
            self.Layout()

    # -- Visibility layers & Tilefade -----------------------------------------

    _LAYER_CATEGORIES = (
        ('creature', 'Creatures'),
        ('placeable', 'Placeables'),
        ('door', 'Doors'),
        ('trigger', 'Triggers'),
        ('waypoint', 'Waypoints'),
        ('sound', 'Sounds'),
        ('encounter', 'Encounters'),
        ('item', 'Items'),
        ('store', 'Stores'),
    )

    def set_category_visible(self, category, visible):
        if visible:
            self._hidden_categories.discard(category)
        else:
            self._hidden_categories.add(category)
        self.canvas.Refresh()

    def _toggle_shadows(self):
        self._shadows_enabled = not self._shadows_enabled
        self.canvas.Refresh()

    def _toggle_light_markers(self):
        self._light_markers_enabled = not self._light_markers_enabled
        self.canvas.Refresh()

    def cut_selected_objects(self):
        """Copy selected objects to the shared cross-area clipboard and delete them."""
        if not self.can_edit_git:
            return
        self._on_copy_selected_object(None)
        self._on_delete_selected_object(None)

    def set_tilefade(self, enabled):
        self._tilefade_enabled = bool(enabled)
        self.canvas.Refresh()

    def _on_layers_menu(self, _event):
        menu = wx.Menu()
        tf_item = menu.AppendCheckItem(wx.ID_ANY, 'Tilefade (Hide Roofs)')
        tf_item.Check(self._tilefade_enabled)
        menu.Bind(
            wx.EVT_MENU,
            lambda _e: self.set_tilefade(not self._tilefade_enabled),
            tf_item,
        )
        sh_item = menu.AppendCheckItem(wx.ID_ANY, 'Projected Shadows')
        sh_item.Check(self._shadows_enabled)
        menu.Bind(
            wx.EVT_MENU,
            lambda _e: self._toggle_shadows(),
            sh_item,
        )
        lm_item = menu.AppendCheckItem(wx.ID_ANY, 'Lights markers')
        lm_item.Check(self._light_markers_enabled)
        menu.Bind(
            wx.EVT_MENU,
            lambda _e: self._toggle_light_markers(),
            lm_item,
        )
        for env_cat, env_lbl in (
            ('weather', 'Weather (Rain/Snow)'),
            ('grass', 'Tileset Grass'),
            ('vfx', 'Particles / VFX'),
        ):
            e_item = menu.AppendCheckItem(wx.ID_ANY, env_lbl)
            e_item.Check(env_cat not in self._hidden_categories)
            menu.Bind(
                wx.EVT_MENU,
                lambda _e, c=env_cat: self.set_category_visible(c, c in self._hidden_categories),
                e_item,
            )
        anim_item = menu.AppendCheckItem(wx.ID_ANY, 'Animate Scene (Idle / Water / VFX)')
        anim_item.Check(bool(getattr(self, '_anim_playing', False)))
        menu.Bind(
            wx.EVT_MENU,
            lambda _e: self.set_animation_playing(not getattr(self, '_anim_playing', False)),
            anim_item,
        )
        amb_item = menu.Append(wx.ID_ANY, 'Play Area Ambient Audio')
        menu.Bind(wx.EVT_MENU, self._on_play_ambient_audio, amb_item)
        menu.AppendSeparator()
        for attr, lbl in (
            ('_grid_enabled', 'Tile Grid'),
            ('_show_sound_radii', 'Sound Radii'),
            ('_show_waypoint_paths', 'Waypoint Paths'),
            ('_show_start_location', 'Start Location'),
        ):
            ov_item = menu.AppendCheckItem(wx.ID_ANY, lbl)
            ov_item.Check(bool(getattr(self, attr, True)))
            menu.Bind(
                wx.EVT_MENU,
                lambda _e, a=attr: (setattr(self, a, not getattr(self, a, True)), self.canvas.Refresh()),
                ov_item,
            )
        menu.AppendSeparator()
        for cat, label in self._LAYER_CATEGORIES:
            item = menu.AppendCheckItem(wx.ID_ANY, label)
            item.Check(cat not in self._hidden_categories)
            menu.Bind(
                wx.EVT_MENU,
                lambda _e, c=cat: self.set_category_visible(c, c in self._hidden_categories),
                item,
            )
        self.PopupMenu(menu)
        menu.Destroy()

    # -- Overlapping / nearby object LMB picker -------------------------------

    @staticmethod
    def _point_in_polygon_2d(px, py, poly):
        inside = False
        n = len(poly)
        if n < 3:
            return False
        j = n - 1
        for i in range(n):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    def find_pick_candidates(self, x, y, width=None, height=None, radius_px=20.0):
        """Return sorted ``[(dist_px, obj_index, obj), ...]`` for visible objects under ``(x, y)``."""
        if self.scene is None or not getattr(self.scene, 'objects', None):
            return []
        if width is None or height is None:
            width, height = self.canvas.GetClientSize()
        if width <= 0 or height <= 0:
            return []
        candidates = []
        for idx, obj in enumerate(self.scene.objects):
            obj_kind = getattr(obj, 'kind', getattr(obj, 'category', None))
            if obj_kind in self._hidden_categories:
                continue
            pt = world_to_screen(self.camera, obj.x, obj.y, obj.z, width, height)
            matched = False
            dist = 9999.0
            if pt is not None:
                dist = math.hypot(pt[0] - x, pt[1] - y)
                if dist <= radius_px:
                    matched = True
            if not matched:
                footprint = getattr(obj, 'footprint', None) or ()
                if len(footprint) >= 3:
                    poly_2d = []
                    for fpt in footprint:
                        fx, fy = fpt[0], fpt[1]
                        fz = fpt[2] if len(fpt) > 2 else obj.z
                        sp = world_to_screen(self.camera, fx, fy, fz, width, height)
                        if sp is not None:
                            poly_2d.append((sp[0], sp[1]))
                    if len(poly_2d) >= 3 and self._point_in_polygon_2d(x, y, poly_2d):
                        matched = True
                        dist = min(dist, radius_px + 5.0)
            if matched:
                candidates.append((dist, idx, obj))
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates

    def _select_object_index(self, index, shift=False):
        if not (0 <= index < len(self.scene.objects)):
            return
        if shift:
            if index in self._selected_objects:
                self._selected_objects.remove(index)
            else:
                self._selected_objects.add(index)
            if self._selected_objects:
                first = min(self._selected_objects)
                self._selection = ('object', first)
                if len(self._selected_objects) == 1:
                    self._show_detail(object_detail(self.scene.objects[first]))
                else:
                    self._show_detail('{} objects selected'.format(len(self._selected_objects)))
            else:
                self._selection = None
                self._hide_detail()
        else:
            self._selection = ('object', index)
            self._selected_objects = {index}
            self._show_detail(object_detail(self.scene.objects[index]))
        self._update_edit_buttons()
        self.canvas.Refresh()

    def focus_selected_object(self):
        """Center the 3D camera on the currently selected object(s)."""
        indices = sorted(
            i for i in self._selected_objects
            if 0 <= i < len(self.scene.objects)
        )
        if not indices and self._selection and self._selection[0] == 'object':
            idx = self._selection[1]
            if 0 <= idx < len(self.scene.objects):
                indices = [idx]
        if not indices:
            return False
        cx = sum(float(self.scene.objects[i].x) for i in indices) / len(indices)
        cy = sum(float(self.scene.objects[i].y) for i in indices) / len(indices)
        cz = sum(float(self.scene.objects[i].z) for i in indices) / len(indices)
        focus_dist = min(self.camera.distance, max(self.camera.min_distance, 18.0))
        self.camera.focus_point(cx, cy, cz, distance=focus_dist)
        self.canvas.Refresh()
        return True

    def focus_object(self, list_name, list_index):
        """Select and center the 3D camera on the GIT object ``(list_name, list_index)``."""
        from .area_contents_model import find_object_index

        idx = find_object_index(self.area_model.objects, list_name, list_index)
        if idx < 0 or idx >= len(self.scene.objects):
            return False
        self._select_object_index(idx, shift=False)
        self.focus_selected_object()
        self.canvas.SetFocus()
        return True

    def open_object_properties(self, list_name, list_index):
        """Focus ``(list_name, list_index)`` and open its Instance Properties dialog."""
        if not self.focus_object(list_name, list_index):
            return False
        if self.can_edit_git:
            self._on_edit_selected_object_props(None)
        return True

    def _show_overlap_pick_menu(self, x, y, candidates, shift=False):
        menu = wx.Menu()
        for _dist, idx, obj in candidates:
            cat = str(getattr(obj, 'kind', getattr(obj, 'category', 'object')) or 'object').capitalize()
            name = str(getattr(obj, 'label', '') or getattr(obj, 'template', getattr(obj, 'resref', '')) or '#{}'.format(idx))
            tag = str(getattr(obj, 'tag', '') or '')
            text = '{}: {}'.format(cat, name)
            if tag and tag != name:
                text += ' ({})'.format(tag)
            item = menu.Append(wx.ID_ANY, text)
            menu.Bind(
                wx.EVT_MENU,
                lambda _e, i=idx: self._select_object_index(i, shift=shift),
                item,
            )
        self.canvas.PopupMenu(menu, (int(x), int(y)))
        menu.Destroy()

    # -- RMB Context Menu, Transitions, Spawn Points, GIC Comments ------------

    def _get_selected_git_struct(self, obj=None):
        if obj is None:
            if self._selection is None or self._selection[0] != 'object':
                return None, None
            idx = self._selection[1]
            if not (0 <= idx < len(self.area_model.objects)):
                return None, None
            obj = self.area_model.objects[idx]
        if self.git_gff is None:
            return obj, None
        list_name = getattr(obj, 'list_name', None)
        list_index = getattr(obj, 'list_index', -1)
        if not list_name:
            return obj, None
        root = self.git_gff.getRoot()
        lst = root.entries.get(list_name, ([],))[0] or []
        if 0 <= list_index < len(lst):
            return obj, lst[list_index]
        return obj, None

    def _hit_test_polygon_edge(self, x, y, width, height, threshold_px=10.0):
        """Return edge index *i* (between vertex *i* and *(i+1)%n*) if cursor is near an edge."""
        info = self._selected_polygon_vertices()
        if info is None or width <= 0 or height <= 0:
            return None
        _obj, pts = info
        if len(pts) < 3:
            return None
        screen_pts = [world_to_screen(self.camera, p[0], p[1], p[2], width, height) for p in pts]
        best_idx = None
        best_dist = threshold_px
        n = len(screen_pts)
        for i in range(n):
            a = screen_pts[i]
            b = screen_pts[(i + 1) % n]
            if a is None or b is None:
                continue
            abx, aby = b[0] - a[0], b[1] - a[1]
            ab_len2 = abx * abx + aby * aby
            if ab_len2 < 1e-6:
                continue
            t = max(0.0, min(1.0, ((x - a[0]) * abx + (y - a[1]) * aby) / ab_len2))
            px, py = a[0] + t * abx, a[1] + t * aby
            dist = math.hypot(x - px, y - py)
            if dist <= best_dist:
                best_dist = dist
                best_idx = i
        return best_idx

    def _on_paste_object_at(self, x, y):
        """Paste clipboard object(s) at cursor position on the walkmesh."""
        items = self._clipboard_objects or (
            [self._clipboard_object] if self._clipboard_object is not None else []
        )
        if not self.can_edit_git or not items:
            return
        pt = self._world_point_at_cursor(x, y, default_z=0.0)
        if pt is None:
            wx.MessageBox("Can't paste there", 'Paste Object', wx.OK | wx.ICON_WARNING, self)
            return
        tx, ty, tz = pt
        w_m = max(1, int(self.area_model.width or 1)) * 10.0
        h_m = max(1, int(self.area_model.height or 1)) * 10.0
        if not (0.0 <= tx <= w_m and 0.0 <= ty <= h_m):
            wx.MessageBox("Can't paste there", 'Paste Object', wx.OK | wx.ICON_WARNING, self)
            return
        wz = walkmesh_height_at(self._walkmesh_tris, tx, ty) if self._walkmesh_tris else None
        if self._walkmesh_tris and wz is None:
            wx.MessageBox("Can't paste there", 'Paste Object', wx.OK | wx.ICON_WARNING, self)
            return
        if wz is not None:
            tz = wz

        # Compute centroid of clipboard items so multi-paste preserves relative layout
        ref_x = ref_y = None
        for _ln, st_copy in items:
            for fx, fy in (('PositionX', 'PositionY'), ('XPosition', 'YPosition')):
                if fx in st_copy.entries and fy in st_copy.entries:
                    ref_x = float(st_copy.entries[fx][0])
                    ref_y = float(st_copy.entries[fy][0])
                    break
            if ref_x is not None:
                break

        cmds = []
        for list_name, struct_copy in items:
            new_struct = copy.deepcopy(struct_copy)
            for fx, fy, fz in (('PositionX', 'PositionY', 'PositionZ'), ('XPosition', 'YPosition', 'ZPosition')):
                if fx in new_struct.entries and fy in new_struct.entries:
                    ox = float(new_struct.entries[fx][0])
                    oy = float(new_struct.entries[fy][0])
                    dx = (ox - ref_x) if ref_x is not None else 0.0
                    dy = (oy - ref_y) if ref_y is not None else 0.0
                    new_struct.entries[fx] = (tx + dx, new_struct.entries[fx][1])
                    new_struct.entries[fy] = (ty + dy, new_struct.entries[fy][1])
                    if fz in new_struct.entries:
                        new_struct.entries[fz] = (tz, new_struct.entries[fz][1])
                    break
            cmds.append(AddAreaObjectCommand(self.git_gff, list_name, new_struct))
        if not cmds:
            return
        cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Paste {} objects'.format(len(cmds)))
        self.workspace.execute_command(self.git_key, cmd, source=self)

    def _show_context_menu(self, x, y):
        # Polygon vertex / edge RMB menu when a trigger/encounter is selected
        if self.can_edit_git and self._selection is not None and self._selection[0] == 'object':
            width, height = self.canvas.GetClientSize()
            obj_idx = self._selection[1]
            v_idx = self._hit_test_polygon_vertex(x, y, width, height)
            if v_idx is not None:
                pmenu = wx.Menu()
                mi_del = pmenu.Append(wx.ID_ANY, 'Delete')
                pmenu.Bind(wx.EVT_MENU, lambda _e, oi=obj_idx, vi=v_idx: self.delete_polygon_vertex(oi, vi), mi_del)
                self.canvas.PopupMenu(pmenu, (int(x), int(y)))
                pmenu.Destroy()
                return
            e_idx = self._hit_test_polygon_edge(x, y, width, height)
            if e_idx is not None:
                pmenu = wx.Menu()
                mi_add = pmenu.Append(wx.ID_ANY, 'Add vertex')
                pmenu.Bind(wx.EVT_MENU, lambda _e, oi=obj_idx, ei=e_idx: self.insert_polygon_vertex(oi, after_idx=ei), mi_add)
                self.canvas.PopupMenu(pmenu, (int(x), int(y)))
                pmenu.Destroy()
                return

        # If nothing is selected yet, try selecting under cursor.
        if self._selection is None or self._selection[0] != 'object':
            cands = self.find_pick_candidates(x, y)
            if cands:
                self._select_object_index(cands[0][1], shift=False)

        obj, st = self._get_selected_git_struct()
        menu = wx.Menu()
        if obj is not None:
            mi_props = menu.Append(wx.ID_ANY, 'Edit Properties...')
            menu.Bind(wx.EVT_MENU, self._on_edit_selected_object_props, mi_props)
            if not self.can_edit_git:
                mi_props.Enable(False)

            mi_bp = menu.Append(wx.ID_ANY, 'Open Blueprint')
            menu.Bind(wx.EVT_MENU, lambda _e: self._open_selected_blueprint(), mi_bp)

            if st is not None and str(st.entries.get('Conversation', ('',))[0] or '').strip():
                mi_dlg = menu.Append(wx.ID_ANY, 'Open Conversation')
                menu.Bind(wx.EVT_MENU, lambda _e: self._open_selected_conversation(), mi_dlg)

            if st is not None and str(st.entries.get('LinkedTo', ('',))[0] or '').strip():
                mi_tr = menu.Append(wx.ID_ANY, 'Jump to Transition')
                menu.Bind(wx.EVT_MENU, lambda _e: self.jump_to_transition(obj), mi_tr)

            mi_gic = menu.Append(wx.ID_ANY, 'Edit GIC Comment...')
            menu.Bind(wx.EVT_MENU, lambda _e: self._on_edit_gic_comment(obj), mi_gic)

            if getattr(obj, 'kind', getattr(obj, 'category', None)) == 'door' and self.can_edit_git:
                mi_door = menu.Append(wx.ID_ANY, 'Toggle Door Open/Closed')
                menu.Bind(wx.EVT_MENU, lambda _e: self.toggle_door_state(obj), mi_door)

            if getattr(obj, 'kind', getattr(obj, 'category', None)) == 'encounter' and self.can_edit_git:
                mi_sp = menu.Append(wx.ID_ANY, 'Add Spawn Point Here')
                menu.Bind(wx.EVT_MENU, lambda _e: self._on_add_spawn_point_at(obj, x, y), mi_sp)

            if getattr(obj, 'footprint', None) and self.can_edit_git:
                mi_av = menu.Append(wx.ID_ANY, 'Add Polygon Vertex')
                menu.Bind(wx.EVT_MENU, lambda _e, oi=obj_idx: self.insert_polygon_vertex(oi), mi_av)
                mi_dv = menu.Append(wx.ID_ANY, 'Delete Last Polygon Vertex')
                menu.Bind(wx.EVT_MENU, lambda _e, oi=obj_idx: self.delete_polygon_vertex(oi), mi_dv)

            menu.AppendSeparator()
            mi_cut = menu.Append(wx.ID_ANY, 'Cut\tCtrl+X')
            menu.Bind(wx.EVT_MENU, lambda _e: self.cut_selected_objects(), mi_cut)
            if not self.can_edit_git:
                mi_cut.Enable(False)
            mi_copy = menu.Append(wx.ID_ANY, 'Copy')
            menu.Bind(wx.EVT_MENU, self._on_copy_selected_object, mi_copy)
            mi_del = menu.Append(wx.ID_ANY, 'Delete')
            menu.Bind(wx.EVT_MENU, self._on_delete_selected_object, mi_del)
            if not self.can_edit_git:
                mi_del.Enable(False)
        else:
            mi_paste = menu.Append(wx.ID_ANY, 'Paste Object')
            menu.Bind(wx.EVT_MENU, lambda _e: self._on_paste_object_at(x, y), mi_paste)
            if not (self.can_edit_git and (self._clipboard_object or self._clipboard_objects)):
                mi_paste.Enable(False)

        self.canvas.PopupMenu(menu, (int(x), int(y)))
        menu.Destroy()

    def _open_resource_by_name(self, resref, ext):
        if self.resources is None or not resref:
            return False
        entry = self.resources.find_entry(str(resref).strip().lower(), str(ext).upper())
        if entry is None:
            return False
        top = self.GetTopLevelParent()
        if top is not None and hasattr(top, 'open_resource'):
            top.open_resource(entry)
            return True
        return False

    def _open_selected_blueprint(self):
        obj, st = self._get_selected_git_struct()
        if obj is None:
            return False
        resref = str(getattr(obj, 'template', getattr(obj, 'resref', '')) or '')
        if not resref and st is not None:
            resref = str(st.entries.get('TemplateResRef', ('',))[0] or '')
        ext_map = {
            'creature': 'UTC', 'placeable': 'UTP', 'door': 'UTD',
            'trigger': 'UTT', 'waypoint': 'UTW', 'sound': 'UTS',
            'encounter': 'UTE', 'item': 'UTI', 'store': 'UTM',
        }
        ext = ext_map.get(getattr(obj, 'kind', getattr(obj, 'category', '')), '')
        return self._open_resource_by_name(resref, ext)

    def _open_selected_conversation(self):
        _obj, st = self._get_selected_git_struct()
        if st is None:
            return False
        dlg = str(st.entries.get('Conversation', ('',))[0] or '').strip()
        return self._open_resource_by_name(dlg, 'DLG')

    def jump_to_transition(self, obj=None):
        """Find the target door/waypoint for ``LinkedTo`` and focus/open its area."""
        obj, st = self._get_selected_git_struct(obj)
        if st is None:
            return False
        target_tag = str(st.entries.get('LinkedTo', ('',))[0] or '').strip()
        if not target_tag:
            return False
        # First check current area objects
        for idx, cand in enumerate(self.scene.objects):
            if getattr(cand, 'tag', '') == target_tag and getattr(cand, 'kind', getattr(cand, 'category', '')) in ('door', 'waypoint'):
                self.camera.target_x = cand.x
                self.camera.target_y = cand.y
                self.camera.target_z = cand.z
                self._select_object_index(idx, shift=False)
                return True
        # Otherwise search other module GIT files
        if self.resources is not None:
            for entry in self.resources.list_entries(extension='GIT'):
                if getattr(entry, 'origin', None) != 'module':
                    continue
                try:
                    gff = self.resources.parse_resource(entry)
                    root = gff.getRoot()
                except Exception:
                    continue
                for lname in ('Door List', 'WaypointList'):
                    for item in (root.entries.get(lname, ([],))[0] or []):
                        if str(item.entries.get('Tag', ('',))[0] or '').strip() == target_tag:
                            return self._open_resource_by_name(entry.resref, 'ARE')
        return False

    def add_encounter_spawn_point(self, obj, x, y, z, orientation=0.0):
        """Append a spawn point struct to an encounter's ``SpawnPointList``."""
        obj, st = self._get_selected_git_struct(obj)
        if st is None:
            return False
        from neveredit.file.GFFFile import GFFStruct
        sp = GFFStruct(2)
        sp.add('X', float(x), 'FLOAT')
        sp.add('Y', float(y), 'FLOAT')
        sp.add('Z', float(z), 'FLOAT')
        sp.add('Orientation', float(orientation), 'FLOAT')
        if 'SpawnPointList' in st.entries:
            lst = list(st.entries['SpawnPointList'][0] or [])
            lst.append(sp)
            st.entries['SpawnPointList'] = (lst, 'List')
        else:
            st.add('SpawnPointList', [sp], 'List')
        self.canvas.Refresh()
        return True

    def _on_add_spawn_point_at(self, obj, x, y):
        width, height = self.canvas.GetClientSize()
        pt = screen_to_world_on_plane(self.camera, x, y, width, height, plane_z=obj.z)
        if pt is not None:
            self.add_encounter_spawn_point(obj, pt[0], pt[1], pt[2])

    def _find_gic_entry(self):
        if self.resources is None or self.area_model is None:
            return None
        resref = str(getattr(self.area_model, 'resref', '') or '').strip().lower()
        if not resref:
            return None
        return self.resources.find_entry(resref, 'GIC')

    def get_gic_comment(self, obj):
        """Read the editor comment for *obj* from the area's ``.gic`` resource."""
        entry = self._find_gic_entry()
        if entry is None:
            return ''
        try:
            gff = self.resources.parse_resource(entry)
            root = gff.getRoot()
            lst = root.entries.get(obj.list_name, ([],))[0] or []
            if 0 <= obj.list_index < len(lst):
                return str(lst[obj.list_index].entries.get('Comment', ('',))[0] or '')
        except Exception:
            pass
        return ''

    def set_gic_comment(self, obj, comment):
        """Update the editor comment for *obj* in the area's ``.gic`` resource."""
        entry = self._find_gic_entry()
        if entry is None:
            return False
        try:
            gff = self.resources.parse_resource(entry)
            root = gff.getRoot()
            lst = list(root.entries.get(obj.list_name, ([],))[0] or [])
            from neveredit.file.GFFFile import GFFStruct
            while len(lst) <= obj.list_index:
                s = GFFStruct(0)
                s.add('Comment', '', 'CExoString')
                lst.append(s)
            lst[obj.list_index].entries['Comment'] = (str(comment), 'CExoString')
            root.entries[obj.list_name] = (lst, 'List')
            return True
        except Exception:
            return False

    def _on_edit_gic_comment(self, obj):
        current = self.get_gic_comment(obj)
        dlg = wx.TextEntryDialog(self, 'Editor comment (GIC):', 'GIC Comment', value=current)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self.set_gic_comment(obj, dlg.GetValue())
        finally:
            dlg.Destroy()

    def toggle_door_state(self, obj=None):
        """Toggle a door instance's ``AnimationState`` between 0 (closed) and 1 (open)."""
        obj, st = self._get_selected_git_struct(obj)
        if st is None:
            return None
        cur = int(st.entries.get('AnimationState', (0,))[0] or 0)
        nxt = 0 if cur else 1
        st.entries['AnimationState'] = (nxt, 'BYTE')
        self.canvas.Refresh()
        return nxt

    def play_area_ambient_audio(self):
        """Play the area's configured day/night background music or ambient sound."""
        if self.are_gff is None or self.resources is None:
            return False, 'No area audio configured.'
        from .twoda_resolver import TwoDAResolver
        from .media_viewers import play_resource_audio
        root = self.are_gff.getRoot()
        twoda = TwoDAResolver(self.resources)
        is_night = self._lighting_mode == 'night'
        music_field = 'MusicNight' if is_night else 'MusicDay'
        amb_field = 'AmbientSndNight' if is_night else 'AmbientSndDay'
        for field_name, table_name, col_name in (
            (music_field, 'ambientmusic', 'Resource'),
            (amb_field, 'ambientsound', 'Resource'),
        ):
            if field_name in root.entries:
                row_id = int(root.entries[field_name][0] or 0)
                if row_id > 0:
                    resref = twoda.cell(table_name, row_id, col_name).strip().lower()
                    if resref and resref != '****':
                        return play_resource_audio(self.resources, resref)
        return False, 'No ambient music/sound set in area properties.'

    def _on_play_ambient_audio(self, _event=None):
        ok, msg = self.play_area_ambient_audio()
        if not ok:
            wx.MessageBox(msg, 'Area Ambient Audio', wx.OK | wx.ICON_INFORMATION, self)

    # -- Phase 5A: Advanced Area / 3D Tools -----------------------------------

    def set_camera_preset(self, name):
        """Switch camera to a named preset ('isometric', 'top', 'ortho_top', 'north', 'east')."""
        self.camera.set_preset(name)
        self.canvas.Refresh()
        return self.camera.orthographic

    def set_animation_playing(self, enabled):
        """Start or stop the ~20 FPS animation timer for idle animations, water, and VFX."""
        self._anim_playing = bool(enabled)
        if not hasattr(self, '_anim_time'):
            self._anim_time = 0.0
        if not hasattr(self, '_anim_timer'):
            self._anim_timer = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, self._on_anim_timer, self._anim_timer)
        if self._anim_playing:
            self._anim_timer.Start(50)
        else:
            self._anim_timer.Stop()
        return self._anim_playing

    def _on_anim_timer(self, _event):
        self._anim_time = float(getattr(self, '_anim_time', 0.0)) + 0.05
        self.canvas.Refresh()

    def _activate_eyedropper(self):
        self._tool_mode = 'eyedropper'
        self._set_tool_status('Tool: Eyedropper (click tile to copy)')
        self._sync_tool_buttons()

    def pick_tile_eyedropper(self, tile_index):
        """Capture terrain type (for auto-tiling) or raw tile from *tile_index* into the active tile brush."""
        if self.are_gff is None or self.are_gff.getRoot() is None:
            return None
        tile_list = self.are_gff.getRoot().entries.get('Tile_List')
        if not tile_list or not (0 <= tile_index < len(tile_list[0])):
            return None
        st = tile_list[0][tile_index]
        tid = int(st.entries.get('Tile_ID', (0,))[0] or 0)
        ori = int(st.entries.get('Tile_Orientation', (0,))[0] or 0)
        h = int(st.entries.get('Tile_Height', (0,))[0] or 0)
        terrain_obj = None
        catalog = getattr(self, '_tileset_catalog', None)
        if catalog is not None and hasattr(catalog, 'tiles'):
            tile_def = catalog.tiles.get(tid)
            if tile_def is not None:
                corners = [str(c) for c in (getattr(tile_def, 'corners', None) or ()) if c]
                tname = max(set(corners), key=corners.count) if corners else None
                if tname and hasattr(catalog, 'terrains'):
                    for t in catalog.terrains:
                        if t.name.casefold() == tname.casefold():
                            terrain_obj = t
                            break
        if terrain_obj is not None:
            self._active_tile_brush = ('terrain', terrain_obj, ori, h)
            self._set_tool_status('Tool: Paint {} (click tile)'.format(terrain_obj.label or terrain_obj.name))
        else:
            self._active_tile_brush = ('raw', tid, ori, h)
            self._set_tool_status('Tool: Paint Tile #{} (click tile)'.format(tid))
        self._tool_mode = 'paint_tile'
        self._sync_tool_buttons()
        return {'tile_id': tid, 'orientation': ori, 'height': h}

    def copy_tile_fragment(self, gx0, gy0, gx1, gy1):
        """Copy a rectangular region of tiles into ``self._tile_clipboard``."""
        if self.are_gff is None or self.are_gff.getRoot() is None:
            return None
        tile_list = self.are_gff.getRoot().entries.get('Tile_List')
        if not tile_list or not tile_list[0]:
            return None
        w = max(1, int(self.area_model.width or 1))
        h = max(1, int(self.area_model.height or 1))
        x0, x1 = max(0, min(gx0, gx1)), min(w - 1, max(gx0, gx1))
        y0, y1 = max(0, min(gy0, gy1)), min(h - 1, max(gy0, gy1))
        cells = []
        for gy in range(y0, y1 + 1):
            for gx in range(x0, x1 + 1):
                idx = gy * w + gx
                if 0 <= idx < len(tile_list[0]):
                    st = tile_list[0][idx]
                    cells.append((
                        gx - x0, gy - y0,
                        int(st.entries.get('Tile_ID', (0,))[0] or 0),
                        int(st.entries.get('Tile_Orientation', (0,))[0] or 0),
                        int(st.entries.get('Tile_Height', (0,))[0] or 0),
                    ))
        self._tile_clipboard = {
            'width': x1 - x0 + 1,
            'height': y1 - y0 + 1,
            'cells': cells,
        }
        return self._tile_clipboard

    def paste_tile_fragment(self, dest_gx, dest_gy):
        """Paste ``self._tile_clipboard`` at ``(dest_gx, dest_gy)`` as a single undoable batch."""
        clip = getattr(self, '_tile_clipboard', None)
        if not clip or not self.can_edit_are:
            return 0
        from neveredit.edit.area_commands import BatchEditAreaTilesCommand
        w = max(1, int(self.area_model.width or 1))
        h = max(1, int(self.area_model.height or 1))
        edits = []
        for dx, dy, tid, ori, th in clip['cells']:
            gx, gy = int(dest_gx) + dx, int(dest_gy) + dy
            if 0 <= gx < w and 0 <= gy < h:
                edits.append((gy * w + gx, tid, ori, th))
        if not edits:
            return 0
        cmd = BatchEditAreaTilesCommand(self.are_gff, edits, label='Paste Tile Fragment')
        self.workspace.execute_command(self.are_key, cmd, source=self)
        return len(edits)

    def set_stamp_mode(self, enabled, random_rot=None, random_scale=None, min_spacing=None):
        """Configure continuous object stamp / paint mode."""
        self._stamp_mode = bool(enabled)
        if random_rot is not None:
            self._stamp_random_rot = bool(random_rot)
        elif not hasattr(self, '_stamp_random_rot'):
            self._stamp_random_rot = True
        if random_scale is not None:
            self._stamp_random_scale = bool(random_scale)
        elif not hasattr(self, '_stamp_random_scale'):
            self._stamp_random_scale = False
        if min_spacing is not None:
            self._stamp_min_spacing = max(0.0, float(min_spacing))
        elif not hasattr(self, '_stamp_min_spacing'):
            self._stamp_min_spacing = 2.5
        self._last_stamp_pos = None
        return self._stamp_mode

    def stamp_object_at(self, category_key, resref, world_x, world_y, world_z=0.0, interpolate=False):
        """Place object(s) along the drag path with exact *spacing* and optional random rotation/scale."""
        import random
        spacing = float(getattr(self, '_stamp_min_spacing', 2.5))
        last = getattr(self, '_last_stamp_pos', None)
        wx_t, wy_t, wz_t = float(world_x), float(world_y), float(world_z)

        points = []
        if last is None or spacing <= 0.0:
            points.append((wx_t, wy_t, wz_t))
        else:
            dx = wx_t - last[0]
            dy = wy_t - last[1]
            dist = math.hypot(dx, dy)
            if dist < spacing:
                return False
            if interpolate:
                ux, uy = dx / dist, dy / dist
                cx, cy = last[0], last[1]
                rem = dist
                while rem >= spacing:
                    cx += ux * spacing
                    cy += uy * spacing
                    rem -= spacing
                    wz = walkmesh_height_at(self._walkmesh_tris, cx, cy) if self._walkmesh_tris else None
                    points.append((cx, cy, wz if wz is not None else wz_t))
            else:
                points.append((wx_t, wy_t, wz_t))

        placed = False
        for px, py, pz in points:
            bearing = random.uniform(0.0, 360.0) if getattr(self, '_stamp_random_rot', True) else 0.0
            ok = self.place_object_at(category_key, resref, px, py, pz, bearing_deg=bearing)
            if ok:
                placed = True
                self._last_stamp_pos = (px, py)
                if getattr(self, '_stamp_random_scale', False) and self.can_edit_git:
                    scale = random.uniform(0.85, 1.15)
                    if self.selected_object_index is not None:
                        self.scale_selected_objects(scale)
        return placed

    def drop_selected_to_ground(self):
        """Snap selected object(s) Z coordinate to walkmesh or tile height."""
        indices = self._active_object_indices()
        if not indices or not self.can_edit_git:
            return 0
        count = 0
        for idx in indices:
            if not (0 <= idx < len(self.area_model.objects)):
                continue
            obj = self.area_model.objects[idx]
            target_z = 0.0
            if self._walkmesh_tris is None and self.resources is not None:
                self._walkmesh_tris = (
                    build_area_walkmesh(self.area_model, self.resources)
                    + build_object_walkmeshes(self.area_model, self.resources)
                )
            if self._walkmesh_tris:
                wz = walkmesh_height_at(self._walkmesh_tris, obj.x, obj.y)
                if wz is not None:
                    target_z = float(wz)
            else:
                tile = self.scene.tile_at(obj.x, obj.y)
                if tile is not None:
                    target_z = float(tile.z)
            self.move_object(idx, obj.x, obj.y, target_z)
            count += 1
        return count

    def align_selected_objects(self, axis='x'):
        """Align all selected objects along *axis* ('x', 'y', or 'z') to the first selected object."""
        indices = self._active_object_indices()
        if len(indices) < 2 or not self.can_edit_git:
            return 0
        ax = str(axis or 'x').lower()
        ref = self.area_model.objects[indices[0]]
        count = 0
        for idx in indices[1:]:
            if not (0 <= idx < len(self.area_model.objects)):
                continue
            obj = self.area_model.objects[idx]
            nx = ref.x if ax == 'x' else obj.x
            ny = ref.y if ax == 'y' else obj.y
            nz = ref.z if ax == 'z' else obj.z
            self.move_object(idx, nx, ny, nz)
            count += 1
        return count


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
