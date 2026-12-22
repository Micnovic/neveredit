"""Auto-hiding multi-tab document host wrapping ViewerNotebook instances."""

import wx
import wx.aui

from .viewers import ViewerNotebook, release_mouse_capture_for


class DocumentTabsModel:
    """wx-free state model for open document tabs and auto-hiding tab bar."""

    def __init__(self):
        self.entries = [None]
        self.active_index = 0

    @property
    def tab_count(self):
        return len(self.entries)

    @property
    def active_entry(self):
        if not self.entries:
            return None
        return self.entries[max(0, min(self.active_index, len(self.entries) - 1))]

    def is_tab_bar_visible(self):
        return len(self.entries) > 1

    def find_tab_by_key(self, entry_key):
        for idx, ent in enumerate(self.entries):
            if ent is not None and ent.key == entry_key:
                return idx
        return -1

    def active_area_resref(self):
        ent = self.active_entry
        if ent is not None and str(getattr(ent, 'ext', '')).upper() in ('ARE', 'GIT'):
            return str(ent.resref).lower()
        return None

    def open_entry(self, entry, new_tab=False):
        """Decide how to open *entry* and update state.

        Returns ``(action, index)`` where *action* is ``'switch'``,
        ``'create'``, or ``'replace'``.
        """
        if entry is None:
            return ('noop', self.active_index)
        existing = self.find_tab_by_key(entry.key)
        if existing != -1:
            self.active_index = existing
            return ('switch', existing)
        if new_tab and self.active_entry is not None:
            self.entries.append(entry)
            self.active_index = len(self.entries) - 1
            return ('create', self.active_index)
        self.entries[self.active_index] = entry
        return ('replace', self.active_index)

    def select_tab(self, index):
        if not self.entries:
            return 0
        self.active_index = max(0, min(int(index), len(self.entries) - 1))
        return self.active_index

    def close_tab(self, index):
        """Close tab at *index*. Returns ``True`` if a tab was removed, ``False`` if cleared."""
        if not (0 <= index < len(self.entries)):
            return False
        if len(self.entries) <= 1:
            self.entries[0] = None
            self.active_index = 0
            return False
        self.entries.pop(index)
        if self.active_index >= len(self.entries):
            self.active_index = len(self.entries) - 1
        elif index < self.active_index:
            self.active_index -= 1
        return True

    def close_tab_by_key(self, entry_key):
        idx = self.find_tab_by_key(entry_key)
        if idx != -1:
            return self.close_tab(idx)
        return False

    def reset(self):
        self.entries = [None]
        self.active_index = 0

    def tab_label(self, index, is_dirty_cb=None):
        if not (0 <= index < len(self.entries)):
            return '(Empty)'
        ent = self.entries[index]
        if ent is None:
            return '(Empty)'
        prefix = ''
        if (is_dirty_cb is not None
                and getattr(ent, 'source', None) == 'module'
                and is_dirty_cb(ent.key)):
            prefix = '* '
        return prefix + ent.name


class DocumentTabsPanel(wx.Panel):
    """Host one or more :class:`ViewerNotebook` tabs with an auto-hiding top tab bar.

    When only one tab is open, the top tab strip is hidden so single-document
    viewing has zero extra chrome. Opening a second resource in a new tab shows
    the strip with close (``×``) buttons and dirty ``*`` indicators.
    """

    def __init__(self, parent, strrefs=None, resources=None,
                 on_open_resource=None, on_active_changed=None):
        super().__init__(parent)
        self._strrefs = strrefs
        self._resources = resources
        self._on_open_resource = on_open_resource
        self._on_active_changed = on_active_changed
        self._is_dirty_cb = None
        self.model = DocumentTabsModel()

        self._aui = wx.aui.AuiNotebook(
            self,
            style=(
                wx.aui.AUI_NB_TOP
                | wx.aui.AUI_NB_TAB_MOVE
                | wx.aui.AUI_NB_CLOSE_ON_ALL_TABS
                | wx.aui.AUI_NB_SCROLL_BUTTONS
            ),
        )
        self._aui.SetTabCtrlHeight(0)
        self._aui.Bind(wx.aui.EVT_AUINOTEBOOK_PAGE_CHANGED, self._on_aui_page_changed)
        self._aui.Bind(wx.aui.EVT_AUINOTEBOOK_PAGE_CLOSE, self._on_aui_page_close)
        self._aui.Bind(wx.aui.EVT_AUINOTEBOOK_DRAG_DONE, self._on_aui_drag_done)
        self._aui.Bind(wx.aui.EVT_AUINOTEBOOK_END_DRAG, self._on_aui_end_drag)
        self._syncing_aui = False
        self._tabs = []

        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(self._aui, 1, wx.EXPAND)
        self.SetSizer(root)

        self._create_notebook(show=True)
        self._rebuild_tab_bar()

    # ------------------------------------------------------------------
    # Properties & queries
    # ------------------------------------------------------------------
    @property
    def active_notebook(self):
        if not self._tabs:
            self._create_notebook(show=True)
        idx = max(0, min(self.model.active_index, len(self._tabs) - 1))
        return self._tabs[idx]

    @property
    def tab_count(self):
        return self.model.tab_count

    @property
    def active_index(self):
        return self.model.active_index

    @property
    def active_entry(self):
        return self.model.active_entry

    def is_tab_bar_visible(self):
        return self.model.is_tab_bar_visible()

    def find_tab_by_key(self, entry_key):
        return self.model.find_tab_by_key(entry_key)

    def active_area_resref(self):
        return self.model.active_area_resref()

    def find_3d_viewer_for_area(self, area_resref=None):
        """Return ``(Area3DViewer, ViewerNotebook, page_idx)`` for *area_resref*."""
        from .viewer_3d import Area3DViewer

        target = str(area_resref).lower() if area_resref else self.active_area_resref()
        candidates = [self.active_notebook] + [
            nb for nb in self._tabs if nb is not self.active_notebook
        ]
        for nb in candidates:
            ent = nb.current_entry
            if target is not None:
                if ent is None or str(getattr(ent, 'ext', '')).upper() not in ('ARE', 'GIT'):
                    continue
                if str(ent.resref).lower() != target:
                    continue
            for i in range(nb.GetPageCount()):
                page = nb.GetPage(i)
                if isinstance(page, Area3DViewer):
                    return page, nb, i
        return None, None, -1

    # ------------------------------------------------------------------
    # Tab lifecycle
    # ------------------------------------------------------------------
    def _create_notebook(self, show=True):
        nb = ViewerNotebook(
            self._aui,
            strrefs=self._strrefs,
            resources=self._resources,
            on_open_resource=self._on_open_resource,
        )
        nb.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._on_inner_page_changed)
        self._tabs.append(nb)
        self._syncing_aui = True
        try:
            self._aui.AddPage(nb, '(Empty)', select=show)
        finally:
            self._syncing_aui = False
        return nb

    def _on_aui_page_changed(self, event):
        if not self._syncing_aui:
            sel = event.GetSelection()
            if 0 <= sel < len(self._tabs):
                self.model.select_tab(sel)
                if self._on_active_changed is not None:
                    self._on_active_changed()
        event.Skip()

    def _on_aui_page_close(self, event):
        idx = event.GetSelection()
        event.Veto()
        if 0 <= idx < len(self._tabs):
            wx.CallAfter(self.close_tab, idx)

    def _on_inner_page_changed(self, event):
        if self._on_active_changed is not None:
            self._on_active_changed()
        event.Skip()

    def _sync_visibility(self):
        if not self._tabs:
            return
        idx = max(0, min(self.model.active_index, self._aui.GetPageCount() - 1))
        self._syncing_aui = True
        try:
            self._aui.SetSelection(idx)
            for i in range(self._aui.GetPageCount()):
                p = self._aui.GetPage(i)
                if p is not None:
                    p.Show(i == idx)
                    if i == idx:
                        p.Layout()
            self._aui.Layout()
            self._aui.Refresh()
        finally:
            self._syncing_aui = False

    def open_entry(self, entry, parsed, new_tab=False, force_reload=False,
                   area_payload=None, creature_payload=None):
        """Open *entry* in the active tab or in a new tab (deduplicating by key).

        Pass ``force_reload=True`` to rebuild an already-open tab's viewer
        (for example, after NWN game data finishes attaching).
        """
        action, idx = self.model.open_entry(entry, new_tab=new_tab)
        if action == 'noop':
            return
        if action == 'create':
            nb = self._create_notebook(show=True)
            nb.set_strrefs(self._strrefs)
            if creature_payload is not None:
                nb.show_entry(entry, parsed, area_payload=area_payload, creature_payload=creature_payload)
            elif area_payload is not None:
                nb.show_entry(entry, parsed, area_payload=area_payload)
            else:
                nb.show_entry(entry, parsed)
        elif action == 'replace' or (action == 'switch' and force_reload):
            nb = self._tabs[idx]
            nb.set_strrefs(self._strrefs)
            if creature_payload is not None:
                nb.show_entry(entry, parsed, area_payload=area_payload, creature_payload=creature_payload)
            elif area_payload is not None:
                nb.show_entry(entry, parsed, area_payload=area_payload)
            else:
                nb.show_entry(entry, parsed)
        self._sync_visibility()
        self._rebuild_tab_bar()
        if self._on_active_changed is not None:
            self._on_active_changed()

    def select_tab(self, index):
        self.model.select_tab(index)
        self._sync_visibility()
        self._rebuild_tab_bar()
        if self._on_active_changed is not None:
            self._on_active_changed()

    def close_tab(self, index):
        if not (0 <= index < len(self._tabs)):
            return
        removed = self.model.close_tab(index)
        if not removed:
            self._tabs[0].clear()
        else:
            self._tabs.pop(index)
            self._syncing_aui = True
            try:
                release_mouse_capture_for(self._aui.GetPage(index))
                self._aui.DeletePage(index)
            finally:
                self._syncing_aui = False
        self._sync_visibility()
        self._rebuild_tab_bar()
        if self._on_active_changed is not None:
            self._on_active_changed()

    def close_tab_by_key(self, entry_key):
        idx = self.model.find_tab_by_key(entry_key)
        if idx != -1:
            self.close_tab(idx)

    def reset(self):
        """Close all extra tabs and clear the remaining tab (e.g. on archive open)."""
        self.model.reset()
        while len(self._tabs) > 1:
            last_idx = len(self._tabs) - 1
            self._tabs.pop()
            self._syncing_aui = True
            try:
                release_mouse_capture_for(self._aui.GetPage(last_idx))
                self._aui.DeletePage(last_idx)
            finally:
                self._syncing_aui = False
        if self._tabs:
            self._tabs[0].clear()
        self._rebuild_tab_bar()
        if self._on_active_changed is not None:
            self._on_active_changed()

    def _on_aui_end_drag(self, event):
        event.Skip()
        wx.CallAfter(self._sync_order_from_aui)

    def _on_aui_drag_done(self, event):
        event.Skip()
        self._sync_order_from_aui()

    def _sync_order_from_aui(self):
        if self._syncing_aui:
            return
        count = self._aui.GetPageCount()
        if count != len(self._tabs) or count != len(self.model.entries):
            return
        page_to_entry = {nb: ent for nb, ent in zip(self._tabs, self.model.entries)}
        new_tabs = []
        new_entries = []
        for idx in range(count):
            page = self._aui.GetPage(idx)
            if page not in page_to_entry:
                return
            new_tabs.append(page)
            new_entries.append(page_to_entry[page])
        sel = self._aui.GetSelection()
        if not (0 <= sel < count):
            sel = self.model.active_index
        if new_tabs == self._tabs and sel == self.model.active_index:
            return
        self._tabs = new_tabs
        self.model.entries = new_entries
        self.model.active_index = sel
        if self._on_active_changed is not None:
            self._on_active_changed()

    def set_strrefs(self, resolver):
        self._strrefs = resolver
        for nb in self._tabs:
            nb.set_strrefs(resolver)

    def refresh_tab_titles(self, is_dirty_cb=None):
        if is_dirty_cb is not None:
            self._is_dirty_cb = is_dirty_cb
        self._rebuild_tab_bar()

    # ------------------------------------------------------------------
    # Tab bar rendering
    # ------------------------------------------------------------------
    def _rebuild_tab_bar(self):
        show_bar = self.model.is_tab_bar_visible()
        for idx in range(min(len(self._tabs), self._aui.GetPageCount())):
            self._aui.SetPageText(idx, self.model.tab_label(idx, self._is_dirty_cb))
        self._aui.SetTabCtrlHeight(-1 if show_bar else 0)
        self._aui.Layout()
        self.Layout()
        self.SendSizeEvent()
