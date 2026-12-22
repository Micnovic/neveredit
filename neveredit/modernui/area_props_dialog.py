"""Tabbed Area Properties dialog for editing ARE + GIT AreaProperties."""

import copy
import re
import wx

from neveredit.edit import Command, normalize_loc_string
from neveredit.file.GFFFile import GFFStruct
from .instance_props_dialog import _VarTableTab, build_var_table
from .media_viewers import play_resource_audio, stop_resource_audio


def rgb_to_int(r, g, b):
    """Pack ``(r, g, b)`` 0..255 components into a 24-bit ``0xRRGGBB`` int."""
    rr = max(0, min(255, int(r)))
    gg = max(0, min(255, int(g)))
    bb = max(0, min(255, int(b)))
    return (rr << 16) | (gg << 8) | bb


def int_to_rgb(val):
    """Unpack a 24-bit ``0xRRGGBB`` int into ``(r, g, b)``."""
    v = int(val or 0) & 0xFFFFFF
    return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)


def int_to_hex(val):
    """Format a 24-bit ``0xRRGGBB`` int as ``#RRGGBB``."""
    return '#{:06X}'.format(int(val or 0) & 0xFFFFFF)


def parse_rgb_color(text, default=0):
    """Parse ``#RRGGBB``, ``0xRRGGBB``, ``RRGGBB``, or ``R,G,B`` into 24-bit int."""
    raw = str(text or '').strip()
    if not raw:
        return int(default) & 0xFFFFFF
    m_rgb = re.match(r'^(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})$', raw)
    if m_rgb:
        return rgb_to_int(int(m_rgb.group(1)), int(m_rgb.group(2)), int(m_rgb.group(3)))
    clean = raw[1:] if raw.startswith('#') else (raw[2:] if raw.lower().startswith('0x') else raw)
    if re.fullmatch(r'[0-9a-fA-F]{6}', clean):
        return int(clean, 16) & 0xFFFFFF
    try:
        return int(raw, 0) & 0xFFFFFF
    except ValueError:
        return int(default) & 0xFFFFFF


def load_2da_entries(resources, table_name, label_cols=('Name', 'Label', 'Description'), res_col=None):
    """Return ``[(row_id, label, resource_name), ...]`` from ``<table_name>.2da``."""
    if resources is None:
        return []
    try:
        entry = resources.find_entry(str(table_name).lower(), '2DA')
        if entry is None:
            return []
        tda = resources.parse_entry(entry)
        rows = getattr(tda, 'rows', None) or []
        raw_cols = getattr(tda, 'columnLabels', None) or getattr(tda, 'columns', None) or []
        cols = [str(c).casefold() for c in raw_cols]
        if not rows or not cols:
            return []
        strrefs = getattr(resources, 'strrefs', None)
        want_labels = [c.casefold() for c in label_cols]
        want_res = res_col.casefold() if res_col else None
        out = []
        for idx, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                continue
            rmap = {cols[i]: row[i] for i in range(min(len(cols), len(row)))}
            lbl = ''
            for col in want_labels:
                val = str(rmap.get(col) or '').strip()
                if val and val != '****':
                    if val.isdigit() and strrefs is not None:
                        resolved = strrefs.lookup(int(val))
                        if resolved:
                            val = resolved
                    lbl = val
                    break
            if not lbl:
                continue
            res = ''
            if want_res:
                rval = str(rmap.get(want_res) or '').strip()
                if rval and rval != '****':
                    res = rval.lower()
            out.append((idx, lbl, res))
        return out
    except Exception:
        return []


def _parse_choice_id(text, default=0):
    raw = str(text or '').strip()
    if not raw:
        return int(default)
    head = raw.split(':', 1)[0].strip()
    try:
        return int(head)
    except ValueError:
        return int(default)


class RGBHexColorCtrl(wx.Panel):
    """Color picker with bi-directional synced Swatch, manual Hex, and manual R/G/B inputs."""

    def __init__(self, parent, initial_val=0, on_change=None):
        super().__init__(parent)
        self._on_change = on_change
        self._syncing = False
        r, g, b = int_to_rgb(initial_val)

        self.picker = wx.ColourPickerCtrl(self, -1, wx.Colour(r, g, b))
        self.hex_ctrl = wx.TextCtrl(self, -1, int_to_hex(initial_val), size=(78, -1))
        self.r_spin = wx.SpinCtrl(self, -1, min=0, max=255, initial=r, size=(54, -1))
        self.g_spin = wx.SpinCtrl(self, -1, min=0, max=255, initial=g, size=(54, -1))
        self.b_spin = wx.SpinCtrl(self, -1, min=0, max=255, initial=b, size=(54, -1))

        self.picker.Bind(wx.EVT_COLOURPICKER_CHANGED, self._on_picker)
        self.hex_ctrl.Bind(wx.EVT_TEXT, self._on_hex)
        for sp in (self.r_spin, self.g_spin, self.b_spin):
            sp.Bind(wx.EVT_SPINCTRL, self._on_rgb)

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(self.picker, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        sizer.Add(wx.StaticText(self, -1, 'Hex:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
        sizer.Add(self.hex_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        for lbl, sp in (('R:', self.r_spin), ('G:', self.g_spin), ('B:', self.b_spin)):
            sizer.Add(wx.StaticText(self, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            sizer.Add(sp, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.SetSizer(sizer)

    def GetColorInt(self):
        return rgb_to_int(self.r_spin.GetValue(), self.g_spin.GetValue(), self.b_spin.GetValue())

    def SetColorInt(self, val):
        self._syncing = True
        try:
            r, g, b = int_to_rgb(val)
            self.picker.SetColour(wx.Colour(r, g, b))
            self.hex_ctrl.ChangeValue(int_to_hex(val))
            self.r_spin.SetValue(r)
            self.g_spin.SetValue(g)
            self.b_spin.SetValue(b)
        finally:
            self._syncing = False

    def _emit(self):
        if self._on_change is not None:
            self._on_change(self.GetColorInt())

    def _on_picker(self, _e):
        if self._syncing:
            return
        c = self.picker.GetColour()
        self.SetColorInt(rgb_to_int(c.Red(), c.Green(), c.Blue()))
        self._emit()

    def _on_hex(self, _e):
        if self._syncing:
            return
        raw = self.hex_ctrl.GetValue().strip()
        clean = raw[1:] if raw.startswith('#') else (raw[2:] if raw.lower().startswith('0x') else raw)
        if not re.fullmatch(r'[0-9a-fA-F]{6}', clean):
            return
        val = int(clean, 16) & 0xFFFFFF
        self._syncing = True
        try:
            r, g, b = int_to_rgb(val)
            self.picker.SetColour(wx.Colour(r, g, b))
            self.r_spin.SetValue(r)
            self.g_spin.SetValue(g)
            self.b_spin.SetValue(b)
        finally:
            self._syncing = False
        self._emit()

    def _on_rgb(self, _e):
        if self._syncing:
            return
        val = self.GetColorInt()
        self._syncing = True
        try:
            r, g, b = int_to_rgb(val)
            self.picker.SetColour(wx.Colour(r, g, b))
            self.hex_ctrl.ChangeValue(int_to_hex(val))
        finally:
            self._syncing = False
        self._emit()


class ApplyAreaPropertiesCommand(Command):
    """Atomically apply edited fields to an ARE GFF root struct."""

    def __init__(self, are_gff, updates):
        self._gff = are_gff
        self._updates = list(updates)
        root = are_gff.getRoot()
        self._prev = {
            name: copy.deepcopy(root.entries[name]) if name in root.entries else None
            for name, _, _ in self._updates
        }
        self.label = 'Edit Area Properties'

    def execute(self):
        root = self._gff.getRoot()
        for name, gff_type, val in self._updates:
            if name in root.entries:
                root.entries[name] = (copy.deepcopy(val), root.entries[name][1])
            else:
                root.add(name, copy.deepcopy(val), gff_type)

    def undo(self):
        root = self._gff.getRoot()
        for name, prev in self._prev.items():
            if prev is None:
                root.entries.pop(name, None)
            else:
                root.entries[name] = copy.deepcopy(prev)


class ApplyGitAudioPropertiesCommand(Command):
    """Atomically apply edited audio fields to GIT ``AreaProperties`` struct."""

    def __init__(self, git_gff, updates):
        self._gff = git_gff
        self._updates = list(updates)
        root = git_gff.getRoot()
        self._had_struct = 'AreaProperties' in root.entries
        self._prev_struct = (
            copy.deepcopy(root.entries['AreaProperties'])
            if self._had_struct else None
        )
        self.label = 'Edit Area Audio'

    def execute(self):
        root = self._gff.getRoot()
        if 'AreaProperties' not in root.entries:
            root.add('AreaProperties', GFFStruct(100), 'Struct')
        props = root.entries['AreaProperties'][0]
        for name, gff_type, val in self._updates:
            if name in props.entries:
                props.entries[name] = (val, props.entries[name][1])
            else:
                props.add(name, val, gff_type)

    def undo(self):
        root = self._gff.getRoot()
        if not self._had_struct:
            root.entries.pop('AreaProperties', None)
        else:
            root.entries['AreaProperties'] = copy.deepcopy(self._prev_struct)


class AreaPropertiesDialog(wx.Dialog):
    """Aurora-style Area Properties dialog (General, Lighting/Fog, Weather, Audio, Scripts, Variables)."""

    def __init__(self, parent, are_gff, git_gff=None, workspace=None, are_key=None, git_key=None,
                 on_live_preview=None, resources=None, on_open_script=None):
        super().__init__(
            parent, -1, 'Area Properties',
            size=(620, 500),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.are_gff = are_gff
        self.git_gff = git_gff
        self.workspace = workspace
        self.are_key = are_key
        self.git_key = git_key
        self.resources = resources
        self._on_open_script = on_open_script
        self._on_live_preview = on_live_preview
        self._are_root = are_gff.getRoot()
        self._git_props = None
        if git_gff is not None and 'AreaProperties' in git_gff.getRoot().entries:
            self._git_props = git_gff.getRoot().entries['AreaProperties'][0]

        self.notebook = wx.Notebook(self, -1)
        self._build_general_tab()
        self._build_lighting_tab()
        self._build_weather_tab()
        if git_gff is not None:
            self._build_audio_tab()
        self._build_scripts_tab()
        self.var_tab = _VarTableTab(self.notebook, self._are_root)
        self.notebook.AddPage(self.var_tab, 'Variables')

        if self._on_live_preview is not None:
            for cb in (self.day_night_cb, self.is_night_cb):
                cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._emit_live_preview())
            self.skybox_ctrl.Bind(wx.EVT_COMBOBOX, lambda _e: self._emit_live_preview())
            for sp in (self.sun_fog_ctrl, self.moon_fog_ctrl):
                sp.Bind(wx.EVT_SPINCTRL, lambda _e: self._emit_live_preview())
            for sp in self.weather_ctrls.values():
                sp.Bind(wx.EVT_SPINCTRL, lambda _e: self._emit_live_preview())

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self.Bind(wx.EVT_WINDOW_DESTROY, lambda _e: stop_resource_audio())

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _are_val(self, name, default=0):
        if name in self._are_root.entries:
            return self._are_root.entries[name][0]
        return default

    def _git_val(self, name, default=0):
        if self._git_props is not None and name in self._git_props.entries:
            return self._git_props.entries[name][0]
        return default

    def _make_2da_combo(self, panel, table_name, current_id, label_cols=('Name', 'Label'), res_col=None):
        entries = load_2da_entries(self.resources, table_name, label_cols=label_cols, res_col=res_col)
        choices = ['{}: {}'.format(rid, lbl) for rid, lbl, _res in entries]
        res_map = {rid: res for rid, _lbl, res in entries}
        cur_text = str(int(current_id or 0))
        for rid, lbl, _res in entries:
            if rid == int(current_id or 0):
                cur_text = '{}: {}'.format(rid, lbl)
                break
        cb = wx.ComboBox(panel, -1, value=cur_text, choices=choices)
        return cb, res_map

    def _build_general_tab(self):
        panel = wx.ScrolledWindow(self.notebook)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        name_txt = ''
        if 'Name' in self._are_root.entries:
            _sr, pairs = normalize_loc_string(self._are_root.entries['Name'][0])
            name_txt = dict(pairs).get(0, pairs[0][1] if pairs else '')
        grid.Add(wx.StaticText(panel, -1, 'Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.name_ctrl = wx.TextCtrl(panel, -1, name_txt)
        grid.Add(self.name_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._are_val('Tag', '')))
        grid.Add(self.tag_ctrl, 1, wx.EXPAND)

        flags = int(self._are_val('Flags', 0) or 0)
        self.interior_cb = wx.CheckBox(panel, -1, 'Interior')
        self.interior_cb.SetValue(bool(flags & 1))
        self.underground_cb = wx.CheckBox(panel, -1, 'Underground')
        self.underground_cb.SetValue(bool(flags & 2))
        self.natural_cb = wx.CheckBox(panel, -1, 'Natural')
        self.natural_cb.SetValue(bool(flags & 4))
        self.norest_cb = wx.CheckBox(panel, -1, 'No Rest')
        self.norest_cb.SetValue(bool(int(self._are_val('NoRest', 0) or 0)))

        grid.Add(wx.StaticText(panel, -1, 'Shadow Opacity (0-100):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.shadow_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=100,
            initial=max(0, min(100, int(self._are_val('ShadowOpacity', 50) or 0))),
        )
        grid.Add(self.shadow_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'SkyBox:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.skybox_ctrl, _ = self._make_2da_combo(
            panel, 'skyboxes', int(self._are_val('SkyBox', 0) or 0),
            label_cols=('LABEL', 'NAME'),
        )
        grid.Add(self.skybox_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Load Screen:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.loadscreen_ctrl, _ = self._make_2da_combo(
            panel, 'loadscreens', int(self._are_val('LoadScreenID', 0) or 0),
            label_cols=('Label', 'Name', 'BMPResRef'),
        )
        grid.Add(self.loadscreen_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'PvP Setting:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.pvp_ctrl = wx.Choice(panel, -1, choices=['0: No PvP', '1: Party PvP', '2: Full PvP'])
        self.pvp_ctrl.SetSelection(max(0, min(2, int(self._are_val('PlayerVsPlayer', 0) or 0))))
        grid.Add(self.pvp_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'Mod Spot Check:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.spot_ctrl = wx.SpinCtrl(
            panel, -1, min=-50, max=50,
            initial=max(-50, min(50, int(self._are_val('ModSpotCheck', 0) or 0))),
        )
        grid.Add(self.spot_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'Mod Listen Check:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.listen_ctrl = wx.SpinCtrl(
            panel, -1, min=-50, max=50,
            initial=max(-50, min(50, int(self._are_val('ModListenCheck', 0) or 0))),
        )
        grid.Add(self.listen_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'Comments:'), 0, wx.ALIGN_TOP)
        self.comments_ctrl = wx.TextCtrl(
            panel, -1, str(self._are_val('Comments', '') or ''),
            style=wx.TE_MULTILINE, size=(-1, 60),
        )
        grid.Add(self.comments_ctrl, 1, wx.EXPAND)

        flags_row = wx.BoxSizer(wx.HORIZONTAL)
        for cb in (self.interior_cb, self.underground_cb, self.natural_cb, self.norest_cb):
            flags_row.Add(cb, 0, wx.RIGHT, 10)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        sizer.Add(flags_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'General')

    def _build_lighting_tab(self):
        panel = wx.ScrolledWindow(self.notebook)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        self.day_night_cb = wx.CheckBox(panel, -1, 'Day/Night Cycle')
        self.day_night_cb.SetValue(bool(int(self._are_val('DayNightCycle', 1) or 0)))
        self.is_night_cb = wx.CheckBox(panel, -1, 'Always Night')
        self.is_night_cb.SetValue(bool(int(self._are_val('IsNight', 0) or 0)))
        self.sun_shadows_cb = wx.CheckBox(panel, -1, 'Sun Shadows')
        self.sun_shadows_cb.SetValue(bool(int(self._are_val('SunShadows', 1) or 0)))
        self.moon_shadows_cb = wx.CheckBox(panel, -1, 'Moon Shadows')
        self.moon_shadows_cb.SetValue(bool(int(self._are_val('MoonShadows', 1) or 0)))

        self.light_ctrls = {}
        on_col_chg = (lambda _v: self._emit_live_preview()) if self._on_live_preview else None
        for field, label in (
            ('SunAmbientColor', 'Sun Ambient:'),
            ('SunDiffuseColor', 'Sun Diffuse:'),
            ('SunFogColor', 'Sun Fog Color:'),
            ('MoonAmbientColor', 'Moon Ambient:'),
            ('MoonDiffuseColor', 'Moon Diffuse:'),
            ('MoonFogColor', 'Moon Fog Color:'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = int(self._are_val(field, 0) or 0)
            ctrl = RGBHexColorCtrl(panel, initial_val=val, on_change=on_col_chg)
            grid.Add(ctrl, 1, wx.EXPAND)
            self.light_ctrls[field] = ctrl

        grid.Add(wx.StaticText(panel, -1, 'Sun Fog Amount (0-15):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sun_fog_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=255,
            initial=max(0, min(255, int(self._are_val('SunFogAmount', 0) or 0))),
        )
        grid.Add(self.sun_fog_ctrl, 0)

        grid.Add(wx.StaticText(panel, -1, 'Moon Fog Amount (0-15):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.moon_fog_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=255,
            initial=max(0, min(255, int(self._are_val('MoonFogAmount', 0) or 0))),
        )
        grid.Add(self.moon_fog_ctrl, 0)

        row = wx.BoxSizer(wx.HORIZONTAL)
        for cb in (self.day_night_cb, self.is_night_cb, self.sun_shadows_cb, self.moon_shadows_cb):
            row.Add(cb, 0, wx.RIGHT, 10)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(row, 0, wx.ALL, 10)
        sizer.Add(grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Lighting & Fog')

    def _build_weather_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        self.weather_ctrls = {}
        for field, label, lo, hi in (
            ('ChanceRain', 'Chance of Rain (0-100):', 0, 100),
            ('ChanceSnow', 'Chance of Snow (0-100):', 0, 100),
            ('ChanceLightning', 'Chance of Lightning (0-100):', 0, 100),
            ('WindPower', 'Wind Power (0-2):', 0, 2),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._are_val(field, 0) or 0)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            grid.Add(ctrl, 0)
            self.weather_ctrls[field] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Weather')

    def _build_audio_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=3, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)
        self.audio_ctrls = {}
        self._audio_res_maps = {}
        self._audio_play_btns = {}
        self._playing_audio_field = None

        for field, label, table, res_col in (
            ('MusicDay', 'Day Music:', 'ambientmusic', 'Resource'),
            ('MusicNight', 'Night Music:', 'ambientmusic', 'Resource'),
            ('MusicBattle', 'Battle Music:', 'ambientmusic', 'Resource'),
            ('AmbientSndDay', 'Ambient Sound Day:', 'ambientsound', 'Resource'),
            ('AmbientSndNight', 'Ambient Sound Night:', 'ambientsound', 'Resource'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = int(self._git_val(field, 0) or 0)
            cb, rmap = self._make_2da_combo(
                panel, table, val, label_cols=('DisplayName', 'Description', 'Resource'), res_col=res_col,
            )
            grid.Add(cb, 1, wx.EXPAND)
            play_btn = wx.Button(panel, -1, 'Play', style=wx.BU_EXACTFIT)
            play_btn.Bind(wx.EVT_BUTTON, lambda _e, f=field: self._on_play_audio(f))
            grid.Add(play_btn, 0)
            self.audio_ctrls[field] = cb
            self._audio_res_maps[field] = rmap
            self._audio_play_btns[field] = play_btn

        for field, label in (
            ('AmbientSndDayVol', 'Ambient Day Volume (0-127):'),
            ('AmbientSndNightVol', 'Ambient Night Volume (0-127):'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(0, min(127, int(self._git_val(field, 0) or 0)))
            ctrl = wx.SpinCtrl(panel, -1, min=0, max=127, initial=val)
            grid.Add(ctrl, 0)
            grid.Add(wx.StaticText(panel, -1, ''), 0)
            self.audio_ctrls[field] = ctrl

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Audio')

    def _reset_audio_play_btn(self):
        prev = getattr(self, '_playing_audio_field', None)
        if prev is not None:
            btn = self._audio_play_btns.get(prev)
            if btn is not None:
                btn.SetLabel('Play')
            self._playing_audio_field = None

    def _on_play_audio(self, field):
        if self.resources is None:
            return
        if self._playing_audio_field == field:
            stop_resource_audio()
            self._reset_audio_play_btn()
            return
        self._reset_audio_play_btn()
        ctrl = self.audio_ctrls.get(field)
        if ctrl is None:
            return
        rid = _parse_choice_id(ctrl.GetValue(), 0)
        res = self._audio_res_maps.get(field, {}).get(rid, '')
        if not res:
            stop_resource_audio()
            return
        ok, _msg = play_resource_audio(self.resources, res)
        if ok:
            self._playing_audio_field = field
            btn = self._audio_play_btns.get(field)
            if btn is not None:
                btn.SetLabel('Stop')

    def _build_scripts_tab(self):
        panel = wx.Panel(self.notebook)
        scripts = sorted({
            e.resref for e in (self.resources.list_entries(extension='NSS', source='module') if self.resources else [])
        })
        grid = wx.FlexGridSizer(cols=4, vgap=8, hgap=6)
        grid.AddGrowableCol(1, 1)
        self.script_ctrls = {}
        for field, label in (
            ('OnEnter', 'OnEnter:'),
            ('OnExit', 'OnExit:'),
            ('OnHeartbeat', 'OnHeartbeat:'),
            ('OnUserDefined', 'OnUserDefined:'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            cb = wx.ComboBox(panel, -1, value=str(self._are_val(field, '') or ''), choices=scripts)
            grid.Add(cb, 1, wx.EXPAND)
            edit_btn = wx.Button(panel, -1, 'Edit', style=wx.BU_EXACTFIT)
            wiz_btn = wx.Button(panel, -1, 'Wizard', style=wx.BU_EXACTFIT)
            edit_btn.Bind(wx.EVT_BUTTON, lambda _e, c=cb: self._on_edit_script(c))
            wiz_btn.Bind(wx.EVT_BUTTON, lambda _e, c=cb: self._on_wizard_script(c))
            grid.Add(edit_btn, 0)
            grid.Add(wiz_btn, 0)
            self.script_ctrls[field] = cb
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Scripts')

    def _on_edit_script(self, ctrl):
        if self._on_open_script is None or self.resources is None:
            return
        res = ctrl.GetValue().strip().lower()
        if not res:
            return
        entry = self.resources.find_entry(res, 'NSS')
        if entry is not None:
            self._on_open_script(entry)

    def _on_wizard_script(self, ctrl):
        from .script_wizard import ScriptWizardDialog
        dlg = ScriptWizardDialog(self)
        if dlg.ShowModal() == wx.ID_OK and dlg.result:
            resref, code = dlg.result
            if self.resources is not None:
                self.resources.add_module_resource(
                    resref, 'NSS', code.encode('latin1', errors='replace'),
                )
            ctrl.SetValue(resref)
        dlg.Destroy()

    def apply_changes(self):
        flags = (
            (1 if self.interior_cb.GetValue() else 0)
            | (2 if self.underground_cb.GetValue() else 0)
            | (4 if self.natural_cb.GetValue() else 0)
        )
        if 'Name' in self._are_root.entries:
            strref, pairs = normalize_loc_string(self._are_root.entries['Name'][0])
        else:
            strref, pairs = -1, []
        mapping = dict(pairs)
        mapping[0] = self.name_ctrl.GetValue()
        new_name = normalize_loc_string((strref, sorted(mapping.items())))

        are_updates = [
            ('Name', 'CExoLocString', new_name),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('Flags', 'DWORD', flags),
            ('NoRest', 'BYTE', 1 if self.norest_cb.GetValue() else 0),
            ('ShadowOpacity', 'BYTE', int(self.shadow_ctrl.GetValue())),
            ('SkyBox', 'BYTE', max(0, min(255, _parse_choice_id(self.skybox_ctrl.GetValue(), 0)))),
            ('LoadScreenID', 'WORD', max(0, min(65535, _parse_choice_id(self.loadscreen_ctrl.GetValue(), 0)))),
            ('PlayerVsPlayer', 'BYTE', max(0, min(2, int(self.pvp_ctrl.GetSelection())))),
            ('ModSpotCheck', 'INT', int(self.spot_ctrl.GetValue())),
            ('ModListenCheck', 'INT', int(self.listen_ctrl.GetValue())),
            ('Comments', 'CExoString', self.comments_ctrl.GetValue()),
            ('DayNightCycle', 'BYTE', 1 if self.day_night_cb.GetValue() else 0),
            ('IsNight', 'BYTE', 1 if self.is_night_cb.GetValue() else 0),
            ('SunShadows', 'BYTE', 1 if self.sun_shadows_cb.GetValue() else 0),
            ('MoonShadows', 'BYTE', 1 if self.moon_shadows_cb.GetValue() else 0),
            ('SunFogAmount', 'BYTE', int(self.sun_fog_ctrl.GetValue())),
            ('MoonFogAmount', 'BYTE', int(self.moon_fog_ctrl.GetValue())),
        ]
        for field, ctrl in self.light_ctrls.items():
            are_updates.append((field, 'DWORD', ctrl.GetColorInt() & 0xFFFFFF))
        for field, ctrl in self.weather_ctrls.items():
            are_updates.append((field, 'INT', int(ctrl.GetValue())))
        for field, ctrl in getattr(self, 'script_ctrls', {}).items():
            are_updates.append((field, 'ResRef', ctrl.GetValue().strip()[:16]))
        are_updates.append(('VarTable', 'List', build_var_table(self.var_tab.get_rows())))

        are_cmd = ApplyAreaPropertiesCommand(self.are_gff, are_updates)
        if self.workspace is not None and self.are_key is not None:
            self.workspace.execute_command(self.are_key, are_cmd, source=self)
        else:
            are_cmd.execute()

        if self.git_gff is not None and hasattr(self, 'audio_ctrls'):
            git_updates = []
            for field, ctrl in self.audio_ctrls.items():
                if isinstance(ctrl, wx.SpinCtrl):
                    git_updates.append((field, 'INT', int(ctrl.GetValue())))
                else:
                    git_updates.append((field, 'INT', _parse_choice_id(ctrl.GetValue(), 0)))
            git_cmd = ApplyGitAudioPropertiesCommand(self.git_gff, git_updates)
            if self.workspace is not None and self.git_key is not None:
                self.workspace.execute_command(self.git_key, git_cmd, source=self)
            else:
                git_cmd.execute()

    def _emit_live_preview(self):
        if self._on_live_preview is None:
            return
        data = {
            'IsNight': 1 if self.is_night_cb.GetValue() else 0,
            'SkyBox': _parse_choice_id(self.skybox_ctrl.GetValue(), 0),
            'SunFogAmount': int(self.sun_fog_ctrl.GetValue()),
            'MoonFogAmount': int(self.moon_fog_ctrl.GetValue()),
        }
        for field, ctrl in self.light_ctrls.items():
            data[field] = ctrl.GetColorInt() & 0xFFFFFF
        for field, ctrl in self.weather_ctrls.items():
            data[field] = int(ctrl.GetValue())
        self._on_live_preview(data)

    def _on_ok(self, _event):
        try:
            self.apply_changes()
        except Exception as exc:
            wx.MessageBox(str(exc), 'Invalid Value', wx.OK | wx.ICON_ERROR, self)
            return
        self.EndModal(wx.ID_OK)
