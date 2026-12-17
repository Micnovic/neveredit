"""wx-free semantic property extraction for modern viewers.

The legacy game classes describe their editable fields as ``{label: spec}``
dictionaries. This module reuses those dictionaries to present a read-only,
domain-specific view of a GFF resource without constructing game objects that
depend on the legacy global ResourceManager.
"""

from dataclasses import dataclass
from typing import Any, List, Optional

from neveredit.edit.gff_path import FieldStep, GFFPath
from neveredit.file.GFFFile import FIELDTYPES, GFFFile, GFFStruct

from .strrefs import StrRefResolver


@dataclass(frozen=True)
class PropertyRow:
    """One displayed property of a semantic resource."""

    section: str
    name: str
    value: Any
    display: str
    spec: str
    type_name: str
    path: Optional[GFFPath] = None


def _path_for_label(label):
    parts = [p for p in str(label).split('.') if p]
    return GFFPath(tuple(FieldStep(part) for part in parts))


def _combine(*prop_lists):
    combined = {}
    for prop_list in prop_lists:
        combined.update(prop_list or {})
    return combined


def _property_sections(entry):
    """Return ``(section, {label: spec})`` pairs for *entry*."""
    hint = getattr(getattr(entry, 'kind', None), 'viewer_hint', '')
    ext = str(getattr(entry, 'ext', '')).upper()

    if hint == 'module':
        from neveredit.game.Module import Module
        return [('Module', Module.ifoPropList)]

    if hint == 'area':
        from neveredit.game.Area import Area
        if ext == 'ARE':
            return [('Area', Area.arePropList)]
        if ext == 'GIT':
            return [('Area instances', Area.gitPropList)]
        if ext == 'GIC':
            return [('Area scripts', Area.gicPropList)]
        return [('Area', _combine(Area.arePropList, Area.gitPropList, Area.gicPropList))]

    if hint == 'creature':
        from neveredit.game.Creature import Creature, CreatureBP, CreatureInstance
        return [('Creature', _combine(
            Creature.creaturePropList,
            CreatureBP.creatureBPPropList,
            CreatureInstance.creatureInstPropList,
        ))]

    if hint == 'item':
        from neveredit.game.Item import Item, ItemBP, ItemInstance
        lists = [Item.itemPropList, ItemBP.itemBPPropList]
        instance_list = getattr(ItemInstance, 'itemInstProplist', None)
        if instance_list is None:
            instance_list = getattr(ItemInstance, 'itemInstPropList', None)
        return [('Item', _combine(*lists, instance_list or {}))]

    if hint == 'door':
        from neveredit.game.Door import Door
        from neveredit.game.SituatedObject import (
            SituatedObject, SituatedObjectBP, SituatedObjectInstance,
        )
        return [('Door', _combine(
            SituatedObject.sitObjPropList,
            SituatedObjectBP.sitObjBPPropList,
            SituatedObjectInstance.sitObjInstPropList,
            Door.doorPropList,
        ))]

    if hint == 'placeable':
        from neveredit.game.Placeable import Placeable
        from neveredit.game.SituatedObject import (
            SituatedObject, SituatedObjectBP, SituatedObjectInstance,
        )
        return [('Placeable', _combine(
            SituatedObject.sitObjPropList,
            SituatedObjectBP.sitObjBPPropList,
            SituatedObjectInstance.sitObjInstPropList,
            Placeable.propList,
        ))]

    if hint == 'waypoint':
        from neveredit.game.WayPoint import WayPoint, WayPointBP, WayPointInstance
        return [('Waypoint', _combine(
            WayPoint.waypointPropList,
            WayPointBP.waypointBPPropList,
            getattr(WayPointInstance, 'waypointInstProplist', {}),
        ))]

    if hint == 'trigger':
        from neveredit.game.Trigger import Trigger, TriggerBP, TriggerInstance
        return [('Trigger', _combine(
            Trigger.triggerPropList,
            TriggerBP.triggerBPPropList,
            TriggerInstance.triggerInstancePropList,
        ))]

    if hint == 'dialog':
        from neveredit.game.Conversation import (
            Conversation,
            ConvNode,
            LinkNode,
            NPCConvNode,
            RealConvNode,
        )
        return [('Conversation', _combine(
            Conversation.dlgPropList,
            ConvNode.nodePropList,
            LinkNode.linkNodePropList,
            RealConvNode.realNodePropList,
            NPCConvNode.npcNodePropList,
        ))]

    if hint == 'faction':
        from neveredit.game.Factions import FactionStruct
        return [('Faction', FactionStruct.facStructPropList)]

    return []


def _entry_exists(root, label):
    try:
        struct, field = root.getTargetStruct(label)
        return field in struct.entries
    except Exception:
        return False


def _interpreted_value(root, label):
    try:
        return root.getInterpretedEntry(label)
    except Exception:
        return None


def _type_name(root, label):
    try:
        struct, field = root.getTargetStruct(label)
        raw = struct.getEntry(field)
        return FIELDTYPES.get(raw[1], str(raw[1]))
    except Exception:
        return ''


def format_property_value(value, resolver=None):
    """Turn an interpreted GFF value into a compact display string."""
    if value is None:
        return ''
    if hasattr(value, 'locStrings') or hasattr(value, 'getString'):
        if resolver is not None:
            return resolver.format_loc_string(value)
        try:
            return str(value.getString())
        except Exception:
            return repr(value)
    if isinstance(value, GFFStruct):
        return '<Struct type={}>'.format(value.getType())
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        preview = raw[:64].hex()
        return preview + ('...' if len(raw) > 64 else '')
    if isinstance(value, (list, tuple)):
        return '[{} items]'.format(len(value))
    if isinstance(value, float):
        return '{:.6g}'.format(value)
    return str(value)


def build_property_rows(entry, gff, resolver: Optional[StrRefResolver] = None):
    """Build semantic property rows for *entry* from parsed GFF *gff*.

    Known legacy property dictionaries decide which fields are highlighted and
    which spec text is shown. Any remaining root fields are appended in an
    ``Other`` section so the view stays complete for new or unusual resources.
    """
    if not isinstance(gff, GFFFile) or gff.getRoot() is None:
        return []

    root = gff.getRoot()
    sections = _property_sections(entry)
    rows: List[PropertyRow] = []
    seen = set()

    for section, prop_list in sections:
        for name in sorted(prop_list):
            if not _entry_exists(root, name) or name in seen:
                continue
            seen.add(name)
            value = _interpreted_value(root, name)
            rows.append(PropertyRow(
                section=section,
                name=name,
                value=value,
                display=format_property_value(value, resolver),
                spec=str(prop_list[name]),
                type_name=_type_name(root, name),
                path=_path_for_label(name),
            ))

    for name in sorted(root.getEntryNames()):
        if name in seen:
            continue
        value = _interpreted_value(root, name)
        rows.append(PropertyRow(
            section='Other',
            name=name,
            value=value,
            display=format_property_value(value, resolver),
            spec='',
            type_name=_type_name(root, name),
            path=_path_for_label(name),
        ))

    return rows
