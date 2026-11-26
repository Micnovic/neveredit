"""Tests for the wx-free semantic resource classification."""

from neveredit.game.ResourceManager import ResourceManager
from neveredit.modernui.resource_kinds import (
    ResourceFamily,
    ResourceKind,
    kind_for_extension,
    kind_for_type_id,
)


def test_every_nwn_extension_and_type_id_is_classified():
    for ext, type_id in ResourceManager.RESOURCETYPES.items():
        kind = kind_for_extension(ext)
        if ext == 'INVALID':
            assert kind is ResourceKind.UNKNOWN
        else:
            assert kind is not ResourceKind.UNKNOWN, ext
        assert kind_for_type_id(type_id) is kind


def test_key_resource_mappings():
    expected = {
        'IFO': ResourceKind.MODULE,
        'ARE': ResourceKind.AREA,
        'GIT': ResourceKind.AREA,
        'GIC': ResourceKind.AREA,
        'UTC': ResourceKind.CREATURE,
        'BIC': ResourceKind.CREATURE,
        'UTI': ResourceKind.ITEM,
        'DLG': ResourceKind.DIALOG,
        'FAC': ResourceKind.FACTION,
        'NSS': ResourceKind.SCRIPT,
        'NCS': ResourceKind.COMPILED_SCRIPT,
        '2DA': ResourceKind.TABLE_2DA,
        'SET': ResourceKind.TILES,
        'MDL': ResourceKind.MODEL,
        'WAV': ResourceKind.AUDIO,
        'TLK': ResourceKind.TALK_TABLE,
    }
    for ext, kind in expected.items():
        assert kind_for_extension(ext) is kind


def test_lowercase_aliases_and_unknown_extensions():
    assert kind_for_extension('png') is ResourceKind.IMAGE
    assert kind_for_extension('bmu') is ResourceKind.AUDIO
    assert kind_for_extension('XYZ') is ResourceKind.UNKNOWN
    assert kind_for_extension('') is ResourceKind.UNKNOWN


def test_kind_metadata_can_drive_future_viewers():
    assert ResourceKind.DIALOG.family is ResourceFamily.GFF
    assert ResourceKind.DIALOG.viewer_hint == 'dialog'
    assert ResourceKind.CREATURE.viewer_hint == 'creature'
    assert ResourceKind.UNKNOWN.viewer_hint == 'hex'
