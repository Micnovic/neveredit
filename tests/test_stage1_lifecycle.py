"""Tests for Stage 1 archive/resource lifecycle, module_factory, and ERF I/O."""

import io
import pytest

from neveredit.edit import (
    EditWorkspace,
    create_blank_module_ifo,
    create_new_module_file,
    create_template_resource,
    export_entries_to_erf,
    import_erf_into_workspace,
    validate_resref,
)
from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile
from neveredit.game.ResourceManager import ResourceManager
from neveredit.modernui.resource_model import ResourceLibrary


def test_validate_resref():
    assert validate_resref('My_Script_01') == 'my_script_01'
    with pytest.raises(ValueError):
        validate_resref('')
    with pytest.raises(ValueError):
        validate_resref('a' * 17)
    with pytest.raises(ValueError):
        validate_resref('bad-name')


def test_create_blank_module_ifo_roundtrip():
    ifo = create_blank_module_ifo(name='Test Mod', tag='test_tag', description='Hello')
    buf = io.BytesIO()
    ifo.toFile(buf, 0)
    buf.seek(0)
    parsed = GFFFile()
    parsed.fromFile(buf, 0)
    root = parsed.getRoot()
    assert parsed.type in ('IFO ', b'IFO ')
    assert root['Mod_Tag'] == 'test_tag'
    assert root['Mod_Name'] == (-1, [(0, 'Test Mod')])
    assert root['Mod_Description'] == (-1, [(0, 'Hello')])
    assert root['Mod_HakList'] == []
    assert root['VarTable'] == []


def test_create_new_module_file_and_resource_lifecycle(tmp_path):
    mod_path = tmp_path / 'fresh.mod'
    create_new_module_file(mod_path, name='Fresh')

    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    assert lib.find_entry('module', 'IFO') is not None

    # Add a new script
    nss_bytes = create_template_resource('hello_world', 'NSS')
    entry = lib.add_module_resource('hello_world', 'NSS', nss_bytes)
    assert entry is not None
    assert lib.workspace.has_dirty()
    assert lib.read_bytes(entry) == nss_bytes

    # Duplicate it
    dup = lib.duplicate_module_resource(entry, 'hello_copy')
    assert dup is not None
    assert lib.find_entry('hello_copy', 'NSS') is not None

    # Rename the copy
    renamed = lib.rename_module_resource(dup, 'hello_renamed')
    assert renamed is not None
    assert lib.find_entry('hello_copy', 'NSS') is None
    assert lib.find_entry('hello_renamed', 'NSS') is not None

    # Save to disk and reopen
    payload = lib.workspace.collect_save_payload()
    removals = lib.workspace.collect_removals()
    lib.save_archive(overrides=payload, removals=removals)
    lib.workspace.mark_saved(payload, removals)
    assert not lib.workspace.has_dirty()

    # Now delete hello_renamed and save
    target = lib.find_entry('hello_renamed', 'NSS')
    lib.delete_module_resource(target)
    assert lib.find_entry('hello_renamed', 'NSS') is None
    payload = lib.workspace.collect_save_payload()
    removals = lib.workspace.collect_removals()
    lib.save_archive(overrides=payload, removals=removals)
    lib.workspace.mark_saved(payload, removals)
    lib.close()

    # Reopen from disk to verify persistence
    lib2 = ResourceLibrary()
    lib2.open_archive(mod_path)
    assert lib2.find_entry('module', 'IFO') is not None
    assert lib2.find_entry('hello_world', 'NSS') is not None
    assert lib2.find_entry('hello_renamed', 'NSS') is None
    lib2.close()


@pytest.mark.parametrize('ext', ['NSS', 'DLG', '2DA', 'UTC', 'UTI', 'UTP', 'JRL', 'FAC', 'TXT'])
def test_create_template_resource_valid(ext):
    data = create_template_resource('sample_res', ext)
    assert isinstance(data, bytes)
    if ext in ('DLG', 'UTC', 'UTI', 'UTP', 'JRL', 'FAC'):
        gff = GFFFile()
        gff.fromFile(io.BytesIO(data), 0)
        assert gff.getRoot() is not None


def test_erf_export_and_import_roundtrip(tmp_path):
    mod_a = tmp_path / 'mod_a.mod'
    mod_b = tmp_path / 'mod_b.mod'
    erf_out = tmp_path / 'bundle.erf'

    create_new_module_file(mod_a, name='Mod A')
    create_new_module_file(mod_b, name='Mod B')

    lib_a = ResourceLibrary()
    lib_a.open_archive(mod_a)
    e1 = lib_a.add_module_resource('script_one', 'NSS', b'void main() { /* one */ }')
    e2 = lib_a.add_module_resource('script_two', 'NSS', b'void main() { /* two */ }')
    ifo = lib_a.find_entry('module', 'IFO')

    count = export_entries_to_erf(erf_out, lib_a, [ifo, e1, e2], description='Test bundle')
    assert count == 3
    lib_a.close()

    lib_b = ResourceLibrary()
    lib_b.open_archive(mod_b)
    # First import: skips module.ifo, adds both scripts
    res1 = import_erf_into_workspace(erf_out, lib_b, overwrite=False)
    assert 'module.ifo' in res1.skipped
    assert len(res1.added) == 2
    assert lib_b.find_entry('script_one', 'NSS') is not None

    # Second import with overwrite=False skips both
    res2 = import_erf_into_workspace(erf_out, lib_b, overwrite=False)
    assert len(res2.added) == 0
    assert len(res2.overwritten) == 0
    assert len(res2.skipped) == 3

    # Third import with overwrite=True overwrites both scripts, still skips module.ifo
    res3 = import_erf_into_workspace(erf_out, lib_b, overwrite=True)
    assert len(res3.overwritten) == 2
    assert 'module.ifo' in res3.skipped
    lib_b.close()


def test_erf_save_with_overrides_and_removals(tmp_path):
    path = tmp_path / 'rem.mod'
    erf = ERFFile('MOD')
    erf.addRawResourceByName('keep.nss', b'keep')
    erf.addRawResourceByName('drop.nss', b'drop')
    erf.toFile(str(path))

    erf2 = ERFFile()
    erf2.fromFile(str(path))
    drop_key = ResourceManager.keyFromName('drop.nss')
    add_key = ResourceManager.keyFromName('added.nss')
    erf2.save_with_overrides(overrides={add_key: b'added'}, removals={drop_key})
    erf2.close()

    erf3 = ERFFile()
    erf3.fromFile(str(path))
    assert erf3.getEntryByNameAndExtension('keep', 'NSS') is not None
    assert erf3.getEntryByNameAndExtension('added', 'NSS') is not None
    assert erf3.getEntryByNameAndExtension('drop', 'NSS') is None
    erf3.close()
