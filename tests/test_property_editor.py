"""Tests for editable PropertyViewer and EditWorkspace live synchronization."""

import io
from types import SimpleNamespace

import pytest

from neveredit.edit import EditWorkspace, FieldStep, GFFPath, SetFieldValueCommand
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.properties import build_property_rows
from neveredit.modernui.resource_kinds import kind_for_extension


def _make_creature_gff():
    gff = GFFFile()
    gff.type = 'UTC '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root
    root.add('Tag', 'GOBLIN_01', 'CExoString')
    root.add('Plot', 0, 'BYTE')
    root.add('ChallengeRating', 1.5, 'FLOAT')
    root.add('CustomInt', 42, 'INT')
    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def _make_entry(source='module'):
    return SimpleNamespace(
        key=('goblin', 'UTC'),
        name='goblin.utc',
        resref='goblin',
        ext='UTC',
        source=source,
        kind=kind_for_extension('UTC'),
    )


def test_property_rows_include_gff_paths():
    raw = _make_creature_gff()
    ws = EditWorkspace()
    entry = _make_entry()
    doc = ws.open_document(entry, raw)

    rows = build_property_rows(entry, doc.model)
    by_name = {r.name: r for r in rows}

    assert by_name['Tag'].path == GFFPath((FieldStep('Tag'),))
    assert by_name['Plot'].path == GFFPath((FieldStep('Plot'),))
    assert by_name['CustomInt'].section == 'Other'
    assert by_name['CustomInt'].path == GFFPath((FieldStep('CustomInt'),))


def test_property_editor_edit_and_live_sync():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.property_editor import PropertyEditorPanel

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        raw = _make_creature_gff()
        ws = EditWorkspace()
        entry = _make_entry()
        doc = ws.open_document(entry, raw)
        rows = build_property_rows(entry, doc.model)

        panel = PropertyEditorPanel(
            frame, rows, gff=doc.model, entry=entry, workspace=ws,
        )
        assert panel.editable is True

        by_name = {r.name: r for r in panel.rows}

        # Edit scalar string field
        ok, err = panel.apply_property_value(by_name['Tag'], 'ORC_BOSS')
        assert ok is True and err is None
        assert doc.model.getRoot().getEntry('Tag')[0] == 'ORC_BOSS'
        assert ws.is_dirty(entry.key) is True

        # Edit boolean field (Plot)
        ok, err = panel.apply_property_value(by_name['Plot'], True)
        assert ok is True and err is None
        assert doc.model.getRoot().getEntry('Plot')[0] == 1

        # Reject invalid integer
        ok, err = panel.apply_property_value(by_name['CustomInt'], 'not_a_number')
        assert ok is False and err is not None
        assert doc.model.getRoot().getEntry('CustomInt')[0] == 42

        # Live sync from external command (e.g. GFFViewer)
        cmd = SetFieldValueCommand(doc.model, by_name['Tag'].path, 'TROLL_KING')
        ws.execute_command(entry.key, cmd, source='external_gff_view')
        tag_prop = panel._path_to_prop[by_name['Tag'].path]
        assert tag_prop.GetValue() == 'TROLL_KING'

        # Undo syncs back
        ws.undo(entry.key)
        assert tag_prop.GetValue() == 'ORC_BOSS'

        # Revert syncs back to original
        ws.revert_document(entry.key)
        tag_prop_after = panel._path_to_prop[by_name['Tag'].path]
        assert tag_prop_after.GetValue() == 'GOBLIN_01'
        assert ws.is_dirty(entry.key) is False
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
