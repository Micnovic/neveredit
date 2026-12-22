"""Tests for background creature loading (UTC/BIC) and thread-safe TwoDAResolver."""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.modernui.creature_loader import (
    CreatureLoadCancelled,
    CreatureLoadPayload,
    is_creature_entry,
    prepare_creature_payload,
)
from neveredit.modernui.model_loader import ModelLoader
from neveredit.modernui.tile_textures import TileTextureCache
from neveredit.modernui.twoda_resolver import TwoDAResolver


def _make_minimal_utc_gff():
    gff = GFFFile()
    gff.rootStructure = GFFStruct()
    root = gff.getRoot()
    root.add('Appearance_Type', 6, 'WORD')
    root.add('Portrait', 'po_hu_m_01_', 'ResRef')
    return gff


def _make_2da(columns, rows):
    t = TwoDAFile()
    t.columnLabels = list(columns)
    t.rows = [list(r) for r in rows]
    return t


class _FakeCreatureResources:
    def __init__(self, utc_gff):
        self._utc_gff = utc_gff
        self._tables = {
            'racialtypes': _make_2da(['Name', 'Label'], [['****', 'Human']]),
            'appearance': _make_2da(['STRING_REF', 'LABEL', 'MODELTYPE', 'RACE'], [['****', 'Human', 'F', 'c_badger']]),
        }

    def find_entry(self, resref, ext, source=None):
        ext_u = str(ext).upper()
        if ext_u == 'UTC':
            return SimpleNamespace(resref=resref, ext='UTC', name=resref + '.utc', key=(resref, 2027), source='module')
        return None

    def parse_entry(self, entry):
        if entry.ext.upper() == 'UTC':
            return self._utc_gff
        return b''

    def get_parsed_resource(self, resref, ext):
        if str(ext).upper() == '2DA':
            return self._tables.get(str(resref).lower())
        return None


def test_is_creature_entry():
    assert is_creature_entry(SimpleNamespace(ext='UTC'))
    assert is_creature_entry(SimpleNamespace(ext='bic'))
    assert not is_creature_entry(SimpleNamespace(ext='ARE'))
    assert not is_creature_entry(SimpleNamespace(ext='UTI'))
    assert not is_creature_entry(None)


def test_prepare_creature_payload_builds_payload_and_reports_progress():
    utc = _make_minimal_utc_gff()
    resources = _FakeCreatureResources(utc)
    entry = resources.find_entry('goblin01', 'UTC')
    progress = []

    payload = prepare_creature_payload(
        threading.Event(),
        entry,
        resources,
        progress_cb=lambda cur, tot, msg: progress.append((cur, tot, msg)),
    )

    assert isinstance(payload, CreatureLoadPayload)
    assert payload.parsed is utc
    assert isinstance(payload.twoda, TwoDAResolver)
    assert isinstance(payload.models, ModelLoader)
    assert isinstance(payload.textures, TileTextureCache)
    assert payload.portrait_resref == 'po_hu_m_01_'
    assert len(progress) >= 3


def test_prepare_creature_payload_cancels_promptly():
    utc = _make_minimal_utc_gff()
    resources = _FakeCreatureResources(utc)
    entry = resources.find_entry('goblin01', 'UTC')
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(CreatureLoadCancelled):
        prepare_creature_payload(cancel, entry, resources)


def test_twoda_resolver_thread_safe():
    utc = _make_minimal_utc_gff()
    resources = _FakeCreatureResources(utc)
    resolver = TwoDAResolver(resources)

    def worker(_i):
        opts = resolver.options('racialtypes')
        assert opts == [(0, '0: Human')]
        assert resolver.cell('appearance', 0, 'RACE') == 'c_badger'

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(24)))
