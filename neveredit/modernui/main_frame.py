"""Main window for the modern neveredit resource browser."""

import logging
import os

import wx

from neveredit.edit import (
    CREATABLE_RESOURCE_TYPES,
    EXT_TO_GIT_LIST,
    ResizeAreaCommand,
    add_area_to_module,
    compile_all_scripts,
    create_new_module_file,
    create_template_resource,
    export_entries_to_erf,
    import_erf_into_workspace,
    update_blueprint_instances,
    validate_resref,
)
from neveredit.edit.dir_module import export_module_to_directory, pack_directory_to_module
from neveredit.edit.module_builder import build_module_report, launch_test_module
from neveredit.edit.module_factory import DEFAULT_RESREF_FOR_EXT, default_resref_for_type
from neveredit.util import Preferences
from neveredit.util.nwn_paths import configured_nwn_dir, find_nwn_key

from .archive import supported_extensions_label
from .area_contents_model import AreaObjectRef, extract_area_contents
from .area_wizard_dialog import AreaWizardDialog, ResizeAreaDialog
from .document_tabs import DocumentTabsPanel
from .drop_target import ModuleDropTarget
from .extraction import extract_entries
from .find_in_module import FindInModuleDialog
from .log_panel import LogPanel, WxLogHandler
from .module_maintenance_dialogs import FindReferencesDialog, OrphanResourcesDialog
from .module_props_dialog import ModulePropertiesDialog
from .prefs_dialog import PreferencesDialog
from .area_loader import is_area_entry, prepare_area_payload
from .creature_loader import is_creature_entry, prepare_creature_payload
from .progress import BackgroundRunner, EVT_PROGRESS, EVT_RESULT
from .resource_model import ResourceLibrary
from .script_wizard import ScriptWizardDialog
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
HAK_WILDCARD = 'NWN HAK archives (*.hak)|*.hak|All files|*.*'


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


def format_window_title(
    archive_path,
    active_entry=None,
    archive_kind=None,
    has_dirty=False,
    active_dirty=False,
):
    """Build the main window title showing module and active resource."""
    name = os.path.basename(archive_path) if archive_path else 'No module'
    badge = ' [{}]'.format(archive_kind) if archive_kind == 'HAK' else ''
    mod_suffix = ' *' if has_dirty else ''
    entry_name = getattr(active_entry, 'name', None) if active_entry is not None else None
    if entry_name:
        file_suffix = ' *' if active_dirty else ''
        file_part = ' — ' + entry_name + file_suffix
    else:
        file_part = ''
    return 'NeverEdit — ' + name + badge + mod_suffix + file_part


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
        self._pending_focus_ref = None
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
        # Area loading (ARE/GIT + tileset + MDL/texture preloading) runs on its
        # own runner so rapid area switching cancels stale loads without
        # cancelling module/game-data tasks.
        self.area_runner = BackgroundRunner(self, name='area')
        # Creature loading (UTC/BIC + 2DA tables + portrait + 3D model/PLT
        # preloading) runs on its own runner for the same reason.
        self.creature_runner = BackgroundRunner(self, name='creature')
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
        self.CreateStatusBar(3)
        self.SetStatusWidths([220, -1, 260])
        self.progress = wx.Gauge(self.GetStatusBar(), -1, 100)
        self.Bind(wx.EVT_SIZE, self.on_size)
        self.Bind(wx.EVT_CLOSE, self.on_close)

        splitter = wx.SplitterWindow(self, -1)

        left = wx.Panel(splitter)
        left_nb = wx.Notebook(left, -1)
        self.left_nb = left_nb

        # Tab 1: All Resources (existing virtual list + search + source filter)
        res_tab = wx.Panel(left_nb)
        self.search = wx.SearchCtrl(res_tab, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText('Filter resources...')
        self.search.ShowCancelButton(True)
        self.search.SetValue(self.filter_text)
        self.Bind(wx.EVT_TEXT, self.on_search, self.search)
        self.Bind(wx.EVT_TEXT_ENTER, self.on_search, self.search)
        self.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.on_search, self.search)
        self.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.on_search_cancel, self.search)

        self.resource_list = ResourceListCtrl(
            res_tab, is_dirty_cb=self.library.workspace.is_dirty,
        )
        self._filter_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_filter_timer, self._filter_timer)
        self.resource_list.Bind(wx.EVT_RIGHT_DOWN, self._on_resource_list_right_down)
        self.resource_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_entry_selected)
        self.resource_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_entry_activated)
        self.resource_list.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self.on_entry_right_click)

        filter_sizer = wx.BoxSizer(wx.HORIZONTAL)
        filter_sizer.Add(self.search, 1, wx.EXPAND | wx.ALL, 4)
        self.source_choice = wx.Choice(
            res_tab, -1, choices=[label for label, _ in SOURCE_FILTERS],
        )
        labels = [value for _, value in SOURCE_FILTERS]
        self.source_choice.SetSelection(
            labels.index(self.source_filter) if self.source_filter in labels else 3,
        )
        self.source_choice.Bind(wx.EVT_CHOICE, self.on_source_filter)
        filter_sizer.Add(self.source_choice, 0, wx.ALL, 4)

        self.add_haks_link = wx.Button(res_tab, -1, 'Add HAKs')
        self.add_haks_link.Bind(
            wx.EVT_BUTTON,
            lambda evt: self.on_module_properties(evt, initial_tab='Custom Content'),
        )
        self.add_haks_link.Show(self.source_filter == 'hak')
        self._res_tab = res_tab

        res_tab_sizer = wx.BoxSizer(wx.VERTICAL)
        res_tab_sizer.Add(filter_sizer, 0, wx.EXPAND)
        res_tab_sizer.Add(self.resource_list, 1, wx.EXPAND)
        res_tab_sizer.Add(self.add_haks_link, 0, wx.ALIGN_LEFT | wx.ALL, 6)
        res_tab.SetSizer(res_tab_sizer)

        # Tab 2: Aurora-style Module Tree
        tree_tab = wx.Panel(left_nb)
        self._tree_tab = tree_tab
        self.module_tree = wx.TreeCtrl(
            tree_tab, -1, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT,
        )
        self.module_tree.Bind(wx.EVT_RIGHT_DOWN, self._on_module_tree_right_down)
        self.module_tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_module_tree_select)
        self.module_tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self._on_module_tree_activated)
        self.module_tree.Bind(wx.EVT_TREE_ITEM_EXPANDING, self._on_module_tree_expanding)
        self.module_tree.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self._on_module_tree_right_click)
        tree_tab_sizer = wx.BoxSizer(wx.VERTICAL)
        tree_tab_sizer.Add(self.module_tree, 1, wx.EXPAND)
        tree_tab.SetSizer(tree_tab_sizer)

        # Tab 3: Active Area Contents tree
        area_tab = wx.Panel(left_nb)
        self.area_tree_label = wx.StaticText(area_tab, -1, 'Area: (none)')
        self.area_tree_label.SetFont(self.area_tree_label.GetFont().Bold())
        self.area_tree = wx.TreeCtrl(
            area_tab, -1, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT,
        )
        self.area_tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_area_tree_select)
        self.area_tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self._on_area_tree_activated)
        self.area_tree.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self._on_area_tree_right_click)
        area_tab_sizer = wx.BoxSizer(wx.VERTICAL)
        area_tab_sizer.Add(self.area_tree_label, 0, wx.EXPAND | wx.ALL, 6)
        area_tab_sizer.Add(self.area_tree, 1, wx.EXPAND)
        area_tab.SetSizer(area_tab_sizer)

        left_nb.AddPage(tree_tab, 'Module Tree')
        left_nb.AddPage(area_tab, 'Area')
        left_nb.AddPage(res_tab, 'All Resources')

        left_sizer = wx.BoxSizer(wx.VERTICAL)
        left_sizer.Add(left_nb, 1, wx.EXPAND)
        left.SetSizer(left_sizer)

        right = wx.Panel(splitter)
        self.doc_tabs = DocumentTabsPanel(
            right, strrefs=self.library.strrefs, resources=self.library,
            on_open_resource=self._open_resource_entry,
            on_active_changed=self._on_active_document_changed,
        )
        self.doc_tabs.refresh_tab_titles(self.library.workspace.is_dirty)
        right_sizer = wx.BoxSizer(wx.VERTICAL)
        right_sizer.Add(self.doc_tabs, 1, wx.EXPAND)
        right.SetSizer(right_sizer)

        splitter.SplitVertically(left, right, 340)
        splitter.SetMinimumPaneSize(240)

        self.log_panel = LogPanel(self)
        self.log_panel.Hide()
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(splitter, 1, wx.EXPAND)
        root.Add(self.log_panel, 0, wx.EXPAND | wx.TOP, 2)
        self.SetSizer(root)

        self._build_menu_bar()
        self._build_toolbar()
        self._layout_status_gauge()

    @property
    def viewers(self):
        return self.doc_tabs.active_notebook

    def _on_active_document_changed(self):
        if getattr(self, '_closing', False):
            return
        if hasattr(self, 'save_menu_item'):
            self._update_edit_ui()
        else:
            self._update_title()
        if hasattr(self, 'area_tree'):
            self._refresh_area_tab()

    def _build_menu_bar(self):
        menubar = wx.MenuBar()

        # Bind by id (not by menu item) so the matching toolbar buttons use the
        # same handlers: EVT_TOOL and EVT_MENU share an event type in wxWidgets.
        file_menu = wx.Menu()
        self.Bind(wx.EVT_MENU, self.on_new_module, id=wx.ID_NEW)
        file_menu.Append(wx.ID_NEW, 'New Module...\tCtrl+N')
        self.new_hak_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_new_hak, id=self.new_hak_menu_id)
        file_menu.Append(self.new_hak_menu_id, 'New HAK...')
        new_res_submenu = wx.Menu()
        for ext, label in CREATABLE_RESOURCE_TYPES:
            sub_item = new_res_submenu.Append(wx.ID_ANY, label)
            self.Bind(
                wx.EVT_MENU,
                lambda _e, x=ext: self.on_new_resource(None, initial_ext=x),
                sub_item,
            )
        self.file_new_resource_submenu_item = file_menu.AppendSubMenu(
            new_res_submenu, 'New Resource',
        )
        self.Bind(wx.EVT_MENU, self.on_open, id=wx.ID_OPEN)
        file_menu.Append(wx.ID_OPEN, 'Open Module / Archive...\tCtrl+O')
        self.open_hak_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_open_hak, id=self.open_hak_menu_id)
        file_menu.Append(self.open_hak_menu_id, 'Open HAK...')
        self.switch_archive_menu = wx.Menu()
        file_menu.AppendSubMenu(self.switch_archive_menu, 'Switch Archive (MOD / HAK)')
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

        self.import_erf_menu_id = wx.NewIdRef()
        self.import_model_menu_id = wx.NewIdRef()
        self.export_erf_menu_id = wx.NewIdRef()
        self.add_files_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_add_files_to_archive, id=self.add_files_menu_id)
        self.add_files_menu_item = file_menu.Append(self.add_files_menu_id, 'Add Files to Archive...')
        self.Bind(wx.EVT_MENU, self.on_import_erf, id=self.import_erf_menu_id)
        self.import_erf_menu_item = file_menu.Append(self.import_erf_menu_id, 'Import ERF...')
        self.Bind(wx.EVT_MENU, self.on_import_model, id=self.import_model_menu_id)
        self.import_model_menu_item = file_menu.Append(self.import_model_menu_id, 'Import Model (.mdl)...')
        self.Bind(wx.EVT_MENU, self.on_export_erf, id=self.export_erf_menu_id)
        self.export_erf_menu_item = file_menu.Append(self.export_erf_menu_id, 'Export Selected to ERF...')
        self.export_dir_menu_id = wx.NewIdRef()
        self.pack_dir_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_export_dir, id=self.export_dir_menu_id)
        self.Bind(wx.EVT_MENU, self.on_pack_dir, id=self.pack_dir_menu_id)
        self.export_dir_menu_item = file_menu.Append(self.export_dir_menu_id, 'Export Module to Folder (Git Mode)...')
        file_menu.Append(self.pack_dir_menu_id, 'Pack Folder to Module (.mod)...')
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
        edit_menu.AppendSeparator()
        self.find_in_mod_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_find_in_module, id=self.find_in_mod_id)
        self.find_in_mod_item = edit_menu.Append(self.find_in_mod_id, 'Find in Module...\tCtrl+Shift+F')

        module_menu = wx.Menu()
        self.module_props_menu_id = wx.NewIdRef()
        self.add_haks_menu_id = wx.NewIdRef()
        self.new_area_menu_id = wx.NewIdRef()
        self.resize_area_menu_id = wx.NewIdRef()
        self.new_resource_menu_id = wx.NewIdRef()
        self.open_in_new_tab_menu_id = wx.NewIdRef()
        self.dup_resource_menu_id = wx.NewIdRef()
        self.dup_area_menu_id = wx.NewIdRef()
        self.rename_resource_menu_id = wx.NewIdRef()
        self.del_resource_menu_id = wx.NewIdRef()
        self.sync_bp_menu_id = wx.NewIdRef()
        self.compile_all_menu_id = wx.NewIdRef()
        self.script_wiz_menu_id = wx.NewIdRef()
        self.build_mod_menu_id = wx.NewIdRef()
        self.test_mod_menu_id = wx.NewIdRef()
        self.find_refs_menu_id = wx.NewIdRef()
        self.find_orphans_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_module_properties, id=self.module_props_menu_id)
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_module_properties(evt, initial_tab='Custom Content'),
            id=self.add_haks_menu_id,
        )
        self.Bind(wx.EVT_MENU, self.on_new_area, id=self.new_area_menu_id)
        self.Bind(wx.EVT_MENU, self.on_resize_area, id=self.resize_area_menu_id)
        self.Bind(wx.EVT_MENU, self.on_new_resource, id=self.new_resource_menu_id)
        self.Bind(wx.EVT_MENU, self.on_open_in_new_tab, id=self.open_in_new_tab_menu_id)
        self.Bind(wx.EVT_MENU, self.on_duplicate_resource, id=self.dup_resource_menu_id)
        self.Bind(wx.EVT_MENU, self.on_duplicate_area, id=self.dup_area_menu_id)
        self.Bind(wx.EVT_MENU, self.on_rename_resource, id=self.rename_resource_menu_id)
        self.Bind(wx.EVT_MENU, self.on_delete_resource, id=self.del_resource_menu_id)
        self.Bind(wx.EVT_MENU, self.on_update_blueprint_instances, id=self.sync_bp_menu_id)
        self.Bind(wx.EVT_MENU, self.on_compile_all_scripts, id=self.compile_all_menu_id)
        self.Bind(wx.EVT_MENU, self.on_script_wizard, id=self.script_wiz_menu_id)
        self.Bind(wx.EVT_MENU, self.on_find_references, id=self.find_refs_menu_id)
        self.Bind(wx.EVT_MENU, self.on_find_orphans, id=self.find_orphans_menu_id)
        self.Bind(wx.EVT_MENU, self.on_build_module, id=self.build_mod_menu_id)
        self.Bind(wx.EVT_MENU, self.on_test_module, id=self.test_mod_menu_id)
        self.module_props_menu_item = module_menu.Append(self.module_props_menu_id, 'Module Properties...')
        self.add_haks_menu_item = module_menu.Append(self.add_haks_menu_id, 'Add HAKs...')
        module_menu.AppendSeparator()
        self.new_area_menu_item = module_menu.Append(self.new_area_menu_id, 'New Area...')
        self.resize_area_menu_item = module_menu.Append(self.resize_area_menu_id, 'Resize Area...')
        module_menu.AppendSeparator()
        self.new_resource_menu_item = module_menu.Append(self.new_resource_menu_id, 'New Resource...')
        self.dup_resource_menu_item = module_menu.Append(self.dup_resource_menu_id, 'Duplicate Resource...')
        self.rename_resource_menu_item = module_menu.Append(self.rename_resource_menu_id, 'Rename Resource...')
        self.del_resource_menu_item = module_menu.Append(self.del_resource_menu_id, 'Delete Resource')
        self.sync_bp_menu_item = module_menu.Append(self.sync_bp_menu_id, 'Update Instances from Blueprint')
        module_menu.AppendSeparator()
        self.compile_all_menu_item = module_menu.Append(self.compile_all_menu_id, 'Compile All Scripts\tCtrl+Shift+B')
        self.script_wiz_menu_item = module_menu.Append(self.script_wiz_menu_id, 'Script Wizard...')
        self.module_wiz_menu_id = wx.NewIdRef()
        self.plot_wiz_menu_id = wx.NewIdRef()
        self.item_wiz_menu_id = wx.NewIdRef()
        self.creature_wiz_menu_id = wx.NewIdRef()
        self.transition_wiz_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_module_wizard, id=self.module_wiz_menu_id)
        self.Bind(wx.EVT_MENU, self.on_plot_wizard, id=self.plot_wiz_menu_id)
        self.Bind(wx.EVT_MENU, self.on_item_wizard, id=self.item_wiz_menu_id)
        self.Bind(wx.EVT_MENU, self.on_creature_wizard, id=self.creature_wiz_menu_id)
        self.Bind(wx.EVT_MENU, self.on_area_transition_wizard, id=self.transition_wiz_menu_id)
        module_menu.Append(self.module_wiz_menu_id, 'Module Wizard...')
        module_menu.Append(self.plot_wiz_menu_id, 'Plot Wizard...')
        module_menu.Append(self.item_wiz_menu_id, 'Item Wizard...')
        module_menu.Append(self.creature_wiz_menu_id, 'Creature Wizard...')
        module_menu.Append(self.transition_wiz_menu_id, 'Area Transition Wizard...')
        self.find_refs_menu_item = module_menu.Append(self.find_refs_menu_id, 'Find References...')
        self.find_orphans_menu_item = module_menu.Append(self.find_orphans_menu_id, 'Find Unused Resources...')
        module_menu.AppendSeparator()
        self.build_mod_menu_item = module_menu.Append(self.build_mod_menu_id, 'Build Module...')
        self.test_mod_menu_item = module_menu.Append(self.test_mod_menu_id, 'Test Module')

        nwn_menu = wx.Menu()
        self.attach_game_menu_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_attach_game, id=self.attach_game_menu_id)
        nwn_menu.Append(self.attach_game_menu_id, 'Attach NWN Data...')

        view_menu = wx.Menu()
        self.log_menu_item = view_menu.AppendCheckItem(wx.NewIdRef(), 'Show Log')
        self.log_menu_item.Check(False)
        self.Bind(wx.EVT_MENU, self.on_toggle_log, id=self.log_menu_item.GetId())
        clear_log_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.on_clear_log, id=clear_log_id)
        view_menu.Append(clear_log_id, 'Clear Log')

        help_menu = wx.Menu()
        self.Bind(wx.EVT_MENU, self.on_about, id=wx.ID_ABOUT)
        help_menu.Append(wx.ID_ABOUT, 'About NeverEdit')

        menubar.Append(file_menu, '&File')
        menubar.Append(edit_menu, '&Edit')
        menubar.Append(module_menu, '&Module')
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
        pending_key = getattr(self, '_pending_select_entry_key', None)
        if pending_key is not None:
            self._pending_select_entry_key = None
            if self._select_in_resource_list(pending_key):
                return
        if select_first and self._visible_entries:
            self._select_entry_row(0)

    def _populate_list(self):
        self._request_filter()

    def _schedule_filter(self, delay=150):
        if self._filter_timer.IsRunning():
            self._filter_timer.Stop()
        self._filter_timer.Start(delay, oneShot=True)

    def _runner_by_name(self, name):
        return {
            'main': self.runner,
            'list': self.list_runner,
            'game': self.game_runner,
            'area': self.area_runner,
            'creature': self.creature_runner,
        }.get(name, self.runner)

    def _build_entry_parse_work(self, entry, new_tab=False, force_reload=False, runner=None):
        report = runner.report if runner is not None else None

        def work(cancel):
            if is_area_entry(entry):
                payload = prepare_area_payload(
                    cancel,
                    entry,
                    self.library,
                    workspace=self.library.workspace,
                    resolver=self.library.strrefs,
                    progress_cb=report,
                )
                parsed = payload.parsed if payload is not None else self.library.parse_entry(entry)
                return {
                    'kind': 'parse',
                    'entry': entry,
                    'parsed': parsed,
                    'area_payload': payload,
                    'new_tab': new_tab,
                    'force_reload': force_reload,
                }
            if is_creature_entry(entry):
                payload = prepare_creature_payload(
                    cancel,
                    entry,
                    self.library,
                    resolver=self.library.strrefs,
                    progress_cb=report,
                )
                parsed = payload.parsed if payload is not None else self.library.parse_entry(entry)
                return {
                    'kind': 'parse',
                    'entry': entry,
                    'parsed': parsed,
                    'creature_payload': payload,
                    'new_tab': new_tab,
                    'force_reload': force_reload,
                }
            parsed = self.library.parse_entry(entry)
            return {
                'kind': 'parse',
                'entry': entry,
                'parsed': parsed,
                'new_tab': new_tab,
                'force_reload': force_reload,
            }

        return work

    def _select_entry_row(self, row):
        if row < 0 or row >= len(self._visible_entries):
            return
        entry = self._visible_entries[row]
        if self.viewers.current_entry == entry:
            return

        self.progress.SetValue(0)
        self._pending_focus_ref = None
        if is_area_entry(entry) or is_creature_entry(entry):
            existing = self.doc_tabs.find_tab_by_key(entry.key)
            if existing != -1:
                self.doc_tabs.select_tab(existing)
                self._update_edit_ui()
                self._set_status('Viewing ' + entry.name, 0)
                self._sync_status_bar_for_active_tab()
                return
            target_runner = self.area_runner if is_area_entry(entry) else self.creature_runner
            self._set_status('Loading {}...'.format(entry.name), 0)
            target_runner.submit(
                self._build_entry_parse_work(entry, runner=target_runner),
            )
            return

        self.runner.submit(
            self._build_entry_parse_work(entry, runner=self.runner),
        )

    def _on_game_ready(self, result):
        """Refresh dependent views once the install is really attached."""
        if self.library.manager is None:
            self._set_status(
                'NWN data not available; showing base tile colours',
            )
            return
        target = getattr(self, 'doc_tabs', None) or self.viewers
        target.set_strrefs(self.library.strrefs)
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

        if is_area_entry(entry):
            target_runner = self.area_runner
        elif is_creature_entry(entry):
            target_runner = self.creature_runner
        else:
            target_runner = self.runner
        if target_runner is not self.runner:
            self.progress.SetValue(0)
            self._set_status('Loading {}...'.format(entry.name), 0)
        target_runner.submit(
            self._build_entry_parse_work(entry, force_reload=True, runner=target_runner),
        )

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
        if hasattr(self, 'add_haks_link'):
            self.add_haks_link.Show(self.source_filter == 'hak')
            self._res_tab.Layout()
        self._schedule_filter()

    def on_filter_timer(self, event):
        self.prefs['LastResourceFilter'] = self.filter_text
        self.prefs['LastSourceFilter'] = self.source_filter
        self.prefs.save()
        self._request_filter()

    def on_entry_selected(self, event):
        if getattr(self, '_right_click_pending', False) or getattr(self, '_suppress_list_select', False):
            return
        self._select_entry_row(event.GetIndex())

    def on_entry_activated(self, event):
        self._select_entry_row(event.GetIndex())

    def on_extract_selected(self, event):
        entries = []
        row = self.resource_list.GetNextItem(-1, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)
        while row != -1:
            if row < len(self._visible_entries):
                entries.append(self._visible_entries[row])
            row = self.resource_list.GetNextItem(row, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)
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
            self._configure_autosave_timer()
            for viewer in self._find_3d_viewers():
                viewer._update_edit_buttons()
        dialog.Destroy()

    def _configure_autosave_timer(self):
        if not hasattr(self, '_autosave_timer'):
            self._autosave_timer = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, self._on_autosave_timer, self._autosave_timer)
        self._autosave_timer.Stop()
        if bool(self.prefs.values.get('AutosaveEnabled', False)):
            mins = max(1, int(self.prefs.values.get('AutosaveIntervalMin', 5) or 5))
            self._autosave_timer.Start(mins * 60 * 1000)

    def _on_autosave_timer(self, _event):
        if self.library.erf is not None and self.library.workspace.has_dirty():
            self._submit_save(target_path=None)

    def _maybe_backup_module(self):
        if not bool(self.prefs.values.get('BackupBeforeSave', True)):
            return None
        path = getattr(self.library, 'archive_path', None)
        if not path:
            return None
        from neveredit.edit.module_backup import create_module_backup
        max_bak = max(1, int(self.prefs.values.get('MaxBackups', 5) or 5))
        try:
            return create_module_backup(path, max_backups=max_bak)
        except Exception:
            return None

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
        runner_name = data.get('runner') or 'main'
        runner = self._runner_by_name(runner_name)
        generation = data.get('generation')
        if generation is not None and generation != runner.generation:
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
        runner = self._runner_by_name(runner_name)
        generation = payload.get('generation')
        if generation is not None and generation != runner.generation:
            return
        if not payload.get('ok'):
            if runner_name == 'list':
                self._set_status(payload.get('error', 'Unknown error'), 1)
            elif runner_name in ('game', 'area', 'creature'):
                self.progress.SetValue(0)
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
            self._pending_focus_ref = None
            self.library.workspace.clear()
            self.doc_tabs.reset()
            path = result['path']
            self.prefs['LastModuleDir'] = os.path.dirname(path)
            recent = [p for p in (self.prefs.values.get('RecentModules') or [])
                      if os.path.normcase(p) != os.path.normcase(path)]
            recent.insert(0, path)
            self.prefs['RecentModules'] = recent[:8]
            self.prefs.save()
            self._rebuild_recent_menu()
            self._update_title(path)
            self.doc_tabs.set_strrefs(self.library.strrefs)
            self._set_status(
                'Opened {} ({} resources)'.format(os.path.basename(path), result['count']),
            )
            # The first row is selected when filtering finishes, so an
            # async list does not try to parse from an empty model.
            self._request_filter(select_first=True)
            self._rebuild_module_tree()
            # Attaching game data then rebuilds the viewer with textures.
            if self.library.manager is None:
                self._auto_attach_game()

        elif kind == 'parse':
            self.doc_tabs.set_strrefs(self.library.strrefs)
            self.doc_tabs.open_entry(
                result['entry'], result['parsed'],
                new_tab=bool(result.get('new_tab', False)),
                force_reload=bool(result.get('force_reload', False)),
                area_payload=result.get('area_payload'),
                creature_payload=result.get('creature_payload'),
            )
            self.progress.SetValue(0)
            self._update_edit_ui()
            self._set_status('Viewing ' + result['entry'].name, 0)
            self._sync_status_bar_for_active_tab()
            self._apply_pending_focus(result['entry'])

        elif kind == 'save':
            saved_path = result['path']
            payload = result.get('payload') or {}
            removals = result.get('removals') or set()
            in_place = result.get('in_place', True)
            if in_place:
                self.library.workspace.mark_saved(payload, removals)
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
        self.area_runner.shutdown()
        self.creature_runner.shutdown()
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
        rect = self.GetStatusBar().GetFieldRect(2)
        self.progress.SetRect(wx.Rect(rect.x + 2, rect.y + 2, rect.width - 4, rect.height - 4))

    def _set_status(self, message, field=0):
        self.GetStatusBar().SetStatusText(str(message), field)

    def set_status(self, message, field=0):
        self._set_status(message, field)

    def _active_doc_page(self):
        nb = getattr(self, 'doc_tabs', None)
        if nb is None:
            return None
        if hasattr(nb, 'notebook'):
            idx = nb.notebook.GetSelection()
            if idx != wx.NOT_FOUND:
                return nb.notebook.GetPage(idx)
        return nb

    def _find_3d_viewers(self, root=None):
        root = root or self
        found = []
        for child in root.GetChildren():
            if hasattr(child, 'set_palettes_visible'):
                found.append(child)
            found.extend(self._find_3d_viewers(child))
        return found

    def _sync_status_bar_for_active_tab(self):
        page = self._active_doc_page()
        viewers = self._find_3d_viewers(page) if page is not None else []
        if viewers:
            v = viewers[0]
            tool_text = (
                getattr(v.palette_panel, '_tool_label_text', 'Tool: Select')
                if getattr(v, 'palette_panel', None) is not None else 'Tool: Select'
            )
            self._set_status(tool_text, 0)
            self._set_status('LMB: orbit  MMB/RMB: pan  wheel: zoom  WASD: move', 1)
        else:
            self._set_status('', 1)

    def _update_title(self, path=None):
        path = path or (self.library.archive_path or '')
        doc_tabs = getattr(self, 'doc_tabs', None)
        active_entry = getattr(doc_tabs, 'active_entry', None) if doc_tabs is not None else None
        ws = self.library.workspace
        active_dirty = (
            active_entry is not None
            and getattr(active_entry, 'source', None) == 'module'
            and ws.is_dirty(active_entry.key)
        )
        self.SetTitle(format_window_title(
            path,
            active_entry=active_entry,
            archive_kind=self.library.active_archive_kind,
            has_dirty=ws.has_dirty(),
            active_dirty=active_dirty,
        ))
        self._rebuild_switch_archive_menu()

    # ------------------------------------------------------------------
    # Editing, Undo/Redo, and Save handlers
    # ------------------------------------------------------------------
    def _on_workspace_event(self, event):
        self._update_edit_ui()
        if event.kind in ('resource_added', 'resource_deleted'):
            self._request_filter(select_first=False)
            self._rebuild_module_tree()
            self._refresh_area_tab()
        elif event.kind in ('document_changed', 'reverted'):
            if event.key is not None and len(event.key) == 2:
                ev_resref = str(event.key[0]).rstrip('\0').strip().lower()
                ev_ext = (
                    event.key[1].upper()
                    if isinstance(event.key[1], str)
                    else self.library._extension(event.key[1]).upper()
                )
                if ev_ext == 'GIT':
                    active_area = self.doc_tabs.active_area_resref()
                    if active_area and ev_resref == active_area.lower():
                        self._refresh_area_tab()
                    self._refresh_module_tree_area(ev_resref)
        elif event.kind in ('dirty_changed', 'saved', 'cleared'):
            self.resource_list.Refresh()
            self.doc_tabs.refresh_tab_titles(self.library.workspace.is_dirty)
            if event.kind == 'cleared':
                self._refresh_area_tab()

    def _update_edit_ui(self):
        ws = self.library.workspace
        has_archive = self.library.erf is not None
        has_dirty = ws.has_dirty()

        self.save_menu_item.Enable(has_archive and has_dirty)
        self.save_as_menu_item.Enable(has_archive)
        if hasattr(self, 'file_new_resource_submenu_item'):
            self.file_new_resource_submenu_item.Enable(has_archive)
        self.import_erf_menu_item.Enable(has_archive)
        self.import_model_menu_item.Enable(
            has_archive and self.library.active_archive_kind == 'HAK'
        )
        self.export_erf_menu_item.Enable(has_archive)
        self.export_dir_menu_item.Enable(has_archive)
        self.module_props_menu_item.Enable(
            has_archive and self.library.find_entry('module', 'IFO') is not None
        )
        self.new_area_menu_item.Enable(has_archive)
        self.new_resource_menu_item.Enable(has_archive)
        self.compile_all_menu_item.Enable(has_archive)
        self.script_wiz_menu_item.Enable(has_archive)
        self.find_refs_menu_item.Enable(has_archive)
        self.find_orphans_menu_item.Enable(has_archive)
        self.build_mod_menu_item.Enable(has_archive)
        self.test_mod_menu_item.Enable(has_archive)
        self.find_in_mod_item.Enable(has_archive)

        entry = self.viewers.current_entry
        is_mod_entry = bool(entry is not None and getattr(entry, 'source', None) == 'module')
        is_area_entry = bool(
            is_mod_entry and getattr(entry, 'ext', '').upper() in ('ARE', 'GIT')
        )
        self.resize_area_menu_item.Enable(has_archive and is_area_entry)
        self.dup_resource_menu_item.Enable(has_archive and entry is not None)
        self.rename_resource_menu_item.Enable(has_archive and is_mod_entry)
        self.del_resource_menu_item.Enable(has_archive and is_mod_entry)
        self.sync_bp_menu_item.Enable(
            has_archive and is_mod_entry
            and getattr(entry, 'ext', '').upper() in EXT_TO_GIT_LIST
        )

        toolbar = self.GetToolBar()
        if toolbar is not None:
            toolbar.EnableTool(wx.ID_SAVE, has_archive and has_dirty)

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
            removals = self.library.workspace.collect_removals()
            try:
                self.library.save_archive(overrides=payload, removals=removals)
                self.library.workspace.mark_saved(payload, removals)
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
            removals = self.library.workspace.collect_removals()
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
        if in_place:
            self._maybe_backup_module()
        runner = self.runner
        self.progress.SetValue(0)
        self._set_status('Saving archive...')

        def work(cancel):
            def progress(current, total):
                runner.report(current, total, 'Saving archive...')
            dest = self.library.save_archive(
                target_path=target_path,
                overrides=payload,
                removals=removals,
                progress_cb=progress,
            )
            return {
                'kind': 'save',
                'path': dest,
                'payload': payload,
                'removals': removals,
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

    # ------------------------------------------------------------------
    # Module & Resource Lifecycle handlers (Stage 1)
    # ------------------------------------------------------------------
    def _selected_entries(self):
        selected = []
        idx = self.resource_list.GetFirstSelected()
        while idx != -1:
            if 0 <= idx < len(self._visible_entries):
                selected.append(self._visible_entries[idx])
            idx = self.resource_list.GetNextSelected(idx)
        return selected

    def _on_module_tree_right_click(self, event):
        item = event.GetItem()
        if item and item.IsOk():
            self._suppress_tree_select = True
            try:
                self.module_tree.SelectItem(item)
            finally:
                self._suppress_tree_select = False
            data = self.module_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._show_area_object_context_menu(data)
            elif isinstance(data, tuple) and data and data[0] == '__module_category__':
                self._show_category_context_menu(data[1])
            elif data is not None and not isinstance(data, tuple):
                self._show_entry_context_menu(data)
        else:
            self._show_category_context_menu(None)

    def _on_module_tree_right_down(self, event):
        if self.library.erf is not None:
            item, flags = self.module_tree.HitTest(event.GetPosition())
            if not item or not item.IsOk() or (flags & wx.TREE_HITTEST_NOWHERE):
                self._show_category_context_menu(None)
                return
        self._on_right_down_suppress_select(event)

    def _on_resource_list_right_down(self, event):
        if self.library.erf is not None:
            idx, _flags = self.resource_list.HitTest(event.GetPosition())
            if idx == wx.NOT_FOUND:
                self._show_category_context_menu(None)
                return
        self._on_right_down_suppress_select(event)

    def on_entry_right_click(self, event):
        if self.library.erf is None:
            return
        idx = event.GetIndex() if hasattr(event, 'GetIndex') else -1
        if 0 <= idx < len(self._visible_entries):
            self._show_entry_context_menu(self._visible_entries[idx])
        else:
            self._show_category_context_menu(None)

    def _on_right_down_suppress_select(self, event):
        self._right_click_pending = True
        wx.CallAfter(setattr, self, '_right_click_pending', False)
        event.Skip()

    def on_open_in_new_tab(self, _event):
        entry = getattr(self, '_context_entry', None)
        if entry is not None:
            self._open_resource_entry(entry, new_tab=True)

    def _show_category_context_menu(self, default_ext):
        if self.library.erf is None:
            return
        menu = wx.Menu()
        if str(default_ext or '').upper() == 'ARE':
            item = menu.Append(wx.ID_ANY, 'New Area...')
            menu.Bind(wx.EVT_MENU, self.on_new_area, item)
        else:
            item = menu.Append(wx.ID_ANY, 'New Resource...')
            menu.Bind(
                wx.EVT_MENU,
                lambda _e, ext=default_ext: self.on_new_resource(None, initial_ext=ext),
                item,
            )
        self.PopupMenu(menu)
        menu.Destroy()

    def _show_entry_context_menu(self, entry):
        if self.library.erf is None:
            return
        self._context_entry = entry
        menu = wx.Menu()
        if entry is not None:
            menu.Append(self.open_in_new_tab_menu_id, 'Open in New Tab')
            menu.AppendSeparator()
        entry_ext = str(getattr(entry, 'ext', '') or '').upper() if entry is not None else None
        if entry_ext == 'BIC':
            entry_ext = 'UTC'
        new_res_item = menu.Append(wx.ID_ANY, 'New Resource...')
        menu.Bind(
            wx.EVT_MENU,
            lambda _e, ext=entry_ext: self.on_new_resource(None, initial_ext=ext),
            new_res_item,
        )
        if entry is not None:
            is_area_pair = str(getattr(entry, 'ext', '')).upper() in ('ARE', 'GIT')
            is_mod = getattr(entry, 'source', None) == 'module'
            if is_area_pair and is_mod:
                menu.Append(self.dup_area_menu_id, 'Duplicate Area...')
            elif not is_area_pair:
                dup_item = menu.Append(wx.ID_ANY, 'Duplicate Resource...')
                menu.Bind(
                    wx.EVT_MENU,
                    lambda _e, ent=entry: self.on_duplicate_resource(None, entry=ent),
                    dup_item,
                )
            if is_mod:
                ren_item = menu.Append(wx.ID_ANY, 'Rename Resource...')
                menu.Bind(
                    wx.EVT_MENU,
                    lambda _e, ent=entry: self.on_rename_resource(None, entry=ent),
                    ren_item,
                )
                del_item = menu.Append(wx.ID_ANY, 'Delete Resource')
                menu.Bind(
                    wx.EVT_MENU,
                    lambda _e, ent=entry: self.on_delete_resource(None, entry=ent),
                    del_item,
                )
            elif getattr(entry, 'source', None) == 'hak' and self.library.loaded_hak_paths:
                hak_sub = wx.Menu()
                for hname, hpath in sorted(self.library.loaded_hak_paths.items()):
                    item = hak_sub.Append(wx.ID_ANY, 'Edit {}.hak'.format(hname))
                    menu.Bind(wx.EVT_MENU, lambda _e, p=hpath: self.switch_to_archive(p), item)
                menu.AppendSubMenu(hak_sub, 'Switch to HAK Archive')
            menu.AppendSeparator()
            menu.Append(self.export_erf_menu_id, 'Export Selected to ERF...')
            menu.Append(self.extract_selected_menu_id, 'Extract Selected...')
        self.PopupMenu(menu)
        menu.Destroy()

    def on_new_module(self, event):
        if not self._confirm_discard_dirty():
            return
        default_dir = self.prefs.values.get('LastModuleDir') or os.getcwd()
        dialog = wx.FileDialog(
            self, 'Create New Module',
            defaultDir=default_dir,
            defaultFile='new_module.mod',
            wildcard='NWN Module / Save / HAK (*.mod;*.sav;*.hak;*.erf)|*.mod;*.sav;*.hak;*.erf|All files|*.*',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        path = dialog.GetPath()
        dialog.Destroy()
        name = os.path.splitext(os.path.basename(path))[0] or 'New Module'
        try:
            create_new_module_file(path, name=name, tag=name[:32])
        except Exception as exc:
            wx.MessageBox(
                'Failed to create module:\n{}'.format(exc),
                'New Module Error', wx.OK | wx.ICON_ERROR, self,
            )
            return
        self.open_module(path)

    def switch_to_archive(self, path):
        """Switch the active editable archive (e.g. between .mod and .hak), remembering both."""
        if not path:
            return False
        target = os.path.abspath(os.fspath(path))
        cur = getattr(self.library, 'archive_path', None)
        if cur:
            cur_abs = os.path.abspath(cur)
            if cur_abs.lower().endswith('.hak'):
                known = getattr(self, '_known_hak_paths', [])
                if cur_abs not in known:
                    known.append(cur_abs)
                self._known_hak_paths = known
            else:
                self._last_module_path = cur_abs
        if target.lower().endswith('.hak'):
            known = getattr(self, '_known_hak_paths', [])
            if target not in known:
                known.append(target)
            self._known_hak_paths = known
        else:
            self._last_module_path = target
        if not self._confirm_discard_dirty():
            return False
        self.open_module(target)
        self._rebuild_switch_archive_menu()
        return True

    def _rebuild_switch_archive_menu(self):
        menu = getattr(self, 'switch_archive_menu', None)
        if menu is None:
            return
        for item in list(menu.GetMenuItems()):
            menu.Delete(item)
        cur = os.path.abspath(self.library.archive_path) if self.library.archive_path else None
        mod_path = getattr(self, '_last_module_path', None)
        if mod_path and os.path.isfile(mod_path):
            lbl = 'Module: {}'.format(os.path.basename(mod_path))
            if cur == mod_path:
                lbl += ' (active)'
            item = menu.Append(wx.ID_ANY, lbl)
            self.Bind(wx.EVT_MENU, lambda _e, p=mod_path: self.switch_to_archive(p), item)
            menu.AppendSeparator()
        hak_paths = []
        for p in getattr(self, '_known_hak_paths', []):
            if p and os.path.isfile(p) and p not in hak_paths:
                hak_paths.append(p)
        for p in self.library.loaded_hak_paths.values():
            ap = os.path.abspath(p)
            if os.path.isfile(ap) and ap not in hak_paths:
                hak_paths.append(ap)
        for hp in hak_paths:
            lbl = 'HAK: {}'.format(os.path.basename(hp))
            if cur == hp:
                lbl += ' (active)'
            item = menu.Append(wx.ID_ANY, lbl)
            self.Bind(wx.EVT_MENU, lambda _e, p=hp: self.switch_to_archive(p), item)
        if hak_paths:
            menu.AppendSeparator()
        new_item = menu.Append(wx.ID_ANY, 'New HAK...')
        self.Bind(wx.EVT_MENU, self.on_new_hak, new_item)
        open_item = menu.Append(wx.ID_ANY, 'Open HAK...')
        self.Bind(wx.EVT_MENU, self.on_open_hak, open_item)

    def on_new_hak(self, _event):
        if not self._confirm_discard_dirty():
            return
        default_dir = self.prefs.values.get('LastModuleDir') or os.getcwd()
        dialog = wx.FileDialog(
            self, 'Create New HAK Archive',
            defaultDir=default_dir,
            defaultFile='custom.hak',
            wildcard=HAK_WILDCARD,
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        path = dialog.GetPath()
        dialog.Destroy()
        if not path.lower().endswith('.hak'):
            path += '.hak'
        from neveredit.edit.module_factory import create_new_hak_file
        try:
            create_new_hak_file(path)
        except Exception as exc:
            wx.MessageBox(
                'Failed to create HAK archive:\n{}'.format(exc),
                'New HAK Error', wx.OK | wx.ICON_ERROR, self,
            )
            return
        self.switch_to_archive(path)

    def on_open_hak(self, _event):
        default_dir = self.prefs.values.get('LastModuleDir') or os.getcwd()
        dialog = wx.FileDialog(
            self, 'Open HAK Archive',
            defaultDir=default_dir,
            wildcard=HAK_WILDCARD,
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dialog.ShowModal() == wx.ID_OK:
            path = dialog.GetPath()
            dialog.Destroy()
            self.switch_to_archive(path)
        else:
            dialog.Destroy()

    def on_add_files_to_archive(self, _event):
        if self.library.erf is None:
            return
        dialog = wx.FileDialog(
            self, 'Add Files to Archive',
            wildcard='All files|*.*',
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        paths = dialog.GetPaths()
        dialog.Destroy()
        from neveredit.edit.module_factory import add_files_to_archive
        try:
            added = add_files_to_archive(self.library, paths, source=self)
        except Exception as exc:
            wx.MessageBox(
                'Failed to add files:\n{}'.format(exc),
                'Add Files Error', wx.OK | wx.ICON_ERROR, self,
            )
            return
        self._set_status('Added {} file(s) to archive.'.format(len(added)))
        self._request_filter(select_first=False)
        self._rebuild_module_tree()

    def on_new_resource(self, event, initial_ext=None):
        if self.library.erf is None:
            return
        init_idx = 0
        if initial_ext:
            target_ext = str(initial_ext).strip().upper()
            for i, (ext, _label) in enumerate(CREATABLE_RESOURCE_TYPES):
                if ext.upper() == target_ext:
                    init_idx = i
                    break
        init_ext = CREATABLE_RESOURCE_TYPES[init_idx][0]
        default_names = set(DEFAULT_RESREF_FOR_EXT.values()) | {'', 'new_resource'}

        dlg = wx.Dialog(self, -1, 'New Resource', size=(380, 180))
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)
        grid.Add(wx.StaticText(dlg, -1, 'ResRef (<=16 chars):'), 0, wx.ALIGN_CENTER_VERTICAL)
        resref_ctrl = wx.TextCtrl(dlg, -1, default_resref_for_type(init_ext))
        grid.Add(resref_ctrl, 1, wx.EXPAND)
        grid.Add(wx.StaticText(dlg, -1, 'Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
        type_choice = wx.Choice(
            dlg, -1, choices=[label for _ext, label in CREATABLE_RESOURCE_TYPES],
        )
        type_choice.SetSelection(init_idx)
        grid.Add(type_choice, 1, wx.EXPAND)

        def _sync_resref_for_type(sel_ext):
            if str(sel_ext).strip().upper() == 'FAC':
                resref_ctrl.ChangeValue('repute')
                resref_ctrl.Enable(False)
            else:
                resref_ctrl.Enable(True)
                cur_val = resref_ctrl.GetValue().strip().lower()
                if cur_val in default_names:
                    resref_ctrl.ChangeValue(default_resref_for_type(sel_ext))

        def _on_type_changed(_evt):
            sel_ext = CREATABLE_RESOURCE_TYPES[type_choice.GetSelection()][0]
            _sync_resref_for_type(sel_ext)

        type_choice.Bind(wx.EVT_CHOICE, _on_type_changed)
        _sync_resref_for_type(init_ext)

        btns = dlg.CreateButtonSizer(wx.OK | wx.CANCEL)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        dlg.SetSizer(sizer)
        dlg.CentreOnParent()

        try:
            while True:
                if resref_ctrl.IsEnabled():
                    resref_ctrl.SetFocus()
                    resref_ctrl.SelectAll()
                else:
                    type_choice.SetFocus()
                if dlg.ShowModal() != wx.ID_OK:
                    return
                raw_resref = resref_ctrl.GetValue()
                ext = CREATABLE_RESOURCE_TYPES[type_choice.GetSelection()][0]
                try:
                    clean_resref = validate_resref(raw_resref)
                except Exception as exc:
                    wx.MessageBox(str(exc), 'Invalid ResRef', wx.OK | wx.ICON_WARNING, dlg)
                    continue
                existing = self.library.find_entry(clean_resref, ext)
                if existing is not None and getattr(existing, 'source', None) == 'module':
                    wx.MessageBox(
                        'Resource "{}.{}" already exists in the module.\n'
                        'Please choose a different name.'.format(clean_resref, ext.lower()),
                        'Resource Already Exists',
                        wx.OK | wx.ICON_WARNING,
                        dlg,
                    )
                    continue
                try:
                    raw_bytes = create_template_resource(clean_resref, ext)
                    entry = self.library.add_module_resource(clean_resref, ext, raw_bytes)
                except Exception as exc:
                    wx.MessageBox(str(exc), 'New Resource Error', wx.OK | wx.ICON_ERROR, dlg)
                    continue
                break
        finally:
            dlg.Destroy()

        if entry is not None:
            self._reveal_entry_in_left_pane(entry)
            self._open_resource_entry(entry)
            self._set_status('Created ' + entry.name)

    def on_duplicate_resource(self, event, entry=None):
        if entry is None:
            entry = self.viewers.current_entry
        if self.library.erf is None or entry is None:
            return
        dlg = wx.TextEntryDialog(
            self,
            'New ResRef for copy of {} (<=16 chars):'.format(entry.name),
            'Duplicate Resource',
            value=(entry.resref[:12] + '_cpy')[:16],
        )
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        new_resref = dlg.GetValue()
        dlg.Destroy()
        try:
            created = self.library.duplicate_module_resource(entry, new_resref)
        except Exception as exc:
            wx.MessageBox(str(exc), 'Duplicate Error', wx.OK | wx.ICON_ERROR, self)
            return
        self._set_status('Duplicated to ' + created.name)

    def on_rename_resource(self, event, entry=None):
        if entry is None:
            entry = self.viewers.current_entry
        if self.library.erf is None or entry is None or entry.source != 'module':
            return
        dlg = wx.TextEntryDialog(
            self,
            'New ResRef for {} (<=16 chars):'.format(entry.name),
            'Rename Resource',
            value=entry.resref,
        )
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        new_resref = dlg.GetValue()
        dlg.Destroy()
        try:
            renamed = self.library.rename_module_resource(entry, new_resref)
        except Exception as exc:
            wx.MessageBox(str(exc), 'Rename Error', wx.OK | wx.ICON_ERROR, self)
            return
        self.doc_tabs.close_tab_by_key(entry.key)
        self._set_status('Renamed to ' + renamed.name)

    def on_delete_resource(self, event, entry=None):
        if entry is None:
            entry = self.viewers.current_entry
        if self.library.erf is None or entry is None or entry.source != 'module':
            return
        answer = wx.MessageBox(
            'Delete {} from the module?'.format(entry.name),
            'Delete Resource',
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if answer != wx.YES:
            return
        try:
            self.library.delete_module_resource(entry)
        except Exception as exc:
            wx.MessageBox(str(exc), 'Delete Error', wx.OK | wx.ICON_ERROR, self)
            return
        self.doc_tabs.close_tab_by_key(entry.key)
        self._set_status('Deleted ' + entry.name)

    def on_import_erf(self, event):
        if self.library.erf is None:
            return
        dialog = wx.FileDialog(
            self, 'Import ERF Archive',
            wildcard=MODULE_WILDCARD,
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        path = dialog.GetPath()
        dialog.Destroy()
        try:
            res = import_erf_into_workspace(path, self.library, overwrite=False)
        except Exception as exc:
            wx.MessageBox(
                'Failed to import ERF:\n{}'.format(exc),
                'Import ERF Error', wx.OK | wx.ICON_ERROR, self,
            )
            return
        msg = 'Imported {} resource(s) ({} overwritten, {} skipped).'.format(
            len(res.added), len(res.overwritten), len(res.skipped),
        )
        self._set_status(msg)
        wx.MessageBox(msg, 'Import ERF', wx.OK | wx.ICON_INFORMATION, self)

    def on_import_model(self, event):
        if self.library.erf is None or self.library.active_archive_kind != 'HAK':
            wx.MessageBox(
                'Open a .hak archive before importing a model.',
                'Import Model', wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        file_dlg = wx.FileDialog(
            self, 'Import Model (.mdl)',
            wildcard='NWN Models (*.mdl)|*.mdl|All files|*.*',
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if file_dlg.ShowModal() != wx.ID_OK:
            file_dlg.Destroy()
            return
        mdl_path = file_dlg.GetPath()
        file_dlg.Destroy()

        from neveredit.edit.model_import import import_model_into_hak, inspect_mdl_file
        from .model_import_dialog import ModelImportDialog

        try:
            inspection = inspect_mdl_file(mdl_path, game_dir=self.library.game_dir)
        except Exception as exc:
            wx.MessageBox(
                'Failed to read model file:\n{}'.format(exc),
                'Import Model Error', wx.OK | wx.ICON_ERROR, self,
            )
            return

        dlg = ModelImportDialog(self, inspection)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            options = dlg.get_options()
        finally:
            dlg.Destroy()

        try:
            res = import_model_into_hak(self.library, inspection, options)
        except Exception as exc:
            wx.MessageBox(
                'Failed to import model:\n{}'.format(exc),
                'Import Model Error', wx.OK | wx.ICON_ERROR, self,
            )
            return

        # Ensure the All Resources list reflects all newly imported assets immediately.
        self._request_filter(select_first=False)
        self.resource_list.Refresh()

        parts = ['Imported {} resource(s): {}'.format(
            len(res.added_resources), ', '.join(res.added_resources),
        )]
        if res.compiled:
            parts.append('Compiled ASCII MDL to binary via cleanmodels.')
        if res.appearance_id is not None:
            action = 'Updated' if res.placeable_updated else 'Added'
            parts.append('{} placeables.2da row {}.'.format(action, res.appearance_id))
        if res.utp_created:
            parts.append('Created blueprint {}.utp.'.format(res.model_resref))
        if res.warnings:
            shown = res.warnings[:8]
            extra = len(res.warnings) - len(shown)
            warn_block = '\n'.join('- ' + w for w in shown)
            if extra > 0:
                warn_block += '\n... and {} more warning(s).'.format(extra)
            parts.append('\nWarnings:\n' + warn_block)

        msg = '\n'.join(parts)
        self._set_status('Imported model {}.mdl'.format(res.model_resref))
        wx.MessageBox(msg, 'Import Model', wx.OK | wx.ICON_INFORMATION, self)

    def on_export_erf(self, event):
        if self.library.erf is None:
            return
        entries = self._selected_entries()
        if not entries and self.viewers.current_entry is not None:
            entries = [self.viewers.current_entry]
        if not entries:
            wx.MessageBox('Select one or more resources to export.', 'Export ERF', wx.OK, self)
            return
        from .module_maintenance_dialogs import SmartExportERFDialog
        dep_dlg = SmartExportERFDialog(self, self.library, entries)
        try:
            if dep_dlg.ShowModal() != wx.ID_OK:
                return
            entries = dep_dlg.get_selected_entries()
        finally:
            dep_dlg.Destroy()
        if not entries:
            return
        dialog = wx.FileDialog(
            self, 'Export to ERF Archive',
            defaultFile='export.erf',
            wildcard='NWN ERF (*.erf)|*.erf|All files|*.*',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        path = dialog.GetPath()
        dialog.Destroy()
        try:
            count = export_entries_to_erf(path, self.library, entries)
        except Exception as exc:
            wx.MessageBox(
                'Failed to export ERF:\n{}'.format(exc),
                'Export ERF Error', wx.OK | wx.ICON_ERROR, self,
            )
            return
        msg = 'Exported {} resource(s) to {}.'.format(count, os.path.basename(path))
        self._set_status(msg)
        wx.MessageBox(msg, 'Export ERF', wx.OK | wx.ICON_INFORMATION, self)

    def on_module_properties(self, event, initial_tab=None):
        if self.library.erf is None:
            return
        ifo_entry = self.library.find_entry('module', 'IFO')
        if ifo_entry is None:
            wx.MessageBox(
                'No module.ifo found in the current archive.',
                'Module Properties', wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        doc = self.library.workspace.get_document(ifo_entry.key)
        if doc is None:
            raw = self.library.read_bytes(ifo_entry)
            doc = self.library.workspace.open_document(ifo_entry, raw)
        if doc is None:
            return
        dlg = ModulePropertiesDialog(
            self, self.library, ifo_entry, doc.model,
            on_open_script=self._open_resource_entry,
            initial_tab=initial_tab,
        )
        if dlg.ShowModal() == wx.ID_OK:
            root = doc.model.getRoot()
            hak_structs = root.entries.get('Mod_HakList', ([],))[0] or []
            hak_names = [
                str(s.entries.get('Mod_Hak', ('',))[0] or '').strip()
                for s in hak_structs
                if hasattr(s, 'entries')
            ]
            loaded, missing = self.library.reload_haks(hak_names)
            self._request_filter()
            self._rebuild_module_tree()
            msg = 'Updated module.ifo properties'
            if loaded or missing:
                msg += ' (HAKs loaded: {}, missing: {})'.format(len(loaded), len(missing))
            self._set_status(msg)
        dlg.Destroy()

    def on_compile_all_scripts(self, event):
        if self.library.erf is None:
            return
        comp_path = self.prefs.values.get('ScriptCompilerPath') or None
        comp_mode = self.prefs.values.get('ScriptCompilerMode')
        if comp_mode not in ('builtin', 'external'):
            comp_mode = 'builtin'
        nwn_dir = self.library.game_dir or self.prefs.values.get('NWNAppDir')
        results = compile_all_scripts(
            self.library,
            compiler_path=comp_path,
            nwn_dir=nwn_dir,
            compiler_mode=comp_mode,
        )
        succeeded = 0
        failed = []
        for res in results:
            if res.ok and res.ncs_bytes is not None:
                self.library.add_module_resource(res.resref, 'NCS', res.ncs_bytes)
                succeeded += 1
            else:
                failed.append('{}: {}'.format(res.resref, res.error or 'error'))
        summary = 'Compiled {} / {} script(s).'.format(succeeded, len(results))
        if failed:
            summary += '\n\nFailed:\n' + '\n'.join(failed[:15])
        self._set_status('Compiled {}/{} scripts'.format(succeeded, len(results)))
        wx.MessageBox(
            summary,
            'Compile All Scripts',
            wx.OK | (wx.ICON_WARNING if failed else wx.ICON_INFORMATION),
            self,
        )

    def _open_resource_entry(self, entry, new_tab=False, force_reload=False):
        if entry is None:
            return
        if is_area_entry(entry) or is_creature_entry(entry):
            if not force_reload and not new_tab:
                existing = self.doc_tabs.find_tab_by_key(entry.key)
                if existing != -1:
                    self.doc_tabs.select_tab(existing)
                    self._update_edit_ui()
                    self._set_status('Viewing ' + entry.name)
                    self._sync_status_bar_for_active_tab()
                    return
            target_runner = self.area_runner if is_area_entry(entry) else self.creature_runner
            self.progress.SetValue(0)
            self._set_status('Loading {}...'.format(entry.name))
            target_runner.submit(
                self._build_entry_parse_work(
                    entry,
                    new_tab=new_tab,
                    force_reload=force_reload,
                    runner=target_runner,
                ),
            )
            return
        parsed = self.library.parse_entry(entry)
        self.doc_tabs.set_strrefs(self.library.strrefs)
        self.doc_tabs.open_entry(
            entry, parsed, new_tab=new_tab, force_reload=force_reload,
        )
        self._update_edit_ui()
        self._set_status('Viewing ' + entry.name)
        self._sync_status_bar_for_active_tab()

    def on_new_area(self, event):
        if self.library.erf is None:
            return
        dlg = AreaWizardDialog(self, self.library)
        if dlg.ShowModal() != wx.ID_OK or not dlg.result_params:
            dlg.Destroy()
            return
        params = dlg.result_params
        dlg.Destroy()
        try:
            are_entry, _git, _gic = add_area_to_module(self.library, **params)
        except Exception as exc:
            wx.MessageBox(str(exc), 'New Area Error', wx.OK | wx.ICON_ERROR, self)
            return
        self._open_resource_entry(are_entry)
        self._set_status('Created area ' + are_entry.resref)

    def on_resize_area(self, event):
        entry = self.viewers.current_entry
        if self.library.erf is None or entry is None:
            return
        are_entry = (
            entry if entry.ext.upper() == 'ARE'
            else self.library.find_entry(entry.resref, 'ARE')
        )
        if are_entry is None or are_entry.source != 'module':
            return
        doc = self.library.workspace.get_document(are_entry.key)
        if doc is None:
            doc = self.library.workspace.open_document(are_entry, self.library.read_bytes(are_entry))
        if doc is None:
            return
        root = doc.model.getRoot()
        cur_w = int(root.entries.get('Width', (4,))[0] or 4)
        cur_h = int(root.entries.get('Height', (4,))[0] or 4)
        dlg = ResizeAreaDialog(self, cur_w, cur_h)
        if dlg.ShowModal() != wx.ID_OK or not dlg.result_size:
            dlg.Destroy()
            return
        new_w, new_h = dlg.result_size
        dlg.Destroy()
        if (new_w, new_h) == (cur_w, cur_h):
            return
        cmd = ResizeAreaCommand(doc.model, new_w, new_h)
        self.library.workspace.execute_command(are_entry.key, cmd, source=self)
        self._set_status('Resized {} to {}x{}'.format(are_entry.resref, new_w, new_h))

    def on_duplicate_area(self, event):
        if self.library.erf is None:
            return
        entry = getattr(self, '_context_entry', None) or self.viewers.current_entry
        if entry is None or str(getattr(entry, 'ext', '')).upper() not in ('ARE', 'GIT'):
            return
        src_resref = entry.resref.lower()
        default_new = (src_resref[:11] + '_copy')[:16]
        dlg = wx.Dialog(self, -1, 'Duplicate Area', size=(380, 175))
        res_ctrl = wx.TextCtrl(dlg, -1, default_new)
        name_ctrl = wx.TextCtrl(dlg, -1, '')
        name_ctrl.SetHint('Optional new area name')
        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)
        grid.Add(wx.StaticText(dlg, -1, 'New Area ResRef:'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(res_ctrl, 1, wx.EXPAND)
        grid.Add(wx.StaticText(dlg, -1, 'New Area Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(name_ctrl, 1, wx.EXPAND)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(grid, 1, wx.EXPAND | wx.ALL, 10)
        s.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dlg.SetSizer(s)
        dlg.CentreOnParent()
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            new_resref = res_ctrl.GetValue().strip()
            new_name = name_ctrl.GetValue().strip() or None
        finally:
            dlg.Destroy()
        from neveredit.edit.area_factory import duplicate_area_in_library
        try:
            are_entry, _git_entry, _gic_entry = duplicate_area_in_library(
                self.library, src_resref, new_resref, new_name=new_name, source=self,
            )
        except Exception as exc:
            wx.MessageBox(str(exc), 'Duplicate Area Failed', wx.OK | wx.ICON_ERROR, self)
            return
        self._request_filter(select_first=False)
        self._rebuild_module_tree()
        self._open_resource_entry(are_entry)
        self._set_status('Duplicated area {} -> {}'.format(src_resref, are_entry.resref))

    def on_update_blueprint_instances(self, event):
        entry = self.viewers.current_entry
        if self.library.erf is None or entry is None:
            return
        from .module_maintenance_dialogs import UpdateInstancesDialog
        dlg = UpdateInstancesDialog(self, entry.resref, entry.ext)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            cats = dlg.get_selected_categories()
        finally:
            dlg.Destroy()
        count = update_blueprint_instances(self.library, entry, source=self, categories=cats)
        msg = 'Updated {} placed instance(s) from {}.'.format(count, entry.name)
        self._set_status(msg)
        wx.MessageBox(msg, 'Update Instances', wx.OK | wx.ICON_INFORMATION, self)

    @staticmethod
    def _tree_node_key(tree_ctrl, item):
        data = tree_ctrl.GetItemData(item)
        if isinstance(data, AreaObjectRef):
            return ('obj', data.area_resref, data.list_name, data.list_index)
        if data is not None and hasattr(data, 'key'):
            return ('entry', data.key)
        text = str(tree_ctrl.GetItemText(item) or '')
        if text.endswith(')') and ' (' in text:
            base, tail = text.rsplit(' (', 1)
            if tail[:-1].isdigit():
                text = base
        return ('cat', text)

    def _snapshot_tree_expanded(self, tree_ctrl):
        expanded = set()
        root = tree_ctrl.GetRootItem()
        if not root or not root.IsOk():
            return expanded

        def _walk(item, path):
            if path and tree_ctrl.IsExpanded(item):
                expanded.add(path)
            child, cookie = tree_ctrl.GetFirstChild(item)
            while child and child.IsOk():
                _walk(child, path + (self._tree_node_key(tree_ctrl, child),))
                child, cookie = tree_ctrl.GetNextChild(item, cookie)

        _walk(root, ())
        return expanded

    def _restore_tree_expanded(self, tree_ctrl, expanded, lazy_areas=False):
        if not expanded:
            return
        root = tree_ctrl.GetRootItem()
        if not root or not root.IsOk():
            return

        def _walk(item, path):
            if path and path in expanded:
                if lazy_areas:
                    first, _c = tree_ctrl.GetFirstChild(item)
                    if first and first.IsOk():
                        fdata = tree_ctrl.GetItemData(first)
                        if isinstance(fdata, tuple) and len(fdata) == 2 and fdata[0] == '__lazy_area__':
                            area_resref = fdata[1]
                            tree_ctrl.DeleteChildren(item)
                            self._populate_area_tree_items(
                                tree_ctrl, item, area_resref, expand_categories=False,
                            )
                tree_ctrl.Expand(item)
            child, cookie = tree_ctrl.GetFirstChild(item)
            while child and child.IsOk():
                _walk(child, path + (self._tree_node_key(tree_ctrl, child),))
                child, cookie = tree_ctrl.GetNextChild(item, cookie)

        _walk(root, ())

    def _rebuild_module_tree(self):
        expanded = self._snapshot_tree_expanded(self.module_tree)
        self.module_tree.Freeze()
        try:
            self.module_tree.DeleteAllItems()
            root = self.module_tree.AddRoot('Module')
            buckets = [
                ('Areas', ('ARE',)),
                ('Conversations', ('DLG',)),
                ('Scripts', ('NSS',)),
                ('Creatures', ('UTC', 'BIC')),
                ('Items', ('UTI',)),
                ('Placeables & Doors', ('UTP', 'UTD')),
                ('Waypoints & Triggers', ('UTW', 'UTT')),
                ('Encounters, Sounds & Stores', ('UTE', 'UTS', 'UTM')),
                ('Journal & Factions', ('JRL', 'FAC')),
            ]
            mod_entries = self.library.list_entries(source='module')
            assigned = set()
            for title, exts in buckets:
                matched = [e for e in mod_entries if e.ext.upper() in exts]
                if not matched:
                    continue
                cat = self.module_tree.AppendItem(root, '{} ({})'.format(title, len(matched)))
                self.module_tree.SetItemData(cat, ('__module_category__', exts[0]))
                for e in matched:
                    item = self.module_tree.AppendItem(cat, e.name)
                    self.module_tree.SetItemData(item, e)
                    if e.ext.upper() == 'ARE':
                        placeholder = self.module_tree.AppendItem(item, 'Loading...')
                        self.module_tree.SetItemData(placeholder, ('__lazy_area__', e.resref.lower()))
                    assigned.add(e.key)
            others = [e for e in mod_entries if e.key not in assigned]
            if others:
                cat = self.module_tree.AppendItem(root, 'Other ({})'.format(len(others)))
                self.module_tree.SetItemData(cat, ('__module_category__', None))
                for e in others:
                    item = self.module_tree.AppendItem(cat, e.name)
                    self.module_tree.SetItemData(item, e)
            self._restore_tree_expanded(self.module_tree, expanded, lazy_areas=True)
        finally:
            self.module_tree.Thaw()
            self.module_tree.Refresh()

    def _load_area_git_gff(self, area_resref):
        git_entry = self.library.find_entry(area_resref, 'GIT')
        if git_entry is None:
            return None
        doc = self.library.workspace.get_document(git_entry.key)
        if doc is not None and doc.model is not None:
            return doc.model
        return self.library.parse_entry(git_entry)

    def _populate_area_tree_items(self, tree_ctrl, parent_item, area_resref, expand_categories=False):
        git_gff = self._load_area_git_gff(area_resref)
        categories = extract_area_contents(git_gff, area_resref, resolver=self.library.strrefs)
        if not categories:
            empty = tree_ctrl.AppendItem(parent_item, '(no placed objects)')
            tree_ctrl.SetItemData(empty, None)
            return
        for cat_label, refs in categories:
            cat_item = tree_ctrl.AppendItem(parent_item, '{} ({})'.format(cat_label, len(refs)))
            tree_ctrl.SetItemData(cat_item, None)
            for ref in refs:
                obj_item = tree_ctrl.AppendItem(cat_item, ref.display_text)
                tree_ctrl.SetItemData(obj_item, ref)
            if expand_categories:
                tree_ctrl.Expand(cat_item)

    def _refresh_area_tab(self):
        if not hasattr(self, 'area_tree'):
            return
        area_resref = self.doc_tabs.active_area_resref()
        prev_area = getattr(self, '_last_area_tree_resref', None)
        same_area = bool(area_resref and area_resref == prev_area)
        expanded = self._snapshot_tree_expanded(self.area_tree) if same_area else set()
        self._last_area_tree_resref = area_resref
        self.area_tree.Freeze()
        try:
            self.area_tree.DeleteAllItems()
            if not area_resref:
                self.area_tree_label.SetLabel('Area: (none)')
                return
            self.area_tree_label.SetLabel('Area: {}'.format(area_resref))
            root = self.area_tree.AddRoot(area_resref)
            self._populate_area_tree_items(
                self.area_tree, root, area_resref, expand_categories=not same_area,
            )
            if same_area:
                self._restore_tree_expanded(self.area_tree, expanded, lazy_areas=False)
        finally:
            self.area_tree.Thaw()
            self.area_tree.Refresh()

    def _refresh_module_tree_area(self, area_resref):
        if not hasattr(self, 'module_tree') or not area_resref:
            return
        target = str(area_resref).strip().lower()
        root = self.module_tree.GetRootItem()
        if not root or not root.IsOk():
            return
        cat, cat_cookie = self.module_tree.GetFirstChild(root)
        while cat and cat.IsOk():
            cat_data = self.module_tree.GetItemData(cat)
            if isinstance(cat_data, tuple) and len(cat_data) == 2 and cat_data == ('__module_category__', 'ARE'):
                area_item, area_cookie = self.module_tree.GetFirstChild(cat)
                while area_item and area_item.IsOk():
                    adata = self.module_tree.GetItemData(area_item)
                    if adata is not None and getattr(adata, 'resref', '').lower() == target:
                        first_child, _c = self.module_tree.GetFirstChild(area_item)
                        if first_child and first_child.IsOk():
                            fdata = self.module_tree.GetItemData(first_child)
                            if isinstance(fdata, tuple) and len(fdata) == 2 and fdata[0] == '__lazy_area__':
                                # Not yet expanded/loaded; will populate when expanded.
                                return
                        expanded_cats = set()
                        sub, sub_cookie = self.module_tree.GetFirstChild(area_item)
                        while sub and sub.IsOk():
                            if self.module_tree.IsExpanded(sub):
                                expanded_cats.add(self._tree_node_key(self.module_tree, sub))
                            sub, sub_cookie = self.module_tree.GetNextChild(area_item, sub_cookie)
                        was_expanded = self.module_tree.IsExpanded(area_item)
                        self.module_tree.Freeze()
                        try:
                            self.module_tree.DeleteChildren(area_item)
                            self._populate_area_tree_items(
                                self.module_tree, area_item, target, expand_categories=False,
                            )
                            sub, sub_cookie = self.module_tree.GetFirstChild(area_item)
                            while sub and sub.IsOk():
                                if self._tree_node_key(self.module_tree, sub) in expanded_cats:
                                    self.module_tree.Expand(sub)
                                sub, sub_cookie = self.module_tree.GetNextChild(area_item, sub_cookie)
                            if was_expanded:
                                self.module_tree.Expand(area_item)
                        finally:
                            self.module_tree.Thaw()
                            self.module_tree.Refresh()
                        return
                    area_item, area_cookie = self.module_tree.GetNextChild(cat, area_cookie)
                return
            cat, cat_cookie = self.module_tree.GetNextChild(root, cat_cookie)

    def _reveal_in_module_tree(self, entry_key):
        if not hasattr(self, 'module_tree') or entry_key is None:
            return False
        root = self.module_tree.GetRootItem()
        if not root or not root.IsOk():
            return False
        cat, cat_cookie = self.module_tree.GetFirstChild(root)
        while cat and cat.IsOk():
            item, item_cookie = self.module_tree.GetFirstChild(cat)
            while item and item.IsOk():
                data = self.module_tree.GetItemData(item)
                if data is not None and not isinstance(data, tuple) and getattr(data, 'key', None) == entry_key:
                    self.module_tree.Expand(cat)
                    self._suppress_tree_select = True
                    try:
                        self.module_tree.SelectItem(item)
                    finally:
                        self._suppress_tree_select = False
                    self.module_tree.EnsureVisible(item)
                    return True
                item, item_cookie = self.module_tree.GetNextChild(cat, item_cookie)
            cat, cat_cookie = self.module_tree.GetNextChild(root, cat_cookie)
        return False

    def _select_in_resource_list(self, entry_key):
        if not hasattr(self, 'resource_list') or entry_key is None:
            return False
        target_idx = -1
        for i, ent in enumerate(self._visible_entries):
            if getattr(ent, 'key', None) == entry_key:
                target_idx = i
                break
        if target_idx == -1:
            return False
        self._suppress_list_select = True
        try:
            row = self.resource_list.GetFirstSelected()
            while row != -1:
                if row != target_idx:
                    self.resource_list.SetItemState(row, 0, wx.LIST_STATE_SELECTED)
                row = self.resource_list.GetNextSelected(row)
            self.resource_list.Select(target_idx, True)
            self.resource_list.Focus(target_idx)
            self.resource_list.EnsureVisible(target_idx)
        finally:
            self._suppress_list_select = False
        return True

    def _reveal_entry_in_left_pane(self, entry):
        if entry is None:
            return
        left_nb = getattr(self, 'left_nb', None)
        page = left_nb.GetCurrentPage() if left_nb is not None else None
        if page is getattr(self, '_tree_tab', None):
            self._reveal_in_module_tree(entry.key)
        elif page is getattr(self, '_res_tab', None):
            if self._select_in_resource_list(entry.key):
                self._pending_select_entry_key = None
            else:
                self._pending_select_entry_key = entry.key

    def _on_module_tree_expanding(self, event):
        item = event.GetItem()
        if not item or not item.IsOk():
            event.Skip()
            return
        child, _cookie = self.module_tree.GetFirstChild(item)
        if child and child.IsOk():
            data = self.module_tree.GetItemData(child)
            if isinstance(data, tuple) and len(data) == 2 and data[0] == '__lazy_area__':
                area_resref = data[1]
                self.module_tree.DeleteChildren(item)
                self._populate_area_tree_items(
                    self.module_tree, item, area_resref, expand_categories=False,
                )
        event.Skip()

    def _on_module_tree_select(self, event):
        if getattr(self, '_suppress_tree_select', False) or getattr(self, '_right_click_pending', False):
            event.Skip()
            return
        item = event.GetItem()
        if item and item.IsOk():
            data = self.module_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._focus_area_object(data, open_props=False)
            elif data is not None and not isinstance(data, tuple):
                self._pending_focus_ref = None
                self._open_resource_entry(data)
        event.Skip()

    def _on_module_tree_activated(self, event):
        item = event.GetItem()
        if item and item.IsOk():
            data = self.module_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._focus_area_object(data, open_props=True)
        event.Skip()

    def _on_area_tree_select(self, event):
        item = event.GetItem()
        if item and item.IsOk():
            data = self.area_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._focus_area_object(data, open_props=False)
        event.Skip()

    def _on_area_tree_activated(self, event):
        item = event.GetItem()
        if item and item.IsOk():
            data = self.area_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._focus_area_object(data, open_props=True)
        event.Skip()

    def _on_area_tree_right_click(self, event):
        item = event.GetItem()
        if item and item.IsOk():
            self.area_tree.SelectItem(item)
            data = self.area_tree.GetItemData(item)
            if isinstance(data, AreaObjectRef):
                self._show_area_object_context_menu(data)

    def _focus_area_object(self, ref, open_props=False):
        if ref is None:
            return
        if self.doc_tabs.active_area_resref() != ref.area_resref:
            are_entry = self.library.find_entry(ref.area_resref, 'ARE')
            if are_entry is not None:
                self._open_resource_entry(are_entry, new_tab=False)
        viewer, nb, page_idx = self.doc_tabs.find_3d_viewer_for_area(ref.area_resref)
        if viewer is None:
            # Area loading is asynchronous; focus once the parse result opens it.
            self._pending_focus_ref = (ref, bool(open_props))
            return
        self._pending_focus_ref = None
        if nb is not None and page_idx >= 0 and nb.GetSelection() != page_idx:
            nb.SetSelection(page_idx)
        if open_props:
            viewer.open_object_properties(ref.list_name, ref.list_index)
        else:
            viewer.focus_object(ref.list_name, ref.list_index)

    def _apply_pending_focus(self, entry):
        pending = getattr(self, '_pending_focus_ref', None)
        if not pending or entry is None:
            return
        ref, open_props = pending
        if not is_area_entry(entry):
            return
        if str(getattr(entry, 'resref', '')).lower() != str(ref.area_resref).lower():
            return
        self._pending_focus_ref = None
        viewer, nb, page_idx = self.doc_tabs.find_3d_viewer_for_area(ref.area_resref)
        if viewer is None:
            return
        if nb is not None and page_idx >= 0 and nb.GetSelection() != page_idx:
            nb.SetSelection(page_idx)
        if open_props:
            viewer.open_object_properties(ref.list_name, ref.list_index)
        else:
            viewer.focus_object(ref.list_name, ref.list_index)

    def _show_area_object_context_menu(self, ref):
        menu = wx.Menu()
        focus_item = menu.Append(wx.ID_ANY, 'Focus in 3D')
        menu.Bind(wx.EVT_MENU, lambda _e: self._focus_area_object(ref, open_props=False), focus_item)
        props_item = menu.Append(wx.ID_ANY, 'Edit Instance Properties...')
        menu.Bind(wx.EVT_MENU, lambda _e: self._focus_area_object(ref, open_props=True), props_item)
        bp_entry = (
            self.library.find_entry(ref.template_resref, ref.blueprint_ext)
            if ref.template_resref else None
        )
        if bp_entry is not None:
            menu.AppendSeparator()
            open_bp_id = wx.NewIdRef()
            menu.Append(open_bp_id, 'Open Blueprint ({})'.format(bp_entry.name))
            self.Bind(wx.EVT_MENU, lambda _e, ent=bp_entry: self._open_resource_entry(ent, new_tab=False), id=open_bp_id)
            open_bp_tab_id = wx.NewIdRef()
            menu.Append(open_bp_tab_id, 'Open in New Tab')
            self.Bind(wx.EVT_MENU, lambda _e, ent=bp_entry: self._open_resource_entry(ent, new_tab=True), id=open_bp_tab_id)
        self.PopupMenu(menu)
        menu.Destroy()

    def on_find_in_module(self, event):
        if self.library.erf is None:
            return
        dlg = FindInModuleDialog(self, self.library, on_open_entry=self._open_resource_entry)
        dlg.ShowModal()
        dlg.Destroy()

    def on_find_references(self, event):
        if self.library.erf is None:
            return
        cur = self.viewers.current_entry
        initial = getattr(cur, 'resref', '') if cur is not None else ''
        dlg = None

        def _open_ref(entry):
            self._open_resource_entry(entry)
            target = dlg.query_ctrl.GetValue().strip() if dlg is not None else ''
            if target:
                nb = self.doc_tabs.active_notebook
                if nb is not None:
                    for i in range(nb.GetPageCount()):
                        page = nb.GetPage(i)
                        if hasattr(page, 'open_find'):
                            page.open_find(target)
                            break

        dlg = FindReferencesDialog(
            self, self.library, initial_target=initial,
            on_open_entry=_open_ref,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def on_find_orphans(self, event):
        if self.library.erf is None:
            return
        def _after_delete(count):
            self._request_filter()
            self._rebuild_module_tree()
            self._set_status('Removed {} unused resource(s)'.format(count))
        dlg = OrphanResourcesDialog(
            self, self.library,
            on_open_entry=self._open_resource_entry,
            on_deleted=_after_delete,
        )
        dlg.ShowModal()
        dlg.Destroy()

    def on_script_wizard(self, event):
        if self.library.erf is None:
            return
        dlg = ScriptWizardDialog(self)
        if dlg.ShowModal() == wx.ID_OK and dlg.result:
            resref, code = dlg.result
            entry = self.library.add_module_resource(
                resref, 'NSS', code.encode('latin1', errors='replace'),
            )
            self._open_resource_entry(entry)
            self._set_status('Created script ' + entry.name)
        dlg.Destroy()

    def on_creature_wizard(self, event):
        if self.library.erf is None:
            return
        import io
        from .aurora_wizards import CreatureWizardDialog
        dlg = CreatureWizardDialog(self, resources=self.library)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            gff = dlg.build_gff()
            resref = str(gff.getRoot().entries['TemplateResRef'][0])
        finally:
            dlg.Destroy()
        buf = io.BytesIO()
        gff.toFile(buf)
        entry = self.library.add_module_resource(resref, 'UTC', buf.getvalue(), source=self)
        self._request_filter(select_first=False)
        self._rebuild_module_tree()
        self._open_resource_entry(entry)
        self._set_status('Created creature ' + entry.name)

    def on_area_transition_wizard(self, event):
        if self.library.erf is None:
            return
        from .aurora_wizards import AreaTransitionWizardDialog
        dlg = AreaTransitionWizardDialog(self, self.library)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            dlg.apply_link(source=self)
            self._set_status('Linked area transition.')
        except Exception as exc:
            wx.MessageBox(str(exc), 'Area Transition Wizard', wx.OK | wx.ICON_ERROR, self)
        finally:
            dlg.Destroy()

    def on_build_module(self, event):
        if self.library.erf is None:
            return
        self._maybe_backup_module()
        comp_path = self.prefs.values.get('ScriptCompilerPath') or None
        comp_mode = self.prefs.values.get('ScriptCompilerMode')
        if comp_mode not in ('builtin', 'external'):
            comp_mode = 'builtin'
        nwn_dir = self.library.game_dir or self.prefs.values.get('NWNAppDir')
        from .module_maintenance_dialogs import BuildModuleDialog
        dlg = BuildModuleDialog(
            self, self.library,
            compiler_path=comp_path,
            nwn_dir=nwn_dir,
            compiler_mode=comp_mode,
            on_open_issue=self._open_build_issue,
        )
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def _open_build_issue(self, resource_name, line_no=0):
        name = str(resource_name or '').strip()
        if not name or '.' not in name or self.library is None:
            return
        resref, ext = name.rsplit('.', 1)
        entry = self.library.find_entry(resref, ext.upper())
        if entry is None:
            return
        self._open_resource_entry(entry)
        if line_no and int(line_no) > 0:
            panel = self.viewers.GetCurrentPage() if hasattr(self, 'viewers') else None
            if panel is not None and hasattr(panel, 'goto_line'):
                panel.goto_line(int(line_no))

    def on_module_wizard(self, _event):
        from .aurora_wizards import ModuleWizardDialog
        from neveredit.file.ERFFile import ERFFile
        dlg = ModuleWizardDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            resources = dlg.build_resources()
        finally:
            dlg.Destroy()
        save_dlg = wx.FileDialog(
            self, 'Save New Module',
            defaultFile='new_module.mod',
            wildcard='NWN Module (*.mod)|*.mod',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        try:
            if save_dlg.ShowModal() != wx.ID_OK:
                return
            path = save_dlg.GetPath()
        finally:
            save_dlg.Destroy()
        erf = ERFFile()
        erf.header.type = 'MOD '
        for resref, ext, raw in resources:
            erf.addResourceByName('{}.{}'.format(resref, ext.lower()), raw)
        erf.toFile(path)
        self.open_archive(path)

    def on_plot_wizard(self, _event):
        if self.library.erf is None:
            wx.MessageBox('Open a module first.', 'Plot Wizard', wx.OK | wx.ICON_INFORMATION, self)
            return
        from .aurora_wizards import (
            PlotWizardDialog,
            _gff_to_bytes,
            _make_gff,
            append_plot_to_journal_gff,
        )
        dlg = PlotWizardDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            items = dlg.build_resources()
            qparams = dlg.quest_params()
        finally:
            dlg.Destroy()
        for resref, ext, raw in items:
            self.library.add_module_resource(resref, ext, raw)
        jrl_entry = self.library.find_entry('module', 'JRL')
        jrl_gff = self.library.parse_entry(jrl_entry) if jrl_entry is not None else _make_gff('JRL ', {'Categories': ([], 'List')})
        if jrl_gff is not None and append_plot_to_journal_gff(
            jrl_gff,
            quest_tag=qparams['quest_tag'],
            quest_name=qparams['quest_name'],
            quest_type=qparams['quest_type'],
            item_name=qparams['item_name'],
            target_name=qparams['target_name'],
            xp_reward=qparams['xp_reward'],
        ):
            self.library.add_module_resource('module', 'JRL', _gff_to_bytes(jrl_gff))
        self._request_filter(select_first=False)
        self._rebuild_module_tree()
        self._set_status('Plot Wizard created {} resource(s) and updated module.jrl.'.format(len(items)))

    def on_item_wizard(self, _event):
        if self.library.erf is None:
            wx.MessageBox('Open a module first.', 'Item Wizard', wx.OK | wx.ICON_INFORMATION, self)
            return
        from .aurora_wizards import ItemWizardDialog, _gff_to_bytes
        dlg = ItemWizardDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            gff = dlg.build_gff()
            resref = str(gff.getRoot().entries['TemplateResRef'][0])
        finally:
            dlg.Destroy()
        entry = self.library.add_module_resource(resref, 'UTI', _gff_to_bytes(gff))
        self._request_filter(select_first=False)
        self._rebuild_module_tree()
        if entry is not None:
            self._open_resource_entry(entry)
            self._set_status('Item Wizard created {}.'.format(entry.name))

    def on_test_module(self, event):
        if self.library.erf is None or not self.library.archive_path:
            return
        nwn_dir = self.library.game_dir or self.prefs.values.get('NWNAppDir')
        ok, msg = launch_test_module(self.library.archive_path, nwn_dir=nwn_dir)
        self._set_status(msg)
        if not ok:
            wx.MessageBox(msg, 'Test Module', wx.OK | wx.ICON_WARNING, self)

    def on_export_dir(self, event):
        if self.library.erf is None:
            return
        dlg = wx.DirDialog(self, 'Export Module to Folder (Git Mode)')
        if dlg.ShowModal() == wx.ID_OK:
            path = dlg.GetPath()
            count = export_module_to_directory(self.library, path)
            msg = 'Exported {} resource(s) to {}.'.format(count, path)
            self._set_status(msg)
            wx.MessageBox(msg, 'Export to Folder', wx.OK | wx.ICON_INFORMATION, self)
        dlg.Destroy()

    def on_pack_dir(self, event):
        src_dlg = wx.DirDialog(self, 'Select Unpacked Module Folder')
        if src_dlg.ShowModal() != wx.ID_OK:
            src_dlg.Destroy()
            return
        src_dir = src_dlg.GetPath()
        src_dlg.Destroy()
        out_dlg = wx.FileDialog(
            self, 'Save Packed Module',
            defaultFile='packed.mod',
            wildcard='NWN Module / Save / HAK (*.mod;*.sav;*.hak;*.erf)|*.mod;*.sav;*.hak;*.erf|All files|*.*',
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if out_dlg.ShowModal() == wx.ID_OK:
            out_path = out_dlg.GetPath()
            count = pack_directory_to_module(src_dir, out_path)
            self._set_status('Packed {} resource(s) into {}'.format(count, os.path.basename(out_path)))
            self.open_module(out_path)
        out_dlg.Destroy()
