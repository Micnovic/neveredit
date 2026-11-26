"""Semantic classification of Neverwinter Nights resources.

This module is deliberately wx-free. It turns a three-letter resource
extension (or a numeric ERF type id) into a :class:`ResourceKind`, which the
browser can display now and use later to dispatch specialized viewers.
Keeping the table here avoids spreading extension checks across UI code.
"""

from enum import Enum


class ResourceFamily(Enum):
    """Broad storage/format family, useful for generic fallback viewers."""

    GFF = 'GFF'
    TEXT = 'TEXT'
    TABLE = 'TABLE'
    IMAGE = 'IMAGE'
    MODEL = 'MODEL'
    AUDIO = 'AUDIO'
    OTHER = 'OTHER'


class ResourceKind(Enum):
    """A semantic kind of resource inside a module, HAK or game data."""

    MODULE = ('Module', ResourceFamily.GFF, 'module')
    AREA = ('Area', ResourceFamily.GFF, 'area')
    CREATURE = ('Creature', ResourceFamily.GFF, 'creature')
    ITEM = ('Item', ResourceFamily.GFF, 'item')
    DOOR = ('Door', ResourceFamily.GFF, 'door')
    PLACEABLE = ('Placeable', ResourceFamily.GFF, 'placeable')
    WAYPOINT = ('Waypoint', ResourceFamily.GFF, 'waypoint')
    TRIGGER = ('Trigger', ResourceFamily.GFF, 'trigger')
    SOUND_OBJECT = ('Sound object', ResourceFamily.GFF, 'sound_object')
    ENCOUNTER = ('Encounter', ResourceFamily.GFF, 'encounter')
    MERCHANT = ('Merchant', ResourceFamily.GFF, 'merchant')
    DIALOG = ('Dialog', ResourceFamily.GFF, 'dialog')
    FACTION = ('Factions', ResourceFamily.GFF, 'faction')
    JOURNAL = ('Journal', ResourceFamily.GFF, 'journal')
    GUI = ('GUI', ResourceFamily.GFF, 'gff')
    PALETTE = ('Palette', ResourceFamily.GFF, 'palette')
    GENERIC_GFF = ('GFF', ResourceFamily.GFF, 'gff')
    SCRIPT = ('Script', ResourceFamily.TEXT, 'script')
    COMPILED_SCRIPT = ('Compiled script', ResourceFamily.OTHER, 'hex')
    TABLE_2DA = ('2DA table', ResourceFamily.TABLE, 'grid')
    TILES = ('Tileset', ResourceFamily.TABLE, 'tileset')
    TALK_TABLE = ('Talk table', ResourceFamily.TABLE, 'strings')
    IMAGE = ('Image', ResourceFamily.IMAGE, 'image')
    MODEL = ('Model', ResourceFamily.MODEL, 'model')
    WALKMESH = ('Walkmesh', ResourceFamily.MODEL, 'walkmesh')
    AUDIO = ('Audio', ResourceFamily.AUDIO, 'audio')
    SOUND_SET = ('Sound set', ResourceFamily.AUDIO, 'soundset')
    TEXT = ('Text', ResourceFamily.TEXT, 'text')
    UNKNOWN = ('Unknown', ResourceFamily.OTHER, 'hex')

    def __init__(self, label, family, viewer_hint):
        self.label = label
        self.family = family
        # A hint for the future viewer registry, not a promise that a
        # specialized viewer already exists.
        self.viewer_hint = viewer_hint


# Covers every extension in ResourceManager.RESOURCETYPES.
_EXTENSION_KINDS = {
    'INVALID': ResourceKind.UNKNOWN,
    'BMP': ResourceKind.IMAGE,
    'TGA': ResourceKind.IMAGE,
    'WAV': ResourceKind.AUDIO,
    'PLT': ResourceKind.TEXT,
    'INI': ResourceKind.TEXT,
    'TXT': ResourceKind.TEXT,
    'MDL': ResourceKind.MODEL,
    'NSS': ResourceKind.SCRIPT,
    'NCS': ResourceKind.COMPILED_SCRIPT,
    'ARE': ResourceKind.AREA,
    'SET': ResourceKind.TILES,
    'IFO': ResourceKind.MODULE,
    'BIC': ResourceKind.CREATURE,
    'WOK': ResourceKind.WALKMESH,
    '2DA': ResourceKind.TABLE_2DA,
    'TXI': ResourceKind.TEXT,
    'GIT': ResourceKind.AREA,
    'UTI': ResourceKind.ITEM,
    'UTC': ResourceKind.CREATURE,
    'DLG': ResourceKind.DIALOG,
    'ITP': ResourceKind.PALETTE,
    'UTT': ResourceKind.TRIGGER,
    'DDS': ResourceKind.IMAGE,
    'UTS': ResourceKind.SOUND_OBJECT,
    'LTR': ResourceKind.TEXT,
    'GFF': ResourceKind.GENERIC_GFF,
    'FAC': ResourceKind.FACTION,
    'UTE': ResourceKind.ENCOUNTER,
    'UTD': ResourceKind.DOOR,
    'UTP': ResourceKind.PLACEABLE,
    'DFT': ResourceKind.TEXT,
    'GIC': ResourceKind.AREA,
    'GUI': ResourceKind.GUI,
    'UTM': ResourceKind.MERCHANT,
    'DWK': ResourceKind.WALKMESH,
    'PWK': ResourceKind.WALKMESH,
    'JRL': ResourceKind.JOURNAL,
    'UTW': ResourceKind.WAYPOINT,
    'SSF': ResourceKind.SOUND_SET,
    'NDB': ResourceKind.TEXT,
    'PTM': ResourceKind.PALETTE,
    'PTT': ResourceKind.PALETTE,
}

# Extensions the modern adapter already accepts but which are not ERF types.
_EXTENSION_KINDS.update({
    'TLK': ResourceKind.TALK_TABLE,
    'PNG': ResourceKind.IMAGE,
    'JPG': ResourceKind.IMAGE,
    'JPEG': ResourceKind.IMAGE,
    'BMU': ResourceKind.AUDIO,
    'MP3': ResourceKind.AUDIO,
})


def kind_for_extension(ext):
    """Return the :class:`ResourceKind` for a file extension.

    Unknown extensions are classified as ``UNKNOWN``; callers can still fall
    back to a hex dump for their contents.
    """
    if not ext:
        return ResourceKind.UNKNOWN
    return _EXTENSION_KINDS.get(str(ext).upper(), ResourceKind.UNKNOWN)


def kind_for_type_id(type_id):
    """Return the :class:`ResourceKind` for a numeric ERF resource type."""
    # Imported lazily so this metadata module stays cheap to import.
    from neveredit.game.ResourceManager import ResourceManager
    return kind_for_extension(ResourceManager.extensionFromResType(type_id))
