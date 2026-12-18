"""Tests for the NWScript compiler adapter."""

import os
import stat
import sys

from neveredit.edit import (
    compile_all_scripts,
    compile_script,
    create_new_module_file,
    find_script_compiler,
    is_compilable_script,
    parse_compiler_output,
)
from neveredit.modernui.resource_model import ResourceLibrary


def _make_mock_compiler(tmp_path, name='nwn_script_comp'):
    """Create a tiny executable Python script pretending to be nwn_script_comp."""
    script = tmp_path / name
    code = f"""#!{sys.executable}
import os, sys

args = sys.argv[1:]
out_ncs = None
src = None
inc_dirs = []
i = 0
while i < len(args):
    if args[i] == '-o' and i + 1 < len(args):
        out_ncs = args[i + 1]
        i += 2
    elif args[i] == '-i' and i + 1 < len(args):
        inc_dirs.append(args[i + 1])
        i += 2
    elif args[i] in ('-n',):
        i += 2
    elif args[i].startswith('-'):
        i += 1
    else:
        src = args[i]
        i += 1

with open(src, 'r', encoding='latin1') as f:
    text = f.read()

if 'SYNTAX_ERROR' in text:
    print(f"{{os.path.basename(src)}}(2): Error: Undefined identifier 'SYNTAX_ERROR'")
    sys.exit(1)

if '#include "my_inc"' in text:
    found = any(os.path.isfile(os.path.join(d, 'my_inc.nss')) for d in inc_dirs)
    if not found:
        print(f"{{os.path.basename(src)}}(1): Error: Could not find include file my_inc")
        sys.exit(1)

with open(out_ncs, 'wb') as out:
    out.write(b'NCS V1.0\\x42' + text.encode('latin1'))
sys.exit(0)
"""
    script.write_text(code, encoding='utf-8')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def test_is_compilable_script():
    assert is_compilable_script('void main() {}') is True
    assert is_compilable_script('int StartingConditional() { return TRUE; }') is True
    assert is_compilable_script('int Helper(int x) { return x + 1; }') is False
    assert is_compilable_script('// void main() {}\n/* int StartingConditional() {} */') is False


def test_parse_compiler_output():
    sample = (
        'test.nss(12): Error: Undeclared identifier "x"\n'
        'test.nss(15): Warning: Unused variable "y"\n'
        'ERROR: Fatal failure\n'
    )
    diags = parse_compiler_output(sample)
    assert len(diags) == 3
    assert diags[0].filename == 'test.nss'
    assert diags[0].line == 12
    assert diags[0].severity == 'error'
    assert diags[1].severity == 'warning'
    assert diags[1].line == 15
    assert diags[2].severity == 'error'
    assert diags[2].line is None


def test_find_script_compiler(tmp_path):
    comp = _make_mock_compiler(tmp_path)
    assert find_script_compiler(preferred_path=comp) == os.path.abspath(comp)
    assert find_script_compiler(env={'NWN_SCRIPT_COMP': comp}) == os.path.abspath(comp)
    assert find_script_compiler(nwn_dir=str(tmp_path)) == os.path.abspath(comp)


def test_compile_script_success_error_and_includes(tmp_path):
    comp = _make_mock_compiler(tmp_path)
    mod_path = tmp_path / 'scripts.mod'
    create_new_module_file(mod_path, name='Scripts')
    lib = ResourceLibrary()
    lib.open_archive(mod_path)
    lib.add_module_resource('my_inc', 'NSS', b'int Helper() { return 42; }\n')
    lib.add_module_resource('ok_script', 'NSS', b'#include "my_inc"\nvoid main() {}\n')
    lib.add_module_resource('bad_script', 'NSS', b'void main() {\nSYNTAX_ERROR;\n}\n')

    ok_res = compile_script(
        '#include "my_inc"\nvoid main() {}\n',
        'ok_script',
        library=lib,
        compiler_path=comp,
    )
    assert ok_res.ok is True
    assert ok_res.ncs_bytes is not None
    assert ok_res.ncs_bytes.startswith(b'NCS V1.0')

    bad_res = compile_script(
        'void main() {\nSYNTAX_ERROR;\n}\n',
        'bad_script',
        library=lib,
        compiler_path=comp,
    )
    assert bad_res.ok is False
    assert len(bad_res.diagnostics) == 1
    assert bad_res.diagnostics[0].line == 2

    all_res = compile_all_scripts(lib, compiler_path=comp)
    # my_inc has no main/StartingConditional so only 2 scripts are compiled
    assert len(all_res) == 2
    by_name = {r.resref: r for r in all_res}
    assert by_name['ok_script'].ok is True
    assert by_name['bad_script'].ok is False
    lib.close()
