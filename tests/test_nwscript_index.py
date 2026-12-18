"""Tests for the wx-free nwscript.nss symbol index."""

from neveredit.modernui.nwscript_index import NWScriptIndex, parse_nwscript_source


SAMPLE_NWSCRIPT = """
// Standard boolean true constant
int TRUE = 1;
const float PI = 3.14159;

// Get the first PC in the module.
// Returns OBJECT_INVALID if none.
object GetFirstPC();

// Send a message to a player character.
void SendMessageToPC(object oPlayer, string szMessage);
"""


def test_parse_nwscript_source_functions_and_constants():
    symbols = parse_nwscript_source(SAMPLE_NWSCRIPT)
    by_name = {s.name: s for s in symbols}
    assert 'TRUE' in by_name
    assert by_name['TRUE'].kind == 'constant'
    assert 'Standard boolean' in by_name['TRUE'].doc

    assert 'PI' in by_name
    assert by_name['PI'].kind == 'constant'

    assert 'GetFirstPC' in by_name
    assert by_name['GetFirstPC'].kind == 'function'
    assert by_name['GetFirstPC'].signature == 'object GetFirstPC()'
    assert 'first PC' in by_name['GetFirstPC'].doc

    assert 'SendMessageToPC' in by_name
    assert by_name['SendMessageToPC'].signature == (
        'void SendMessageToPC(object oPlayer, string szMessage)'
    )


def test_nwscript_index_search_and_completions():
    idx = NWScriptIndex(parse_nwscript_source(SAMPLE_NWSCRIPT))
    assert idx.lookup('GetFirstPC') is not None
    assert idx.lookup('NonExistent') is None
    assert idx.completions('Get') == ['GetFirstPC']
    assert len(idx.search(kind='function')) == 2
    assert len(idx.search(kind='constant')) == 2
    assert [s.name for s in idx.search(query='message')] == ['SendMessageToPC']
