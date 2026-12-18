"""Tests for Stage 4: Find in Module, Build Module, NCS disassembler, Script Wizard, extra viewers."""

import struct
import pytest

wx = pytest.importorskip('wx')

from neveredit.edit import add_area_to_module, create_new_module_file
from neveredit.edit.module_builder import build_module_report
from neveredit.file.NCSDisassembler import disassemble_ncs
from neveredit.modernui.extra_viewers import (
    MDLViewerPanel,
    NCSViewerPanel,
    SETViewerPanel,
    SSFViewerPanel,
    parse_ssf_bytes,
)
from neveredit.modernui.find_in_module import search_module_resources
from neveredit.modernui.resource_model import ResourceLibrary
from neveredit.modernui.script_wizard import SCRIPT_WIZARD_TEMPLATES, generate_wizard_script
from neveredit.modernui.tlk_editor import TLKEditorPanel


@pytest.fixture(scope='module')
def wx_app():
    return wx.App.Get() or wx.App(False)


def _sample_ncs_bytes():
    # Header: 'NCS V1.0' + 0x42 + 4-byte total size (big-endian)
    # Body: CONSTI 42 (04 03 0000002A) + RETN (20 00)
    body = b'\x04\x03' + struct.pack('>i', 42) + b'\x20\x00'
    total = 13 + len(body)
    return b'NCS V1.0\x42' + struct.pack('>I', total) + body


def _sample_ssf_bytes():
    # Header: 'SSF V1.0' + count=1 + table_off=16 + offset=20 + 16B resref + 4B strref
    resref = b'vs_hello'.ljust(16, b'\0')
    return b'SSF V1.0' + struct.pack('<III', 1, 16, 20) + resref + struct.pack('<i', 123)


def test_disassemble_ncs():
    asm = disassemble_ncs(_sample_ncs_bytes())
    assert 'CONSTI' in asm
    assert '42' in asm
    assert 'RETN' in asm


def test_script_wizard_templates():
    for tid, _label, _param_lbl, default_param in SCRIPT_WIZARD_TEMPLATES:
        code = generate_wizard_script(tid, default_param)
        assert 'main()' in code or 'StartingConditional()' in code


def test_find_in_module_and_build_report(tmp_path):
    mod_path = tmp_path / 'stage4.mod'
    create_new_module_file(mod_path, name='Stage4')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource('quest_script', 'NSS', b'void main() { /* MAGIC_TOKEN */ }\n')
    add_area_to_module(lib, 'start_area', name='Start', width=2, height=2)

    hits = search_module_resources(lib, 'MAGIC_TOKEN')
    assert len(hits) == 1
    assert hits[0].entry.resref == 'quest_script'

    report = build_module_report(lib, compile_scripts=False)
    # Mod_Entry_Area is empty -> warning, no errors
    assert report.ok is True
    assert any('Mod_Entry_Area' in i.message for i in report.issues)
    lib.close()


def test_stage4_viewers(wx_app):
    assert parse_ssf_bytes(_sample_ssf_bytes()) == [(0, 'vs_hello', 123)]
    frame = wx.Frame(None)
    try:
        tlk = TLKEditorPanel(frame, ['0: Hello', '1: World'])
        assert tlk.list_ctrl.GetItemCount() == 2

        ssf = SSFViewerPanel(frame, _sample_ssf_bytes())
        assert ssf.list_ctrl.GetItemCount() == 1

        set_v = SETViewerPanel(frame, '[TILE0]\nModel=ttr01_a01_01\nImageMap2D=ttr01_a01_01\n')
        assert set_v.list_ctrl.GetItemCount() == 1

        mdl_v = MDLViewerPanel(frame, 'newmodel hero\nsetsupermodel hero NULL\nnode trimesh body\nnewanim idle\n')
        assert mdl_v.list_ctrl.GetItemCount() == 2

        ncs_v = NCSViewerPanel(frame, _sample_ncs_bytes())
        assert 'CONSTI' in ncs_v.text.GetValue()
    finally:
        frame.Destroy()
