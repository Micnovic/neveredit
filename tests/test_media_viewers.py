"""Tests for BinaryCodec, ReplaceBytesCommand, AudioViewer, and ReplaceableImageViewer."""

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from neveredit.edit import (
    BinaryCodec,
    BinaryDocument,
    EditWorkspace,
    ReplaceBytesCommand,
    codec_for_extension,
)
from neveredit.modernui.resource_kinds import kind_for_extension


def _make_png_bytes(color):
    img = Image.new('RGB', (8, 8), color)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def _make_entry(resref, ext, source='module'):
    return SimpleNamespace(
        key=(resref, ext),
        name='{}.{}'.format(resref, ext.lower()),
        resref=resref,
        ext=ext,
        source=source,
        kind=kind_for_extension(ext),
    )


def test_binary_codec_and_replace_command():
    assert isinstance(codec_for_extension('WAV'), BinaryCodec)
    assert isinstance(codec_for_extension('TGA'), BinaryCodec)
    assert isinstance(codec_for_extension('PNG'), BinaryCodec)

    ws = EditWorkspace()
    entry = _make_entry('theme', 'WAV')
    doc = ws.open_document(entry, b'RIFF0000')
    assert isinstance(doc.model, BinaryDocument)
    assert doc.serialize() == b'RIFF0000'

    ws.execute_command(entry.key, ReplaceBytesCommand(doc.model, b'RIFF9999'))
    assert doc.serialize() == b'RIFF9999'
    assert ws.is_dirty(entry.key) is True

    ws.undo(entry.key)
    assert doc.serialize() == b'RIFF0000'
    assert ws.is_dirty(entry.key) is False


def test_audio_and_image_viewers_replace_and_revert():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.media_viewers import AudioViewer, ReplaceableImageViewer

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()

        # AudioViewer
        wav_entry = _make_entry('click', 'WAV')
        wav_doc = ws.open_document(wav_entry, b'RIFF1111')
        audio = AudioViewer(frame, wav_doc.model, entry=wav_entry, workspace=ws)
        assert audio.editable is True
        assert audio.replace_bytes(b'RIFF2222') is True
        assert audio.raw_bytes == b'RIFF2222'
        ws.revert_document(wav_entry.key)
        assert audio.raw_bytes == b'RIFF1111'

        # ReplaceableImageViewer
        img_entry = _make_entry('icon', 'PNG')
        red_png = _make_png_bytes((255, 0, 0))
        blue_png = _make_png_bytes((0, 0, 255))
        img_doc = ws.open_document(img_entry, red_png)
        viewer = ReplaceableImageViewer(frame, img_doc.model, entry=img_entry, workspace=ws)
        assert viewer.editable is True
        assert viewer.image is not None
        assert viewer.replace_bytes(blue_png) is True
        assert img_doc.serialize() == blue_png
        ws.undo(img_entry.key)
        assert img_doc.serialize() == red_png
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
