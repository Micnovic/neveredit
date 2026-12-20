"""Headless tests for Stage 2 Aurora parity: full instance props, tile light paint, door snapping, 3D overlays."""

from neveredit.file.GFFFile import GFFFile, GFFStruct


def test_instance_script_hooks_and_inventory_roundtrip():
    from neveredit.modernui.instance_props_dialog import (
        EditInstancePropertiesCommand,
        INSTANCE_SCRIPT_HOOKS,
        build_instance_inventory,
        read_instance_inventory,
    )

    assert len(INSTANCE_SCRIPT_HOOKS['Creature List']) == 13
    assert len(INSTANCE_SCRIPT_HOOKS['Placeable List']) == 14
    assert len(INSTANCE_SCRIPT_HOOKS['Door List']) == 14
    assert len(INSTANCE_SCRIPT_HOOKS['TriggerList']) == 7
    assert len(INSTANCE_SCRIPT_HOOKS['Encounter List']) == 5
    assert len(INSTANCE_SCRIPT_HOOKS['StoreList']) == 2

    git = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    git.rootStructure = root
    cre = GFFStruct(4)
    cre.add('Tag', 'GUARD_01', 'CExoString')
    cre.add('Conversation', 'old_dlg', 'ResRef')
    cre.add('Plot', 0, 'BYTE')
    root.add('Creature List', [cre], 'List')

    inv_structs = build_instance_inventory([
        ('nw_it_mpotion001', True, False),
        ('nw_wswls001', False, True),
    ])
    cmd = EditInstancePropertiesCommand(git, 'Creature List', 0, [
        ('Conversation', 'ResRef', 'new_dlg'),
        ('Plot', 'BYTE', 1),
        ('ScriptHeartbeat', 'ResRef', 'my_hb'),
        ('ItemList', 'List', inv_structs),
    ])
    cmd.execute()
    assert cre.entries['Conversation'][0] == 'new_dlg'
    assert cre.entries['Plot'][0] == 1
    assert cre.entries['ScriptHeartbeat'][0] == 'my_hb'
    assert read_instance_inventory(cre) == [
        ('nw_it_mpotion001', True, False),
        ('nw_wswls001', False, True),
    ]

    cmd.undo()
    assert cre.entries['Conversation'][0] == 'old_dlg'
    assert cre.entries['Plot'][0] == 0
    assert 'ScriptHeartbeat' not in cre.entries
    assert read_instance_inventory(cre) == []
