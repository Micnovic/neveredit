"""Headless tests for Aurora Toolset v2 medium-priority features."""

import io

from neveredit.edit.area_factory import add_area_to_module, duplicate_area_in_library
from neveredit.edit.blueprint_sync import (
    classify_blueprint_field,
    update_blueprint_instances,
)
from neveredit.edit.module_factory import create_new_module_file
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.resource_model import ResourceLibrary


def _serialize_gff(gff):
    buf = io.BytesIO()
    gff.toFile(buf)
    return buf.getvalue()


def test_selective_update_blueprint_instances(tmp_path):
    assert classify_blueprint_field('OnUsed') == 'scripts'
    assert classify_blueprint_field('VarTable') == 'variables'
    assert classify_blueprint_field('Tag') == 'general'
    assert classify_blueprint_field('TrapFlag') == 'locks_traps'

    mod_path = tmp_path / 'sync_test.mod'
    create_new_module_file(str(mod_path), name='SyncTest')
    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    are_e, git_e, _ = add_area_to_module(lib, 'area001', name='Area One')

    # Add a UTP blueprint
    bp = GFFFile()
    bp.type = 'UTP '
    bp.version = 'V3.2'
    bp_root = GFFStruct(0xFFFFFFFF)
    bp.rootStructure = bp_root
    bp_root.add('TemplateResRef', 'chest01', 'ResRef')
    bp_root.add('Tag', 'NEW_TAG', 'CExoString')
    bp_root.add('OnUsed', 'new_script', 'ResRef')
    bp_entry = lib.add_module_resource('chest01', 'UTP', _serialize_gff(bp))

    # Place an instance in area001.git with custom Tag and old OnUsed
    git_doc = lib.workspace.open_document(git_e, lib.read_bytes(git_e))
    inst = GFFStruct(0)
    inst.add('TemplateResRef', 'chest01', 'ResRef')
    inst.add('Tag', 'CUSTOM_TAG', 'CExoString')
    inst.add('OnUsed', 'old_script', 'ResRef')
    inst.add('X', 5.0, 'FLOAT')
    git_doc.model.getRoot().entries['Placeable List'][0].append(inst)

    # Selective sync: only scripts!
    updated = update_blueprint_instances(lib, bp_entry, categories={'scripts'})
    assert updated == 1
    assert inst.entries['OnUsed'][0] == 'new_script'
    assert inst.entries['Tag'][0] == 'CUSTOM_TAG'  # preserved!


def test_duplicate_area_in_library(tmp_path):
    mod_path = tmp_path / 'dup_area.mod'
    create_new_module_file(str(mod_path), name='DupAreaTest')
    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    add_area_to_module(lib, 'tavern01', name='Old Tavern')

    are2, git2, gic2 = duplicate_area_in_library(
        lib, 'tavern01', 'tavern02', new_name='New Tavern',
    )
    assert are2.resref.lower() == 'tavern02'
    assert git2.resref.lower() == 'tavern02'
    assert gic2.resref.lower() == 'tavern02'

    are_gff = lib.parse_entry(are2)
    root = are_gff.getRoot()
    assert root.entries['ResRef'][0] == 'tavern02'
    assert root.entries['Tag'][0] == 'TAVERN02'
    assert dict(root.entries['Name'][0][1])[0] == 'New Tavern'

    ifo_entry = lib.find_entry('module', 'IFO')
    ifo_doc = lib.workspace.get_document(ifo_entry.key)
    area_names = [
        s.entries['Area_Name'][0]
        for s in ifo_doc.model.getRoot().entries['Mod_Area_list'][0]
    ]
    assert 'tavern01' in area_names
    assert 'tavern02' in area_names


def test_select_nearest_tile_lights_and_model_animation_names():
    from types import SimpleNamespace
    from neveredit.modernui.model_preview import list_model_animation_names
    from neveredit.modernui.viewer_3d import select_nearest_tile_lights

    lights = [
        (float(i * 10), 0.0, 3.0, 1.0, 0.8, 0.5)
        for i in range(12)
    ]
    nearest = select_nearest_tile_lights(lights, cx=95.0, cy=0.0, limit=7)
    assert len(nearest) == 7
    # Closest to x=95 is x=90 or x=100
    assert nearest[0][0] in (90.0, 100.0)
    assert all(l[0] >= 50.0 for l in nearest)

    fake_mdl = SimpleNamespace(animations=[
        SimpleNamespace(name='walk'),
        SimpleNamespace(name='pause1'),
        SimpleNamespace(name='attack1'),
        SimpleNamespace(name='walk'),
    ])
    assert list_model_animation_names(fake_mdl) == ['attack1', 'pause1', 'walk']


def test_conversation_export_and_import_texts_csv_json_txt():
    from neveredit.modernui.conversation_model import (
        export_conversation_texts,
        import_conversation_texts,
    )

    gff = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    e0 = GFFStruct(0)
    e0.add('Speaker', 'innkeeper', 'CExoString')
    e0.add('Text', (1234, [(0, 'Welcome to the inn!')]), 'CExoLocString')
    e0.add('Comment', 'Greeting', 'CExoString')
    r0 = GFFStruct(0)
    r0.add('Text', (-1, [(0, 'Give me an ale.')]), 'CExoLocString')
    r0.add('Comment', '', 'CExoString')

    root.add('EntryList', [e0], 'List')
    root.add('ReplyList', [r0], 'List')
    root.add('StartingList', [], 'List')

    txt = export_conversation_texts(gff, fmt='txt')
    assert '[NPC #0] (innkeeper): Welcome to the inn!' in txt
    assert '[PC #0] (Player): Give me an ale.' in txt

    csv_out = export_conversation_texts(gff, fmt='csv')
    assert 'Welcome to the inn!' in csv_out
    csv_edited = csv_out.replace('Welcome to the inn!', '"Greetings, traveler!"')
    assert import_conversation_texts(gff, csv_edited, fmt='csv') == 2
    assert e0.entries['Text'][0][0] == 1234  # StrRef preserved
    assert dict(e0.entries['Text'][0][1])[0] == 'Greetings, traveler!'

    json_out = export_conversation_texts(gff, fmt='json')
    json_edited = json_out.replace('Give me an ale.', 'Two ales, please!')
    assert import_conversation_texts(gff, json_edited, fmt='json') == 2
    assert dict(r0.entries['Text'][0][1])[0] == 'Two ales, please!'
