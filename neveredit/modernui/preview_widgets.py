"""Reusable 3D/2D preview, PLT color picker, and portrait gallery widgets."""

import re
import wx
from PIL import Image

from .icon_preview import load_portrait_image, load_tga_or_dds_image
from .model_preview import ModelPreview3D
from .plt_texture import PLT_PALETTES


# Standard PLT field specifications for creatures and items.
CREATURE_PLT_FIELDS = (
    ('Color_Skin', 'Skin', PLT_PALETTES[0]),
    ('Color_Hair', 'Hair', PLT_PALETTES[1]),
    ('Color_Tattoo1', 'Tattoo 1', PLT_PALETTES[8]),
    ('Color_Tattoo2', 'Tattoo 2', PLT_PALETTES[9]),
)

ITEM_PLT_FIELDS = (
    ('Cloth1Color', 'Cloth 1', PLT_PALETTES[4]),
    ('Cloth2Color', 'Cloth 2', PLT_PALETTES[5]),
    ('Leather1Color', 'Leather 1', PLT_PALETTES[6]),
    ('Leather2Color', 'Leather 2', PLT_PALETTES[7]),
    ('Metal1Color', 'Metal 1', PLT_PALETTES[2]),
    ('Metal2Color', 'Metal 2', PLT_PALETTES[3]),
)


# ---------------------------------------------------------------------------
# wx-free 2DA model & palette resolution helpers
# ---------------------------------------------------------------------------

def resolve_creature_model_resref(twoda, appearance_id):
    """Return the MDL resref for creature *appearance_id* from ``appearance.2da``."""
    if twoda is None:
        return ''
    race = twoda.cell('appearance', int(appearance_id or 0), 'RACE')
    if not race:
        return ''
    model_type = twoda.cell('appearance', int(appearance_id or 0), 'MODELTYPE').upper()
    if model_type == 'P':
        # Part-based creatures use a skeleton model like pmh0 / pfh0;
        # fall back to the raw RACE prefix if a skeleton is not specified.
        return race.lower()
    return race.lower()


def resolve_placeable_model_resref(twoda, appearance_id):
    """Return the MDL resref for placeable *appearance_id* from ``placeables.2da``."""
    if twoda is None:
        return ''
    return twoda.cell('placeables', int(appearance_id or 0), 'ModelName').lower()


def resolve_door_model_resref(twoda, generic_type=0, appearance_id=None):
    """Return the MDL resref for a door from ``genericdoors.2da`` or ``doortypes.2da``."""
    if twoda is None:
        return ''
    model = twoda.cell('genericdoors', int(generic_type or 0), 'ModelName')
    if not model and appearance_id is not None:
        model = twoda.cell('doortypes', int(appearance_id or 0), 'Model')
    return model.lower()


def resolve_item_model_resref(twoda, base_item_id, model_part1=1):
    """Return a best-effort MDL resref for an item from ``baseitems.2da``."""
    if twoda is None:
        return ''
    bid = int(base_item_id or 0)
    default_model = twoda.cell('baseitems', bid, 'DefaultModel')
    if default_model:
        return default_model.lower()
    item_class = twoda.cell('baseitems', bid, 'ItemClass')
    if item_class:
        part = max(1, int(model_part1 or 1))
        return '{}_{:03d}'.format(item_class.lower(), part)
    return ''


def sample_plt_palette_rgb(resources, palette_name, color_index):
    """Sample a representative ``(r, g, b)`` tuple for *color_index* from *palette_name*."""
    idx = max(0, min(255, int(color_index or 0)))
    img = load_tga_or_dds_image(resources, palette_name) if resources is not None else None
    if isinstance(img, Image.Image) and img.width > 0 and img.height > 0:
        rgba = img.convert('RGBA')
        row = max(0, min(rgba.height - 1, rgba.height - 1 - idx))
        col = min(rgba.width - 1, max(0, int(rgba.width * 0.72)))
        r, g, b, _a = rgba.getpixel((col, row))
        return int(r), int(g), int(b)
    # Deterministic pleasant fallback swatch when game palettes are not attached.
    r = (idx * 37 + 90) % 220 + 25
    g = (idx * 73 + 60) % 220 + 25
    b = (idx * 113 + 40) % 220 + 25
    return int(r), int(g), int(b)


_PORTRAIT_SUFFIX_RE = re.compile(r'^po_(.+?)(?:[smlth])?$', re.IGNORECASE)


def list_available_portraits(resources):
    """Return sorted unique portrait base resrefs discovered in *resources*."""
    if resources is None:
        return []
    found = set()
    for entry in getattr(resources, 'entries', ()) or ():
        ext = str(getattr(entry, 'ext', '') or '').upper()
        if ext not in ('TGA', 'DDS', 'BMP'):
            continue
        resref = str(getattr(entry, 'resref', '') or '').strip().lower()
        if not resref.startswith('po_'):
            continue
        m = _PORTRAIT_SUFFIX_RE.match(resref)
        if m:
            base = m.group(1)
            if base:
                found.add(base)
    return sorted(found)


# ---------------------------------------------------------------------------
# wx widgets
# ---------------------------------------------------------------------------

def pil_to_wx_bitmap(pil_img, max_size=(96, 128)):
    """Convert a PIL Image into a scaled ``wx.Bitmap`` preserving aspect ratio."""
    if pil_img is None:
        return None
    img = pil_img.convert('RGBA')
    max_w, max_h = max(1, int(max_size[0])), max(1, int(max_size[1]))
    if img.width > max_w or img.height > max_h:
        img = img.copy()
        img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    w, h = img.size
    rgb = img.convert('RGB').tobytes()
    alpha = img.getchannel('A').tobytes()
    wx_img = wx.Image(w, h, rgb, alpha)
    return wx.Bitmap(wx_img)


class BitmapPreviewBox(wx.Panel):
    """Compact framed 2D image preview widget for portraits and item icons."""

    def __init__(self, parent, size=(96, 128), placeholder='No preview'):
        super().__init__(parent, style=wx.BORDER_SIMPLE)
        self._max_size = (max(24, size[0] - 8), max(24, size[1] - 8))
        self._placeholder = placeholder
        self.SetMinSize(size)
        self.SetBackgroundColour(wx.Colour(30, 32, 38))

        self._bmp_ctrl = wx.StaticBitmap(self, -1, wx.NullBitmap)
        self._label = wx.StaticText(self, -1, placeholder)
        self._label.SetForegroundColour(wx.Colour(160, 165, 175))

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.AddStretchSpacer(1)
        sizer.Add(self._bmp_ctrl, 0, wx.ALIGN_CENTER | wx.ALL, 2)
        sizer.Add(self._label, 0, wx.ALIGN_CENTER | wx.ALL, 4)
        sizer.AddStretchSpacer(1)
        self.SetSizer(sizer)
        self._bmp_ctrl.Hide()

    def set_image(self, pil_img, fallback_text=None):
        """Display *pil_img* or fall back to placeholder text."""
        bmp = pil_to_wx_bitmap(pil_img, self._max_size) if pil_img is not None else None
        if bmp is not None and bmp.IsOk():
            self._bmp_ctrl.SetBitmap(bmp)
            self._bmp_ctrl.Show()
            self._label.Hide()
        else:
            self._bmp_ctrl.Hide()
            self._label.SetLabel(fallback_text or self._placeholder)
            self._label.Show()
        self.Layout()
        self.Refresh()


class _PLTSwatchDialog(wx.Dialog):
    """Visual grid of PLT palette swatches for picking a color index."""

    def __init__(self, parent, resources, palette_name, current_index=0, max_colors=64):
        super().__init__(parent, title='Select Color ({})'.format(palette_name))
        self.selected_index = int(current_index or 0)
        img = load_tga_or_dds_image(resources, palette_name) if resources is not None else None
        count = min(max_colors, img.height) if isinstance(img, Image.Image) and img.height > 0 else max_colors

        grid = wx.GridSizer(cols=8, vgap=3, hgap=3)
        for idx in range(count):
            r, g, b = sample_plt_palette_rgb(resources, palette_name, idx)
            btn = wx.Button(self, -1, str(idx), size=(34, 24))
            btn.SetBackgroundColour(wx.Colour(r, g, b))
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            btn.SetForegroundColour(wx.BLACK if lum > 130 else wx.WHITE)
            btn.Bind(wx.EVT_BUTTON, lambda _e, i=idx: self._pick(i))
            grid.Add(btn, 0, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.CreateButtonSizer(wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizerAndFit(sizer)

    def _pick(self, idx):
        self.selected_index = idx
        self.EndModal(wx.ID_OK)


class PLTColorPickerPanel(wx.Panel):
    """Grid of PLT color indices with live RGB swatches and click-to-pick dialog."""

    def __init__(self, parent, field_specs, initial_values=None, resources=None,
                 editable=True, on_change=None):
        super().__init__(parent)
        self.resources = resources
        self.editable = bool(editable)
        self._on_change = on_change
        self._ctrls = {}
        self._swatches = {}
        self._palettes = {}
        initial_values = dict(initial_values or {})

        grid = wx.FlexGridSizer(cols=3, vgap=5, hgap=8)
        for field_name, label, palette_name in field_specs:
            val = max(0, min(255, int(initial_values.get(field_name, 0) or 0)))
            grid.Add(wx.StaticText(self, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)

            swatch = wx.Button(self, -1, '', size=(34, 22))
            swatch.SetToolTip('Pick {} color from {}'.format(label, palette_name))
            swatch.Enable(self.editable)

            spin = wx.SpinCtrl(self, -1, min=0, max=255, initial=val, size=(72, -1))
            spin.Enable(self.editable)

            self._ctrls[field_name] = spin
            self._swatches[field_name] = swatch
            self._palettes[field_name] = palette_name
            self._update_swatch(field_name, val)

            spin.Bind(wx.EVT_SPINCTRL, lambda _e, fn=field_name: self._on_spin(fn))
            swatch.Bind(wx.EVT_BUTTON, lambda _e, fn=field_name: self._on_pick(fn))

            grid.Add(swatch, 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(spin, 0, wx.ALIGN_CENTER_VERTICAL)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 4)
        self.SetSizer(sizer)

    def _update_swatch(self, field_name, val):
        r, g, b = sample_plt_palette_rgb(self.resources, self._palettes[field_name], val)
        self._swatches[field_name].SetBackgroundColour(wx.Colour(r, g, b))
        self._swatches[field_name].Refresh()

    def _on_spin(self, field_name):
        val = int(self._ctrls[field_name].GetValue())
        self._update_swatch(field_name, val)
        if self._on_change is not None:
            self._on_change(field_name, val)

    def _on_pick(self, field_name):
        if not self.editable:
            return
        cur = int(self._ctrls[field_name].GetValue())
        dlg = _PLTSwatchDialog(self, self.resources, self._palettes[field_name], cur)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._ctrls[field_name].SetValue(dlg.selected_index)
                self._on_spin(field_name)
        finally:
            dlg.Destroy()

    def get_ctrl(self, field_name):
        return self._ctrls[field_name]

    def get_values(self):
        return {fn: int(ctrl.GetValue()) for fn, ctrl in self._ctrls.items()}


class PortraitGalleryDialog(wx.Dialog):
    """Searchable portrait browser with live 2D preview."""

    def __init__(self, parent, resources=None, current_resref=''):
        super().__init__(parent, title='Select Portrait', size=(520, 400),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.resources = resources
        self._all = list_available_portraits(resources)
        self.selected_resref = str(current_resref or '').strip()

        self.search = wx.SearchCtrl(self, -1)
        self.search.SetDescriptiveText('Filter portraits (e.g. hu_m, el_f, dwarf)...')
        self.search.Bind(wx.EVT_TEXT, self._on_filter)

        self.listbox = wx.ListBox(self, -1)
        self.listbox.Bind(wx.EVT_LISTBOX, self._on_select)
        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self.EndModal(wx.ID_OK))

        self.preview = BitmapPreviewBox(self, size=(144, 224), placeholder='No portrait')
        self.resref_label = wx.StaticText(self, -1, self.selected_resref or '(none)')

        right = wx.BoxSizer(wx.VERTICAL)
        right.Add(self.preview, 0, wx.ALIGN_CENTER | wx.BOTTOM, 6)
        right.Add(self.resref_label, 0, wx.ALIGN_CENTER)

        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(self.listbox, 1, wx.EXPAND | wx.RIGHT, 8)
        body.Add(right, 0, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.search, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(body, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)

        self._populate(self._all)
        if self.selected_resref:
            self._update_preview(self.selected_resref)

    def _populate(self, items):
        self.listbox.Clear()
        for item in items:
            self.listbox.Append(item)
        if self.selected_resref in items:
            self.listbox.SetStringSelection(self.selected_resref)

    def _on_filter(self, _event):
        q = self.search.GetValue().strip().lower()
        if not q:
            self._populate(self._all)
        else:
            self._populate([p for p in self._all if q in p])

    def _on_select(self, _event):
        sel = self.listbox.GetStringSelection()
        if sel:
            self.selected_resref = sel
            self._update_preview(sel)

    def _update_preview(self, resref):
        self.resref_label.SetLabel(resref or '(none)')
        img = load_portrait_image(self.resources, resref) if self.resources is not None else None
        self.preview.set_image(img, fallback_text='Not found')


def create_model_preview(parent, resources=None, resref=None, size=(220, 220), **kwargs):
    """Safe factory returning a :class:`ModelPreview3D` widget."""
    return ModelPreview3D(parent, resources=resources, resref=resref, size=size, **kwargs)
