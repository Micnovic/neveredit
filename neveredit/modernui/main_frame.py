"""Main window for the modern neveredit resource browser."""

import logging
import os

import wx

from neveredit.util import Preferences
from neveredit.util.nwn_paths import configured_nwn_dir, find_nwn_key

from .archive import supported_extensions_label
from .drop_target import ModuleDropTarget
from .extraction import extract_entries
from .log_panel import LogPanel, WxLogHandler
from .prefs_dialog import PreferencesDialog
from .progress import BackgroundRunner, EVT_PROGRESS, EVT_RESULT
from .resource_model import ResourceLibrary
from .viewers import ViewerNotebook


LOG_LOGGERS = ('neveredit', 'neveredit.file', 'neveredit.game', 'neveredit.modernui')
SOURCE_FILTERS = (
    ('Module', 'module'),
    ('HAK', 'hak'),
    ('Game', 'game'),
    ('All', ''),
)
MODULE_WILDCARD = (
    'NWN archives (*.mod;*.erf;*.hak;*.sav)|*.mod;*.erf;*.hak;*.sav|All files|*.*'
)


def _format_size(size):
    size = int(size or 0)
    if size < 1024:
        return '{} B'.format(size)
    if size < 1024 * 1024:
        return '{:.1f} KiB'.format(size / 1024.0)
    return '{:.1f} MiB'.format(size / (1024.0 * 1024.0))


class ResourceListCtrl(wx.ListCtrl):
    """Virtual list that reads rows from entries instead of storing 113k rows."""

    COLUMNS = (
        ('Name', 210), ('Kind', 105), ('Type', 60),
        ('Size', 80), ('Source', 80),
    )

    def __init__(self, parent, is_dirty_cb=None):
        super().__init__(parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL)
        for column, (title, width) in enumerate(self.COLUMNS):
            self.InsertColumn(column, title, width=width)
        self._entries = []
        self._is_dirty_cb = is_dirty_cb

    def SetEntries(self, entries):
        self._entries = list(entries)
        self.SetItemCount(len(self._entries))
        self.Refresh()

    def OnGetItemText(self, item, column):
        if not 0 <= item < len(self._entries):
            return ''
        entry = self._entries[item]
        if column == 0:
            if (self._is_dirty_cb is not None
                    and getattr(entry, 'source', None) == 'module'
                    and self._is_dirty_cb(entry.key)):
                return '* ' + entry.name
            return entry.name
        if column == 1:
            return entry.kind.label
        if column == 2:
            return entry.ext
        if column == 3:
            return _format_size(entry.size)
        if column == 4:
            return entry.source
        return ''


class MainFrame(wx.Frame):
    def __init__(self, parent=None, title='NeverEdit — Resource Browser'):
        super().__init__(parent, -1, title, size=(1120, 760))
        self.library = ResourceLibrary()
        self.prefs = Preferences.getPreferences()
        self.filter_text = self.prefs.values.get('LastResourceFilter', '') or ''
        self.source_filter = (
            self.prefs.values.get('LastSourceFilter') or 'module'
        ).casefold()
        self._visible_entries = []
        self._log_handler = None
        self._closing = False

        self._build_ui()
        self._install_logging()
        self.library.workspace.subscribe(self._on_workspace_event)
        self._update_edit_ui()
        self.runner = BackgroundRunner(self)
        # Filtering runs independently: typing in the search box must not
        # cancel an in-flight module open, parse or extraction.
        self.list_runner = BackgroundRunner(self, name='list')
        # Game data must not be cancelled by a parse submitted for the first
        # row: that left the library loaded but the viewer showing no textures.
        self.game_runner = BackgroundRunner(self, name='game')
        self.Bind(EVT_PROGRESS, self.on_progress)
        self.Bind(EVT_RESULT, self.on_result)

        self.SetDropTarget(ModuleDropTarget(self))
        self.resource_list.SetDropTarget(ModuleDropTarget(self))

        self._update_title()
        self._set_status('Drop a module here or use File > Open Module.')

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.CreateStatusBar(2)
        self.SetStatusWidths([-1, 260])
        self.progress = wx.Gauge(self.GetStatusBar(), -1, 100)
        self.Bind(wx.EVT_SIZE, self.on_size)
        self.Bind(wx.EVT_CLOSE, self.on_close)

        splitter = wx.SplitterWindow(self, -1)

        left = wx.Panel(splitter)
        self.search = wx.SearchCtrl(left, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText('Filter resources...')
        self.search.ShowCancelButton(True)
        self.search.SetValue(self.filter_text)
        self.Bind(wx.EVT_TEXT, self.on_search, self.search)
        self.Bind(wx.EVT_TEXT_ENTER, self.on_search, self.search)
        self.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.on_search, self.search)
        self.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.on_search_cancel, self.search)

        self.resource_list = ResourceListCtrl(
            left, is_dirty_cb=self.library.workspace.is_dirty,
        )
        self._filter_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_filter_timer, self._filter_timer)
        self.resource_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_entry_selected)
        self.resource_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_entry_activated)

        filter_sizer = wx.BoxSizer(wx.HORIZONTAL)
        filter_sizer.Add(self.search, 1, wx.EXPAND | wx.ALL, 4)
        self.source_choice = wx.Choice(
            left, -1, choices=[label for label, _ in SOURCE_FILTERS],
        )
        labels = [value for _, value in SOURCE_FILTERS]
        self.source_choice.SetSelection(
            labels.index(self.source_filter) if self.source_filter in labels else 3,
        )
        self.source_choice.Bind(wx.EVT_CHOICE, self.on_source_filter)
        filter_sizer.Add(self.source_choice, 0, wx.ALL, 4)

        left_sizer = wx.BoxSizer(wx.VERTICAL)
        left_sizer.Add(filter_sizer, 0, wx.EXPAND)
        left_sizer.Add(self.resource_list, 1, wx.EXPAND)
        left.SetSizer(left_sizer)

        right = wx.Panel(splitter)
        self.viewers = ViewerNotebook(
            right, strrefs=self.library.strrefs, resources=self.library,
        )
        self.viewers.Bind(
            wx.EVT_NOTEBOOK_PAGE_CHANGED,
            lambda event: (self._update_edit_ui(), event.Skip()),
        )
        right_sizer = wx.BoxSizer(wx.VERTICAL)
        right_sizer.Add(self.viewers, 1, wx.EXPAND)
        right.SetSizer(right_sizer)

        splitter.SplitVertically(left, right, 340)
        splitter.SetMinimumPaneSize(240)

        self.log_panel = LogPanel(self)
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(splitter, 1, wx.EXPAND)
        root.Add(self.log_panel, 0, wx.EXPAND | wx.TOP, 2)
        self.SetSizer(root)

        self._build_menu_bar()
        self._build_toolbar()
        self._layout_status_gauge()

    def _build_menu_bar(self):
        menubar = wx.MenuBar()

        # Bind by id (not by menu item) so the matching toolbar buttons use the
        # same handlers: EVT_TOOL and EVT_MENU share an event type in wxWidgets.
        file_menu = wx.Menu()
        self.Bind(wx.EVT_MENU, self.on_open, id=wx.ID_OPEN)
        file_menu.Append(wx.ID_OPEN, 'Open Module...\tCtrl+O')
        self.recent_menu = wx.Menu()
        file_menu.AppendSubMenu(self.recent_menu, 'Open Recent')
        file_menu.AppendSeparator()

        self.Bind(wx.EVT_MENU, self.on_save, id=wx.ID_SAVE)
        self.save_menu_item = file_menu.Append(wx.ID_SAVE, 'Save\tCtrl+S')
        self.Bind(wx.EVT_MENU, self.on_save_as, id=wx.ID_SAVEAS)
        self.save_as_menu_item = file_menu.Append(wx.ID_SAVEAS, 'Save As...\tCtrl+Shift+S')
        self.revert_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_revert_resource, id=self.revert_menu_id)
        self.revert_menu_item = file_menu.Append(self.revert_menu_id, 'Revert Resource')
        file_menu.AppendSeparator()

        self.extract_selected_menu_id = wx.NewIdRef()
        self.extract_all_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_extract_selected, id=self.extract_selected_menu_id)
        file_menu.Append(self.extract_selected_menu_id, 'Extract Selected...\tCtrl+E')
        self.Bind(wx.EVT_MENU, self.on_extract_all, id=self.extract_all_menu_id)
        file_menu.Append(self.extract_all_menu_id, 'Extract All...')
        file_menu.AppendSeparator()
        self.Bind(wx.EVT_MENU, self.on_preferences, id=wx.ID_PREFERENCES)
        file_menu.Append(wx.ID_PREFERENCES, 'Preferences...')
        self.Bind(wx.EVT_MENU, self.on_exit, id=wx.ID_EXIT)
        file_menu.Append(wx.ID_EXIT, 'Quit\tCtrl+Q')

        edit_menu = wx.Menu()
        self.Bind(wx.EVT_MENU, self.on_undo, id=wx.ID_UNDO)
        self.undo_menu_item = edit_menu.Append(wx.ID_UNDO, 'Undo\tCtrl+Z')
        self.Bind(wx.EVT_MENU, self.on_redo, id=wx.ID_REDO)
        self.redo_menu_item = edit_menu.Append(wx.ID_REDO, 'Redo\tCtrl+Shift+Z')

        nwn_menu = wx.Menu()
        self.attach_game_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_attach_game, id=self.attach_game_menu_id)
        nwn_menu.Append(self.attach_game_menu_id, 'Attach NWN Data...')

        view_menu = wx.Menu()
        self.log_menu_item = view_menu.AppendCheckItem(wx.NewIdRef(), 'Show Log')
        self.log_menu_item.Check(True)
        self.Bind(wx.EVT_MENU, self.on_toggle_log, id=self.log_menu_item.GetId())
        clear_log_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_clear_log, id=clear_log_id)
        view_menu.Append(clear_log_id, 'Clear Log')

        help_menu = wx.Menu()
        self.Bind(wx.EVT_MENU, self.on_about, id=wx.ID_ABOUT)
        help_menu.Append(wx.ID_ABOUT, 'About NeverEdit')

        menubar.Append(file_menu, '&File')
        menubar.Append(edit_menu, '&Edit')
        menubar.Append(nwn_menu, '&NWN')
        menubar.Append(view_menu, '&View')
        menubar.Append(help_menu, '&Help')
        self.SetMenuBar(menubar)
        self._rebuild_recent_menu()

    def _build_toolbar(self):
        toolbar = self.CreateToolBar(wx.TB_HORIZONTAL | wx.TB_TEXT)
        toolbar.AddTool(
            wx.ID_OPEN, 'Open',
            wx.ArtProvider.GetBitmap(wx.ART_FILE_OPEN, wx.ART_TOOLBAR),
        )
        toolbar.AddTool(
            wx.ID_SAVE, 'Save',
            wx.ArtProvider.GetBitmap(wx.ART_FILE_SAVE, wx.ART_TOOLBAR),
        )
        toolbar.AddSeparator()
        # Reuse the menu id so the single EVT_MENU binding handles both.
        self.extract_all_tool_id = self.extract_all_menu_id
        toolbar.AddTool(
            self.extract_all_tool_id, 'Extract All',
            wx.ArtProvider.GetBitmap(wx.ART_FILE_SAVE_AS, wx.ART_TOOLBAR),
        )
        toolbar.AddSeparator()
        toolbar.AddTool(
            wx.ID_PREFERENCES, 'Preferences',
            wx.ArtProvider.GetBitmap(wx.ART_INFORMATION, wx.ART_TOOLBAR),
        )
        toolbar.Realize()

    def _install_logging(self):
        self._log_handler = WxLogHandler(self.log_panel)
        for name in LOG_LOGGERS:
            logging.getLogger(name).addHandler(self._log_handler)

    def _rebuild_recent_menu(self):
        while self.recent_menu.GetMenuItemCount():
            self.recent_menu.DestroyItem(self.recent_menu.FindItemByPosition(0))
        recent = self.prefs.values.get('RecentModules') or []
        if not recent:
            item = self.recent_menu.Append(wx.ID_ANY, '(none)')
            item.Enable(False)
            return
        for path in recent[:8]:
            item = self.recent_menu.Append(wx.ID_ANY, path)
            self.Bind(wx.EVT_MENU, lambda event, p=path: self.open_module(p), item)

    # ------------------------------------------------------------------
    # Resource actions
    # ------------------------------------------------------------------
    def open_module(self, path):
        if not self._confirm_discard_dirty():
            return
        self.progress.SetValue(0)
        self._set_status('Opening ' + os.path.basename(str(path)) + '...')

        def work(cancel):
            entries = self.library.open_archive(path, clear_workspace=False)
            return {'kind': 'open', 'path': os.path.abspath(str(path)), 'count': len(entries)}

        self.runner.submit(work)

    def _attach_game(self, nwn_dir):
        self.progress.SetValue(0)
        self._set_status('Scanning NWN data...')

        def work(cancel):
            entries = self.library.attach_game(nwn_dir)
            return {'kind': 'game', 'count': len(entries)}

        self.game_runner.submit(work)

    def _auto_attach_game(self):
        """Load the configured install so maps get textures and strrefs."""
        nwn_dir = configured_nwn_dir()
        if not nwn_dir:
            self._set_status(
                'NWN data not found; showing base tile colours '
                '(set the path in Preferences)',
            )
            return False
        self._attach_game(nwn_dir)
        return True

    def _request_filter(self, select_first=False):
        """Filter resources on the list runner, never on the GUI thread."""
        filter_text = self.filter_text
        source = self.source_filter

        def work(cancel):
            entries = self.library.list_entries(filter_text, source=source)
            return {
                'kind': 'list',
                'entries': entries,
                'select_first': select_first,
            }

        self._set_status('Filtering resources...', 1)
        self.list_runner.submit(work)

    def _apply_list(self, entries, select_first=False):
        self._visible_entries = list(entries)
        self.resource_list.SetEntries(self._visible_entries)
        self._set_status('{} resources'.format(len(self._visible_entries)), 1)
        if select_first and self._visible_entries:
            self._select_entry_row(0)

    def _populate_list(self):
        self._request_filter()

    def _schedule_filter(self, delay=150):
        if self._filter_timer.IsRunning():
            self._filter_timer.Stop()
        self._filter_timer.Start(delay, oneShot=True)

    def _select_entry_row(self, row):
        if row < 0 or row >= len(self._visible_entries):
            return
        entry = self._visible_entries[row]
        if self.viewers.current_entry == entry:
            return

        self.progress.SetValue(0)

        def work(cancel):
            parsed = self.library.parse_entry(entry)
            return {'kind': 'parse', 'entry': entry, 'parsed': parsed}

        self.runner.submit(work)

    def _on_game_ready(self, result):
        """Refresh dependent views once the install is really attached."""
        if self.library.manager is None:
            self._set_status(
                'NWN data not available; showing base tile colours',
            )
            return
        self.viewers.set_strrefs(self.library.strrefs)
        self._populate_list()
        self._set_status(
            'NWN data attached ({} resources)'.format(result.get('count', 0)),
        )
        # The map for the first row may have been built before textures were
        # available, so re-read the current resource with the attached data.
        self._reload_current_entry()

    def _reload_current_entry(self):
        """Re-read the selected resource after game data has been attached."""
        entry = self.viewers.current_entry
        if entry is None and self._visible_entries:
            entry = self._visible_entries[0]
        if entry is None:
            return

        def work(cancel):
            parsed = self.library.parse_entry(entry)
            return {'kind': 'parse', 'entry': entry, 'parsed': parsed}

        self.runner.submit(work)

    def _extract(self, entries):
        if not entries:
            wx.MessageBox('No resources to extract.', 'Extract', wx.OK | wx.ICON_INFORMATION, self)
            return
        default_dir = (self.prefs.values.get('ExtractDir')
                       or os.path.dirname(self.library.archive_path or '')
                       or os.getcwd())
        dialog = wx.DirDialog(
            self, 'Choose extraction folder', defaultPath=default_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        outdir = dialog.GetPath()
        dialog.Destroy()

        self.prefs['ExtractDir'] = outdir
        self.prefs.save()
        runner = self.runner

        def work(cancel):
            def progress(current, total, entry):
                runner.report(current, total, 'Extracting ' + entry.name)
            paths = extract_entries(
                self.library, entries, outdir,
                progress_cb=progress, cancel_event=cancel,
            )
            return {'kind': 'extract', 'paths': paths}

        self.progress.SetValue(0)
        self.runner.submit(work)

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
    def on_open(self, event):
        dialog = wx.FileDialog(
            self, 'Open module',
            defaultDir=self.prefs.values.get('LastModuleDir') or '',
            wildcard=MODULE_WILDCARD,
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dialog.ShowModal() == wx.ID_OK:
            self.open_module(dialog.GetPath())
        dialog.Destroy()

    def on_search(self, event):
        self.filter_text = self.search.GetValue()
        self._schedule_filter()

    def on_search_cancel(self, event):
        self.search.SetValue('')
        self.on_search(event)

    def on_source_filter(self, event):
        index = self.source_choice.GetSelection()
        labels = [value for _, value in SOURCE_FILTERS]
        self.source_filter = labels[index] if 0 <= index < len(labels) else ''
        self._schedule_filter()

    def on_filter_timer(self, event):
        self.prefs['LastResourceFilter'] = self.filter_text
        self.prefs['LastSourceFilter'] = self.source_filter
        self.prefs.save()
        self._request_filter()

    def on_entry_selected(self, event):
        self._select_entry_row(event.GetIndex())

    def on_entry_activated(self, event):
        self._select_entry_row(event.GetIndex())

    def on_extract_selected(self, event):
        entries = []
        row = self.resource_list.GetNextItem(-1, wx.LIST_NEXT_SELECTED)
        while row != -1:
            if row < len(self._visible_entries):
                entries.append(self._visible_entries[row])
            row = self.resource_list.GetNextItem(row, wx.LIST_NEXT_SELECTED)
        if not entries:
            wx.MessageBox('Select at least one resource first.', 'Extract',
                          wx.OK | wx.ICON_INFORMATION, self)
            return
        self._extract(entries)

    def on_extract_all(self, event):
        self._extract(list(self._visible_entries))

    def on_attach_game(self, event):
        path = self.prefs.values.get('NWNAppDir') or ''
        dialog = wx.DirDialog(
            self, 'Select the NWN data directory', defaultPath=path,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        path = dialog.GetPath()
        dialog.Destroy()
        self.prefs['NWNAppDir'] = path
        self.prefs.save()
        self._attach_game(path)

    def on_preferences(self, event):
        dialog = PreferencesDialog(self, self.prefs)
        if dialog.ShowModal() == wx.ID_OK:
            nwn_dir = self.prefs.values.get('NWNAppDir')
            if find_nwn_key(nwn_dir):
                self._attach_game(nwn_dir)
        dialog.Destroy()

    def on_toggle_log(self, event):
        self.log_panel.Show(self.log_menu_item.IsChecked())
        self.Layout()

    def on_clear_log(self, event):
        self.log_panel.Clear()

    def on_about(self, event):
        wx.MessageBox(
            'NeverEdit Modern\n\nA thin resource browser built on the ported '
            'neveredit file-format core.\n3D/audio/script editing is not included.',
            'About NeverEdit', wx.OK | wx.ICON_INFORMATION, self,
        )

    def on_exit(self, event):
        self.Close()

    def on_unsupported_drop(self, filenames):
        self._set_status(
            'Unsupported drop. Expected: ' + supported_extensions_label(),
        )

    def on_progress(self, event):
        data = event.data or {}
        generation = data.get('generation')
        if generation is not None and generation != self.runner.generation:
            return
        current = data.get('current', 0)
        total = data.get('total', 0)
        percent = int((current / total) * 100) if total else 0
        self.progress.SetValue(max(0, min(100, percent)))
        message = data.get('message')
        if message:
            self._set_status(str(message))

    def on_result(self, event):
        payload = event.data or {}
        runner_name = payload.get('runner') or 'main'
        runner = {
            'main': self.runner,
            'list': self.list_runner,
            'game': self.game_runner,
        }.get(runner_name, self.runner)
        generation = payload.get('generation')
        if generation is not None and generation != runner.generation:
            return
        if not payload.get('ok'):
            if runner_name == 'list':
                self._set_status(payload.get('error', 'Unknown error'), 1)
            elif runner_name == 'game':
                self._set_status(payload.get('error', 'Unknown error'))
            else:
                self._set_status(payload.get('error', 'Unknown error'))
                self.viewers.clear()
            return

        result = payload.get('result') or {}
        if runner_name == 'list':
            self._apply_list(
                result.get('entries') or [], bool(result.get('select_first')),
            )
            return
        if runner_name == 'game':
            self._on_game_ready(result)
            return
        kind = result.get('kind')

        if kind == 'open':
            self.library.workspace.clear()
            path = result['path']
            self.prefs['LastModuleDir'] = os.path.dirname(path)
            recent = [p for p in (self.prefs.values.get('RecentModules') or [])
                      if os.path.normcase(p) != os.path.normcase(path)]
            recent.insert(0, path)
            self.prefs['RecentModules'] = recent[:8]
            self.prefs.save()
            self._rebuild_recent_menu()
            self._update_title(path)
            self.viewers.set_strrefs(self.library.strrefs)
            self._set_status(
                'Opened {} ({} resources)'.format(os.path.basename(path), result['count']),
            )
            # The first row is selected when filtering finishes, so an
            # async list does not try to parse from an empty model.
            self._request_filter(select_first=True)
            # Attaching game data then rebuilds the viewer with textures.
            if self.library.manager is None:
                self._auto_attach_game()

        elif kind == 'parse':
            self.viewers.set_strrefs(self.library.strrefs)
            self.viewers.show_entry(result['entry'], result['parsed'])
            self._update_edit_ui()
            self._set_status('Viewing ' + result['entry'].name)

        elif kind == 'save':
            saved_path = result['path']
            payload = result.get('payload') or {}
            in_place = result.get('in_place', True)
            if in_place:
                self.library.workspace.mark_saved(payload)
            self.progress.SetValue(100)
            self._update_edit_ui()
            self.resource_list.Refresh()
            self._set_status('Saved ' + os.path.basename(saved_path))

        elif kind == 'extract':
            count = len(result['paths'])
            self.progress.SetValue(100)
            wx.MessageBox(
                'Extracted {} resource(s).'.format(count), 'Extract',
                wx.OK | wx.ICON_INFORMATION, self,
            )
            self._set_status('Extracted {} resource(s).'.format(count))

    def on_size(self, event):
        self._layout_status_gauge()
        event.Skip()

    def on_close(self, event):
        if self._closing:
            return
        if event.CanVeto() and not self._confirm_discard_dirty():
            event.Veto()
            return
        self._closing = True
        self.library.workspace.unsubscribe(self._on_workspace_event)
        self.runner.shutdown()
        self.list_runner.shutdown()
        self.game_runner.shutdown()
        self.library.close()
        if self._log_handler is not None:
            for name in LOG_LOGGERS:
                logging.getLogger(name).removeHandler(self._log_handler)
            self._log_handler = None
        self.Destroy()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _layout_status_gauge(self):
        rect = self.GetStatusBar().GetFieldRect(1)
        self.progress.SetRect(wx.Rect(rect.x + 2, rect.y + 2, rect.width - 4, rect.height - 4))

    def _set_status(self, message, field=0):
        self.GetStatusBar().SetStatusText(str(message), field)

    def _update_title(self, path=None):
        path = path or (self.library.archive_path or '')
        name = os.path.basename(path) if path else 'No module'
        suffix = ' *' if self.library.workspace.has_dirty() else ''
        self.SetTitle('NeverEdit — ' + name + suffix)

    # ------------------------------------------------------------------
    # Editing, Undo/Redo, and Save handlers
    # ------------------------------------------------------------------
    def _on_workspace_event(self, event):
        self._update_edit_ui()
        if event.kind in ('dirty_changed', 'saved', 'reverted', 'cleared'):
            self.resource_list.Refresh()

    def _update_edit_ui(self):
        ws = self.library.workspace
        has_archive = self.library.erf is not None
        has_dirty = ws.has_dirty()

        self.save_menu_item.Enable(has_archive and has_dirty)
        self.save_as_menu_item.Enable(has_archive)
        toolbar = self.GetToolBar()
        if toolbar is not None:
            toolbar.EnableTool(wx.ID_SAVE, has_archive and has_dirty)

        entry = self.viewers.current_entry
        doc = ws.get_document(entry.key) if entry is not None else None
        self.revert_menu_item.Enable(doc is not None and doc.is_dirty)

        active_keys = self.viewers.active_editable_keys()
        _undo_key, undo_cmd = ws.peek_undo(active_keys)
        if undo_cmd is not None:
            self.undo_menu_item.SetItemLabel('Undo {}\tCtrl+Z'.format(undo_cmd.label))
            self.undo_menu_item.Enable(True)
        else:
            self.undo_menu_item.SetItemLabel('Undo\tCtrl+Z')
            self.undo_menu_item.Enable(False)

        _redo_key, redo_cmd = ws.peek_redo(active_keys)
        if redo_cmd is not None:
            self.redo_menu_item.SetItemLabel('Redo {}\tCtrl+Shift+Z'.format(redo_cmd.label))
            self.redo_menu_item.Enable(True)
        else:
            self.redo_menu_item.SetItemLabel('Redo\tCtrl+Shift+Z')
            self.redo_menu_item.Enable(False)

        self._update_title()

    def _confirm_discard_dirty(self):
        """Return True if it is safe to proceed (no dirty docs, saved, or discarded)."""
        if not self.library.workspace.has_dirty():
            return True
        dlg = wx.MessageDialog(
            self,
            'There are unsaved changes in the current module. Save before continuing?',
            'Unsaved Changes',
            wx.YES_NO | wx.CANCEL | wx.YES_DEFAULT | wx.ICON_WARNING,
        )
        dlg.SetYesNoCancelLabels('Save', "Don't Save", 'Cancel')
        choice = dlg.ShowModal()
        dlg.Destroy()
        if choice == wx.ID_CANCEL:
            return False
        if choice == wx.ID_YES:
            payload = self.library.workspace.collect_save_payload()
            try:
                self.library.save_archive(overrides=payload)
                self.library.workspace.mark_saved(payload)
            except Exception as exc:
                wx.MessageBox(
                    'Failed to save archive:\n{}'.format(exc),
                    'Save Error', wx.OK | wx.ICON_ERROR, self,
                )
                return False
        return True

    def _submit_save(self, target_path=None):
        if self.library.erf is None:
            return
        try:
            payload = self.library.workspace.collect_save_payload()
        except Exception as exc:
            wx.MessageBox(
                'Failed to serialize edited resources:\n{}'.format(exc),
                'Save Error', wx.OK | wx.ICON_ERROR, self,
            )
            return

        in_place = (
            target_path is None
            or os.path.abspath(target_path) == os.path.abspath(self.library.archive_path)
        )
        runner = self.runner
        self.progress.SetValue(0)
        self._set_status('Saving archive...')

        def work(cancel):
            def progress(current, total):
                runner.report(current, total, 'Saving archive...')
            dest = self.library.save_archive(
                target_path=target_path,
                overrides=payload,
                progress_cb=progress,
            )
            return {
                'kind': 'save',
                'path': dest,
                'payload': payload,
                'in_place': in_place,
            }

        self.runner.submit(work)

    def on_save(self, event):
        if self.library.erf is None or not self.library.workspace.has_dirty():
            return
        self._submit_save(target_path=None)

    def on_save_as(self, event):
        if self.library.erf is None:
            return
        default_dir = os.path.dirname(self.library.archive_path or '') or os.getcwd()
        default_file = os.path.basename(self.library.archive_path or 'module.mod')
        dialog = wx.FileDialog(
            self, 'Save module as',
            defaultDir=default_dir,
            defaultFile=default_file,
            wildcard=MODULE_WILDCARD,
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dialog.ShowModal() == wx.ID_OK:
            self._submit_save(target_path=dialog.GetPath())
        dialog.Destroy()

    def on_revert_resource(self, event):
        entry = self.viewers.current_entry
        if entry is None:
            return
        if self.library.workspace.revert_document(entry.key):
            self._set_status('Reverted ' + entry.name)

    def on_undo(self, event):
        keys = self.viewers.active_editable_keys()
        if not keys:
            return
        cmd = self.library.workspace.undo_any(keys)
        if cmd is not None:
            self._set_status('Undid ' + cmd.label)

    def on_redo(self, event):
        keys = self.viewers.active_editable_keys()
        if not keys:
            return
        cmd = self.library.workspace.redo_any(keys)
        if cmd is not None:
            self._set_status('Redid ' + cmd.label)
