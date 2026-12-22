"""Dedicated blueprint editors for UTM, UTP, UTD, UTT, UTE, and UTS."""

import wx

from neveredit.edit.blueprint_sync import update_blueprint_instances
from neveredit.file.GFFFile import GFFStruct
from .media_viewers import play_resource_audio
from .preview_widgets import (
    create_model_preview,
    resolve_door_model_resref,
    resolve_placeable_model_resref,
)
from .twoda_resolver import TwoDAResolver


_DEFAULT_FACTIONS = [
    (0, 'Hostile'),
    (1, 'Commoner'),
    (2, 'Merchant'),
    (3, 'Defender'),
]


def estimate_encounter_cr(creatures):
    """Estimate combined Encounter Challenge Rating from ``[(resref, cr, unique), ...]``."""
    if not creatures:
        return 0.0
    crs = [max(0.1, float(c[1])) for c in creatures]
    return round(max(crs) + max(0, len(crs) - 1) * 0.5, 1)


def _parse_id_choice(text, default=0):
    raw = str(text or '').strip()
    if not raw:
        return int(default)
    head = raw.split(':', 1)[0].strip()
    try:
        return int(head)
    except ValueError:
        return int(default)


def collect_module_tags(resources, extensions=None, include_git=True):
    """Collect sorted unique object tags from module blueprints and placed instances."""
    if resources is None:
        return []
    exts = {str(e).upper() for e in (extensions or ())}
    tags = set()
    try:
        entries = resources.list_entries()
    except Exception:
        entries = []
    for entry in entries:
        if getattr(entry, 'origin', None) != 'module':
            continue
        ext = str(getattr(entry, 'ext', '')).upper()
        if exts and ext not in exts and not (include_git and ext == 'GIT'):
            continue
        try:
            gff = resources.parse_resource(entry)
            if gff is None or not hasattr(gff, 'getRoot'):
                continue
            root = gff.getRoot()
        except Exception:
            continue
        if ext == 'GIT':
            if not include_git:
                continue
            list_map = {
                'UTD': 'Door List',
                'UTW': 'WaypointList',
                'UTP': 'Placeable List',
                'UTT': 'TriggerList',
                'UTC': 'Creature List',
                'UTI': 'List',
            }
            target_lists = (
                [list_map[e] for e in exts if e in list_map]
                if exts else list(list_map.values())
            )
            for lname in target_lists:
                for st in (root.entries.get(lname, ([],))[0] or []):
                    if isinstance(st, GFFStruct):
                        t = str(st.entries.get('Tag', ('',))[0] or '').strip()
                        if t:
                            tags.add(t)
        else:
            t = str(root.entries.get('Tag', ('',))[0] or '').strip()
            if t:
                tags.add(t)
    return sorted(tags)


def collect_faction_choices(resources, workspace=None):
    """Return ``['0: Hostile', ...]`` combining standard NWN defaults with ``repute.fac``."""
    by_id = dict(_DEFAULT_FACTIONS)
    gff = None
    entry = None
    if resources is not None:
        try:
            entry = resources.find_entry('repute', 'FAC')
        except Exception:
            entry = None
    if workspace is not None:
        try:
            doc = workspace.get_document(entry.key) if entry is not None else None
            if doc is None:
                for candidate in getattr(workspace, '_documents', {}).values():
                    if (
                        str(getattr(candidate, 'ext', '')).upper() == 'FAC'
                        and str(getattr(candidate, 'name', '')).lower() in ('repute', 'repute.fac')
                    ):
                        doc = candidate
                        break
            if doc is not None and getattr(doc, 'model', None) is not None:
                gff = doc.model
        except Exception:
            gff = None
    if gff is None and resources is not None and entry is not None:
        try:
            gff = resources.parse_resource(entry)
        except Exception:
            gff = None
    if gff is not None and hasattr(gff, 'getRoot') and gff.getRoot() is not None:
        try:
            flist = gff.getRoot().entries.get('FactionList', ([],))[0] or []
            for idx, st in enumerate(flist):
                if isinstance(st, GFFStruct):
                    name = str(st.entries.get('FactionName', ('',))[0] or '').strip()
                    if name:
                        by_id[idx] = name
                    elif idx not in by_id:
                        by_id[idx] = 'Faction {}'.format(idx)
        except Exception:
            pass
    return ['{}: {}'.format(fid, by_id[fid]) for fid in sorted(by_id)]


def collect_trap_choices(twoda):
    """Return ``['0: Minor Spike', ...]`` from ``traps.2da``."""
    out = []
    if twoda is not None:
        try:
            rows = twoda.get_table('traps')
            if rows:
                for idx, row in enumerate(rows):
                    label = ''
                    if isinstance(row, dict):
                        label = str(row.get('Label') or row.get('Name') or '').strip()
                    if label and label != '****':
                        out.append('{}: {}'.format(idx, label))
        except Exception:
            out = []
    return out
from .entity_widgets import (
    InventoryPanel,
    LocStringCtrl,
    ScriptHooksPanel,
    VarTablePanel,
    execute_gff_updates,
    get_loc_text,
    set_loc_text,
)


_HOOKS_BY_EXT = {
    'UTP': (
        ('OnClosed', 'OnClosed'), ('OnDamaged', 'OnDamaged'), ('OnDeath', 'OnDeath'),
        ('OnDisarm', 'OnDisarm'), ('OnHeartbeat', 'OnHeartbeat'),
        ('OnInvDisturbed', 'OnDisturbed'), ('OnLock', 'OnLock'),
        ('OnMeleeAttacked', 'OnAttacked'), ('OnOpen', 'OnOpen'),
        ('OnSpellCastAt', 'OnSpellCastAt'), ('OnTrapTriggered', 'OnTrapTriggered'),
        ('OnUnlock', 'OnUnlock'), ('OnUsed', 'OnUsed'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTD': (
        ('OnClick', 'OnAreaTransitionClick'), ('OnClosed', 'OnClosed'),
        ('OnDamaged', 'OnDamaged'), ('OnDeath', 'OnDeath'),
        ('OnDisarm', 'OnDisarm'), ('OnFailToOpen', 'OnFailToOpen'),
        ('OnHeartbeat', 'OnHeartbeat'), ('OnLock', 'OnLock'),
        ('OnMeleeAttacked', 'OnAttacked'), ('OnOpen', 'OnOpen'),
        ('OnSpellCastAt', 'OnSpellCastAt'), ('OnTrapTriggered', 'OnTrapTriggered'),
        ('OnUnlock', 'OnUnlock'), ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTT': (
        ('ScriptOnEnter', 'OnEnter'), ('ScriptOnExit', 'OnExit'),
        ('ScriptHeartbeat', 'OnHeartbeat'), ('ScriptUserDefine', 'OnUserDefined'),
        ('OnClick', 'OnClick'), ('OnDisarm', 'OnDisarm'),
        ('OnTrapTriggered', 'OnTrapTriggered'),
    ),
    'UTE': (
        ('OnEntered', 'OnEnter'), ('OnExit', 'OnExit'),
        ('OnExhausted', 'OnExhausted'), ('OnHeartbeat', 'OnHeartbeat'),
        ('OnUserDefined', 'OnUserDefined'),
    ),
    'UTM': (
        ('OnOpenStore', 'OnOpenStore'), ('OnStoreClosed', 'OnStoreClosed'),
    ),
}


class BlueprintEditorPanel(wx.Panel):
    """Deep domain editor for UTM, UTP, UTD, UTT, UTE, and UTS blueprints."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.resolver = resolver
        self.twoda = TwoDAResolver(resources, resolver)
        self.ext = str(getattr(entry, 'ext', '')).upper()
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._root = gff.getRoot()
        self._name_field = 'LocName' if 'LocName' in self._root.entries else 'LocalizedName'
        self._enc_creatures = []
        self._sound_resrefs = []

        nb = wx.Notebook(self, -1)
        self._build_general_tab(nb)
        if self.ext in ('UTD', 'UTP', 'UTT'):
            self._build_locks_traps_tab(nb)
        if self.ext == 'UTP':
            nb.AddPage(
                InventoryPanel(
                    nb, gff, list_field='ItemList', entry=entry,
                    workspace=workspace, resources=resources, editable=self.editable,
                ),
                'Inventory',
            )
        if self.ext == 'UTE':
            self._build_encounter_creatures_tab(nb)
        if self.ext == 'UTS':
            self._build_sound_files_tab(nb)

        hooks = _HOOKS_BY_EXT.get(self.ext)
        if hooks:
            nb.AddPage(
                ScriptHooksPanel(
                    nb, gff, hooks, entry=entry, workspace=workspace,
                    resources=resources, on_open_resource=on_open_resource,
                    editable=self.editable,
                ),
                'Scripts',
            )
        nb.AddPage(
            VarTablePanel(nb, gff, entry=entry, workspace=workspace, editable=self.editable),
            'Variables',
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(nb, 1, wx.EXPAND)
        if self.editable:
            btn_row = wx.BoxSizer(wx.HORIZONTAL)
            sync_btn = wx.Button(self, -1, 'Update Instances')
            sync_btn.Bind(wx.EVT_BUTTON, self._on_sync_instances)
            apply_btn = wx.Button(self, -1, 'Apply Changes')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            btn_row.Add(sync_btn, 0, wx.RIGHT, 8)
            btn_row.Add(apply_btn, 0)
            outer.Add(btn_row, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _val(self, name, default=0):
        return self._root.entries[name][0] if name in self._root.entries else default

    def _build_general_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.name_ctrl = LocStringCtrl(panel, self._root, self._name_field, resolver=self.resolver, editable=self.editable)
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        for label, ctrl in (
            ('Name:', self.name_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.extra_ctrls = {}
        self.flag_cbs = {}
        specs = []
        flag_specs = []
        if self.ext == 'UTM':
            specs = [
                ('MarkUp', 'Mark Up (%):', 'INT', 0, 1000, 100),
                ('MarkDown', 'Mark Down (%):', 'INT', 0, 1000, 50),
                ('StoreGold', 'Store Gold (-1=inf):', 'INT', -1, 9999999, -1),
                ('MaxBuyPrice', 'Max Buy Price (-1=inf):', 'INT', -1, 9999999, -1),
                ('BM_MarkDown', 'Black Market MarkDown (%):', 'INT', 0, 1000, 25),
            ]
            flag_specs = [('BlackMarket', 'Black Market', 0)]
        elif self.ext in ('UTP', 'UTD'):
            specs = [
                ('Appearance', 'Appearance ID:', 'DWORD', 0, 65535, 0),
                ('HP', 'Hit Points:', 'SHORT', 1, 32767, 15),
                ('Hardness', 'Hardness:', 'BYTE', 0, 255, 5),
            ]
            if self.ext == 'UTD':
                specs.insert(0, ('GenericType', 'Door Type ID:', 'BYTE', 0, 255, 0))
            flag_specs = [('Plot', 'Plot', 0), ('Static', 'Static', 0), ('Useable', 'Useable', 1)]
            if self.ext == 'UTP':
                flag_specs.append(('HasInventory', 'Has Inventory', 0))
        elif self.ext == 'UTE':
            specs = [
                ('MaxCreatures', 'Max Creatures:', 'INT', 1, 64, 4),
                ('RecCreatures', 'Rec Creatures:', 'INT', 1, 64, 2),
                ('Respawns', 'Respawns (-1=inf):', 'INT', -1, 999, 0),
                ('ResetTime', 'Reset Time (s):', 'INT', 0, 99999, 1800),
            ]
            flag_specs = [('Active', 'Active', 1), ('Reset', 'Respawns', 0), ('PlayerOnly', 'Player Only', 1)]
        elif self.ext == 'UTS':
            specs = [
                ('Volume', 'Volume (0-127):', 'BYTE', 0, 127, 127),
                ('Interval', 'Interval (ms):', 'DWORD', 0, 999999, 0),
            ]
            flag_specs = [
                ('Active', 'Active', 1), ('Looping', 'Looping', 0),
                ('Continuous', 'Continuous', 0), ('Random', 'Random', 0),
                ('Positional', 'Positional', 1),
            ]

        for field, label, gff_type, lo, hi, default in specs:
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._val(field, default) or default)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.extra_ctrls[field] = (gff_type, ctrl)

        self.faction_ctrl = None
        if self.ext in ('UTP', 'UTD', 'UTT', 'UTE'):
            fac_choices = collect_faction_choices(self.resources)
            cur_fac = int(self._val('Faction', 1) or 0)
            cur_text = next((c for c in fac_choices if c.startswith('{}:'.format(cur_fac))), str(cur_fac))
            grid.Add(wx.StaticText(panel, -1, 'Faction:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.faction_ctrl = wx.ComboBox(panel, -1, value=cur_text, choices=fac_choices)
            self.faction_ctrl.Enable(self.editable)
            grid.Add(self.faction_ctrl, 1, wx.EXPAND)

        self.linked_to_ctrl = None
        self.linked_flags_ctrl = None
        if self.ext in ('UTD', 'UTT'):
            target_tags = collect_module_tags(self.resources, extensions=('UTD', 'UTW'))
            grid.Add(wx.StaticText(panel, -1, 'Transition Target:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_to_ctrl = wx.ComboBox(panel, -1, value=str(self._val('LinkedTo', '')), choices=target_tags)
            self.linked_to_ctrl.Enable(self.editable)
            grid.Add(self.linked_to_ctrl, 1, wx.EXPAND)

            grid.Add(wx.StaticText(panel, -1, 'Transition Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
            self.linked_flags_ctrl = wx.Choice(panel, -1, choices=['0: None', '1: Door', '2: Waypoint'])
            lflag = max(0, min(2, int(self._val('LinkedToFlags', 0) or 0)))
            self.linked_flags_ctrl.SetSelection(lflag)
            self.linked_flags_ctrl.Enable(self.editable)
            grid.Add(self.linked_flags_ctrl, 0)

        self.model_preview = None
        left_sizer = wx.BoxSizer(wx.VERTICAL)
        left_sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        if flag_specs:
            frow = wx.BoxSizer(wx.HORIZONTAL)
            for field, label, default in flag_specs:
                cb = wx.CheckBox(panel, -1, label)
                cb.SetValue(bool(int(self._val(field, default) or 0)))
                cb.Enable(self.editable)
                frow.Add(cb, 0, wx.RIGHT, 10)
                self.flag_cbs[field] = cb
            left_sizer.Add(frow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        if self.ext in ('UTP', 'UTD'):
            self.model_preview = create_model_preview(panel, resources=self.resources, size=(210, 210))
            for field in ('Appearance', 'GenericType'):
                if field in self.extra_ctrls:
                    self.extra_ctrls[field][1].Bind(wx.EVT_SPINCTRL, lambda _e: self._refresh_model_preview())
            body = wx.BoxSizer(wx.HORIZONTAL)
            body.Add(left_sizer, 1, wx.EXPAND)
            body.Add(self.model_preview, 0, wx.EXPAND | wx.ALL, 10)
            panel.SetSizer(body)
            self._refresh_model_preview()
        else:
            panel.SetSizer(left_sizer)
        nb.AddPage(panel, 'General')

    def _refresh_model_preview(self):
        if self.model_preview is None:
            return
        if self.ext == 'UTP':
            app_id = int(self.extra_ctrls['Appearance'][1].GetValue()) if 'Appearance' in self.extra_ctrls else int(self._val('Appearance', 0) or 0)
            mdl = resolve_placeable_model_resref(self.twoda, app_id)
        elif self.ext == 'UTD':
            gtype = int(self.extra_ctrls['GenericType'][1].GetValue()) if 'GenericType' in self.extra_ctrls else int(self._val('GenericType', 0) or 0)
            app_id = int(self.extra_ctrls['Appearance'][1].GetValue()) if 'Appearance' in self.extra_ctrls else int(self._val('Appearance', 0) or 0)
            mdl = resolve_door_model_resref(self.twoda, gtype, app_id)
        else:
            mdl = ''
        self.model_preview.set_model(mdl or None)

    def _build_locks_traps_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)
        self.lock_trap_cbs = {}
        self.lock_trap_nums = {}

        if self.ext in ('UTD', 'UTP'):
            for field, label in (
                ('Lockable', 'Lockable'), ('Locked', 'Locked'),
                ('KeyRequired', 'Key Required'), ('AutoRemoveKey', 'Auto-Remove Key'),
            ):
                cb = wx.CheckBox(panel, -1, label)
                cb.SetValue(bool(int(self._val(field, 0) or 0)))
                cb.Enable(self.editable)
                grid.Add(wx.StaticText(panel, -1, ''), 0)
                grid.Add(cb, 0)
                self.lock_trap_cbs[field] = cb

            grid.Add(wx.StaticText(panel, -1, 'Key Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
            key_tags = collect_module_tags(self.resources, extensions=('UTI',))
            self.key_name_ctrl = wx.ComboBox(panel, -1, value=str(self._val('KeyName', '')), choices=key_tags)
            self.key_name_ctrl.Enable(self.editable)
            grid.Add(self.key_name_ctrl, 1, wx.EXPAND)

            for field, label in (('OpenLockDC', 'Open Lock DC:'), ('CloseLockDC', 'Close Lock DC:')):
                grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
                ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=max(0, min(255, int(self._val(field, 0) or 0))))
                ctrl.Enable(self.editable)
                grid.Add(ctrl, 0)
                self.lock_trap_nums[field] = ('BYTE', ctrl)
        else:
            self.key_name_ctrl = None

        for field, label in (
            ('TrapFlag', 'Trapped'), ('TrapDetectable', 'Trap Detectable'),
            ('TrapDisarmable', 'Trap Disarmable'), ('TrapOneShot', 'Trap One-Shot'),
        ):
            cb = wx.CheckBox(panel, -1, label)
            cb.SetValue(bool(int(self._val(field, 0) or 0)))
            cb.Enable(self.editable)
            grid.Add(wx.StaticText(panel, -1, ''), 0)
            grid.Add(cb, 0)
            self.lock_trap_cbs[field] = cb

        trap_choices = collect_trap_choices(self.twoda)
        cur_trap = max(0, min(255, int(self._val('TrapType', 0) or 0)))
        cur_trap_text = next((c for c in trap_choices if c.startswith('{}:'.format(cur_trap))), str(cur_trap))
        grid.Add(wx.StaticText(panel, -1, 'Trap Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.trap_type_ctrl = wx.ComboBox(panel, -1, value=cur_trap_text, choices=trap_choices)
        self.trap_type_ctrl.Enable(self.editable)
        grid.Add(self.trap_type_ctrl, 1, wx.EXPAND)

        for field, label in (
            ('TrapDetectDC', 'Trap Detect DC:'),
            ('DisarmDC', 'Trap Disarm DC:'),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=max(0, min(255, int(self._val(field, 0) or 0))))
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.lock_trap_nums[field] = ('BYTE', ctrl)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Locks & Traps')

    def _build_encounter_creatures_tab(self, nb):
        panel = wx.Panel(nb)
        for s in (self._root.entries.get('CreatureList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                self._enc_creatures.append((
                    str(s.entries.get('ResRef', ('',))[0] or ''),
                    float(s.entries.get('CR', (1.0,))[0] or 1.0),
                    bool(int(s.entries.get('SingleSpawn', (0,))[0] or 0)),
                ))
        self.enc_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.enc_list.InsertColumn(0, 'Creature ResRef', width=200)
        self.enc_list.InsertColumn(1, 'CR', width=70)
        self.enc_list.InsertColumn(2, 'Unique', width=70)

        sizer = wx.BoxSizer(wx.VERTICAL)
        self.enc_cr_label = wx.StaticText(panel, -1, '')
        sizer.Add(self.enc_cr_label, 0, wx.LEFT | wx.TOP, 6)
        sizer.Add(self.enc_list, 1, wx.EXPAND | wx.ALL, 6)
        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.enc_res = wx.TextCtrl(panel, -1, '')
            self.enc_res.SetHint('Creature ResRef')
            self.enc_cr = wx.TextCtrl(panel, -1, '1.0', size=(60, -1))
            self.enc_uniq = wx.CheckBox(panel, -1, 'Unique')
            pal_b = wx.Button(panel, -1, 'Palette...', style=wx.BU_EXACTFIT)
            add_b = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
            del_b = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            pal_b.Bind(wx.EVT_BUTTON, self._on_pick_enc_creature)
            add_b.Bind(wx.EVT_BUTTON, self._on_add_enc_creature)
            del_b.Bind(wx.EVT_BUTTON, self._on_del_enc_creature)
            row.Add(self.enc_res, 1, wx.RIGHT, 4)
            row.Add(self.enc_cr, 0, wx.RIGHT, 4)
            row.Add(self.enc_uniq, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(pal_b, 0, wx.RIGHT, 4)
            row.Add(add_b, 0, wx.RIGHT, 4)
            row.Add(del_b, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

            resp_row = wx.BoxSizer(wx.HORIZONTAL)
            self.enc_reset_cb = wx.CheckBox(panel, -1, 'Respawns')
            self.enc_reset_cb.SetValue(bool(int(self._val('Reset', 0) or 0)))
            self.enc_reset_time = wx.SpinCtrl(panel, -1, min=0, max=60000, initial=max(0, int(self._val('ResetTime', 60) or 60)), size=(72, -1))
            self.enc_max_creatures = wx.SpinCtrl(panel, -1, min=1, max=64, initial=max(1, int(self._val('MaxCreatures', 4) or 4)), size=(60, -1))
            self.enc_rec_creatures = wx.SpinCtrl(panel, -1, min=1, max=64, initial=max(1, int(self._val('RecCreatures', 2) or 2)), size=(60, -1))
            resp_row.Add(self.enc_reset_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            resp_row.Add(wx.StaticText(panel, -1, 'Reset(s):'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            resp_row.Add(self.enc_reset_time, 0, wx.RIGHT, 8)
            resp_row.Add(wx.StaticText(panel, -1, 'Max:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            resp_row.Add(self.enc_max_creatures, 0, wx.RIGHT, 8)
            resp_row.Add(wx.StaticText(panel, -1, 'Rec:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            resp_row.Add(self.enc_rec_creatures, 0)
            sizer.Add(resp_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(sizer)
        self._refresh_enc()
        nb.AddPage(panel, 'Creatures')

    def _on_pick_enc_creature(self, _event):
        if self.resources is None:
            return
        utcs = sorted({e.resref for e in self.resources.list_entries(extension='UTC')})
        if not utcs:
            return
        dlg = wx.SingleChoiceDialog(self, 'Choose creature blueprint (UTC):', 'Creature Palette', utcs)
        if dlg.ShowModal() == wx.ID_OK:
            resref = dlg.GetStringSelection()
            self.enc_res.SetValue(resref)
            try:
                parsed = self.resources.get_parsed_resource(resref, 'UTC')
                if parsed is not None and hasattr(parsed, 'getRoot') and parsed.getRoot() is not None:
                    cr = float(parsed.getRoot().entries.get('ChallengeRating', (1.0,))[0] or 1.0)
                    self.enc_cr.SetValue('{:.1f}'.format(cr))
            except Exception:
                pass
        dlg.Destroy()

    def _refresh_enc(self):
        self.enc_list.DeleteAllItems()
        for res, cr, uniq in self._enc_creatures:
            r = self.enc_list.InsertItem(self.enc_list.GetItemCount(), res)
            self.enc_list.SetItem(r, 1, '{:.1f}'.format(cr))
            self.enc_list.SetItem(r, 2, 'Yes' if uniq else 'No')
        if hasattr(self, 'enc_cr_label'):
            self.enc_cr_label.SetLabel(
                'Estimated Encounter CR: {:.1f} ({} creature(s))'.format(
                    estimate_encounter_cr(self._enc_creatures), len(self._enc_creatures),
                )
            )

    def add_encounter_creature(self, resref, cr=1.0, unique=False):
        self._enc_creatures.append((str(resref).strip().lower(), float(cr), bool(unique)))
        self._refresh_enc()

    def _on_add_enc_creature(self, _event):
        res = self.enc_res.GetValue().strip()
        if not res:
            return
        try:
            cr = float(self.enc_cr.GetValue().strip())
        except ValueError:
            cr = 1.0
        self.add_encounter_creature(res, cr, self.enc_uniq.GetValue())

    def _on_del_enc_creature(self, _event):
        idx = self.enc_list.GetFirstSelected()
        if 0 <= idx < len(self._enc_creatures):
            self._enc_creatures.pop(idx)
            self._refresh_enc()

    def _build_sound_files_tab(self, nb):
        panel = wx.Panel(nb)
        for s in (self._root.entries.get('Sounds', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                self._sound_resrefs.append(str(s.entries.get('Sound', ('',))[0] or ''))
        self.snd_list = wx.ListBox(panel, -1, choices=self._sound_resrefs)
        self.snd_list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_play_sound)

        play_row = wx.BoxSizer(wx.HORIZONTAL)
        self.snd_play_btn = wx.Button(panel, -1, 'Play', style=wx.BU_EXACTFIT)
        self.snd_play_btn.Bind(wx.EVT_BUTTON, self._on_play_sound)
        self.snd_status_lbl = wx.StaticText(panel, -1, '')
        play_row.Add(self.snd_play_btn, 0, wx.RIGHT, 8)
        play_row.Add(self.snd_status_lbl, 1, wx.ALIGN_CENTER_VERTICAL)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(play_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(self.snd_list, 1, wx.EXPAND | wx.ALL, 6)
        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.snd_res = wx.TextCtrl(panel, -1, '')
            self.snd_res.SetHint('Sound ResRef')
            add_b = wx.Button(panel, -1, 'Add', style=wx.BU_EXACTFIT)
            del_b = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_b.Bind(wx.EVT_BUTTON, self._on_add_sound)
            del_b.Bind(wx.EVT_BUTTON, self._on_del_sound)
            row.Add(self.snd_res, 1, wx.RIGHT, 4)
            row.Add(add_b, 0, wx.RIGHT, 4)
            row.Add(del_b, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Sounds')

    def play_selected_sound(self):
        sel = self.snd_list.GetSelection()
        if not (0 <= sel < len(self._sound_resrefs)):
            msg = 'Select a sound ResRef to play.'
            self.snd_status_lbl.SetLabel(msg)
            return False, msg
        ok, msg = play_resource_audio(self.resources, self._sound_resrefs[sel])
        self.snd_status_lbl.SetLabel(msg)
        return ok, msg

    def _on_play_sound(self, _event):
        self.play_selected_sound()

    def _on_add_sound(self, _event):
        res = self.snd_res.GetValue().strip().lower()
        if res:
            self._sound_resrefs.append(res)
            self.snd_list.Set(self._sound_resrefs)

    def _on_del_sound(self, _event):
        sel = self.snd_list.GetSelection()
        if 0 <= sel < len(self._sound_resrefs):
            self._sound_resrefs.pop(sel)
            self.snd_list.Set(self._sound_resrefs)

    def apply_changes(self):
        updates = [
            (self._name_field, 'CExoLocString', self.name_ctrl.get_loc_value()),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
        ]
        for field, (gff_type, ctrl) in self.extra_ctrls.items():
            updates.append((field, gff_type, int(ctrl.GetValue())))
        for field, cb in self.flag_cbs.items():
            updates.append((field, 'BYTE', 1 if cb.GetValue() else 0))
        if self.faction_ctrl is not None:
            updates.append(('Faction', 'DWORD', max(0, _parse_id_choice(self.faction_ctrl.GetValue(), 1))))
        if self.linked_to_ctrl is not None:
            updates.append(('LinkedTo', 'CExoString', self.linked_to_ctrl.GetValue().strip()))
        if self.linked_flags_ctrl is not None:
            updates.append(('LinkedToFlags', 'BYTE', max(0, int(self.linked_flags_ctrl.GetSelection()))))
        if hasattr(self, 'lock_trap_cbs'):
            for field, cb in self.lock_trap_cbs.items():
                updates.append((field, 'BYTE', 1 if cb.GetValue() else 0))
            for field, (gff_type, ctrl) in self.lock_trap_nums.items():
                updates.append((field, gff_type, int(ctrl.GetValue())))
            if hasattr(self, 'trap_type_ctrl') and self.trap_type_ctrl is not None:
                updates.append(('TrapType', 'BYTE', max(0, min(255, _parse_id_choice(self.trap_type_ctrl.GetValue(), 0)))))
            if self.key_name_ctrl is not None:
                updates.append(('KeyName', 'CExoString', self.key_name_ctrl.GetValue().strip()))
        if self.ext == 'UTE':
            c_structs = []
            for res, cr, uniq in self._enc_creatures:
                s = GFFStruct(0)
                s.add('ResRef', res, 'ResRef')
                s.add('CR', float(cr), 'FLOAT')
                s.add('SingleSpawn', 1 if uniq else 0, 'BYTE')
                c_structs.append(s)
            updates.append(('CreatureList', 'List', c_structs))
            if hasattr(self, 'enc_reset_cb'):
                updates.append(('Reset', 'BYTE', 1 if self.enc_reset_cb.GetValue() else 0))
                updates.append(('ResetTime', 'INT', int(self.enc_reset_time.GetValue())))
                updates.append(('MaxCreatures', 'INT', int(self.enc_max_creatures.GetValue())))
                updates.append(('RecCreatures', 'INT', int(self.enc_rec_creatures.GetValue())))
        if self.ext == 'UTS':
            s_structs = []
            for res in self._sound_resrefs:
                s = GFFStruct(0)
                s.add('Sound', res, 'ResRef')
                s_structs.append(s)
            updates.append(('Sounds', 'List', s_structs))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self,
            label='Edit {} Blueprint'.format(self.ext),
        )

    def _on_sync_instances(self, _event):
        from .module_maintenance_dialogs import UpdateInstancesDialog
        dlg = UpdateInstancesDialog(self, self.entry.resref, self.entry.ext)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            cats = dlg.get_selected_categories()
        finally:
            dlg.Destroy()
        self.apply_changes()
        count = update_blueprint_instances(self.resources, self.entry, source=self, categories=cats)
        wx.MessageBox(
            'Updated {} placed instance(s) across module areas.'.format(count),
            'Update Instances', wx.OK | wx.ICON_INFORMATION, self,
        )
