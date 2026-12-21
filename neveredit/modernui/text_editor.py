"""Editable text and NWScript editor panel backed by EditWorkspace."""

import re
import wx

try:
    import wx.stc as stc
except Exception:  # pragma: no cover - fallback when stc is unavailable
    stc = None

from neveredit.edit import SetTextCommand, TextDocument
from neveredit.edit.script_compiler import compile_script
from neveredit.util import Preferences

from .nwscript_index import NWScriptIndex


NWSCRIPT_KEYWORDS = (
    'action break case const continue default do effect else event float for '
    'if int itemproperty location object return string struct switch talent '
    'vector void while TRUE FALSE OBJECT_SELF OBJECT_INVALID'
)
_NWSCRIPT_KEYWORD_LIST = sorted(NWSCRIPT_KEYWORDS.split())
_IDENT_RE = re.compile(r'[A-Za-z_]\w*$')


def _is_script_entry(entry):
    if entry is None:
        return False
    ext = str(getattr(entry, 'ext', '')).upper()
    hint = str(getattr(getattr(entry, 'kind', None), 'viewer_hint', '')).lower()
    return ext == 'NSS' or hint == 'script'


class TextEditorPanel(wx.Panel):
    """Text / NWScript editor with line numbers, highlighting, compile & reference."""

    DEFAULT_FONT_SIZE = 11
    MIN_FONT_SIZE = 7
    MAX_FONT_SIZE = 32

    COMMIT_DELAY_MS = 300

    def __init__(
        self,
        parent,
        parsed,
        entry=None,
        workspace=None,
        resources=None,
        on_compile_cb=None,
        on_navigate_resource=None,
    ):
        super().__init__(parent)
        self.entry = entry
        self.workspace = workspace
        self.resources = resources
        self._on_compile_cb = on_compile_cb
        self._on_navigate_resource = on_navigate_resource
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
        self._font_size = self.DEFAULT_FONT_SIZE
        self._updating = False
        self._commit_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_commit_timer, self._commit_timer)

        self._script_index = None
        self._diagnostics = []
        self.compile_btn = None
        self.ref_toggle_btn = None
        self.find_toggle_btn = None
        self.find_bar = None
        self.find_ctrl = None
        self.replace_ctrl = None
        self._find_sizer_item = None
        self.compile_status = None
        self.ref_panel = None
        self.ref_search = None
        self.ref_kind_choice = None
        self.ref_list = None
        self.ref_doc = None
        self._ref_symbols = []
        self.output_panel = None
        self.output_list = None
        self._ref_sizer_item = None
        self._output_sizer_item = None

        sizer = wx.BoxSizer(wx.VERTICAL)

        if self._is_script:
            toolbar = wx.WrapSizer(wx.HORIZONTAL)
            self.compile_btn = wx.Button(self, -1, 'Compile (F7)', style=wx.BU_EXACTFIT)
            self.compile_btn.Enable(self.editable)
            self.compile_btn.Bind(wx.EVT_BUTTON, self._on_compile_click)
            toolbar.Add(self.compile_btn, 0, wx.RIGHT | wx.BOTTOM, 4)

            self.ref_toggle_btn = wx.ToggleButton(self, -1, 'Reference', style=wx.BU_EXACTFIT)
            self.ref_toggle_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_reference)
            toolbar.Add(self.ref_toggle_btn, 0, wx.RIGHT | wx.BOTTOM, 4)

            self.find_toggle_btn = wx.ToggleButton(self, -1, 'Find/Replace', style=wx.BU_EXACTFIT)
            self.find_toggle_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_find_bar)
            toolbar.Add(self.find_toggle_btn, 0, wx.RIGHT | wx.BOTTOM, 4)

            self.compile_status = wx.StaticText(self, -1, '')
            toolbar.Add(self.compile_status, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT | wx.BOTTOM, 4)
            sizer.Add(toolbar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 4)

            self.find_bar = self._build_find_bar()
            self.find_bar.Hide()
            self._find_sizer_item = sizer.Add(self.find_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        body = wx.BoxSizer(wx.HORIZONTAL)
        if stc is not None:
            self.editor = self._create_stc_editor(initial_text)
        else:
            self.editor = self._create_plain_editor(initial_text)
        body.Add(self.editor, 1, wx.EXPAND)

        if self._is_script:
            self.ref_panel = self._build_reference_panel()
            self.ref_panel.Hide()
            self._ref_sizer_item = body.Add(self.ref_panel, 0, wx.EXPAND | wx.LEFT, 4)

        sizer.Add(body, 1, wx.EXPAND)

        if self._is_script:
            self.output_panel = self._build_output_panel()
            self.output_panel.Hide()
            self._output_sizer_item = sizer.Add(self.output_panel, 0, wx.EXPAND | wx.TOP, 4)

        self.SetSizer(sizer)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    # ------------------------------------------------------------------
    # Editor construction
    # ------------------------------------------------------------------
    def _create_stc_editor(self, initial_text):
        ctrl = stc.StyledTextCtrl(self, -1)
        font = wx.Font(
            self._font_size, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
        )
        ctrl.StyleSetFont(stc.STC_STYLE_DEFAULT, font)
        ctrl.StyleClearAll()

        self._apply_editor_theme(ctrl)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._on_sys_colour_changed)

        ctrl.SetMarginType(0, stc.STC_MARGIN_NUMBER)
        ctrl.SetMarginWidth(0, 44)
        ctrl.SetTabWidth(4)
        ctrl.SetUseTabs(False)
        ctrl.Bind(wx.EVT_KEY_DOWN, self._on_key_down)

        if self._is_script:
            self._configure_nwscript_lexer(ctrl)
            ctrl.AutoCompSetIgnoreCase(True)
            ctrl.Bind(stc.EVT_STC_CHARADDED, self._on_char_added)
            ctrl.UsePopUp(False)
            ctrl.Bind(wx.EVT_CONTEXT_MENU, self._on_editor_context_menu)

        self._updating = True
        try:
            ctrl.SetText(initial_text)
            ctrl.EmptyUndoBuffer()
        finally:
            self._updating = False

        ctrl.SetReadOnly(not self.editable)
        ctrl.Bind(stc.EVT_STC_CHANGE, self._on_text_changed)
        ctrl.Bind(wx.EVT_KILL_FOCUS, self._on_kill_focus)
        if self._is_script:
            ctrl.Bind(wx.EVT_CONTEXT_MENU, self._on_editor_context_menu)
        return ctrl

    @staticmethod
    def _is_dark_mode():
        try:
            app = wx.SystemSettings.GetAppearance()
            if app is not None and hasattr(app, 'IsDark'):
                return bool(app.IsDark())
        except Exception:
            pass
        bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
        return (0.299 * bg.Red() + 0.587 * bg.Green() + 0.114 * bg.Blue()) < 128

    @classmethod
    def _theme_palette(cls):
        if cls._is_dark_mode():
            # One Dark
            return {
                'bg': '#282C34',
                'fg': '#ABB2BF',
                'gutter_bg': '#21252B',
                'gutter_fg': '#636D83',
                'caret': '#528BFF',
                'caret_line': '#2C313C',
                'sel_bg': '#3E4451',
                'comment': '#5C6370',
                'keyword': '#C678DD',
                'number': '#D19A66',
                'string': '#98C379',
                'preproc': '#E06C75',
                'operator': '#56B6C2',
                'brace_fg': '#61AFEF',
                'brace_bg': '#3E4451',
            }
        # One Light
        return {
            'bg': '#FAFAFA',
            'fg': '#383A42',
            'gutter_bg': '#F0F0F0',
            'gutter_fg': '#9D9D9F',
            'caret': '#526FFF',
            'caret_line': '#F2F2F2',
            'sel_bg': '#E5E5E6',
            'comment': '#A0A1A7',
            'keyword': '#A626A4',
            'number': '#986801',
            'string': '#50A14F',
            'preproc': '#E45649',
            'operator': '#0184BC',
            'brace_fg': '#4078F2',
            'brace_bg': '#E5E5E6',
        }

    def _apply_editor_theme(self, ctrl):
        pal = self._theme_palette()
        ctrl.StyleSetBackground(stc.STC_STYLE_DEFAULT, wx.Colour(pal['bg']))
        ctrl.StyleSetForeground(stc.STC_STYLE_DEFAULT, wx.Colour(pal['fg']))
        ctrl.StyleClearAll()
        ctrl.StyleSetBackground(stc.STC_STYLE_LINENUMBER, wx.Colour(pal['gutter_bg']))
        ctrl.StyleSetForeground(stc.STC_STYLE_LINENUMBER, wx.Colour(pal['gutter_fg']))
        ctrl.StyleSetForeground(stc.STC_STYLE_BRACELIGHT, wx.Colour(pal['brace_fg']))
        ctrl.StyleSetBackground(stc.STC_STYLE_BRACELIGHT, wx.Colour(pal['brace_bg']))
        ctrl.StyleSetBold(stc.STC_STYLE_BRACELIGHT, True)
        ctrl.SetCaretForeground(wx.Colour(pal['caret']))
        ctrl.SetCaretLineVisible(True)
        ctrl.SetCaretLineBackground(wx.Colour(pal['caret_line']))
        ctrl.SetSelBackground(True, wx.Colour(pal['sel_bg']))

    def _on_sys_colour_changed(self, event):
        if stc is not None and isinstance(getattr(self, 'editor', None), stc.StyledTextCtrl):
            self._apply_editor_theme(self.editor)
            if self._is_script:
                self._configure_nwscript_lexer(self.editor)
        event.Skip()

    def _configure_nwscript_lexer(self, ctrl):
        pal = self._theme_palette()
        ctrl.SetLexer(stc.STC_LEX_CPP)
        ctrl.SetKeyWords(0, NWSCRIPT_KEYWORDS)
        for style in (stc.STC_C_COMMENT, stc.STC_C_COMMENTLINE, stc.STC_C_COMMENTDOC):
            ctrl.StyleSetForeground(style, wx.Colour(pal['comment']))
            ctrl.StyleSetItalic(style, True)
        ctrl.StyleSetForeground(stc.STC_C_NUMBER, wx.Colour(pal['number']))
        ctrl.StyleSetForeground(stc.STC_C_WORD, wx.Colour(pal['keyword']))
        ctrl.StyleSetBold(stc.STC_C_WORD, True)
        ctrl.StyleSetForeground(stc.STC_C_STRING, wx.Colour(pal['string']))
        ctrl.StyleSetForeground(stc.STC_C_CHARACTER, wx.Colour(pal['string']))
        ctrl.StyleSetForeground(stc.STC_C_PREPROCESSOR, wx.Colour(pal['preproc']))
        ctrl.StyleSetForeground(stc.STC_C_OPERATOR, wx.Colour(pal['operator']))
        ctrl.StyleSetForeground(stc.STC_C_IDENTIFIER, wx.Colour(pal['fg']))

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
        if self._is_script:
            ctrl.Bind(wx.EVT_CONTEXT_MENU, self._on_editor_context_menu)
        return ctrl

    # ------------------------------------------------------------------
    # NWScript Reference & Compiler Output panels
    # ------------------------------------------------------------------
    def _ensure_script_index(self):
        if self._script_index is None:
            self._script_index = NWScriptIndex.from_library(self.resources)
        return self._script_index

    def _build_find_bar(self):
        panel = wx.Panel(self)
        row = wx.WrapSizer(wx.HORIZONTAL)
        self.find_ctrl = wx.TextCtrl(panel, -1, '', size=(150, -1), style=wx.TE_PROCESS_ENTER)
        self.find_ctrl.SetHint('Find...')
        self.find_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self.find_next())
        self.replace_ctrl = wx.TextCtrl(panel, -1, '', size=(150, -1))
        self.replace_ctrl.SetHint('Replace with...')
        find_btn = wx.Button(panel, -1, 'Find Next', style=wx.BU_EXACTFIT)
        rep_all_btn = wx.Button(panel, -1, 'Replace All', style=wx.BU_EXACTFIT)
        find_btn.Bind(wx.EVT_BUTTON, lambda _e: self.find_next())
        rep_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self.replace_all())
        row.Add(self.find_ctrl, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(self.replace_ctrl, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(find_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(rep_all_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        panel.SetSizer(row)
        return panel

    def _on_toggle_find_bar(self, _event=None):
        if self.find_bar is None:
            return
        show = bool(self.find_toggle_btn.GetValue())
        self.find_bar.Show(show)
        self._find_sizer_item.Show(show)
        self.Layout()
        if show and self.find_ctrl is not None:
            self.find_ctrl.SetFocus()

    def open_find(self, query=''):
        """Show the Find/Replace bar, populate *query*, and highlight the first match."""
        if self.find_bar is not None:
            if getattr(self, 'find_toggle_btn', None) is not None:
                self.find_toggle_btn.SetValue(True)
            self.find_bar.Show(True)
            if getattr(self, '_find_sizer_item', None) is not None:
                self._find_sizer_item.Show(True)
            self.Layout()
        if self.find_ctrl is not None:
            self.find_ctrl.SetValue(str(query or ''))
        if query:
            if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
                self.editor.SetSelection(0, 0)
            return self.find_next(query)
        return -1

    def find_next(self, needle=None):
        query = (needle if needle is not None else (self.find_ctrl.GetValue() if self.find_ctrl else '')).strip()
        if not query:
            return -1
        text = self.get_text()
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            start = self.editor.GetSelectionEnd()
            idx = text.lower().find(query.lower(), start)
            if idx == -1:
                idx = text.lower().find(query.lower(), 0)
            if idx != -1:
                self.editor.SetSelection(idx, idx + len(query))
                self.editor.EnsureCaretVisible()
            return idx
        return text.lower().find(query.lower())

    def replace_all(self, needle=None, replacement=None):
        if not self.editable:
            return 0
        query = needle if needle is not None else (self.find_ctrl.GetValue() if self.find_ctrl else '')
        repl = replacement if replacement is not None else (self.replace_ctrl.GetValue() if self.replace_ctrl else '')
        if not query:
            return 0
        text = self.get_text()
        count = text.count(query)
        if count > 0:
            self.set_text(text.replace(query, repl))
            self.commit_now()
        return count

    def _build_reference_panel(self):
        panel = wx.Panel(self)
        panel.SetMinSize((280, -1))
        sizer = wx.BoxSizer(wx.VERTICAL)

        filter_row = wx.BoxSizer(wx.HORIZONTAL)
        self.ref_search = wx.SearchCtrl(panel, -1, style=wx.TE_PROCESS_ENTER)
        self.ref_search.SetDescriptiveText('Search functions/constants...')
        self.ref_search.Bind(wx.EVT_TEXT, self._on_ref_filter)
        filter_row.Add(self.ref_search, 1, wx.EXPAND | wx.RIGHT, 4)

        self.ref_kind_choice = wx.Choice(panel, -1, choices=['All', 'Functions', 'Constants'])
        self.ref_kind_choice.SetSelection(0)
        self.ref_kind_choice.Bind(wx.EVT_CHOICE, self._on_ref_filter)
        filter_row.Add(self.ref_kind_choice, 0)
        sizer.Add(filter_row, 0, wx.EXPAND | wx.BOTTOM, 4)

        self.ref_list = wx.ListBox(panel, -1)
        self.ref_list.Bind(wx.EVT_LISTBOX, self._on_ref_select)
        self.ref_list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_ref_insert)
        sizer.Add(self.ref_list, 1, wx.EXPAND | wx.BOTTOM, 4)

        self.ref_doc = wx.TextCtrl(
            panel, -1, '',
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
        )
        self.ref_doc.SetMinSize((-1, 110))
        sizer.Add(self.ref_doc, 0, wx.EXPAND)

        panel.SetSizer(sizer)
        return panel

    def _build_output_panel(self):
        panel = wx.Panel(self)
        panel.SetMinSize((-1, 120))
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.output_list = wx.ListCtrl(panel, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.output_list.InsertColumn(0, 'Severity', width=75)
        self.output_list.InsertColumn(1, 'File', width=140)
        self.output_list.InsertColumn(2, 'Line', width=55)
        self.output_list.InsertColumn(3, 'Message', width=420)
        self.output_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_diagnostic_jump)
        self.output_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_diagnostic_jump)
        sizer.Add(self.output_list, 1, wx.EXPAND)

        panel.SetSizer(sizer)
        return panel

    def _on_toggle_reference(self, _event):
        if self.ref_panel is None:
            return
        show = bool(self.ref_toggle_btn.GetValue())
        if show:
            self._refresh_reference_list()
        self.ref_panel.Show(show)
        self._ref_sizer_item.Show(show)
        self.Layout()

    def _refresh_reference_list(self):
        index = self._ensure_script_index()
        query = self.ref_search.GetValue() if self.ref_search is not None else ''
        sel = self.ref_kind_choice.GetSelection() if self.ref_kind_choice is not None else 0
        kind = {1: 'function', 2: 'constant'}.get(sel)
        self._ref_symbols = index.search(query=query, kind=kind)
        self.ref_list.Set([sym.name for sym in self._ref_symbols])
        self.ref_doc.SetValue('')

    def _on_ref_filter(self, _event):
        self._refresh_reference_list()

    def _on_ref_select(self, _event):
        idx = self.ref_list.GetSelection()
        if 0 <= idx < len(self._ref_symbols):
            sym = self._ref_symbols[idx]
            text = sym.signature
            if sym.doc:
                text += '\n\n' + sym.doc
            self.ref_doc.SetValue(text)

    def _on_ref_insert(self, _event):
        if not self.editable:
            return
        idx = self.ref_list.GetSelection()
        if not (0 <= idx < len(self._ref_symbols)):
            return
        sym = self._ref_symbols[idx]
        snippet = '{}()'.format(sym.name) if sym.kind == 'function' else sym.name
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            self.editor.ReplaceSelection(snippet)
            if sym.kind == 'function':
                pos = self.editor.GetCurrentPos()
                self.editor.GotoPos(max(0, pos - 1))
            self.editor.SetFocus()
        else:
            self.editor.WriteText(snippet)

    # ------------------------------------------------------------------
    # Autocomplete & Calltips
    # ------------------------------------------------------------------
    def _current_word_prefix(self):
        if stc is None or not isinstance(self.editor, stc.StyledTextCtrl):
            return ''
        pos = self.editor.GetCurrentPos()
        line_num = self.editor.LineFromPosition(pos)
        line_start = self.editor.PositionFromLine(line_num)
        before = self.editor.GetTextRange(line_start, pos)
        match = _IDENT_RE.search(before)
        return match.group(0) if match else ''

    def _show_autocomplete(self, min_len=3):
        if stc is None or not isinstance(self.editor, stc.StyledTextCtrl):
            return
        prefix = self._current_word_prefix()
        if len(prefix) < min_len:
            return
        index = self._ensure_script_index()
        candidates = list(index.completions(prefix))
        low = prefix.lower()
        for kw in _NWSCRIPT_KEYWORD_LIST:
            if kw.lower().startswith(low) and kw not in candidates:
                candidates.append(kw)
        if not candidates:
            return
        candidates.sort(key=str.lower)
        self.editor.AutoCompShow(len(prefix), ' '.join(candidates[:60]))

    def _on_char_added(self, event):
        key = event.GetKey()
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            if key == ord('('):
                pos = self.editor.GetCurrentPos()
                line_num = self.editor.LineFromPosition(pos)
                line_start = self.editor.PositionFromLine(line_num)
                before = self.editor.GetTextRange(line_start, max(line_start, pos - 1)).rstrip()
                match = _IDENT_RE.search(before)
                if match:
                    sym = self._ensure_script_index().lookup(match.group(0))
                    if sym is not None and sym.kind == 'function':
                        tip = sym.signature
                        if sym.doc:
                            tip += '\n' + sym.doc.splitlines()[0]
                        self.editor.CallTipShow(pos, tip)
            elif key == ord(')'):
                if self.editor.CallTipActive():
                    self.editor.CallTipCancel()
            elif (65 <= key <= 90) or (97 <= key <= 122) or key == ord('_'):
                self._show_autocomplete(min_len=3)
        event.Skip()

    @property
    def font_size(self):
        return self._font_size

    def set_font_size(self, size):
        new_size = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, int(size)))
        if new_size == self._font_size:
            return self._font_size
        self._font_size = new_size
        font = wx.Font(
            self._font_size, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
        )
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            self.editor.StyleSetFont(stc.STC_STYLE_DEFAULT, font)
            self._apply_editor_theme(self.editor)
            if self._is_script:
                self._configure_nwscript_lexer(self.editor)
        else:
            self.editor.SetFont(font)
        self.editor.Refresh()
        return self._font_size

    def adjust_font_size(self, delta):
        return self.set_font_size(self._font_size + int(delta))

    def _on_key_down(self, event):
        keycode = event.GetKeyCode()
        if event.CmdDown() or event.ControlDown():
            if keycode in (ord('+'), ord('='), wx.WXK_NUMPAD_ADD):
                self.adjust_font_size(1)
                return
            if keycode in (ord('-'), ord('_'), wx.WXK_NUMPAD_SUBTRACT):
                self.adjust_font_size(-1)
                return
            if keycode in (ord('0'), wx.WXK_NUMPAD0):
                self.set_font_size(self.DEFAULT_FONT_SIZE)
                return
        if keycode == wx.WXK_F7 and self._is_script and self.editable:
            self.compile_current_script()
            return
        if keycode == wx.WXK_F1 and self._is_script:
            self.show_token_info()
            return
        if keycode == wx.WXK_F12 and self._is_script:
            self.goto_definition()
            return
        if keycode == wx.WXK_SPACE and event.ControlDown() and self._is_script:
            self._show_autocomplete(min_len=1)
            return
        event.Skip()

    # ------------------------------------------------------------------
    # Token Info (RMB Show info), #include & Go to Definition
    # ------------------------------------------------------------------
    def _token_at_pos(self, pos=None):
        """Return the NWScript identifier at *pos* (or current caret position)."""
        text = self.get_text()
        if not text:
            return ''
        if pos is None:
            if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
                pos = self.editor.GetCurrentPos()
            else:
                pos = self.editor.GetInsertionPoint()
        pos = max(0, min(len(text), int(pos)))
        is_id = lambda ch: ch.isalnum() or ch == '_'
        if pos == len(text) or not is_id(text[pos]):
            if pos > 0 and is_id(text[pos - 1]):
                pos -= 1
            else:
                return ''
        start = pos
        while start > 0 and is_id(text[start - 1]):
            start -= 1
        end = pos + 1
        while end < len(text) and is_id(text[end]):
            end += 1
        return text[start:end]

    @staticmethod
    def _include_at_line(line_text):
        import re
        m = re.match(r'^\s*#include\s+"([^"]+)"', str(line_text or ''))
        return m.group(1).strip() if m else None

    def _current_line_text(self, pos=None):
        text = self.get_text()
        if not text:
            return ''
        if pos is None:
            if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
                pos = self.editor.GetCurrentPos()
            else:
                pos = self.editor.GetInsertionPoint()
        pos = max(0, min(len(text), int(pos)))
        line_start = text.rfind('\n', 0, pos) + 1
        line_end = text.find('\n', pos)
        if line_end < 0:
            line_end = len(text)
        return text[line_start:line_end]

    def show_token_info(self, token=None):
        """Open the Reference side panel and search for *token* (or token at cursor)."""
        if self.ref_panel is None:
            return False
        tok = str(token).strip() if token is not None else self._token_at_pos()
        if self.ref_toggle_btn is not None:
            self.ref_toggle_btn.SetValue(True)
        self.ref_panel.Show(True)
        if self._ref_sizer_item is not None:
            self._ref_sizer_item.Show(True)
        if self.ref_search is not None:
            self.ref_search.ChangeValue(tok)
        if self.ref_kind_choice is not None:
            self.ref_kind_choice.SetSelection(0)
        self._refresh_reference_list()
        if tok and self._ref_symbols:
            low = tok.lower()
            match_idx = 0
            for idx, sym in enumerate(self._ref_symbols):
                if sym.name.lower() == low:
                    match_idx = idx
                    break
            self.ref_list.SetSelection(match_idx)
            self._on_ref_select(None)
        self.Layout()
        return True

    def open_include_at_cursor(self, include_name=None):
        """Open the ``#include "<name>"`` script via ``on_navigate_resource``."""
        inc = include_name or self._include_at_line(self._current_line_text())
        if not inc:
            return False
        resref = inc.rsplit('.', 1)[0].lower()
        if self._on_navigate_resource is not None:
            self._on_navigate_resource(resref, 'NSS')
            return True
        return False

    def goto_definition(self, token=None):
        """Jump to definition of *token* in current script, included scripts, or Reference."""
        import re
        tok = str(token).strip() if token is not None else self._token_at_pos()
        if not tok:
            return False
        pattern = re.compile(
            r'^\s*(?:const\s+)?(?:void|int|float|string|object|vector|location|effect|event|itemproperty|talent|struct\s+\w+)\s+'
            + re.escape(tok) + r'\b'
        )
        lines = self.get_text().splitlines()
        for line_no, line in enumerate(lines, start=1):
            if pattern.match(line):
                self.goto_line(line_no)
                return True
        if self.resources is not None:
            for line in lines:
                inc = self._include_at_line(line)
                if not inc:
                    continue
                resref = inc.rsplit('.', 1)[0].lower()
                ent = self.resources.find_entry(resref, 'NSS')
                if ent is None:
                    continue
                try:
                    inc_text = self.resources.read_bytes(ent).decode('latin1', errors='replace')
                except Exception:
                    continue
                for line_no, inc_line in enumerate(inc_text.splitlines(), start=1):
                    if pattern.match(inc_line):
                        if self._on_navigate_resource is not None:
                            self._on_navigate_resource(resref, 'NSS')
                        return True
        return self.show_token_info(tok)

    def _on_editor_context_menu(self, event):
        pos = None
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            screen_pt = event.GetPosition()
            if screen_pt != wx.DefaultPosition:
                client_pt = self.editor.ScreenToClient(screen_pt)
                pos = self.editor.PositionFromPointClose(client_pt.x, client_pt.y)
                if pos is None or pos < 0:
                    pos = self.editor.GetCurrentPos()
            else:
                pos = self.editor.GetCurrentPos()
        tok = self._token_at_pos(pos)
        inc = self._include_at_line(self._current_line_text(pos))

        menu = wx.Menu()
        if tok:
            info_item = menu.Append(wx.ID_ANY, "Show info '{}'".format(tok))
            menu.Bind(wx.EVT_MENU, lambda _e, t=tok: self.show_token_info(t), info_item)
            def_item = menu.Append(wx.ID_ANY, "Go to Definition '{}'".format(tok))
            menu.Bind(wx.EVT_MENU, lambda _e, t=tok: self.goto_definition(t), def_item)
        else:
            info_item = menu.Append(wx.ID_ANY, 'Show info')
            menu.Bind(wx.EVT_MENU, lambda _e: self.show_token_info(''), info_item)
        if inc:
            inc_item = menu.Append(wx.ID_ANY, 'Open #include "{}"'.format(inc))
            menu.Bind(wx.EVT_MENU, lambda _e, name=inc: self.open_include_at_cursor(name), inc_item)
        menu.AppendSeparator()
        for label, fn_name in (('Cut', 'Cut'), ('Copy', 'Copy'), ('Paste', 'Paste'), ('Select All', 'SelectAll')):
            m_item = menu.Append(wx.ID_ANY, label)
            if label in ('Cut', 'Paste') and not self.editable:
                m_item.Enable(False)
            fn = getattr(self.editor, fn_name, None)
            if fn is not None:
                menu.Bind(wx.EVT_MENU, lambda _e, f=fn: f(), m_item)
        self.editor.PopupMenu(menu)
        menu.Destroy()

    # ------------------------------------------------------------------
    # Compilation
    # ------------------------------------------------------------------
    def _on_compile_click(self, _event):
        self.compile_current_script()

    def compile_current_script(self, compiler_path=None, compiler_mode=None):
        """Commit text, compile this NSS script, display diagnostics, and stage NCS."""
        if not self._is_script or self.entry is None:
            return None
        self.commit_now()
        source_text = self.get_text()
        prefs = Preferences.getPreferences()
        comp_path = compiler_path or prefs.values.get('ScriptCompilerPath') or None
        comp_mode = compiler_mode or prefs.values.get('ScriptCompilerMode')
        if comp_mode not in ('builtin', 'external'):
            comp_mode = 'external' if comp_path else 'builtin'
        nwn_dir = (
            getattr(self.resources, 'game_dir', None)
            if self.resources is not None else None
        ) or prefs.values.get('NWNAppDir')

        result = compile_script(
            source_text,
            self.entry.resref,
            library=self.resources,
            compiler_path=comp_path,
            nwn_dir=nwn_dir,
            compiler_mode=comp_mode,
        )
        self.show_compile_result(result)

        if result.ok and result.ncs_bytes is not None and self.resources is not None:
            self.resources.add_module_resource(
                self.entry.resref, 'NCS', result.ncs_bytes, source=self,
            )
            if result.ndb_bytes is not None:
                self.resources.add_module_resource(
                    self.entry.resref, 'NDB', result.ndb_bytes, source=self,
                )
        if callable(self._on_compile_cb):
            self._on_compile_cb(result)
        return result

    def show_compile_result(self, result):
        """Display compiler status and diagnostics in the bottom output panel."""
        if self.compile_status is not None:
            if result.ok:
                self.compile_status.SetLabel(
                    'Compiled {}.ncs ({} bytes)'.format(
                        result.resref, len(result.ncs_bytes or b''),
                    )
                )
            else:
                self.compile_status.SetLabel('Compile failed: ' + (result.error or 'Unknown error'))

        if self.output_panel is None or self.output_list is None:
            return
        self._diagnostics = list(result.diagnostics or [])
        self._highlight_diagnostic_lines()
        self.output_list.DeleteAllItems()
        for diag in self._diagnostics:
            row = self.output_list.InsertItem(
                self.output_list.GetItemCount(), diag.severity.upper(),
            )
            self.output_list.SetItem(row, 1, diag.filename)
            self.output_list.SetItem(row, 2, str(diag.line) if diag.line is not None else '')
            self.output_list.SetItem(row, 3, diag.message)
        if not self._diagnostics and not result.ok and result.error:
            row = self.output_list.InsertItem(0, 'ERROR')
            self.output_list.SetItem(row, 3, result.error)

        show_output = bool(self._diagnostics) or (not result.ok)
        self.output_panel.Show(show_output)
        self._output_sizer_item.Show(show_output)
        self.Layout()

    def _highlight_diagnostic_lines(self):
        """Mark error/warning lines directly in StyledTextCtrl margin and background."""
        if stc is None or not isinstance(self.editor, stc.StyledTextCtrl):
            return
        err_marker = 1
        warn_marker = 2
        self.editor.MarkerDefine(err_marker, stc.STC_MARK_BACKGROUND, wx.Colour(255, 210, 210), wx.Colour(255, 210, 210))
        self.editor.MarkerDefine(warn_marker, stc.STC_MARK_BACKGROUND, wx.Colour(255, 245, 200), wx.Colour(255, 245, 200))
        self.editor.MarkerDeleteAll(err_marker)
        self.editor.MarkerDeleteAll(warn_marker)
        for diag in self._diagnostics:
            if diag.line is not None and diag.line > 0:
                line_idx = max(0, int(diag.line) - 1)
                marker = warn_marker if diag.severity == 'warning' else err_marker
                self.editor.MarkerAdd(line_idx, marker)

    def _on_diagnostic_jump(self, event):
        idx = event.GetIndex()
        if not (0 <= idx < len(self._diagnostics)):
            return
        diag = self._diagnostics[idx]
        if diag.line is not None and diag.line > 0:
            self.goto_line(diag.line)

    def goto_line(self, line_number):
        """Move editor caret to 1-based *line_number*."""
        target = max(0, int(line_number) - 1)
        if stc is not None and isinstance(self.editor, stc.StyledTextCtrl):
            self.editor.GotoLine(target)
            self.editor.EnsureCaretVisible()
            self.editor.SetFocus()

    # ------------------------------------------------------------------
    # Text get/set and EditWorkspace sync
    # ------------------------------------------------------------------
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
