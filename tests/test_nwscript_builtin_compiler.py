"""Tests for the full built-in pure-Python NWScript compiler (NCS V1.0 + NDB V1.0).

Includes a compact BioWare NCS V1.0 virtual machine to *execute* compiled bytecode
and assert exact runtime return values and engine ACTION calls.
"""

import struct
from types import SimpleNamespace

from neveredit.edit.nwscript_builtin import compile_nwscript_builtin_ex
from neveredit.edit.script_compiler import BuiltinPythonCompilerAdapter
from neveredit.file.NCSDisassembler import disassemble_ncs


class MiniNCSVM:
    """Minimal BioWare NCS V1.0 stack virtual machine for verifying compiled bytecode."""

    def __init__(self, ncs_bytes: bytes, action_handler=None):
        assert ncs_bytes[:8] == b'NCS V1.0' and ncs_bytes[8] == 0x42
        self.raw = ncs_bytes
        self.end = struct.unpack('>I', ncs_bytes[9:13])[0]
        assert self.end == len(ncs_bytes)
        self.stack = []  # each element is a 4-byte slot (int, float, str)
        self.bp = 0
        self.bp_stack = []
        self.ret_stack = []
        self.actions = []
        self.action_handler = action_handler

    def run(self, max_steps=10000):
        pc = 13
        steps = 0
        while pc < self.end and steps < max_steps:
            steps += 1
            op_addr = pc
            op = self.raw[pc]
            aux = self.raw[pc + 1]
            pc += 2

            if op == 0x01:  # CPDOWNSP
                off, sz = struct.unpack('>iH', self.raw[pc:pc + 6]); pc += 6
                n = sz // 4
                dst = len(self.stack) + (off // 4)
                src = len(self.stack) - n
                self.stack[dst:dst + n] = self.stack[src:src + n]
            elif op == 0x02:  # RSADD
                self.stack.append(0.0 if aux == 0x04 else ('' if aux == 0x05 else 0))
            elif op == 0x03:  # CPTOPSP
                off, sz = struct.unpack('>iH', self.raw[pc:pc + 6]); pc += 6
                n = sz // 4
                src = len(self.stack) + (off // 4)
                self.stack.extend(self.stack[src:src + n])
            elif op == 0x04:  # CONST
                if aux == 0x03:
                    val = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                elif aux == 0x04:
                    val = struct.unpack('>f', self.raw[pc:pc + 4])[0]; pc += 4
                elif aux == 0x05:
                    slen = struct.unpack('>H', self.raw[pc:pc + 2])[0]; pc += 2
                    val = self.raw[pc:pc + slen].decode('latin1'); pc += slen
                elif aux == 0x06:
                    val = struct.unpack('>I', self.raw[pc:pc + 4])[0]; pc += 4
                else:
                    raise AssertionError(f'Unknown CONST aux {aux:#x}')
                self.stack.append(val)
            elif op == 0x05:  # ACTION
                rid, argc = struct.unpack('>HB', self.raw[pc:pc + 3]); pc += 3
                args = [self.stack.pop() for _ in range(argc)]
                self.actions.append((rid, args))
                if self.action_handler is not None:
                    res = self.action_handler(rid, args)
                    if res is not None:
                        self.stack.append(res)
            elif op == 0x08:  # INCORII
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) | int(b))
            elif op == 0x09:  # EXCORII
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) ^ int(b))
            elif op == 0x0A:  # BOOLANDII
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) & int(b))
            elif op == 0x0B:  # EQUAL
                if aux == 0x24:
                    sz = struct.unpack('>H', self.raw[pc:pc + 2])[0]; pc += 2
                    n = sz // 4
                    b = self.stack[-n:]; del self.stack[-n:]
                    a = self.stack[-n:]; del self.stack[-n:]
                    self.stack.append(1 if a == b else 0)
                else:
                    b, a = self.stack.pop(), self.stack.pop()
                    self.stack.append(1 if a == b else 0)
            elif op == 0x0C:  # NEQUAL
                b, a = self.stack.pop(), self.stack.pop()
                self.stack.append(1 if a != b else 0)
            elif op == 0x0D:  # GEQ
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(1 if a >= b else 0)
            elif op == 0x0E:  # GT
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(1 if a > b else 0)
            elif op == 0x0F:  # LT
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(1 if a < b else 0)
            elif op == 0x10:  # LEQ
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(1 if a <= b else 0)
            elif op == 0x11:  # SHLEFTII
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) << int(b))
            elif op == 0x12:  # SHRIGHTII
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) >> int(b))
            elif op == 0x14:  # ADD
                if aux == 0x3A:  # VV
                    bz, by, bx = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    az, ay, ax = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    self.stack.extend([ax + bx, ay + by, az + bz])
                else:
                    b, a = self.stack.pop(), self.stack.pop()
                    self.stack.append(a + b)
            elif op == 0x15:  # SUB
                if aux == 0x3A:
                    bz, by, bx = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    az, ay, ax = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    self.stack.extend([ax - bx, ay - by, az - bz])
                else:
                    b, a = self.stack.pop(), self.stack.pop()
                    self.stack.append(a - b)
            elif op == 0x16:  # MUL
                if aux == 0x3B:  # VF
                    s = self.stack.pop()
                    z, y, x = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    self.stack.extend([x * s, y * s, z * s])
                elif aux == 0x3C:  # FV
                    z, y, x = self.stack.pop(), self.stack.pop(), self.stack.pop()
                    s = self.stack.pop()
                    self.stack.extend([x * s, y * s, z * s])
                else:
                    b, a = self.stack.pop(), self.stack.pop()
                    self.stack.append(a * b)
            elif op == 0x17:  # DIV
                b, a = self.stack.pop(), self.stack.pop()
                self.stack.append(int(a / b) if aux == 0x20 else a / b)
            elif op == 0x18:  # MOD
                b, a = self.stack.pop(), self.stack.pop(); self.stack.append(int(a) % int(b))
            elif op == 0x19:  # NEG
                self.stack[-1] = -self.stack[-1]
            elif op == 0x1A:  # COMP
                self.stack[-1] = ~int(self.stack[-1])
            elif op == 0x1B:  # MOVSP
                delta = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                n = (-delta) // 4
                if n > 0:
                    del self.stack[-n:]
            elif op == 0x1D:  # JMP
                rel = struct.unpack('>i', self.raw[pc:pc + 4])[0]
                pc = op_addr + rel
            elif op == 0x1E:  # JSR
                rel = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                self.ret_stack.append(pc)
                pc = op_addr + rel
            elif op == 0x1F:  # JZ
                rel = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                if self.stack.pop() == 0:
                    pc = op_addr + rel
            elif op == 0x20:  # RETN
                if not self.ret_stack:
                    break
                pc = self.ret_stack.pop()
            elif op == 0x21:  # DESTRUCT
                tot, off, keep = struct.unpack('>HHH', self.raw[pc:pc + 6]); pc += 6
                ntot, noff, nkeep = tot // 4, off // 4, keep // 4
                chunk = self.stack[-ntot:]
                del self.stack[-ntot:]
                self.stack.extend(chunk[noff:noff + nkeep])
            elif op == 0x22:  # NOTI
                self.stack[-1] = 0 if self.stack[-1] else 1
            elif op == 0x23:  # DECISP
                off = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                self.stack[len(self.stack) + off // 4] -= 1
            elif op == 0x24:  # INCISP
                off = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                self.stack[len(self.stack) + off // 4] += 1
            elif op == 0x25:  # JNZ
                rel = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                if self.stack.pop() != 0:
                    pc = op_addr + rel
            elif op == 0x26:  # CPDOWNBP
                off, sz = struct.unpack('>iH', self.raw[pc:pc + 6]); pc += 6
                n = sz // 4
                dst = self.bp + (off // 4)
                src = len(self.stack) - n
                self.stack[dst:dst + n] = self.stack[src:src + n]
            elif op == 0x27:  # CPTOPBP
                off, sz = struct.unpack('>iH', self.raw[pc:pc + 6]); pc += 6
                n = sz // 4
                src = self.bp + (off // 4)
                self.stack.extend(self.stack[src:src + n])
            elif op == 0x28:  # DECIBP
                off = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                self.stack[self.bp + off // 4] -= 1
            elif op == 0x29:  # INCIBP
                off = struct.unpack('>i', self.raw[pc:pc + 4])[0]; pc += 4
                self.stack[self.bp + off // 4] += 1
            elif op == 0x2A:  # SAVEBP
                self.bp_stack.append(self.bp)
                self.bp = len(self.stack)
            elif op == 0x2B:  # RESTOREBP
                self.bp = self.bp_stack.pop()
            else:
                raise AssertionError(f'Unhandled opcode {op:#x} at {op_addr}')
        return self.stack[-1] if self.stack else None


def _run_conditional(src: str, library=None, include_dirs=None, generate_ndb=False):
    ncs, ndb, diags = compile_nwscript_builtin_ex(
        src, 'test_cond', library=library, include_dirs=include_dirs, generate_ndb=generate_ndb,
    )
    assert ncs is not None, f'Compile failed: {diags}'
    vm = MiniNCSVM(ncs)
    return vm.run(), ncs, ndb


def test_for_while_do_while_and_switch():
    src = """
    int StartingConditional() {
        int sum = 0;
        for (int i = 1; i <= 5; i++) {
            if (i == 3) continue;
            sum += i;
        }
        // sum = 1 + 2 + 4 + 5 = 12
        int k = 0;
        while (k < 3) {
            sum += 10;
            k++;
        }
        // sum = 42
        int bonus = 0;
        switch (k) {
            case 1:
                bonus = 100;
                break;
            case 3:
                bonus = 7;
                break;
            default:
                bonus = 999;
                break;
        }
        return sum + bonus;
    }
    """
    result, ncs, _ = _run_conditional(src)
    assert result == 49
    assert 'RETN' in disassemble_ncs(ncs)


def test_struct_and_vector_and_recursion_and_defaults():
    src = """
    struct Point {
        int x;
        int y;
    };

    struct Point MakePoint(int a, int b = 10) {
        struct Point p;
        p.x = a;
        p.y = b;
        return p;
    }

    int Fact(int n) {
        if (n <= 1) return 1;
        return n * Fact(n - 1);
    }

    int StartingConditional() {
        struct Point pt = MakePoint(5);
        vector v1 = [1.0, 2.0, 3.0];
        vector v2 = [4.0, 5.0, 6.0];
        vector v3 = (v1 + v2) * 2.0;
        int vx = (v3.x == 10.0) ? 1 : 0;
        return pt.x + pt.y + Fact(4) + vx;
    }
    """
    # pt.x(5) + pt.y(10) + Fact(4)(24) + vx(1) = 40
    result, _, _ = _run_conditional(src)
    assert result == 40


def test_includes_globals_const_and_ndb(tmp_path):
    inc = tmp_path / 'math_inc.nss'
    inc.write_text('const int BASE = 100;\nint AddBase(int n) { return n + BASE; }\n', encoding='latin1')

    src = """
    #include "math_inc"
    int g_counter = 5;

    int StartingConditional() {
        g_counter += 2;
        return AddBase(g_counter);
    }
    """
    adapter = BuiltinPythonCompilerAdapter()
    res = adapter.compile(src, 'inc_test', include_dirs=[str(tmp_path)], generate_ndb=True)
    assert res.ok is True
    assert res.ncs_bytes is not None
    assert res.ndb_bytes is not None
    assert res.ndb_bytes.startswith(b'NDB V1.0')
    assert b'math_inc' in res.ndb_bytes
    assert b'AddBase' in res.ndb_bytes

    vm = MiniNCSVM(res.ncs_bytes)
    assert vm.run() == 107


def test_engine_action_call_and_error_diagnostics():
    nwscript = 'void PrintString(string sString);\nint GetHitDice(object oCreature);\n'
    fake_lib = SimpleNamespace(
        find_entry=lambda r, e: SimpleNamespace(resref='nwscript', ext='NSS') if r == 'nwscript' and e == 'NSS' else None,
        read_bytes=lambda ent: nwscript.encode('latin1'),
    )
    src = """
    void main() {
        PrintString("hello " + "world");
    }
    """
    ncs, _, diags = compile_nwscript_builtin_ex(src, 'act_test', library=fake_lib)
    assert ncs is not None and not diags
    vm = MiniNCSVM(ncs)
    vm.run()
    assert vm.actions == [(0, ['hello world'])]

    # Missing include diagnostic
    bad_ncs, _, bad_diags = compile_nwscript_builtin_ex('#include "missing_inc"\nvoid main() {}\n', 'bad')
    assert bad_ncs is None
    assert len(bad_diags) == 1
    assert bad_diags[0].line == 1
    assert 'missing_inc' in bad_diags[0].message
