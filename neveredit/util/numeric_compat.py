"""Numeric/numarray compatibility layer backed by NumPy.

The original neveredit code used the long-dead ``Numeric`` and ``numarray``
packages.  This module exposes the small subset of their API that the core
still relies on, so the rest of the code can stay close to the original.
"""

import numpy as np
from numpy import *  # noqa: F401,F403 - intentionally re-export numpy names

__version__ = np.__version__

Float = np.float64
Int = np.int32
Complex = np.complex128

_TYPECODES = {
    'd': np.float64,
    'f': np.float32,
    'l': np.int64,
    'i': np.int32,
    'h': np.int16,
    'b': np.int8,
    'B': np.uint8,
    'H': np.uint16,
    'I': np.uint32,
    'Q': np.uint64,
    '?': np.bool_,
}


class Error(Exception):
    """Stub for ``numarray.Error`` used by old vector utilities."""

    @staticmethod
    def setMode(**kwargs):
        # NumPy error handling is configured explicitly where it matters.
        return None


def _dtype(typecode=None):
    if typecode is None:
        return None
    if isinstance(typecode, str):
        return _TYPECODES.get(typecode, np.dtype(typecode))
    return typecode


def array(data, typecode=None, copy=True, shape=None):
    result = np.array(data, dtype=_dtype(typecode), copy=copy)
    if shape is not None:
        result = result.reshape(shape)
    return result


def zeros(shape, typecode=None):
    return np.zeros(shape, dtype=_dtype(typecode))


def identity(n, typecode=None):
    return np.identity(n, dtype=_dtype(typecode))


def asarray(data, typecode=None):
    return np.asarray(data, dtype=_dtype(typecode))


def reshape(a, shape):
    return np.reshape(a, shape)


def resize(a, shape):
    return np.resize(a, shape)


def dot(a, b):
    return np.dot(a, b)


def matrixmultiply(a, b):
    return np.dot(a, b)


def alltrue(a):
    return np.all(a)


def add(a, b, out=None):
    return np.add(a, b, out=out)


def sqrt(a, out=None):
    return np.sqrt(a, out=out)


def divide(a, b):
    if np.any(np.asarray(b) == 0):
        raise ZeroDivisionError('divide by zero')
    return np.divide(a, b)
