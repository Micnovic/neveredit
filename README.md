# NeverEdit Plus

NeverEdit Plus is a modernized fork of the old SourceForge `neveredit` project — an editor for BioWare's Neverwinter Nights game.

In addition to classic toolset capabilities, **NeverEdit Plus adds new features that were not present in the original Aurora Toolset**. Currently implemented:

- **3D model import (`File → Import Model (.mdl)...`)** — imports Neverblender/ASCII or binary `.mdl` models directly into an open `.hak` archive, compiles ASCII `.mdl` to binary natively via the vendored `cleanmodels` compiler (no `nwnmdlcomp` needed), picks up companion `.pwk` walkmeshes and textures/materials, and registers the model in `placeables.2da` (with optional `.utp` blueprint creation).

More features beyond the original Aurora Toolset are planned.

It also includes all the low-level libraries and a command-line tool to read and write the binary format files that the game uses.

The modern editor renders NWN areas in **3D** using the game's own tile models, object models and textures, alongside the classic 2D top-down map.

Note that this used an external open source Neverwinter Nights script compiler written in C — not included here.

![NeverEdit Plus](screenshots/1.png)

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

NeverEdit Plus has been modernized for Python 3 with a new desktop UI (wxPython Phoenix) that runs on macOS, Windows, and Linux and works with both classic Neverwinter Nights and the Enhanced Edition.

What you can do today:

- **Browse & manage modules** — create new `.mod` modules, open `.mod` / `.erf` archives, work across multiple reorderable document tabs, add/duplicate/rename/delete resources (including `File → New Resource` submenu and category context menus), import/export `.erf` bundles, edit **Module Properties** (`module.ifo`), search and filter resources (`Find in Module` / `Find References`), drag & drop files, extract assets, and save changes safely with full undo/redo.
- **Edit almost any NWN file type** — dedicated views for GFF objects and properties, specialized editors for creatures (`UTC`/`BIC`, with composite part-based 3D preview, skeletal animation playback, Body Parts preview, and Armor/Clothing PLT color picker + `Create Clothing (.uti)`), items (`UTI`), merchants (`UTM`), waypoints (`UTW`), journal (`JRL`), factions (`FAC`), and blueprints, Aurora-style creation wizards (Module, Plot, Creature with 3D preview, Item, Area Transition), conversation trees (`DLG`), 2DA tables, NWScript and text files (with syntax highlighting, `nwscript.nss` autocomplete/calltips, searchable Reference sidebar, `nwn_script_comp`/`nwnsc` script compilation with in-editor error line markers), images, and audio playback (with file replacement for images and sounds).
- **3D & 2D area editor** — view and edit areas (`ARE`/`GIT`) in 3D using the game's actual tile models, textures, placeables, and creatures, alongside a classic 2D map. Includes a dynamic wrapping toolbar, tile and object palettes, Aurora-style auto-tiling, box-select (marquee) multiselect with group-midpoint rotation and batch operations, screen-projected 3D gizmos (Classic & Visual Transform Move/Rotate/Scale with Local/Global space toggle and `F` focus hotkey) with live per-frame updates, polygon drawing and live vertex dragging, Day/Night & `lightcolor.2da` tile lighting (with toggleable `Lights markers` layer), a Dockable Inspector, minimap preview, and interactive starting-location placement.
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
- **GFF editor**: 3-column GFF tree (`Field | Type | Value`) with **Find** and **Collapse All** paired with a typed inspector for scalars, `Struct ID`, `VOID` hex blobs, and `CExoLocString` (StrRef with TLK preview and per-language text table), plus structural editing (add/rename/delete fields; add/duplicate/delete/reorder `LIST` items).
- **Properties editor**: editable semantic property pages for GFF resources with live sync across sibling tabs.
- **DLG editor**: editable conversation tree with NPC/PC/link nodes, node add/edit/delete, **Undo / Redo**, **Copy / Paste as Link**, **Move Up / Move Down** & tree drag-and-drop reordering/linking, **Dialog Properties** (`EndConversation`, `EndConverAbort`, `PreventZoomIn`, delays), **Token insertion** (`<FirstName>`, `<CUSTOM0>`, etc.), **Quest / QuestEntry** (with `module.jrl` quest picker) / **Sound / Delay / Animation** (named Aurora animation dropdown + `nwscript.nss`/HAK `ANIMATION_*` auto-discovery & custom ID input), inline **Script Wizard** (`Wizard...`) for Action/Condition scripts, **NWN 1.69/EE `ActionParams` & `ConditionParams`** key/value parameter tables (`Params...`), **Export / Import Text** (CSV, JSON, TXT), **Speaker 3D** preview toggle, direct **Sound playback**, **Go to Original** from Link nodes, **Expand All / Collapse All**, Aurora-style node color markers (NPC/PC/Link), tree search, interactive **Test Dialog** simulator (`DialogSimulatorDialog`), and quick **Edit/New** script navigation.
- **2DA editor**: editable grid backed by `TwoDACodec` with undo/redo.
- **Text / NWScript editor**: editable text view for `NSS`, `TXT`, `INI`, `TXI`, `SET`, `PLT`, `MDL`, `DFT`, `LTR`, `NDB` with NWScript syntax highlighting (`StyledTextCtrl`), wrapping toolbar (`wx.WrapSizer`), **Find / Replace**, `nwscript.nss` symbol index, autocomplete (`Ctrl+Space`), calltips, collapsible searchable Reference panel, **RMB context menu (`Show info` opening Reference for clicked token, `Go to Definition`, `Open #include`)** + `F1`/`F12` shortcuts, single-script (`F7`) and incremental batch (`Compile All Scripts` / `Build Module`) compilation using the **built-in pure-Python NWScript compiler by default** (with optional external `nwn_script_comp`/`nwnsc` mode; `neveredit/edit/nwscript_compiler/`: `#include`, `#pragma`, `struct`, `switch` with negative/const `case`, `for`, `while`, `do-while`, `vector`, ternary `?:`, `STORE_STATE` action closures for `DelayCommand`/`AssignCommand`/`ActionDoCommand`, engine-type comparisons, user functions with recursion & defaults, globals, `const`, `nwscript.nss` `ACTION` calls, and `NDB V1.0` debug info), clickable compiler diagnostics with **error/warning line highlighting** directly in the editor, and automatic staging of compiled `.ncs` resources.
- **Git folder mode, TLK & module tools**: `File > Export Module to Folder (Git Mode)...`, `File > Pack Folder to Module (.mod)...`, binary `TLK V3.0` export, automatic `Mod_CustomTlk` loading into `StrRefResolver`, duplicate-tag validation in `Build Module`, and wx-free **Find References** / **Orphan Resource** detection (`neveredit/edit/module_refs.py`).
- **Domain entity editors**: dedicated tabbed editors backed by `TwoDAResolver` (`2DA` name dropdowns instead of raw numeric IDs) and full `CExoLocString` editing (`LocStringCtrl` / `LocStringDialog`) for **Journal (`JRL` with `LocStringCtrl`, Move Up/Down & drag-and-drop reordering)**, **Factions (`FAC` N×N reputation matrix, custom faction removal with ID remapping, Global Effect & Parent Faction inheritance)**, **Items (`UTI` with Unidentified `Description` & Identified `DescIdentified`, `Plot`/`Cursed`/`Identified`/`Stolen`/`AddCost`, full 7-field 2DA Item Properties add/edit, GP cost estimator, `baseitems.2da` `ModelType` detection, labeled 3-part Top/Middle/Bottom weapon builder + **19-part Armor Appearance builder** (`ArmorPart_*`), embedded 2D icon & `ModelPreview3D`, and visual PLT color picker)**, **Creatures (`UTC`/`BIC` with embedded portrait preview + Portrait Gallery browser, auto-framed `ModelPreview3D`, `Subrace`/`Deity`/`PerceptionRange`/`WalkRate`/`StartingPackage`/`BodyBag`/`DecayTime`/`Lootable`/`NoPermDeath`/`Interruptable`, live **3e Derived Stats (AC/BAB/Fort/Ref/Will)**, **Body Parts** builder for head/wings/tail/body parts, PLT color picker, Classes + **2DA-aware Auto-Level...** UI, Spells `KnownList`/`MemorizedList`, Special Abilities, SoundSet playback, Feats, Skills, visual **Equipment Paper Doll** including monster natural slots `CWeaponL`/`CWeaponR`/`CWeaponB`/`CArmour` with **Palette...** picker, Inventory, Scripts, Variables, and CR calculator)**, **Merchants (`UTM` interactive 5-tab inventory with Add/Remove/Infinite, `WillOnlyBuy`/`WillNotBuy` restrictions, `IdentifyPrice`/`BM_MarkDown`, Scripts `OnOpenStore`/`OnStoreClosed`, Variables & pricing editor)**, **Waypoints (`UTW` Tag, LinkedTo, Map Notes & Variables editor)**, **Palettes (`ITP` category & blueprint tree editor)**, and **Blueprints (`UTP`/`UTD`/`UTT`/`UTE`/`UTS` with embedded `ModelPreview3D` for `UTP`/`UTD`, Locks & Traps with module key/trap pickers and `OnDisarm`/`OnTrapTriggered` hooks, `Faction`/`LinkedTo` pickers, `HasInventory` & Container Inventory with **Palette...** picker, Encounter `CreatureList` with **Palette...** picker, auto-CR estimation & respawn controls, Sound `Sounds` with direct **Play**)** with selective **Update Instances** (category checkboxes) synchronization across all module areas, plus **Instance Properties** (General, Trap, Variables `VarTable`, Visual Transform EE) and **Area Properties** (General with `skyboxes.2da`/`loadscreens.2da`, PvP, Spot/Listen modifiers & Comments, Lighting/Fog with **Hex+RGB Color Picker** & `SunFogColor`/`MoonFogColor`/`SunShadows`/`MoonShadows`, Weather, Audio with `ambientmusic.2da`/`ambientsound.2da` & **Play** preview, Scripts with module `ComboBox` + `Edit`/`Wizard`, Variables `VarTable`, with live 3D preview).
- **Module Tree, Area Contents, Multi-Tab Bar, Find/Build/Test & Extra Viewers**: Aurora-style categorized **Module Tree** (with **lazy-loaded placed `.git` objects** under each Area node) and a dedicated **`Area`** contents tab (automatically synced with the active Area tab, with click-to-focus in 3D, double-click for Instance Properties, and RMB `Open Blueprint` / `Open in New Tab`) alongside the virtual `All Resources` list; **auto-hiding multi-tab document bar** (`document_tabs.py`, hidden when 1 tab is open, with `Open in New Tab` in RMB menus across `All Resources`, `Module Tree`, and `Area`, close buttons, and dirty `*` indicators), global **Find in Module** (`Ctrl+Shift+F`), **Find References** & **Find Unused (Orphan) Resources** dialogs (`module_maintenance_dialogs.py`), **live HAK reload** on `Mod_HakList` change, configurable **Build Module** dialog (`BuildModuleDialog` with incremental script compile, broken transitions `LinkedTo`, unreachable area BFS, missing object/blueprint scripts, broken inventory/encounter refs, duplicate tags, & orphan checks, and clickable **Build Errors** list with jump-to-line), **automatic module backups & configurable autosave** (`module_backup.py`, `PreferencesDialog`), smart dependency-bundling **Export ERF** (`SmartExportERFDialog`), **Test Module** (launches `nwmain`), **Script Wizard** (Quick Templates + multi-condition `AND`/`OR` Conditional Builder + sequential Action Builder), **Module Wizard**, **Plot Wizard** (`Fetch`/`Kill`/`Deliver` quest types + automatic `module.jrl` sync), **Item Wizard**, **Creature Wizard**, **Area Transition Wizard** (atomic multi-document Undo via `EditWorkspace.transaction()`), & Creature Auto-Leveler (`aurora_wizards.py`), virtualized **TLK** editor (no 1000-entry limit), tabular editors for `GIC`, `PTM`, `PTT` (`tabular_editors.py`), and dedicated viewers for `SSF` (with direct audio playback), `SET`, `MDL` (with embedded `ModelPreview3D`), and `NCS` bytecode disassembly.
- **Module & resource management**: `File > New Module...`, `File > Open Module / Save / HAK...` (`.mod`, `.sav`, `.hak`, `.erf`), `File > New HAK...`, `File > Open HAK...`, `Module > Add HAKs...` (plus sidebar HAK button and automatic loading of user HAKs on open), `File > Switch Archive (MOD / HAK)` (seamless switching between the active module and `.hak` archives, plus right-click *Switch to HAK Archive* on attached HAK resources), `File > Add Files to Archive...` (NWHak-style raw file import), `File > Import ERF...`, `File > Export Selected to ERF...`, **HAK / 2DA / Custom TLK conflict checker** (`hak_conflicts.py`), **BioWare Campaign DB (`.dbf`) reader/writer** (`campaign_db.py`), `Module > New/Duplicate/Rename/Delete Resource`, right-click context menu in the resource list, and a tabbed **Module Properties** dialog (`General` with Start Movie, Entry X/Y/Z/Dir, and SoU/HotU Expansion Packs, `Events` with Edit/Wizard buttons, `Custom Content` with `hak/` & `tlk/` discovery and file browser, `Time`, `Variables`) backed by undoable workspace commands.
- **Audio & Image viewers**: cross-platform audio playback (`WAV`, `BMU`, `MP3`, including BioWare `BMU V1.0` and fake-RIFF MP3-in-WAV header stripping) with Play/Stop toggle and `Replace from File`, plus `ImageViewer` (including BioWare DDS decoding) with `Replace from File`.
- **Document lifecycle**: per-resource and joint Undo/Redo (`Edit > Undo` / `Edit > Redo`), active resource and per-file dirty `*` indicators in the resource list and window title, `File > Save`, `File > Save As...`, `File > Revert Resource`, unsaved-changes prompts on open/close, and automatic synchronization of sibling viewer tabs on tab switch.

**3D & 2D Area Editor (`ARE`/`GIT`)**

- 3D area view with stepped tile heights, textured tiles, real tile and object models (toggleable, smooth-shaded and frustum-culled), orbit/pan/zoom, picking and a detail pane, followed by the editable 2D map with 1–16x zoom, scrollbars and middle-button panning.
- Opening either `ARE` or `GIT` automatically opens its sibling in `EditWorkspace` so tiles (`ARE`) and placed objects (`GIT`) can be edited together in 3D/2D with chronological undo/redo and joint saving. Objects without an available model keep coloured markers as a fallback.
- **3D Area Palettes**: collapsible **Tiles** and **Objects** sidebar (`Palettes` toggle). The **Tiles** tab loads the active area's `.set` tileset (Terrains with **`1×1`/`2×2`/`3×3` brush sizes**, Crossers with Aurora-style context-aware auto-tiling for roads/streams/walls, Groups, raw Tiles, **Tile Light Paint** brush with `lightcolor.2da` named colors for `MainLight1/2` and `SrcLight1/2`, and **`Tile_AnimLoop1/2/3`** toggles). The **Objects** tab provides a category dropdown (`Creatures`, `Placeables`, `Doors`, `Waypoints`, `Items`, `Triggers`, `Encounters`, `Sounds`, `Stores`), `All`/`Standard`/`Custom` source filter, RMB blueprint actions (`New`/`Edit`/`Edit Copy`/`Delete`), search, `*palstd.itp` trees, custom module/HAK blueprints, **automatic door snapping to `.set` tile doorway slots**, 3D **sound `MinDistance`/`MaxDistance` radius rings** and **waypoint patrol route polylines** (`WP_*`/`POST_*`), and interactive vertex-by-vertex polygon drawing with live preview for triggers and encounters. Closing the palette sidebar automatically returns the cursor to Select mode.
- Placeables are displayed with their real MDL models; effect-only placeables (particle emitters and lights) use translucent proxy volumes instead of markers because they have no drawable geometry, and particles are not simulated. Triggers and encounters are extruded from their real GIT polygon into a translucent prism with walls, a triangulated top cap and a bright contour.
- Part-based creatures are assembled from a base skeleton, body parts and heads selected through `appearance.2da`, `phenotype.2da` and `capart.2da`, tinted per creature with PLT palettes (`Color_Skin`, `Color_Hair`, `Color_Metal1/2`, `Color_Cloth1/2`, `Color_Leather1/2`, `Color_Tattoo1/2`), including **equipped armor (`ArmorPart_*` + PLT overrides), helmets, cloaks, single- and 3-part weapons, shields, wings (`wingmodel.2da`), and tails (`tailmodel.2da`)**, plus **skeletal animation keyframe evaluation (SLERP), linear-blend skinning (LBS), and 3D particle/VFX emitter simulation & billboard rendering** (`model_animation.py`, toggleable via **Layers > Animate Scene** and **Particles / VFX**). Doors render with open/closed leaf rotation and doorway opening outlines; water surfaces render translucent; fog clip distance, weather (rain/snow), and tileset grass are supported and toggleable in **Layers**.
- **Area Wizard, 3D/2D tools & Dockable Inspector**: `Module > New Area...` (creates `ARE`+`GIT`+`GIC` and registers in `module.ifo`), **Duplicate Area...** (RMB context menu on `ARE`/`GIT` cloning `ARE`+`GIT`+`GIC` and registering in `module.ifo`), `Module > Resize Area...` (undoable), wrapping 3D toolbar (`wx.WrapSizer`), **Layers** visibility toggles (including Weather & Grass), **Tilefade** (hide roofs) & **Play Area Ambient Audio**, day/night **skybox backdrop gradient**, **Camera Presets & Orthographic Top-Down view**, **Tile Eyedropper (`I`)**, **Copy/Paste Tile Grid Fragments**, **visual Tile Light markers & nearest-7 dynamic OpenGL tile lights**, **Object Stamp / Paint mode** (with spacing & optional random rotation/scale), **Drop Selected to Ground**, **Z-offset nudging (`PageUp`/`PageDown`, `Shift` for fine step)** & **Align Selected (X/Y/Z)**, **Toggle Door Open/Closed** (`AnimationState`), **LMB overlapping/nearby object picker menu** (including 3D trigger/encounter footprints), **RMB context menu**, **Box Sel (Marquee)** multiselect tool + `Shift+Click` with atomic batch move/rotate/scale/copy/paste/duplicate/delete (`CompoundCommand`), screen-projected **3D Gizmos** (`Move` / `Rotate` / `Scale`) with a **Classic Gizmo** (1-axis Z rotate + uniform scale) vs **Visual Transform (EE)** (3-axis X/Y/Z rotate & scale via `ObjectVisualTransform`) selector, **live polygon vertex dragging**, **Raise / Lower** tile height brushes, **Tile Grid** overlay, **Minimap preview**, **Day / Night / Off** lighting, non-modal **Dockable Inspector** tab, **Instance Properties** (General, Trap, Variables, Visual Transform EE) & **Area Properties** dialogs (with live 3D preview), **2D 10×6 Tetris inventory grid** (`inventory_grid.py`), **ModelPreview3D animation picker & playback**, **Snap to Grid / Walkmesh height**, interactive **Set Start** tool, **Walkmesh (`WOK` + `DWK` + `PWK`)** overlay & Line-of-Sight check, and Aurora hotkeys (`Ctrl+D`, `Delete`, `WASD`/arrows, `PageUp`/`PageDown`, `F7`, `F9`).

**Reliability and performance**

- Virtual list (`LC_VIRTUAL`): 113k+ entries are not inserted row by row.
- Four independent background runners (`main`, `list`, `game`, `area`) plus a debounced search; stale results are discarded using a generation counter.
- **Asynchronous area loading** (`area_loader.py`): opening or switching areas parses `ARE`/`GIT`, loads the tileset, builds the scene, and preloads/prepares MDL models and TGA/PLT textures off the UI thread (with progress reporting and cancellation), keeping the UI responsive across macOS, Windows, and Linux while keeping `wx` and OpenGL calls strictly on the main thread.
- Game attachment is no longer cancelled by parsing the first row; viewers are rebuilt only after the resource manager is actually installed.
- Map position is preserved when clicking a tile/object or opening the detail pane.

#### Current resource type coverage

| Group | Extensions | Status |
| --- | --- | --- |
| Domain GFF editors | IFO, BIC, UTC, UTI, UTD, UTP, UTT, UTS, UTE, UTM, UTW, FAC, JRL | Dedicated domain editors (`UTM` 5-tab store, `UTW` map notes, 2DA-backed tabs) + editable properties + editable GFF tree |
| Other GFF objects | GUI, ITP, PTM, PTT, GFF, GIC | Editable properties + editable GFF tree |
| Maps | ARE, GIT | Editable 3D + 2D maps (WrapSizer toolbar, Marquee, Gizmos, live polygon vertex drag, Day/Night & tile lights, Dockable Inspector, Minimap, Walkmesh, overlays, interactive Set Start) + properties + GFF |
| Dialogs | DLG | Editable conversation tree (Copy/Paste as Link, reorder, Dialog Props, tokens, Quest/Sound/Anim, Edit/New Script) + `DialogSimulator` helper + properties + GFF |
| Tables | 2DA | Editable grid |
| Images | BMP, TGA, DDS, PNG, JPG, JPEG | Image viewer + Replace from File + 2D portrait/item icon loader |
| Audio | WAV, BMU, MP3 | Audio player (Play/Stop) + Replace from File |
| Soundsets | SSF | SoundSet slot table with StrRef labels, direct audio playback + Hex fallback |
| Tilesets & Models | SET, MDL | Searchable Tileset table / Model node & animation inspector + reusable `ModelPreview3D` widget + editable text |
| Scripts & Bytecode | NSS, NCS | NWScript editor (highlighting, autocomplete, calltips, Reference, Find/Replace, `nwn_script_comp`/`nwnsc` + error line markers, built-in `NCS V1.0` fallback, Script Wizard) & `NCS` bytecode disassembler |
| Walkmeshes | WOK, DWK, PWK | ASCII walkmesh parser & 2D/3D area overlay |
| Strings | TLK | Virtualized searchable TLK viewer/editor (full table, no 1000-entry limit) + binary `TLK V3.0` export + auto-load `Mod_CustomTlk` |
| Text | TXT, INI, TXI, PLT, DFT, LTR, NDB | Editable text view |
| Hex only | INVALID, unknown | Hex fallback |

#### Remaining work

All planned BioWare Aurora Toolset parity features (3D/2D area editing, skeletal skinning/animations, particle/VFX emitters, domain entity editors, conversations, wizards, built-in NWScript compiler with NDB, and HAK archive editing) are implemented. Future work is limited to ongoing polish, performance tuning, and community bug fixes.
