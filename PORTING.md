# neveredit: Python 3 core + modern resource browser

Stage 1 ports the file-format core and CLI to Python 3. Stage 2 adds a thin
wxPython Phoenix browser around that core. The old OpenGL map/model windows,
sound controls and script compiler are deliberately not included.

## Setup

Python 3.12 is installed with Homebrew and the project uses an isolated venv
stored **outside** the repository at `~/.venvs/neveredit` (not `.venv/` in the
repo root, so the workspace stays clean for Google Drive sync):

```sh
brew install python@3.12
rm -rf ~/.venvs/neveredit
/opt/homebrew/bin/python3.12 -m venv ~/.venvs/neveredit
~/.venvs/neveredit/bin/python -m pip install -U pip
~/.venvs/neveredit/bin/python -m pip install -r requirements.txt
```

To activate the environment in a shell:

```sh
source ~/.venvs/neveredit/bin/activate
```

Alternatively, install only core + GUI + tests via extras:
`~/.venvs/neveredit/bin/python -m pip install -e ".[gui]" pytest`.
The system Python is not modified. The `gui` extra installs wxPython Phoenix.

## Core tests

```sh
~/.venvs/neveredit/bin/python -m pytest -q
```

Currently: **8 passed** (5 core/CLI tests + 3 modern UI adapter tests).

## CLI

```sh
~/.venvs/neveredit/bin/python neveredit/run/nevercommand --help
~/.venvs/neveredit/bin/python neveredit/run/nevercommand -d /path/to/nwn lookup NSS
~/.venvs/neveredit/bin/python neveredit/run/nevercommand -d /path/to/nwn get module.ifo
~/.venvs/neveredit/bin/python neveredit/run/nevercommand strref 0x13
~/.venvs/neveredit/bin/python neveredit/run/nevercommand extract module.mod --outdir ./extracted
```

The NWN directory can also be set with `NWN_DIR`, with `nevercommand setpref
NWNAppDir <path>`, or with `-d`. Common macOS locations are auto-detected.
`neveredit/util/nwn_paths.py` is shared by the CLI and the GUI.

## Modern browser

Run it directly from the checkout:

```sh
~/.venvs/neveredit/bin/python -m neveredit.modernui
~/.venvs/neveredit/bin/python neveredit/run/neveredit_modern path/to/module.mod
```

Features in this stage:

- native wxPython Phoenix UI (menus, toolbar, status bar, log panel);
- open `.mod` / `.erf` / `.hak` / `.sav` via File > Open or drag-and-drop;
- searchable resource list with Name / Kind / Type / Size / Source columns and
  a source filter that defaults to module resources, so attaching game data
  does not flood the list with the full installation;
- semantic resource kinds shown in a Kind column, with viewer dispatch driven
  by a registry so specialized viewers can be added one at a time;
- localized strings resolved from `dialog.tlk` and a module's custom TLK, with
  an explicit wx-free resolver instead of the legacy global manager;
- read-only semantic property pages for modules, areas, creatures and placed
  objects, built from the legacy property dictionaries; context viewers open
  before the Info tab, with hex dumps last;
- read-only 2D area maps for ARE/GIT resources: grid tiles coloured by tile ID,
  rotated tile textures when the matching `.set`/`.tga` data is available
  (all-black textures fall back to the tile colour), and
  coloured markers for placed creatures, doors, placeables, waypoints,
  encounters and triggers; clicking a tile or object opens a detail pane with
  strref-resolved object names; Zoom -, Zoom + and Zoom to fit controls with a
  16x zoom limit, scrollbars and middle-button dragging to pan a zoomed map
  (zoom out stops at the fitted size);
- read-only 3D area views for ARE/GIT resources, shown before the 2D map:
  stepped tile heights, textured tiles, object markers, orbit/pan/zoom,
  color-ID picking and a read-only detail pane (requires PyOpenGL);- read-only conversation trees for DLG resources, including NPC/PC nodes,
  link nodes and strref-resolved text; clicking a node expands a detail pane
  with its full, word-wrapped text;
- read-only viewers for text scripts, 2DA grids, GFF trees, images and raw hex;
- extract one or several selected resources, or all visible resources, to a
  chosen folder;
- NWN data for game/HAK/TLK resources is attached automatically on module open
  when the Preferences path contains key files (default on macOS: Enhanced
  Edition), and can also be attached manually via the NWN menu; both classic
  and Enhanced Edition layouts are supported (key files in `data/`, TLK in
  `lang/`). Attaching data rebuilds the current viewer so tilesets, textures
  and strrefs appear without reselecting a resource; with no valid path the
  map keeps its base tile colours;
- preferences for NWN directory, default extraction folder and recent modules.

Slow work (opening, scanning, extracting, parsing) runs in independent
background runners and reports back to the GUI thread with events, so the
window stays responsive. Results are generation-tagged and routed by runner
name, so a cancelled task cannot overwrite a newer one. Game data has its own
runner: a parse started for the first auto-selected row cannot cancel it, and
the current viewer is rebuilt only after the install is actually attached.
The resource list is virtual and filtered off-thread, so switching to Game/All
with 113k resources does not block the UI. Closing the window waits briefly
for the workers to stop.

## Compatibility shims

- `neveredit/util/compat.py` replaces Python 2's `string.join`.
- `neveredit/util/numeric_compat.py` replaces `Numeric`/`numarray` with NumPy.
- `neveredit/util/plistlib.py` is a shim over the standard library.
- Pillow replaces the old top-level `Image` imports.

## Building the macOS app

PyInstaller is kept in a separate optional extra so normal test/GUI installs stay
small:

```sh
~/.venvs/neveredit/bin/python -m pip install -e ".[build]"
~/.venvs/neveredit/bin/python scripts/build_app.py
```

This produces `~/.cache/neveredit/dist/NeverEdit.app`, using `neveredit/neveredit.icns` as the icon
and ad-hoc signing the bundle for local use. Useful options:

```sh
~/.venvs/neveredit/bin/python scripts/build_app.py --clean          # rebuild from scratch
~/.venvs/neveredit/bin/python scripts/build_app.py --icon my.icns   # custom icon
~/.venvs/neveredit/bin/python scripts/build_app.py --console        # keep stdout/stderr
~/.venvs/neveredit/bin/python scripts/build_app.py --dry-run        # print commands only
```

The script always runs PyInstaller with the active interpreter, so it uses the
same Python, wxPython and Pillow versions as the tested venv. The obsolete
`neveredit/ui` package is excluded from the bundle.
