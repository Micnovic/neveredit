"""Unit tests for MDL model inspection, compilation, and HAK import."""

import io
import os
import pytest

from neveredit.edit.codecs import TwoDACodec
from neveredit.edit.model_import import (
    ModelImportOptions,
    compile_mdl_bytes,
    import_model_into_hak,
    inspect_mdl_file,
    suggest_resref,
)
from neveredit.edit.module_factory import create_new_hak_file, create_new_module_file
from neveredit.file.GFFFile import GFFFile
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.vendor.cleanmodels import is_binary_mdl


MINIMAL_ASCII_MDL = """#MAXMODEL ASCII
filedependancy test_prop.max
newmodel test_prop
setsupermodel test_prop NULL
classification Character
setanimationscale 1.0
beginmodelgeom test_prop
  node dummy test_prop
    parent NULL
  endnode
  node trimesh box01
    parent test_prop
    position 0 0 0
    orientation 1 0 0 0
    bitmap prop_tex
    diffuse 1 1 1
    ambient 1 1 1
    verts 3
      0.0 0.0 0.0
      1.0 0.0 0.0
      0.0 1.0 0.0
    tverts 3
      0.0 0.0 0.0
      1.0 0.0 0.0
      0.0 1.0 0.0
    faces 1
      0 1 2 1 0 1 2 0
  endnode
endmodelgeom test_prop
donemodel test_prop
"""

BASE_PLACEABLES_2DA = (
    "2DA V2.0\r\n"
    "\r\n"
    "     Label      StrRef ModelName ShadowSize Static BodyBag\r\n"
    "0    Chair      123    plc_chair 1          0      0\r\n"
    "1    Table      124    plc_table 2          1      0\r\n"
).encode('latin1')


def test_suggest_resref_sanitizes_and_truncates():
    assert suggest_resref('My Cool Prop v2!') == 'my_cool_prop_v2'
    assert len(suggest_resref('a' * 30)) == 16


def test_compile_mdl_bytes_produces_binary():
    binary, warnings = compile_mdl_bytes(MINIMAL_ASCII_MDL.encode('latin1'))
    assert is_binary_mdl(binary)
    assert isinstance(warnings, list)


def test_inspect_mdl_discovers_pwk_and_texture(tmp_path):
    mdl_path = tmp_path / 'test_prop.mdl'
    pwk_path = tmp_path / 'test_prop.pwk'
    tex_path = tmp_path / 'prop_tex.dds'
    mdl_path.write_text(MINIMAL_ASCII_MDL, encoding='latin1')
    pwk_path.write_text('# walkmesh', encoding='latin1')
    tex_path.write_bytes(b'DDS ' + b'\x00' * 16)

    insp = inspect_mdl_file(str(mdl_path))
    assert insp.is_binary is False
    assert insp.model_name == 'test_prop'
    assert insp.suggested_resref == 'test_prop'
    assert 'prop_tex' in insp.texture_refs
    kinds = {(s.filename.lower(), s.kind) for s in insp.siblings}
    assert ('test_prop.pwk', 'pwk') in kinds
    assert ('prop_tex.dds', 'texture') in kinds


def test_import_model_into_hak_compiles_registers_2da_and_optional_utp(tmp_path):
    mdl_path = tmp_path / 'test_prop.mdl'
    pwk_path = tmp_path / 'test_prop.pwk'
    mdl_path.write_text(MINIMAL_ASCII_MDL, encoding='latin1')
    pwk_path.write_text('# walkmesh', encoding='latin1')

    hak_path = tmp_path / 'custom.hak'
    create_new_hak_file(hak_path, initial_files=[('placeables', '2DA', BASE_PLACEABLES_2DA)])

    lib = ResourceLibrary()
    lib.open_archive(str(hak_path))
    try:
        insp = inspect_mdl_file(str(mdl_path))
        opts = ModelImportOptions(
            resref='test_prop',
            label='Test Prop',
            compile_mdl=True,
            register_placeable=True,
            shadow_size=2,
            static=1,
            include_siblings=insp.siblings,
            create_utp=True,
        )
        res = import_model_into_hak(lib, insp, opts)
        assert res.compiled is True
        assert res.appearance_id == 2
        assert res.placeable_updated is False
        assert res.utp_created is True
        assert 'test_prop.mdl' in res.added_resources
        assert 'test_prop.pwk' in res.added_resources
        assert 'placeables.2da' in res.added_resources
        assert 'test_prop.utp' in res.added_resources

        mdl_entry = lib.find_entry('test_prop', 'MDL', source='module')
        assert mdl_entry is not None
        assert is_binary_mdl(lib.read_bytes(mdl_entry))

        assert lib.find_entry('test_prop', 'PWK', source='module') is not None

        p2da_entry = lib.find_entry('placeables', '2DA', source='module')
        table = TwoDACodec().decode(lib.read_bytes(p2da_entry))
        assert len(table.rows) == 3
        assert table.getEntry(2, 'ModelName') == 'test_prop'
        assert table.getEntry(2, 'Label') == 'Test_Prop'
        assert table.getEntry(2, 'ShadowSize') == '2'
        assert table.getEntry(2, 'Static') == '1'

        utp_entry = lib.find_entry('test_prop', 'UTP', source='module')
        assert utp_entry is not None
        gff = GFFFile()
        gff.fromFile(io.BytesIO(lib.read_bytes(utp_entry)), 0)
        assert gff.rootStructure['Appearance'] == 2

        # Re-importing same model updates existing placeables.2da row instead of duplicating
        opts2 = ModelImportOptions(
            resref='test_prop',
            label='Test Prop Updated',
            compile_mdl=True,
            register_placeable=True,
            shadow_size=3,
            static=0,
            create_utp=False,
        )
        res2 = import_model_into_hak(lib, insp, opts2)
        assert res2.appearance_id == 2
        assert res2.placeable_updated is True
        assert res2.utp_created is False
        table2 = TwoDACodec().decode(lib.read_bytes(lib.find_entry('placeables', '2DA', source='module')))
        assert len(table2.rows) == 3
        assert table2.getEntry(2, 'Label') == 'Test_Prop_Updated'
    finally:
        lib.close_archive()


def test_import_model_rejects_non_hak_archive(tmp_path):
    mdl_path = tmp_path / 'test_prop.mdl'
    mdl_path.write_text(MINIMAL_ASCII_MDL, encoding='latin1')
    mod_path = tmp_path / 'test.mod'
    create_new_module_file(mod_path, name='Test')

    lib = ResourceLibrary()
    lib.open_archive(str(mod_path))
    try:
        with pytest.raises(ValueError, match='\\.hak'):
            import_model_into_hak(lib, str(mdl_path), ModelImportOptions(resref='test_prop'))
    finally:
        lib.close_archive()
