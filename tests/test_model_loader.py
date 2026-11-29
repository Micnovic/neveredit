"""Headless tests for the MDL loader."""

from neveredit.modernui.model_loader import ModelLoader

ASCII_MDL = b'''newmodel test
classification Other
setanimationscale 1.0
beginmodelgeom test
node trimesh testmesh
  parent NULL
  position 1 2 3
  orientation 0 0 0 1
  scale 1
  verts 3
    0 0 0
    10 0 0
    0 10 0
  faces 1
    0 1 2 0 0 1 2 0
  tverts 3
    0 0 0
    1 0 0
    0 1 0
  bitmap test_tex
endnode
endmodelgeom test
donemodel
'''


class FakeResources:
    def __init__(self, data=None):
        self.data = data
        self.reads = 0

    def find_entry(self, resref, ext):
        if self.data is None or ext != 'MDL':
            return None
        return (resref, ext)

    def read_bytes(self, entry):
        self.reads += 1
        return self.data


def test_loader_parses_ascii_mdl_and_caches_result():
    resources = FakeResources(ASCII_MDL)
    loader = ModelLoader(resources)

    first = loader.get('TEST')
    second = loader.get('test')

    assert first is second
    assert first is not None
    assert first.name == 'test'
    assert len(first.nodes) == 1
    assert first.nodes[0].mesh.bitmap == 'test_tex'
    assert resources.reads == 1


def test_loader_returns_none_for_missing_model():
    assert ModelLoader(FakeResources()).get('missing') is None


def test_loader_returns_none_for_broken_model():
    loader = ModelLoader(FakeResources(b'not an mdl'))

    assert loader.get('broken') is None
    # Failures are cached too, so a bad model does not get parsed every frame.
    assert loader.get('broken') is None
