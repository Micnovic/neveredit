"""Recursive-descent parser for NWScript."""

from typing import List, Optional

from .ast_nodes import (
    AssignExpr,
    BinaryExpr,
    BlockStmt,
    BreakStmt,
    CallExpr,
    CaseClause,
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
    ParamDecl,
    Program,
    ReturnStmt,
    SourceLoc,
    Stmt,
    StringLit,
    StructDef,
    StructField,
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
from .lexer import NWSCompileError, TYPE_KEYWORDS, Token


_ASSIGN_OPS = frozenset(('=', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^='))


class Parser:
    """Parse a stream of NWScript tokens into a :class:`Program` AST."""

    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    def _cur(self) -> Token:
        return self.tokens[self.pos]

    def _peek(self, offset: int = 1) -> Token:
        idx = min(len(self.tokens) - 1, self.pos + offset)
        return self.tokens[idx]

    def _loc(self, tok: Optional[Token] = None) -> SourceLoc:
        t = tok or self._cur()
        return SourceLoc(t.filename, t.file_idx, t.line)

    def _error(self, msg: str, tok: Optional[Token] = None):
        t = tok or self._cur()
        raise NWSCompileError(t.filename, t.line, msg)

    def _advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _match(self, kind: str, value: Optional[str] = None) -> Optional[Token]:
        t = self._cur()
        if t.kind == kind and (value is None or t.value == value):
            return self._advance()
        return None

    def _expect(self, kind: str, value: Optional[str] = None, desc: Optional[str] = None) -> Token:
        t = self._cur()
        if t.kind == kind and (value is None or t.value == value):
            return self._advance()
        expected = desc or (repr(value) if value is not None else kind)
        self._error('Expected {}, got {!r}'.format(expected, t.value or t.kind), t)

    def _is_type_start(self) -> bool:
        t = self._cur()
        if t.kind == 'KW' and t.value in TYPE_KEYWORDS:
            return True
        if t.kind == 'KW' and t.value == 'struct':
            return True
        if t.kind == 'KW' and t.value == 'const':
            return True
        return False

    def _parse_type(self) -> TypeRef:
        t = self._cur()
        if t.kind == 'KW' and t.value == 'struct':
            self._advance()
            name_tok = self._expect('IDENT', desc='struct name')
            return TypeRef(name_tok.value, is_struct=True)
        if t.kind == 'KW' and t.value in TYPE_KEYWORDS:
            self._advance()
            return TypeRef(t.value, is_struct=False)
        self._error('Expected type name, got {!r}'.format(t.value), t)

    # ------------------------------------------------------------------
    # Top-level
    # ------------------------------------------------------------------
    def parse_program(self) -> Program:
        prog = Program()
        while self._cur().kind != 'EOF':
            if self._match('OP', ';'):
                continue
            # struct Name { ... };  OR  struct Name varname ...;  OR  struct Name Func(...)
            if self._cur().kind == 'KW' and self._cur().value == 'struct':
                if self._peek(1).kind == 'IDENT' and self._peek(2).kind == 'OP' and self._peek(2).value == '{':
                    prog.structs.append(self._parse_struct_def())
                    continue

            is_const = bool(self._match('KW', 'const'))
            loc = self._loc()
            type_ref = self._parse_type()
            name_tok = self._expect('IDENT', desc='identifier')

            if not is_const and self._cur().kind == 'OP' and self._cur().value == '(':
                prog.functions.append(self._parse_func_decl(type_ref, name_tok.value, loc))
            else:
                decls = self._parse_var_decl_rest(type_ref, name_tok.value, is_const, loc)
                prog.globals.extend(decls)
        return prog

    def _parse_struct_def(self) -> StructDef:
        loc = self._loc()
        self._expect('KW', 'struct')
        name = self._expect('IDENT', desc='struct name').value
        self._expect('OP', '{')
        fields: List[StructField] = []
        while self._cur().kind != 'EOF' and not (self._cur().kind == 'OP' and self._cur().value == '}'):
            floc = self._loc()
            ftype = self._parse_type()
            while True:
                fname = self._expect('IDENT', desc='field name').value
                fields.append(StructField(ftype, fname, floc))
                if not self._match('OP', ','):
                    break
            self._expect('OP', ';')
        self._expect('OP', '}')
        self._match('OP', ';')
        return StructDef(name, fields, loc)

    def _parse_var_decl_rest(self, type_ref: TypeRef, first_name: str, is_const: bool, loc: SourceLoc) -> List[VarDecl]:
        decls: List[VarDecl] = []
        name = first_name
        while True:
            init = None
            if self._match('OP', '='):
                init = self._parse_expr()
            decls.append(VarDecl(type_ref, name, init, is_const, loc))
            if not self._match('OP', ','):
                break
            name_tok = self._expect('IDENT', desc='variable name')
            name = name_tok.value
            loc = self._loc(name_tok)
        self._expect('OP', ';')
        return decls

    def _parse_func_decl(self, return_type: TypeRef, name: str, loc: SourceLoc) -> FuncDecl:
        self._expect('OP', '(')
        params: List[ParamDecl] = []
        if not (self._cur().kind == 'OP' and self._cur().value == ')'):
            while True:
                ploc = self._loc()
                ptype = self._parse_type()
                pname = self._expect('IDENT', desc='parameter name').value
                default = None
                if self._match('OP', '='):
                    default = self._parse_expr()
                params.append(ParamDecl(ptype, pname, default, ploc))
                if not self._match('OP', ','):
                    break
        self._expect('OP', ')')
        body = None
        if self._cur().kind == 'OP' and self._cur().value == '{':
            body = self._parse_block()
        else:
            self._expect('OP', ';')
        return FuncDecl(return_type, name, params, body, loc)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------
    def _parse_block(self) -> BlockStmt:
        loc = self._loc()
        self._expect('OP', '{')
        stmts: List[Stmt] = []
        while self._cur().kind != 'EOF' and not (self._cur().kind == 'OP' and self._cur().value == '}'):
            stmts.append(self._parse_stmt())
        self._expect('OP', '}')
        return BlockStmt(stmts, loc)

    def _parse_stmt(self) -> Stmt:
        t = self._cur()
        if t.kind == 'OP' and t.value == '{':
            return self._parse_block()
        if t.kind == 'OP' and t.value == ';':
            self._advance()
            return ExprStmt(None, self._loc(t))
        if t.kind == 'KW':
            if t.value == 'if':
                return self._parse_if()
            if t.value == 'while':
                return self._parse_while()
            if t.value == 'do':
                return self._parse_do_while()
            if t.value == 'for':
                return self._parse_for()
            if t.value == 'switch':
                return self._parse_switch()
            if t.value == 'break':
                self._advance()
                self._expect('OP', ';')
                return BreakStmt(self._loc(t))
            if t.value == 'continue':
                self._advance()
                self._expect('OP', ';')
                return ContinueStmt(self._loc(t))
            if t.value == 'return':
                self._advance()
                expr = None
                if not (self._cur().kind == 'OP' and self._cur().value == ';'):
                    expr = self._parse_expr()
                self._expect('OP', ';')
                return ReturnStmt(expr, self._loc(t))
            if self._is_type_start():
                return self._parse_local_var_decl()
        loc = self._loc(t)
        expr = self._parse_expr()
        self._expect('OP', ';')
        return ExprStmt(expr, loc)

    def _parse_local_var_decl(self) -> VarDeclStmt:
        loc = self._loc()
        is_const = bool(self._match('KW', 'const'))
        type_ref = self._parse_type()
        name_tok = self._expect('IDENT', desc='variable name')
        decls = self._parse_var_decl_rest(type_ref, name_tok.value, is_const, loc)
        return VarDeclStmt(decls, loc)

    def _parse_if(self) -> IfStmt:
        loc = self._loc()
        self._expect('KW', 'if')
        self._expect('OP', '(')
        cond = self._parse_expr()
        self._expect('OP', ')')
        then_branch = self._parse_stmt()
        else_branch = None
        if self._match('KW', 'else'):
            else_branch = self._parse_stmt()
        return IfStmt(cond, then_branch, else_branch, loc)

    def _parse_while(self) -> WhileStmt:
        loc = self._loc()
        self._expect('KW', 'while')
        self._expect('OP', '(')
        cond = self._parse_expr()
        self._expect('OP', ')')
        body = self._parse_stmt()
        return WhileStmt(cond, body, loc)

    def _parse_do_while(self) -> DoWhileStmt:
        loc = self._loc()
        self._expect('KW', 'do')
        body = self._parse_stmt()
        self._expect('KW', 'while')
        self._expect('OP', '(')
        cond = self._parse_expr()
        self._expect('OP', ')')
        self._expect('OP', ';')
        return DoWhileStmt(body, cond, loc)

    def _parse_for(self) -> ForStmt:
        loc = self._loc()
        self._expect('KW', 'for')
        self._expect('OP', '(')
        init: Optional[Stmt] = None
        if self._match('OP', ';'):
            init = None
        elif self._is_type_start():
            init = self._parse_local_var_decl()
        else:
            iloc = self._loc()
            init = ExprStmt(self._parse_expr(), iloc)
            self._expect('OP', ';')

        cond: Optional[Expr] = None
        if not (self._cur().kind == 'OP' and self._cur().value == ';'):
            cond = self._parse_expr()
        self._expect('OP', ';')

        step: Optional[Expr] = None
        if not (self._cur().kind == 'OP' and self._cur().value == ')'):
            step = self._parse_expr()
        self._expect('OP', ')')

        body = self._parse_stmt()
        return ForStmt(init, cond, step, body, loc)

    def _parse_switch(self) -> SwitchStmt:
        loc = self._loc()
        self._expect('KW', 'switch')
        self._expect('OP', '(')
        expr = self._parse_expr()
        self._expect('OP', ')')
        self._expect('OP', '{')
        cases: List[CaseClause] = []
        while self._cur().kind != 'EOF' and not (self._cur().kind == 'OP' and self._cur().value == '}'):
            cloc = self._loc()
            if self._match('KW', 'case'):
                cexpr = self._parse_expr()
                self._expect('OP', ':')
            elif self._match('KW', 'default'):
                cexpr = None
                self._expect('OP', ':')
            else:
                self._error('Expected "case" or "default" inside switch')
            cstmts: List[Stmt] = []
            while (
                self._cur().kind != 'EOF'
                and not (self._cur().kind == 'OP' and self._cur().value == '}')
                and not (self._cur().kind == 'KW' and self._cur().value in ('case', 'default'))
            ):
                cstmts.append(self._parse_stmt())
            cases.append(CaseClause(cexpr, cstmts, cloc))
        self._expect('OP', '}')
        return SwitchStmt(expr, cases, loc)

    # ------------------------------------------------------------------
    # Expressions (standard C / NWScript precedence)
    # ------------------------------------------------------------------
    def _parse_expr(self) -> Expr:
        return self._parse_assign()

    def _parse_assign(self) -> Expr:
        left = self._parse_ternary()
        t = self._cur()
        if t.kind == 'OP' and t.value in _ASSIGN_OPS:
            self._advance()
            right = self._parse_assign()
            return AssignExpr(t.value, left, right, self._loc(t))
        return left

    def _parse_ternary(self) -> Expr:
        cond = self._parse_log_or()
        t = self._match('OP', '?')
        if t is not None:
            then_expr = self._parse_expr()
            self._expect('OP', ':')
            else_expr = self._parse_ternary()
            return TernaryExpr(cond, then_expr, else_expr, self._loc(t))
        return cond

    def _parse_left_assoc(self, sub_fn, ops) -> Expr:
        left = sub_fn()
        while self._cur().kind == 'OP' and self._cur().value in ops:
            op_tok = self._advance()
            right = sub_fn()
            left = BinaryExpr(op_tok.value, left, right, self._loc(op_tok))
        return left

    def _parse_log_or(self) -> Expr:
        return self._parse_left_assoc(self._parse_log_and, ('||',))

    def _parse_log_and(self) -> Expr:
        return self._parse_left_assoc(self._parse_bit_or, ('&&',))

    def _parse_bit_or(self) -> Expr:
        return self._parse_left_assoc(self._parse_bit_xor, ('|',))

    def _parse_bit_xor(self) -> Expr:
        return self._parse_left_assoc(self._parse_bit_and, ('^',))

    def _parse_bit_and(self) -> Expr:
        return self._parse_left_assoc(self._parse_equality, ('&',))

    def _parse_equality(self) -> Expr:
        return self._parse_left_assoc(self._parse_relational, ('==', '!='))

    def _parse_relational(self) -> Expr:
        return self._parse_left_assoc(self._parse_shift, ('<', '<=', '>', '>='))

    def _parse_shift(self) -> Expr:
        return self._parse_left_assoc(self._parse_additive, ('<<', '>>', '>>>'))

    def _parse_additive(self) -> Expr:
        return self._parse_left_assoc(self._parse_multiplicative, ('+', '-'))

    def _parse_multiplicative(self) -> Expr:
        return self._parse_left_assoc(self._parse_unary, ('*', '/', '%'))

    def _parse_unary(self) -> Expr:
        t = self._cur()
        if t.kind == 'OP' and t.value in ('++', '--'):
            self._advance()
            return UpdateExpr(t.value, self._parse_unary(), prefix=True, loc=self._loc(t))
        if t.kind == 'OP' and t.value in ('!', '~', '-', '+'):
            self._advance()
            return UnaryExpr(t.value, self._parse_unary(), self._loc(t))
        return self._parse_postfix()

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            t = self._cur()
            if t.kind == 'OP' and t.value == '.':
                self._advance()
                fld = self._expect('IDENT', desc='field name').value
                expr = MemberExpr(expr, fld, self._loc(t))
            elif t.kind == 'OP' and t.value in ('++', '--'):
                self._advance()
                expr = UpdateExpr(t.value, expr, prefix=False, loc=self._loc(t))
            else:
                break
        return expr

    def _parse_primary(self) -> Expr:
        t = self._cur()
        loc = self._loc(t)
        if t.kind == 'INT':
            self._advance()
            return IntLit(int(t.value, 10), loc)
        if t.kind == 'HEX':
            self._advance()
            return IntLit(int(t.value, 16), loc)
        if t.kind == 'FLOAT':
            self._advance()
            return FloatLit(float(t.value.rstrip('fF')), loc)
        if t.kind == 'STRING':
            self._advance()
            return StringLit(t.value, loc)
        if t.kind == 'OP' and t.value == '[':
            self._advance()
            x = self._parse_expr()
            self._expect('OP', ',')
            y = self._parse_expr()
            self._expect('OP', ',')
            z = self._parse_expr()
            self._expect('OP', ']')
            return VectorLit(x, y, z, loc)
        if t.kind == 'OP' and t.value == '(':
            self._advance()
            inner = self._parse_expr()
            self._expect('OP', ')')
            return inner
        if t.kind == 'IDENT':
            self._advance()
            if self._cur().kind == 'OP' and self._cur().value == '(':
                self._advance()
                args: List[Expr] = []
                if not (self._cur().kind == 'OP' and self._cur().value == ')'):
                    while True:
                        args.append(self._parse_expr())
                        if not self._match('OP', ','):
                            break
                self._expect('OP', ')')
                return CallExpr(t.value, args, loc)
            return IdentExpr(t.value, loc)
        self._error('Unexpected token {!r} in expression'.format(t.value or t.kind), t)
