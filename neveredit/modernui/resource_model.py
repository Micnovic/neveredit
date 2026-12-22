"""wx-free adapter layer over ERFFile and ResourceManager."""

import configparser
import io
import logging
import os
import struct
import threading
import tempfile
from dataclasses import dataclass
from typing import Callable, List, Optional

from PIL import Image

from neveredit.edit import EditWorkspace
from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile
from neveredit.file.TalkTableFile import TalkTableFile
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.game import ResourceManager as ResourceManagerModule
from neveredit.util import neverglobals

from neveredit.util.nwn_paths import find_nwn_key

from .archive import is_supported_archive
from .model_loader import ModelLoader
from .twoda_resolver import TwoDAResolver
from .resource_kinds import ResourceKind, kind_for_extension
from .strrefs import StrRefResolver


logger = logging.getLogger('neveredit.modernui')
ResourceManager = ResourceManagerModule.ResourceManager

IMAGE_EXTENSIONS = {'BMP', 'TGA', 'PNG', 'JPG', 'JPEG', 'DDS'}
TEXT_EXTENSIONS = {'NSS', 'TXT', 'INI', 'MDL', 'TXI', 'SET', 'PLT', 'DFT', 'LTR', 'NDB'}
TLK_LIMIT = 1000


def is_blank_image(image):
    """Return True for an all-black texture, which is a common empty tile."""
    if not isinstance(image, Image.Image):
        return False
    try:
        extrema = image.convert('RGB').getextrema()
    except Exception:
        return False
    return all(low == high == 0 for low, high in extrema)


@dataclass(frozen=True)
class ResourceEntry:
    key: tuple
    name: str
    resref: str
    ext: str
    kind: ResourceKind
    type_id: int
    size: int
    source: str
    reader: Callable[[], bytes]


def _erf_reader(erf, key):
    def read():
        return erf.getRawEntryContents(key)
    return read


def _manager_reader(manager, key):
    def read():
        return manager.getRawResource(key) or b''
    return read


def _workspace_reader(workspace, key):
    def read():
        return workspace.get_override_bytes(key) or b''
    return read


def _decode_bioware_dds(data):
    """Decode a BioWare NWN headerless DDS texture (20-byte header + DXT1/DXT5)."""
    if len(data) < 20:
        raise ValueError('BioWare DDS too short')
    width, height, channels, _alpha, _mip_scale = struct.unpack('<5I', data[:20])
    if width == 0 or height == 0 or width > 16384 or height > 16384:
        raise ValueError('invalid BioWare DDS dimensions: {}x{}'.format(width, height))
    if channels == 3:
        fourcc = b'DXT1'
        block_size = 8
    elif channels == 4:
        fourcc = b'DXT5'
        block_size = 16
    else:
        raise ValueError('unsupported BioWare DDS channel count: {}'.format(channels))

    linear_size = max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * block_size
    payload = data[20:20 + linear_size]
    if len(payload) < linear_size:
        raise ValueError('truncated BioWare DDS payload')

    # Wrap in a standard 128-byte Microsoft DDS header for Pillow's DdsImagePlugin.
    dds_flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000
    header = struct.pack(
        '<4s7I11I2I4s5I5I',
        b'DDS ',
        124, dds_flags, height, width, linear_size, 0, 0,
        *([0] * 11),
        32, 0x4, fourcc, 0, 0, 0, 0, 0,
        0x1000, 0, 0, 0, 0,
    )
    image = Image.open(io.BytesIO(header + payload))
    image.load()
    return image.transpose(Image.FLIP_TOP_BOTTOM)


def _open_image_bytes(data, ext=''):
    """Decode standard image formats via Pillow, with BioWare NWN DDS fallback."""
    if ext.upper() == 'DDS' and not data.startswith(b'DDS '):
        return _decode_bioware_dds(data)
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


class ResourceLibrary:
    """Open archives and produce display-ready resource information."""

    def __init__(self):
        self.archive_path = None
        self.game_dir = None
        self.erf = None
        self.manager = None
        self.strrefs = StrRefResolver()
        self.models = ModelLoader(self)
        self.twoda = TwoDAResolver(self, self.strrefs)
        self.workspace = EditWorkspace()
        self.workspace.subscribe(self._on_workspace_changed)
        self._io_lock = threading.RLock()
        self._entries = []
        self.loaded_hak_paths = {}

    def _on_workspace_changed(self, event):
        if event.kind in ('resource_added', 'resource_deleted') and self.erf is not None:
            self._rebuild_entries()

    @property
    def active_archive_kind(self):
        """Return 'HAK', 'MOD', 'ERF', 'SAV', or None for the open archive."""
        if self.archive_path:
            ext = os.path.splitext(self.archive_path)[1].lstrip('.').upper()
            if ext in ('HAK', 'MOD', 'ERF', 'SAV'):
                return ext
        if self.erf is not None:
            raw_type = getattr(self.erf, 'type', '') or ''
            if isinstance(raw_type, bytes):
                raw_type = raw_type.decode('latin1', errors='replace')
            ftype = str(raw_type).strip().upper()
            if ftype in ('HAK', 'MOD', 'ERF', 'SAV'):
                return ftype
        return None

    @property
    def entries(self):
        return list(self._entries)

    def open_archive(self, path, clear_workspace=True):
        path = os.path.abspath(os.fspath(path))
        if not is_supported_archive(path):
            raise ValueError('unsupported archive type: ' + path)

        erf = ERFFile()
        erf.fromFile(path)
        self.close_archive(clear_workspace=clear_workspace)
        self.erf = erf
        self.archive_path = path
        self.manager = None  # old game/module keys no longer apply
        self.game_dir = None
        self._rebuild_entries()
        self._load_module_custom_tlk()
        return self.entries

    def _load_module_custom_tlk(self):
        """Auto-load ``Mod_CustomTlk`` into ``self.strrefs.custom_tlk`` when present."""
        ifo_entry = self.find_entry('module', 'IFO')
        if ifo_entry is None:
            return
        try:
            ifo_gff = self.parse_entry(ifo_entry)
            root = ifo_gff.getRoot() if ifo_gff is not None else None
            if root is None or 'Mod_CustomTlk' not in root.entries:
                return
            tlk_name = str(root.entries['Mod_CustomTlk'][0] or '').strip()
            if not tlk_name:
                return
            if not tlk_name.lower().endswith('.tlk'):
                tlk_name = tlk_name + '.tlk'
            search_dirs = []
            if self.archive_path:
                mod_dir = os.path.dirname(self.archive_path)
                search_dirs.extend([
                    os.path.join(os.path.dirname(mod_dir), 'tlk'),
                    os.path.join(mod_dir, 'tlk'),
                    mod_dir,
                ])
            if self.game_dir:
                search_dirs.append(os.path.join(self.game_dir, 'tlk'))
            for d in search_dirs:
                cand = os.path.join(d, tlk_name)
                if os.path.isfile(cand):
                    tlk = TalkTableFile()
                    tlk.fromFile(cand)
                    self.strrefs.custom_tlk = tlk
                    return
        except Exception:
            logger.debug('could not auto-load Mod_CustomTlk', exc_info=True)

    def close_archive(self, clear_workspace=True):
        if self.erf is not None:
            self.erf.close()
        self.erf = None
        self.archive_path = None
        self.strrefs = StrRefResolver()
        self.models.clear()
        self.twoda.strrefs = self.strrefs
        self.twoda.clear()
        if clear_workspace:
            self.workspace.clear()
        self._entries = []

    def attach_game(self, nwn_dir):
        nwn_dir = os.path.abspath(os.fspath(nwn_dir))
        if not find_nwn_key(nwn_dir):
            raise IOError('not an NWN directory (key file missing): ' + nwn_dir)

        manager = ResourceManager()
        manager.scanGameDir(nwn_dir)
        neverglobals.setResourceManager(manager)
        if self.archive_path:
            manager.addMODFile(self.archive_path)
        self.strrefs = StrRefResolver.from_manager(manager)
        self.models.clear()
        self.twoda.strrefs = self.strrefs
        self.twoda.clear()
        self.manager = manager
        self.game_dir = nwn_dir
        self._rebuild_entries()
        return self.entries

    def list_entries(self, filter_text='', extension=None, source=None):
        """List resources, optionally limited to one source (module/HAK/game)."""
        terms = filter_text.lower().split()
        wanted_ext = extension.upper() if extension else None
        wanted_source = str(source).casefold() if source else None
        result = []
        for entry in self._entries:
            if wanted_ext and entry.ext.upper() != wanted_ext:
                continue
            if wanted_source and str(entry.source).casefold() != wanted_source:
                continue
            haystack = '{} {} {} {} {}'.format(
                entry.name, entry.ext, entry.kind.label, entry.kind.name, entry.source,
            ).lower()
            if all(term in haystack for term in terms):
                result.append(entry)
        return result

    def read_bytes(self, entry):
        with self._io_lock:
            if getattr(entry, 'source', None) == 'module':
                override = self.workspace.get_override_bytes(entry.key)
                if override is not None:
                    return override
            return entry.reader() or b''

    def save_archive(self, target_path=None, overrides=None, removals=None, progress_cb=None):
        """Atomically save the open archive with *overrides* (``{key: bytes}``) and *removals*."""
        if self.erf is None:
            raise IOError('No archive is currently open')
        dest = self.erf.save_with_overrides(
            target_path=target_path,
            overrides=overrides,
            removals=removals,
            progress_cb=progress_cb,
        )
        if target_path is None or os.path.abspath(os.fspath(target_path)) == os.path.abspath(self.archive_path):
            self._rebuild_entries()
        return dest

    def add_module_resource(self, resref, ext, raw_bytes, source=None):
        """Stage a new or replaced resource in the open module and refresh entries."""
        from neveredit.edit.module_factory import validate_resref
        if self.erf is None:
            raise IOError('No archive is currently open')
        clean_resref = validate_resref(resref)
        clean_ext = str(ext or '').strip().upper().lstrip('.')
        key = ResourceManager.keyFromName('{}.{}'.format(clean_resref, clean_ext))
        self.workspace.add_resource(key, raw_bytes, source=source)
        self._rebuild_entries()
        return self.find_entry(clean_resref, clean_ext)

    def delete_module_resource(self, entry, source=None):
        """Stage deletion of a module resource and refresh entries."""
        if self.erf is None:
            raise IOError('No archive is currently open')
        if entry is None or getattr(entry, 'source', None) != 'module':
            raise ValueError('Only module resources can be deleted')
        existed = entry.key in self.erf.entriesByNameAndType
        self.workspace.delete_resource(entry.key, source=source, existed_in_archive=existed)
        self._rebuild_entries()

    def rename_module_resource(self, entry, new_resref, source=None):
        """Rename a module resource to *new_resref* (keeping its extension)."""
        from neveredit.edit.module_factory import validate_resref
        if self.erf is None:
            raise IOError('No archive is currently open')
        if entry is None or getattr(entry, 'source', None) != 'module':
            raise ValueError('Only module resources can be renamed')
        clean_resref = validate_resref(new_resref)
        clean_ext = entry.ext.upper()
        new_key = ResourceManager.keyFromName('{}.{}'.format(clean_resref, clean_ext))
        if new_key == entry.key:
            return entry
        raw = self.read_bytes(entry)
        existed = entry.key in self.erf.entriesByNameAndType
        self.workspace.rename_resource(
            entry.key, new_key, raw, source=source, existed_in_archive=existed,
        )
        self._rebuild_entries()
        return self.find_entry(clean_resref, clean_ext)

    def duplicate_module_resource(self, entry, new_resref, source=None):
        """Duplicate a resource into the open module under *new_resref*."""
        if entry is None:
            raise ValueError('No resource selected')
        raw = self.read_bytes(entry)
        return self.add_module_resource(new_resref, entry.ext, raw, source=source)

    @staticmethod
    def _normalise_resref(resref):
        """NWN resrefs are case-insensitive and may carry a .tga suffix."""
        text = str(resref).rstrip('\0').strip().casefold()
        return text[:-4] if text.endswith('.tga') else text

    def find_entry(self, resref, ext, source=None):
        """Find a resource by resref and extension in the open libraries."""
        wanted = self._normalise_resref(resref)
        wanted_ext = str(ext).upper()
        entries = self._entries
        for entry in entries:
            if source is not None and entry.source != source:
                continue
            if (self._normalise_resref(entry.resref) == wanted
                    and entry.ext.upper() == wanted_ext):
                return entry
        return None

    def get_parsed_resource(self, resref, ext):
        """Parse a sibling resource, or return ``None`` when it is absent."""
        entry = self.find_entry(resref, ext)
        return self.parse_entry(entry) if entry is not None else None

    @staticmethod
    def parse_tileset(data):
        """Read a ``.set`` resource without constructing game Tile objects."""
        parser = configparser.ConfigParser()
        if isinstance(data, bytes):
            data = data.decode('latin1')
        parser.read_string(data or '')
        return parser

    def get_tileset(self, resref):
        """Return the parsed ``.set`` for *resref*, or ``None``."""
        if not resref:
            return None
        data = self.get_parsed_resource(resref, 'SET')
        if data is None:
            return None
        if isinstance(data, configparser.ConfigParser):
            return data
        if isinstance(data, str):
            return self.parse_tileset(data)
        return None

    def get_model(self, resref):
        """Return a parsed MDL model for *resref*, or ``None`` if unavailable."""
        return self.models.get(resref)

    def parse_entry(self, entry):
        """Interpret one resource; unknown types are returned as raw bytes."""
        if getattr(entry, 'source', None) == 'module':
            doc = self.workspace.get_document(entry.key)
            if doc is not None:
                return doc.model
        data = self.read_bytes(entry)
        ext = entry.ext.upper()

        if ext in ResourceManager.GFFFILETYPES:
            parsed = GFFFile()
            parsed.fromFile(io.BytesIO(data), 0)
            return parsed
        if ext == '2DA':
            parsed = TwoDAFile()
            parsed.fromFile(io.StringIO(data.decode('latin1', errors='replace')))
            return parsed
        if ext == 'TLK':
            return self._parse_tlk(data)
        if ext in IMAGE_EXTENSIONS:
            try:
                image = _open_image_bytes(data, ext)
                return image
            except Exception:
                logger.warning('could not decode image resource %s', entry.name, exc_info=True)
                return data
        if ext in TEXT_EXTENSIONS:
            return data.decode('latin1', errors='replace')
        return data

    def _rebuild_entries(self):
        entries = []
        deleted = self.workspace.deleted_keys()
        added = self.workspace.added_keys()
        module_keys = set()

        if self.erf is not None:
            for key, erf_key in self.erf.entriesByNameAndType.items():
                if key in deleted:
                    continue
                resref = key[0].strip('\0') or erf_key.getPrintableName()
                type_id = key[1]
                ext = self._extension(type_id)
                size = len(added[key]) if key in added else erf_key.size
                entries.append(ResourceEntry(
                    key=key,
                    name='{}.{}'.format(resref, ext),
                    resref=resref,
                    ext=ext,
                    kind=kind_for_extension(ext),
                    type_id=type_id,
                    size=size,
                    source='module',
                    reader=_erf_reader(self.erf, erf_key),
                ))
                module_keys.add(key)

            for key, raw in added.items():
                if key in module_keys or key in deleted:
                    continue
                resref = key[0].strip('\0')
                type_id = key[1]
                ext = self._extension(type_id)
                entries.append(ResourceEntry(
                    key=key,
                    name='{}.{}'.format(resref, ext),
                    resref=resref,
                    ext=ext,
                    kind=kind_for_extension(ext),
                    type_id=type_id,
                    size=len(raw),
                    source='module',
                    reader=_workspace_reader(self.workspace, key),
                ))
                module_keys.add(key)

        if self.manager is not None:
            for type_id, keys in self.manager.resourcesByType.items():
                for key in sorted(keys):
                    if key in module_keys or key in deleted:
                        continue
                    resref = key[0].strip('\0')
                    ext = self._extension(type_id)
                    size = 0
                    if key in self.manager.hakResourceKeys:
                        source = 'hak'
                        erf_key = getattr(
                            self.manager.hakResourceKeys[key], 'entriesByNameAndType', {}
                        ).get(key)
                        if erf_key is not None:
                            size = getattr(erf_key, 'size', 0) or 0
                    elif key in self.manager.dirResourceKeys:
                        source = 'module'
                        erf_key = getattr(
                            self.manager.dirResourceKeys[key], 'entriesByNameAndType', {}
                        ).get(key)
                        if erf_key is not None:
                            size = getattr(erf_key, 'size', 0) or 0
                    else:
                        source = 'game'
                    entries.append(ResourceEntry(
                        key=key,
                        name='{}.{}'.format(resref, ext),
                        resref=resref,
                        ext=ext,
                        kind=kind_for_extension(ext),
                        type_id=type_id,
                        size=size,
                        source=source,
                        reader=_manager_reader(self.manager, key),
                    ))

        entries.sort(key=lambda item: (item.ext.lower(), item.name.lower()))
        self._entries = entries

    def reload_haks(self, hak_names, extra_dirs=None):
        """Reload HAK archives on the attached ``ResourceManager`` without reopening the module.

        Returns ``(loaded_names, missing_names)``.
        """
        loaded = []
        missing = []
        names = [str(h or '').strip() for h in (hak_names or ()) if str(h or '').strip()]
        if self.manager is None:
            return loaded, names

        # Remove previously attached HAK keys from ResourceManager maps.
        old_hak_keys = list(getattr(self.manager, 'hakResourceKeys', {}).keys())
        key_file_keys = set(getattr(self.manager, 'keyResourceKeys', {}).keys())
        dir_keys = set(getattr(self.manager, 'dirResourceKeys', {}).keys())
        for key in old_hak_keys:
            self.manager.hakResourceKeys.pop(key, None)
            if key not in key_file_keys and key not in dir_keys:
                res_type = key[1]
                bucket = self.manager.resourcesByType.get(res_type)
                if isinstance(bucket, set):
                    bucket.discard(key)
                elif isinstance(bucket, list) and key in bucket:
                    bucket.remove(key)

        search_dirs = []
        for d in (extra_dirs or ()):
            if d and os.path.isdir(d):
                search_dirs.append(d)
        if self.archive_path:
            mod_dir = os.path.dirname(os.path.abspath(self.archive_path))
            for cand in (
                mod_dir,
                os.path.join(mod_dir, 'hak'),
                os.path.join(os.path.dirname(mod_dir), 'hak'),
            ):
                if os.path.isdir(cand) and cand not in search_dirs:
                    search_dirs.append(cand)
        app_dir = self.game_dir or (self.manager.getAppDir() if hasattr(self.manager, 'getAppDir') else None)
        if app_dir:
            for cand in (
                os.path.join(app_dir, 'hak'),
                os.path.join(app_dir, 'data', 'hak'),
            ):
                if os.path.isdir(cand) and cand not in search_dirs:
                    search_dirs.append(cand)
        user_hak_dir = os.path.join(os.path.expanduser('~/Documents/Neverwinter Nights'), 'hak')
        if os.path.isdir(user_hak_dir) and user_hak_dir not in search_dirs:
            search_dirs.append(user_hak_dir)

        def _find_hak_path(hak_name):
            target = hak_name if hak_name.lower().endswith('.hak') else hak_name + '.hak'
            target_l = target.lower()
            for folder in search_dirs:
                try:
                    for fname in os.listdir(folder):
                        if fname.lower() == target_l:
                            return os.path.join(folder, fname)
                except OSError:
                    continue
            return None

        # Later HAKs have lower priority, so load in reverse order.
        self.loaded_hak_paths.clear()
        for hak in reversed(names):
            path = _find_hak_path(hak)
            if path is None:
                missing.append(hak)
                continue
            try:
                self.manager.addHAKFile(path)
                self.loaded_hak_paths[hak.lower()] = path
                loaded.append(hak)
            except Exception:
                missing.append(hak)

        loaded.reverse()
        missing.reverse()
        if hasattr(self.manager, 'buildResourceTable'):
            self.manager.buildResourceTable()
        else:
            for key in getattr(self.manager, 'hakResourceKeys', {}).keys():
                self.manager.resourcesByType.setdefault(key[1], set()).add(key)
        if hasattr(self.manager, 'clearCache'):
            self.manager.clearCache()
        if hasattr(self, '_tilesets'):
            self._tilesets.clear()
        self._rebuild_entries()
        return loaded, missing

    @staticmethod
    def _extension(type_id):
        ext = ResourceManager.extensionFromResType(type_id)
        return ext if isinstance(ext, str) else 'UNK'

    @staticmethod
    def _parse_tlk(data):
        fd, path = tempfile.mkstemp(suffix='.tlk')
        try:
            with os.fdopen(fd, 'wb') as output:
                output.write(data)
            tlk = TalkTableFile()
            tlk.fromFile(path)
            count = int(getattr(tlk, 'stringCount', 0) or 0)
            lines = []
            for index in range(count):
                try:
                    text = tlk.getString(index) or ''
                except Exception:
                    text = ''
                lines.append('{}: {}'.format(index, text))
            try:
                tlk.tlkFile.close()
            except Exception:
                pass
            return lines
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def close(self):
        self.close_archive()
        self.manager = None
        self.game_dir = None
