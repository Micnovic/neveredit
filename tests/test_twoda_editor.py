"""Tests for TwoDACodec, 2DA commands, and TwoDAEditorPanel."""

from types import SimpleNamespace

import pytest

from neveredit.edit import (
    DeleteTwoDARowCommand,
    EditWorkspace,
    InsertTwoDARowCommand,
    SetTwoDACellCommand,
    TwoDACodec,
    codec_for_extension,
)
from neveredit.modernui.resource_kinds import kind_for_extension


SAMPLE_2DA = (
    b'2DA V2.0\r\n'
    b'\r\n'
    b'      Label       Cost\r\n'
    b'0     SWORD       100\r\n'
    b'1     SHIELD      ****\r\n'
)


def _make_2da_entry(source='module'):
    return SimpleNamespace(
        key=('items', '2DA'),
        name='items.2da',
        resref='items',
        ext='2DA',
        source=source,
        kind=kind_for_extension('2DA'),
    )


def test_twoda_codec_roundtrip_and_commands():
    codec = codec_for_extension('2DA')
    assert isinstance(codec, TwoDACodec)

    ws = EditWorkspace()
    entry = _make_2da_entry()
    doc = ws.open_document(entry, SAMPLE_2DA)

    assert doc.model.columnLabels == ['RowNumber', 'Label', 'Cost']
    assert len(doc.model.rows) == 2

    # Edit cell
    ws.execute_command(entry.key, SetTwoDACellCommand(doc.model, 1, 2, '250'))
    assert doc.model.rows[1][2] == '250'
    assert ws.is_dirty(entry.key) is True

    # Serialize and re-decode
    encoded = doc.serialize()
    reloaded = codec.decode(encoded)
    assert reloaded.rows[1][2] == '250'

    # Insert row + Undo
    ws.execute_command(entry.key, InsertTwoDARowCommand(doc.model))
    assert len(doc.model.rows) == 3
    assert doc.model.rows[2] == ['2', '****', '****']

    ws.undo(entry.key)
    assert len(doc.model.rows) == 2

    # Delete row + Undo
    ws.execute_command(entry.key, DeleteTwoDARowCommand(doc.model, 0))
    assert len(doc.model.rows) == 1
    assert doc.model.rows[0][1] == 'SHIELD'

    ws.undo(entry.key)
    assert len(doc.model.rows) == 2
    assert doc.model.rows[0][1] == 'SWORD'


def test_twoda_editor_panel_edit_add_delete_revert():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.twoda_editor import TwoDAEditorPanel

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        entry = _make_2da_entry()
        doc = ws.open_document(entry, SAMPLE_2DA)

        panel = TwoDAEditorPanel(frame, doc.model, entry=entry, workspace=ws)
        assert panel.editable is True
        assert panel.grid.GetNumberRows() == 2
        assert panel.grid.GetCellValue(0, 1) == 'SWORD'

        # Edit cell via panel
        assert panel.set_cell_value(0, 2, '500') is True
        assert panel.grid.GetCellValue(0, 2) == '500'
        assert doc.model.rows[0][2] == '500'

        # Add row
        assert panel.add_row() is True
        assert panel.grid.GetNumberRows() == 3

        # Delete row
        assert panel.delete_row(2) is True
        assert panel.grid.GetNumberRows() == 2

        # Undo restores deleted row
        ws.undo(entry.key)
        assert panel.grid.GetNumberRows() == 3

        # Revert restores original table
        ws.revert_document(entry.key)
        assert panel.grid.GetNumberRows() == 2
        assert panel.grid.GetCellValue(0, 2) == '100'
        assert ws.is_dirty(entry.key) is False
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
