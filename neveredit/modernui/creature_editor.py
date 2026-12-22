"""Dedicated Creature (UTC / BIC) editor with 2DA dropdowns, classes, feats, skills & equipment."""

import copy
import wx

from neveredit.file.GFFFile import GFFStruct
from .blueprint_editor import collect_faction_choices
from .creature_cr import compute_creature_derived_stats
from .entity_widgets import (
    InventoryPanel,
    LocStringCtrl,
    ScriptHooksPanel,
    VarTablePanel,
    execute_gff_updates,
    get_loc_text,
    set_loc_text,
)
from .extra_viewers import parse_ssf_bytes
from .icon_preview import load_portrait_image
from .media_viewers import play_resource_audio
from .preview_widgets import (
    CREATURE_PLT_FIELDS,
    ITEM_PLT_FIELDS,
    BitmapPreviewBox,
    PLTColorPickerPanel,
    PortraitGalleryDialog,
    create_model_preview,
    resolve_creature_model_resref,
)
from .twoda_resolver import TwoDAResolver


CREATURE_SCRIPT_HOOKS = (
    ('ScriptAttacked', 'OnPhysicalAttacked'),
    ('ScriptDamaged', 'OnDamaged'),
    ('ScriptDeath', 'OnDeath'),
    ('ScriptDialogue', 'OnConversation'),
    ('ScriptDisturbed', 'OnDisturbed'),
    ('ScriptEndRound', 'OnEndCombatRound'),
    ('ScriptHeartbeat', 'OnHeartbeat'),
    ('ScriptOnBlocked', 'OnBlocked'),
    ('ScriptOnNotice', 'OnPerception'),
    ('ScriptRested', 'OnRested'),
    ('ScriptSpawn', 'OnSpawn'),
    ('ScriptSpellAt', 'OnSpellCastAt'),
    ('ScriptUserDefine', 'OnUserDefined'),
)

EQUIPMENT_SLOTS = (
    (1, 'Head (Helmet)'),
    (2, 'Chest (Armor)'),
    (4, 'Boots'),
    (8, 'Arms (Gloves/Bracers)'),
    (16, 'Right Hand (Weapon)'),
    (32, 'Left Hand (Shield/Offhand)'),
    (64, 'Cloak'),
    (128, 'Left Ring'),
    (256, 'Right Ring'),
    (512, 'Neck (Amulet)'),
    (1024, 'Belt'),
    (2048, 'Arrows'),
    (4096, 'Bullets'),
    (8192, 'Bolts'),
    (16384, 'Creature Left Weapon (CWeaponL)'),
    (32768, 'Creature Right Weapon (CWeaponR)'),
    (65536, 'Creature Bite/Special (CWeaponB)'),
    (131072, 'Creature Hide/Armour (CArmour)'),
)


def _make_id_combo(parent, current_id, options, editable=True):
    """Create a ComboBox showing 'id: Name' entries, preserving numeric fallback."""
    choices = [disp for _, disp in options]
    initial = str(current_id)
    for oid, disp in options:
        if oid == int(current_id):
            initial = disp
            break
    ctrl = wx.ComboBox(parent, -1, value=initial, choices=choices)
    ctrl.Enable(editable)
    return ctrl


def _parse_id_combo(ctrl, default=0):
    raw = ctrl.GetValue().strip()
    if ':' in raw:
        raw = raw.split(':', 1)[0].strip()
    try:
        return int(raw)
    except ValueError:
        return int(default)


class CreatureEditorPanel(wx.Panel):
    """Tabbed Creature (UTC/BIC) editor with 2DA-backed dropdowns and full character tabs."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None, creature_payload=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self.resolver = resolver
        self._initial_payload = creature_payload
        self._preloaded_models = creature_payload.models if creature_payload is not None else None
        self._preloaded_textures = creature_payload.textures if creature_payload is not None else None
        self.twoda = (
            creature_payload.twoda
            if (creature_payload is not None and creature_payload.twoda is not None)
            else TwoDAResolver(resources, resolver)
        )
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._root = gff.getRoot()
        self._classes = self._read_classes()
        self._class_spells = self._read_class_spells()
        self._spec_abilities = self._read_spec_abilities()
        self._feats = self._read_feats()
        self._skills = self._read_skills()
        self._equip = self._read_equip()

        nb = wx.Notebook(self, -1)
        self._build_basic_tab(nb)
        self._build_body_parts_tab(nb)
        self._build_stats_tab(nb)
        self._build_classes_tab(nb)
        self._build_spells_tab(nb)
        self._build_special_abilities_tab(nb)
        self._build_feats_tab(nb)
        self._build_skills_tab(nb)
        self._build_equipment_tab(nb)
        nb.AddPage(
            InventoryPanel(
                nb, gff, list_field='ItemList', entry=entry,
                workspace=workspace, resources=resources, editable=self.editable,
            ),
            'Inventory',
        )
        self.scripts_panel = ScriptHooksPanel(
            nb, gff, CREATURE_SCRIPT_HOOKS, entry=entry, workspace=workspace,
            resources=resources, on_open_resource=on_open_resource, editable=self.editable,
        )
        nb.AddPage(self.scripts_panel, 'Scripts')
        nb.AddPage(
            VarTablePanel(nb, gff, entry=entry, workspace=workspace, editable=self.editable),
            'Variables',
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(nb, 1, wx.EXPAND)
        if self.editable:
            apply_btn = wx.Button(self, -1, 'Apply Creature Changes')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_changes())
            outer.Add(apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 6)
        self.SetSizer(outer)

    def _val(self, name, default=0):
        return self._root.entries[name][0] if name in self._root.entries else default

    def _build_basic_tab(self, nb):
        panel = wx.ScrolledWindow(nb)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.first_ctrl = LocStringCtrl(panel, self._root, 'FirstName', resolver=self.resolver, editable=self.editable)
        self.last_ctrl = LocStringCtrl(panel, self._root, 'LastName', resolver=self.resolver, editable=self.editable)
        self.tag_ctrl = wx.TextCtrl(panel, -1, str(self._val('Tag', '')))
        self.resref_ctrl = wx.TextCtrl(panel, -1, str(self._val('TemplateResRef', '')))
        self.conv_ctrl = wx.TextCtrl(panel, -1, str(self._val('Conversation', '')))
        self.portrait_ctrl = wx.TextCtrl(panel, -1, self._resolve_initial_portrait())
        self.portrait_ctrl.Enable(self.editable)
        self.portrait_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._refresh_portrait_preview())
        portrait_row = wx.BoxSizer(wx.HORIZONTAL)
        portrait_row.Add(self.portrait_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        self.portrait_browse_btn = wx.Button(panel, -1, 'Browse...', style=wx.BU_EXACTFIT)
        self.portrait_browse_btn.Enable(self.editable)
        self.portrait_browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_portrait)
        portrait_row.Add(self.portrait_browse_btn, 0)
        self.race_ctrl = _make_id_combo(
            panel, int(self._val('Race', 6) or 0),
            self.twoda.options('racialtypes'), self.editable,
        )
        self.app_ctrl = _make_id_combo(
            panel, int(self._val('Appearance_Type', 6) or 0),
            self.twoda.options('appearance', name_col='STRING_REF', label_col='LABEL'),
            self.editable,
        )
        self.app_ctrl.Bind(wx.EVT_COMBOBOX, lambda _e: self._refresh_model_preview())
        self.app_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._refresh_model_preview())
        self.soundset_ctrl = _make_id_combo(
            panel, int(self._val('SoundSetFile', 0) or 0),
            self.twoda.options('soundset', name_col='STRREF', label_col='LABEL'),
            self.editable,
        )
        self.soundset_play_btn = wx.Button(panel, -1, 'Play', style=wx.BU_EXACTFIT)
        self.soundset_play_btn.Enable(self.resources is not None)
        self.soundset_play_btn.Bind(wx.EVT_BUTTON, self._on_play_soundset)
        soundset_row = wx.BoxSizer(wx.HORIZONTAL)
        soundset_row.Add(self.soundset_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        soundset_row.Add(self.soundset_play_btn, 0)
        fac_options = []
        for choice in collect_faction_choices(self.resources, workspace=self.workspace):
            if ':' in choice:
                raw_id = choice.split(':', 1)[0].strip()
                try:
                    fac_options.append((int(raw_id), choice))
                except ValueError:
                    continue
        self.faction_ctrl = _make_id_combo(
            panel, max(0, int(self._val('FactionID', 2) or 0)), fac_options, self.editable,
        )
        self.good_evil_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('GoodEvil', 50) or 50))))
        self.law_chaos_ctrl = wx.SpinCtrl(panel, -1, min=0, max=100, initial=max(0, min(100, int(self._val('LawfulChaotic', 50) or 50))))

        for label, ctrl in (
            ('First Name:', self.first_ctrl),
            ('Last Name:', self.last_ctrl),
            ('Tag:', self.tag_ctrl),
            ('TemplateResRef:', self.resref_ctrl),
            ('Conversation:', self.conv_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Portrait:'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(portrait_row, 1, wx.EXPAND)

        for label, ctrl in (
            ('Race:', self.race_ctrl),
            ('Appearance:', self.app_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'SoundSet:'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(soundset_row, 1, wx.EXPAND)

        for label, ctrl in (
            ('Faction ID:', self.faction_ctrl),
            ('Good/Evil (0-100):', self.good_evil_ctrl),
            ('Law/Chaos (0-100):', self.law_chaos_ctrl),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Subrace:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.subrace_ctrl = wx.TextCtrl(panel, -1, str(self._val('Subrace', '') or ''))
        self.subrace_ctrl.Enable(self.editable)
        grid.Add(self.subrace_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Deity:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.deity_ctrl = wx.TextCtrl(panel, -1, str(self._val('Deity', '') or ''))
        self.deity_ctrl.Enable(self.editable)
        grid.Add(self.deity_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Perception Range:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.perception_ctrl = wx.ComboBox(
            panel, -1, value=str(int(self._val('PerceptionRange', 11) or 11)),
            choices=self.twoda.choices('ranges', ('Label', 'Name')) if self.twoda else [],
        )
        self.perception_ctrl.Enable(self.editable)
        grid.Add(self.perception_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Walk Rate:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.walkrate_ctrl = wx.ComboBox(
            panel, -1, value=str(int(self._val('WalkRate', 0) or 0)),
            choices=self.twoda.choices('creaturespeed', ('Name', 'Label')) if self.twoda else [],
        )
        self.walkrate_ctrl.Enable(self.editable)
        grid.Add(self.walkrate_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Starting Package:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.package_ctrl = wx.ComboBox(
            panel, -1, value=str(int(self._val('StartingPackage', 0) or 0)),
            choices=self.twoda.choices('packages', ('Label', 'Name')) if self.twoda else [],
        )
        self.package_ctrl.Enable(self.editable)
        grid.Add(self.package_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'BodyBag / Decay (ms):'), 0, wx.ALIGN_CENTER_VERTICAL)
        bag_row = wx.BoxSizer(wx.HORIZONTAL)
        self.bodybag_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=255,
            initial=max(0, min(255, int(self._val('BodyBag', 0) or 0))), size=(65, -1),
        )
        self.decay_ctrl = wx.SpinCtrl(
            panel, -1, min=0, max=3600000,
            initial=max(0, min(3600000, int(self._val('DecayTime', 5000) or 5000))), size=(95, -1),
        )
        self.bodybag_ctrl.Enable(self.editable)
        self.decay_ctrl.Enable(self.editable)
        bag_row.Add(self.bodybag_ctrl, 0, wx.RIGHT, 6)
        bag_row.Add(self.decay_ctrl, 0)
        grid.Add(bag_row, 0)

        flags = wx.WrapSizer(wx.HORIZONTAL)
        self.plot_cb = wx.CheckBox(panel, -1, 'Plot')
        self.plot_cb.SetValue(bool(int(self._val('Plot', 0) or 0)))
        self.immortal_cb = wx.CheckBox(panel, -1, 'Immortal')
        self.immortal_cb.SetValue(bool(int(self._val('IsImmortal', 0) or 0)))
        self.disarm_cb = wx.CheckBox(panel, -1, 'Disarmable')
        self.disarm_cb.SetValue(bool(int(self._val('Disarmable', 1) or 0)))
        self.lootable_cb = wx.CheckBox(panel, -1, 'Lootable')
        self.lootable_cb.SetValue(bool(int(self._val('Lootable', 0) or 0)))
        self.noperm_cb = wx.CheckBox(panel, -1, 'No Perm Death')
        self.noperm_cb.SetValue(bool(int(self._val('NoPermDeath', 0) or 0)))
        self.interrupt_cb = wx.CheckBox(panel, -1, 'Interruptable')
        self.interrupt_cb.SetValue(bool(int(self._val('Interruptable', 1) or 0)))
        for cb in (self.plot_cb, self.immortal_cb, self.disarm_cb,
                   self.lootable_cb, self.noperm_cb, self.interrupt_cb):
            cb.Enable(self.editable)
            flags.Add(cb, 0, wx.RIGHT | wx.BOTTOM, 10)

        plt_initial = {fn: int(self._val(fn, 0) or 0) for fn, _, _ in CREATURE_PLT_FIELDS}
        self.plt_picker = PLTColorPickerPanel(
            panel, CREATURE_PLT_FIELDS, initial_values=plt_initial,
            resources=self.resources, editable=self.editable,
            on_change=lambda *_args: self._refresh_model_preview(),
        )
        armor_plt_initial = self._read_equipped_armor_colors()
        self.armor_plt_picker = PLTColorPickerPanel(
            panel, ITEM_PLT_FIELDS, initial_values=armor_plt_initial,
            resources=self.resources, editable=self.editable,
            on_change=lambda *_args: self._refresh_model_preview(),
        )
        self.create_clothing_btn = wx.Button(panel, -1, 'Create Clothing (.uti)')
        self.create_clothing_btn.SetToolTip(
            'Create or replace a Chest clothing/armor .uti from current Body Parts & Armor Colors and equip it',
        )
        self.create_clothing_btn.Enable(
            self.editable and self.resources is not None and getattr(self.resources, 'erf', None) is not None,
        )
        self.create_clothing_btn.Bind(wx.EVT_BUTTON, self._on_create_clothing)

        plt_row = wx.BoxSizer(wx.HORIZONTAL)
        cre_plt_col = wx.BoxSizer(wx.VERTICAL)
        cre_plt_col.Add(wx.StaticText(panel, -1, 'Creature PLT Colors:'), 0, wx.BOTTOM, 4)
        cre_plt_col.Add(self.plt_picker, 0)
        arm_plt_col = wx.BoxSizer(wx.VERTICAL)
        arm_plt_col.Add(wx.StaticText(panel, -1, 'Armor / Clothing Colors:'), 0, wx.BOTTOM, 4)
        arm_plt_col.Add(self.armor_plt_picker, 0)
        arm_plt_col.Add(self.create_clothing_btn, 0, wx.TOP, 6)
        plt_row.Add(cre_plt_col, 0, wx.RIGHT, 16)
        plt_row.Add(arm_plt_col, 0)

        left_col = wx.BoxSizer(wx.VERTICAL)
        left_col.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        left_col.Add(flags, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        left_col.Add(plt_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        right_col = wx.BoxSizer(wx.VERTICAL)
        self.portrait_preview = BitmapPreviewBox(panel, size=(120, 180), placeholder='No portrait')
        preview_kwargs = {}
        if self._preloaded_models is not None:
            preview_kwargs['models'] = self._preloaded_models
        if self._preloaded_textures is not None:
            preview_kwargs['textures'] = self._preloaded_textures
        self.model_preview = create_model_preview(
            panel, resources=self.resources, size=(200, 200), **preview_kwargs,
        )
        right_col.Add(self.portrait_preview, 0, wx.ALIGN_CENTER | wx.BOTTOM, 8)
        right_col.Add(self.model_preview, 1, wx.EXPAND)

        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(left_col, 1, wx.EXPAND)
        body.Add(right_col, 0, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(body)
        nb.AddPage(panel, 'Basic')

        if self._initial_payload is not None:
            self.portrait_preview.set_image(
                self._initial_payload.portrait_image, fallback_text='No portrait',
            )
            self._apply_preloaded_model_preview(self.model_preview)
        else:
            self._refresh_portrait_preview()
            self._refresh_model_preview()

    def _apply_preloaded_model_preview(self, preview):
        payload = self._initial_payload
        if payload is None or preview is None:
            return
        if payload.defaulted_base_parts and hasattr(self, 'body_part_ctrls'):
            for f in (
                'Appearance_Head', 'BodyPart_Torso', 'BodyPart_Pelvis', 'BodyPart_Neck',
                'BodyPart_RBicep', 'BodyPart_LBicep', 'BodyPart_RFArm', 'BodyPart_LFArm',
                'BodyPart_RHand', 'BodyPart_LHand', 'BodyPart_RThigh', 'BodyPart_LThigh',
                'BodyPart_RShin', 'BodyPart_LShin', 'BodyPart_RFoot', 'BodyPart_LFoot',
            ):
                if f in self.body_part_ctrls:
                    self.body_part_ctrls[f].SetValue(1)
        if payload.preview_instances and hasattr(preview, 'set_model_instances'):
            preview.set_model_instances(payload.preview_instances)
        elif payload.preview_mdl_resref:
            preview.set_model(payload.preview_mdl_resref)
        else:
            preview.set_model(None)

    def _resolve_initial_portrait(self):
        p = str(self._val('Portrait', '') or '').strip()
        if p:
            return p
        pid = self._val('PortraitId', None)
        if pid is not None and self.twoda is not None:
            base = self.twoda.cell('portraits', int(pid), 'BaseResRef')
            if base:
                return base
        return ''

    def _refresh_portrait_preview(self):
        resref = self.portrait_ctrl.GetValue().strip()
        img = load_portrait_image(self.resources, resref) if (self.resources and resref) else None
        self.portrait_preview.set_image(img, fallback_text='No portrait')

    def _refresh_model_preview(self):
        app_id = _parse_id_combo(self.app_ctrl, 6)
        if self.resources is not None and hasattr(self.model_preview, 'set_model_instances'):
            try:
                from .area_scene_model import SceneModelInstance
                from .object_models import ObjectModelResolver

                preview_struct = GFFStruct(self._root.type if self._root is not None else 0)
                if self._root is not None:
                    preview_struct.entries = dict(self._root.entries)
                preview_struct.entries['Appearance_Type'] = (int(app_id), 'WORD')
                if hasattr(self, 'plt_picker') and self.plt_picker is not None:
                    for fname, val in self.plt_picker.get_values().items():
                        preview_struct.entries[fname] = (int(val), 'BYTE')
                if hasattr(self, 'body_part_ctrls'):
                    for fname, ctrl in self.body_part_ctrls.items():
                        ftype = 'DWORD' if fname in ('Wings_New', 'Tail_New') else 'BYTE'
                        preview_struct.entries[fname] = (int(ctrl.GetValue()), ftype)
                # For part-based appearances (MODELTYPE=P, e.g. 0..6), index 0 means
                # "no mesh"; if all core parts are 0, default to 1 so the model renders.
                _base_parts = (
                    'Appearance_Head', 'BodyPart_Torso', 'BodyPart_Pelvis', 'BodyPart_Neck',
                    'BodyPart_RBicep', 'BodyPart_LBicep', 'BodyPart_RFArm', 'BodyPart_LFArm',
                    'BodyPart_RHand', 'BodyPart_LHand', 'BodyPart_RThigh', 'BodyPart_LThigh',
                    'BodyPart_RShin', 'BodyPart_LShin', 'BodyPart_RFoot', 'BodyPart_LFoot',
                )
                if not any(int(preview_struct.entries.get(f, (0,))[0] or 0) > 0 for f in _base_parts):
                    for f in _base_parts:
                        preview_struct.entries[f] = (1, 'BYTE')
                        if hasattr(self, 'body_part_ctrls') and f in self.body_part_ctrls:
                            self.body_part_ctrls[f].SetValue(1)
                resolver = ObjectModelResolver(self.resources)
                creature_model = resolver.resolve_creature(struct=preview_struct)
                if creature_model is not None and creature_model.parts:
                    from .object_models import ARMOR_COLOR_INDEX_MAP
                    palette_list = list(creature_model.palette)
                    if hasattr(self, 'armor_plt_picker') and self.armor_plt_picker is not None:
                        for color_field, val in self.armor_plt_picker.get_values().items():
                            pal_idx = ARMOR_COLOR_INDEX_MAP.get(color_field)
                            if pal_idx is not None and pal_idx < len(palette_list):
                                palette_list[pal_idx] = max(0, min(255, int(val)))
                    palette_tuple = tuple(palette_list)
                    instances = [
                        SceneModelInstance(
                            resref=part.resref,
                            x=0.0, y=0.0, z=0.0, bearing=0.0,
                            base_resref=creature_model.base_resref,
                            attach_node=part.node,
                            palette=palette_tuple,
                        )
                        for part in creature_model.parts
                    ]
                    for preview in self._model_previews():
                        if hasattr(preview, 'set_model_instances'):
                            preview.set_model_instances(instances)
                    return
            except Exception:
                import logging
                logging.getLogger('neveredit.modernui').warning(
                    'failed to resolve creature 3D preview', exc_info=True,
                )
        mdl = resolve_creature_model_resref(self.twoda, app_id)
        for preview in self._model_previews():
            preview.set_model(mdl or None)

    def _model_previews(self):
        out = []
        if hasattr(self, 'model_preview') and self.model_preview is not None:
            out.append(self.model_preview)
        if hasattr(self, 'body_parts_preview') and self.body_parts_preview is not None:
            out.append(self.body_parts_preview)
        return out

    def _read_equipped_armor_colors(self):
        """Read initial armor PLT colors from the equipped Chest .uti, if any."""
        defaults = {fn: 0 for fn, _, _ in ITEM_PLT_FIELDS}
        if self.resources is None:
            return defaults
        chest_res = str(self._equip.get(2, '') or '').strip().lower()
        if not chest_res:
            return defaults
        try:
            uti = self.resources.get_parsed_resource(chest_res, 'UTI')
            if uti is not None and hasattr(uti, 'getRoot'):
                root = uti.getRoot()
                for fn in defaults:
                    if fn in root.entries:
                        defaults[fn] = max(0, min(255, int(root.entries[fn][0] or 0)))
        except Exception:
            pass
        return defaults

    def _clothing_resref(self):
        import re
        raw = ''
        if hasattr(self, 'resref_ctrl') and self.resref_ctrl is not None:
            raw = self.resref_ctrl.GetValue().strip()
        if not raw and hasattr(self, 'first_ctrl') and self.first_ctrl is not None:
            raw = self.first_ctrl.GetValue().strip() if hasattr(self.first_ctrl, 'GetValue') else get_loc_text(self._root, 'FirstName')
        if not raw and self.entry is not None:
            raw = getattr(self.entry, 'resref', '') or ''
        base = re.sub(r'[^a-z0-9_]+', '_', str(raw or 'char').strip().lower()).strip('_')
        if not base:
            base = 'char'
        if len(base) + len('_body_part') <= 16:
            return base + '_body_part'
        return (base[:11].rstrip('_') or 'char') + '_body'

    def create_clothing_item(self):
        """Create or replace a Chest clothing .uti from current Body Parts & Armor Colors and equip it."""
        if self.resources is None or getattr(self.resources, 'erf', None) is None:
            return None
        import io
        from neveredit.file.GFFFile import GFFFile
        from .object_models import ARMOR_PART_MAP

        uti_resref = self._clothing_resref()
        char_name = (
            (self.first_ctrl.GetValue().strip() if hasattr(self.first_ctrl, 'GetValue') else get_loc_text(self._root, 'FirstName'))
            if hasattr(self, 'first_ctrl') else uti_resref
        ) or uti_resref

        gff = GFFFile()
        gff.type = 'UTI '
        gff.version = 'V3.2'
        root = GFFStruct(0xFFFFFFFF)
        gff.rootStructure = root
        root.add('TemplateResRef', uti_resref, 'ResRef')
        root.add('Tag', uti_resref.upper(), 'CExoString')
        root.add('LocalizedName', (-1, [(0, '{} Clothing'.format(char_name))]), 'CExoLocString')
        root.add('BaseItem', 16, 'INT')  # Armor / Clothing
        root.add('Identified', 1, 'BYTE')
        root.add('StackSize', 1, 'WORD')
        root.add('Cost', 1, 'DWORD')
        root.add('AddCost', 0, 'DWORD')
        root.add('ModelPart1', 1, 'BYTE')
        root.add('Comment', 'Generated from creature body parts', 'CExoString')

        if hasattr(self, 'armor_plt_picker') and self.armor_plt_picker is not None:
            for field_name, val in self.armor_plt_picker.get_values().items():
                root.add(field_name, max(0, min(255, int(val))), 'BYTE')

        for body_field, armor_field in ARMOR_PART_MAP.items():
            if hasattr(self, 'body_part_ctrls') and body_field in self.body_part_ctrls:
                val = int(self.body_part_ctrls[body_field].GetValue())
            else:
                val = int(self._val(body_field, 1) or 1)
            root.add(armor_field, max(0, min(255, val)), 'BYTE')

        buf = io.BytesIO()
        gff.toFile(buf)
        created = self.resources.add_module_resource(uti_resref, 'UTI', buf.getvalue(), source=self)

        # Equip in Chest slot (slot_id = 2), replacing any previously equipped Chest armor
        self._equip[2] = uti_resref
        if hasattr(self, 'equip_ctrls') and 2 in self.equip_ctrls:
            ctrl = self.equip_ctrls[2]
            if ctrl.FindString(uti_resref) == wx.NOT_FOUND:
                ctrl.Append(uti_resref)
            ctrl.SetValue(uti_resref)
        if self.editable:
            self.apply_changes()
        self._refresh_model_preview()
        return created

    def _on_create_clothing(self, _event=None):
        try:
            entry = self.create_clothing_item()
        except Exception as exc:
            wx.MessageBox(str(exc), 'Create Clothing Error', wx.OK | wx.ICON_ERROR, self)
            return
        if entry is not None:
            wx.MessageBox(
                'Created and equipped "{}" in Chest slot.'.format(entry.name),
                'Clothing Created',
                wx.OK | wx.ICON_INFORMATION,
                self,
            )

    def _on_browse_portrait(self, _event):
        if not self.editable:
            return
        dlg = PortraitGalleryDialog(self, resources=self.resources, current_resref=self.portrait_ctrl.GetValue())
        try:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_resref:
                self.portrait_ctrl.SetValue(dlg.selected_resref)
                self._refresh_portrait_preview()
        finally:
            dlg.Destroy()

    def _on_play_soundset(self, _event=None):
        if self.resources is None:
            return False
        ss_id = _parse_id_combo(self.soundset_ctrl, 0)
        ssf_resref = self.twoda.cell('soundset', ss_id, 'RESREF').lower()
        if not ssf_resref:
            return False
        entry = self.resources.find_entry(ssf_resref, 'SSF')
        if entry is None:
            return False
        rows = parse_ssf_bytes(self.resources.read_bytes(entry))
        preferred_slots = (34, 33, 1, 0)  # Hello, Selected, Battlecry 1, Attack
        by_slot = {slot: res for slot, res, _sr in rows if res}
        sound = next((by_slot[s] for s in preferred_slots if s in by_slot), '')
        if not sound and by_slot:
            sound = next(iter(by_slot.values()))
        if not sound:
            return False
        ok, _msg = play_resource_audio(self.resources, sound)
        return ok

    def _build_stats_tab(self, nb):
        panel = wx.Panel(nb)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
        self.stat_ctrls = {}
        for field, label, lo, hi, default in (
            ('Str', 'Strength:', 1, 255, 10),
            ('Dex', 'Dexterity:', 1, 255, 10),
            ('Con', 'Constitution:', 1, 255, 10),
            ('Int', 'Intelligence:', 1, 255, 10),
            ('Wis', 'Wisdom:', 1, 255, 10),
            ('Cha', 'Charisma:', 1, 255, 10),
            ('NaturalAC', 'Natural AC:', 0, 255, 0),
            ('HitPoints', 'Hit Points:', 1, 32767, 8),
        ):
            grid.Add(wx.StaticText(panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(lo, min(hi, int(self._val(field, default) or default)))
            ctrl = wx.SpinCtrl(panel, -1, min=lo, max=hi, initial=val)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 0)
            self.stat_ctrls[field] = ctrl
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.derived_stats_label = wx.StaticText(panel, -1, '')
        self.derived_stats_label.SetFont(self.derived_stats_label.GetFont().Bold())
        sizer.Add(self.derived_stats_label, 0, wx.LEFT | wx.TOP | wx.RIGHT, 10)
        sizer.Add(grid, 0, wx.ALL, 10)
        panel.SetSizer(sizer)
        self._refresh_derived_stats()
        nb.AddPage(panel, 'Stats')

    def _refresh_derived_stats(self):
        if not hasattr(self, 'derived_stats_label'):
            return
        st = compute_creature_derived_stats(self.gff, twoda=self.twoda)
        self.derived_stats_label.SetLabel(
            '3e Derived:  AC {}  |  BAB +{}  |  Fort {:+d}  |  Ref {:+d}  |  Will {:+d}'.format(
                st['ac'], st['bab'], st['fort'], st['ref'], st['will'],
            )
        )

    # ------------------------------------------------------------------
    # Classes, Feats, Skills, Equipment
    # ------------------------------------------------------------------
    def _read_classes(self):
        out = []
        for s in (self._root.entries.get('ClassList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append((
                    int(s.entries.get('Class', (0,))[0] or 0),
                    int(s.entries.get('ClassLevel', (1,))[0] or 1),
                ))
        return out

    def _read_class_spells(self):
        """Read ``KnownList0..9`` and ``MemorizedList0..9`` for each ClassList entry."""
        out = []
        for s in (self._root.entries.get('ClassList', ([],))[0] or []):
            if not isinstance(s, GFFStruct):
                continue
            known = {}
            mem = {}
            for lvl in range(10):
                k_items = s.entries.get('KnownList{}'.format(lvl), ([],))[0] or []
                if k_items:
                    known[lvl] = [
                        (int(it.entries.get('Spell', (0,))[0] or 0),
                         int(it.entries.get('SpellFlags', (1,))[0] or 1),
                         int(it.entries.get('SpellMetaMagic', (0,))[0] or 0))
                        for it in k_items if isinstance(it, GFFStruct)
                    ]
                m_items = s.entries.get('MemorizedList{}'.format(lvl), ([],))[0] or []
                if m_items:
                    mem[lvl] = [
                        (int(it.entries.get('Spell', (0,))[0] or 0),
                         int(it.entries.get('SpellFlags', (1,))[0] or 1),
                         int(it.entries.get('SpellMetaMagic', (0,))[0] or 0))
                        for it in m_items if isinstance(it, GFFStruct)
                    ]
            out.append({'known': known, 'memorized': mem})
        return out

    def _read_spec_abilities(self):
        out = []
        for s in (self._root.entries.get('SpecAbilityList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append((
                    int(s.entries.get('Spell', (0,))[0] or 0),
                    int(s.entries.get('SpellCasterLevel', (1,))[0] or 1),
                    int(s.entries.get('SpellFlags', (1,))[0] or 1),
                ))
        return out

    def _build_spells_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)

        filter_row = wx.BoxSizer(wx.HORIZONTAL)
        class_choices = [
            '{}: {}'.format(i, self.twoda.label_for('classes', cid))
            for i, (cid, _lvl) in enumerate(self._classes)
        ] or ['0: (No class)']
        self.spell_class_choice = wx.Choice(panel, -1, choices=class_choices)
        self.spell_class_choice.SetSelection(0)
        self.spell_level_choice = wx.Choice(panel, -1, choices=['Level {}'.format(i) for i in range(10)])
        self.spell_level_choice.SetSelection(0)
        self.spell_kind_choice = wx.Choice(panel, -1, choices=['Memorized', 'Known'])
        self.spell_kind_choice.SetSelection(0)
        for ctrl in (self.spell_class_choice, self.spell_level_choice, self.spell_kind_choice):
            ctrl.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_spells())
        filter_row.Add(wx.StaticText(panel, -1, 'Class:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        filter_row.Add(self.spell_class_choice, 1, wx.RIGHT, 8)
        filter_row.Add(wx.StaticText(panel, -1, 'Circle:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        filter_row.Add(self.spell_level_choice, 0, wx.RIGHT, 8)
        filter_row.Add(self.spell_kind_choice, 0)
        sizer.Add(filter_row, 0, wx.EXPAND | wx.ALL, 6)

        self.spell_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.spell_list.InsertColumn(0, 'Spell', width=260)
        self.spell_list.InsertColumn(1, 'MetaMagic', width=90)
        self.spell_list.InsertColumn(2, 'Flags', width=70)
        sizer.Add(self.spell_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)

        if self.editable:
            spell_opts = self.twoda.options('spells', name_col='Name', label_col='Label')
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.spell_add_ctrl = wx.ComboBox(panel, -1, value='0', choices=[d for _, d in spell_opts[:500]])
            add_btn = wx.Button(panel, -1, 'Add Spell', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_spell)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_spell)
            row.Add(self.spell_add_ctrl, 1, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(sizer)
        self._refresh_spells()
        nb.AddPage(panel, 'Spells')

    def _current_spell_bucket(self):
        cidx = max(0, self.spell_class_choice.GetSelection())
        while len(self._class_spells) <= cidx:
            self._class_spells.append({'known': {}, 'memorized': {}})
        kind = 'memorized' if self.spell_kind_choice.GetSelection() == 0 else 'known'
        lvl = max(0, min(9, self.spell_level_choice.GetSelection()))
        return self._class_spells[cidx][kind].setdefault(lvl, [])

    def _refresh_spells(self):
        self.spell_list.DeleteAllItems()
        bucket = self._current_spell_bucket()
        for sid, flags, meta in bucket:
            label = self.twoda.label_for('spells', sid, name_col='Name', label_col='Label')
            r = self.spell_list.InsertItem(self.spell_list.GetItemCount(), label)
            self.spell_list.SetItem(r, 1, str(meta))
            self.spell_list.SetItem(r, 2, str(flags))

    def add_spell(self, spell_id, class_index=0, level=0, kind='memorized', flags=1, metamagic=0):
        while len(self._class_spells) <= class_index:
            self._class_spells.append({'known': {}, 'memorized': {}})
        self._class_spells[class_index][kind].setdefault(int(level), []).append(
            (int(spell_id), int(flags), int(metamagic))
        )
        self._refresh_spells()

    def _on_add_spell(self, _event):
        sid = max(0, _parse_id_combo(self.spell_add_ctrl, 0))
        bucket = self._current_spell_bucket()
        bucket.append((sid, 1, 0))
        self._refresh_spells()

    def _on_del_spell(self, _event):
        idx = self.spell_list.GetFirstSelected()
        bucket = self._current_spell_bucket()
        if 0 <= idx < len(bucket):
            bucket.pop(idx)
            self._refresh_spells()

    def _build_special_abilities_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.spec_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.spec_list.InsertColumn(0, 'Special Ability (Spell)', width=260)
        self.spec_list.InsertColumn(1, 'Caster Level', width=95)
        self.spec_list.InsertColumn(2, 'Flags', width=70)
        sizer.Add(self.spec_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            spell_opts = self.twoda.options('spells', name_col='Name', label_col='Label')
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.spec_add_ctrl = wx.ComboBox(panel, -1, value='0', choices=[d for _, d in spell_opts[:500]])
            self.spec_lvl_ctrl = wx.SpinCtrl(panel, -1, min=1, max=40, initial=1, size=(60, -1))
            add_btn = wx.Button(panel, -1, 'Add Ability', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_spec)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_spec)
            row.Add(self.spec_add_ctrl, 1, wx.RIGHT, 4)
            row.Add(wx.StaticText(panel, -1, 'CL:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            row.Add(self.spec_lvl_ctrl, 0, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_spec_abilities()
        nb.AddPage(panel, 'Special Abilities')

    def _refresh_spec_abilities(self):
        self.spec_list.DeleteAllItems()
        for sid, clvl, flags in self._spec_abilities:
            label = self.twoda.label_for('spells', sid, name_col='Name', label_col='Label')
            r = self.spec_list.InsertItem(self.spec_list.GetItemCount(), label)
            self.spec_list.SetItem(r, 1, str(clvl))
            self.spec_list.SetItem(r, 2, str(flags))

    def add_special_ability(self, spell_id, caster_level=1, flags=1):
        self._spec_abilities.append((int(spell_id), int(caster_level), int(flags)))
        self._refresh_spec_abilities()

    def _on_add_spec(self, _event):
        sid = max(0, _parse_id_combo(self.spec_add_ctrl, 0))
        self.add_special_ability(sid, int(self.spec_lvl_ctrl.GetValue()), 1)

    def _on_del_spec(self, _event):
        idx = self.spec_list.GetFirstSelected()
        if 0 <= idx < len(self._spec_abilities):
            self._spec_abilities.pop(idx)
            self._refresh_spec_abilities()

    def _build_classes_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.class_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.class_list.InsertColumn(0, 'Class', width=240)
        self.class_list.InsertColumn(1, 'Level', width=70)
        sizer.Add(self.class_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.class_combo = _make_id_combo(panel, 0, self.twoda.options('classes'), True)
            self.class_lvl = wx.SpinCtrl(panel, -1, min=1, max=40, initial=1, size=(70, -1))
            add_btn = wx.Button(panel, -1, 'Add Class', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            auto_lvl_btn = wx.Button(panel, -1, 'Auto-Level...', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_class)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_class)
            auto_lvl_btn.Bind(wx.EVT_BUTTON, self._on_auto_level)
            row.Add(self.class_combo, 1, wx.RIGHT, 6)
            row.Add(self.class_lvl, 0, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0, wx.RIGHT, 4)
            row.Add(auto_lvl_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_classes()
        nb.AddPage(panel, 'Classes')

    def _refresh_classes(self):
        self.class_list.DeleteAllItems()
        for cid, lvl in self._classes:
            r = self.class_list.InsertItem(
                self.class_list.GetItemCount(), self.twoda.label_for('classes', cid),
            )
            self.class_list.SetItem(r, 1, str(lvl))

    def add_class(self, class_id, level=1):
        self._classes.append((int(class_id), max(1, int(level))))
        self._refresh_classes()

    def _on_add_class(self, _event):
        self.add_class(_parse_id_combo(self.class_combo, 0), self.class_lvl.GetValue())

    def _on_del_class(self, _event):
        idx = self.class_list.GetFirstSelected()
        if 0 <= idx < len(self._classes):
            self._classes.pop(idx)
            self._refresh_classes()

    def auto_level_to(self, target_level):
        """Auto-level the creature to *target_level* using ``auto_level_creature_gff``."""
        from .aurora_wizards import auto_level_creature_gff
        res = auto_level_creature_gff(self.gff, int(target_level))
        self._classes = self._read_classes()
        self._refresh_classes()
        if hasattr(self, 'stat_ctrls') and 'HitPoints' in self.stat_ctrls:
            hp = int(self._val('HitPoints', 8) or 8)
            self.stat_ctrls['HitPoints'].SetValue(max(1, hp))
        return res

    def _on_auto_level(self, _event):
        cur = sum(lvl for _, lvl in self._classes) or 1
        dlg = wx.NumberEntryDialog(
            self,
            'Target total character level (updates classes, HP, saves, CR):',
            'Target Level:',
            'Creature Auto-Leveler',
            min(40, cur + 1), 1, 40,
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.auto_level_to(dlg.GetValue())
        dlg.Destroy()

    def _build_body_parts_tab(self, nb):
        from .object_models import CREATURE_PART_FIELDS
        panel = wx.ScrolledWindow(nb)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=10)
        self.body_part_ctrls = {}
        extra_parts = (
            ('Appearance_Head', 'Head'),
            ('Wings_New', 'Wings'),
            ('Tail_New', 'Tail'),
        )
        all_parts = list(extra_parts) + [
            (fn, fn.replace('BodyPart_', '')) for fn, _ in CREATURE_PART_FIELDS
        ]
        for field_name, label in all_parts:
            grid.Add(wx.StaticText(panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(0, min(255, int(self._val(field_name, 0) or 0)))
            ctrl = wx.SpinCtrl(panel, -1, min=0, max=255, initial=val, size=(72, -1))
            ctrl.Enable(self.editable)
            ctrl.Bind(wx.EVT_SPINCTRL, self._on_body_part_changed)
            grid.Add(ctrl, 0)
            self.body_part_ctrls[field_name] = ctrl
        preview_kwargs = {}
        if self._preloaded_models is not None:
            preview_kwargs['models'] = self._preloaded_models
        if self._preloaded_textures is not None:
            preview_kwargs['textures'] = self._preloaded_textures
        self.body_parts_preview = create_model_preview(
            panel, resources=self.resources, size=(240, 240), **preview_kwargs,
        )
        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        body.Add(self.body_parts_preview, 0, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(body)
        nb.AddPage(panel, 'Body Parts')
        if self._initial_payload is not None:
            self._apply_preloaded_model_preview(self.body_parts_preview)
            self._initial_payload = None
        else:
            self._refresh_model_preview()

    def _on_body_part_changed(self, _event=None):
        if hasattr(self, 'model_preview') and self._root is not None:
            for field_name, ctrl in self.body_part_ctrls.items():
                val = int(ctrl.GetValue())
                ftype = 'DWORD' if field_name in ('Wings_New', 'Tail_New') else 'BYTE'
                if field_name in self._root.entries:
                    self._root.entries[field_name] = (val, self._root.entries[field_name][1])
                elif val > 0:
                    self._root.add(field_name, val, ftype)
            self._refresh_model_preview()

    def _read_feats(self):
        out = []
        for s in (self._root.entries.get('FeatList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append(int(s.entries.get('Feat', (0,))[0] or 0))
        return out

    def _build_feats_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.feat_list = wx.ListBox(panel, -1)
        sizer.Add(self.feat_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.feat_combo = _make_id_combo(panel, 0, self.twoda.options('feat', name_col='FEAT', label_col='LABEL'), True)
            add_btn = wx.Button(panel, -1, 'Add Feat', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(panel, -1, 'Remove', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_feat)
            del_btn.Bind(wx.EVT_BUTTON, self._on_del_feat)
            row.Add(self.feat_combo, 1, wx.RIGHT, 6)
            row.Add(add_btn, 0, wx.RIGHT, 4)
            row.Add(del_btn, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_feats()
        nb.AddPage(panel, 'Feats')

    def _refresh_feats(self):
        self.feat_list.Set([
            self.twoda.label_for('feat', fid, name_col='FEAT', label_col='LABEL')
            for fid in self._feats
        ])

    def add_feat(self, feat_id):
        fid = int(feat_id)
        if fid not in self._feats:
            self._feats.append(fid)
            self._refresh_feats()

    def _on_add_feat(self, _event):
        self.add_feat(_parse_id_combo(self.feat_combo, 0))

    def _on_del_feat(self, _event):
        sel = self.feat_list.GetSelection()
        if 0 <= sel < len(self._feats):
            self._feats.pop(sel)
            self._refresh_feats()

    def _read_skills(self):
        out = []
        for s in (self._root.entries.get('SkillList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out.append(int(s.entries.get('Rank', (0,))[0] or 0))
        return out

    def _build_skills_tab(self, nb):
        panel = wx.Panel(nb)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.skill_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.skill_list.InsertColumn(0, 'Skill', width=260)
        self.skill_list.InsertColumn(1, 'Rank', width=70)
        sizer.Add(self.skill_list, 1, wx.EXPAND | wx.ALL, 6)

        if self.editable:
            row = wx.BoxSizer(wx.HORIZONTAL)
            self.skill_rank = wx.SpinCtrl(panel, -1, min=0, max=255, initial=0, size=(80, -1))
            set_btn = wx.Button(panel, -1, 'Set Rank', style=wx.BU_EXACTFIT)
            set_btn.Bind(wx.EVT_BUTTON, self._on_set_skill)
            row.Add(wx.StaticText(panel, -1, 'Rank:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(self.skill_rank, 0, wx.RIGHT, 6)
            row.Add(set_btn, 0)
            sizer.Add(row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        panel.SetSizer(sizer)
        self._refresh_skills()
        nb.AddPage(panel, 'Skills')

    def _refresh_skills(self):
        self.skill_list.DeleteAllItems()
        for sid, rank in enumerate(self._skills):
            r = self.skill_list.InsertItem(
                self.skill_list.GetItemCount(), self.twoda.label_for('skills', sid),
            )
            self.skill_list.SetItem(r, 1, str(rank))

    def _on_set_skill(self, _event):
        idx = self.skill_list.GetFirstSelected()
        if 0 <= idx < len(self._skills):
            self._skills[idx] = int(self.skill_rank.GetValue())
            self._refresh_skills()

    def _read_equip(self):
        out = {}
        for s in (self._root.entries.get('Equip_ItemList', ([],))[0] or []):
            if isinstance(s, GFFStruct):
                out[int(s.getType())] = str(s.entries.get('EquippedRes', ('',))[0] or '')
        return out

    def _build_equipment_tab(self, nb):
        panel = wx.ScrolledWindow(nb)
        panel.SetScrollRate(0, 12)
        grid = wx.FlexGridSizer(cols=4, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)
        self.equip_ctrls = {}
        utis = sorted({
            e.resref for e in (self.resources.list_entries(extension='UTI') if self.resources else [])
        })[:300]
        for slot_id, label in EQUIPMENT_SLOTS:
            grid.Add(wx.StaticText(panel, -1, label + ':'), 0, wx.ALIGN_CENTER_VERTICAL)
            ctrl = wx.ComboBox(panel, -1, value=self._equip.get(slot_id, ''), choices=utis)
            ctrl.Enable(self.editable)
            grid.Add(ctrl, 1, wx.EXPAND)
            self.equip_ctrls[slot_id] = ctrl
            pick_btn = wx.Button(panel, -1, 'Palette...', style=wx.BU_EXACTFIT)
            pick_btn.Enable(self.editable)
            pick_btn.Bind(wx.EVT_BUTTON, lambda _e, s=slot_id: self._on_pick_equip_slot(s))
            grid.Add(pick_btn, 0)
            clr_btn = wx.Button(panel, -1, 'Clear', style=wx.BU_EXACTFIT)
            clr_btn.Enable(self.editable)
            clr_btn.Bind(wx.EVT_BUTTON, lambda _e, s=slot_id: self.equip_ctrls[s].SetValue(''))
            grid.Add(clr_btn, 0)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(panel, -1, 'Equipment Paper Doll (assign UTI blueprints to slots):'),
            0, wx.LEFT | wx.TOP, 8,
        )
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        nb.AddPage(panel, 'Equipment')

    def _on_pick_equip_slot(self, slot_id):
        if self.resources is None:
            return
        utis = sorted({e.resref for e in self.resources.list_entries(extension='UTI')})
        if not utis:
            return
        dlg = wx.SingleChoiceDialog(self, 'Choose item blueprint (UTI):', 'Equipment Palette', utis)
        if dlg.ShowModal() == wx.ID_OK:
            self.equip_ctrls[slot_id].SetValue(dlg.GetStringSelection())
        dlg.Destroy()

    def apply_changes(self):
        class_structs = []
        for idx, (cid, lvl) in enumerate(self._classes):
            s = GFFStruct(2)
            s.add('Class', int(cid), 'INT')
            s.add('ClassLevel', int(lvl), 'SHORT')
            if idx < len(self._class_spells):
                cs = self._class_spells[idx]
                for slvl, items in sorted(cs['known'].items()):
                    if items:
                        lst = []
                        for sid, flags, meta in items:
                            st = GFFStruct(3)
                            st.add('Spell', int(sid), 'WORD')
                            st.add('SpellFlags', int(flags), 'BYTE')
                            st.add('SpellMetaMagic', int(meta), 'BYTE')
                            lst.append(st)
                        s.add('KnownList{}'.format(slvl), lst, 'List')
                for slvl, items in sorted(cs['memorized'].items()):
                    if items:
                        lst = []
                        for sid, flags, meta in items:
                            st = GFFStruct(3)
                            st.add('Spell', int(sid), 'WORD')
                            st.add('SpellFlags', int(flags), 'BYTE')
                            st.add('SpellMetaMagic', int(meta), 'BYTE')
                            lst.append(st)
                        s.add('MemorizedList{}'.format(slvl), lst, 'List')
            class_structs.append(s)

        spec_structs = []
        for sid, clvl, flags in self._spec_abilities:
            s = GFFStruct(4)
            s.add('Spell', int(sid), 'WORD')
            s.add('SpellCasterLevel', max(1, min(255, int(clvl))), 'BYTE')
            s.add('SpellFlags', max(0, min(255, int(flags))), 'BYTE')
            spec_structs.append(s)

        feat_structs = []
        for fid in self._feats:
            s = GFFStruct(1)
            s.add('Feat', int(fid), 'WORD')
            feat_structs.append(s)

        skill_structs = []
        for rank in self._skills:
            s = GFFStruct(0)
            s.add('Rank', max(0, min(255, int(rank))), 'BYTE')
            skill_structs.append(s)

        equip_structs = []
        for slot_id, ctrl in self.equip_ctrls.items():
            res = ctrl.GetValue().strip().lower()
            if res:
                s = GFFStruct(slot_id)
                s.add('EquippedRes', res, 'ResRef')
                equip_structs.append(s)

        updates = [
            ('FirstName', 'CExoLocString', self.first_ctrl.get_loc_value()),
            ('LastName', 'CExoLocString', self.last_ctrl.get_loc_value()),
            ('Tag', 'CExoString', self.tag_ctrl.GetValue()),
            ('TemplateResRef', 'ResRef', self.resref_ctrl.GetValue().strip()),
            ('Conversation', 'ResRef', self.conv_ctrl.GetValue().strip()),
            ('Race', 'BYTE', max(0, min(255, _parse_id_combo(self.race_ctrl, 6)))),
            ('Appearance_Type', 'WORD', max(0, min(65535, _parse_id_combo(self.app_ctrl, 6)))),
            ('SoundSetFile', 'WORD', max(0, min(65535, _parse_id_combo(self.soundset_ctrl, 0)))),
            ('FactionID', 'WORD', max(0, min(65535, _parse_id_combo(self.faction_ctrl, 2)))),
            ('GoodEvil', 'BYTE', int(self.good_evil_ctrl.GetValue())),
            ('LawfulChaotic', 'BYTE', int(self.law_chaos_ctrl.GetValue())),
            ('Plot', 'BYTE', 1 if self.plot_cb.GetValue() else 0),
            ('IsImmortal', 'BYTE', 1 if self.immortal_cb.GetValue() else 0),
            ('Disarmable', 'BYTE', 1 if self.disarm_cb.GetValue() else 0),
            ('Lootable', 'BYTE', 1 if self.lootable_cb.GetValue() else 0),
            ('NoPermDeath', 'BYTE', 1 if self.noperm_cb.GetValue() else 0),
            ('Interruptable', 'BYTE', 1 if self.interrupt_cb.GetValue() else 0),
            ('Subrace', 'CExoString', self.subrace_ctrl.GetValue().strip()),
            ('Deity', 'CExoString', self.deity_ctrl.GetValue().strip()),
            ('PerceptionRange', 'BYTE', max(0, min(255, _parse_id_combo(self.perception_ctrl, 11)))),
            ('WalkRate', 'INT', _parse_id_combo(self.walkrate_ctrl, 0)),
            ('StartingPackage', 'BYTE', max(0, min(255, _parse_id_combo(self.package_ctrl, 0)))),
            ('BodyBag', 'BYTE', int(self.bodybag_ctrl.GetValue())),
            ('DecayTime', 'DWORD', int(self.decay_ctrl.GetValue())),
            ('ClassList', 'List', class_structs),
            ('FeatList', 'List', feat_structs),
            ('Equip_ItemList', 'List', equip_structs),
        ]
        if spec_structs or 'SpecAbilityList' in self._root.entries:
            updates.append(('SpecAbilityList', 'List', spec_structs))
        if self._skills:
            updates.append(('SkillList', 'List', skill_structs))
        portrait_val = self.portrait_ctrl.GetValue().strip()
        if 'Portrait' in self._root.entries or portrait_val:
            updates.append(('Portrait', 'ResRef', portrait_val))
        for field, val in self.plt_picker.get_values().items():
            if field in self._root.entries or val != 0:
                updates.append((field, 'BYTE', int(val)))
        for field_name, ctrl in getattr(self, 'body_part_ctrls', {}).items():
            val = int(ctrl.GetValue())
            if field_name in self._root.entries or val > 0:
                ftype = 'DWORD' if field_name in ('Wings_New', 'Tail_New') else 'BYTE'
                updates.append((field_name, ftype, val))
        for field, ctrl in self.stat_ctrls.items():
            gff_type = 'SHORT' if field == 'HitPoints' else 'BYTE'
            updates.append((field, gff_type, int(ctrl.GetValue())))
        return execute_gff_updates(
            self.gff, updates,
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Creature',
        )


_CLASS_SPELL_COLS = {
    1: 'Bard',
    2: 'Cleric',
    3: 'Druid',
    6: 'Paladin',
    7: 'Ranger',
    9: 'Wiz_Sorc',
    10: 'Wiz_Sorc',
}


def filter_spells_for_class(twoda, class_id, spell_level):
    """Return ``[(spell_id, label), ...]`` from ``spells.2da`` valid for *(class_id, spell_level)*."""
    if twoda is None:
        return []
    col = _CLASS_SPELL_COLS.get(int(class_id or 0))
    if not col:
        return []
    rows = twoda.get_table('spells') if hasattr(twoda, 'get_table') else None
    if not rows:
        return []
    want = str(int(spell_level))
    out = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        if str(row.get(col) or '').strip() == want:
            lbl = str(row.get('Label') or row.get('Name') or '').strip()
            if lbl and lbl != '****':
                out.append((idx, lbl))
    return out


def class_spell_slots(twoda, class_id, class_level):
    """Return ``{spell_level: slots}`` for ``(class_id, class_level)`` from ``cls_spgn_*.2da``."""
    if twoda is None or int(class_level or 0) < 1:
        return {}
    tbl = str(twoda.cell('classes', int(class_id or 0), 'SpellGainTable') or '').strip().lower()
    if not tbl or tbl == '****':
        return {}
    out = {}
    row_idx = int(class_level) - 1
    for slvl in range(10):
        raw = str(twoda.cell(tbl, row_idx, 'SpellLevel{}'.format(slvl)) or '').strip()
        if raw and raw != '****':
            try:
                cnt = int(raw)
                if cnt > 0:
                    out[slvl] = cnt
            except ValueError:
                pass
    return out
