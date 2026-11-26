"""Smoke tests for the Python 3 port of neveredit's core."""

import io
import os
import struct
import subprocess
import sys

import pytest

from neveredit.file import GFFFile
from neveredit.file.ERFFile import ERFFile
from neveredit.file.TalkTableFile import TalkTableFile
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.game import ResourceManager


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(REPO_ROOT, 'neveredit', 'run', 'nevercommand')


def build_key_bif(nwn_dir):
    payload = b'hello bif'
    bif = bytearray(b'BIF ' + b'V1  ')
    bif += struct.pack('<III', 1, 0, 20)
    bif += struct.pack('<IIIHH', 0, 36, len(payload), 2010, 0)
    bif += payload
    (nwn_dir / 'test.bif').write_bytes(bif)

    name = b'test.bif\0'
    file_table = 64
    name_offset = file_table + 12
    key_table = name_offset + len(name)
    key = bytearray(b'KEY ' + b'V1  ')
    key += struct.pack('<IIIIII', 1, 1, file_table, key_table, 0, 0)
    key += b'\0' * 32
    key += struct.pack('<IIHH', len(bif), name_offset, len(name), 0)
    key += name
    key += b'test'.ljust(16, b'\0') + struct.pack('<HI', 2010, 0)
    (nwn_dir / 'chitin.key').write_bytes(key)


def build_tlk(nwn_dir, text=b'Hello strref'):
    count = 1
    data_offset = 20 + count * 40
    tlk = bytearray(b'TLK ' + b'V3.0')
    tlk += struct.pack('<III', 0, count, data_offset)
    tlk += struct.pack('<I16sIIIIf', 1, b'\0' * 16, 0, 0, 0, len(text), 0.0)
    tlk += text
    (nwn_dir / 'dialog.tlk').write_bytes(tlk)


@pytest.fixture
def nwn_dir(tmp_path):
    build_key_bif(tmp_path)
    build_tlk(tmp_path)
    return tmp_path


def test_gff_roundtrip():
    gff = GFFFile.GFFFile()
    gff.type = 'TEST'
    gff.version = 'V1.0'
    gff.rootStructure = GFFFile.GFFStruct()
    gff.add('Name', 'Hello', 'CExoString')
    gff.add('Count', 7, 'INT')
    gff.add('Letter', 'A', 'CHAR')

    buffer = io.BytesIO()
    gff.toFile(buffer)
    buffer.seek(0)

    parsed = GFFFile.GFFFile()
    parsed.fromFile(buffer, 0)
    assert parsed.type == b'TEST'
    assert parsed.version == b'V1.0'
    assert parsed['Name'] == 'Hello'
    assert parsed['Count'] == 7
    assert parsed['Letter'] == 'A'


def test_erf_roundtrip(tmp_path):
    path = tmp_path / 'demo.mod'
    erf = ERFFile('MOD')
    erf.addRawResourceByName('demo.nss', b'// demo\n')
    erf.toFile(str(path))

    parsed = ERFFile()
    parsed.fromFile(str(path))
    key = next(iter(parsed.entriesByNameAndType))
    assert ResourceManager.ResourceManager.nameFromKey(key) == 'demo.NSS'
    assert parsed.getRawEntryContents(parsed.entriesByNameAndType[key]) == b'// demo\n'


def test_key_bif_and_resource_manager(nwn_dir):
    manager = ResourceManager.ResourceManager()
    manager.scanGameDir(str(nwn_dir))

    keys = manager.getKeysWithExtensions('NCS')
    assert len(keys) == 1
    assert manager.getRawResourceByName('test.ncs') == b'hello bif'
    assert manager.getDialogString(0) == 'Hello strref'


def test_two_da(tmp_path):
    path = tmp_path / 'demo.2da'
    path.write_text('2DA V1.0\n  COL1 COL2\n0 a b\n1 c d\n', encoding='latin1')
    parsed = TwoDAFile()
    parsed.fromFile(path.open('r', encoding='latin1'))
    assert parsed.columnLabels == ['RowNumber', 'COL1', 'COL2']
    assert parsed.getEntry(1, 'COL2') == 'd'


def test_cli_lookup_get_and_strref(nwn_dir):
    def run(*args):
        return subprocess.run(
            [sys.executable, CLI, '-d', str(nwn_dir), *args],
            check=True, capture_output=True,
        )

    result = run('lookup', 'NCS')
    assert b'test.NCS' in result.stdout

    result = run('get', 'test.ncs')
    assert result.stdout == b'hello bif'

    result = run('strref', '0x0')
    assert result.stdout.strip() == b'Hello strref'
