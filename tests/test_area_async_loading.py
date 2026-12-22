"""Tests for thread-safe resource/cache access and background area loading."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PIL import Image

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_loader import (
    AreaLoadCancelled,
    AreaLoadPayload,
    is_area_entry,
    prepare_area_payload,
)
from neveredit.modernui.gl_renderer import GLRenderer
from neveredit.modernui.model_loader import ModelLoader
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.tile_textures import TileTextureCache


def _make_minimal_are_gff(width=2, height=2, tileset='tcn01'):
    gff = GFFFile()
    gff.rootStructure = GFFStruct()
    root = gff.getRoot()
    root.add('Width', width, 'INT')
    root.add('Height', height, 'INT')
    root.add('Tileset', tileset, 'ResRef')
    root.add('Tile_List', [], 'List')
    return gff


def _make_tga_bytes(color=(120, 180, 220)):
    buf = io.BytesIO()
    img = Image.new('RGB', (4, 4), color)
    img.save(buf, format='TGA')
    return buf.getvalue()


class _FakeResources:
    """Minimal thread-safe fake ResourceLibrary for area preloader tests."""

    def __init__(self, are_gff, tga_bytes=None):
        self._are_gff = are_gff
        self._tga_bytes = tga_bytes or _make_tga_bytes()
        self.read_count = 0
        self._lock = threading.Lock()
        self.workspace = None

    def find_entry(self, resref, ext, source=None):
        ext_u = str(ext).upper()
        if ext_u == 'ARE':
            return SimpleNamespace(resref=resref, ext='ARE', name=resref + '.are', key=(resref, 2012), source='module')
        if ext_u == 'TGA':
            return SimpleNamespace(resref=resref, ext='TGA', name=resref + '.tga', key=(resref, 3), source='game')
        return None

    def read_bytes(self, entry):
        with self._lock:
            self.read_count += 1
        if entry.ext.upper() == 'TGA':
            return self._tga_bytes
        return b''

    def parse_entry(self, entry):
        ext_u = entry.ext.upper()
        if ext_u == 'ARE':
            return self._are_gff
        if ext_u == 'TGA':
            img = Image.open(io.BytesIO(self._tga_bytes))
            img.load()
            return img
        return b''

    def get_tileset(self, resref):
        return None

    def get_parsed_resource(self, resref, ext):
        entry = self.find_entry(resref, ext)
        return self.parse_entry(entry) if entry is not None else None


def test_is_area_entry():
    assert is_area_entry(SimpleNamespace(ext='ARE'))
    assert is_area_entry(SimpleNamespace(ext='git'))
    assert not is_area_entry(SimpleNamespace(ext='GIC'))
    assert not is_area_entry(SimpleNamespace(ext='NSS'))
    assert not is_area_entry(None)


def test_prepare_area_payload_builds_payload_and_reports_progress():
    are = _make_minimal_are_gff()
    resources = _FakeResources(are)
    entry = resources.find_entry('area001', 'ARE')
    progress_calls = []

    payload = prepare_area_payload(
        threading.Event(),
        entry,
        resources,
        progress_cb=lambda cur, tot, msg: progress_calls.append((cur, tot, msg)),
    )

    assert isinstance(payload, AreaLoadPayload)
    assert payload.are_gff is are
    assert payload.area_model is not None
    assert payload.scene is not None
    assert payload.tileset_catalog is not None
    assert isinstance(payload.models, ModelLoader)
    assert isinstance(payload.textures, TileTextureCache)
    assert len(progress_calls) >= 2


def test_prepare_area_payload_cancels_promptly():
    are = _make_minimal_are_gff()
    resources = _FakeResources(are)
    entry = resources.find_entry('area001', 'ARE')
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(AreaLoadCancelled):
        prepare_area_payload(cancel, entry, resources)


def test_concurrent_reads_on_library_models_and_textures():
    lib = ResourceLibrary()
    are = _make_minimal_are_gff()
    fake_res = _FakeResources(are)
    models = ModelLoader(fake_res)
    textures = TileTextureCache(fake_res)

    dummy_entry = SimpleNamespace(
        source='game',
        key=('test', 3),
        reader=lambda: b'hello-bytes',
    )

    def worker(i):
        assert lib.read_bytes(dummy_entry) == b'hello-bytes'
        prep = models.get_prepared('missing_model_{}'.format(i % 3))
        assert prep.is_empty
        img = textures.get('tile_tex_{}'.format(i % 3), allow_blank=True)
        assert isinstance(img, Image.Image)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(30)))


def test_gl_renderer_uses_model_loader_get_prepared():
    calls = []

    class _TrackingLoader(ModelLoader):
        def get_prepared(self, resref):
            calls.append(resref)
            return super().get_prepared(resref)

    loader = _TrackingLoader(None)
    renderer = GLRenderer(TileTextureCache(None), loader)
    assert renderer._uploaded_model('nonexistent') is None
    assert calls == ['nonexistent']


def test_release_mouse_capture_for_descendant_and_unrelated(monkeypatch):
    import wx
    from neveredit.modernui.viewers import release_mouse_capture_for

    class _FakeWin:
        def __init__(self, parent=None, captures=0):
            self._parent = parent
            self._captures = captures
            self.release_calls = 0

        def GetParent(self):
            return self._parent

        def HasCapture(self):
            return self._captures > 0

        def ReleaseMouse(self):
            self._captures -= 1
            self.release_calls += 1

    root = _FakeWin()
    child = _FakeWin(parent=root, captures=2)
    other = _FakeWin(parent=None, captures=1)

    monkeypatch.setattr(wx.Window, 'GetCapture', staticmethod(lambda: child))
    assert release_mouse_capture_for(root) is True
    assert child.release_calls == 2
    assert not child.HasCapture()

    monkeypatch.setattr(wx.Window, 'GetCapture', staticmethod(lambda: other))
    assert release_mouse_capture_for(root) is False
    assert other.release_calls == 0
    assert other.HasCapture()

