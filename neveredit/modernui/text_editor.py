"""Editable text and NWScript editor panel backed by EditWorkspace."""

import wx

try:
    import wx.stc as stc
except Exception:  # pragma: no cover - fallback when stc is unavailable
    stc = None

from neveredit.edit import SetTextCommand, TextDocument


NWSCRIPT_KEYWORDS = (
    'action break case const continue default do effect else event float for '
    'if int itemproperty location object return string struct switch talent '
    'vector void while TRUE FALSE OBJECT_SELF OBJECT_INVALID'
)


def _is_script_entry(entry):
    if entry is None:
        return False
    ext = str(getattr(entry, 'ext', '')).upper()
    hint = str(getattr(getattr(entry, 'kind', None), 'viewer_hint', '')).lower()
    return ext == 'NSS' or hint == 'script'


class TextEditorPanel(wx.Panel):
    """Text / NWScript editor with line numbers, highlighting and EditWorkspace sync."""

    COMMIT_DELAY_MS = 300

    def __init__(self, parent, parsed, entry=None, workspace=None):
        super().__init__(parent)
        self.entry = entry
        self.workspace = workspace
        self.model = parsed if isinstance(parsed, TextDocument) else None
        initial_text = parsed.text if isinstance(parsed, TextDocument) else str(parsed or '')

        self.editable = bool(
            workspace is not None
            and entry is not None
            and self.model is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._is_script = _is_script_entry(entry)
        self._updating = False
        self._commit_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_commit_timer, self._commit_timer)

        if stc is not None:
            self.editor = self._create_stc_editor(initial_text)
        else:
            self.editor = self._create_plain_editor(initial_text)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.editor, 1, wx.EXPAND)
        self.SetSizer(sizer)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _create_stc_editor(self, initial_text):
        ctrl = stc.StyledTextCtrl(self, -1)
        font = wx.Font(
            11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
        )
        ctrl.StyleSetFont(stc.STC_STYLE_DEFAULT, font)
        ctrl.StyleClearAll()

        # Line numbers in margin 0
        ctrl.SetMarginType(0, stc.STC_MARGIN_NUMBER)
        ctrl.SetMarginWidth(0, 44)
        ctrl.SetTabWidth(4)
        ctrl.SetUseTabs(False)

        if self._is_script:
            self._configure_nwscript_lexer(ctrl)

        self._updating = True
        try:
            ctrl.SetText(initial_text)
            ctrl.EmptyUndoBuffer()
        finally:
            self._updating = False

        ctrl.SetReadOnly(not self.editable)
        ctrl.Bind(stc.EVT_STC_CHANGE, self._on_text_changed)
        ctrl.Bind(wx.EVT_KILL_FOCUS, self._on_kill_focus)
        return ctrl

    def _configure_nwscript_lexer(self, ctrl):
        ctrl.SetLexer(stc.STC_LEX_CPP)
        ctrl.SetKeyWords(0, NWSCRIPT_KEYWORDS)
        ctrl.StyleSetForeground(stc.STC_C_COMMENT, wx.Colour(0, 128, 0))
        ctrl.StyleSetForeground(stc.STC_C_COMMENTLINE, wx.Colour(0, 128, 0))
        ctrl.StyleSetForeground(stc.STC_C_COMMENTDOC, wx.Colour(0, 128, 0))
        ctrl.StyleSetForeground(stc.STC_C_NUMBER, wx.Colour(160, 80, 0))
        ctrl.StyleSetForeground(stc.STC_C_WORD, wx.Colour(0, 0, 180))
        ctrl.StyleSetBold(stc.STC_C_WORD, True)
        ctrl.StyleSetForeground(stc.STC_C_STRING, wx.Colour(163, 21, 21))
        ctrl.StyleSetForeground(stc.STC_C_CHARACTER, wx.Colour(163, 21, 21))
        ctrl.StyleSetForeground(stc.STC_C_PREPROCESSOR, wx.Colour(128, 0, 128))
        ctrl.StyleSetForeground(stc.STC_C_OPERATOR, wx.Colour(60, 60, 60))

    def _create_plain_editor(self, initial_text):
        style = wx.TE_MULTILINE | wx.TE_DONTWRAP
        if not self.editable:
            style |= wx.TE_READONLY
        ctrl = wx.TextCtrl(self, -1, '', style=style)
        ctrl.SetFont(wx.Font(
            11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
        ))
        self._updating = True
        try:
            ctrl.SetValue(initial_text)
        finally:
            self._updating = False
        ctrl.Bind(wx.EVT_TEXT, self._on_text_changed)
        ctrl.Bind(wx.EVT_KILL_FOCUS, self._on_kill_focus)
        return ctrl

    def get_text(self):
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            return self.editor.GetText()
        return self.editor.GetValue()

    def set_text(self, text):
        self._updating = True
        try:
            if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
                was_ro = self.editor.GetReadOnly()
                if was_ro:
                    self.editor.SetReadOnly(False)
                pos = self.editor.GetCurrentPos()
                self.editor.SetText(text)
                self.editor.GotoPos(min(pos, len(text)))
                if was_ro:
                    self.editor.SetReadOnly(True)
            else:
                self.editor.SetValue(text)
        finally:
            self._updating = False

    def _on_text_changed(self, event):
        if not self._updating and self.editable:
            self._commit_timer.StartOnce(self.COMMIT_DELAY_MS)
        event.Skip()

    def _on_commit_timer(self, _event):
        self.commit_now()

    def _on_kill_focus(self, event):
        if self.editable:
            self.commit_now()
        event.Skip()

    def commit_now(self):
        """Immediately commit editor text into EditWorkspace if changed."""
        if self._commit_timer.IsRunning():
            self._commit_timer.Stop()
        if not self.editable or self.model is None:
            return False
        current = self.get_text()
        if current == self.model.text:
            return False
        cmd = SetTextCommand(self.model, current)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            if self._commit_timer.IsRunning():
                self._commit_timer.Stop()
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None and isinstance(doc.model, TextDocument):
                self.model = doc.model
                self.set_text(self.model.text)
            return
        if event.kind == 'document_changed' and event.source is not self:
            if self.model is not None and self.get_text() != self.model.text:
                self.set_text(self.model.text)
