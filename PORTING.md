# neveredit: Python 3 core port (stage 1)

The GUI and OpenGL editor are still Python 2 / wxPython Classic and are not
ported yet. This stage covers the file-format core and the command line tool.

## Setup

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m pip install pytest
```

## Tests

```sh
.venv/bin/python -m pytest -q
```

## CLI

```sh
.venv/bin/python neveredit/run/nevercommand --help
.venv/bin/python neveredit/run/nevercommand -d /path/to/nwn lookup NSS
.venv/bin/python neveredit/run/nevercommand -d /path/to/nwn get module.ifo
.venv/bin/python neveredit/run/nevercommand -d /path/to/nwn strref 0x13
.venv/bin/python neveredit/run/nevercommand extract module.mod --outdir ./extracted
```

The NWN directory can also be set with `NWN_DIR`, with `nevercommand setpref
NWNAppDir <path>`, or with `-d`. Common macOS locations are auto-detected.

## Compatibility shims

- `neveredit/util/compat.py` replaces Python 2's `string.join`.
- `neveredit/util/numeric_compat.py` replaces `Numeric`/`numarray` with NumPy.
- `neveredit/util/plistlib.py` is now a shim over the standard library.
- Pillow replaces the old top-level `Image` imports.
