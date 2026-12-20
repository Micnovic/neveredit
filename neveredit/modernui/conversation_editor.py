"""Editable DLG conversation tree + node editor backed by EditWorkspace."""

import wx
import wx.dataview
from wx.lib.wordwrap import wordwrap

from neveredit.edit import (
    AddFieldCommand,
    Command,
    DeleteListItemCommand,
    FieldStep,
    GFFPath,
    MoveListItemCommand,
    SetFieldValueCommand,
    normalize_loc_string,
    resolve_node,
)
from neveredit.file.GFFFile import GFFStruct

from .conversation_model import (
    build_conversation_model,
    build_script_params_list,
    collect_dialog_animation_choices,
    collect_journal_quests,
    export_conversation_texts,
    import_conversation_texts,
)
from .dialog_simulator import DialogSimulator
from .media_viewers import play_resource_audio
from .script_wizard import ScriptWizardDialog


class _AddDialogNodeCommand(Command):
    """Atomically append a new NPC/PC node and link it into the DLG tree."""

    structural = True

    def __init__(self, gff, parent_struct_path, child_role, initial_text=''):
        self._gff = gff
        self._parent_struct_path = parent_struct_path
        self._child_role = child_role  # 'NPC' or 'PC'
        self._target_list_name = 'EntryList' if child_role == 'NPC' else 'ReplyList'
        if parent_struct_path is None:
            self._link_list_path = GFFPath((FieldStep('StartingList'),))
        else:
            link_field = 'RepliesList' if child_role == 'PC' else 'EntriesList'
            self._link_list_path = parent_struct_path.child_field(link_field)
        self._initial_text = str(initial_text)
        self._created_target_list = False
        self._created_link_list = False
        self._new_index = None
        self._new_link_index = None
        self.affected_path = self._link_list_path
        self.label = 'Add {} dialogue node'.format(child_role)

    def _ensure_list(self, list_path):
        parent_node = resolve_node(self._gff, list_path.parent)
        field_name = list_path.steps[-1].label
        if field_name not in parent_node.value.entries:
            parent_node.value.add(field_name, [], 'List')
            return parent_node.value.entries[field_name][0], True
        return parent_node.value.entries[field_name][0], False

    def execute(self):
        target_list_path = GFFPath((FieldStep(self._target_list_name),))
        target_list, self._created_target_list = self._ensure_list(target_list_path)
        link_list, self._created_link_list = self._ensure_list(self._link_list_path)

        self._new_index = len(target_list)
        node_struct = GFFStruct(self._new_index)
        node_struct.add('Text', (-1, [(0, self._initial_text)]), 'CExoLocString')
        node_struct.add('Script', '', 'ResRef')
        node_struct.add('Comment', '', 'CExoString')
        if self._child_role == 'NPC':
            node_struct.add('Speaker', '', 'CExoString')
            node_struct.add('RepliesList', [], 'List')
        else:
            node_struct.add('EntriesList', [], 'List')
        target_list.append(node_struct)

        self._new_link_index = len(link_list)
        link_struct = GFFStruct(self._new_link_index)
        link_struct.add('Index', self._new_index, 'DWORD')
        link_struct.add('Active', '', 'ResRef')
        if self._parent_struct_path is not None:
            link_struct.add('IsChild', 0, 'BYTE')
        link_list.append(link_struct)

    def undo(self):
        link_node = resolve_node(self._gff, self._link_list_path)
        link_node.value.pop(self._new_link_index)
        if self._created_link_list:
            parent_node = resolve_node(self._gff, self._link_list_path.parent)
            del parent_node.value.entries[self._link_list_path.steps[-1].label]

        target_list_path = GFFPath((FieldStep(self._target_list_name),))
        target_node = resolve_node(self._gff, target_list_path)
        target_node.value.pop(self._new_index)
        if self._created_target_list:
            root = self._gff.getRoot()
            del root.entries[self._target_list_name]


class _PasteLinkNodeCommand(Command):
    """Atomically append a link (IsChild=1) pointing to an existing NPC/PC node."""

    structural = True

    def __init__(self, gff, parent_struct_path, target_role, target_index):
        self._gff = gff
        self._parent_struct_path = parent_struct_path
        self._target_index = int(target_index)
        if parent_struct_path is None:
            self._link_list_path = GFFPath((FieldStep('StartingList'),))
        else:
            link_field = 'RepliesList' if target_role == 'PC' else 'EntriesList'
            self._link_list_path = parent_struct_path.child_field(link_field)
        self._created_link_list = False
        self._new_link_index = None
        self.affected_path = self._link_list_path
        self.label = 'Paste link to {} #{}'.format(target_role, target_index)

    def execute(self):
        parent_node = resolve_node(self._gff, self._link_list_path.parent)
        field_name = self._link_list_path.steps[-1].label
        if field_name not in parent_node.value.entries:
            parent_node.value.add(field_name, [], 'List')
            self._created_link_list = True
        link_list = parent_node.value.entries[field_name][0]
        self._new_link_index = len(link_list)
        link_struct = GFFStruct(self._new_link_index)
        link_struct.add('Index', self._target_index, 'DWORD')
        link_struct.add('Active', '', 'ResRef')
        if self._parent_struct_path is not None:
            link_struct.add('IsChild', 1, 'BYTE')
            link_struct.add('LinkComment', '', 'CExoString')
        link_list.append(link_struct)

    def undo(self):
        link_node = resolve_node(self._gff, self._link_list_path)
        link_node.value.pop(self._new_link_index)
        if self._created_link_list:
            parent_node = resolve_node(self._gff, self._link_list_path.parent)
            del parent_node.value.entries[self._link_list_path.steps[-1].label]


NWN_DIALOG_TOKENS = (
    '<FirstName>', '<LastName>', '<FullName>', '<Boy/Girl>',
    '<Brother/Sister>', '<Lad/Lass>', '<Lord/Lady>', '<Sir/Madam>',
    '<Race>', '<Class>', '<Alignment>', '<CUSTOM0>',
)


class _DialogPropsDialog(wx.Dialog):
    """Edit root-level DLG properties (EndConversation, EndConverAbort, PreventZoomIn)."""

    def __init__(self, parent, gff, entry, workspace):
        super().__init__(parent, -1, 'Conversation Properties', size=(400, 250))
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        root = gff.getRoot()

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)
        self.end_ctrl = wx.TextCtrl(self, -1, str(root.entries.get('EndConversation', ('',))[0] or ''))
        self.abort_ctrl = wx.TextCtrl(self, -1, str(root.entries.get('EndConverAbort', ('',))[0] or ''))
        self.delay_e = wx.SpinCtrl(self, -1, min=0, max=60000, initial=max(0, int(root.entries.get('DelayEntry', (0,))[0] or 0)))
        self.delay_r = wx.SpinCtrl(self, -1, min=0, max=60000, initial=max(0, int(root.entries.get('DelayReply', (0,))[0] or 0)))
        self.no_zoom_cb = wx.CheckBox(self, -1, 'Prevent Zoom In')
        self.no_zoom_cb.SetValue(bool(int(root.entries.get('PreventZoomIn', (0,))[0] or 0)))

        for lbl, ctrl in (
            ('End Conversation Script:', self.end_ctrl),
            ('Aborted Script:', self.abort_ctrl),
            ('Delay Entry (ms):', self.delay_e),
            ('Delay Reply (ms):', self.delay_r),
        ):
            grid.Add(wx.StaticText(self, -1, lbl), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        sizer.Add(self.no_zoom_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def apply_changes(self):
        from .entity_widgets import execute_gff_updates
        updates = [
            ('EndConversation', 'ResRef', self.end_ctrl.GetValue().strip()),
            ('EndConverAbort', 'ResRef', self.abort_ctrl.GetValue().strip()),
            ('DelayEntry', 'DWORD', int(self.delay_e.GetValue())),
            ('DelayReply', 'DWORD', int(self.delay_r.GetValue())),
            ('PreventZoomIn', 'BYTE', 1 if self.no_zoom_cb.GetValue() else 0),
        ]
        return execute_gff_updates(
            self.gff, updates, entry=self.entry, workspace=self.workspace,
            source=self, label='Edit Conversation Properties',
        )

    def _on_ok(self, _event):
        self.apply_changes()
        self.EndModal(wx.ID_OK)


class DialogSimulatorDialog(wx.Dialog):
    """Interactive in-editor conversation tester powered by :class:`DialogSimulator`."""

    def __init__(self, parent, gff, resolver=None, resources=None):
        super().__init__(parent, title='Test Conversation', size=(560, 440),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.gff = gff
        self.resolver = resolver
        self.resources = resources
        self._state = None
        self._sim = None

        self.cond_cb = wx.CheckBox(self, -1, 'Assume condition scripts return TRUE')
        self.cond_cb.SetValue(True)
        self.restart_btn = wx.Button(self, -1, 'Restart', style=wx.BU_EXACTFIT)
        self.play_btn = wx.Button(self, -1, 'Play Sound', style=wx.BU_EXACTFIT)
        self.restart_btn.Bind(wx.EVT_BUTTON, lambda _e: self.restart())
        self.play_btn.Bind(wx.EVT_BUTTON, self._on_play)

        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(self.cond_cb, 1, wx.ALIGN_CENTER_VERTICAL)
        top.Add(self.play_btn, 0, wx.RIGHT, 6)
        top.Add(self.restart_btn, 0)

        self.transcript = wx.TextCtrl(
            self, -1, '', style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
        )
        self.choices_list = wx.ListBox(self, -1)
        self.choices_list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._on_choose())
        self.choose_btn = wx.Button(self, -1, 'Speak Selected Reply')
        self.choose_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_choose())

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, -1, 'Transcript:'), 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.transcript, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, -1, 'PC Replies:'), 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.choices_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        btn_row.Add(self.choose_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(self.CreateButtonSizer(wx.CLOSE), 0)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self.restart()

    def restart(self):
        pass_cond = bool(self.cond_cb.GetValue())
        self._sim = DialogSimulator(
            self.gff, resolver=self.resolver,
            condition_eval=lambda _script: pass_cond,
        )
        self.transcript.SetValue('')
        self._show_state(self._sim.start())

    def _show_state(self, state):
        self._state = state
        self.choices_list.Clear()
        if state.ended:
            self.transcript.AppendText('\n[Conversation ended]\n')
            self.choose_btn.Enable(False)
            self.play_btn.Enable(False)
            return
        speaker = state.speaker or 'NPC'
        line = '{}: {}\n'.format(speaker, state.text)
        if state.action_script:
            line += '  [Action: {}]\n'.format(state.action_script)
        self.transcript.AppendText(line)
        for idx, ch in enumerate(state.choices, 1):
            label = '{}. {}'.format(idx, ch.text or '[Continue]')
            if ch.condition_script:
                label += '  [if {}]'.format(ch.condition_script)
            self.choices_list.Append(label)
        if state.choices:
            self.choices_list.SetSelection(0)
            self.choose_btn.Enable(True)
        else:
            self.transcript.AppendText('[End of branch]\n')
            self.choose_btn.Enable(False)
        self.play_btn.Enable(bool(state.sound and self.resources is not None))

    def _on_choose(self):
        if self._state is None or self._state.ended:
            return
        sel = self.choices_list.GetSelection()
        if not (0 <= sel < len(self._state.choices)):
            return
        choice = self._state.choices[sel]
        self.transcript.AppendText('PC: {}\n'.format(choice.text or '[Continue]'))
        if choice.action_script:
            self.transcript.AppendText('  [Action: {}]\n'.format(choice.action_script))
        self._show_state(self._sim.choose_reply(choice.reply_index))

    def _on_play(self, _event):
        if self._state and self._state.sound:
            play_resource_audio(self.resources, self._state.sound)


class ConversationEditorPanel(wx.Panel):
    """DLG conversation tree with node editing, add/delete, and EditWorkspace sync."""

    MIN_DETAIL_HEIGHT = 72
    MAX_DETAIL_HEIGHT = 260

    def __init__(self, parent, model, gff=None, resolver=None, entry=None, workspace=None,
                 resources=None, on_open_resource=None):
        super().__init__(parent)
        self.model = model
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self._on_open_resource = on_open_resource
        self.editable = bool(
            workspace is not None
            and entry is not None
            and gff is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._selected_node = None
        self._copied_node = None  # (role, index)

        self.tree = wx.dataview.TreeListCtrl(self, -1)
        self.tree.AppendColumn('Node', width=170)
        self.tree.AppendColumn('Text', width=420)
        self.tree.AppendColumn('Speaker', width=140)
        self.tree.AppendColumn('Script', width=140)
        self.tree.AppendColumn('Comment', width=180)
        self._dragged_node = None
        if self.editable and hasattr(wx.dataview, 'EVT_DATAVIEW_ITEM_BEGIN_DRAG'):
            try:
                self.tree.EnableDragSource(wx.DataFormat(wx.DF_UNICODETEXT))
                self.tree.EnableDropTarget(wx.DataFormat(wx.DF_UNICODETEXT))
                self.tree.Bind(wx.dataview.EVT_DATAVIEW_ITEM_BEGIN_DRAG, self._on_tree_begin_drag)
                self.tree.Bind(wx.dataview.EVT_DATAVIEW_ITEM_DROP, self._on_tree_drop)
            except Exception:
                pass
        self._populate_tree(model)

        outer = wx.BoxSizer(wx.VERTICAL)
        bar = wx.WrapSizer(wx.HORIZONTAL)
        if self.editable:
            self.add_btn = wx.Button(self, -1, 'Add Node', style=wx.BU_EXACTFIT)
            self.copy_btn = wx.Button(self, -1, 'Copy Node', style=wx.BU_EXACTFIT)
            self.paste_link_btn = wx.Button(self, -1, 'Paste as Link', style=wx.BU_EXACTFIT)
            self.move_up_btn = wx.Button(self, -1, 'Move Up', style=wx.BU_EXACTFIT)
            self.move_down_btn = wx.Button(self, -1, 'Move Down', style=wx.BU_EXACTFIT)
            self.del_btn = wx.Button(self, -1, 'Delete Link', style=wx.BU_EXACTFIT)
            self.undo_btn = wx.Button(self, -1, 'Undo', style=wx.BU_EXACTFIT)
            self.redo_btn = wx.Button(self, -1, 'Redo', style=wx.BU_EXACTFIT)
            self.dlg_props_btn = wx.Button(self, -1, 'Dialog Props...', style=wx.BU_EXACTFIT)
            self.token_choice = wx.Choice(self, -1, choices=['Insert Token...'] + list(NWN_DIALOG_TOKENS))
            self.token_choice.SetSelection(0)
            self.add_btn.Bind(wx.EVT_BUTTON, self._on_add_node)
            self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy_node)
            self.paste_link_btn.Bind(wx.EVT_BUTTON, self._on_paste_link)
            self.move_up_btn.Bind(wx.EVT_BUTTON, lambda _e: self.move_node(self._selected_node, -1))
            self.move_down_btn.Bind(wx.EVT_BUTTON, lambda _e: self.move_node(self._selected_node, 1))
            self.del_btn.Bind(wx.EVT_BUTTON, self._on_delete_node)
            self.undo_btn.Bind(wx.EVT_BUTTON, self._on_undo)
            self.redo_btn.Bind(wx.EVT_BUTTON, self._on_redo)
            self.dlg_props_btn.Bind(wx.EVT_BUTTON, self._on_dialog_props)
            self.token_choice.Bind(wx.EVT_CHOICE, self._on_insert_token)
            for btn in (
                self.add_btn, self.copy_btn, self.paste_link_btn,
                self.move_up_btn, self.move_down_btn, self.del_btn,
                self.undo_btn, self.redo_btn,
                self.dlg_props_btn, self.token_choice,
            ):
                bar.Add(btn, 0, wx.RIGHT | wx.BOTTOM, 4)

        self.expand_all_btn = wx.Button(self, -1, 'Expand All', style=wx.BU_EXACTFIT)
        self.expand_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self.expand_all())
        self.collapse_all_btn = wx.Button(self, -1, 'Collapse All', style=wx.BU_EXACTFIT)
        self.collapse_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self.collapse_all())
        self.goto_orig_btn = wx.Button(self, -1, 'Go to Original', style=wx.BU_EXACTFIT)
        self.goto_orig_btn.Bind(wx.EVT_BUTTON, lambda _e: self.goto_original(self._selected_node))
        self.test_dlg_btn = wx.Button(self, -1, 'Test Dialog...', style=wx.BU_EXACTFIT)
        self.test_dlg_btn.Enable(self.gff is not None)
        self.test_dlg_btn.Bind(wx.EVT_BUTTON, self._on_test_dialog)
        self.export_txt_btn = wx.Button(self, -1, 'Export Text...', style=wx.BU_EXACTFIT)
        self.export_txt_btn.Enable(self.gff is not None)
        self.export_txt_btn.Bind(wx.EVT_BUTTON, self._on_export_text)
        self.import_txt_btn = wx.Button(self, -1, 'Import Text...', style=wx.BU_EXACTFIT)
        self.import_txt_btn.Enable(self.editable)
        self.import_txt_btn.Bind(wx.EVT_BUTTON, self._on_import_text)
        self.speaker_3d_btn = wx.ToggleButton(self, -1, 'Speaker 3D', style=wx.BU_EXACTFIT)
        self.speaker_3d_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_speaker_3d)
        self._speaker_preview = None
        self.search_ctrl = wx.SearchCtrl(self, -1, size=(160, -1), style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.SetDescriptiveText('Find in dialog...')
        self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, lambda _e: self.find_next_node(self.search_ctrl.GetValue()))
        self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self.find_next_node(self.search_ctrl.GetValue()))
        bar.Add(self.expand_all_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.collapse_all_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.goto_orig_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.test_dlg_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.export_txt_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.import_txt_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.speaker_3d_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        bar.Add(self.search_ctrl, 0, wx.RIGHT | wx.BOTTOM, 4)
        outer.Add(bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 4)

        outer.Add(self.tree, 1, wx.EXPAND)

        if self.editable:
            self.editor_panel = self._build_editor_panel()
            self.editor_panel.Hide()
            self._detail_sizer_item = outer.Add(
                self.editor_panel, 0, wx.EXPAND | wx.ALL, 6,
            )
            self.detail = None
        else:
            self.detail = wx.TextCtrl(
                self, -1,
                style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
            )
            self.detail.SetMinSize((-1, self.MIN_DETAIL_HEIGHT))
            self.detail.SetBackgroundColour(self.GetBackgroundColour())
            self.detail.Hide()
            self._detail_sizer_item = outer.Add(
                self.detail, 0, wx.EXPAND | wx.TOP, 4,
            )
            self.editor_panel = None

        self.SetSizer(outer)

        self.tree.Bind(wx.dataview.EVT_TREELIST_SELECTION_CHANGED, self.on_select)
        self.tree.Bind(wx.dataview.EVT_TREELIST_ITEM_ACTIVATED, self.on_select)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _build_editor_panel(self):
        panel = wx.Panel(self)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(panel, -1, 'Text:'), 0, wx.ALIGN_TOP)
        self.text_ctrl = wx.TextCtrl(panel, -1, '', style=wx.TE_MULTILINE, size=(-1, 70))
        grid.Add(self.text_ctrl, 1, wx.EXPAND)

        self.speaker_label = wx.StaticText(panel, -1, 'Speaker:')
        self.speaker_ctrl = wx.TextCtrl(panel, -1, '')
        grid.Add(self.speaker_label, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.speaker_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Action Script:'), 0, wx.ALIGN_CENTER_VERTICAL)
        act_row = wx.BoxSizer(wx.HORIZONTAL)
        self.script_ctrl = wx.TextCtrl(panel, -1, '')
        act_btn = wx.Button(panel, -1, 'Edit/New', style=wx.BU_EXACTFIT)
        act_btn.Bind(wx.EVT_BUTTON, lambda _e: self._open_or_create_script(self.script_ctrl.GetValue(), False))
        self.act_wizard_btn = wx.Button(panel, -1, 'Wizard...', style=wx.BU_EXACTFIT)
        self.act_wizard_btn.Bind(wx.EVT_BUTTON, lambda _e: self._run_script_wizard(self.script_ctrl))
        act_row.Add(self.script_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        act_row.Add(act_btn, 0, wx.RIGHT, 4)
        act_row.Add(self.act_wizard_btn, 0, wx.RIGHT, 4)
        self.act_params_btn = wx.Button(panel, -1, 'Params (0)...', style=wx.BU_EXACTFIT)
        self.act_params_btn.Bind(wx.EVT_BUTTON, lambda _e: self._edit_script_params('action'))
        act_row.Add(self.act_params_btn, 0)
        grid.Add(act_row, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Condition Script:'), 0, wx.ALIGN_CENTER_VERTICAL)
        cond_row = wx.BoxSizer(wx.HORIZONTAL)
        self.active_ctrl = wx.TextCtrl(panel, -1, '')
        cond_btn = wx.Button(panel, -1, 'Edit/New', style=wx.BU_EXACTFIT)
        cond_btn.Bind(wx.EVT_BUTTON, lambda _e: self._open_or_create_script(self.active_ctrl.GetValue(), True))
        self.cond_wizard_btn = wx.Button(panel, -1, 'Wizard...', style=wx.BU_EXACTFIT)
        self.cond_wizard_btn.Bind(wx.EVT_BUTTON, lambda _e: self._run_script_wizard(self.active_ctrl))
        cond_row.Add(self.active_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        cond_row.Add(cond_btn, 0, wx.RIGHT, 4)
        cond_row.Add(self.cond_wizard_btn, 0, wx.RIGHT, 4)
        self.cond_params_btn = wx.Button(panel, -1, 'Params (0)...', style=wx.BU_EXACTFIT)
        self.cond_params_btn.Bind(wx.EVT_BUTTON, lambda _e: self._edit_script_params('condition'))
        cond_row.Add(self.cond_params_btn, 0)
        grid.Add(cond_row, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Sound / Anim:'), 0, wx.ALIGN_CENTER_VERTICAL)
        media_row = wx.BoxSizer(wx.HORIZONTAL)
        self.sound_ctrl = wx.TextCtrl(panel, -1, '')
        self.sound_ctrl.SetHint('Sound ResRef')
        self.play_sound_btn = wx.Button(panel, -1, 'Play', style=wx.BU_EXACTFIT)
        self.play_sound_btn.Bind(wx.EVT_BUTTON, self._on_play_sound)
        self._anim_choices = collect_dialog_animation_choices(self.resources)
        anim_labels = ['{}: {}'.format(aid, lbl) for aid, lbl in self._anim_choices]
        self.anim_ctrl = wx.ComboBox(panel, -1, value='0: Default', choices=anim_labels)
        self.delay_ctrl = wx.TextCtrl(panel, -1, '', size=(75, -1))
        self.delay_ctrl.SetHint('Delay ms')
        media_row.Add(self.sound_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        media_row.Add(self.play_sound_btn, 0, wx.RIGHT, 6)
        media_row.Add(wx.StaticText(panel, -1, 'Anim:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        media_row.Add(self.anim_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        media_row.Add(wx.StaticText(panel, -1, 'Delay:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        media_row.Add(self.delay_ctrl, 0)
        grid.Add(media_row, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Quest / Entry:'), 0, wx.ALIGN_CENTER_VERTICAL)
        quest_row = wx.BoxSizer(wx.HORIZONTAL)
        j_quests = collect_journal_quests(self.resources)
        self.quest_ctrl = wx.ComboBox(panel, -1, value='', choices=sorted(j_quests.keys()))
        self.quest_ctrl.SetHint('Journal Tag')
        self.quest_entry_ctrl = wx.SpinCtrl(panel, -1, min=0, max=999999, initial=0)
        quest_row.Add(self.quest_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        quest_row.Add(wx.StaticText(panel, -1, 'ID:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        quest_row.Add(self.quest_entry_ctrl, 0)
        grid.Add(quest_row, 1, wx.EXPAND)

        grid.Add(wx.StaticText(panel, -1, 'Comment:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.comment_ctrl = wx.TextCtrl(panel, -1, '')
        grid.Add(self.comment_ctrl, 1, wx.EXPAND)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.error_label = wx.StaticText(panel, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))
        apply_btn = wx.Button(panel, -1, 'Apply')
        apply_btn.Bind(wx.EVT_BUTTON, self._on_apply)
        btn_row.Add(self.error_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        btn_row.Add(apply_btn, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.BOTTOM, 6)
        sizer.Add(btn_row, 0, wx.EXPAND)
        panel.SetSizer(sizer)
        return panel

    def _populate_tree(self, model):
        self.tree.DeleteAllItems()
        root = self.tree.AppendItem(
            self.tree.GetRootItem(), model.name or 'Conversation',
        )
        self.tree.SetItemData(root, None)
        self.tree.SetItemText(root, 1, model.summary)
        for node in model.roots:
            self._add_node(root, node)
        self.tree.Expand(root)

    @staticmethod
    def aurora_node_colour(node):
        """Return Aurora-style RGB colour tuple for a conversation node."""
        if getattr(node, 'is_link', False):
            return (120, 120, 130)
        if getattr(node, 'role', '') == 'PC':
            return (35, 95, 190)
        return (190, 45, 45)

    def _iter_all_tree_items(self):
        item = self.tree.GetFirstItem()
        while item is not None and item.IsOk():
            yield item
            item = self.tree.GetNextItem(item)

    def expand_all(self):
        for item in self._iter_all_tree_items():
            self.tree.Expand(item)

    def collapse_all(self):
        root = self.tree.GetFirstItem()
        for item in self._iter_all_tree_items():
            if item != root:
                self.tree.Collapse(item)

    def _add_node(self, parent, node):
        prefix = '↳ ' if getattr(node, 'is_link', False) else ('🔵 ' if getattr(node, 'role', '') == 'PC' else '🔴 ')
        item = self.tree.AppendItem(parent, prefix + str(node.label))
        self.tree.SetItemData(item, node)
        self.tree.SetItemText(item, 1, node.text)
        self.tree.SetItemText(item, 2, node.speaker)
        self.tree.SetItemText(item, 3, node.script)
        self.tree.SetItemText(item, 4, node.comment)
        for child in node.children:
            self._add_node(item, child)
        self.tree.Expand(item)

    def on_select(self, event):
        item = event.GetItem() if event is not None else self.tree.GetSelection()
        node = None
        if item is not None and item.IsOk():
            node = self.tree.GetItemData(item)
        self._selected_node = node if hasattr(node, 'text') else None

        if self._selected_node is None:
            self._hide_detail()
            if event is not None:
                event.Skip()
            return

        if self.editable:
            self._load_node_into_editor(self._selected_node)
        else:
            self._load_node_into_readonly(self._selected_node)
        if event is not None:
            event.Skip()

    def _load_node_into_editor(self, node):
        is_real = node.struct_path is not None and node.role in ('NPC', 'PC')
        is_npc = is_real and node.role == 'NPC'

        self.text_ctrl.Enable(is_real)
        self.text_ctrl.SetValue(node.text if is_real else '')
        self.speaker_label.Show(is_npc)
        self.speaker_ctrl.Show(is_npc)
        self.speaker_ctrl.SetValue(node.speaker if is_npc else '')
        self.script_ctrl.Enable(is_real)
        self.script_ctrl.SetValue(node.script if is_real else '')
        self.act_params_btn.Enable(is_real)
        self.act_params_btn.SetLabel('Params ({})...'.format(len(node.action_params)))
        self.active_ctrl.Enable(node.link_path is not None)
        self.active_ctrl.SetValue(node.active_script or '')
        self.cond_params_btn.Enable(node.link_path is not None)
        self.cond_params_btn.SetLabel('Params ({})...'.format(len(node.condition_params)))
        self.sound_ctrl.Enable(is_real)
        self.sound_ctrl.SetValue(node.sound if is_real else '')
        self.anim_ctrl.Enable(is_real)
        if is_real:
            aid = int(node.animation or 0)
            matched = next(('{}: {}'.format(i, l) for i, l in self._anim_choices if i == aid), str(aid))
            self.anim_ctrl.SetValue(matched)
        else:
            self.anim_ctrl.SetValue('0: Default')
        self.delay_ctrl.Enable(is_real)
        dval = int(node.delay) if (is_real and node.delay is not None) else 0xFFFFFFFF
        self.delay_ctrl.SetValue('' if dval == 0xFFFFFFFF else str(dval))
        self.quest_ctrl.Enable(is_real)
        self.quest_ctrl.SetValue(node.quest if is_real else '')
        self.quest_entry_ctrl.Enable(is_real)
        self.quest_entry_ctrl.SetValue(max(0, int(node.quest_entry or 0)) if is_real else 0)
        self.comment_ctrl.SetValue(node.comment or '')
        self.error_label.SetLabel('')

        if not self.editor_panel.IsShown():
            self.editor_panel.Show()
            self._detail_sizer_item.Show(True)
        self.editor_panel.Layout()
        self.Layout()

    def _load_node_into_readonly(self, node):
        lines = [node.label, '', node.text or '(no text)']
        metadata = []
        if node.speaker:
            metadata.append('Speaker: {}'.format(node.speaker))
        if node.script:
            metadata.append('Script: {}'.format(node.script))
        if node.comment:
            metadata.append('Comment: {}'.format(node.comment))
        if metadata:
            lines.append('')
            lines.extend(metadata)
        text = '\n'.join(lines)

        self.detail.SetValue(text)
        self.detail.SetInsertionPoint(0)
        self._set_detail_height(text)
        if not self.detail.IsShown():
            self.detail.Show()
            self._detail_sizer_item.Show(True)
        self.Layout()

    def _set_detail_height(self, text):
        width = self.detail.GetClientSize().GetWidth()
        if width <= 0:
            width = max(self.GetClientSize().GetWidth() - 20, 300)
        dc = wx.ClientDC(self.detail)
        dc.SetFont(self.detail.GetFont())
        wrapped = wordwrap(text, max(width - 12, 120), dc)
        height = dc.GetMultiLineTextExtent(wrapped).GetHeight() + 20
        height = min(max(height, self.MIN_DETAIL_HEIGHT), self.MAX_DETAIL_HEIGHT)
        self.detail.SetMinSize((-1, height))

    def _hide_detail(self):
        pane = self.editor_panel if self.editable else self.detail
        if pane is not None and pane.IsShown():
            pane.Hide()
            self._detail_sizer_item.Show(False)
            self.Layout()

    def _set_or_add_field(self, struct_path, field_name, type_name, new_value):
        struct_node = resolve_node(self.gff, struct_path)
        if field_name in struct_node.value.entries:
            field_path = struct_path.child_field(field_name)
            cur = resolve_node(self.gff, field_path).value
            if cur == new_value:
                return
            cmd = SetFieldValueCommand(self.gff, field_path, new_value)
        else:
            cmd = AddFieldCommand(self.gff, struct_path, field_name, type_name, new_value)
        self.workspace.execute_command(self.entry.key, cmd, source=self)

    def _edit_script_params(self, kind):
        node = self._current_node
        if not self.editable or node is None:
            return
        if kind == 'action':
            if node.struct_path is None or node.role not in ('NPC', 'PC'):
                return
            title = 'Action Script Parameters (ActionParams)'
            initial = list(node.action_params)
        else:
            if node.link_path is None:
                return
            title = 'Condition Script Parameters (ConditionParams)'
            initial = list(node.condition_params)

        dlg = wx.Dialog(self, -1, title, size=(420, 320), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        rows = list(initial)
        lst = wx.ListCtrl(dlg, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        lst.InsertColumn(0, 'Key', width=150)
        lst.InsertColumn(1, 'Value', width=220)

        def _refresh():
            lst.DeleteAllItems()
            for k, v in rows:
                idx = lst.InsertItem(lst.GetItemCount(), str(k))
                lst.SetItem(idx, 1, str(v))

        def _prompt_pair(k='', v=''):
            pdlg = wx.Dialog(dlg, -1, 'Script Parameter', size=(320, 150))
            kctrl = wx.TextCtrl(pdlg, -1, k)
            vctrl = wx.TextCtrl(pdlg, -1, v)
            g = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
            g.AddGrowableCol(1, 1)
            g.Add(wx.StaticText(pdlg, -1, 'Key:'), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(kctrl, 1, wx.EXPAND)
            g.Add(wx.StaticText(pdlg, -1, 'Value:'), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(vctrl, 1, wx.EXPAND)
            s = wx.BoxSizer(wx.VERTICAL)
            s.Add(g, 1, wx.EXPAND | wx.ALL, 10)
            s.Add(pdlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
            pdlg.SetSizer(s)
            res = None
            if pdlg.ShowModal() == wx.ID_OK:
                nk = kctrl.GetValue().strip()
                if nk:
                    res = (nk, vctrl.GetValue())
            pdlg.Destroy()
            return res

        def _on_add(_e):
            pair = _prompt_pair()
            if pair is not None:
                rows.append(pair)
                _refresh()

        def _on_edit(_e):
            sel = lst.GetFirstSelected()
            if 0 <= sel < len(rows):
                pair = _prompt_pair(rows[sel][0], rows[sel][1])
                if pair is not None:
                    rows[sel] = pair
                    _refresh()

        def _on_del(_e):
            sel = lst.GetFirstSelected()
            if 0 <= sel < len(rows):
                rows.pop(sel)
                _refresh()

        _refresh()
        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        for lbl, fn in (('Add', _on_add), ('Edit', _on_edit), ('Remove', _on_del)):
            b = wx.Button(dlg, -1, lbl, style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, fn)
            btn_row.Add(b, 0, wx.RIGHT, 6)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(lst, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dlg.SetSizer(sizer)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                if kind == 'action':
                    self.apply_node_edits(node, action_params=rows)
                else:
                    self.apply_node_edits(node, condition_params=rows)
                self.reload_tree()
        finally:
            dlg.Destroy()

    def _parse_anim_id(self):
        raw = self.anim_ctrl.GetValue().strip()
        if ':' in raw:
            raw = raw.split(':', 1)[0].strip()
        try:
            return max(0, int(raw))
        except ValueError:
            return 0

    def _parse_delay_val(self):
        raw = self.delay_ctrl.GetValue().strip()
        if not raw:
            return 0xFFFFFFFF
        try:
            return max(0, int(raw))
        except ValueError:
            return 0xFFFFFFFF

    def apply_node_edits(self, node, text=None, speaker=None, script=None,
                         active_script=None, comment=None, sound=None,
                         animation=None, quest=None, quest_entry=None,
                         delay=None, action_params=None, condition_params=None):
        """Apply edited fields to *node* via EditWorkspace commands."""
        if not self.editable or node is None:
            return False
        is_real = node.struct_path is not None and node.role in ('NPC', 'PC')
        if is_real:
            if text is not None:
                struct_node = resolve_node(self.gff, node.struct_path)
                if 'Text' in struct_node.value.entries:
                    strref, pairs = normalize_loc_string(struct_node.value.entries['Text'][0])
                    mapping = dict(pairs)
                    mapping[0] = str(text)
                    new_loc = normalize_loc_string((strref, sorted(mapping.items())))
                else:
                    new_loc = (-1, [(0, str(text))])
                self._set_or_add_field(node.struct_path, 'Text', 'CExoLocString', new_loc)
            if speaker is not None and node.role == 'NPC':
                self._set_or_add_field(node.struct_path, 'Speaker', 'CExoString', str(speaker))
            if script is not None:
                self._set_or_add_field(node.struct_path, 'Script', 'ResRef', str(script))
            if sound is not None:
                self._set_or_add_field(node.struct_path, 'Sound', 'ResRef', str(sound))
            if animation is not None:
                self._set_or_add_field(node.struct_path, 'Animation', 'DWORD', int(animation))
            if quest is not None:
                self._set_or_add_field(node.struct_path, 'Quest', 'CExoString', str(quest))
            if quest_entry is not None:
                self._set_or_add_field(node.struct_path, 'QuestEntry', 'DWORD', int(quest_entry))
            if delay is not None:
                self._set_or_add_field(node.struct_path, 'Delay', 'DWORD', int(delay) & 0xFFFFFFFF)
            if comment is not None:
                self._set_or_add_field(node.struct_path, 'Comment', 'CExoString', str(comment))
            if action_params is not None:
                self._set_or_add_field(
                    node.struct_path, 'ActionParams', 'List',
                    build_script_params_list(action_params),
                )
        if node.link_path is not None:
            if active_script is not None:
                self._set_or_add_field(node.link_path, 'Active', 'ResRef', str(active_script))
            if condition_params is not None:
                self._set_or_add_field(
                    node.link_path, 'ConditionParams', 'List',
                    build_script_params_list(condition_params),
                )
            if not is_real and comment is not None:
                self._set_or_add_field(node.link_path, 'LinkComment', 'CExoString', str(comment))
        return True

    def copy_node(self, node):
        if node is None or node.struct_path is None or node.role not in ('NPC', 'PC'):
            return False
        self._copied_node = (node.role, int(node.index))
        return True

    def paste_as_link(self, parent_node=None):
        if not self.editable or self._copied_node is None:
            return False
        target_role, target_index = self._copied_node
        if parent_node is None:
            if target_role != 'NPC':
                return False
            parent_path = None
        elif parent_node.struct_path is not None and parent_node.role in ('NPC', 'PC'):
            expected_child = 'PC' if parent_node.role == 'NPC' else 'NPC'
            if target_role != expected_child:
                return False
            parent_path = parent_node.struct_path
        else:
            return False
        cmd = _PasteLinkNodeCommand(self.gff, parent_path, target_role, target_index)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def move_node(self, node, delta):
        if not self.editable or node is None or node.link_path is None:
            return False
        old_idx = int(node.link_item_index)
        new_idx = old_idx + int(delta)
        if not (0 <= new_idx < int(node.link_sibling_count)):
            return False
        cmd = MoveListItemCommand(self.gff, node.link_path, new_idx)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _open_or_create_script(self, resref, is_conditional):
        clean = str(resref or '').strip().lower()
        if not clean or self.resources is None:
            return
        entry = self.resources.find_entry(clean, 'NSS')
        if entry is None:
            if is_conditional:
                code = 'int StartingConditional()\n{\n    return TRUE;\n}\n'
            else:
                code = 'void main()\n{\n    \n}\n'
            entry = self.resources.add_module_resource(clean, 'NSS', code.encode('latin1'))
        if entry is not None and callable(self._on_open_resource):
            self._on_open_resource(entry)

    def _on_undo(self, _event=None):
        if not self.editable:
            return
        if self.workspace.undo(self.entry.key, source=self):
            self.reload_tree()

    def _on_redo(self, _event=None):
        if not self.editable:
            return
        if self.workspace.redo(self.entry.key, source=self):
            self.reload_tree()

    def _on_tree_begin_drag(self, event):
        item = event.GetItem()
        node = self.tree.GetItemData(item) if item and item.IsOk() else None
        if node is None:
            event.Veto()
            return
        self._dragged_node = node
        event.SetDataObject(wx.TextDataObject(node.label))

    def _on_tree_drop(self, event):
        item = event.GetItem()
        target = self.tree.GetItemData(item) if item and item.IsOk() else None
        src = getattr(self, '_dragged_node', None)
        self._dragged_node = None
        if src is not None and target is not None:
            self.drop_node_on(src, target)

    def drop_node_on(self, source_node, target_node):
        """Reorder sibling nodes or link *source_node* under opposite-role *target_node*."""
        if not self.editable or source_node is None or target_node is None or source_node is target_node:
            return False
        if (
            source_node.link_list_path is not None
            and target_node.link_list_path == source_node.link_list_path
            and source_node.link_item_index >= 0
            and target_node.link_item_index >= 0
            and source_node.link_item_index != target_node.link_item_index
        ):
            cmd = MoveListItemCommand(
                self.gff, source_node.link_list_path,
                source_node.link_item_index, target_node.link_item_index,
            )
            self.workspace.execute_command(self.entry.key, cmd, source=self)
            self.reload_tree()
            return True
        if (
            source_node.role in ('NPC', 'PC')
            and target_node.role in ('NPC', 'PC')
            and source_node.role != target_node.role
        ):
            self.copy_node(source_node)
            ok = self.paste_as_link(parent_node=target_node)
            if ok:
                self.reload_tree()
            return ok
        return False

    def _on_toggle_speaker_3d(self, _event=None):
        if self.speaker_3d_btn.GetValue():
            from .preview_widgets import create_model_preview
            if self._speaker_preview is None:
                self._speaker_preview = create_model_preview(self, self.resources, size=(200, 180))
                if self._speaker_preview is not None:
                    self.GetSizer().Add(self._speaker_preview, 0, wx.EXPAND | wx.ALL, 4)
            if self._speaker_preview is not None:
                self._speaker_preview.Show()
                self._refresh_speaker_preview(self._selected_node)
        elif self._speaker_preview is not None:
            self._speaker_preview.Hide()
        self.Layout()

    def _refresh_speaker_preview(self, node):
        if self._speaker_preview is None or not self._speaker_preview.IsShown() or node is None:
            return
        speaker = str(getattr(node, 'speaker', '') or '').strip().lower()
        if not speaker or speaker == 'player' or self.resources is None:
            return
        from .preview_widgets import resolve_creature_model_resref
        ent = self.resources.find_entry(speaker, 'UTC')
        if ent is not None:
            gff = self.resources.parse_entry(ent)
            if gff is not None:
                mdl = resolve_creature_model_resref(gff, self.resources)
                if mdl:
                    self._speaker_preview.set_model(mdl)
                    anim_kw = {
                        28: 'talk', 29: 'talk', 30: 'talk', 31: 'talk',
                        32: 'taunt', 33: 'greet', 34: 'listen', 35: 'bow',
                        36: 'salute', 37: 'vict', 38: 'drink', 39: 'read',
                    }.get(int(getattr(node, 'animation', 0) or 0))
                    if anim_kw and hasattr(self._speaker_preview, 'select_animation_by_keyword'):
                        self._speaker_preview.select_animation_by_keyword(anim_kw)

    def _on_export_text(self, _event=None):
        if self.gff is None:
            return
        with wx.FileDialog(
            self, 'Export Dialog Text',
            wildcard='CSV (*.csv)|*.csv|JSON (*.json)|*.json|Text (*.txt)|*.txt',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
            fmt = path.rsplit('.', 1)[-1].lower() if '.' in path else 'csv'
            if fmt not in ('csv', 'json', 'txt'):
                fmt = 'csv'
            text = export_conversation_texts(self.gff, fmt=fmt, resolver=self.resolver)
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(text)

    def _on_import_text(self, _event=None):
        if not self.editable or self.gff is None:
            return
        with wx.FileDialog(
            self, 'Import Dialog Text',
            wildcard='CSV (*.csv)|*.csv|JSON (*.json)|*.json',
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
            fmt = 'json' if path.lower().endswith('.json') else 'csv'
            with open(path, 'r', encoding='utf-8') as fh:
                content = fh.read()
            count = import_conversation_texts(self.gff, content, fmt=fmt)
            self.reload_tree()
            wx.MessageBox(
                'Imported text for {} dialog node(s).'.format(count),
                'Import Dialog Text', wx.OK | wx.ICON_INFORMATION, self,
            )

    def _on_copy_node(self, _event):
        self.copy_node(self._selected_node)

    def _on_paste_link(self, _event):
        self.paste_as_link(self._selected_node)

    def _on_dialog_props(self, _event):
        if not self.editable or self.gff is None:
            return
        dlg = _DialogPropsDialog(self, self.gff, self.entry, self.workspace)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_test_dialog(self, _event=None):
        if self.gff is None:
            return
        dlg = DialogSimulatorDialog(
            self, self.gff, resolver=self.resolver, resources=self.resources,
        )
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def _on_play_sound(self, _event=None):
        if not hasattr(self, 'sound_ctrl'):
            return False
        ok, _msg = play_resource_audio(self.resources, self.sound_ctrl.GetValue().strip())
        return ok

    def _run_script_wizard(self, target_ctrl):
        if not self.editable:
            return
        dlg = ScriptWizardDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK or dlg.result is None:
                return
            resref, source = dlg.result
        finally:
            dlg.Destroy()
        if self.resources is not None:
            existing = self.resources.find_entry(resref, 'NSS', source='module')
            if existing is None:
                self.resources.add_module_resource(resref, 'NSS', source.encode('latin-1', errors='replace'))
        target_ctrl.SetValue(resref)

    def _iter_tree_items(self):
        """Yield ``(tree_item, node)`` in pre-order across the dialogue tree."""
        root = self.tree.GetRootItem()
        stack = []
        child = self.tree.GetFirstChild(root)
        while child.IsOk():
            stack.append(child)
            child = self.tree.GetNextSibling(child)
        stack.reverse()
        while stack:
            item = stack.pop()
            node = self.tree.GetItemData(item)
            yield item, node
            children = []
            c = self.tree.GetFirstChild(item)
            while c.IsOk():
                children.append(c)
                c = self.tree.GetNextSibling(c)
            for c in reversed(children):
                stack.append(c)

    def find_next_node(self, query):
        """Select the next dialogue node whose text/speaker/script/comment matches *query*."""
        needle = str(query or '').strip().lower()
        if not needle:
            return False
        items = list(self._iter_tree_items())
        if not items:
            return False
        cur = self.tree.GetSelection()
        start = 0
        for idx, (item, _node) in enumerate(items):
            if item == cur:
                start = (idx + 1) % len(items)
                break
        ordered = items[start:] + items[:start]
        for item, node in ordered:
            if node is None:
                continue
            hay = ' '.join((
                str(getattr(node, 'text', '') or ''),
                str(getattr(node, 'speaker', '') or ''),
                str(getattr(node, 'script', '') or ''),
                str(getattr(node, 'active_script', '') or ''),
                str(getattr(node, 'comment', '') or ''),
            )).lower()
            if needle in hay:
                self.tree.Select(item)
                self._selected_node = node
                self.on_select(None)
                return True
        return False

    def goto_original(self, node):
        """Jump from a Link node to the original non-link node with the same role & index."""
        if node is None:
            return False
        target_role = getattr(node, 'role', None)
        target_idx = getattr(node, 'index', None)
        if target_role not in ('NPC', 'PC') or target_idx is None:
            return False
        for item, cand in self._iter_tree_items():
            if (
                cand is not None
                and not getattr(cand, 'is_link', False)
                and getattr(cand, 'role', None) == target_role
                and getattr(cand, 'index', None) == target_idx
            ):
                self.tree.Select(item)
                self._selected_node = cand
                self.on_select(None)
                return True
        return False

    def _on_insert_token(self, _event):
        sel = self.token_choice.GetSelection()
        if sel > 0 and self.editable and hasattr(self, 'text_ctrl'):
            token = NWN_DIALOG_TOKENS[sel - 1]
            self.text_ctrl.WriteText(token)
        self.token_choice.SetSelection(0)

    def add_child_node(self, parent_node=None, initial_text=''):
        if not self.editable:
            return False
        if parent_node is None:
            parent_path = None
            child_role = 'NPC'
        elif parent_node.struct_path is not None and parent_node.role in ('NPC', 'PC'):
            parent_path = parent_node.struct_path
            child_role = 'PC' if parent_node.role == 'NPC' else 'NPC'
        else:
            return False
        cmd = _AddDialogNodeCommand(self.gff, parent_path, child_role, initial_text=initial_text)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def delete_node(self, node):
        if not self.editable or node is None or node.link_path is None:
            return False
        cmd = DeleteListItemCommand(self.gff, node.link_path)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _on_apply(self, _event):
        if self._selected_node is None:
            return
        try:
            self.apply_node_edits(
                self._selected_node,
                text=self.text_ctrl.GetValue(),
                speaker=self.speaker_ctrl.GetValue() if self._selected_node.role == 'NPC' else None,
                script=self.script_ctrl.GetValue().strip(),
                active_script=self.active_ctrl.GetValue().strip(),
                comment=self.comment_ctrl.GetValue(),
                sound=self.sound_ctrl.GetValue().strip(),
                animation=self._parse_anim_id(),
                delay=self._parse_delay_val(),
                quest=self.quest_ctrl.GetValue().strip(),
                quest_entry=int(self.quest_entry_ctrl.GetValue()),
            )
            self.error_label.SetLabel('')
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
            self.editor_panel.Layout()

    def _on_add_node(self, _event):
        self.add_child_node(self._selected_node, initial_text='New line')

    def _on_delete_node(self, _event):
        if self._selected_node is not None:
            self.delete_node(self._selected_node)

    def _on_destroy(self, event):
        if event.GetEventObject() is self and self.workspace is not None:
            self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind not in ('document_changed', 'reverted'):
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None:
                self.gff = doc.model
        if self.gff is None:
            return
        name = getattr(self.entry, 'resref', '') or getattr(self.entry, 'name', '')
        self.model = build_conversation_model(self.gff, self.resolver, name)
        self._populate_tree(self.model)
        self._selected_node = None
        self._hide_detail()
