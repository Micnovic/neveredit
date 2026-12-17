"""Tests for TextCodec, SetTextCommand, and TextEditorPanel."""

from types import SimpleNamespace

import pytest

from neveredit.edit import (
    EditWorkspace,
    SetTextCommand,
    TextCodec,
    TextDocument,
    codec_for_extension,
)
from neveredit.modernui.resource_kinds import kind_for_extension


def _make_script_entry(source='module'):
    return SimpleNamespace(
        key=('on_enter', 'NSS'),
        name='on_enter.nss',
        resref='on_enter',
        ext='NSS',
        source=source,
        kind=kind_for_extension('NSS'),
    )


def test_text_codec_roundtrip_and_commands():
    assert isinstance(codec_for_extension('NSS'), TextCodec)
    assert isinstance(codec_for_extension('TXT'), TextCodec)
    assert isinstance(codec_for_extension('INI'), TextCodec)

    ws = EditWorkspace()
    entry = _make_script_entry()
    raw = b'void main() {\n    // hello\n}\n'
    doc = ws.open_document(entry, raw)
    assert isinstance(doc.model, TextDocument)
    assert doc.model.text == 'void main() {\n    // hello\n}\n'
    assert ws.is_dirty(entry.key) is False

    ws.execute_command(entry.key, SetTextCommand(doc.model, 'void main() {}\n'))
    assert ws.is_dirty(entry.key) is True
    assert doc.serialize() == b'void main() {}\n'

    ws.undo(entry.key)
    assert doc.model.text == 'void main() {\n    // hello\n}\n'
    assert ws.is_dirty(entry.key) is False

    ws.redo(entry.key)
    assert doc.model.text == 'void main() {}\n'
    assert ws.is_dirty(entry.key) is True


def test_text_editor_panel_edit_undo_revert():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.text_editor import TextEditorPanel

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        entry = _make_script_entry()
        raw = b'void main() {\n}\n'
        doc = ws.open_document(entry, raw)

        panel = TextEditorPanel(frame, doc.model, entry=entry, workspace=ws)
        assert panel.editable is True
        assert panel.get_text() == 'void main() {\n}\n'

        panel.set_text('void main() {\n    int x = 1;\n}\n')
        assert panel.commit_now() is True
        assert doc.model.text == 'void main() {\n    int x = 1;\n}\n'
        assert ws.is_dirty(entry.key) is True

        # Undo updates the editor widget
        ws.undo(entry.key)
        assert panel.get_text() == 'void main() {\n}\n'

        # Redo updates the editor widget
        ws.redo(entry.key)
        assert panel.get_text() == 'void main() {\n    int x = 1;\n}\n'

        # Revert restores original text
        ws.revert_document(entry.key)
        assert panel.get_text() == 'void main() {\n}\n'
        assert ws.is_dirty(entry.key) is False
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
