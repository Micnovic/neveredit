"""Small Python 3 compatibility helpers for the ported neveredit core."""


def join(sequence, sep=' '):
    """Replacement for Python 2's ``string.join(sequence, sep)``."""
    return sep.join(sequence)
