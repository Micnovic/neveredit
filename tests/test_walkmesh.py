"""Tests for BioWare ASCII walkmesh parsing and world-space tile assembly."""

from neveredit.file.WalkmeshFile import build_area_walkmesh, parse_walkmesh_text
from neveredit.modernui.area_map_model import AreaMapModel, TileCell


SAMPLE_WOK = """
beginwalkmeshgeom ttr01_a01_01
node aabb ttr01_a01_01
  verts 4
    -5.0 -5.0 0.0
     5.0 -5.0 0.0
     5.0  5.0 0.0
    -5.0  5.0 0.0
  faces 2
    0 1 2 0 1 2 3
    0 2 3 0 1 2 7
endnode
endwalkmeshgeom ttr01_a01_01
"""


class _FakeEntry:
    def __init__(self, data):
        self.data = data


class _FakeResources:
    def __init__(self, mapping):
        self.mapping = mapping

    def find_entry(self, resref, ext):
        key = (resref.lower(), ext.upper())
        return _FakeEntry(self.mapping[key]) if key in self.mapping else None

    def read_bytes(self, entry):
        return entry.data


def test_parse_walkmesh_text_materials():
    wm = parse_walkmesh_text(SAMPLE_WOK, name='ttr01_a01_01')
    assert len(wm.triangles) == 2
    assert wm.triangles[0].material_id == 3
    assert wm.triangles[0].walkable is True
    assert wm.triangles[1].material_id == 7
    assert wm.triangles[1].walkable is False


def test_build_area_walkmesh_transform():
    model = AreaMapModel(
        name='Test',
        width=1,
        height=1,
        tiles=[TileCell(tile_id=0, orientation=1, height=2, model_resref='ttr01_a01_01')],
    )
    res = _FakeResources({('ttr01_a01_01', 'WOK'): SAMPLE_WOK.encode('latin1')})
    tris = build_area_walkmesh(model, res)
    assert len(tris) == 2
    # Tile (0,0) center is (5, 5), height 2 -> z = 10.0
    # Orientation 1 rotates (-5, -5) -> (5, -5) -> world (10, 0, 10)
    assert tris[0].v0 == (10.0, 0.0, 10.0)
