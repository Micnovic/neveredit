# neveredit

![image](https://user-images.githubusercontent.com/9730025/150209340-9aa060a7-240d-4019-8639-7ab7956e22ff.png)

This is an import of an old sourceforge project. Neveredit is an editor for Bioware's Neverwinter Nights game. 

It also includes all the low level libraries and a command line tool to read and write the binary format files that the game uses.

The modern viewer renders NWN areas in **3D** using the game's own tile models, object models and textures, alongside the classic 2D top-down map.

Note that this used an external open source Neverwinter Nights script compiler written in C - not included here.

![image](https://user-images.githubusercontent.com/9730025/150209168-d003adc6-a10b-47c4-8bb3-4c579e344e96.png)

## Current status of the wxPython port

### What has been done

**Backend and infrastructure**

- The NeverEdit core has been ported to Python 3: file formats, CLI and the OpenGL vector math.
- A modern wxPython Phoenix browser: resource list, search, source filter, drag & drop, extraction, log, preferences and background tasks.
- Resources are classified with a wx-free `ResourceKind` and dispatched through `ViewerRegistry` using `viewer_hint`. String references are resolved by a separate wx-free `StrRefResolver`.
- A wx-free editing core (`neveredit/edit`) provides `EditWorkspace`, `ResourceDocument`, per-resource `CommandStack` undo/redo, `GFFCodec`, GFF path resolution (`GFFPath`), and typed field validation/formatting.
- Binary serialization in `GFFFile`, `BinaryDataHandler`, and `ERFFile` supports full GFF round-trips and atomic archive saving via `save_with_overrides`.
- Both classic and Enhanced Edition installations are supported: keys in `data/`, TLK files in `lang/`, automatic attachment when a module is opened, and `/Applications/Neverwinter Nights Enhanced Edition` as the default macOS path.
- Builds are produced with PyInstaller as `dist/NeverEdit.app`.

**Editing (GFF)**

- Resources from the open module/archive (`source == 'module'`) are editable in the **GFF** tab; game and HAK resources remain read-only.
- **Value editing**: 3-column GFF tree (`Field | Type | Value`) paired with a typed inspector for scalars, `Struct ID`, `VOID` hex blobs, and `CExoLocString` (StrRef with TLK preview and per-language text table).
- **Structural editing**: toolbar actions and right-click context menu to add, rename, and delete fields, and to add, duplicate, delete, or reorder (`Up`/`Down`) `LIST` items.
- **Document lifecycle**: per-resource Undo/Redo (`Edit > Undo` / `Edit > Redo`), dirty `*` indicators in the resource list and window title, `File > Save`, `File > Save As...`, `File > Revert Resource`, unsaved-changes prompts on open/close, and automatic synchronization of sibling viewer tabs on tab switch.

**Viewers**

- Read-only semantic property pages for GFF resources, grouped by section, plus the GFF tree and a hex dump at the end.
- DLG: conversation tree with NPC/PC/link nodes and a word-wrapped detail pane.
- ARE/GIT: 3D area view with stepped tile heights, textured tiles, real tile and object models (toggleable, smooth-shaded and frustum-culled), orbit/pan/zoom, picking and a detail pane, followed by the 2D map with 1–16x zoom, scrollbars and middle-button panning. Opening either `ARE` or `GIT` automatically opens its sibling in `EditWorkspace` so tiles (`ARE`) and placed objects (`GIT`) can be edited together in 3D/2D with chronological undo/redo and joint saving. Objects without an available model keep coloured markers as a fallback.
- 3D Area Palettes: collapsible **Tiles** and **Objects** sidebar in the 3D editor (`Palettes` toggle). The **Tiles** tab loads the active area's `.set` tileset (Terrains, Crossers with Aurora-style context-aware auto-tiling for roads/streams/walls, Groups, and raw Tiles). The **Objects** tab provides a category dropdown (`Creatures`, `Placeables`, `Doors`, `Waypoints`, `Items`, `Triggers`, `Encounters`, `Sounds`, `Stores`) with search, `*palstd.itp` trees, custom module/HAK blueprints, and interactive vertex-by-vertex polygon drawing with live preview for triggers and encounters. Closing the palette sidebar automatically returns the cursor to Select mode.
- Placeables are displayed with their real MDL models; effect-only placeables (particle emitters and lights) use translucent proxy volumes instead of markers because they have no drawable geometry, and particles are not simulated. Triggers and encounters are extruded from their real GIT polygon into a translucent prism with walls, a triangulated top cap and a bright contour — not an axis-aligned bounding box.
- Part-based creatures are assembled from a base skeleton, body parts and heads selected through `appearance.2da`, `phenotype.2da` and `capart.2da`. Each part is attached to its skeleton node and tinted per creature with PLT palettes built from the `Color_Skin`, `Color_Hair`, `Color_Metal1/2`, `Color_Cloth1/2`, `Color_Leather1/2` and `Color_Tattoo1/2` fields. Equipped armour, weapons, cloaks, wings/tails, animations and skinning are not rendered yet.
- 2DA grid; TLK string list (currently the first 1000 entries only); text view for NSS, TXT, INI, TXI, MDL, SET and PLT; images; hex fallback.
- All-black TGA textures fall back to the base tile colour.

**Reliability and performance**

- Virtual list (`LC_VIRTUAL`): 113k+ entries are not inserted row by row.
- Three independent runners (`main`, `list`, `game`) plus a debounced search; stale results are discarded using a generation counter.
- Game attachment is no longer cancelled by parsing the first row; viewers are rebuilt only after the resource manager is actually installed.
- Map position is preserved when clicking a tile/object or opening the detail pane.


### Current resource type coverage

| Group | Extensions | Status |
| --- | --- | --- |
| GFF objects | IFO, BIC, UTC, UTI, UTD, UTP, UTW, UTT, UTS, UTE, UTM, FAC, JRL, GUI, ITP, PTM, PTT, GFF, GIC | Properties + editable GFF tree |
| Maps | ARE, GIT | 3D + 2D maps + properties + GFF |
| Dialogs | DLG | Conversation + properties |
| Tables | 2DA | Grid |
| Images | BMP, TGA, DDS, PNG, JPG, JPEG | Image |
| Text | NSS, TXT, INI, TXI, SET, PLT, MDL | Text viewer |
| Strings | TLK | String list, first 1000 entries only |
| Hex only | WAV, BMU, MP3, NCS, WOK, DWK, PWK, SSF, DFT, LTR, NDB, INVALID, unknown | Hex fallback |

Every resource can be opened technically, but the last group has no semantic viewer yet.

### Remaining work

Priority order:

1. **Audio (`WAV`, `BMU`, `MP3`)** — a wx-free model with metadata/samples plus `wx.media.MediaCtrl`, play/stop buttons and duration; use `wave` for WAV and a media backend/conversion for MP3/BMU.
2. **SSF sound sets** — `SoundSetFile` already exists; show a table of sound variants with strref labels instead of hex.
3. **SET tilesets** — a visual grid of all tiles with IDs and TGA names instead of plain text; this fits well with the area map.
4. **TLK** — a full virtualized table with search and pagination, without the 1000-entry limit; show both `dialog.tlk` and custom module TLK files.
5. **Walkmeshes (`WOK`, `DWK`, `PWK`)** — parse into a wx-free model and overlay a 2D triangle/edge view on the area map; 3D later.
6. **MDL viewer** — area tile models are now parsed with vendored `cleanmodels` and drawn in the 3D map; a standalone node/mesh/animation tree viewer is still pending.
7. **NCS/NSS** — an NCS bytecode disassembler and NWScript syntax highlighting for NSS.
8. **Small gaps** — classify `DFT`, `LTR` and `NDB` as `TEXT`; show `ITP`/`PTM`/`PTT` palettes and `GIC` as tables/grids.
9. **Archives (`KEY`/`BIF`/`ERF`)** — an inspector for installed data and module contents.
