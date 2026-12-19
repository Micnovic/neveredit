"""Convert parsed NWN models into wx/GL-free render geometry.

The input is a :class:`neveredit.vendor.cleanmodels.types.Model`; the output is
plain NumPy arrays grouped by texture/material.  Keeping this step independent
of OpenGL makes the geometry construction testable headlessly and lets the
renderer upload each model once and draw many instances.
"""

import copy
import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from neveredit.vendor.cleanmodels.compiler_normals import generate_normals
from neveredit.vendor.cleanmodels.compiler_tree import resolve_geom_tree
from neveredit.vendor.cleanmodels.vec import rotation_matrix

Vec3 = Tuple[float, float, float]
Bounds = Tuple[float, float, float, float, float, float]

# Minimal editor proxy size for effects with little or no authored geometry.
PROXY_MIN_WIDTH = 1.5
PROXY_MIN_HEIGHT = 2.0


@dataclass
class ModelMesh:
    """One drawable material group of a model."""

    vertices: np.ndarray          # float32, shape (n, 3), model space
    normals: np.ndarray           # float32, shape (n, 3)
    uvs: np.ndarray               # float32, shape (n, 2)
    indices: np.ndarray           # uint32, shape (3 * triangles,)
    colour: Vec3 = (1.0, 1.0, 1.0)  # diffuse + self-illumination, clamped
    texture: Optional[str] = None
    alpha: float = 1.0
    skinned: bool = False
    animated: bool = False


@dataclass
class PreparedModel:
    """Geometry and bounds for one MDL resource."""

    meshes: List[ModelMesh] = field(default_factory=list)
    bounds: Bounds = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    emitters: List[object] = field(default_factory=list)

    @property
    def is_empty(self):
        return not self.meshes

    @property
    def triangle_count(self):
        return sum(len(mesh.indices) // 3 for mesh in self.meshes)

    @property
    def bounding_sphere(self):
        """Return ``(centre, radius)`` for conservative frustum culling."""
        lower = np.asarray(self.bounds[:3], dtype=np.float64)
        upper = np.asarray(self.bounds[3:], dtype=np.float64)
        centre = (lower + upper) * 0.5
        return tuple(float(value) for value in centre), float(np.linalg.norm(upper - centre))


@dataclass(frozen=True)
class ModelProxy:
    """Approximate AABB for an effect-only MDL, in model space.

    Particle emitters have no triangles to draw, so the editor shows a
    translucent box instead. The bounds come from every authored mesh vertex
    (including hidden placeholders) and from emitter/light node origins.
    """

    bounds: Bounds

    @property
    def centre(self):
        lower = np.asarray(self.bounds[:3], dtype=np.float64)
        upper = np.asarray(self.bounds[3:], dtype=np.float64)
        return tuple(float(value) for value in (lower + upper) * 0.5)

    @property
    def radius(self):
        lower = np.asarray(self.bounds[:3], dtype=np.float64)
        upper = np.asarray(self.bounds[3:], dtype=np.float64)
        return float(np.linalg.norm(upper - (lower + upper) * 0.5))


def _pad_proxy_bounds(bounds):
    """Widen tiny effect bounds so their editor volume stays visible."""
    lower = np.asarray(bounds[:3], dtype=np.float64)
    upper = np.asarray(bounds[3:], dtype=np.float64)
    for axis, minimum in enumerate((PROXY_MIN_WIDTH, PROXY_MIN_WIDTH, PROXY_MIN_HEIGHT)):
        span = upper[axis] - lower[axis]
        if span >= minimum:
            continue
        if axis == 2:
            # Effects sit on the ground; grow upward, not into the floor.
            upper[axis] = lower[axis] + minimum
        else:
            centre = (lower[axis] + upper[axis]) * 0.5
            lower[axis] = centre - minimum * 0.5
            upper[axis] = centre + minimum * 0.5
    return tuple(float(value) for value in (*lower, *upper))


def model_proxy(model):
    """Return a :class:`ModelProxy` for an emitter/light-only *model*.

    ``None`` means there is no effect content to proxy: the caller keeps its
    normal marker fallback. Models with drawable triangles are also described,
    but callers only need the proxy when :func:`prepare_model` is empty.
    """
    if model is None:
        return None
    roots = list(getattr(model, 'nodes', ()) or ())
    parents, children = resolve_geom_tree(roots)
    roots = [node for node in roots if node is not None and node not in parents]

    lower = np.array((float('inf'),) * 3, dtype=np.float64)
    upper = np.array((float('-inf'),) * 3, dtype=np.float64)
    seen = set()
    has_effect = False
    has_extent = False

    def add_points(points):
        nonlocal lower, upper, has_extent
        array = _safe_array(points, 3)
        if array.shape[0] == 0:
            return
        lower = np.minimum(lower, array[:, :3].min(axis=0))
        upper = np.maximum(upper, array[:, :3].max(axis=0))
        has_extent = True

    def visit(node, transform):
        nonlocal has_effect
        if node is None or node in seen:
            return
        seen.add(node)
        matrix = transform @ _node_matrix(node)
        if (getattr(node, 'emitter', None) is not None
                or getattr(node, 'light', None) is not None):
            has_effect = True
            add_points([matrix[:3, 3]])
        mesh = getattr(node, 'mesh', None)
        if mesh is not None:
            verts = _safe_array(getattr(mesh, 'verts', None), 3)
            if verts.shape[0]:
                add_points(verts[:, :3] @ matrix[:3, :3].T + matrix[:3, 3])
        for child in children.get(node, ()):
            visit(child, matrix)

    identity = np.identity(4, dtype=np.float32)
    for root in roots:
        visit(root, identity)
    for node in getattr(model, 'nodes', ()) or ():
        if node is not None and node not in seen:
            visit(node, identity)

    if not has_effect or not has_extent:
        return None
    return ModelProxy(_pad_proxy_bounds((*lower, *upper)))


def _rgb(rgb, default):
    values = tuple(float(component) for component in (rgb or default)[:3])
    if len(values) != 3:
        return default
    return tuple(max(0.0, min(1.0, component)) for component in values)


def _material_colour(mesh):
    diffuse = _rgb(getattr(mesh, 'diffuse', None), (1.0, 1.0, 1.0))
    ambient = _rgb(getattr(mesh, 'ambient', None), (0.0, 0.0, 0.0))
    illum = _rgb(getattr(mesh, 'self_illum_color', None), (0.0, 0.0, 0.0))
    return tuple(min(1.0, d + a + i) for d, a, i in zip(diffuse, ambient, illum))


def _texture_resref(value):
    """Extract an NWN texture resref from a bitmap/material name."""
    text = str(value or '').strip().rstrip('\0')
    text = text.replace('\\', '/').rsplit('/', 1)[-1]
    if '.' in text:
        text = text.rsplit('.', 1)[0]
    return text or None


def _node_matrix(node):
    """Compose a node's position, axis-angle orientation and scale.

    NWN MDL ``orientation`` values are axis/angle (x, y, z, angle), not a
    quaternion. Interpreting them as a quaternion rotated every mesh whose
    orientation was ``0 0 1 0`` by 180 degrees, shifting faces away from their
    tile. Use cleanmodels' game-accurate axis-angle matrix instead.
    """
    matrix = np.identity(4, dtype=np.float32)
    position = np.asarray(getattr(node, 'position', (0.0, 0.0, 0.0)), dtype=np.float32)
    if position.shape == (3,):
        matrix[:3, 3] = position
    orientation = tuple(float(value) for value in (
        getattr(node, 'orientation', None) or (0.0, 0.0, 1.0, 0.0)
    )[:4])
    rotation = rotation_matrix(list(orientation))
    if rotation is not None:
        matrix[:3, :3] = np.asarray(rotation, dtype=np.float32).reshape(3, 3)
    scale = float(getattr(node, 'scale', 1.0) or 1.0)
    matrix[:3, :3] *= scale
    return matrix


def _safe_array(values, width):
    if values is None:
        return np.empty((0, width), dtype=np.float32)
    array = np.asarray(values, dtype=np.float32)
    if array.ndim != 2 or array.shape[1] < width:
        return np.empty((0, width), dtype=np.float32)
    return array[:, :width]


def _face_normal(a, b, c):
    normal = np.cross(b - a, c - a)
    length = float(np.linalg.norm(normal))
    if length < 1e-8:
        return np.array((0.0, 0.0, 1.0), dtype=np.float32)
    return normal / length


def _corner_normals(mesh, vertices):
    """Per-face-corner normals, honouring NWN smoothing groups."""
    faces = list(getattr(mesh, 'faces', ()) or ())
    stored = list(getattr(mesh, 'corner_normals', ()) or ())
    if len(stored) == len(faces) and all(len(face) == 3 for face in stored):
        return [[np.asarray(value, dtype=np.float32) for value in face] for face in stored]

    scratch = copy.copy(mesh)
    scratch.verts = vertices.tolist()
    scratch.normals = []
    scratch.corner_normals = []
    try:
        generate_normals(scratch)
        generated = list(scratch.corner_normals)
        if len(generated) == len(faces):
            return [[np.asarray(value, dtype=np.float32) for value in face] for face in generated]
    except Exception:
        pass
    return []


def _append_group(groups, key, position, normal, uv, colour, alpha, texture,
                  skinned, animated):
    group = groups.setdefault(key, {
        'positions': [], 'normals': [], 'uvs': [], 'colour': colour,
        'alpha': alpha, 'texture': texture, 'skinned': skinned,
        'animated': animated,
    })
    group['positions'].append(position)
    group['normals'].append(normal)
    group['uvs'].append(uv)


def _mesh_groups(mesh, matrix, normal_matrix, default_texture, anim_mesh=None,
                 skinned=False, animated=False):
    """Split a mesh into per-material corner arrays in model space."""
    faces = list(getattr(mesh, 'faces', ()) or ())
    if not faces:
        return {}

    max_vertex = max(
        (max((int(value) for value in getattr(face, 'verts', ())[:3]), default=-1)
         for face in faces),
        default=-1,
    ) + 1
    vertices = _safe_array(getattr(mesh, 'verts', None), 3)
    if len(vertices) < max_vertex and anim_mesh is not None:
        samples = _safe_array(getattr(anim_mesh, 'anim_verts', None), 3)
        if len(samples) >= max_vertex:
            vertices = samples[:max_vertex]
    if len(vertices) < max_vertex:
        return {}

    max_uv = max(
        (max((int(value) for value in getattr(face, 'uvs', ())[:3]), default=-1)
         for face in faces),
        default=-1,
    ) + 1
    texcoords = _safe_array(getattr(mesh, 'tverts', None), 3)
    if len(texcoords) < max_uv and anim_mesh is not None:
        uv_samples = _safe_array(getattr(anim_mesh, 'anim_tverts', None), 3)
        if len(uv_samples) >= max_uv:
            texcoords = uv_samples[:max_uv]

    normals = _safe_array(getattr(mesh, 'normals', None), 3)
    corner_normals = _corner_normals(mesh, vertices)
    materials = list(getattr(mesh, 'multimaterial', ()) or ())
    colour = _material_colour(mesh)
    alpha = max(0.0, min(1.0, float(getattr(mesh, 'alpha', 1.0))))

    bitmap = str(getattr(mesh, 'bitmap', '') or '').strip().casefold()
    textured = bitmap not in ('', 'null', 'none') or any(
        _texture_resref(value) not in (None, 'null', 'none')
        for value in materials
    )
    if not textured:
        # NWN models contain helper quads with a "null" bitmap. They carry no
        # texture and must not be drawn as solid colour faces.
        return {}

    groups = {}

    for face_index, face in enumerate(faces):
        indices = [int(value) for value in getattr(face, 'verts', ())[:3]]
        if len(indices) != 3 or any(index < 0 or index >= len(vertices) for index in indices):
            continue
        uv_indices = [int(value) for value in getattr(face, 'uvs', ())[:3]]
        if len(uv_indices) != 3:
            uv_indices = indices

        a, b, c = (vertices[index] for index in indices)
        face_normal = _face_normal(a, b, c)
        material_index = int(getattr(face, 'material', 0) or 0)
        texture = default_texture
        if 0 <= material_index < len(materials):
            texture = _texture_resref(materials[material_index])

        for corner, vertex_index in enumerate(indices):
            position = matrix[:3, :3] @ vertices[vertex_index] + matrix[:3, 3]
            face_normals = corner_normals[face_index] if face_index < len(corner_normals) else ()
            if corner < len(face_normals) and float(np.linalg.norm(face_normals[corner])) > 1e-8:
                normal = normal_matrix @ face_normals[corner]
            elif vertex_index < len(normals):
                normal = normal_matrix @ normals[vertex_index]
            else:
                normal = face_normal
            length = float(np.linalg.norm(normal))
            normal = normal / length if length > 1e-8 else face_normal
            uv = (0.0, 0.0)
            uv_index = uv_indices[corner]
            if 0 <= uv_index < len(texcoords):
                uv = (float(texcoords[uv_index][0]), float(texcoords[uv_index][1]))
            _append_group(
                groups, (texture, colour, alpha), position, normal, uv,
                colour, alpha, texture, skinned, animated,
            )
    return groups


def prepare_model(model, transform=None, anim=None, time_sec=0.0):
    """Build a :class:`PreparedModel` from a parsed cleanmodels ``Model``.

    *transform* is an optional 4x4 matrix applied to every root node. Creature
    body parts use it to place a part on its skeleton attachment node. When
    *anim* is provided, animated node transforms and linear-blend skinning are
    evaluated at *time_sec*.
    """
    from .model_animation import (
        animated_node_world_matrices,
        compute_bind_inverse_matrices,
        extract_model_emitters,
        skin_mesh_vertices,
    )

    prepared = PreparedModel()
    if model is None:
        return prepared

    root_transform = _root_transform(transform)
    prepared.emitters = extract_model_emitters(model, transform=root_transform)
    bone_worlds = animated_node_world_matrices(model, anim=anim, time_sec=time_sec) if anim is not None else None
    bind_invs = compute_bind_inverse_matrices(model) if anim is not None else None

    roots = list(getattr(model, 'nodes', ()) or ())
    parents, children = resolve_geom_tree(roots)
    roots = [node for node in roots if node is not None and node not in parents]
    seen = set()
    lower = np.array((float('inf'),) * 3, dtype=np.float32)
    upper = np.array((float('-inf'),) * 3, dtype=np.float32)

    def visit(node, transform):
        nonlocal lower, upper
        if node is None or node in seen:
            return
        seen.add(node)
        bind_matrix = transform @ _node_matrix(node)
        nkey = str(getattr(node, 'name', '') or '').strip().casefold()
        matrix = (root_transform @ bone_worlds[nkey]) if (bone_worlds is not None and nkey in bone_worlds) else bind_matrix
        normal_matrix = matrix[:3, :3]
        mesh = getattr(node, 'mesh', None)
        skin = getattr(node, 'skin', None)
        if mesh is not None and getattr(mesh, 'render', 1) and getattr(node, 'aabb', None) is None:
            use_lbs = bool(skin is not None and bone_worlds is not None and bind_invs is not None and getattr(skin, 'weights', None))
            groups = _mesh_groups(
                mesh,
                np.identity(4, dtype=np.float32) if use_lbs else matrix,
                np.identity(3, dtype=np.float32) if use_lbs else normal_matrix,
                _texture_resref(getattr(mesh, 'bitmap', None)),
                anim_mesh=getattr(node, 'anim_mesh', None),
                skinned=skin is not None,
                animated=getattr(node, 'anim_mesh', None) is not None,
            )
            for group in groups.values():
                positions = np.asarray(group['positions'], dtype=np.float32).reshape(-1, 3)
                if positions.shape[0] == 0:
                    continue
                normals = np.asarray(group['normals'], dtype=np.float32).reshape(-1, 3)
                if use_lbs:
                    wlist = skin.weights
                    if len(wlist) >= positions.shape[0]:
                        positions, normals = skin_mesh_vertices(
                            positions, normals, wlist, bind_matrix, bone_worlds, bind_invs,
                        )
                    else:
                        positions = (positions @ matrix[:3, :3].T) + matrix[:3, 3]
                count = positions.shape[0]
                prepared.meshes.append(ModelMesh(
                    vertices=np.ascontiguousarray(positions),
                    normals=np.ascontiguousarray(normals, dtype=np.float32),
                    uvs=np.ascontiguousarray(group['uvs'], dtype=np.float32).reshape(-1, 2),
                    indices=np.arange(count, dtype=np.uint32),
                    colour=group['colour'],
                    texture=group['texture'],
                    alpha=group['alpha'],
                    skinned=group['skinned'],
                    animated=group['animated'],
                ))
                lower = np.minimum(lower, positions.min(axis=0))
                upper = np.maximum(upper, positions.max(axis=0))
        for child in children.get(node, ()):
            visit(child, bind_matrix)

    for root in roots:
        visit(root, root_transform)
    # A malformed model can contain nodes the tree resolver could not attach.
    # Draw those at the origin instead of silently dropping their geometry.
    for node in getattr(model, 'nodes', ()) or ():
        if node is not None and node not in seen:
            visit(node, root_transform)

    if not math.isfinite(float(lower[0])):
        prepared.bounds = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    else:
        prepared.bounds = tuple(float(value) for value in (*lower, *upper))
    return prepared


def _root_transform(transform):
    """Return *transform* as a float32 4x4 matrix, or the identity."""
    if transform is None:
        return np.identity(4, dtype=np.float32)
    matrix = np.asarray(transform, dtype=np.float32)
    if matrix.shape != (4, 4):
        return np.identity(4, dtype=np.float32)
    return matrix


def node_world_matrices(model):
    """Return ``{casefold(node name): 4x4 world matrix}`` for a model.

    The keys are case-folded because NWN skeletons are inconsistent: male
    skeletons use ``Lbicep_g`` while female ones use ``lbicep_g``. The first
    node with a given name wins, matching the attachment lookup in the
    renderer.
    """
    world = {}
    if model is None:
        return world
    roots = list(getattr(model, 'nodes', ()) or ())
    parents, children = resolve_geom_tree(roots)
    roots = [node for node in roots if node is not None and node not in parents]
    seen = set()

    def visit(node, transform):
        if node is None or node in seen:
            return
        seen.add(node)
        matrix = transform @ _node_matrix(node)
        name = str(getattr(node, 'name', '') or '').strip().casefold()
        if name:
            world.setdefault(name, matrix)
        for child in children.get(node, ()):
            visit(child, matrix)

    for root in roots:
        visit(root, np.identity(4, dtype=np.float32))
    for node in getattr(model, 'nodes', ()) or ():
        if node is not None and node not in seen:
            visit(node, np.identity(4, dtype=np.float32))
    return world
