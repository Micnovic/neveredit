"""AST node definitions for the built-in NWScript compiler."""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class SourceLoc:
    filename: str
    file_idx: int
    line: int


# ---- Types ----

@dataclass(frozen=True)
class TypeRef:
    name: str  # 'int', 'float', 'string', 'object', 'vector', 'void', engine type, or struct name
    is_struct: bool = False


# ---- Top-level declarations ----

@dataclass
class StructField:
    type_ref: TypeRef
    name: str
    loc: SourceLoc


@dataclass
class StructDef:
    name: str
    fields: List[StructField]
    loc: SourceLoc


@dataclass
class VarDecl:
    type_ref: TypeRef
    name: str
    init: Optional['Expr']
    is_const: bool
    loc: SourceLoc


@dataclass
class ParamDecl:
    type_ref: TypeRef
    name: str
    default: Optional['Expr']
    loc: SourceLoc


@dataclass
class FuncDecl:
    return_type: TypeRef
    name: str
    params: List[ParamDecl]
    body: Optional['BlockStmt']  # None for prototype
    loc: SourceLoc


@dataclass
class Program:
    structs: List[StructDef] = field(default_factory=list)
    globals: List[VarDecl] = field(default_factory=list)
    functions: List[FuncDecl] = field(default_factory=list)


# ---- Statements ----

class Stmt:
    pass


@dataclass
class BlockStmt(Stmt):
    stmts: List[Stmt]
    loc: SourceLoc


@dataclass
class VarDeclStmt(Stmt):
    decls: List[VarDecl]
    loc: SourceLoc


@dataclass
class ExprStmt(Stmt):
    expr: Optional['Expr']
    loc: SourceLoc


@dataclass
class IfStmt(Stmt):
    cond: 'Expr'
    then_branch: Stmt
    else_branch: Optional[Stmt]
    loc: SourceLoc


@dataclass
class WhileStmt(Stmt):
    cond: 'Expr'
    body: Stmt
    loc: SourceLoc


@dataclass
class DoWhileStmt(Stmt):
    body: Stmt
    cond: 'Expr'
    loc: SourceLoc


@dataclass
class ForStmt(Stmt):
    init: Optional[Stmt]  # VarDeclStmt or ExprStmt or None
    cond: Optional['Expr']
    step: Optional['Expr']
    body: Stmt
    loc: SourceLoc


@dataclass
class CaseClause:
    expr: Optional['Expr']  # None for default:
    stmts: List[Stmt]
    loc: SourceLoc


@dataclass
class SwitchStmt(Stmt):
    expr: 'Expr'
    cases: List[CaseClause]
    loc: SourceLoc


@dataclass
class BreakStmt(Stmt):
    loc: SourceLoc


@dataclass
class ContinueStmt(Stmt):
    loc: SourceLoc


@dataclass
class ReturnStmt(Stmt):
    expr: Optional['Expr']
    loc: SourceLoc


# ---- Expressions ----

class Expr:
    pass


@dataclass
class IntLit(Expr):
    value: int
    loc: SourceLoc


@dataclass
class FloatLit(Expr):
    value: float
    loc: SourceLoc


@dataclass
class StringLit(Expr):
    value: str
    loc: SourceLoc


@dataclass
class VectorLit(Expr):
    x: Expr
    y: Expr
    z: Expr
    loc: SourceLoc


@dataclass
class IdentExpr(Expr):
    name: str
    loc: SourceLoc


@dataclass
class MemberExpr(Expr):
    obj: Expr
    field: str
    loc: SourceLoc


@dataclass
class UnaryExpr(Expr):
    op: str
    operand: Expr
    loc: SourceLoc


@dataclass
class BinaryExpr(Expr):
    op: str
    left: Expr
    right: Expr
    loc: SourceLoc


@dataclass
class AssignExpr(Expr):
    op: str  # '=', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^='
    target: Expr
    value: Expr
    loc: SourceLoc


@dataclass
class TernaryExpr(Expr):
    cond: Expr
    then_expr: Expr
    else_expr: Expr
    loc: SourceLoc


@dataclass
class CallExpr(Expr):
    callee: str
    args: List[Expr]
    loc: SourceLoc


@dataclass
class UpdateExpr(Expr):
    op: str  # '++' or '--'
    operand: Expr
    prefix: bool
    loc: SourceLoc
