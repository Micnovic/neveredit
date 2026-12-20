"""Tabbed Area Properties dialog for editing ARE + GIT AreaProperties."""

import copy
import wx

from neveredit.edit import Command, normalize_loc_string
from neveredit.file.GFFFile import GFFStruct
from .instance_props_dialog import _VarTableTab, build_var_table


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
    """Aurora-style Area Properties dialog (General, Lighting/Fog, Weather, Audio)."""

    def __init__(self, parent, are_gff, git_gff=None, workspace=None, are_key=None, git_key=None,
                 on_live_preview=None):
        super().__init__(
            parent, -1, 'Area Properties',
            size=(520, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.are_gff = are_gff
        self.git_gff = git_gff
        self.workspace = workspace
        self.are_key = are_key
        self.git_key = git_key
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
            for sp in (self.skybox_ctrl, self.sun_fog_ctrl, self.moon_fog_ctrl):
                sp.Bind(wx.EVT_SPINCTRL, lambda _e: self._emit_live_preview())
            for tc in self.light_ctrls.values():
                tc.Bind(wx.EVT_TEXT, lambda _e: self._emit_live_preview())
            for sp in self.weather_ctrls.values():
                sp.Bind(wx.EVT_SPINCTRL, lambda _e: self._emit_live_preview())

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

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

    def _build_general_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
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

        grid.Add(wx.StaticText(panel, -1, 'SkyBox ID:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.skybox_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=255,
            initial=max(0, min(255, int(self._are_val('SkyBox', 0) or 0))),
        )
        grid.Add(self.skybox_ctrl, 0)

        flags_row = wx.BoxSizer(wx.HORIZONTAL)
        for cb in (self.interior_cb, self.underground_cb, self.natural_cb, self.norest_cb):
            flags_row.Add(cb, 0, wx.RIGHT, 10)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        sizer.Add(flags_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'General')

    def _build_lighting_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        self.day_night_cb = wx.CheckBox(panel, -1, 'Day/Night Cycle')
        self.day_night_cb.SetValue(bool(int(self._are_val('DayNightCycle', 1) or 0)))
        self.is_night_cb = wx.CheckBox(panel, -1, 'Always Night')
        self.is_night_cb.SetValue(bool(int(self._are_val('IsNight', 0) or 0)))

        self.light_ctrls = {}
        for field, label in (
            ('SunAmbientColor', 'Sun Ambient (hex RGB):'),
            ('SunDiffuseColor', 'Sun Diffuse (hex RGB):'),
            ('MoonAmbientColor', 'Moon Ambient (hex RGB):'),
            ('MoonDiffuseColor', 'Moon Diffuse (hex RGB):'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = int(self._are_val(field, 0) or 0)
            ctrl = wx.TextCtrl(panel, -1, '0x{:06X}'.format(val & 0xFFFFFF))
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
        row.Add(self.day_night_cb, 0, wx.RIGHT, 12)
        row.Add(self.is_night_cb, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(row, 0, wx.ALL, 10)
        sizer.Add(grid, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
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
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        self.audio_ctrls = {}
        for field, label, lo, hi in (
            ('MusicDay', 'Day Music ID:', 0, 999),
            ('MusicNight', 'Night Music ID:', 0, 999),
            ('MusicBattle', 'Battle Music ID:', 0, 999),
            ('AmbientSndDay', 'Ambient Sound Day ID:', 0, 999),
            ('AmbientSndNight', 'Ambient Sound Night ID:', 0, 999),
            ('AmbientSndDayVol', 'Ambient Day Volume (0-127):', 0, 127),
            ('AmbientSndNightVol', 'Ambient Night Volume (0-127):', 0, 127),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._git_val(field, 0) or 0)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            grid.Add(ctrl, 0)
            self.audio_ctrls[field] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Audio')

    def _build_scripts_tab(self):
        panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)
        self.script_ctrls = {}
        for field, label in (
            ('OnEnter', 'OnEnter:'),
            ('OnExit', 'OnExit:'),
            ('OnHeartbeat', 'OnHeartbeat:'),
            ('OnUserDefined', 'OnUserDefined:'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            tc = wx.TextCtrl(panel, -1, str(self._are_val(field, '') or ''))
            grid.Add(tc, 1, wx.EXPAND)
            self.script_ctrls[field] = tc
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        panel.SetSizer(sizer)
        self.notebook.AddPage(panel, 'Scripts')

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
            ('SkyBox', 'BYTE', int(self.skybox_ctrl.GetValue())),
            ('DayNightCycle', 'BYTE', 1 if self.day_night_cb.GetValue() else 0),
            ('IsNight', 'BYTE', 1 if self.is_night_cb.GetValue() else 0),
            ('SunFogAmount', 'BYTE', int(self.sun_fog_ctrl.GetValue())),
            ('MoonFogAmount', 'BYTE', int(self.moon_fog_ctrl.GetValue())),
        ]
        for field, ctrl in self.light_ctrls.items():
            are_updates.append((field, 'DWORD', int(ctrl.GetValue().strip(), 0) & 0xFFFFFF))
        for field, ctrl in self.weather_ctrls.items():
            are_updates.append((field, 'INT', int(ctrl.GetValue())))
        for field, ctrl in getattr(self, 'script_ctrls', {}).items():
            are_updates.append((field, 'ResRef', ctrl.GetValue().strip()))
        are_updates.append(('VarTable', 'List', build_var_table(self.var_tab.get_rows())))

        are_cmd = ApplyAreaPropertiesCommand(self.are_gff, are_updates)
        if self.workspace is not None and self.are_key is not None:
            self.workspace.execute_command(self.are_key, are_cmd, source=self)
        else:
            are_cmd.execute()

        if self.git_gff is not None and hasattr(self, 'audio_ctrls'):
            git_updates = [
                (field, 'INT', int(ctrl.GetValue()))
                for field, ctrl in self.audio_ctrls.items()
            ]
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
            'SkyBox': int(self.skybox_ctrl.GetValue()),
            'SunFogAmount': int(self.sun_fog_ctrl.GetValue()),
            'MoonFogAmount': int(self.moon_fog_ctrl.GetValue()),
        }
        for field, ctrl in self.light_ctrls.items():
            try:
                data[field] = int(ctrl.GetValue().strip(), 0) & 0xFFFFFF
            except Exception:
                pass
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
