# neveredit

This is an import of an old SourceForge project. Neveredit is an editor for BioWare's Neverwinter Nights game.

It also includes all the low-level libraries and a command-line tool to read and write the binary format files that the game uses.

The modern editor renders NWN areas in **3D** using the game's own tile models, object models and textures, alongside the classic 2D top-down map.

Note that this used an external open source Neverwinter Nights script compiler written in C — not included here.

![NeverEdit](screenshots/1.png)

## Instructions

### Setup

Python 3.10+ (tested on Python 3.12) is required. On macOS, the project uses an isolated virtualenv stored **outside** the repository at `~/.venvs/neveredit`:

```sh
brew install python@3.12
/opt/homebrew/bin/python3.12 -m venv ~/.venvs/neveredit
~/.venvs/neveredit/bin/python -m pip install -U pip
~/.venvs/neveredit/bin/python -m pip install -r requirements.txt
```

To activate the environment in a shell:

```sh
source ~/.venvs/neveredit/bin/activate
```

Alternatively, install only core + GUI + tests via extras:

```sh
python -m pip install -e ".[gui]" pytest
```

On Linux (Ubuntu 24.04), prebuilt `wxPython` wheels can be installed from the wxPython extras index:

```sh
python -m pip install -f https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-24.04 -e ".[gui]" pytest
```

### Running the modern editor

```sh
~/.venvs/neveredit/bin/python -m neveredit.modernui
~/.venvs/neveredit/bin/python neveredit/run/neveredit_modern path/to/module.mod
```

### Running tests

```sh
~/.venvs/neveredit/bin/python -m pytest -q
```

### CLI

```sh
~/.venvs/neveredit/bin/python neveredit/run/nevercommand --help
~/.venvs/neveredit/bin/python neveredit/run/nevercommand -d /path/to/nwn lookup NSS
~/.venvs/neveredit/bin/python neveredit/run/nevercommand -d /path/to/nwn get module.ifo
~/.venvs/neveredit/bin/python neveredit/run/nevercommand strref 0x13
~/.venvs/neveredit/bin/python neveredit/run/nevercommand extract module.mod --outdir ./extracted
```

The NWN directory can also be set with `NWN_DIR`, with `nevercommand setpref NWNAppDir <path>`, or with `-d`. Common macOS, Windows, and Linux locations are auto-detected via `neveredit/util/nwn_paths.py` (shared by the CLI and the GUI).

### Building desktop apps (macOS, Windows, Linux)

PyInstaller is kept in a separate optional extra (`build`). Because PyInstaller builds for the host OS (no cross-compilation), each script runs on its target platform (or automatically in CI via `.github/workflows/build.yml`):

```sh
python -m pip install -e ".[build]"

# Auto-detect current OS:
python scripts/build_app.py

# Or invoke a platform script directly:
python scripts/build_app_macos.py --zip      # -> ~/.cache/neveredit/dist/NeverEdit.app + .zip
python scripts/build_app_windows.py --zip    # -> ~/.cache/neveredit/dist/NeverEdit/NeverEdit.exe + .zip
python scripts/build_app_linux.py --tar      # -> ~/.cache/neveredit/dist/NeverEdit/NeverEdit + .tar.gz
```

Common options across all three scripts:

```sh
python scripts/build_app.py --clean          # rebuild from scratch
python scripts/build_app.py --console        # keep stdout/stderr
python scripts/build_app.py --dry-run        # print commands only
```

The obsolete `neveredit/ui` package is excluded from bundles. Python 2 compatibility shims live in `neveredit/util/` (`compat.py`, `numeric_compat.py`, `plistlib.py`), and Pillow replaces the legacy top-level `Image` imports.

> **macOS Gatekeeper note:** CI builds are ad-hoc signed (not notarized with an Apple Developer ID). If macOS reports that a downloaded `NeverEdit.app` is damaged, remove the quarantine attribute once before opening:
>
> ```sh
> xattr -cr /path/to/NeverEdit.app
> ```

---

## Current status

NeverEdit has been modernized for Python 3 with a new desktop UI (wxPython Phoenix) that runs on macOS, Windows, and Linux and works with both classic Neverwinter Nights and the Enhanced Edition.

What you can do today:

- **Browse & manage modules** — create new `.mod` modules, open `.mod` / `.erf` archives, add/duplicate/rename/delete resources, import/export `.erf` bundles, edit **Module Properties** (`module.ifo`), search and filter resources, drag & drop files, extract assets, and save changes safely with full undo/redo.
- **Edit almost any NWN file type** — dedicated views for GFF objects and properties, conversation trees (`DLG`), 2DA tables, NWScript and text files (with syntax highlighting, `nwscript.nss` autocomplete/calltips, searchable Reference sidebar, and `nwn_script_comp`/`nwnsc` script compilation), images, and audio playback (with file replacement for images and sounds).
- **3D & 2D area editor** — view and edit areas (`ARE`/`GIT`) in 3D using the game's actual tile models, textures, placeables, and creatures, alongside a classic 2D map. Includes tile and object palettes, Aurora-style auto-tiling for roads/streams/walls, and polygon drawing for triggers and encounters.
- **CLI & standalone builds** — includes the `nevercommand` command-line tool and scripts to package standalone desktop apps for macOS, Windows, and Linux.





### Detailed info:

#### What has been done

**Backend and infrastructure**

- The NeverEdit core has been ported to Python 3: file formats, CLI and OpenGL vector math.
- A modern wxPython Phoenix editor: resource list, search, source filter, drag & drop, extraction, log, preferences and background tasks.
- Resources are classified with a wx-free `ResourceKind` and dispatched through `ViewerRegistry` using `viewer_hint`. String references are resolved by a separate wx-free `StrRefResolver`.
- A wx-free editing core (`neveredit/edit`) provides `EditWorkspace`, `ResourceDocument`, per-resource and grouped `CommandStack` undo/redo, `GFFCodec`, `TwoDACodec`, `TextCodec`, `BinaryCodec`, GFF path resolution (`GFFPath`), and typed field validation/formatting.
- Binary serialization in `GFFFile`, `BinaryDataHandler`, and `ERFFile` supports full GFF round-trips and atomic archive saving via `save_with_overrides`.
- Both classic and Enhanced Edition installations are supported across macOS, Windows, and Linux: keys in `data/`, TLK files in `lang/`, case-insensitive lookup on Linux, and automatic attachment when a module is opened.
- Cross-platform PyInstaller build scripts (`scripts/build_app_macos.py`, `build_app_windows.py`, `build_app_linux.py`) and GitHub Actions workflow (`.github/workflows/build.yml`).

**Editing**

- Resources from the open module/archive (`source == 'module'`) are editable; game and HAK resources remain read-only.
- **GFF editor**: 3-column GFF tree (`Field | Type | Value`) paired with a typed inspector for scalars, `Struct ID`, `VOID` hex blobs, and `CExoLocString` (StrRef with TLK preview and per-language text table), plus structural editing (add/rename/delete fields; add/duplicate/delete/reorder `LIST` items).
- **Properties editor**: editable semantic property pages for GFF resources with live sync across sibling tabs.
- **DLG editor**: editable conversation tree with NPC/PC/link nodes, node add/edit/delete, **Copy / Paste as Link**, **Move Up / Move Down** branch reordering, **Dialog Properties** (`EndConversation`, `EndConverAbort`, `PreventZoomIn`, delays), **Token insertion** (`<FirstName>`, `<CUSTOM0>`, etc.), **Quest / QuestEntry / Sound / Animation** fields, and quick **Edit/New** script navigation.
- **2DA editor**: editable grid backed by `TwoDACodec` with undo/redo.
- **Text / NWScript editor**: editable text view for `NSS`, `TXT`, `INI`, `TXI`, `SET`, `PLT`, `MDL` with NWScript syntax highlighting (`StyledTextCtrl`), **Find / Replace**, `nwscript.nss` symbol index, autocomplete (`Ctrl+Space`), calltips, collapsible searchable Reference panel, single-script (`F7`) and batch (`Compile All Scripts`) compilation via `nwn_script_comp`/`nwnsc` (with a built-in pure-Python `NCS V1.0` compiler fallback for zero-setup compilation), clickable compiler diagnostics, and automatic staging of compiled `.ncs` resources.
- **Git folder mode & validation**: `File > Export Module to Folder (Git Mode)...`, `File > Pack Folder to Module (.mod)...`, binary `TLK V3.0` export, and duplicate-tag validation in `Build Module`.
- **Domain entity editors**: dedicated tabbed editors backed by `TwoDAResolver` (`2DA` name dropdowns instead of raw numeric IDs) for **Journal (`JRL`)**, **Factions (`FAC` N×N reputation matrix)**, **Items (`UTI` with 2DA Item Properties builder & GP cost estimator)**, **Creatures (`UTC`/`BIC` with Classes, Feats, Skills, 14 Equipment slots, Inventory, Scripts, Variables)**, and **Blueprints (`UTM`/`UTP`/`UTD`/`UTT`/`UTE`/`UTS` with Locks & Traps, Encounter `CreatureList`, Sound `Sounds`)** with **Update Instances** synchronization across all module areas.
- **Module Tree, Find/Build/Test & Extra Viewers**: Aurora-style categorized **Module Tree** alongside the virtual `All Resources` list, global **Find in Module** (`Ctrl+Shift+F`), **Build Module** (compile + reference validation), **Test Module** (launches `nwmain`), **Script Wizard**, virtualized **TLK** editor (no 1000-entry limit), and dedicated viewers for `SSF`, `SET`, `MDL`, and `NCS` bytecode disassembly.
- **Module & resource management**: `File > New Module...`, `File > Import ERF...`, `File > Export Selected to ERF...`, `Module > New/Duplicate/Rename/Delete Resource`, right-click context menu in the resource list, and a tabbed **Module Properties** dialog (`General`, `Events`, `Custom Content` HAK/TLK, `Time`, `Variables`) backed by undoable workspace commands.
- **Audio & Image viewers**: cross-platform audio playback (`WAV`, `BMU`, `MP3`) with Play/Stop and `Replace from File`, plus `ImageViewer` with `Replace from File`.
- **Document lifecycle**: per-resource and joint Undo/Redo (`Edit > Undo` / `Edit > Redo`), dirty `*` indicators in the resource list and window title, `File > Save`, `File > Save As...`, `File > Revert Resource`, unsaved-changes prompts on open/close, and automatic synchronization of sibling viewer tabs on tab switch.

**3D & 2D Area Editor (`ARE`/`GIT`)**

- 3D area view with stepped tile heights, textured tiles, real tile and object models (toggleable, smooth-shaded and frustum-culled), orbit/pan/zoom, picking and a detail pane, followed by the editable 2D map with 1–16x zoom, scrollbars and middle-button panning.
- Opening either `ARE` or `GIT` automatically opens its sibling in `EditWorkspace` so tiles (`ARE`) and placed objects (`GIT`) can be edited together in 3D/2D with chronological undo/redo and joint saving. Objects without an available model keep coloured markers as a fallback.
- **3D Area Palettes**: collapsible **Tiles** and **Objects** sidebar (`Palettes` toggle). The **Tiles** tab loads the active area's `.set` tileset (Terrains, Crossers with Aurora-style context-aware auto-tiling for roads/streams/walls, Groups, and raw Tiles). The **Objects** tab provides a category dropdown (`Creatures`, `Placeables`, `Doors`, `Waypoints`, `Items`, `Triggers`, `Encounters`, `Sounds`, `Stores`) with search, `*palstd.itp` trees, custom module/HAK blueprints, and interactive vertex-by-vertex polygon drawing with live preview for triggers and encounters. Closing the palette sidebar automatically returns the cursor to Select mode.
- Placeables are displayed with their real MDL models; effect-only placeables (particle emitters and lights) use translucent proxy volumes instead of markers because they have no drawable geometry, and particles are not simulated. Triggers and encounters are extruded from their real GIT polygon into a translucent prism with walls, a triangulated top cap and a bright contour.
- Part-based creatures are assembled from a base skeleton, body parts and heads selected through `appearance.2da`, `phenotype.2da` and `capart.2da`, tinted per creature with PLT palettes (`Color_Skin`, `Color_Hair`, `Color_Metal1/2`, `Color_Cloth1/2`, `Color_Leather1/2`, `Color_Tattoo1/2`). Equipped armour, weapons, cloaks, wings/tails, animations and skinning are not rendered yet.
- **Area Wizard & 3D/2D enhancements**: `Module > New Area...` (creates `ARE`+`GIT`+`GIC` and registers in `module.ifo`), `Module > Resize Area...` (undoable), **Instance Properties** dialog (transform, NWN:EE `Scale`, Area Transitions, Sound distances), **Area Properties** dialog (flags, lighting, fog, weather, audio), **Tile Lights** & **Polygon Vertices** editors, **Snap to Grid / Walkmesh height**, **Atmosphere / Fog** 3D preview toggle, Copy/Paste objects, **Set Starting Location** with 3D beacon, **Walkmesh (`WOK`)** parser and 2D/3D overlay, plus 3D overlays for sound radii and `WP_*` patrol paths.

**Reliability and performance**

- Virtual list (`LC_VIRTUAL`): 113k+ entries are not inserted row by row.
- Three independent runners (`main`, `list`, `game`) plus a debounced search; stale results are discarded using a generation counter.
- Game attachment is no longer cancelled by parsing the first row; viewers are rebuilt only after the resource manager is actually installed.
- Map position is preserved when clicking a tile/object or opening the detail pane.

#### Current resource type coverage

| Group | Extensions | Status |
| --- | --- | --- |
| GFF objects | IFO, BIC, UTC, UTI, UTD, UTP, UTW, UTT, UTS, UTE, UTM, FAC, JRL, GUI, ITP, PTM, PTT, GFF, GIC | Editable properties + editable GFF tree |
| Maps | ARE, GIT | Editable 3D + 2D maps (with tile/object palettes) + editable properties + editable GFF |
| Dialogs | DLG | Editable conversation tree + editable properties + editable GFF |
| Tables | 2DA | Editable grid |
| Images | BMP, TGA, DDS, PNG, JPG, JPEG | Image viewer + Replace from File |
| Audio | WAV, BMU, MP3 | Audio player (Play/Stop) + Replace from File |
| Text | NSS, TXT, INI, TXI, SET, PLT, MDL | Editable text / NWScript editor (syntax highlighting for NSS) |
| Strings | TLK | String list (first 1000 entries only) |
| Hex only | NCS, WOK, DWK, PWK, SSF, DFT, LTR, NDB, INVALID, unknown | Hex fallback |

Every resource can be opened technically, but the last group has no semantic viewer yet.

#### Remaining work

Priority order:

1. **SSF sound sets** — `SoundSetFile` already exists; show a table of sound variants with strref labels instead of hex.
2. **SET tilesets** — a visual grid of all tiles with IDs and TGA names instead of plain text; this fits well with the area map.
3. **TLK** — a full virtualized table with search and pagination, without the 1000-entry limit; show both `dialog.tlk` and custom module TLK files.
4. **Walkmeshes (`WOK`, `DWK`, `PWK`)** — parse into a wx-free model and overlay a 2D triangle/edge view on the area map; 3D later.
5. **MDL viewer** — area tile and object models are parsed with vendored `cleanmodels` and drawn in the 3D map; a standalone node/mesh/animation tree viewer is still pending.
6. **NCS bytecode disassembler** — NWScript syntax highlighting for `NSS` is done; an `NCS` bytecode disassembler is still pending.
7. **Small gaps** — classify `DFT`, `LTR` and `NDB` as `TEXT`; show `ITP`/`PTM`/`PTT` palettes and `GIC` as tables/grids.
8. **Archives (`KEY`/`BIF`/`ERF`)** — an inspector for installed data and module contents.
