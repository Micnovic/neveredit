"""Tests for Stage 8: built-in NWScript compiler, Git folder mode, duplicate tag check."""

from neveredit.edit import (
    compile_script,
    create_new_module_file,
    create_template_resource,
)
from neveredit.edit.dir_module import export_module_to_directory, pack_directory_to_module
from neveredit.edit.module_builder import find_duplicate_tags
from neveredit.edit.nwscript_builtin import compile_nwscript_builtin
from neveredit.file.NCSDisassembler import disassemble_ncs
from neveredit.modernui.resource_model import ResourceLibrary


def test_builtin_nwscript_compiler_and_disassembly(tmp_path):
    mod_path = tmp_path / 'comp.mod'
    create_new_module_file(mod_path, name='Comp')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource('nwscript', 'NSS', b'void PrintString(string sString);\n')

    ncs, diags = compile_nwscript_builtin(
        'void main() { PrintString("Hello"); }\n', 'hello', library=lib,
    )
    assert diags == []
    assert ncs is not None and ncs.startswith(b'NCS V1.0\x42')
    asm = disassemble_ncs(ncs)
    assert 'CONSTS' in asm
    assert 'ACTION' in asm
    assert 'RETN' in asm

    # Conditional returning TRUE via compile_script automatic built-in fallback
    res = compile_script(
        'int StartingConditional() { return TRUE; }\n',
        'cond_true',
        library=lib,
        compiler_path=None,
    )
    assert res.ok is True
    assert res.ncs_bytes is not None
    assert 'CONSTI' in disassemble_ncs(res.ncs_bytes)
    lib.close()


def test_directory_git_mode_and_duplicate_tags(tmp_path):
    mod_path = tmp_path / 'orig.mod'
    folder = tmp_path / 'unpacked'
    repacked = tmp_path / 'repacked.mod'

    create_new_module_file(mod_path, name='GitMod')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource('s1', 'NSS', b'void main() {}\n')

    # Add two items with the same Tag to test duplicate detection
    uti1 = lib.add_module_resource('item_a', 'UTI', create_template_resource('item_a', 'UTI'))
    uti2 = lib.add_module_resource('item_b', 'UTI', create_template_resource('item_b', 'UTI'))
    doc2 = lib.workspace.open_document(uti2, lib.read_bytes(uti2))
    doc2.model.getRoot().entries['Tag'] = ('ITEM_A', doc2.model.getRoot().entries['Tag'][1])

    dups = find_duplicate_tags(lib)
    assert 'ITEM_A' in dups
    assert len(dups['ITEM_A']) == 2

    exported = export_module_to_directory(lib, folder)
    assert exported >= 4
    assert (folder / 'module.ifo').is_file()
    assert (folder / 's1.nss').is_file()
    lib.close()

    packed = pack_directory_to_module(folder, repacked)
    assert packed >= 4
    lib2 = ResourceLibrary()
    lib2.open_archive(repacked)
    assert lib2.find_entry('module', 'IFO') is not None
    assert lib2.find_entry('s1', 'NSS') is not None
    lib2.close()
