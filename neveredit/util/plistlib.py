"""Compatibility shim for neveredit's old bundled plistlib.

``Preferences`` only needs a dict-like ``Plist`` object with ``fromFile`` and
``write``.  The standard-library :mod:`plistlib` provides the actual format.
"""

import datetime
import plistlib as _plistlib


class Plist(dict):
    @classmethod
    def fromFile(cls, pathOrFile):
        if hasattr(pathOrFile, 'read'):
            data = _plistlib.load(pathOrFile)
        else:
            with open(pathOrFile, 'rb') as handle:
                data = _plistlib.load(handle)
        return cls(data)

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None

    def write(self, pathOrFile):
        if hasattr(pathOrFile, 'write'):
            _plistlib.dump(dict(self), pathOrFile)
        else:
            with open(pathOrFile, 'wb') as handle:
                _plistlib.dump(dict(self), handle)


Dict = dict
Data = bytes
Date = datetime.datetime
