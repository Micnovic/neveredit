"""wx-free skeletal animation evaluator, linear-blend skinning, and particle/VFX simulation."""

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from neveredit.vendor.cleanmodels.compiler_tree import resolve_geom_tree
from neveredit.vendor.cleanmodels.vec import rotation_matrix


# ----------------------------------------------------------------------
# Quaternion / Keyframe Interpolation
# ----------------------------------------------------------------------

def _axis_angle_to_quat(orientation) -> np.ndarray:
    """Convert NWN axis-angle ``(ax, ay, az, angle)`` to unit quaternion ``(x, y, z, w)``."""
    ax, ay, az, angle = (float(orientation[0]), float(orientation[1]), float(orientation[2]), float(orientation[3]))
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    if norm < 1e-8 or abs(angle) < 1e-8:
        return np.array((0.0, 0.0, 0.0, 1.0), dtype=np.float64)
    half = angle * 0.5
    s = math.sin(half) / norm
    return np.array((ax * s, ay * s, az * s, math.cos(half)), dtype=np.float64)


def _quat_slerp(q0: np.ndarray, q1: np.ndarray, alpha: float) -> np.ndarray:
    dot = float(np.dot(q0, q1))
    if dot < 0.0:
        q1 = -q1
        dot = -dot
    if dot > 0.9995:
        res = q0 + alpha * (q1 - q0)
        n = float(np.linalg.norm(res))
        return res / n if n > 1e-8 else np.array((0.0, 0.0, 0.0, 1.0), dtype=np.float64)
    theta_0 = math.acos(max(-1.0, min(1.0, dot)))
    sin_0 = math.sin(theta_0)
    s0 = math.sin((1.0 - alpha) * theta_0) / sin_0
    s1 = math.sin(alpha * theta_0) / sin_0
    return s0 * q0 + s1 * q1


def _quat_to_mat3(q: np.ndarray) -> np.ndarray:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array((
        (1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)),
        (2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)),
        (2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)),
    ), dtype=np.float32)


def _bracket_keys(keys, t: float):
    if not keys:
        return None, None, 0.0
    if len(keys) == 1 or t <= float(keys[0][0]):
        return keys[0], keys[0], 0.0
    if t >= float(keys[-1][0]):
        return keys[-1], keys[-1], 0.0
    for i in range(len(keys) - 1):
        t0 = float(keys[i][0])
        t1 = float(keys[i + 1][0])
        if t0 <= t <= t1:
            span = t1 - t0
            alpha = (t - t0) / span if span > 1e-8 else 0.0
            return keys[i], keys[i + 1], alpha
    return keys[-1], keys[-1], 0.0


def sample_position_keys(keys, t: float) -> Optional[np.ndarray]:
    k0, k1, alpha = _bracket_keys(keys, t)
    if k0 is None:
        return None
    p0 = np.asarray(k0[1][:3], dtype=np.float32)
    p1 = np.asarray(k1[1][:3], dtype=np.float32)
    return p0 + float(alpha) * (p1 - p0)


def sample_orientation_keys(keys, t: float) -> Optional[np.ndarray]:
    k0, k1, alpha = _bracket_keys(keys, t)
    if k0 is None:
        return None
    q0 = _axis_angle_to_quat(k0[1])
    q1 = _axis_angle_to_quat(k1[1])
    q = _quat_slerp(q0, q1, float(alpha))
    return _quat_to_mat3(q)


def sample_float_keys(keys, t: float, default: float = 1.0) -> float:
    k0, k1, alpha = _bracket_keys(keys, t)
    if k0 is None:
        return float(default)
    v0 = float(k0[1])
    v1 = float(k1[1])
    return v0 + float(alpha) * (v1 - v0)


# ----------------------------------------------------------------------
# Skeletal Animation & Linear-Blend Skinning
# ----------------------------------------------------------------------

def find_idle_animation(model, preferred=('pause1', 'cpause1', 'default', 'idle')):
    """Return the preferred idle animation from *model*, or the first non-empty animation."""
    anims = list(getattr(model, 'animations', ()) or ())
    if not anims:
        return None
    by_name = {str(getattr(a, 'name', '') or '').strip().casefold(): a for a in anims}
    for name in preferred:
        if name in by_name:
            return by_name[name]
    for a in anims:
        if float(getattr(a, 'length', 0.0) or 0.0) > 0.0 and getattr(a, 'nodes', None):
            return a
    return anims[0]


def _local_node_matrix(node, anim_node=None, t: float = 0.0) -> np.ndarray:
    matrix = np.identity(4, dtype=np.float32)
    pos = None
    rot3 = None
    scale = float(getattr(node, 'scale', 1.0) or 1.0)

    if anim_node is not None:
        if getattr(anim_node, 'position_keys', None):
            pos = sample_position_keys(anim_node.position_keys, t)
        if getattr(anim_node, 'orientation_keys', None):
            rot3 = sample_orientation_keys(anim_node.orientation_keys, t)
        skeys = (getattr(anim_node, 'float_keys', None) or {}).get('scale')
        if skeys:
            scale = sample_float_keys(skeys, t, default=scale)

    if pos is None:
        pos = np.asarray(getattr(node, 'position', (0.0, 0.0, 0.0)), dtype=np.float32)
    if pos.shape == (3,):
        matrix[:3, 3] = pos

    if rot3 is None:
        orientation = tuple(float(v) for v in (getattr(node, 'orientation', None) or (0.0, 0.0, 1.0, 0.0))[:4])
        rotation = rotation_matrix(list(orientation))
        if rotation is not None:
            rot3 = np.asarray(rotation, dtype=np.float32).reshape(3, 3)
        else:
            rot3 = np.identity(3, dtype=np.float32)
    matrix[:3, :3] = rot3 * scale
    return matrix


def animated_node_world_matrices(model, anim=None, time_sec: float = 0.0) -> Dict[str, np.ndarray]:
    """Compute ``{casefold(node_name): 4x4 world matrix}`` at *time_sec* for *anim*."""
    world: Dict[str, np.ndarray] = {}
    if model is None:
        return world

    anim_map = {}
    t = 0.0
    if anim is not None:
        length = float(getattr(anim, 'length', 0.0) or 0.0)
        t = (float(time_sec) % length) if length > 1e-6 else 0.0
        for anode in (getattr(anim, 'nodes', ()) or ()):
            aname = str(getattr(anode, 'name', '') or '').strip().casefold()
            if aname:
                anim_map[aname] = anode

    nodes = list(getattr(model, 'nodes', ()) or ())
    parents, children = resolve_geom_tree(nodes)
    roots = [n for n in nodes if n is not None and n not in parents]
    seen = set()

    def visit(node, parent_mat):
        if node is None or node in seen:
            return
        seen.add(node)
        name = str(getattr(node, 'name', '') or '').strip().casefold()
        local_mat = _local_node_matrix(node, anim_map.get(name), t)
        mat = parent_mat @ local_mat
        if name:
            world.setdefault(name, mat)
        for child in children.get(node, ()):
            visit(child, mat)

    ident = np.identity(4, dtype=np.float32)
    for root in roots:
        visit(root, ident)
    for node in nodes:
        if node is not None and node not in seen:
            visit(node, ident)
    return world


def compute_bind_inverse_matrices(model) -> Dict[str, np.ndarray]:
    """Return ``{casefold(node_name): 4x4 inverse bind world matrix}``."""
    bind = animated_node_world_matrices(model, anim=None, time_sec=0.0)
    inverses: Dict[str, np.ndarray] = {}
    for name, mat in bind.items():
        try:
            inverses[name] = np.linalg.inv(mat).astype(np.float32)
        except np.linalg.LinAlgError:
            inverses[name] = np.identity(4, dtype=np.float32)
    return inverses


def skin_mesh_vertices(
    vertices: np.ndarray,
    normals: np.ndarray,
    skin_weights: Sequence,
    bind_world_matrix: np.ndarray,
    bone_world_matrices: Dict[str, np.ndarray],
    bind_inv_matrices: Dict[str, np.ndarray],
) -> Tuple[np.ndarray, np.ndarray]:
    """Apply linear-blend skinning (LBS) to *vertices* and *normals*."""
    verts = np.asarray(vertices, dtype=np.float32)
    norms = np.asarray(normals, dtype=np.float32)
    n = verts.shape[0]
    if n == 0:
        return verts, norms

    out_v = np.zeros_like(verts, dtype=np.float32)
    out_n = np.zeros_like(norms, dtype=np.float32)
    bind_rot = bind_world_matrix[:3, :3]

    for i in range(n):
        v_local = verts[i]
        n_local = norms[i] if i < norms.shape[0] else np.array((0.0, 0.0, 1.0), dtype=np.float32)
        # Vertex in bind-pose model space
        v_bind = bind_world_matrix[:3, :3] @ v_local + bind_world_matrix[:3, 3]
        n_bind = bind_rot @ n_local

        weights = skin_weights[i] if i < len(skin_weights) else ()
        total_w = 0.0
        acc_v = np.zeros(3, dtype=np.float32)
        acc_n = np.zeros(3, dtype=np.float32)
        for bone_name, w in (weights or ()):
            wf = float(w)
            if wf <= 1e-6:
                continue
            key = str(bone_name or '').strip().casefold()
            b_cur = bone_world_matrices.get(key)
            b_inv = bind_inv_matrices.get(key)
            if b_cur is None or b_inv is None:
                continue
            delta = b_cur @ b_inv
            acc_v += wf * (delta[:3, :3] @ v_bind + delta[:3, 3])
            acc_n += wf * (delta[:3, :3] @ n_bind)
            total_w += wf

        if total_w > 1e-6:
            out_v[i] = acc_v / total_w
            nl = float(np.linalg.norm(acc_n))
            out_n[i] = (acc_n / nl) if nl > 1e-8 else n_bind
        else:
            out_v[i] = v_bind
            nl = float(np.linalg.norm(n_bind))
            out_n[i] = (n_bind / nl) if nl > 1e-8 else np.array((0.0, 0.0, 1.0), dtype=np.float32)

    return out_v, out_n


# ----------------------------------------------------------------------
# Particle / VFX Emitters
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class EmitterSpec:
    """Immutable world-space description of one NWN MDL particle emitter."""

    position: Tuple[float, float, float]
    birthrate: float = 8.0
    lifeexp: float = 2.0
    velocity: float = 1.2
    randvel: float = 0.3
    grav: float = 0.0
    spread: float = 0.6
    xsize: float = 0.2
    ysize: float = 0.2
    sizestart: float = 0.25
    sizemid: float = 0.40
    sizeend: float = 0.05
    alphastart: float = 0.85
    alphamid: float = 0.60
    alphaend: float = 0.0
    colorstart: Tuple[float, float, float] = (1.0, 0.85, 0.45)
    colormid: Tuple[float, float, float] = (1.0, 0.45, 0.15)
    colorend: Tuple[float, float, float] = (0.35, 0.15, 0.10)
    texture: Optional[str] = None
    blend: str = 'Lighten'


def _emitter_float(emitter, name: str, default: float) -> float:
    val = getattr(emitter, name, None)
    if val is None:
        return float(default)
    try:
        return float(val)
    except (TypeError, ValueError):
        return float(default)


def _emitter_color(emitter, name: str, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    val = getattr(emitter, name, None)
    if val is None or len(val) < 3:
        return default
    return (float(val[0]), float(val[1]), float(val[2]))


def extract_model_emitters(model, transform=None) -> List[EmitterSpec]:
    """Extract all particle emitter nodes from *model* into :class:`EmitterSpec` list."""
    if model is None:
        return []
    root_mat = np.identity(4, dtype=np.float32) if transform is None else np.asarray(transform, dtype=np.float32)
    nodes = list(getattr(model, 'nodes', ()) or ())
    parents, children = resolve_geom_tree(nodes)
    roots = [n for n in nodes if n is not None and n not in parents]
    seen = set()
    emitters: List[EmitterSpec] = []

    def visit(node, parent_mat):
        if node is None or node in seen:
            return
        seen.add(node)
        mat = parent_mat @ _local_node_matrix(node)
        em = getattr(node, 'emitter', None)
        if em is not None:
            tex = str(getattr(em, 'texture', '') or '').strip().casefold() or None
            if tex and '.' in tex:
                tex = tex.rsplit('.', 1)[0]
            emitters.append(EmitterSpec(
                position=(float(mat[0, 3]), float(mat[1, 3]), float(mat[2, 3])),
                birthrate=max(1.0, _emitter_float(em, 'birthrate', 8.0)),
                lifeexp=max(0.2, _emitter_float(em, 'lifeexp', 2.0)),
                velocity=_emitter_float(em, 'velocity', 1.2),
                randvel=_emitter_float(em, 'randvel', 0.3),
                grav=_emitter_float(em, 'grav', 0.0),
                spread=_emitter_float(em, 'spread', 0.6),
                xsize=_emitter_float(em, 'xsize', 0.2),
                ysize=_emitter_float(em, 'ysize', 0.2),
                sizestart=max(0.02, _emitter_float(em, 'sizestart', 0.25)),
                sizemid=max(0.02, _emitter_float(em, 'sizemid', 0.40)),
                sizeend=max(0.01, _emitter_float(em, 'sizeend', 0.05)),
                alphastart=max(0.0, min(1.0, _emitter_float(em, 'alphastart', 0.85))),
                alphamid=max(0.0, min(1.0, _emitter_float(em, 'alphamid', 0.60))),
                alphaend=max(0.0, min(1.0, _emitter_float(em, 'alphaend', 0.0))),
                colorstart=_emitter_color(em, 'colorstart', (1.0, 0.85, 0.45)),
                colormid=_emitter_color(em, 'colormid', (1.0, 0.45, 0.15)),
                colorend=_emitter_color(em, 'colorend', (0.35, 0.15, 0.10)),
                texture=tex,
                blend=str(getattr(em, 'blend', 'Lighten') or 'Lighten'),
            ))
        for child in children.get(node, ()):
            visit(child, mat)

    for r in roots:
        visit(r, root_mat)
    for n in nodes:
        if n is not None and n not in seen:
            visit(n, root_mat)
    return emitters


def _interp3(a: float, b: float, c: float, frac: float) -> float:
    if frac < 0.5:
        u = frac * 2.0
        return a + (b - a) * u
    u = (frac - 0.5) * 2.0
    return b + (c - b) * u


def simulate_emitter_particles(
    spec: EmitterSpec,
    anim_time: float = 0.0,
    max_particles: int = 48,
) -> List[Tuple[float, float, float, float, float, float, float, float]]:
    """Deterministic stateless particle evaluation at *anim_time*.

    Returns ``[(px, py, pz, size, r, g, b, alpha), ...]`` in model space.
    """
    life = max(0.2, float(spec.lifeexp))
    count = max(1, min(int(max_particles), int(round(spec.birthrate * life))))
    ox, oy, oz = spec.position
    t = float(anim_time or 0.0)
    out = []
    for i in range(count):
        phase = (i / float(count)) * life
        age = (t + phase) % life
        frac = age / life
        # Deterministic per-particle hash in [-1, 1]
        h1 = (((i * 73856093 + 17) & 0xFFFF) / 32767.5) - 1.0
        h2 = (((i * 19349663 + 31) & 0xFFFF) / 32767.5) - 1.0
        h3 = (((i * 83492791 + 47) & 0xFFFF) / 32767.5) - 1.0

        sx = h1 * spec.xsize * 0.5
        sy = h2 * spec.ysize * 0.5
        vel = spec.velocity + h3 * spec.randvel
        vx = h1 * spec.spread * abs(vel)
        vy = h2 * spec.spread * abs(vel)
        vz = vel

        px = ox + sx + vx * age
        py = oy + sy + vy * age
        pz = oz + vz * age - 0.5 * spec.grav * age * age

        size = _interp3(spec.sizestart, spec.sizemid, spec.sizeend, frac)
        alpha = _interp3(spec.alphastart, spec.alphamid, spec.alphaend, frac)
        r = _interp3(spec.colorstart[0], spec.colormid[0], spec.colorend[0], frac)
        g = _interp3(spec.colorstart[1], spec.colormid[1], spec.colorend[1], frac)
        b = _interp3(spec.colorstart[2], spec.colormid[2], spec.colorend[2], frac)
        out.append((px, py, pz, size, r, g, b, alpha))
    return out
