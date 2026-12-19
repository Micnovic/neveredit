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
