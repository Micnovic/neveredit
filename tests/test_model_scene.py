"""Headless tests for MDL to render-geometry conversion."""

import math

import numpy as np

from neveredit.modernui.model_loader import ModelLoader
from neveredit.modernui.model_scene import model_proxy, node_world_matrices, prepare_model
from neveredit.vendor.cleanmodels import parse
from neveredit.vendor.cleanmodels.types import (
    AnimMeshData, EmitterData, Face, MeshData, Model, Node, SkinData,
)

from test_model_loader import ASCII_MDL


def _parsed(text=ASCII_MDL):
    return parse(text).model


def test_prepare_model_transforms_vertices_and_keeps_uvs():
    prepared = prepare_model(_parsed())

    assert not prepared.is_empty
    assert prepared.triangle_count == 1
    mesh = prepared.meshes[0]
    assert mesh.texture == 'test_tex'
    assert mesh.vertices.shape == (3, 3)
    assert mesh.uvs.shape == (3, 2)
    assert np.allclose(mesh.vertices[0], (1.0, 2.0, 3.0))
    assert np.allclose(mesh.vertices[1], (11.0, 2.0, 3.0))
    assert np.allclose(mesh.vertices[2], (1.0, 12.0, 3.0))
    assert np.allclose(mesh.uvs, ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
    assert prepared.bounds == (1.0, 2.0, 3.0, 11.0, 12.0, 3.0)


def test_prepare_model_applies_parent_transforms():
    text = ASCII_MDL.replace(
        b'node trimesh testmesh\n  parent NULL',
        b'node dummy parent\n  parent NULL\n  position 10 0 0\nendnode\n'
        b'node trimesh testmesh\n  parent parent',
    ).replace(b'  position 1 2 3\n', b'')

    prepared = prepare_model(parse(text).model)

    assert len(prepared.meshes) == 1
    assert np.allclose(prepared.meshes[0].vertices[0], (10.0, 0.0, 0.0))


def test_prepare_model_applies_an_optional_root_transform():
    transform = np.identity(4, dtype=np.float32)
    transform[:3, 3] = (10.0, 20.0, 30.0)

    prepared = prepare_model(_parsed(), transform)

    assert np.allclose(prepared.meshes[0].vertices[0], (11.0, 22.0, 33.0))
    assert prepared.bounds == (11.0, 22.0, 33.0, 21.0, 32.0, 33.0)


def test_node_world_matrices_are_case_insensitive_and_accumulate_parents():
    model, node, _ = _synthetic_model()
    model.nodes[0].position = (10.0, 0.0, 0.0)
    node.name = 'Lbicep_g'
    node.position = (0.0, 2.0, 0.0)

    world = node_world_matrices(model)

    assert set(world) == {'root', 'lbicep_g'}
    assert np.allclose(world['root'][:3, 3], (10.0, 0.0, 0.0))
    assert np.allclose(world['lbicep_g'][:3, 3], (10.0, 2.0, 0.0))


def test_orientation_is_axis_angle_not_quaternion():
    model, node, _ = _synthetic_model()
    node.orientation = (0.0, 0.0, 1.0, math.pi / 2.0)

    vertices = prepare_model(model).meshes[0].vertices

    # A 90-degree rotation around Z sends +X to +Y. Reading the same values as
    # a quaternion treated ``0 0 1 pi/2`` as a tiny/invalid rotation instead.
    assert np.allclose(vertices[0], (0.0, 0.0, 0.0))
    assert np.allclose(vertices[1], (0.0, 1.0, 0.0), atol=1e-5)


def test_prepare_model_handles_empty_and_untextured_models():
    empty = prepare_model(None)
    assert empty.is_empty
    assert empty.bounds == (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    model = _parsed(ASCII_MDL.replace(b'  bitmap test_tex\n', b''))
    assert prepare_model(model).is_empty is True


def test_prepared_model_comes_from_loader():
    # Keep the loader/parser/geometry path wired together without game assets.
    from neveredit.modernui.model_loader import ModelLoader as Loader

    class Resources:
        def find_entry(self, resref, ext):
            return (resref, ext) if ext == 'MDL' else None

        def read_bytes(self, entry):
            return ASCII_MDL

    loader = Loader(Resources())
    prepared = prepare_model(loader.get('test'))

    assert prepared.triangle_count == 1


def _synthetic_model(smooth_group=0):
    model = Model()
    root = Node('root')
    root.parent = 'NULL'
    node = Node('mesh')
    node.parent = 'root'
    mesh = MeshData()
    mesh.verts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                  (1.0, 1.0, 0.0), (0.0, 1.0, 1.0)]
    mesh.faces = [
        Face(verts=[0, 1, 2], uvs=[0, 1, 2], smooth_group=smooth_group),
        Face(verts=[0, 2, 3], uvs=[0, 2, 3], smooth_group=smooth_group),
    ]
    mesh.tverts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                   (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
    mesh.bitmap = 'synthetic'
    node.mesh = mesh
    model.nodes = [root, node]
    return model, node, mesh


def test_corner_normals_respect_smooth_groups():
    model, _, _ = _synthetic_model(smooth_group=1)

    normals = prepare_model(model).meshes[0].normals

    # The two faces meet at an angle; a smooth group must blend the shared
    # corner normals instead of leaving both faces flat-shaded.
    assert not np.allclose(normals[0], (0.0, 0.0, 1.0))
    assert not np.allclose(normals[3], (0.0, 0.0, 1.0))
    assert np.allclose(np.linalg.norm(normals, axis=1), 1.0)


def test_emissive_colour_and_bounding_sphere():
    model, _, mesh = _synthetic_model()
    mesh.diffuse = (0.2, 0.3, 0.4)
    mesh.self_illum_color = (0.1, 0.0, 0.2)

    prepared = prepare_model(model)

    assert np.allclose(prepared.meshes[0].colour, (0.3, 0.3, 0.6))
    centre, radius = prepared.bounding_sphere
    assert np.allclose(centre, (0.5, 0.5, 0.5))
    assert radius > 0.0


def test_null_meshes_are_not_rendered():
    model, _, mesh = _synthetic_model()
    mesh.bitmap = 'null'
    mesh.diffuse = (0.9, 0.0, 0.0)

    assert prepare_model(model).is_empty is True


def test_ambient_contributes_to_material_colour():
    model, _, mesh = _synthetic_model()
    mesh.diffuse = (0.0, 0.0, 0.0)
    mesh.ambient = (0.2, 0.4, 0.0)

    prepared = prepare_model(model)

    assert np.allclose(prepared.meshes[0].colour, (0.2, 0.4, 0.0))


def test_skin_and_animmesh_metadata_and_fallback_vertices():
    model, node, mesh = _synthetic_model()
    node.skin = SkinData()
    node.anim_mesh = AnimMeshData()
    node.anim_mesh.anim_verts = [
        (5.0, 0.0, 0.0), (6.0, 0.0, 0.0),
        (6.0, 1.0, 0.0), (5.0, 1.0, 1.0),
    ]
    node.anim_mesh.anim_tverts = mesh.tverts
    mesh.verts = []
    mesh.tverts = []

    mesh_group = prepare_model(model).meshes[0]

    assert mesh_group.skinned is True
    assert mesh_group.animated is True
    assert np.allclose(mesh_group.vertices[0], (5.0, 0.0, 0.0))
    assert np.allclose(mesh_group.uvs[0], (0.0, 0.0))


def test_model_proxy_covers_hidden_meshes_and_effect_origins():
    model, _, mesh = _synthetic_model()
    mesh.bitmap = 'null'
    mesh.render = 0
    emitter = Node('spark')
    emitter.parent = 'root'
    emitter.position = (4.0, 0.0, 2.0)
    emitter.emitter = EmitterData()
    model.nodes.insert(1, emitter)

    proxy = model_proxy(model)

    assert prepare_model(model).is_empty is True
    assert proxy is not None
    # Authored placeholder mesh plus the emitter origin, padded to the
    # minimum editor width on the narrow axis.
    assert proxy.bounds == (0.0, -0.25, 0.0, 4.0, 1.25, 2.0)


def test_model_proxy_requires_an_effect_node():
    model, _, _ = _synthetic_model()

    assert model_proxy(model) is None
    assert model_proxy(None) is None
