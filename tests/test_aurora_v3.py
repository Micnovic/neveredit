"""Headless tests for Aurora Toolset v3 1-to-1 parity features."""

from neveredit.edit.area_commands import build_visual_transform_struct
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import build_area_map_model
from neveredit.modernui.area_scene_model import build_area_scene_model


def test_area_map_and_scene_propagate_visual_transform():
    are = GFFFile()
    are_root = GFFStruct(0xFFFFFFFF)
    are.rootStructure = are_root
    are_root.add('Width', 2, 'INT')
    are_root.add('Height', 2, 'INT')
    are_root.add('Tileset', 'ttr01', 'ResRef')
    are_root.add('Tile_List', [], 'List')

    git = GFFFile()
    git_root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = git_root
    plc = GFFStruct(0)
    plc.add('Tag', 'PILLAR_01', 'CExoString')
    plc.add('TemplateResRef', 'plc_pillar', 'ResRef')
    plc.add('X', 5.0, 'FLOAT')
    plc.add('Y', 6.0, 'FLOAT')
    plc.add('Z', 0.0, 'FLOAT')
    plc.add('Bearing', 0.0, 'FLOAT')
    plc.add('ObjectVisualTransform', build_visual_transform_struct({
        'scale_x': 1.2, 'scale_y': 1.5, 'scale_z': 2.0,
        'rotate_x': 10.0, 'rotate_y': 20.0, 'rotate_z': 30.0,
        'translate_x': 0.1, 'translate_y': 0.2, 'translate_z': 0.3,
    }), 'Struct')
    git_root.add('Placeable List', [plc], 'List')

    area = build_area_map_model(are, git)
    assert len(area.objects) == 1
    obj = area.objects[0]
    assert abs(obj.vt_scale[2] - 2.0) < 1e-5
    assert abs(obj.vt_rotate[1] - 20.0) < 1e-5
    assert abs(obj.vt_translate[2] - 0.3) < 1e-5

    scene = build_area_scene_model(area)
    assert scene is not None


def test_dialog_animation_choices_with_hak_and_journal_quests():
    from types import SimpleNamespace
    from neveredit.modernui.conversation_model import (
        collect_dialog_animation_choices,
        collect_journal_quests,
    )

    hak_nwscript = (
        'const int ANIMATION_LOOPING_TALK_NORMAL = 28;\n'
        'const int ANIMATION_CUSTOM_DANCE = 205;\n'
    )
    jrl = GFFFile()
    jrl_root = GFFStruct(0xFFFFFFFF)
    jrl.rootStructure = jrl_root
    cat = GFFStruct(0)
    cat.add('Tag', 'q_goblin_cave', 'CExoString')
    e1 = GFFStruct(0)
    e1.add('ID', 10, 'DWORD')
    e1.add('Text', (-1, [(0, 'Clear the goblin cave.')]), 'CExoLocString')
    cat.add('EntryList', [e1], 'List')
    jrl_root.add('Categories', [cat], 'List')

    fake_res = SimpleNamespace(
        find_entry=lambda r, e: SimpleNamespace(resref=r, ext=e) if (r, e) in (('nwscript', 'NSS'), ('module', 'JRL')) else None,
        read_bytes=lambda ent: hak_nwscript.encode('latin1'),
        parse_entry=lambda ent: jrl,
    )

    anims = dict(collect_dialog_animation_choices(fake_res))
    assert anims[0] == 'Default'
    assert anims[28] == 'Talk Normal'
    assert 205 in anims and 'Dance' in anims[205]

    quests = collect_journal_quests(fake_res)
    assert 'q_goblin_cave' in quests
    assert quests['q_goblin_cave'] == [(10, 'Clear the goblin cave.')]
