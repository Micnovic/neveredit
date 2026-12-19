"""Headless tests for Aurora Toolset v2 high-priority features."""

from neveredit.edit.module_builder import build_module_report
from neveredit.edit.module_factory import create_new_module_file
from neveredit.modernui.resource_model import ResourceLibrary


def test_build_module_report_records_script_error_line(tmp_path):
    mod_path = tmp_path / 'err_test.mod'
    create_new_module_file(str(mod_path), name='ErrTest')
    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    broken_nss = 'void main() {\n    int x = UnknownFunc();\n}\n'
    lib.add_module_resource('broken_scr', 'NSS', broken_nss.encode('latin1'))

    report = build_module_report(lib, compile_scripts=True, compiler_mode='builtin')
    assert report.compiled_failed == 1
    script_issues = [i for i in report.issues if i.resource == 'broken_scr.nss']
    assert len(script_issues) == 1
    assert script_issues[0].line == 2
    assert 'UnknownFunc' in script_issues[0].message


def test_conversation_action_and_condition_params_roundtrip():
    from neveredit.file.GFFFile import GFFFile, GFFStruct
    from neveredit.modernui.conversation_model import (
        build_conversation_model,
        build_script_params_list,
        read_script_params,
    )

    gff = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    entry0 = GFFStruct(0)
    entry0.add('Speaker', 'guard', 'CExoString')
    entry0.add('Text', (-1, [(0, 'Halt!')]), 'CExoLocString')
    entry0.add('Script', 'act_give_gold', 'ResRef')
    entry0.add('ActionParams', build_script_params_list([('amount', '100'), ('item', 'nw_it_gold001')]), 'List')
    entry0.add('RepliesList', [], 'List')

    start0 = GFFStruct(0)
    start0.add('Index', 0, 'DWORD')
    start0.add('Active', 'cond_check_var', 'ResRef')
    start0.add('ConditionParams', build_script_params_list([('var', 'met_guard'), ('val', '1')]), 'List')

    root.add('EntryList', [entry0], 'List')
    root.add('ReplyList', [], 'List')
    root.add('StartingList', [start0], 'List')

    assert read_script_params(entry0, 'ActionParams') == (('amount', '100'), ('item', 'nw_it_gold001'))
    assert read_script_params(start0, 'ConditionParams') == (('var', 'met_guard'), ('val', '1'))

    model = build_conversation_model(gff, name='guard_dlg')
    assert len(model.roots) == 1
    node = model.roots[0]
    assert node.action_params == (('amount', '100'), ('item', 'nw_it_gold001'))
    assert node.condition_params == (('var', 'met_guard'), ('val', '1'))


def test_creature_natural_slots_trap_hooks_and_var_table_roundtrip():
    from neveredit.file.GFFFile import GFFStruct
    from neveredit.modernui.blueprint_editor import _HOOKS_BY_EXT
    from neveredit.modernui.creature_editor import EQUIPMENT_SLOTS
    from neveredit.modernui.instance_props_dialog import build_var_table, read_var_table

    slot_bits = {bit for bit, _ in EQUIPMENT_SLOTS}
    for natural_bit in (16384, 32768, 65536, 131072):
        assert natural_bit in slot_bits

    for ext in ('UTP', 'UTD', 'UTT'):
        fields = {f for f, _ in _HOOKS_BY_EXT[ext]}
        assert 'OnDisarm' in fields
        assert 'OnTrapTriggered' in fields

    st = GFFStruct(0)
    rows = [('quest_stage', 1, '3'), ('timer', 2, '1.5'), ('speaker', 3, 'Elminster')]
    st.add('VarTable', build_var_table(rows), 'List')
    assert read_var_table(st) == [('quest_stage', 1, '3'), ('timer', 2, '1.5'), ('speaker', 3, 'Elminster')]
