"""Tests for Phase 6: skeletal skinning/animations and 3D particle/VFX emitters."""

import math
import numpy as np

from neveredit.modernui.model_animation import (
    EmitterSpec,
    animated_node_world_matrices,
    compute_bind_inverse_matrices,
    extract_model_emitters,
    find_idle_animation,
    sample_float_keys,
    sample_orientation_keys,
    sample_position_keys,
    simulate_emitter_particles,
    skin_mesh_vertices,
)
from neveredit.modernui.model_scene import prepare_model
from neveredit.vendor.cleanmodels.types import (
    Animation,
    AnimNode,
    EmitterData,
    MeshData,
    Model,
    Node,
    SkinData,
)


def _make_articulated_model():
    model = Model()
    model.name = 'hero'
    root = Node('root', '')
    root.position = (0.0, 0.0, 0.0)
    root.orientation = (0.0, 0.0, 1.0, 0.0)

    arm = Node('arm', 'root')
    arm.position = (1.0, 0.0, 0.0)
    arm.orientation = (0.0, 0.0, 1.0, 0.0)

    skin_node = Node('body', 'root')
    skin_node.position = (0.0, 0.0, 0.0)
    skin_node.orientation = (0.0, 0.0, 1.0, 0.0)
    from neveredit.vendor.cleanmodels.types import Face
    mesh = MeshData()
    mesh.verts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0)]
    mesh.tverts = [(0.0, 0.0, 0.0)]
    mesh.faces = [Face(verts=(0, 1, 2), uvs=(0, 0, 0), material=0)]
    mesh.render = 1
    mesh.alpha = 1.0
    mesh.bitmap = 'hero_skin'
    skin_node.mesh = mesh
    skin = SkinData()
    skin.weights = [
        [('root', 1.0)],
        [('root', 0.5), ('arm', 0.5)],
        [('arm', 1.0)],
    ]
    skin_node.skin = skin

    em_node = Node('torch_fx', 'root')
    em_node.position = (0.0, 0.0, 2.0)
    em = EmitterData()
    em.birthrate = 10.0
    em.lifeexp = 2.0
    em.velocity = 1.5
    em.grav = 0.5
    em.sizestart = 0.2
    em.sizemid = 0.6
    em.sizeend = 0.1
    em.colorstart = (1.0, 0.8, 0.2)
    em.colormid = (1.0, 0.4, 0.1)
    em.colorend = (0.2, 0.1, 0.1)
    em.alphastart = 1.0
    em.alphamid = 0.5
    em.alphaend = 0.0
    em.blend = 'Lighten'
    em_node.emitter = em

    model.nodes = [root, arm, skin_node, em_node]

    anim = Animation(name='pause1', length=2.0)
    a_arm = AnimNode('arm', 'root')
    a_arm.position_keys = [
        (0.0, (1.0, 0.0, 0.0)),
        (1.0, (3.0, 0.0, 0.0)),
        (2.0, (1.0, 0.0, 0.0)),
    ]
    a_arm.orientation_keys = [
        (0.0, (0.0, 0.0, 1.0, 0.0)),
        (1.0, (0.0, 0.0, 1.0, math.pi / 2.0)),
    ]
    a_arm.float_keys = {'scale': [(0.0, 1.0), (1.0, 2.0)]}
    anim.nodes = [a_arm]
    model.animations = [anim]
    return model, anim


def test_keyframe_sampling_and_animated_pose():
    pos = sample_position_keys([(0.0, (0.0, 0.0, 0.0)), (1.0, (2.0, 4.0, 6.0))], 0.5)
    assert np.allclose(pos, [1.0, 2.0, 3.0], atol=1e-5)

    rot = sample_orientation_keys([(0.0, (0.0, 0.0, 1.0, 0.0)), (1.0, (0.0, 0.0, 1.0, math.pi / 2.0))], 1.0)
    # 90 deg around Z maps (1, 0, 0) -> (0, 1, 0)
    rotated = rot @ np.array([1.0, 0.0, 0.0], dtype=np.float32)
    assert np.allclose(rotated, [0.0, 1.0, 0.0], atol=1e-4)

    assert abs(sample_float_keys([(0.0, 1.0), (1.0, 3.0)], 0.5) - 2.0) < 1e-5

    model, anim = _make_articulated_model()
    assert find_idle_animation(model) is anim
    worlds = animated_node_world_matrices(model, anim=anim, time_sec=0.5)
    assert np.allclose(worlds['arm'][:3, 3], [2.0, 0.0, 0.0], atol=1e-4)


def test_linear_blend_skinning_and_prepare_model():
    model, anim = _make_articulated_model()
    # Simplify arm animation to pure translation (+2 on X) at t=1.0 for exact assertion
    anim.nodes[0].orientation_keys = []
    anim.nodes[0].float_keys = {}

    bind_invs = compute_bind_inverse_matrices(model)
    worlds = animated_node_world_matrices(model, anim=anim, time_sec=1.0)

    verts = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0]], dtype=np.float32)
    norms = np.array([[0.0, 0.0, 1.0]] * 3, dtype=np.float32)
    weights = [[('root', 1.0)], [('root', 0.5), ('arm', 0.5)], [('arm', 1.0)]]
    out_v, out_n = skin_mesh_vertices(
        verts, norms, weights, np.identity(4, dtype=np.float32), worlds, bind_invs,
    )
    # v0: 100% root -> unchanged (0, 0, 0)
    assert np.allclose(out_v[0], [0.0, 0.0, 0.0], atol=1e-4)
    # v1: 50% root + 50% arm (+2 X) -> shifted by +1 X -> (2, 0, 0)
    assert np.allclose(out_v[1], [2.0, 0.0, 0.0], atol=1e-4)
    # v2: 100% arm (+2 X) -> shifted by +2 X -> (3, 1, 0)
    assert np.allclose(out_v[2], [3.0, 1.0, 0.0], atol=1e-4)

    prepared = prepare_model(model, anim=anim, time_sec=1.0)
    assert len(prepared.meshes) == 1
    assert len(prepared.emitters) == 1
    assert np.allclose(prepared.meshes[0].vertices[2], [3.0, 1.0, 0.0], atol=1e-4)


def test_emitter_extraction_and_particle_simulation():
    model, _ = _make_articulated_model()
    emitters = extract_model_emitters(model)
    assert len(emitters) == 1
    spec = emitters[0]
    assert spec.position == (0.0, 0.0, 2.0)
    assert spec.blend == 'Lighten'

    p_t0 = simulate_emitter_particles(spec, anim_time=0.0)
    p_t1 = simulate_emitter_particles(spec, anim_time=0.5)
    assert len(p_t0) == 20  # birthrate(10) * lifeexp(2)
    assert len(p_t1) == 20
    # Particles move between t=0.0 and t=0.5
    assert p_t0[0][:3] != p_t1[0][:3]
    # Sizes and alphas stay within valid bounds
    for _, _, _, size, r, g, b, alpha in p_t1:
        assert 0.05 <= size <= 0.65
        assert 0.0 <= alpha <= 1.0
        assert 0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0
