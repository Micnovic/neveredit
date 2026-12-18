"""Headless tests for the modern UI's wx-free adapter layer."""

import io
import os

from PIL import Image

from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.extraction import extract_entries
from neveredit.modernui.resource_kinds import ResourceKind, kind_for_extension
from neveredit.modernui.resource_model import (
    ResourceEntry,
    ResourceLibrary,
    is_blank_image,
)


def build_module(path):
    erf = ERFFile('MOD')
    erf.addRawResourceByName('demo.nss', b'// demo script\n')
    erf.addRawResourceByName('demo.2da', b'2DA V1.0\n COL1 COL2\n0 a b\n1 c d\n')
    erf.addRawResourceByName(
        'demo.set', b'[GENERAL]\nCount=1\n[TILE5]\nImagemap2D=TTR01_5\n',
    )
    texture = io.BytesIO()
    Image.new('RGBA', (2, 2), (10, 20, 30, 255)).save(texture, format='TGA')
    erf.addRawResourceByName('ttr01_5.tga', texture.getvalue())

    gff = GFFFile()
    gff.type = 'TEST'
    gff.version = 'V1.0'
    gff.rootStructure = GFFStruct()
    gff.add('Name', 'Hello', 'CExoString')
    gff.add('Count', 7, 'INT')
    buffer = io.BytesIO()
    gff.toFile(buffer)
    erf.addRawResourceByName('module.ifo', buffer.getvalue())

    erf.toFile(str(path))
    return str(path)


def test_library_lists_and_reads_resources(tmp_path):
    module = build_module(tmp_path / 'demo.mod')
    library = ResourceLibrary()
    entries = library.open_archive(module)

    names = {entry.name for entry in entries}
    assert {'demo.NSS', 'demo.2DA', 'module.IFO'} <= names
    assert all(entry.source == 'module' for entry in entries)

    nss = next(entry for entry in entries if entry.ext == 'NSS')
    assert nss.kind is ResourceKind.SCRIPT
    assert library.read_bytes(nss) == b'// demo script\n'

    filtered = library.list_entries('demo', extension='2DA')
    assert [entry.name for entry in filtered] == ['demo.2DA']
    library.close()


def test_library_parses_2da_and_gff(tmp_path):
    module = build_module(tmp_path / 'demo.mod')
    library = ResourceLibrary()
    entries = library.open_archive(module)

    table_entry = next(e for e in entries if e.ext == '2DA')
    assert table_entry.kind is ResourceKind.TABLE_2DA
    twoda = library.parse_entry(table_entry)
    assert twoda.getEntry(1, 'COL2') == 'd'

    module_entry = next(e for e in entries if e.name == 'module.IFO')
    assert module_entry.kind is ResourceKind.MODULE
    gff = library.parse_entry(module_entry)
    assert gff['Name'] == 'Hello'
    assert gff['Count'] == 7
    library.close()


def test_library_finds_sibling_resources_and_tilesets(tmp_path):
    module = build_module(tmp_path / 'demo.mod')
    library = ResourceLibrary()
    library.open_archive(module)

    assert library.find_entry('demo', 'SET') is not None
    assert library.find_entry('DEMO', 'set') is not None
    assert library.find_entry('TTR01_5.TGA', 'tga') is not None
    assert library.find_entry('missing', 'ARE') is None
    assert library.get_parsed_resource('missing', 'ARE') is None

    tileset = library.get_tileset('DEMO')
    assert tileset.get('TILE5', 'Imagemap2D') == 'TTR01_5'

    image = library.get_parsed_resource('ttr01_5', 'TGA')
    assert isinstance(image, Image.Image)
    assert image.size == (2, 2)
    assert not is_blank_image(image)
    assert is_blank_image(Image.new('RGB', (2, 2), (0, 0, 0)))
    assert not is_blank_image(b'not an image')
    library.close()


def test_list_entries_filters_by_source(tmp_path):
    module = build_module(tmp_path / 'demo.mod')
    library = ResourceLibrary()
    library.open_archive(module)
    game = ResourceEntry(
        key=('game', 1), name='game.TGA', resref='game', ext='TGA',
        kind=kind_for_extension('TGA'), type_id=1, size=0,
        source='game', reader=lambda: b'',
    )
    library._entries.append(game)

    module_entries = library.list_entries(source='module')
    assert module_entries and all(e.source == 'module' for e in module_entries)
    assert all(e.source == 'game' for e in library.list_entries(source='game'))
    assert game in library.list_entries()
    library.close()


def test_extract_entries_preserves_bytes(tmp_path):
    module = build_module(tmp_path / 'demo.mod')
    library = ResourceLibrary()
    entries = library.open_archive(module)
    outdir = tmp_path / 'extracted'

    paths = extract_entries(library, entries, str(outdir))
    assert len(paths) == len(entries)
    for entry, path in zip(entries, paths):
        assert os.path.basename(path) == entry.name.lower()
        with open(path, 'rb') as handle:
            assert handle.read() == library.read_bytes(entry)

    repeated = extract_entries(library, entries, str(outdir))
    assert any('_1' in os.path.basename(path) for path in repeated)
    library.close()


def test_open_archive_can_defer_workspace_clear(tmp_path):
    first = build_module(tmp_path / 'first.mod')
    second = build_module(tmp_path / 'second.mod')
    library = ResourceLibrary()
    library.open_archive(first)

    events = []
    library.workspace.subscribe(events.append)

    library.open_archive(second, clear_workspace=False)
    assert events == []

    library.workspace.clear()
    assert [e.kind for e in events] == ['cleared']
    library.close()
