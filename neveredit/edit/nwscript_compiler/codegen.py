"""Semantic analyzer, BioWare NCS V1.0 bytecode emitter, and NDB V1.0 debug generator."""

from dataclasses import dataclass, field
import re
import struct
from typing import Dict, List, Optional, Tuple

from .ast_nodes import (
    AssignExpr,
    BinaryExpr,
    BlockStmt,
    BreakStmt,
    CallExpr,
    ContinueStmt,
    DoWhileStmt,
    Expr,
    ExprStmt,
    FloatLit,
    ForStmt,
    FuncDecl,
    IdentExpr,
    IfStmt,
    IntLit,
    MemberExpr,
    Program,
    ReturnStmt,
    SourceLoc,
    Stmt,
    StringLit,
    StructDef,
    SwitchStmt,
    TernaryExpr,
    TypeRef,
    UnaryExpr,
    UpdateExpr,
    VarDecl,
    VarDeclStmt,
    VectorLit,
    WhileStmt,
)
from .lexer import NWSCompileError, preprocess_and_tokenize
from .parser import Parser


# ---- BioWare NCS V1.0 type codes ----
_RSADD_TYPE = {
    'int': 0x03,
    'float': 0x04,
    'string': 0x05,
    'object': 0x06,
    'effect': 0x10,
    'event': 0x11,
    'location': 0x12,
    'talent': 0x13,
    'itemproperty': 0x14,
    'action': 0x03,
    'json': 0x15,
    'sqlquery': 0x16,
    'cassowary': 0x17,
}

_NDB_TYPE_CODE = {
    'void': 'v',
    'int': 'i',
    'float': 'f',
    'string': 's',
    'object': 'o',
    'vector': 'v',
    'effect': 'e0',
    'event': 'e1',
    'location': 'e2',
    'talent': 'e3',
    'itemproperty': 'e4',
}

_BUILTIN_CONSTS: Dict[str, Tuple[TypeRef, object]] = {
    'TRUE': (TypeRef('int'), 1),
    'FALSE': (TypeRef('int'), 0),
    'OBJECT_SELF': (TypeRef('object'), 0x7F000000),
    'OBJECT_INVALID': (TypeRef('object'), 0x7F000000),
    'PI': (TypeRef('float'), 3.14159265),
}

_FUNC_DECL_RE = re.compile(
    r'^\s*(void|int|float|string|object|location|effect|event|talent|'
    r'itemproperty|action|vector|json|sqlquery|cassowary)\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*;'
)
_CONST_DECL_RE = re.compile(
    r'^\s*(int|float|string)\s+([A-Za-z_]\w*)\s*=\s*([^;]+);'
)


@dataclass
class EngineRoutine:
    routine_id: int
    name: str
    return_type: TypeRef
    params: List[Tuple[TypeRef, Optional[object]]]  # (type_ref, default_value_or_None)


@dataclass
class VarInfo:
    name: str
    type_ref: TypeRef
    size: int
    slot_pos: int  # sp-from-frame-start for locals/params, or bp-relative negative offset for globals
    is_global: bool
    is_const: bool = False
    const_val: object = None


@dataclass
class StructLayout:
    name: str
    size: int
    fields: Dict[str, Tuple[TypeRef, int, int]]  # field_name -> (type_ref, byte_offset, size)
    ordered_fields: List[Tuple[str, TypeRef, int, int]]


@dataclass
class LoopContext:
    break_label: str
    continue_label: Optional[str]
    target_sp: int


def _parse_default_literal(tname: str, raw: str):
    s = raw.strip()
    if tname == 'int':
        if s == 'TRUE':
            return 1
        if s == 'FALSE':
            return 0
        try:
            return int(s, 0)
        except ValueError:
            return 0
    if tname == 'float':
        try:
            return float(s.rstrip('fF'))
        except ValueError:
            return 0.0
    if tname == 'string':
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            return s[1:-1]
        return ''
    if tname == 'object':
        return 0x7F000000
    if tname == 'vector':
        return (0.0, 0.0, 0.0)
    return 0


def _index_nwscript(library=None) -> Tuple[Dict[str, EngineRoutine], Dict[str, Tuple[TypeRef, object]]]:
    """Parse ``nwscript.nss`` from *library* for engine routines and constants."""
    routines: Dict[str, EngineRoutine] = {}
    consts: Dict[str, Tuple[TypeRef, object]] = dict(_BUILTIN_CONSTS)
    if library is None:
        return routines, consts
    entry = library.find_entry('nwscript', 'NSS')
    if entry is None:
        return routines, consts
    try:
        text = library.read_bytes(entry).decode('latin1', errors='replace')
    except Exception:
        return routines, consts

    rid = 0
    for line in text.splitlines():
        code = line.split('//', 1)[0].strip()
        if not code or code.startswith('#'):
            continue
        cm = _CONST_DECL_RE.match(code)
        if cm:
            ct, cname, cval = cm.group(1), cm.group(2), cm.group(3).strip()
            consts[cname] = (TypeRef(ct), _parse_default_literal(ct, cval))
            continue
        fm = _FUNC_DECL_RE.match(code)
        if fm:
            ret_t = TypeRef(fm.group(1))
            fname = fm.group(2)
            raw_params = fm.group(3).strip()
            params: List[Tuple[TypeRef, Optional[object]]] = []
            if raw_params:
                for p in raw_params.split(','):
                    p = p.strip()
                    if not p:
                        continue
                    default_val = None
                    if '=' in p:
                        left, right = p.split('=', 1)
                        pt = left.strip().split()[0]
                        default_val = _parse_default_literal(pt, right.strip())
                    else:
                        pt = p.split()[0]
                    params.append((TypeRef(pt), default_val))
            routines[fname] = EngineRoutine(rid, fname, ret_t, params)
            rid += 1
    return routines, consts


class NCSCodeGenerator:
    """Compile a parsed NWScript :class:`Program` into NCS V1.0 bytes + optional NDB V1.0."""

    def __init__(self, program: Program, file_table: List[str], library=None):
        self.program = program
        self.file_table = file_table
        self.routines, self.engine_consts = _index_nwscript(library)

        self.code = bytearray()
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, int, str]] = []  # (instr_start, patch_pos, label)
        self._label_seq = 0

        self.structs: Dict[str, StructLayout] = {}
        self.globals: Dict[str, VarInfo] = {}
        self.global_size = 0
        self.functions: Dict[str, FuncDecl] = {}
        self.func_labels: Dict[str, str] = {}

        # Per-function state
        self.sp = 0
        self.scopes: List[Dict[str, VarInfo]] = []
        self.loops: List[LoopContext] = []
        self.cur_func: Optional[FuncDecl] = None
        self.cur_ret_size = 0

        # NDB debug records
        self.ndb_funcs: List[Tuple[str, int, int, TypeRef, List[TypeRef]]] = []
        self.ndb_vars: List[Tuple[str, TypeRef, int, int, int]] = []  # (name, type, start_pc, end_pc, stack_off)
        self.ndb_lines: List[Tuple[int, int, int, int]] = []  # (file_idx, line, start_pc, end_pc)

    # ------------------------------------------------------------------
    # Low-level bytecode emission
    # ------------------------------------------------------------------
    def _new_label(self, prefix: str = 'L') -> str:
        self._label_seq += 1
        return '{}_{}'.format(prefix, self._label_seq)

    def _mark(self, label: str):
        self.labels[label] = len(self.code)

    def _pc(self) -> int:
        return 13 + len(self.code)

    def _emit_jump(self, opcode: int, label: str):
        instr_start = len(self.code)
        self.code.extend((opcode, 0x00))
        patch_pos = len(self.code)
        self.code.extend(b'\x00\x00\x00\x00')
        self.fixups.append((instr_start, patch_pos, label))

    def _patch_jumps(self):
        for instr_start, patch_pos, label in self.fixups:
            if label not in self.labels:
                raise RuntimeError('Unresolved label: {}'.format(label))
            rel = self.labels[label] - instr_start
            self.code[patch_pos:patch_pos + 4] = struct.pack('>i', rel)

    def _emit_const_int(self, val: int):
        self.code.extend((0x04, 0x03))
        self.code.extend(struct.pack('>i', int(val)))
        self.sp += 4

    def _emit_const_float(self, val: float):
        self.code.extend((0x04, 0x04))
        self.code.extend(struct.pack('>f', float(val)))
        self.sp += 4

    def _emit_const_string(self, val: str):
        raw = str(val).encode('latin1', errors='replace')
        self.code.extend((0x04, 0x05))
        self.code.extend(struct.pack('>H', len(raw)))
        self.code.extend(raw)
        self.sp += 4

    def _emit_const_object(self, val: int):
        self.code.extend((0x04, 0x06))
        self.code.extend(struct.pack('>I', int(val) & 0xFFFFFFFF))
        self.sp += 4

    def _emit_rsadd(self, type_ref: TypeRef):
        if type_ref.name == 'void':
            return
        if type_ref.name == 'vector':
            for _ in range(3):
                self.code.extend((0x02, 0x04))
                self.sp += 4
            return
        if type_ref.is_struct:
            layout = self.structs[type_ref.name]
            for _, ftype, _, _ in layout.ordered_fields:
                self._emit_rsadd(ftype)
            return
        tcode = _RSADD_TYPE.get(type_ref.name, 0x03)
        self.code.extend((0x02, tcode))
        self.sp += 4

    def _emit_cptopsp(self, offset: int, size: int):
        self.code.extend((0x03, 0x01))
        self.code.extend(struct.pack('>iH', int(offset), int(size)))
        self.sp += size

    def _emit_cpdownsp(self, offset: int, size: int):
        self.code.extend((0x01, 0x01))
        self.code.extend(struct.pack('>iH', int(offset), int(size)))

    def _emit_cptopbp(self, offset: int, size: int):
        self.code.extend((0x27, 0x01))
        self.code.extend(struct.pack('>iH', int(offset), int(size)))
        self.sp += size

    def _emit_cpdownbp(self, offset: int, size: int):
        self.code.extend((0x26, 0x01))
        self.code.extend(struct.pack('>iH', int(offset), int(size)))

    def _emit_movsp(self, delta: int):
        if delta == 0:
            return
        self.code.extend((0x1B, 0x00))
        self.code.extend(struct.pack('>i', int(delta)))
        self.sp += delta

    def _emit_destruct(self, total_size: int, keep_offset: int, keep_size: int):
        self.code.extend((0x21, 0x01))
        self.code.extend(struct.pack('>HHH', int(total_size), int(keep_offset), int(keep_size)))
        self.sp = self.sp - total_size + keep_size

    def _emit_action(self, routine_id: int, argc: int):
        self.code.extend((0x05, 0x00))
        self.code.extend(struct.pack('>HB', int(routine_id), int(argc)))

    def _emit_retn(self):
        self.code.extend((0x20, 0x00))

    # ------------------------------------------------------------------
    # Type helpers
    # ------------------------------------------------------------------
    def _type_size(self, type_ref: TypeRef) -> int:
        if type_ref.name == 'void':
            return 0
        if type_ref.name == 'vector':
            return 12
        if type_ref.is_struct:
            if type_ref.name not in self.structs:
                raise NWSCompileError('', 1, 'Unknown struct type {!r}'.format(type_ref.name))
            return self.structs[type_ref.name].size
        return 4

    def _resolve_structs(self):
        for sdef in self.program.structs:
            fields: Dict[str, Tuple[TypeRef, int, int]] = {}
            ordered: List[Tuple[str, TypeRef, int, int]] = []
            offset = 0
            for f in sdef.fields:
                if f.name in fields:
                    raise NWSCompileError(f.loc.filename, f.loc.line, 'Duplicate struct field {!r}'.format(f.name))
                sz = self._type_size(f.type_ref)
                fields[f.name] = (f.type_ref, offset, sz)
                ordered.append((f.name, f.type_ref, offset, sz))
                offset += sz
            self.structs[sdef.name] = StructLayout(sdef.name, offset, fields, ordered)

    def _lookup_var(self, name: str) -> Optional[VarInfo]:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return self.globals.get(name)

    def _eval_const_expr(self, expr: Expr) -> Optional[Tuple[TypeRef, object]]:
        if isinstance(expr, IntLit):
            return TypeRef('int'), expr.value
        if isinstance(expr, FloatLit):
            return TypeRef('float'), expr.value
        if isinstance(expr, StringLit):
            return TypeRef('string'), expr.value
        if isinstance(expr, IdentExpr):
            v = self._lookup_var(expr.name)
            if v is not None and v.is_const:
                return v.type_ref, v.const_val
            if expr.name in self.engine_consts:
                return self.engine_consts[expr.name]
        if isinstance(expr, UnaryExpr) and expr.op in ('-', '+', '!', '~'):
            inner = self._eval_const_expr(expr.operand)
            if inner is not None:
                t, val = inner
                if expr.op == '-':
                    return t, -val
                if expr.op == '+':
                    return t, +val
                if expr.op == '!' and t.name == 'int':
                    return t, 0 if val else 1
                if expr.op == '~' and t.name == 'int':
                    return t, ~int(val)
        return None

    # ------------------------------------------------------------------
    # Top-level compilation
    # ------------------------------------------------------------------
    def compile(self, generate_ndb: bool = False) -> Tuple[bytes, Optional[bytes]]:
        self._resolve_structs()

        # Index functions (definitions win over prototypes)
        for fn in self.program.functions:
            if fn.name not in self.functions or fn.body is not None:
                self.functions[fn.name] = fn
            if fn.name not in self.func_labels:
                self.func_labels[fn.name] = self._new_label('fn_' + fn.name)

        entry_fn = self.functions.get('main') or self.functions.get('StartingConditional')
        if entry_fn is None or entry_fn.body is None:
            raise NWSCompileError(
                self.file_table[0] if self.file_table else 'script.nss',
                1,
                'No entry point found (expected "void main()" or "int StartingConditional()")',
            )

        # Register global constants & non-const global variables
        non_const_globals: List[VarDecl] = []
        for g in self.program.globals:
            if g.is_const and g.init is not None:
                cv = self._eval_const_expr(g.init)
                if cv is not None:
                    self.globals[g.name] = VarInfo(
                        g.name, g.type_ref, self._type_size(g.type_ref),
                        0, is_global=True, is_const=True, const_val=cv[1],
                    )
                    continue
            non_const_globals.append(g)

        total_gsize = sum(self._type_size(g.type_ref) for g in non_const_globals)
        self.global_size = total_gsize
        cur_gpos = 0
        for g in non_const_globals:
            sz = self._type_size(g.type_ref)
            self.globals[g.name] = VarInfo(
                g.name, g.type_ref, sz, cur_gpos - total_gsize, is_global=True,
            )
            cur_gpos += sz

        # Entry prologue
        is_cond = (entry_fn.name == 'StartingConditional')
        if is_cond:
            self._emit_rsadd(TypeRef('int'))
            self.sp = 0  # Reset conceptual SP for prologue

        if non_const_globals:
            globals_lbl = self._new_label('globals')
            self._emit_jump(0x1E, globals_lbl)  # JSR #globals
            self._emit_retn()
            self._mark(globals_lbl)
            self.sp = 0
            for g in non_const_globals:
                self._emit_rsadd(g.type_ref)
                if g.init is not None:
                    val_t = self._emit_expr(g.init)
                    sz = self._type_size(g.type_ref)
                    self._coerce(val_t, g.type_ref, g.loc)
                    self._emit_cpdownsp(-sz * 2, sz)
                    self._emit_movsp(-sz)
            self.code.extend((0x2A, 0x00))  # SAVEBP
            if is_cond:
                self._emit_rsadd(TypeRef('int'))
            self._emit_jump(0x1E, self.func_labels[entry_fn.name])
            if is_cond:
                # Copy return value down to outer StartingConditional return slot
                self._emit_cpdownsp(-(total_gsize + 4 + 4), 4)
                self._emit_movsp(-4)
            self.code.extend((0x2B, 0x00))  # RESTOREBP
            self._emit_movsp(-total_gsize)
            self._emit_retn()
        else:
            self._emit_jump(0x1E, self.func_labels[entry_fn.name])
            self._emit_retn()

        # Emit all defined functions
        for fn in self.functions.values():
            if fn.body is not None:
                self._emit_function(fn)

        self._patch_jumps()
        total_size = 13 + len(self.code)
        header = b'NCS V1.0\x42' + struct.pack('>I', total_size)
        ncs_bytes = bytes(header + self.code)
        ndb_bytes = self._build_ndb() if generate_ndb else None
        return ncs_bytes, ndb_bytes

    def _emit_function(self, fn: FuncDecl):
        self._mark(self.func_labels[fn.name])
        start_pc = self._pc()
        self.cur_func = fn
        ret_sz = self._type_size(fn.return_type)
        self.cur_ret_size = ret_sz

        # Caller placed return slot [0, ret_sz) and params [ret_sz, ret_sz + param_sz)
        self.sp = ret_sz
        param_scope: Dict[str, VarInfo] = {}
        for p in fn.params:
            psz = self._type_size(p.type_ref)
            param_scope[p.name] = VarInfo(p.name, p.type_ref, psz, self.sp, is_global=False)
            self.sp += psz

        self.scopes = [param_scope]
        self.loops = []

        self._emit_block(fn.body, create_scope=True)

        # Implicit return at end of function
        if ret_sz > 0:
            self._emit_rsadd(fn.return_type)
            self._emit_cpdownsp(0 - self.sp, ret_sz)
            self._emit_movsp(-(self.sp - ret_sz))
        else:
            self._emit_movsp(-self.sp)
        self._emit_retn()

        end_pc = self._pc()
        self.ndb_funcs.append((fn.name, start_pc, end_pc, fn.return_type, [p.type_ref for p in fn.params]))
        self.scopes = []
        self.cur_func = None

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------
    def _emit_block(self, block: BlockStmt, create_scope: bool = True):
        saved_sp = self.sp
        if create_scope:
            self.scopes.append({})
        for stmt in block.stmts:
            self._emit_stmt(stmt)
        if create_scope:
            self.scopes.pop()
            if self.sp > saved_sp:
                self._emit_movsp(saved_sp - self.sp)

    def _emit_stmt(self, stmt: Stmt):
        line_start = self._pc()
        if isinstance(stmt, BlockStmt):
            self._emit_block(stmt, create_scope=True)
        elif isinstance(stmt, VarDeclStmt):
            for decl in stmt.decls:
                self._emit_local_var(decl)
        elif isinstance(stmt, ExprStmt):
            if stmt.expr is not None:
                t = self._emit_expr(stmt.expr)
                sz = self._type_size(t)
                if sz > 0:
                    self._emit_movsp(-sz)
        elif isinstance(stmt, IfStmt):
            self._emit_if(stmt)
        elif isinstance(stmt, WhileStmt):
            self._emit_while(stmt)
        elif isinstance(stmt, DoWhileStmt):
            self._emit_do_while(stmt)
        elif isinstance(stmt, ForStmt):
            self._emit_for(stmt)
        elif isinstance(stmt, SwitchStmt):
            self._emit_switch(stmt)
        elif isinstance(stmt, BreakStmt):
            if not self.loops:
                raise NWSCompileError(stmt.loc.filename, stmt.loc.line, '"break" outside loop or switch')
            ctx = self.loops[-1]
            if self.sp > ctx.target_sp:
                self._emit_movsp(ctx.target_sp - self.sp)
            self._emit_jump(0x1D, ctx.break_label)
        elif isinstance(stmt, ContinueStmt):
            target = next((c for c in reversed(self.loops) if c.continue_label is not None), None)
            if target is None:
                raise NWSCompileError(stmt.loc.filename, stmt.loc.line, '"continue" outside loop')
            if self.sp > target.target_sp:
                self._emit_movsp(target.target_sp - self.sp)
            self._emit_jump(0x1D, target.continue_label)
        elif isinstance(stmt, ReturnStmt):
            self._emit_return(stmt)

        line_end = self._pc()
        loc = getattr(stmt, 'loc', None)
        if loc is not None and line_end > line_start:
            self.ndb_lines.append((loc.file_idx, loc.line, line_start, line_end))

    def _emit_local_var(self, decl: VarDecl):
        if decl.is_const and decl.init is not None:
            cv = self._eval_const_expr(decl.init)
            if cv is not None:
                self.scopes[-1][decl.name] = VarInfo(
                    decl.name, decl.type_ref, self._type_size(decl.type_ref),
                    0, is_global=False, is_const=True, const_val=cv[1],
                )
                return
        slot_pos = self.sp
        sz = self._type_size(decl.type_ref)
        if decl.init is not None:
            val_t = self._emit_expr(decl.init)
            self._coerce(val_t, decl.type_ref, decl.loc)
        else:
            self._emit_rsadd(decl.type_ref)
        self.scopes[-1][decl.name] = VarInfo(decl.name, decl.type_ref, sz, slot_pos, is_global=False)

    def _emit_if(self, stmt: IfStmt):
        else_lbl = self._new_label('else')
        end_lbl = self._new_label('endif')
        self._emit_condition(stmt.cond)
        self._emit_jump(0x1F, else_lbl if stmt.else_branch else end_lbl)  # JZ
        self.sp -= 4
        saved_sp = self.sp
        self._emit_stmt(stmt.then_branch)
        if self.sp > saved_sp:
            self._emit_movsp(saved_sp - self.sp)
        if stmt.else_branch is not None:
            self._emit_jump(0x1D, end_lbl)
            self._mark(else_lbl)
            self.sp = saved_sp
            self._emit_stmt(stmt.else_branch)
            if self.sp > saved_sp:
                self._emit_movsp(saved_sp - self.sp)
        self._mark(end_lbl)
        self.sp = saved_sp

    def _emit_while(self, stmt: WhileStmt):
        cond_lbl = self._new_label('while_cond')
        end_lbl = self._new_label('while_end')
        saved_sp = self.sp
        self._mark(cond_lbl)
        self._emit_condition(stmt.cond)
        self._emit_jump(0x1F, end_lbl)
        self.sp -= 4
        self.loops.append(LoopContext(end_lbl, cond_lbl, saved_sp))
        self._emit_stmt(stmt.body)
        self.loops.pop()
        if self.sp > saved_sp:
            self._emit_movsp(saved_sp - self.sp)
        self._emit_jump(0x1D, cond_lbl)
        self._mark(end_lbl)
        self.sp = saved_sp

    def _emit_do_while(self, stmt: DoWhileStmt):
        body_lbl = self._new_label('do_body')
        cond_lbl = self._new_label('do_cond')
        end_lbl = self._new_label('do_end')
        saved_sp = self.sp
        self._mark(body_lbl)
        self.loops.append(LoopContext(end_lbl, cond_lbl, saved_sp))
        self._emit_stmt(stmt.body)
        self.loops.pop()
        if self.sp > saved_sp:
            self._emit_movsp(saved_sp - self.sp)
        self._mark(cond_lbl)
        self._emit_condition(stmt.cond)
        self._emit_jump(0x25, body_lbl)  # JNZ
        self.sp -= 4
        self._mark(end_lbl)
        self.sp = saved_sp

    def _emit_for(self, stmt: ForStmt):
        cond_lbl = self._new_label('for_cond')
        step_lbl = self._new_label('for_step')
        end_lbl = self._new_label('for_end')
        outer_sp = self.sp
        self.scopes.append({})
        if stmt.init is not None:
            self._emit_stmt(stmt.init)
        loop_sp = self.sp
        self._mark(cond_lbl)
        if stmt.cond is not None:
            self._emit_condition(stmt.cond)
            self._emit_jump(0x1F, end_lbl)
            self.sp -= 4
        self.loops.append(LoopContext(end_lbl, step_lbl, loop_sp))
        self._emit_stmt(stmt.body)
        self.loops.pop()
        if self.sp > loop_sp:
            self._emit_movsp(loop_sp - self.sp)
        self._mark(step_lbl)
        if stmt.step is not None:
            t = self._emit_expr(stmt.step)
            sz = self._type_size(t)
            if sz > 0:
                self._emit_movsp(-sz)
        self._emit_jump(0x1D, cond_lbl)
        self._mark(end_lbl)
        self.sp = loop_sp
        self.scopes.pop()
        if self.sp > outer_sp:
            self._emit_movsp(outer_sp - self.sp)

    def _emit_switch(self, stmt: SwitchStmt):
        end_lbl = self._new_label('switch_end')
        outer_sp = self.sp
        sw_type = self._emit_expr(stmt.expr)
        if sw_type.name != 'int':
            raise NWSCompileError(stmt.loc.filename, stmt.loc.line, 'switch expression must be int')
        sw_sp = self.sp

        case_labels = [self._new_label('case') for _ in stmt.cases]
        default_lbl = end_lbl
        for idx, clause in enumerate(stmt.cases):
            if clause.expr is None:
                default_lbl = case_labels[idx]
            else:
                self._emit_cptopsp(-4, 4)
                ct = self._emit_expr(clause.expr)
                if ct.name != 'int':
                    raise NWSCompileError(clause.loc.filename, clause.loc.line, 'case value must be int')
                self.code.extend((0x0B, 0x20))  # EQUALII
                self.sp -= 4
                self._emit_jump(0x25, case_labels[idx])  # JNZ
                self.sp -= 4
        self._emit_jump(0x1D, default_lbl)

        self.loops.append(LoopContext(end_lbl, None, sw_sp))
        for idx, clause in enumerate(stmt.cases):
            self._mark(case_labels[idx])
            self.sp = sw_sp
            for s in clause.stmts:
                self._emit_stmt(s)
        self.loops.pop()

        self._mark(end_lbl)
        self.sp = sw_sp
        self._emit_movsp(outer_sp - self.sp)

    def _emit_return(self, stmt: ReturnStmt):
        ret_sz = self.cur_ret_size
        if stmt.expr is not None:
            if ret_sz == 0:
                raise NWSCompileError(stmt.loc.filename, stmt.loc.line, 'Cannot return a value from void function')
            val_t = self._emit_expr(stmt.expr)
            self._coerce(val_t, self.cur_func.return_type, stmt.loc)
            self._emit_cpdownsp(0 - self.sp, ret_sz)
            self._emit_movsp(-(self.sp - ret_sz))
        else:
            if ret_sz > 0:
                self._emit_rsadd(self.cur_func.return_type)
                self._emit_cpdownsp(0 - self.sp, ret_sz)
                self._emit_movsp(-(self.sp - ret_sz))
            else:
                self._emit_movsp(-self.sp)
        self._emit_retn()

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------
    def _emit_condition(self, expr: Expr):
        t = self._emit_expr(expr)
        if t.name != 'int':
            raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Condition must be int (got {})'.format(t.name))

    def _coerce(self, src: TypeRef, dst: TypeRef, loc: SourceLoc):
        if src == dst:
            return
        # Allow int -> float implicit coercion via CONST/arithmetic if needed
        if src.name == 'int' and dst.name == 'float':
            # Convert int on stack to float: push 0.0f and ADDIF -> float
            self._emit_const_float(0.0)
            self.code.extend((0x14, 0x25))  # ADDIF
            self.sp -= 4
            return
        if src.name == dst.name:
            return
        raise NWSCompileError(loc.filename, loc.line, 'Type mismatch: expected {}, got {}'.format(dst.name, src.name))

    def _resolve_lvalue(self, target: Expr) -> Tuple[VarInfo, int, TypeRef, int]:
        """Return ``(var_info, byte_offset_inside_var, field_type, field_size)``."""
        if isinstance(target, IdentExpr):
            v = self._lookup_var(target.name)
            if v is None:
                raise NWSCompileError(target.loc.filename, target.loc.line, 'Undeclared identifier {!r}'.format(target.name))
            if v.is_const:
                raise NWSCompileError(target.loc.filename, target.loc.line, 'Cannot assign to const {!r}'.format(target.name))
            return v, 0, v.type_ref, v.size
        if isinstance(target, MemberExpr):
            v, base_off, base_t, _ = self._resolve_lvalue(target.obj)
            if base_t.name == 'vector':
                idx = {'x': 0, 'y': 4, 'z': 8}.get(target.field)
                if idx is None:
                    raise NWSCompileError(target.loc.filename, target.loc.line, 'Vector has no field {!r}'.format(target.field))
                return v, base_off + idx, TypeRef('float'), 4
            if base_t.is_struct:
                layout = self.structs[base_t.name]
                if target.field not in layout.fields:
                    raise NWSCompileError(target.loc.filename, target.loc.line, 'Struct {} has no field {!r}'.format(base_t.name, target.field))
                ft, foff, fsz = layout.fields[target.field]
                return v, base_off + foff, ft, fsz
            raise NWSCompileError(target.loc.filename, target.loc.line, 'Cannot access field {!r} on {}'.format(target.field, base_t.name))
        raise NWSCompileError(target.loc.filename, target.loc.line, 'Invalid assignment target')

    def _emit_read_var(self, v: VarInfo, byte_off: int, size: int):
        if v.is_global:
            self._emit_cptopbp(v.slot_pos + byte_off, size)
        else:
            self._emit_cptopsp((v.slot_pos + byte_off) - self.sp, size)

    def _emit_write_var(self, v: VarInfo, byte_off: int, size: int):
        if v.is_global:
            self._emit_cpdownbp(v.slot_pos + byte_off, size)
        else:
            self._emit_cpdownsp((v.slot_pos + byte_off) - self.sp, size)

    def _emit_expr(self, expr: Expr) -> TypeRef:
        if isinstance(expr, IntLit):
            self._emit_const_int(expr.value)
            return TypeRef('int')
        if isinstance(expr, FloatLit):
            self._emit_const_float(expr.value)
            return TypeRef('float')
        if isinstance(expr, StringLit):
            self._emit_const_string(expr.value)
            return TypeRef('string')
        if isinstance(expr, VectorLit):
            for comp in (expr.x, expr.y, expr.z):
                ct = self._emit_expr(comp)
                self._coerce(ct, TypeRef('float'), expr.loc)
            return TypeRef('vector')
        if isinstance(expr, IdentExpr):
            v = self._lookup_var(expr.name)
            if v is not None:
                if v.is_const:
                    self._emit_const_value(v.type_ref, v.const_val)
                    return v.type_ref
                self._emit_read_var(v, 0, v.size)
                return v.type_ref
            if expr.name in self.engine_consts:
                ct, cv = self.engine_consts[expr.name]
                self._emit_const_value(ct, cv)
                return ct
            raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Undeclared identifier {!r}'.format(expr.name))
        if isinstance(expr, MemberExpr):
            # Fast path: lvalue member read
            try:
                v, off, ft, fsz = self._resolve_lvalue(expr)
                self._emit_read_var(v, off, fsz)
                return ft
            except NWSCompileError:
                pass
            # General rvalue member read using DESTRUCT
            obj_t = self._emit_expr(expr.obj)
            total_sz = self._type_size(obj_t)
            if obj_t.name == 'vector':
                idx = {'x': 0, 'y': 4, 'z': 8}.get(expr.field)
                if idx is None:
                    raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Vector has no field {!r}'.format(expr.field))
                self._emit_destruct(total_sz, idx, 4)
                return TypeRef('float')
            if obj_t.is_struct:
                layout = self.structs[obj_t.name]
                if expr.field not in layout.fields:
                    raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Struct {} has no field {!r}'.format(obj_t.name, expr.field))
                ft, foff, fsz = layout.fields[expr.field]
                self._emit_destruct(total_sz, foff, fsz)
                return ft
            raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Cannot access field {!r} on {}'.format(expr.field, obj_t.name))
        if isinstance(expr, UnaryExpr):
            return self._emit_unary(expr)
        if isinstance(expr, BinaryExpr):
            return self._emit_binary(expr)
        if isinstance(expr, AssignExpr):
            return self._emit_assign(expr)
        if isinstance(expr, UpdateExpr):
            return self._emit_update(expr)
        if isinstance(expr, TernaryExpr):
            return self._emit_ternary(expr)
        if isinstance(expr, CallExpr):
            return self._emit_call(expr)
        raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Unsupported expression: {}'.format(type(expr).__name__))

    def _emit_const_value(self, t: TypeRef, val: object):
        if t.name == 'int':
            self._emit_const_int(int(val))
        elif t.name == 'float':
            self._emit_const_float(float(val))
        elif t.name == 'string':
            self._emit_const_string(str(val))
        elif t.name == 'object':
            self._emit_const_object(int(val))
        elif t.name == 'vector':
            x, y, z = val if isinstance(val, tuple) else (0.0, 0.0, 0.0)
            self._emit_const_float(x)
            self._emit_const_float(y)
            self._emit_const_float(z)
        else:
            self._emit_rsadd(t)

    def _emit_unary(self, expr: UnaryExpr) -> TypeRef:
        t = self._emit_expr(expr.operand)
        if expr.op == '+':
            return t
        if expr.op == '-':
            if t.name == 'int':
                self.code.extend((0x19, 0x03))  # NEGI
                return t
            if t.name == 'float':
                self.code.extend((0x19, 0x04))  # NEGF
                return t
        if expr.op == '!' and t.name == 'int':
            self.code.extend((0x22, 0x03))  # NOTI
            return t
        if expr.op == '~' and t.name == 'int':
            self.code.extend((0x1A, 0x03))  # COMPI
            return t
        raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Invalid unary {!r} on {}'.format(expr.op, t.name))

    def _emit_binary(self, expr: BinaryExpr) -> TypeRef:
        op = expr.op
        # Short-circuit logical operators
        if op in ('&&', '||'):
            end_lbl = self._new_label('sc_end')
            lt = self._emit_expr(expr.left)
            if lt.name != 'int':
                raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Logical {} requires int'.format(op))
            self._emit_cptopsp(-4, 4)
            self._emit_jump(0x1F if op == '&&' else 0x25, end_lbl)  # JZ for &&, JNZ for ||
            self.sp -= 4
            self._emit_movsp(-4)
            rt = self._emit_expr(expr.right)
            if rt.name != 'int':
                raise NWSCompileError(expr.loc.filename, expr.loc.line, 'Logical {} requires int'.format(op))
            self._mark(end_lbl)
            return TypeRef('int')

        lt = self._emit_expr(expr.left)
        rt = self._emit_expr(expr.right)
        return self._emit_binary_op(op, lt, rt, expr.loc)

    def _emit_binary_op(self, op: str, lt: TypeRef, rt: TypeRef, loc: SourceLoc) -> TypeRef:
        ln, rn = lt.name, rt.name
        if op == '+':
            if ln == 'int' and rn == 'int':
                self.code.extend((0x14, 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'int' and rn == 'float':
                self.code.extend((0x14, 0x25)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'int':
                self.code.extend((0x14, 0x26)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'float':
                self.code.extend((0x14, 0x21)); self.sp -= 4; return TypeRef('float')
            if ln == 'string' and rn == 'string':
                self.code.extend((0x14, 0x23)); self.sp -= 4; return TypeRef('string')
            if ln == 'vector' and rn == 'vector':
                self.code.extend((0x14, 0x3A)); self.sp -= 12; return TypeRef('vector')
        if op == '-':
            if ln == 'int' and rn == 'int':
                self.code.extend((0x15, 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'int' and rn == 'float':
                self.code.extend((0x15, 0x25)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'int':
                self.code.extend((0x15, 0x26)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'float':
                self.code.extend((0x15, 0x21)); self.sp -= 4; return TypeRef('float')
            if ln == 'vector' and rn == 'vector':
                self.code.extend((0x15, 0x3A)); self.sp -= 12; return TypeRef('vector')
        if op == '*':
            if ln == 'int' and rn == 'int':
                self.code.extend((0x16, 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'int' and rn == 'float':
                self.code.extend((0x16, 0x25)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'int':
                self.code.extend((0x16, 0x26)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'float':
                self.code.extend((0x16, 0x21)); self.sp -= 4; return TypeRef('float')
            if ln == 'vector' and rn == 'float':
                self.code.extend((0x16, 0x3B)); self.sp -= 4; return TypeRef('vector')
            if ln == 'float' and rn == 'vector':
                self.code.extend((0x16, 0x3C)); self.sp -= 4; return TypeRef('vector')
        if op == '/':
            if ln == 'int' and rn == 'int':
                self.code.extend((0x17, 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'int' and rn == 'float':
                self.code.extend((0x17, 0x25)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'int':
                self.code.extend((0x17, 0x26)); self.sp -= 4; return TypeRef('float')
            if ln == 'float' and rn == 'float':
                self.code.extend((0x17, 0x21)); self.sp -= 4; return TypeRef('float')
            if ln == 'vector' and rn == 'float':
                self.code.extend((0x17, 0x3B)); self.sp -= 4; return TypeRef('vector')
        if op == '%' and ln == 'int' and rn == 'int':
            self.code.extend((0x18, 0x20)); self.sp -= 4; return TypeRef('int')

        # Bitwise & shifts (int only)
        bit_ops = {'|': 0x08, '^': 0x09, '&': 0x0A, '<<': 0x11, '>>': 0x12, '>>>': 0x13}
        if op in bit_ops and ln == 'int' and rn == 'int':
            self.code.extend((bit_ops[op], 0x20)); self.sp -= 4; return TypeRef('int')

        # Comparisons
        rel_ops = {'>=': 0x0D, '>': 0x0E, '<': 0x0F, '<=': 0x10}
        if op in rel_ops:
            if ln == 'int' and rn == 'int':
                self.code.extend((rel_ops[op], 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'float' and rn == 'float':
                self.code.extend((rel_ops[op], 0x21)); self.sp -= 4; return TypeRef('int')

        if op in ('==', '!='):
            code = 0x0B if op == '==' else 0x0C
            if ln == 'int' and rn == 'int':
                self.code.extend((code, 0x20)); self.sp -= 4; return TypeRef('int')
            if ln == 'float' and rn == 'float':
                self.code.extend((code, 0x21)); self.sp -= 4; return TypeRef('int')
            if ln == 'object' and rn == 'object':
                self.code.extend((code, 0x22)); self.sp -= 4; return TypeRef('int')
            if ln == 'string' and rn == 'string':
                self.code.extend((code, 0x23)); self.sp -= 4; return TypeRef('int')
            if lt == rt and (lt.is_struct or ln == 'vector'):
                sz = self._type_size(lt)
                self.code.extend((code, 0x24))
                self.code.extend(struct.pack('>H', sz))
                self.sp = self.sp - (sz * 2) + 4
                return TypeRef('int')
            eng_aux = {
                'effect': 0x30, 'event': 0x31, 'location': 0x32,
                'talent': 0x33, 'itemproperty': 0x34, 'json': 0x35,
                'sqlquery': 0x36, 'cassowary': 0x37,
            }
            if ln == rn and ln in eng_aux:
                self.code.extend((code, eng_aux[ln]))
                self.sp -= 4
                return TypeRef('int')

        raise NWSCompileError(loc.filename, loc.line, 'Unsupported operator {!r} for {} and {}'.format(op, ln, rn))

    def _emit_assign(self, expr: AssignExpr) -> TypeRef:
        v, off, ft, fsz = self._resolve_lvalue(expr.target)
        if expr.op == '=':
            val_t = self._emit_expr(expr.value)
            self._coerce(val_t, ft, expr.loc)
            self._emit_write_var(v, off, fsz)
            return ft
        # Compound assignment: +=, -=, *=, /=, %=, &=, |=, ^=
        base_op = expr.op[:-1]
        self._emit_read_var(v, off, fsz)
        val_t = self._emit_expr(expr.value)
        res_t = self._emit_binary_op(base_op, ft, val_t, expr.loc)
        self._coerce(res_t, ft, expr.loc)
        self._emit_write_var(v, off, fsz)
        return ft

    def _emit_update(self, expr: UpdateExpr) -> TypeRef:
        v, off, ft, fsz = self._resolve_lvalue(expr.operand)
        if ft.name != 'int':
            raise NWSCompileError(expr.loc.filename, expr.loc.line, '{} requires int variable'.format(expr.op))
        if not expr.prefix:
            # Postfix: leave old value on stack, then inc/dec variable in place
            self._emit_read_var(v, off, fsz)
        if v.is_global:
            op = 0x29 if expr.op == '++' else 0x28  # INCIBP / DECIBP
            self.code.extend((op, 0x03))
            self.code.extend(struct.pack('>i', v.slot_pos + off))
        else:
            op = 0x24 if expr.op == '++' else 0x23  # INCISP / DECISP
            self.code.extend((op, 0x03))
            self.code.extend(struct.pack('>i', (v.slot_pos + off) - self.sp))
        if expr.prefix:
            self._emit_read_var(v, off, fsz)
        return ft

    def _emit_ternary(self, expr: TernaryExpr) -> TypeRef:
        else_lbl = self._new_label('tern_else')
        end_lbl = self._new_label('tern_end')
        self._emit_condition(expr.cond)
        self._emit_jump(0x1F, else_lbl)
        self.sp -= 4
        saved_sp = self.sp
        then_start = len(self.code)
        t1 = self._emit_expr(expr.then_expr)
        then_end_jump_pos = len(self.code)
        self._emit_jump(0x1D, end_lbl)
        self._mark(else_lbl)
        self.sp = saved_sp
        t2 = self._emit_expr(expr.else_expr)
        if t1.name == 'int' and t2.name == 'float':
            # Re-coerce int result on the then branch by inserting float conversion before JMP
            # (or simpler: re-emit then branch? We can splice CONSTF 0.0 + ADDIF right before JMP)
            conv = bytearray((0x04, 0x04)) + struct.pack('>f', 0.0) + bytearray((0x14, 0x25))
            # Shift fixups after then_end_jump_pos and else_lbl by len(conv)
            delta = len(conv)
            self.code[then_end_jump_pos:then_end_jump_pos] = conv
            self.labels[else_lbl] += delta
            for i, (istart, ppos, lbl) in enumerate(self.fixups):
                if istart >= then_end_jump_pos:
                    self.fixups[i] = (istart + delta, ppos + delta, lbl)
            t1 = TypeRef('float')
        else:
            self._coerce(t2, t1, expr.loc)
        self._mark(end_lbl)
        return t1

    def _emit_call(self, expr: CallExpr) -> TypeRef:
        # 1. User-defined function
        if expr.callee in self.functions:
            fn = self.functions[expr.callee]
            ret_sz = self._type_size(fn.return_type)
            if len(expr.args) > len(fn.params):
                raise NWSCompileError(
                    expr.loc.filename, expr.loc.line,
                    'Too many arguments to {} (expected at most {})'.format(fn.name, len(fn.params)),
                )
            if ret_sz > 0:
                self._emit_rsadd(fn.return_type)
            param_sp_before = self.sp
            for idx, p in enumerate(fn.params):
                if idx < len(expr.args):
                    at = self._emit_expr(expr.args[idx])
                    self._coerce(at, p.type_ref, expr.loc)
                elif p.default is not None:
                    dt = self._emit_expr(p.default)
                    self._coerce(dt, p.type_ref, expr.loc)
                else:
                    raise NWSCompileError(
                        expr.loc.filename, expr.loc.line,
                        'Missing required argument {!r} in call to {}'.format(p.name, fn.name),
                    )
            pushed_params = self.sp - param_sp_before
            self._emit_jump(0x1E, self.func_labels[fn.name])  # JSR
            self.sp -= pushed_params  # Callee cleans parameters
            return fn.return_type

        # 2. Engine routine from nwscript.nss
        if expr.callee in self.routines:
            r = self.routines[expr.callee]
            # Fill defaults for omitted arguments, then push in REVERSE order
            arg_vals: List[Tuple[Optional[Expr], TypeRef, Optional[object]]] = []
            for idx, (pt, pdef) in enumerate(r.params):
                if idx < len(expr.args):
                    arg_vals.append((expr.args[idx], pt, None))
                elif pdef is not None:
                    arg_vals.append((None, pt, pdef))
                else:
                    break
            # If user passed more args than parsed params, still push them
            for extra in expr.args[len(arg_vals):]:
                arg_vals.append((extra, TypeRef('int'), None))

            # Handle action-typed parameters (DelayCommand, AssignCommand, ActionDoCommand)
            # via BioWare STORE_STATE (0x2C, aux=0x10, bp_size, sp_size) + JMP + body + RETN.
            action_items = [(aexpr, pt) for aexpr, pt, _ in arg_vals if pt.name == 'action']
            non_action_items = [(aexpr, pt, pdef) for aexpr, pt, pdef in arg_vals if pt.name != 'action']

            for aexpr, _pt in action_items:
                saved_sp = self.sp
                after_lbl = self._new_label('action_after')
                self.code.extend((0x2C, 0x10))
                self.code.extend(struct.pack('>II', int(self.global_size), int(saved_sp)))
                self._emit_jump(0x1D, after_lbl)
                if aexpr is not None:
                    at = self._emit_expr(aexpr)
                    asz = self._type_size(at)
                    if asz > 0:
                        self._emit_movsp(-asz)
                self._emit_retn()
                self._mark(after_lbl)
                self.sp = saved_sp

            before_sp = self.sp
            for aexpr, pt, pdef in reversed(non_action_items):
                if aexpr is not None:
                    at = self._emit_expr(aexpr)
                    if pt.name == 'float' and at.name == 'int':
                        self._coerce(at, pt, expr.loc)
                else:
                    self._emit_const_value(pt, pdef)
            pushed = self.sp - before_sp
            self._emit_action(r.routine_id, len(arg_vals))
            self.sp = self.sp - pushed + self._type_size(r.return_type)
            return r.return_type

        raise NWSCompileError(
            expr.loc.filename, expr.loc.line,
            'Unknown function {!r}'.format(expr.callee),
        )

    # ------------------------------------------------------------------
    # NDB V1.0 debug info generation
    # ------------------------------------------------------------------
    def _build_ndb(self) -> bytes:
        lines = [
            'NDB V1.0',
            '{} {} {} {} {}'.format(
                len(self.file_table),
                len(self.structs),
                len(self.ndb_funcs),
                len(self.ndb_vars),
                len(self.ndb_lines),
            ),
        ]
        for idx, fname in enumerate(self.file_table):
            base = fname.rsplit('.', 1)[0]
            lines.append('N{:02d} {}'.format(idx, base))
        for s in self.structs.values():
            lines.append('s {} {}'.format(len(s.ordered_fields), s.name))
            for fname, ftype, _, _ in s.ordered_fields:
                tcode = 't' + ftype.name if ftype.is_struct else _NDB_TYPE_CODE.get(ftype.name, 'i')
                lines.append('sf {} {}'.format(tcode, fname))
        for fname, start_pc, end_pc, ret_t, ptypes in self.ndb_funcs:
            rc = 't' + ret_t.name if ret_t.is_struct else _NDB_TYPE_CODE.get(ret_t.name, 'v')
            lines.append('f {} {:08x} {:08x} {} {}'.format(fname, start_pc, end_pc, len(ptypes), rc))
            for pt in ptypes:
                pc_code = 't' + pt.name if pt.is_struct else _NDB_TYPE_CODE.get(pt.name, 'i')
                lines.append('fp {}'.format(pc_code))
        for fidx, lineno, start_pc, end_pc in self.ndb_lines:
            lines.append('l{:02d} {} {:08x} {:08x}'.format(fidx, lineno, start_pc, end_pc))
        return ('\n'.join(lines) + '\n').encode('latin1', errors='replace')


def compile_nwscript(
    source_text: str,
    resref: str,
    library=None,
    include_dirs=None,
    generate_ndb: bool = False,
) -> Tuple[Optional[bytes], Optional[bytes], List]:
    """Compile NWScript source into ``(ncs_bytes, ndb_bytes, diagnostics)``."""
    from neveredit.edit.script_compiler import CompilerDiagnostic

    fname = '{}.nss'.format(str(resref or 'script').strip().lower())
    try:
        tokens, file_table = preprocess_and_tokenize(
            source_text, fname, library=library, include_dirs=include_dirs,
        )
        program = Parser(tokens).parse_program()
        gen = NCSCodeGenerator(program, file_table, library=library)
        ncs_bytes, ndb_bytes = gen.compile(generate_ndb=generate_ndb)
        return ncs_bytes, ndb_bytes, []
    except NWSCompileError as exc:
        return None, None, [CompilerDiagnostic(exc.filename or fname, exc.line, 'error', exc.message)]
