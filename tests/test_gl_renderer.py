"""Tests for GL-independent helpers in the OpenGL renderer."""

from neveredit.modernui.gl_renderer import (
    GLRenderer,
    decode_pick_name,
    encode_pick_name,
    parse_selection_hits,
    shade,
)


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
