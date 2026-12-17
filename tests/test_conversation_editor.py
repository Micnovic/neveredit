"""Tests for editable DLG ConversationEditorPanel."""

import io
from types import SimpleNamespace

import pytest

from neveredit.edit import EditWorkspace, FieldStep, GFFPath, ListItemStep
from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.conversation_model import build_conversation_model
from neveredit.modernui.resource_kinds import kind_for_extension


def _make_sample_dlg_bytes():
    gff = GFFFile()
    gff.type = 'DLG '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    npc0 = GFFStruct(0)
    npc0.add('Text', (-1, [(0, 'Hello adventurer!')]), 'CExoLocString')
    npc0.add('Speaker', 'GUARD', 'CExoString')
    npc0.add('Script', '', 'ResRef')
    npc0.add('Comment', '', 'CExoString')
    rep_link = GFFStruct(0)
    rep_link.add('Index', 0, 'DWORD')
    rep_link.add('IsChild', 0, 'BYTE')
    rep_link.add('Active', 'check_gold', 'ResRef')
    npc0.add('RepliesList', [rep_link], 'List')

    pc0 = GFFStruct(0)
    pc0.add('Text', (-1, [(0, 'Greetings.')]), 'CExoLocString')
    pc0.add('Script', 'give_quest', 'ResRef')
    pc0.add('Comment', '', 'CExoString')
    pc0.add('EntriesList', [], 'List')

    start0 = GFFStruct(0)
    start0.add('Index', 0, 'DWORD')
    start0.add('Active', '', 'ResRef')

    root.add('EntryList', [npc0], 'List')
    root.add('ReplyList', [pc0], 'List')
    root.add('StartingList', [start0], 'List')

    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def _make_dlg_entry(source='module'):
    return SimpleNamespace(
        key=('guard_dlg', 'DLG'),
        name='guard_dlg.dlg',
        resref='guard_dlg',
        ext='DLG',
        source=source,
        kind=kind_for_extension('DLG'),
    )


def test_conversation_model_paths():
    ws = EditWorkspace()
    entry = _make_dlg_entry()
    doc = ws.open_document(entry, _make_sample_dlg_bytes())

    model = build_conversation_model(doc.model, name='guard_dlg')
    assert len(model.roots) == 1
    npc = model.roots[0]
    assert npc.struct_path == GFFPath((FieldStep('EntryList'), ListItemStep(0)))
    assert npc.link_path == GFFPath((FieldStep('StartingList'), ListItemStep(0)))

    assert len(npc.children) == 1
    pc = npc.children[0]
    assert pc.struct_path == GFFPath((FieldStep('ReplyList'), ListItemStep(0)))
    assert pc.active_script == 'check_gold'


def test_conversation_editor_edit_add_delete_undo():
    wx = pytest.importorskip('wx')
    from neveredit.modernui.conversation_editor import ConversationEditorPanel

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None)
    try:
        ws = EditWorkspace()
        entry = _make_dlg_entry()
        doc = ws.open_document(entry, _make_sample_dlg_bytes())
        model = build_conversation_model(doc.model, name='guard_dlg')

        panel = ConversationEditorPanel(
            frame, model, gff=doc.model, entry=entry, workspace=ws,
        )
        assert panel.editable is True

        # Edit NPC node text, speaker, script, condition
        npc = panel.model.roots[0]
        assert panel.apply_node_edits(
            npc,
            text='Halt, stranger!',
            speaker='CAPTAIN',
            script='on_halt',
            active_script='is_night',
            comment='Night greeting',
        ) is True
        assert panel.model.roots[0].text == 'Halt, stranger!'
        assert panel.model.roots[0].speaker == 'CAPTAIN'
        assert panel.model.roots[0].script == 'on_halt'
        assert panel.model.roots[0].active_script == 'is_night'
        assert ws.is_dirty(entry.key) is True

        # Add a new PC reply under NPC #0
        assert panel.add_child_node(panel.model.roots[0], initial_text='Goodbye.') is True
        assert len(panel.model.roots[0].children) == 2
        assert panel.model.roots[0].children[1].text == 'Goodbye.'

        # Undo removes the added reply atomically
        ws.undo(entry.key)
        assert len(panel.model.roots[0].children) == 1

        # Delete the first reply link
        assert panel.delete_node(panel.model.roots[0].children[0]) is True
        assert len(panel.model.roots[0].children) == 0

        # Revert restores original dialogue
        ws.revert_document(entry.key)
        assert panel.model.roots[0].text == 'Hello adventurer!'
        assert len(panel.model.roots[0].children) == 1
        assert ws.is_dirty(entry.key) is False
    finally:
        frame.Destroy()
        if hasattr(app, 'ProcessPendingEvents'):
            app.ProcessPendingEvents()
