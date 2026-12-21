"""Tests for GL-independent helpers in the OpenGL renderer."""

from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from OpenGL.GL import (
    GL_BLEND, GL_LINES, GL_LINE_LOOP, GL_QUADS, GL_REPEAT, GL_TEXTURE_WRAP_S,
    GL_TEXTURE_WRAP_T, GL_TRIANGLES,
)
from PIL import Image

from neveredit.modernui.gl_renderer import (
    GLRenderer,
    UploadedMesh,
    UploadedModel,
    decode_pick_name,
    encode_pick_name,
    parse_selection_hits,
    shade,
)
from neveredit.modernui.model_scene import ModelProxy


def test_pick_names_round_trip():
    assert encode_pick_name('tile', 3, 10) == 4
    assert encode_pick_name('object', 1, 10) == 12
    assert decode_pick_name(4, 10, 2) == ('tile', 3)
    assert decode_pick_name(12, 10, 2) == ('object', 1)
    assert decode_pick_name(13, 10, 2) is None
    assert decode_pick_name(0, 10, 2) is None


def test_selection_hits_choose_the_nearest_object():
    buffer = [
        1, 0.8, 0.9, 4,
        1, 0.2, 0.4, 12,
    ]

    assert parse_selection_hits(buffer, 2, 10, 2) == ('object', 1)
    assert parse_selection_hits(buffer, 0, 10, 2) is None


def test_selection_buffer_ignores_unknown_names():
    buffer = [1, 0.1, 0.2, 99]

    assert parse_selection_hits(buffer, 1, 10, 2) is None


def test_shade_scales_and_clamps_colours():
    assert shade((0.4, 0.8, 1.0), 0.5) == (0.2, 0.4, 0.5)
    assert shade((0.4, 0.8, 1.0), 3.0) == (1.0, 1.0, 1.0)


def test_renderer_keeps_an_injected_texture_cache():
    cache = object()

    renderer = GLRenderer(cache)

    assert renderer.texture_cache is cache
    assert renderer._textures == {}


def test_renderer_keeps_an_injected_model_loader():
    loader = object()

    renderer = GLRenderer(model_loader=loader)

    assert renderer.models is loader
    assert renderer._model_cache == {}


def test_model_textures_keep_blank_images_with_a_separate_cache_key():
    image = Image.new('RGBA', (2, 2), (0, 0, 0, 0))
    calls = []

    def get(resref, allow_blank=False):
        calls.append((resref, allow_blank))
        return image if allow_blank else None

    wrap_calls = []

    def tex_parameteri(target, parameter, value):
        wrap_calls.append((parameter, value))

    renderer = GLRenderer(SimpleNamespace(get=get))
    with patch('neveredit.modernui.gl_renderer.glGenTextures', return_value=(7,)), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glTexParameteri', side_effect=tex_parameteri), \
            patch('neveredit.modernui.gl_renderer.glTexImage2D'):
        assert renderer._texture('black', allow_blank=True) == 7
        assert renderer._texture('black', allow_blank=True) == 7
        assert renderer._texture('black') == 0

    assert calls == [('black', True), ('black', False)]
    assert set(renderer._textures) == {('black', True), ('black', False)}
    assert renderer._texture_alpha[('black', True)] is True
    assert renderer._texture_alpha[('black', False)] is False
    assert (GL_TEXTURE_WRAP_S, GL_REPEAT) in wrap_calls
    assert (GL_TEXTURE_WRAP_T, GL_REPEAT) in wrap_calls


def test_textures_are_uploaded_bottom_row_first():
    image = Image.new('RGBA', (1, 2), (10, 20, 30, 255))
    image.putpixel((0, 0), (100, 110, 120, 255))  # top
    image.putpixel((0, 1), (200, 210, 220, 255))  # bottom
    uploads = []

    renderer = GLRenderer(SimpleNamespace(get=lambda *args, **kwargs: image))
    with patch('neveredit.modernui.gl_renderer.glGenTextures', return_value=(7,)), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glTexParameteri'), \
            patch('neveredit.modernui.gl_renderer.glTexImage2D',
                  side_effect=lambda *args: uploads.append(args)):
        renderer._texture('ground')

    assert bytes(uploads[0][-1]) == bytes((200, 210, 220, 255, 100, 110, 120, 255))


def test_plt_texture_keys_use_the_tinted_cache():
    image = Image.new('RGBA', (1, 1), (10, 20, 30, 255))
    calls = []

    class Cache:
        def get(self, resref, allow_blank=False):
            raise AssertionError('PLT keys must not use the TGA cache')

        def get_plt(self, resref, colors):
            calls.append((resref, colors))
            return image

    renderer = GLRenderer(Cache())
    colors = tuple(range(10))
    with patch('neveredit.modernui.gl_renderer.glGenTextures', return_value=(7,)), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glTexParameteri'), \
            patch('neveredit.modernui.gl_renderer.glTexImage2D'):
        assert renderer._texture(('plt', 'pmh0_chest001', colors)) == 7

    assert calls == [('pmh0_chest001', colors)]
    assert renderer._texture_alpha[(('plt', 'pmh0_chest001', colors), False)] is False


def test_floor_geometry_marks_covered_tiles():
    scene = SimpleNamespace(width=2, height=2)
    mesh = SimpleNamespace(vertices=np.array([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0), (0.0, 10.0, 0.0),
    ], dtype=np.float32))
    uploaded = UploadedModel(meshes=[UploadedMesh(mesh, 1, 2, 3, 4)])
    instance = SimpleNamespace(x=10.0, y=10.0, z=0.0, bearing=0.0)

    assert GLRenderer._covered_tile_indices(scene, instance, uploaded) == {3}


def test_backdrop_is_drawn_only_under_uncovered_textured_tiles():
    scene = SimpleNamespace(
        width=3, height=1,
        tiles=[
            SimpleNamespace(image_resref='ground', colour=(1.0, 1.0, 1.0)),
            SimpleNamespace(image_resref='blank', colour=(0.2, 0.2, 0.2)),
            SimpleNamespace(image_resref=None, colour=(0.3, 0.3, 0.3)),
        ],
        models=[SimpleNamespace(
            resref='empty', x=5.0, y=5.0, z=0.0, bearing=0.0,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: None
    renderer._texture = lambda resref: 7 if resref == 'ground' else 0

    with patch.object(renderer, '_draw_tiles') as draw_tiles, \
            patch('neveredit.modernui.gl_renderer.glPushMatrix'), \
            patch('neveredit.modernui.gl_renderer.glTranslatef'), \
            patch('neveredit.modernui.gl_renderer.glPopMatrix'), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        renderer._draw_models(scene)

    draw_tiles.assert_called_once()
    assert draw_tiles.call_args.kwargs['indices'] == [0]
    assert draw_tiles.call_args.kwargs['textures'] is True


def test_alpha_textures_are_drawn_last_without_depth_writes():
    fade = SimpleNamespace(
        texture='fade', alpha=1.0, colour=(1.0, 1.0, 1.0),
        indices=[0, 1, 2, 0, 2, 3],
    )
    solid = SimpleNamespace(
        texture='solid', alpha=1.0, colour=(1.0, 1.0, 1.0),
        indices=[0, 1, 2],
    )
    uploaded = UploadedModel(meshes=[
        UploadedMesh(fade, 1, 2, 3, 4),
        UploadedMesh(solid, 5, 6, 7, 8),
    ])
    renderer = GLRenderer()
    renderer._textures = {('fade', True): 12, ('solid', True): 11}
    renderer._texture_alpha = {('fade', True): True, ('solid', True): False}
    drawn = []
    depth_writes = []

    with ExitStack() as stack:
        for name in (
            'glEnableClientState', 'glDisableClientState', 'glBindTexture',
            'glColor3f', 'glColor3fv', 'glBindBuffer', 'glVertexPointer',
            'glNormalPointer', 'glTexCoordPointer', 'glEnable', 'glDisable',
            'glBlendFunc',
        ):
            stack.enter_context(patch('neveredit.modernui.gl_renderer.' + name))
        stack.enter_context(patch(
            'neveredit.modernui.gl_renderer.glIsEnabled', return_value=False,
        ))
        stack.enter_context(patch(
            'neveredit.modernui.gl_renderer.glGetBoolean', return_value=True,
        ))
        stack.enter_context(patch(
            'neveredit.modernui.gl_renderer.glDrawElements',
            side_effect=lambda mode, count, type_, offset: drawn.append(count),
        ))
        stack.enter_context(patch(
            'neveredit.modernui.gl_renderer.glDepthMask',
            side_effect=depth_writes.append,
        ))
        renderer._draw_uploaded_model(uploaded)

    assert drawn == [3, 6]
    assert depth_writes == [True, False, True]


def test_transparent_meshes_are_sorted_back_to_front_across_instances():
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 100.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    mesh = SimpleNamespace(vertices=np.array([
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
    ], dtype=np.float32))
    opaque_item = UploadedMesh(mesh, 0, 0, 0, 3, (0.0, 0.0, 0.0))
    far_item = UploadedMesh(mesh, 1, 2, 3, 4, (0.0, 0.0, 0.0))
    near_item = UploadedMesh(mesh, 5, 6, 7, 8, (0.0, 0.0, 0.0))
    far = UploadedModel(
        meshes=[opaque_item, far_item],
        bounds=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    )
    near = UploadedModel(meshes=[near_item], bounds=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
    scene = SimpleNamespace(models=[
        SimpleNamespace(resref='near', x=0.0, y=0.0, z=50.0, bearing=0.0),
        SimpleNamespace(resref='far', x=0.0, y=0.0, z=0.0, bearing=0.0),
    ])
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: far if resref == 'far' else near
    renderer._mesh_transparency = lambda item, textures=True: (
        item is not opaque_item, 0,
    )
    renderer._instance_visible = lambda *args: True
    drawn = []

    with patch.object(renderer, '_draw_uploaded_model',
                      side_effect=lambda uploaded, textures=True, items=None: drawn.append(items[0])), \
            patch('neveredit.modernui.gl_renderer.glPushMatrix'), \
            patch('neveredit.modernui.gl_renderer.glPopMatrix'), \
            patch('neveredit.modernui.gl_renderer.glTranslatef'), \
            patch('neveredit.modernui.gl_renderer.glRotatef'), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        renderer._draw_models(scene, camera=camera, width=100, height=100)

    assert drawn == [opaque_item, far_item, near_item]


def test_skeleton_transforms_are_cached_per_base_resref():
    transform = np.identity(4, dtype=np.float32)
    transform[:3, 3] = (1.0, 2.0, 3.0)
    renderer = GLRenderer(model_loader=SimpleNamespace(get=lambda resref: resref))

    with patch(
        'neveredit.modernui.gl_renderer.node_world_matrices',
        return_value={'head_g': transform},
    ) as matrices:
        assert renderer._skeleton_transform('pfh0', 'HEAD_G') is transform
        assert renderer._skeleton_transform('PFH0', 'head_g') is transform

    matrices.assert_called_once_with('pfh0')


def test_creature_parts_are_prepared_on_their_skeleton_node_and_cached():
    transform = np.identity(4, dtype=np.float32)
    transform[:3, 3] = (1.0, 2.0, 3.0)
    mesh = SimpleNamespace(texture='pmh0_head001')
    prepared = SimpleNamespace(is_empty=False, meshes=[mesh])
    calls = []
    uploads = []
    renderer = GLRenderer(model_loader=SimpleNamespace(
        get=lambda resref: ('model', resref),
    ))
    renderer._skeleton_transform = lambda base, node: (
        transform if (base, node) == ('pfh0', 'head_g') else None
    )
    renderer._upload_model = lambda model: uploads.append(model) or model

    def prepare(model, transform=None):
        calls.append((model, transform))
        return prepared

    instance = SimpleNamespace(
        resref='pfh0_head001', base_resref='pfh0', attach_node='head_g',
        palette=(1, 2, 3),
    )
    with patch('neveredit.modernui.gl_renderer.prepare_model', side_effect=prepare):
        first = renderer._uploaded_instance_model(instance)
        second = renderer._uploaded_instance_model(instance)

    assert first is prepared and second is prepared
    assert len(calls) == 1
    assert calls[0][0] == ('model', 'pfh0_head001')
    assert np.allclose(calls[0][1], transform)
    assert uploads == [prepared]
    assert mesh.texture == ('plt', 'pmh0_head001', (1, 2, 3))


def test_creature_parts_with_missing_skeleton_nodes_keep_the_marker():
    renderer = GLRenderer(model_loader=SimpleNamespace(get=lambda resref: resref))
    renderer._skeleton_transform = lambda base, node: None
    instance = SimpleNamespace(
        resref='pfh0_head001', base_resref='pfh0', attach_node='head_g',
        palette=(),
    )

    with patch('neveredit.modernui.gl_renderer.prepare_model') as prepare:
        assert renderer._uploaded_instance_model(instance) is None

    prepare.assert_not_called()


def test_empty_model_instances_do_not_draw_flat_fallback_tiles():
    scene = SimpleNamespace(models=[
        SimpleNamespace(resref='empty', x=5.0, y=5.0, z=0.0, bearing=0.0),
    ])
    renderer = GLRenderer()
    with patch.object(renderer, '_uploaded_model', return_value=None), \
            patch('neveredit.modernui.gl_renderer.glBegin') as begin:
        renderer._draw_models(scene)

    assert not hasattr(renderer, '_draw_fallback_tile')
    begin.assert_not_called()


def test_object_models_get_pick_names_and_suppress_their_markers():
    mesh = SimpleNamespace(
        vertices=np.array([(0.0, 0.0, 0.0)], dtype=np.float32),
    )
    item = UploadedMesh(mesh, 1, 2, 3, 4)
    uploaded = UploadedModel(meshes=[item])
    scene = SimpleNamespace(
        tiles=[],
        models=[SimpleNamespace(
            resref='plc_wagon', x=5.0, y=5.0, z=0.0, bearing=90.0,
            object_index=3,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: uploaded
    renderer._instance_visible = lambda *args: True
    names = []
    drawn = []

    with patch.object(
        renderer, '_draw_uploaded_model',
        side_effect=lambda uploaded, textures=True, items=None: drawn.append(items),
    ), patch(
        'neveredit.modernui.gl_renderer.glLoadName', side_effect=names.append,
    ), patch('neveredit.modernui.gl_renderer.glPushMatrix'), \
            patch('neveredit.modernui.gl_renderer.glPopMatrix'), \
            patch('neveredit.modernui.gl_renderer.glTranslatef'), \
            patch('neveredit.modernui.gl_renderer.glRotatef'), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        result = renderer._draw_models(
            scene, textures=False, picking=True,
        )

    assert result == {3}
    assert names == [encode_pick_name('object', 3, 0)]
    assert drawn == [[item]]


def test_culled_object_model_still_suppresses_its_marker():
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 50.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    mesh = SimpleNamespace(vertices=np.array([
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
    ], dtype=np.float32))
    uploaded = UploadedModel(
        meshes=[UploadedMesh(mesh, 1, 2, 3, 4)],
        bounds=(0.0, 0.0, 0.0, 1.0, 1.0, 1.0),
    )
    scene = SimpleNamespace(
        tiles=[],
        models=[SimpleNamespace(
            resref='plc_wagon', x=10000.0, y=10000.0, z=0.0, bearing=0.0,
            object_index=3,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: uploaded
    renderer._mesh_transparency = lambda item, textures=True: (False, 0)

    with patch.object(renderer, '_draw_uploaded_model') as draw_model:
        result = renderer._draw_models(
            scene, camera=camera, width=100, height=100,
        )

    assert result == {3}
    draw_model.assert_not_called()


def test_objects_without_a_loaded_model_keep_their_marker_fallback():
    scene = SimpleNamespace(
        tiles=[],
        models=[SimpleNamespace(
            resref='broken', x=5.0, y=5.0, z=0.0, bearing=0.0,
            object_index=4,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: None

    assert renderer._draw_models(scene) == set()


def test_markers_are_skipped_for_objects_drawn_as_models():
    scene = SimpleNamespace(
        tiles=[],
        objects=[
            SimpleNamespace(
                x=float(index), y=0.0, z=0.0, bearing=0.0,
                colour=(1.0, 1.0, 1.0),
            )
            for index in range(2)
        ],
    )
    renderer = GLRenderer()
    names = []

    with patch('neveredit.modernui.gl_renderer.glLoadName', side_effect=names.append), \
            patch('neveredit.modernui.gl_renderer.glDisable'), \
            patch('neveredit.modernui.gl_renderer.glColor3fv'), \
            patch('neveredit.modernui.gl_renderer.glBegin'), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'):
        renderer._draw_objects(scene, picking=True, skip={0})

    assert names == [encode_pick_name('object', 1, 0)]


def test_markers_outside_the_view_are_culled():
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 50.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    scene = SimpleNamespace(
        tiles=[],
        objects=[
            SimpleNamespace(
                x=x, y=y, z=0.0, bearing=0.0, colour=(1.0, 1.0, 1.0),
            )
            for x, y in ((5.0, 5.0), (10000.0, 10000.0))
        ],
    )
    renderer = GLRenderer()
    names = []

    with patch('neveredit.modernui.gl_renderer.glLoadName', side_effect=names.append), \
            patch('neveredit.modernui.gl_renderer.glDisable'), \
            patch('neveredit.modernui.gl_renderer.glColor3fv'), \
            patch('neveredit.modernui.gl_renderer.glBegin'), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'):
        renderer._draw_objects(
            scene, picking=True, camera=camera, aspect=1.0,
        )

    assert names == [encode_pick_name('object', 0, 0)]


def test_render_forwards_camera_and_aspect_to_marker_culling():
    scene = SimpleNamespace(objects=[], tiles=[], walls=[], models=[])
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 50.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    renderer = GLRenderer()

    with patch('neveredit.modernui.gl_renderer.glClear'), \
            patch('neveredit.modernui.gl_renderer.glClearColor'), \
            patch('neveredit.modernui.gl_renderer.glDisable'), \
            patch.object(renderer, '_begin_lighting', return_value=False), \
            patch.object(renderer, '_setup_camera'), \
            patch.object(renderer, '_draw_tiles'), \
            patch.object(renderer, '_draw_walls'), \
            patch.object(renderer, '_draw_objects') as draw_objects:
        renderer.render(scene, camera, 100, 50, models=False)

    assert draw_objects.call_args.kwargs['camera'] is camera
    assert draw_objects.call_args.kwargs['aspect'] == 2.0


def test_model_instances_are_culled_outside_the_view():
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 50.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    uploaded = UploadedModel(bounds=(0.0, 0.0, 0.0, 10.0, 10.0, 0.0))
    near = SimpleNamespace(x=5.0, y=5.0, z=0.0, bearing=0.0)
    far = SimpleNamespace(x=10000.0, y=10000.0, z=0.0, bearing=0.0)

    assert GLRenderer._instance_visible(near, uploaded, camera, 1.0) is True
    assert GLRenderer._instance_visible(far, uploaded, camera, 1.0) is False


def test_emitter_only_models_draw_a_volume_and_suppress_markers():
    proxy = ModelProxy((0.0, 0.0, 0.0, 1.5, 1.5, 2.0))
    scene = SimpleNamespace(
        tiles=[],
        objects=[SimpleNamespace(colour=(0.2, 0.4, 0.8))],
        models=[SimpleNamespace(
            resref='plc_u07', x=5.0, y=5.0, z=0.0, bearing=0.0,
            object_index=0,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: None
    renderer._model_proxy = lambda resref: proxy
    volumes = []
    names = []

    with patch.object(
        renderer, '_draw_volume_box',
        side_effect=lambda bounds, colour, picking=False: volumes.append(
            (bounds, colour, picking)
        ),
    ), patch(
        'neveredit.modernui.gl_renderer.glLoadName', side_effect=names.append,
    ), patch('neveredit.modernui.gl_renderer.glPushMatrix'), \
            patch('neveredit.modernui.gl_renderer.glPopMatrix'), \
            patch('neveredit.modernui.gl_renderer.glTranslatef'), \
            patch('neveredit.modernui.gl_renderer.glRotatef'), \
            patch('neveredit.modernui.gl_renderer.glBindTexture'), \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        result = renderer._draw_models(scene, picking=True)

    assert result == {0}
    assert volumes == [(proxy.bounds, (0.2, 0.4, 0.8), True)]
    assert names == [encode_pick_name('object', 0, 0)]


def test_culled_effect_volume_still_suppresses_its_marker():
    proxy = ModelProxy((0.0, 0.0, 0.0, 1.5, 1.5, 2.0))
    scene = SimpleNamespace(
        tiles=[],
        objects=[SimpleNamespace(colour=(0.2, 0.4, 0.8))],
        models=[SimpleNamespace(
            resref='plc_u07', x=10000.0, y=10000.0, z=0.0, bearing=0.0,
            object_index=0,
        )],
    )
    renderer = GLRenderer()
    renderer._uploaded_model = lambda resref: None
    renderer._model_proxy = lambda resref: proxy
    renderer._instance_bounds_visible = lambda *args: False

    with patch.object(renderer, '_draw_volume_box') as draw_volume:
        result = renderer._draw_models(scene)

    assert result == {0}
    draw_volume.assert_not_called()


def test_trigger_objects_draw_an_extruded_prism_instead_of_a_marker():
    footprint = ((10.0, 10.0, 0.0), (20.0, 10.0, 0.0), (20.0, 20.0, 0.0))
    bounds = (10.0, 10.0, 0.0, 20.0, 20.0, 2.5)
    colour = (1.0, 0.4, 1.0)
    scene = SimpleNamespace(
        tiles=[],
        objects=[SimpleNamespace(
            colour=colour, footprint=footprint, volume_bounds=bounds,
        )],
    )
    renderer = GLRenderer()
    prisms = []
    names = []

    with patch.object(
        renderer, '_draw_prism',
        side_effect=lambda points, value, value_colour, picking=False: (
            prisms.append((points, value, value_colour))
        ),
    ), patch(
        'neveredit.modernui.gl_renderer.glLoadName', side_effect=names.append,
    ), patch('neveredit.modernui.gl_renderer.glDisable'):
        renderer._draw_objects(scene, picking=True)

    assert prisms == [(footprint, bounds, colour)]
    assert names == [encode_pick_name('object', 0, 0)]


def test_trigger_volumes_outside_the_view_are_culled():
    camera = SimpleNamespace(
        eye=lambda: (0.0, 0.0, 50.0),
        target_x=0.0, target_y=0.0, target_z=0.0,
    )
    scene = SimpleNamespace(
        tiles=[],
        objects=[SimpleNamespace(
            colour=(1.0, 0.4, 1.0),
            footprint=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0)),
            volume_bounds=(10000.0, 10000.0, 0.0, 10010.0, 10010.0, 2.5),
        )],
    )
    renderer = GLRenderer()

    with patch.object(renderer, '_draw_prism') as draw_prism, \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        renderer._draw_objects(
            scene, picking=True, camera=camera, aspect=1.0,
        )

    draw_prism.assert_not_called()


def test_volume_boxes_blend_without_writing_depth():
    depth_writes = []

    with patch('neveredit.modernui.gl_renderer.glIsEnabled', return_value=False), \
            patch('neveredit.modernui.gl_renderer.glGetBoolean', return_value=True), \
            patch('neveredit.modernui.gl_renderer.glEnable'), \
            patch('neveredit.modernui.gl_renderer.glBlendFunc'), \
            patch('neveredit.modernui.gl_renderer.glColor4f'), \
            patch('neveredit.modernui.gl_renderer.glBegin'), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'), \
            patch(
                'neveredit.modernui.gl_renderer.glDepthMask',
                side_effect=depth_writes.append,
            ), \
            patch('neveredit.modernui.gl_renderer.glDisable') as disable:
        GLRenderer._draw_volume_box(
            (0.0, 0.0, 0.0, 1.0, 1.0, 2.0), (0.2, 0.4, 0.8),
        )

    assert depth_writes == [False, True]
    disable.assert_called_once_with(GL_BLEND)


def test_volume_boxes_are_opaque_in_picking_mode():
    depth_writes = []
    colours = []

    with patch('neveredit.modernui.gl_renderer.glIsEnabled', return_value=False), \
            patch('neveredit.modernui.gl_renderer.glGetBoolean', return_value=True), \
            patch('neveredit.modernui.gl_renderer.glColor3fv',
                  side_effect=colours.append), \
            patch('neveredit.modernui.gl_renderer.glBegin'), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'), \
            patch(
                'neveredit.modernui.gl_renderer.glDepthMask',
                side_effect=depth_writes.append,
            ), \
            patch('neveredit.modernui.gl_renderer.glEnable') as enable, \
            patch('neveredit.modernui.gl_renderer.glDisable') as disable:
        GLRenderer._draw_volume_box(
            (0.0, 0.0, 0.0, 1.0, 1.0, 2.0), (0.2, 0.4, 0.8), picking=True,
        )

    assert colours == [(0.2, 0.4, 0.8)]
    assert depth_writes == []
    enable.assert_not_called()
    disable.assert_not_called()


def test_trigger_prisms_draw_walls_top_cap_and_contour():
    points = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
              (10.0, 10.0, 0.0), (0.0, 10.0, 0.0))
    bounds = (0.0, 0.0, 0.0, 10.0, 10.0, 2.5)
    modes = []

    with patch('neveredit.modernui.gl_renderer.glIsEnabled', return_value=False), \
            patch('neveredit.modernui.gl_renderer.glGetBoolean', return_value=True), \
            patch('neveredit.modernui.gl_renderer.glEnable'), \
            patch('neveredit.modernui.gl_renderer.glBlendFunc'), \
            patch('neveredit.modernui.gl_renderer.glColor4f'), \
            patch('neveredit.modernui.gl_renderer.glBegin',
                  side_effect=modes.append), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'), \
            patch('neveredit.modernui.gl_renderer.glDepthMask'), \
            patch('neveredit.modernui.gl_renderer.glDisable'):
        GLRenderer._draw_prism(points, bounds, (1.0, 0.4, 1.0))

    assert modes == [
        GL_QUADS, GL_TRIANGLES, GL_LINE_LOOP, GL_LINE_LOOP, GL_LINES,
    ]


def test_trigger_prisms_are_opaque_in_picking_mode():
    points = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
              (10.0, 10.0, 0.0), (0.0, 10.0, 0.0))
    bounds = (0.0, 0.0, 0.0, 10.0, 10.0, 2.5)
    modes = []
    colours = []

    with patch('neveredit.modernui.gl_renderer.glColor3fv',
               side_effect=colours.append), \
            patch('neveredit.modernui.gl_renderer.glBegin',
                  side_effect=modes.append), \
            patch('neveredit.modernui.gl_renderer.glEnd'), \
            patch('neveredit.modernui.gl_renderer.glVertex3f'), \
            patch('neveredit.modernui.gl_renderer.glEnable') as enable, \
            patch('neveredit.modernui.gl_renderer.glDisable') as disable:
        GLRenderer._draw_prism(points, bounds, (1.0, 0.4, 1.0), picking=True)

    assert colours == [(1.0, 0.4, 1.0)]
    assert modes == [GL_QUADS, GL_TRIANGLES]
    enable.assert_not_called()
    disable.assert_not_called()
