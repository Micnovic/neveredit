"""Round-trip tests for GFFFile and ERFFile serialization."""

import io
import pytest

from neveredit.file.CExoLocString import CExoLocString
from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.game.ResourceManager import ResourceManager


def _roundtrip_gff(gff):
    buf = io.BytesIO()
    gff.toFile(buf, 0)
    buf.seek(0)
    out = GFFFile()
    out.fromFile(buf, 0)
    return out


def test_gff_roundtrip_all_16_field_types():
    gff = GFFFile()
    gff.type = 'IFO '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    root.add('F_BYTE_0', 0, 'BYTE')
    root.add('F_BYTE_MAX', 255, 'BYTE')
    root.add('F_CHAR', 'Z', 'CHAR')
    root.add('F_WORD', 65535, 'WORD')
    root.add('F_SHORT', -32768, 'SHORT')
    root.add('F_DWORD', 0xDEADBEEF, 'DWORD')
    root.add('F_INT', -123456789, 'INT')
    root.add('F_DWORD64', (1 << 63) + 42, 'DWORD64')
    root.add('F_INT64', -(1 << 60), 'INT64')
    root.add('F_FLOAT', 3.25, 'FLOAT')
    root.add('F_DOUBLE', 1.234567890123, 'DOUBLE')
    root.add('F_STR', 'Hello Neverwinter', 'CExoString')
    root.add('F_RESREF', 'nw_area_001', 'ResRef')
    root.add('F_LOC_NEG1', (-1, [(0, 'Custom Name'), (2, 'Nom')]), 'CExoLocString')
    root.add('F_LOC_OBJ', CExoLocString((42, [(0, 'Forty-Two')])), 'CExoLocString')
    root.add('F_VOID', b'\x00\x01\xfe\xff', 'VOID')

    nested = GFFStruct(7)
    nested.add('Inner', 99, 'INT')
    root.add('F_STRUCT', nested, 'Struct')

    item0 = GFFStruct(1)
    item0.add('Tag', 'item_0', 'CExoString')
    item1 = GFFStruct(2)  # empty struct inside list
    root.add('F_LIST', [item0, item1], 'List')

    parsed = _roundtrip_gff(gff)
    r = parsed.getRoot()

    assert r.getType() == 0xFFFFFFFF
    assert r['F_BYTE_0'] == 0
    assert r['F_BYTE_MAX'] == 255
    assert r['F_CHAR'] == 'Z'
    assert r['F_WORD'] == 65535
    assert r['F_SHORT'] == -32768
    assert r['F_DWORD'] == 0xDEADBEEF
    assert r['F_INT'] == -123456789
    assert r['F_DWORD64'] == (1 << 63) + 42
    assert r['F_INT64'] == -(1 << 60)
    assert r['F_FLOAT'] == pytest.approx(3.25)
    assert r['F_DOUBLE'] == pytest.approx(1.234567890123)
    assert r['F_STR'] == 'Hello Neverwinter'
    assert r['F_RESREF'] == 'nw_area_001'
    assert r['F_LOC_NEG1'] == (-1, [(0, 'Custom Name'), (2, 'Nom')])
    assert r['F_LOC_OBJ'] == (42, [(0, 'Forty-Two')])
    assert r['F_VOID'] == b'\x00\x01\xfe\xff'
    assert r['F_STRUCT'].getType() == 7
    assert r['F_STRUCT']['Inner'] == 99
    assert len(r['F_LIST']) == 2
    assert r['F_LIST'][0].getType() == 1
    assert r['F_LIST'][0]['Tag'] == 'item_0'
    assert r['F_LIST'][1].getType() == 2
    assert r['F_LIST'][1].getEntryNames() == []


def test_gff_has_and_remove_nested_entry():
    root = GFFStruct(0)
    child = GFFStruct(1)
    child.add('Val', 5, 'INT')
    root.add('Child', child, 'Struct')

    assert root.hasEntry('Child.Val') is True
    root.removeEntry('Child.Val')
    assert root.hasEntry('Child.Val') is False


def test_erf_save_with_overrides_in_place_and_save_as(tmp_path):
    orig_path = tmp_path / 'orig.mod'
    copy_path = tmp_path / 'copy.mod'

    erf = ERFFile('MOD')
    erf.addRawResourceByName('alpha.nss', b'// alpha v1')
    erf.addRawResourceByName('beta.nss', b'// beta v1')
    erf.toFile(str(orig_path))
    erf.close()

    live = ERFFile()
    live.fromFile(str(orig_path))
    key_alpha = ResourceManager.keyFromName('alpha.nss')
    key_beta = ResourceManager.keyFromName('beta.nss')

    # Save As must not corrupt the live archive's offsets or contents
    live.save_with_overrides(
        target_path=str(copy_path),
        overrides={key_alpha: b'// alpha copy with much longer content than before'},
    )
    assert live.getRawEntryContents(live.entriesByNameAndType[key_alpha]) == b'// alpha v1'
    assert live.getRawEntryContents(live.entriesByNameAndType[key_beta]) == b'// beta v1'

    copied = ERFFile()
    copied.fromFile(str(copy_path))
    assert copied.getRawEntryContents(copied.entriesByNameAndType[key_alpha]) == (
        b'// alpha copy with much longer content than before'
    )
    assert copied.getRawEntryContents(copied.entriesByNameAndType[key_beta]) == b'// beta v1'
    copied.close()

    # In-place atomic Save updates the open archive cleanly
    live.save_with_overrides(overrides={key_beta: b'// beta v2 updated'})
    assert live.getRawEntryContents(live.entriesByNameAndType[key_alpha]) == b'// alpha v1'
    assert live.getRawEntryContents(live.entriesByNameAndType[key_beta]) == b'// beta v2 updated'
    live.close()

    reopened = ERFFile()
    reopened.fromFile(str(orig_path))
    assert reopened.getRawEntryContents(reopened.entriesByNameAndType[key_alpha]) == b'// alpha v1'
    assert reopened.getRawEntryContents(reopened.entriesByNameAndType[key_beta]) == b'// beta v2 updated'
    reopened.close()
