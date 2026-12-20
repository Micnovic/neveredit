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


def test_multi_document_undo_transaction_and_area_transition_and_creature_wizard(tmp_path):
    from neveredit.edit.area_factory import add_area_to_module
    from neveredit.edit.module_factory import create_new_module_file
    from neveredit.modernui.aurora_wizards import (
        create_creature_from_wizard,
        link_area_transition,
    )
    from neveredit.modernui.resource_model import ResourceLibrary

    mod_path = tmp_path / 'tx_test.mod'
    create_new_module_file(str(mod_path), name='TxTest')
    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    _, git_a, _ = add_area_to_module(lib, 'area_a', name='Area A')
    _, git_b, _ = add_area_to_module(lib, 'area_b', name='Area B')

    doc_a = lib.workspace.open_document(git_a, lib.read_bytes(git_a))
    doc_b = lib.workspace.open_document(git_b, lib.read_bytes(git_b))

    door_a = GFFStruct(0)
    door_a.add('Tag', 'DOOR_A', 'CExoString')
    door_a.add('LinkedTo', '', 'CExoString')
    door_a.add('LinkedToFlags', 0, 'BYTE')
    doc_a.model.getRoot().entries['Door List'][0].append(door_a)

    door_b = GFFStruct(0)
    door_b.add('Tag', 'DOOR_B', 'CExoString')
    door_b.add('LinkedTo', '', 'CExoString')
    door_b.add('LinkedToFlags', 0, 'BYTE')
    doc_b.model.getRoot().entries['Door List'][0].append(door_b)

    link_area_transition(lib, 'area_a', 'Door List', 0, 'area_b', 'Door List', 0, bidirectional=True)
    assert door_a.entries['LinkedTo'][0] == 'DOOR_B'
    assert door_b.entries['LinkedTo'][0] == 'DOOR_A'

    # Single Undo reverts BOTH areas atomically!
    lib.workspace.undo(git_a.key)
    assert door_a.entries['LinkedTo'][0] == ''
    assert door_b.entries['LinkedTo'][0] == ''

    # Single Redo restores BOTH areas atomically!
    lib.workspace.redo(git_a.key)
    assert door_a.entries['LinkedTo'][0] == 'DOOR_B'
    assert door_b.entries['LinkedTo'][0] == 'DOOR_A'

    # Creature Wizard
    npc = create_creature_from_wizard('town_guard', first_name='Captain', target_level=5)
    assert npc.getRoot().entries['TemplateResRef'][0] == 'town_guard'
    assert npc.getRoot().entries['ClassList'][0][0].entries['ClassLevel'][0] == 5

    # Area Transition targets collector
    from neveredit.modernui.aurora_wizards import collect_area_transition_targets
    targets = collect_area_transition_targets(lib)
    tags = {t[3] for t in targets}
    assert 'DOOR_A' in tags and 'DOOR_B' in tags
