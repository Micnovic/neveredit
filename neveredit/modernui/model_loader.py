"""wx-free loader for NWN MDL models used by the 3D viewers.

The vendored :mod:`neveredit.vendor.cleanmodels` parser understands both ASCII
and binary (compiled) NWN models.  This module only decides which parser to
call, caches results by resref and turns failures into ``None`` so a broken
custom model cannot take down the whole editor.
"""

import logging

from neveredit.vendor.cleanmodels import decompile, is_binary_mdl, parse

logger = logging.getLogger('neveredit.modernui')


def normalise_resref(resref):
    """Return a case-insensitive NWN resref suitable for cache keys."""
    return str(resref or '').rstrip('\0').strip().casefold()


class ModelLoader:
    """Load and cache parsed MDL models from a resource library."""

    def __init__(self, resources=None):
        self.resources = resources
        self._cache = {}

    def clear(self):
        """Forget cached models (call when the resource library changes)."""
        self._cache.clear()

    def get(self, resref):
        """Return a parsed model for *resref*, or ``None`` if unavailable."""
        key = normalise_resref(resref)
        if not key:
            return None
        if key in self._cache:
            return self._cache[key]

        model = None
        try:
            entry = self.resources.find_entry(key, 'MDL') if self.resources else None
            data = self.resources.read_bytes(entry) if entry is not None else None
            if data:
                if is_binary_mdl(data):
                    model = decompile(data)
                else:
                    result = parse(data)
                    model = result.model
                    errors = list(getattr(result, 'errors', ()) or ())
                    if errors:
                        model.warnings.extend(errors)
        except Exception:
            logger.warning('could not load model %s', key, exc_info=True)
            model = None

        self._cache[key] = model
        return model
