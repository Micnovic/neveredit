"""Built-in pure-Python NWScript compiler producing BioWare NCS V1.0 bytecode and NDB V1.0 debug info.

Supports ``#include``, ``struct``, ``switch``/``case``/``default``, ``for``,
``while``, ``do``/``while``, ``if``/``else``, ``vector``, user-defined functions
(with recursion and default parameters), global/local variables and constants,
all NWScript operators, ``nwscript.nss`` engine ``ACTION`` calls, and ``.ndb``
debug symbol generation.
"""

from .nwscript_compiler import NWSCompileError, compile_nwscript


def compile_nwscript_builtin_ex(
    source_text,
    resref,
    library=None,
    include_dirs=None,
    generate_ndb=False,
):
    """Compile NWScript source and return ``(ncs_bytes, ndb_bytes, diagnostics)``."""
    return compile_nwscript(
        source_text,
        resref,
        library=library,
        include_dirs=include_dirs,
        generate_ndb=generate_ndb,
    )


def compile_nwscript_builtin(
    source_text,
    resref,
    library=None,
    include_dirs=None,
    generate_ndb=False,
):
    """Compile NWScript source and return ``(ncs_bytes, diagnostics)``."""
    ncs_bytes, _ndb_bytes, diags = compile_nwscript(
        source_text,
        resref,
        library=library,
        include_dirs=include_dirs,
        generate_ndb=generate_ndb,
    )
    return ncs_bytes, diags


__all__ = ['compile_nwscript_builtin', 'compile_nwscript_builtin_ex', 'NWSCompileError']
