"""Pure-Python NWScript compiler producing BioWare NCS V1.0 bytecode and NDB V1.0 debug info."""

from .lexer import NWSCompileError
from .codegen import compile_nwscript

__all__ = ['compile_nwscript', 'NWSCompileError']
