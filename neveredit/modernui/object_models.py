"""wx-free resolution of placed GIT objects to NWN MDL resources.

The legacy ``game.*.getModel()`` helpers depend on a global ResourceManager and
an OpenGL window. Viewers only need the MDL resref: the existing
:mod:`~neveredit.modernui.model_loader` and :mod:`~neveredit.modernui.gl_renderer`
already turn that into renderable geometry. This module reads the GFF instance
and its template plus the relevant 2DA table, then caches the answer. Simple
objects resolve to one MDL resref. Part-based creatures resolve through
:meth:`ObjectModelResolver.resolve_creature`, which returns the meshless
skeleton plus every body-part MDL and its attachment node.
"""

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

logger = logging.getLogger('neveredit.modernui')

TEMPLATE_EXTENSIONS = {
    'creature': 'UTC',
    'door': 'UTD',
    'placeable': 'UTP',
    'waypoint': 'UTW',
}

# UTC body-part fields and the matching ``capart.2da`` NAME values. The capart
# table supplies the MDL suffix and the skeleton node each part attaches to.
CREATURE_PART_FIELDS = (
    ('BodyPart_Torso', 'CHEST'),
    ('BodyPart_Pelvis', 'PELVIS'),
    ('BodyPart_Neck', 'NECK'),
    ('BodyPart_Belt', 'BELT'),
    ('BodyPart_RBicep', 'BICEPR'),
    ('BodyPart_LBicep', 'BICEPL'),
    ('BodyPart_RFArm', 'FORER'),
    ('BodyPart_LFArm', 'FOREL'),
    ('BodyPart_RHand', 'HANDR'),
    ('BodyPart_LHand', 'HANDL'),
    ('BodyPart_RThigh', 'LEGR'),
    ('BodyPart_LThigh', 'LEGL'),
    ('BodyPart_RShin', 'SHINR'),
    ('BodyPart_LShin', 'SHINL'),
    ('BodyPart_RFoot', 'FOOTR'),
    ('BodyPart_LFoot', 'FOOTL'),
    ('BodyPart_RShoul', 'SHOR'),
    ('BodyPart_LShoul', 'SHOL'),
)

# Some creatures expose boots only through ArmorPart_* fields (notably saved
# game instances). Treat those as fallbacks for the corresponding body part.
CREATURE_PART_FALLBACKS = {
    'BodyPart_RFoot': ('ArmorPart_RFoot',),
    'BodyPart_LFoot': ('ArmorPart_LFoot',),
}

# Equipment slot bitmasks in UTC Equip_ItemList struct IDs.
EQUIP_SLOT_HEAD = 1
EQUIP_SLOT_CHEST = 2
EQUIP_SLOT_RIGHTHAND = 16
EQUIP_SLOT_LEFTHAND = 32
EQUIP_SLOT_CLOAK = 64

ARMOR_PART_MAP = {
    'BodyPart_Torso': 'ArmorPart_Torso',
    'BodyPart_Pelvis': 'ArmorPart_Pelvis',
    'BodyPart_Neck': 'ArmorPart_Neck',
    'BodyPart_Belt': 'ArmorPart_Belt',
    'BodyPart_RBicep': 'ArmorPart_RBicep',
    'BodyPart_LBicep': 'ArmorPart_LBicep',
    'BodyPart_RFArm': 'ArmorPart_RFArm',
    'BodyPart_LFArm': 'ArmorPart_LFArm',
    'BodyPart_RHand': 'ArmorPart_RHand',
    'BodyPart_LHand': 'ArmorPart_LHand',
    'BodyPart_RThigh': 'ArmorPart_RThigh',
    'BodyPart_LThigh': 'ArmorPart_LThigh',
    'BodyPart_RShin': 'ArmorPart_RShin',
    'BodyPart_LShin': 'ArmorPart_LShin',
    'BodyPart_RFoot': 'ArmorPart_RFoot',
    'BodyPart_LFoot': 'ArmorPart_LFoot',
    'BodyPart_RShoul': 'ArmorPart_RShoul',
    'BodyPart_LShoul': 'ArmorPart_LShoul',
}

ARMOR_COLOR_INDEX_MAP = {
    'Metal1Color': 2,
    'Metal2Color': 3,
    'Cloth1Color': 4,
    'Cloth2Color': 5,
    'Leather1Color': 6,
    'Leather2Color': 7,
}

# PLT layer order: skin, hair, metal 1/2, cloth 1/2, leather 1/2, tattoo 1/2.
CREATURE_COLOR_FIELDS = (
    'Color_Skin',
    'Color_Hair',
    'Color_Metal1',
    'Color_Metal2',
    'Color_Cloth1',
    'Color_Cloth2',
    'Color_Leather1',
    'Color_Leather2',
    'Color_Tattoo1',
    'Color_Tattoo2',
)

# Used when capart.2da is unavailable; mirrors the vanilla table for the parts
# this resolver understands. Values are ``(MDL suffix, skeleton node)``.
_CAPART_FALLBACK = {
    'CHEST': ('chest', 'torso_g'),
    'PELVIS': ('pelvis', 'pelvis_g'),
    'NECK': ('neck', 'neck_g'),
    'BELT': ('belt', 'belt_g'),
    'BICEPR': ('bicepr', 'rbicep_g'),
    'BICEPL': ('bicepl', 'lbicep_g'),
    'FORER': ('forer', 'rforearm_g'),
    'FOREL': ('forel', 'lforearm_g'),
    'HANDR': ('handr', 'rhand_g'),
    'HANDL': ('handl', 'lhand_g'),
    'LEGR': ('legr', 'rthigh_g'),
    'LEGL': ('legl', 'lthigh_g'),
    'SHINR': ('shinr', 'rshin_g'),
    'SHINL': ('shinl', 'lshin_g'),
    'FOOTR': ('footr', 'rfoot_g'),
    'FOOTL': ('footl', 'lfoot_g'),
    'SHOR': ('shor', 'rshoulder_g'),
    'SHOL': ('shol', 'lshoulder_g'),
    'HEAD': ('head', 'head_g'),
}


@dataclass(frozen=True)
class CreaturePart:
    """One body-part MDL and the skeleton node it attaches to."""

    resref: str
    node: str


@dataclass(frozen=True)
class CreatureModel:
    """A part-based creature: skeleton, body parts and PLT colour indexes."""

    base_resref: str
    parts: Tuple[CreaturePart, ...]
    palette: Tuple[int, ...]


def _resref(value):
    """Return a lower-case resref without suffix, or ``None``."""
    text = str(value or '').rstrip('\0').strip().casefold()
    if '.' in text:
        text = text.rsplit('.', 1)[0]
    return text or None


def _usable_resref(value):
    text = _resref(value)
    if not text or set(text) == {'*'} or text in ('null', 'none', '0'):
        return None
    return text


def _field(struct, label, default=None):
    if struct is None:
        return default
    try:
        value = struct.getInterpretedEntry(label)
    except Exception:
        try:
            value = struct[label]
        except Exception:
            return default
    return default if value is None else value


def _integer(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _column(table, name):
    """Find a 2DA column case-insensitively."""
    labels = getattr(table, 'columnLabels', ()) or ()
    wanted = name.casefold()
    for label in labels:
        if str(label).casefold() == wanted:
            return label
    return None


def _entry(table, index, *names):
    """Read a 2DA cell by row index and one of several column spellings."""
    row_index = _integer(index)
    if table is None or row_index is None or row_index < 0:
        return None
    for name in names:
        label = _column(table, name)
        if label is None:
            continue
        try:
            return table.getEntry(row_index, label)
        except Exception:
            continue
    return None


def _row_index(table, column_name, value):
    """Return the first 2DA row whose *column_name* cell equals *value*."""
    label = _column(table, column_name)
    if table is None or label is None:
        return None
    wanted = str(value or '').strip().casefold()
    if not wanted:
        return None
    rows = getattr(table, 'rows', ()) or ()
    for index in range(len(rows)):
        try:
            cell = table.getEntry(index, label)
        except Exception:
            continue
        if str(cell).strip().casefold() == wanted:
            return index
    return None


def _palette_index(value):
    """Clamp a GFF colour field to a PLT palette row index."""
    number = _integer(value, 0)
    if number is None:
        number = 0
    return max(0, min(255, number))


def _cache_value(value):
    """Make a GFF field value safe to use in a cache key."""
    return value if isinstance(value, (str, int, float, bool)) else str(value)


class ObjectModelResolver:
    """Resolve ``(kind, template, GFF instance)`` to an MDL resref."""

    def __init__(self, resources=None):
        self.resources = resources
        self._tables = {}
        self._templates = {}
        self._cache = {}
        self._creature_cache = {}

    def clear(self):
        """Forget cached lookups (call when game data changes)."""
        self._tables.clear()
        self._templates.clear()
        self._cache.clear()
        self._creature_cache.clear()

    def _table(self, name):
        # ResourceLibrary indexes 2DA files by bare resref plus extension, so
        # "placeables.2da" must be looked up as ("placeables", "2DA").
        resref = _resref(name) or str(name).casefold()
        key = resref
        if key not in self._tables:
            table = None
            if self.resources is not None:
                try:
                    table = self.resources.get_parsed_resource(resref, '2DA')
                except Exception:
                    logger.warning('could not load table %s', name, exc_info=True)
            self._tables[key] = table
        return self._tables[key]

    def _template(self, resref, kind):
        key = (kind, _resref(resref))
        if not key[1]:
            return None
        if key not in self._templates:
            template = None
            if self.resources is not None:
                try:
                    template = self.resources.get_parsed_resource(
                        key[1], TEMPLATE_EXTENSIONS[kind],
                    )
                except Exception:
                    logger.warning('could not load template %s', key[1], exc_info=True)
            self._templates[key] = template
        return self._templates[key]

    def _model_from_table(self, table_name, column, index):
        value = _entry(self._table(table_name), index, column)
        model = _usable_resref(value)
        if model is None:
            return None
        return model

    def _has_model(self, resref):
        if self.resources is None or not resref:
            return False
        try:
            return self.resources.find_entry(resref, 'MDL') is not None
        except Exception:
            return False

    def _capart(self, name):
        """Return ``(MDL suffix, skeleton node)`` for a capart NAME value."""
        table = self._table('capart.2da')
        index = _row_index(table, 'NAME', name)
        if index is None:
            suffix, node = _CAPART_FALLBACK.get(name, (name.casefold(), None))
            return suffix, node
        suffix = _entry(table, index, 'MDLNAME') or name
        node = _entry(table, index, 'NODENAME')
        return str(suffix).strip().casefold(), str(node or '').strip() or None

    def _base_resrefs(self, gender, race, phenotype):
        """Return skeleton candidates, honouring phenotype fallbacks."""
        candidates = []

        def add(value):
            value = _integer(value)
            if value is None or value < 0:
                return
            name = 'p{}{}{}'.format(gender, race, value).casefold()
            if name not in candidates:
                candidates.append(name)

        add(phenotype)
        default = _entry(
            self._table('phenotype.2da'), phenotype, 'DefaultPhenoType',
        )
        add(default)
        add(0)
        return candidates

    def _part_resref(self, base, suffix, number, bases):
        """Find an existing part MDL, falling back through phenotype bases."""
        for candidate in (base,) + tuple(name for name in bases if name != base):
            resref = '{}_{}{:03d}'.format(candidate, suffix, number)
            if self._has_model(resref):
                return resref
        return None

    def _item_template(self, resref):
        key = ('item', _resref(resref))
        if not key[1]:
            return None
        if key not in self._templates:
            template = None
            if self.resources is not None:
                try:
                    template = self.resources.get_parsed_resource(key[1], 'UTI')
                except Exception:
                    logger.warning('could not load item template %s', key[1], exc_info=True)
            self._templates[key] = template
        return self._templates[key]

    def _resolve_item_mdls(self, item_struct):
        """Return tuple of existing MDL resrefs for an equipped UTI struct."""
        if item_struct is None:
            return ()
        base_item = _integer(_field(item_struct, 'BaseItem'))
        if base_item is None or base_item < 0:
            return ()
        table = self._table('baseitems.2da')
        item_cls = _usable_resref(_entry(table, base_item, 'ItemClass'))
        if not item_cls:
            return ()
        p1 = _integer(_field(item_struct, 'ModelPart1'), 1) or 1
        p2 = _integer(_field(item_struct, 'ModelPart2'), 0) or 0
        p3 = _integer(_field(item_struct, 'ModelPart3'), 0) or 0
        found = []
        # 3-part weapon naming: <itemclass>_t_001, _m_001, _b_001
        three_part = (
            ('{}_t_{:03d}'.format(item_cls, p1), p1),
            ('{}_m_{:03d}'.format(item_cls, p2), p2),
            ('{}_b_{:03d}'.format(item_cls, p3), p3),
        )
        for cand, part_num in three_part:
            if part_num > 0 and self._has_model(cand):
                found.append(cand)
        if found:
            return tuple(found)
        # Single-part item naming: <itemclass>_001
        single = '{}_{:03d}'.format(item_cls, p1)
        if self._has_model(single):
            return (single,)
        return ()

    def _creature_cache_key(self, struct, template):
        labels = (
            'Appearance_Type', 'Gender', 'Phenotype', 'Appearance_Head',
            'Wings', 'Wings_New', 'Tail', 'Tail_New',
        ) + tuple(name for name, _ in CREATURE_PART_FIELDS) + tuple(
            name for names in CREATURE_PART_FALLBACKS.values() for name in names
        ) + CREATURE_COLOR_FIELDS
        values = tuple(_cache_value(_field(struct, label)) for label in labels)
        equip_items = _field(struct, 'Equip_ItemList') or ()
        equip_key = tuple(
            (getattr(s, 'getType', lambda: -1)(), _resref(_field(s, 'EquippedRes')))
            for s in equip_items
            if s is not None
        )
        return ('creature', _resref(template), values, equip_key)

    def resolve_creature(self, struct=None, template=None):
        """Resolve a part-based creature to its skeleton and body parts.

        ``MODELTYPE=P`` appearances use a meshless skeleton model
        (``pmh0``-style) whose named nodes carry the individual body-part MDLs.
        The returned :class:`CreatureModel` lists every existing part together
        with the node it must be attached to, plus the PLT colour indexes.
        Non-part-based creatures and incomplete data return ``None`` so the
        caller can keep its marker fallback.
        """
        key = self._creature_cache_key(struct, template)
        if key in self._creature_cache:
            return self._creature_cache[key]

        result = None
        try:
            blueprint = self._template(template, 'creature') if _resref(template) else None

            def field(label):
                value = _field(struct, label)
                return value if value is not None else _field(blueprint, label)

            appearance = _integer(field('Appearance_Type'))
            table = self._table('appearance.2da')
            model_type = _entry(table, appearance, 'MODELTYPE')
            if model_type and str(model_type).strip().upper().startswith('P'):
                race = _usable_resref(_entry(table, appearance, 'RACE'))
                if race:
                    gender = 'f' if _integer(field('Gender'), 0) == 1 else 'm'
                    phenotype = _integer(field('Phenotype'), 0)
                    bases = self._base_resrefs(gender, race, phenotype)
                    base = next(
                        (name for name in bases if self._has_model(name)), None,
                    )
                    if base is not None:
                        # Inspect equipped items (armor overrides body parts & PLT colors).
                        equip_list = field('Equip_ItemList') or ()
                        equipped_by_slot = {}
                        for eq in equip_list:
                            if eq is None:
                                continue
                            try:
                                slot_id = int(eq.getType())
                            except Exception:
                                continue
                            eq_res = _usable_resref(_field(eq, 'EquippedRes'))
                            if eq_res:
                                equipped_by_slot[slot_id] = self._item_template(eq_res)

                        armor_uti = equipped_by_slot.get(EQUIP_SLOT_CHEST)
                        armor_root = armor_uti.getRoot() if hasattr(armor_uti, 'getRoot') else armor_uti

                        parts = []
                        for field_name, capart_name in CREATURE_PART_FIELDS:
                            number = None
                            if armor_root is not None:
                                armor_field = ARMOR_PART_MAP.get(field_name)
                                if armor_field:
                                    an = _integer(_field(armor_root, armor_field))
                                    if an is not None and an > 0:
                                        number = an
                            if number is None or number <= 0:
                                number = _integer(field(field_name))
                            if number is None or number <= 0:
                                for fallback in CREATURE_PART_FALLBACKS.get(
                                        field_name, ()):
                                    fallback_number = _integer(field(fallback))
                                    if fallback_number is not None and fallback_number > 0:
                                        number = fallback_number
                                        break
                            if number is None or number <= 0:
                                continue
                            suffix, node = self._capart(capart_name)
                            if not suffix or not node:
                                continue
                            resref = self._part_resref(base, suffix, number, bases)
                            if resref:
                                parts.append(CreaturePart(resref, node))

                        head = _integer(field('Appearance_Head'))
                        if head is not None and head > 0:
                            head_node = _entry(table, appearance, 'HEAD_NAME')
                            head_node = str(head_node or '').strip()
                            if not head_node or set(head_node) == {'*'}:
                                head_node = 'head_g'
                            resref = self._part_resref(base, 'head', head, bases)
                            if resref:
                                parts.append(CreaturePart(resref, head_node))

                        # Equipped helmet, cloak, weapons & shields.
                        slot_attachments = (
                            (EQUIP_SLOT_HEAD, 'head_g'),
                            (EQUIP_SLOT_CLOAK, 'torso_g'),
                            (EQUIP_SLOT_RIGHTHAND, 'rhand'),
                            (EQUIP_SLOT_LEFTHAND, 'lhand'),
                        )
                        for slot_id, attach_node in slot_attachments:
                            item_uti = equipped_by_slot.get(slot_id)
                            item_root = item_uti.getRoot() if hasattr(item_uti, 'getRoot') else item_uti
                            for item_mdl in self._resolve_item_mdls(item_root):
                                parts.append(CreaturePart(item_mdl, attach_node))

                        # Wings & Tails via wingmodel.2da / tailmodel.2da.
                        wings_id = _integer(field('Wings_New'))
                        if wings_id is None or wings_id <= 0:
                            wings_id = _integer(field('Wings'))
                        if wings_id is not None and wings_id > 0:
                            wing_mdl = self._model_from_table('wingmodel.2da', 'MODEL', wings_id)
                            if wing_mdl and self._has_model(wing_mdl):
                                parts.append(CreaturePart(wing_mdl, 'torso_g'))

                        tail_id = _integer(field('Tail_New'))
                        if tail_id is None or tail_id <= 0:
                            tail_id = _integer(field('Tail'))
                        if tail_id is not None and tail_id > 0:
                            tail_mdl = self._model_from_table('tailmodel.2da', 'MODEL', tail_id)
                            if tail_mdl and self._has_model(tail_mdl):
                                parts.append(CreaturePart(tail_mdl, 'pelvis_g'))

                        if parts:
                            palette_list = [
                                _palette_index(field(name))
                                for name in CREATURE_COLOR_FIELDS
                            ]
                            if armor_root is not None:
                                for color_field, pal_idx in ARMOR_COLOR_INDEX_MAP.items():
                                    cv = _field(armor_root, color_field)
                                    if cv is not None:
                                        palette_list[pal_idx] = _palette_index(cv)
                            result = CreatureModel(base, tuple(parts), tuple(palette_list))
        except Exception:
            logger.warning('could not resolve creature model', exc_info=True)
            result = None

        self._creature_cache[key] = result
        return result

    def _cache_key(self, kind, struct, template):
        fields = {
            'creature': ('Appearance_Type',),
            'door': ('Appearance', 'GenericType'),
            'placeable': ('Appearance',),
            'waypoint': ('Appearance',),
        }.get(kind, ())
        values = tuple(_cache_value(_field(struct, label)) for label in fields)
        return (kind, _resref(template), values)

    def resolve_models(self, kind, struct=None, template=None):
        """Return MDL resrefs for one placed object.

        Fields on the GIT instance win over the template's blueprint values;
        missing or invalid entries never raise. Results, including failures,
        are cached so large areas do not reparse the same 2DA/GFF files.

        ``MODELTYPE=P`` creatures are recognised but intentionally return an
        empty tuple for now. The tuple result is the seam for future body-part
        composition: once ``body.2da`` parts are expanded here the scene and
        renderer will draw every returned MDL at the object's transform.
        """
        kind = str(kind or '').casefold()
        if kind not in TEMPLATE_EXTENSIONS:
            return ()
        key = self._cache_key(kind, struct, template)
        if key in self._cache:
            return self._cache[key]

        blueprint = self._template(template, kind) if _resref(template) else None

        def field(label):
            value = _field(struct, label)
            return value if value is not None else _field(blueprint, label)

        models = ()
        try:
            if kind == 'creature':
                appearance = _integer(field('Appearance_Type'))
                model_type = _entry(
                    self._table('appearance.2da'), appearance, 'MODELTYPE',
                )
                if model_type and str(model_type).strip().upper() == 'P':
                    # Part-based creatures need body.2da composition. Keeping
                    # this branch explicit makes that a resolver-only change.
                    models = ()
                else:
                    model = self._model_from_table(
                        'appearance.2da', 'RACE', appearance,
                    )
                    models = (model,) if model else ()
            elif kind == 'door':
                appearance = _integer(field('Appearance'))
                model = None
                if appearance is not None and appearance > 0:
                    model = self._model_from_table(
                        'doortypes.2da', 'Model', appearance,
                    )
                if model is None:
                    model = self._model_from_table(
                        'genericdoors.2da', 'ModelName', field('GenericType'),
                    )
                models = (model,) if model else ()
            elif kind == 'placeable':
                model = self._model_from_table(
                    'placeables.2da', 'ModelName', field('Appearance'),
                )
                models = (model,) if model else ()
            elif kind == 'waypoint':
                appearance = _integer(field('Appearance'))
                if appearance is None or appearance < 0:
                    appearance = 0
                model = self._model_from_table(
                    'waypoint.2da', 'RESREF', appearance,
                )
                if model is None and appearance == 0:
                    model = self._model_from_table('waypoint.2da', 'RESREF', 1)
                models = (model,) if model else ()
        except Exception:
            logger.warning('could not resolve model for %s', kind, exc_info=True)
            models = ()

        available = tuple(
            model for model in models if self._has_model(model)
        )
        if len(available) != len(models):
            logger.debug('some %s MDL resources are missing: %s', kind, models)
        self._cache[key] = available
        return available

    def resolve(self, kind, struct=None, template=None):
        """Compatibility helper returning the first resolved MDL resref."""
        models = self.resolve_models(kind, struct=struct, template=template)
        return models[0] if models else None
