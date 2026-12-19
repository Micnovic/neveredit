"""Unit tests for Phase 4: DFT/LTR/NDB text classification, Find References, Orphans."""

from types import SimpleNamespace

from neveredit.edit.module_refs import find_orphan_resources, find_references
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.resource_kinds import ResourceKind
from neveredit.modernui.resource_model import TEXT_EXTENSIONS


class _FakeResources:
    def __init__(self, entries, parsed_map, bytes_map):
        self.entries = entries
        self._parsed = parsed_map
        self._bytes = bytes_map

    def parse_entry(self, entry):
        return self._parsed.get(entry.name)

    def read_bytes(self, entry):
        return self._bytes.get(entry.name, b'')


def test_text_extensions_include_dft_ltr_ndb():
    for ext in ('DFT', 'LTR', 'NDB'):
        assert ext in TEXT_EXTENSIONS


def test_find_references_and_orphans():
    utc = GFFFile()
    root = GFFStruct(0xFFFFFFFF)
    root.add('ScriptSpawn', 'sc_used', 'ResRef')
    utc.rootStructure = root

    e_utc = SimpleNamespace(name='goblin.utc', resref='goblin', ext='UTC', source='module', kind=ResourceKind.CREATURE)
    e_used = SimpleNamespace(name='sc_used.nss', resref='sc_used', ext='NSS', source='module', kind=ResourceKind.SCRIPT)
    e_orphan = SimpleNamespace(name='sc_unused.nss', resref='sc_unused', ext='NSS', source='module', kind=ResourceKind.SCRIPT)

    res = _FakeResources(
        entries=[e_utc, e_used, e_orphan],
        parsed_map={'goblin.utc': utc},
        bytes_map={
            'sc_used.nss': b'void main() { // sc_used\n}',
            'sc_unused.nss': b'void main() {}',
        },
    )

    refs = find_references(res, 'sc_used')
    assert len(refs) == 2
    assert any(r.source_name == 'goblin.utc' and r.field_path == 'ScriptSpawn' for r in refs)
    assert any(r.source_name == 'sc_used.nss' for r in refs)

    orphans = find_orphan_resources(res)
    orphan_names = {o.name for o in orphans}
    assert 'sc_unused.nss' in orphan_names
    assert 'sc_used.nss' not in orphan_names
