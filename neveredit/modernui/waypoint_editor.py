"""Specialized editor for NWN Waypoint (UTW) blueprints."""

import wx

from neveredit.edit import (
    CompoundCommand,
    FieldStep,
    GFFPath,
    SetFieldValueCommand,
    resolve_node,
)
from .entity_widgets import VarTablePanel


class WaypointEditorPanel(wx.Panel):
    """Editor for UTW Tag, LinkedTo, and Map Note settings."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self._key = entry.key if entry is not None else None
        self._editable = bool(workspace is not None and self._key is not None)

        root = gff.getRoot()
        tag = str(root.entries.get('Tag', ('',))[0] or '')
        linked = str(root.entries.get('LinkedTo', ('',))[0] or '')
        has_note = bool(int(root.entries.get('HasMapNote', (0,))[0] or 0))
        note_enabled = bool(int(root.entries.get('MapNoteEnabled', (0,))[0] or 0))
        note_val = root.entries.get('MapNote', (None,))[0]
        note_text = resolver.format_loc_string(note_val) if resolver and note_val is not None else ''
        comment = str(root.entries.get('Comment', ('',))[0] or '')

        self.notebook = wx.Notebook(self, -1)
        gen_panel = wx.Panel(self.notebook)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        self.tag_ctrl = wx.TextCtrl(gen_panel, -1, tag)
        self.linked_ctrl = wx.TextCtrl(gen_panel, -1, linked)
        self.has_note_cb = wx.CheckBox(gen_panel, -1, 'Has Map Note')
        self.has_note_cb.SetValue(has_note)
        self.note_enabled_cb = wx.CheckBox(gen_panel, -1, 'Map Note Enabled')
        self.note_enabled_cb.SetValue(note_enabled)
        self.note_ctrl = wx.TextCtrl(gen_panel, -1, note_text)
        self.comment_ctrl = wx.TextCtrl(gen_panel, -1, comment, style=wx.TE_MULTILINE, size=(-1, 70))

        for label, ctrl in (
            ('Tag:', self.tag_ctrl),
            ('Linked To:', self.linked_ctrl),
            ('', self.has_note_cb),
            ('', self.note_enabled_cb),
            ('Map Note:', self.note_ctrl),
            ('Comment:', self.comment_ctrl),
        ):
            grid.Add(wx.StaticText(gen_panel, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.apply_btn = wx.Button(gen_panel, -1, 'Apply Changes')
        self.apply_btn.Enable(self._editable)
        self.apply_btn.Bind(wx.EVT_BUTTON, self._on_apply)

        gen_sizer = wx.BoxSizer(wx.VERTICAL)
        gen_sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        gen_sizer.Add(self.apply_btn, 0, wx.ALIGN_RIGHT | wx.RIGHT | wx.BOTTOM, 10)
        gen_panel.SetSizer(gen_sizer)

        self.notebook.AddPage(gen_panel, 'General')
        self.notebook.AddPage(
            VarTablePanel(
                self.notebook, gff, entry=entry, workspace=workspace, editable=self._editable,
            ),
            'Variables',
        )

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.notebook, 1, wx.EXPAND)
        self.SetSizer(sizer)

    def _on_apply(self, _event=None):
        if not self._editable:
            return
        root = self.gff.getRoot()
        cmds = []
        for field, val in (
            ('Tag', self.tag_ctrl.GetValue().strip()),
            ('LinkedTo', self.linked_ctrl.GetValue().strip()),
            ('HasMapNote', 1 if self.has_note_cb.GetValue() else 0),
            ('MapNoteEnabled', 1 if self.note_enabled_cb.GetValue() else 0),
            ('Comment', self.comment_ctrl.GetValue()),
        ):
            if field in root.entries:
                path = GFFPath((FieldStep(field),))
                cmds.append(SetFieldValueCommand(self.gff, path, val))
        if cmds:
            cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Edit Waypoint')
            self.workspace.execute_command(self._key, cmd, source=self)
