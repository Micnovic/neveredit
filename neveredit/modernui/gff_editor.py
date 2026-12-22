"""Editable GFF tree + typed inspector panel (MVP-1 + MVP-2)."""

import wx
import wx.dataview

from neveredit.edit import (
    AddFieldCommand,
    DeleteFieldCommand,
    DeleteListItemCommand,
    GFFPath,
    GFF_TYPE_NAMES,
    INT_RANGES,
    InsertListItemCommand,
    ListItemStep,
    MoveListItemCommand,
    RenameFieldCommand,
    SetFieldValueCommand,
    SetStructTypeCommand,
    format_scalar_text,
    normalize_loc_string,
    parse_scalar_text,
    resolve_node,
    validate_field_label,
    validate_struct_id,
)
from neveredit.file.GFFFile import GFFStruct

from .gff_tree import populate_gff_tree, update_gff_tree_item


class _AddFieldDialog(wx.Dialog):
    """Dialog for adding a new field to a GFFStruct."""

    def __init__(self, parent, existing_labels):
        super().__init__(parent, title='Add GFF Field', style=wx.DEFAULT_DIALOG_STYLE)
        self._existing = set(existing_labels)

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, -1, 'Label:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.label_ctrl = wx.TextCtrl(self, -1, '', size=(220, -1))
        grid.Add(self.label_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(self, -1, 'Type:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.type_choice = wx.Choice(self, -1, choices=list(GFF_TYPE_NAMES))
        default_idx = GFF_TYPE_NAMES.index('CExoString') if 'CExoString' in GFF_TYPE_NAMES else 0
        self.type_choice.SetSelection(default_idx)
        grid.Add(self.type_choice, 1, wx.EXPAND)

        self.struct_id_label = wx.StaticText(self, -1, 'Struct ID:')
        self.struct_id_ctrl = wx.TextCtrl(self, -1, '0')
        grid.Add(self.struct_id_label, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.struct_id_ctrl, 1, wx.EXPAND)

        self.error_label = wx.StaticText(self, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        sizer.Add(self.error_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizer(sizer)

        self.type_choice.Bind(wx.EVT_CHOICE, self._on_type_changed)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._sync_struct_id_visibility()
        self.Fit()
        self.CentreOnParent()
        self.label_ctrl.SetFocus()

    def _sync_struct_id_visibility(self):
        is_struct = self.get_type_name() == 'Struct'
        self.struct_id_label.Show(is_struct)
        self.struct_id_ctrl.Show(is_struct)
        self.Layout()
        self.Fit()

    def _on_type_changed(self, event):
        self._sync_struct_id_visibility()
        event.Skip()

    def get_label(self):
        return self.label_ctrl.GetValue().strip()

    def get_type_name(self):
        idx = self.type_choice.GetSelection()
        if 0 <= idx < len(GFF_TYPE_NAMES):
            return GFF_TYPE_NAMES[idx]
        return 'CExoString'

    def get_initial_value(self):
        if self.get_type_name() == 'Struct':
            return GFFStruct(validate_struct_id(int(self.struct_id_ctrl.GetValue().strip(), 0)))
        return None

    def _on_ok(self, event):
        try:
            label = validate_field_label(self.get_label())
            if label in self._existing:
                raise ValueError('Field {!r} already exists'.format(label))
            if self.get_type_name() == 'Struct':
                validate_struct_id(int(self.struct_id_ctrl.GetValue().strip(), 0))
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
            self.Layout()
            self.Fit()
            return
        self.EndModal(wx.ID_OK)


class GFFEditorPanel(wx.Panel):
    """GFF tree viewer with structural editing controls and a bottom typed inspector."""

    def __init__(self, parent, parsed, resolver=None, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = parsed
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._selected_path = None
        self._path_map = {}

        splitter = wx.SplitterWindow(self, -1, style=wx.SP_LIVE_UPDATE)
        splitter.SetMinimumPaneSize(120)

        self.tree = wx.dataview.TreeListCtrl(splitter, -1)
        self._path_map = populate_gff_tree(self.tree, self.gff, self.resolver)
        self.tree.Bind(wx.dataview.EVT_TREELIST_SELECTION_CHANGED, self.on_select)
        self.tree.Bind(wx.dataview.EVT_TREELIST_ITEM_CONTEXT_MENU, self.on_context_menu)

        self.inspector = wx.Panel(splitter)
        self._build_inspector_shell()

        splitter.SplitHorizontally(self.tree, self.inspector, -200)
        splitter.SetSashGravity(0.75)

        outer = wx.BoxSizer(wx.VERTICAL)
        self._action_buttons = {}
        self.find_toggle_btn = None
        self.collapse_all_btn = None
        self.find_bar = None
        self.find_ctrl = None
        self.find_status = None
        self._find_sizer_item = None

        outer.Add(self._build_action_bar(), 0, wx.EXPAND | wx.ALL, 4)
        self.find_bar = self._build_find_bar()
        self.find_bar.Hide()
        self._find_sizer_item = outer.Add(
            self.find_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4,
        )
        self._find_sizer_item.Show(False)
        outer.Add(splitter, 1, wx.EXPAND)
        self.SetSizer(outer)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

        self._show_empty_inspector()
        self._update_action_states()

    def _on_destroy(self, event):
        if event.GetEventObject() is self and self.workspace is not None:
            self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None:
                self.gff = doc.model
            self._path_map = populate_gff_tree(self.tree, self.gff, self.resolver)
            self._selected_path = None
            self._show_empty_inspector()
            self._update_action_states()
            return
        if event.kind == 'document_changed':
            if event.structural:
                self._rebuild_tree(select_path=event.path)
                return
            if event.path is not None:
                item = self._path_map.get(event.path)
                if item is not None:
                    update_gff_tree_item(self.tree, item, self.gff, event.path, self.resolver)
                if self._selected_path == event.path:
                    self._load_inspector_for_path(event.path)

    def _collect_expanded_paths(self):
        expanded = set()
        for path, item in self._path_map.items():
            if item is not None and item.IsOk() and self.tree.IsExpanded(item):
                expanded.add(path)
        return expanded

    def _expand_ancestors(self, path):
        if path is None:
            return
        ancestors = []
        cur = path.parent
        while cur is not None:
            ancestors.append(cur)
            cur = cur.parent
        for anc in reversed(ancestors):
            item = self._path_map.get(anc)
            if item is not None and item.IsOk():
                self.tree.Expand(item)

    def _rebuild_tree(self, select_path=None):
        expanded = self._collect_expanded_paths()
        target = select_path if select_path is not None else self._selected_path
        self._path_map = populate_gff_tree(self.tree, self.gff, self.resolver)

        for path in sorted(expanded, key=lambda p: len(p.steps)):
            item = self._path_map.get(path)
            if item is not None and item.IsOk():
                self.tree.Expand(item)

        chosen = target
        while chosen is not None and chosen not in self._path_map:
            chosen = chosen.parent

        if chosen is not None and chosen in self._path_map:
            self._expand_ancestors(chosen)
            item = self._path_map[chosen]
            self.tree.Select(item)
            self.tree.EnsureVisible(item)
            self._selected_path = chosen
            self._load_inspector_for_path(chosen)
        else:
            self._selected_path = None
            self._show_empty_inspector()
        self._update_action_states()

    # ------------------------------------------------------------------
    # Structural editing toolbar & context menu (MVP-2)
    # ------------------------------------------------------------------
    def _build_action_bar(self):
        bar = wx.BoxSizer(wx.HORIZONTAL)
        if self.editable:
            specs = [
                ('add_field', 'Add Field...', self.on_add_field),
                ('rename', 'Rename...', self.on_rename_field),
                ('delete', 'Delete', self.on_delete_node),
                ('add_item', 'Add Item', self.on_add_list_item),
                ('duplicate', 'Duplicate', self.on_duplicate_list_item),
                ('move_up', 'Up', self.on_move_item_up),
                ('move_down', 'Down', self.on_move_item_down),
            ]
            for key, label, handler in specs:
                btn = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
                btn.Bind(wx.EVT_BUTTON, handler)
                bar.Add(btn, 0, wx.RIGHT, 4)
                self._action_buttons[key] = btn

        self.find_toggle_btn = wx.ToggleButton(self, -1, 'Find', style=wx.BU_EXACTFIT)
        self.find_toggle_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_toggle_find_bar)
        bar.Add(self.find_toggle_btn, 0, wx.RIGHT, 4)

        self.collapse_all_btn = wx.Button(self, -1, 'Collapse All', style=wx.BU_EXACTFIT)
        self.collapse_all_btn.Bind(wx.EVT_BUTTON, self.on_collapse_all)
        bar.Add(self.collapse_all_btn, 0, wx.RIGHT, 4)

        bar.AddStretchSpacer(1)
        return bar

    # ------------------------------------------------------------------
    # Find bar & Collapse All
    # ------------------------------------------------------------------
    def _build_find_bar(self):
        panel = wx.Panel(self)
        row = wx.WrapSizer(wx.HORIZONTAL)
        self.find_ctrl = wx.TextCtrl(panel, -1, '', size=(200, -1), style=wx.TE_PROCESS_ENTER)
        self.find_ctrl.SetHint('Find field or value...')
        self.find_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self.find_next())
        find_next_btn = wx.Button(panel, -1, 'Find Next', style=wx.BU_EXACTFIT)
        find_prev_btn = wx.Button(panel, -1, 'Find Prev', style=wx.BU_EXACTFIT)
        find_next_btn.Bind(wx.EVT_BUTTON, lambda _e: self.find_next())
        find_prev_btn.Bind(wx.EVT_BUTTON, lambda _e: self.find_prev())
        self.find_status = wx.StaticText(panel, -1, '')

        row.Add(self.find_ctrl, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(find_next_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(find_prev_btn, 0, wx.RIGHT | wx.BOTTOM, 4)
        row.Add(self.find_status, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT | wx.BOTTOM, 4)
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
        """Show the Find bar, populate *query*, and select the first match."""
        if self.find_bar is not None:
            if self.find_toggle_btn is not None:
                self.find_toggle_btn.SetValue(True)
            self.find_bar.Show(True)
            if self._find_sizer_item is not None:
                self._find_sizer_item.Show(True)
            self.Layout()
        if self.find_ctrl is not None:
            self.find_ctrl.SetValue(str(query or ''))
            self.find_ctrl.SetFocus()
        if query:
            return self.find_next(query)
        return None

    def _iter_tree_items(self):
        """Yield all TreeListItem nodes in depth-first visual order."""
        item = self.tree.GetFirstItem()
        while item is not None and item.IsOk():
            yield item
            item = self.tree.GetNextItem(item)

    def _item_matches(self, item, needle_lower):
        for col in range(self.tree.GetColumnCount()):
            if needle_lower in (self.tree.GetItemText(item, col) or '').lower():
                return True
        return False

    def _select_found_item(self, item, match_index, total_matches):
        path = self.tree.GetItemData(item)
        if isinstance(path, GFFPath):
            self._expand_ancestors(path)
            self._selected_path = path
            self._load_inspector_for_path(path)
        self.tree.Select(item)
        self.tree.EnsureVisible(item)
        self._update_action_states()
        if self.find_status is not None:
            self.find_status.SetLabel('{} / {}'.format(match_index + 1, total_matches))
        return path

    def _find_step(self, needle=None, backwards=False):
        query = (needle if needle is not None else (self.find_ctrl.GetValue() if self.find_ctrl else '')).strip()
        if not query:
            if self.find_status is not None:
                self.find_status.SetLabel('')
            return None
        needle_lower = query.lower()
        all_items = list(self._iter_tree_items())
        matches = [it for it in all_items if self._item_matches(it, needle_lower)]
        if not matches:
            if self.find_status is not None:
                self.find_status.SetLabel('No matches')
            return None

        sel = self.tree.GetSelection()
        if sel is not None and sel.IsOk() and sel in all_items:
            cur_pos = all_items.index(sel)
            if backwards:
                ordered = [i for i, it in enumerate(matches) if all_items.index(it) < cur_pos]
                pick_idx = ordered[-1] if ordered else len(matches) - 1
            else:
                ordered = [i for i, it in enumerate(matches) if all_items.index(it) > cur_pos]
                pick_idx = ordered[0] if ordered else 0
        else:
            pick_idx = len(matches) - 1 if backwards else 0

        return self._select_found_item(matches[pick_idx], pick_idx, len(matches))

    def find_next(self, needle=None):
        """Find and select the next matching GFF node, expanding its ancestors."""
        return self._find_step(needle=needle, backwards=False)

    def find_prev(self, needle=None):
        """Find and select the previous matching GFF node, expanding its ancestors."""
        return self._find_step(needle=needle, backwards=True)

    def collapse_all(self):
        """Collapse all container nodes in the GFF tree."""
        for path in sorted(self._path_map, key=lambda p: len(p.steps), reverse=True):
            item = self._path_map.get(path)
            if item is not None and item.IsOk() and self.tree.GetFirstChild(item).IsOk():
                self.tree.Collapse(item)

    def on_collapse_all(self, _event=None):
        self.collapse_all()

    def _selected_node(self):
        if self._selected_path is None:
            return None
        try:
            return resolve_node(self.gff, self._selected_path)
        except Exception:
            return None

    def _capabilities_for_node(self, node):
        caps = {
            'add_field': False,
            'rename': False,
            'delete': False,
            'add_item': False,
            'duplicate': False,
            'move_up': False,
            'move_down': False,
        }
        if not self.editable or node is None:
            return caps

        if node.kind in ('root_struct', 'struct_field', 'list_item'):
            caps['add_field'] = True
        if node.kind in ('field', 'struct_field', 'list_field') and node.parent_struct is not None:
            caps['rename'] = True
            caps['delete'] = True
        if node.kind == 'list_field':
            caps['add_item'] = True
        if node.kind == 'list_item':
            caps['delete'] = True
            caps['add_item'] = True
            caps['duplicate'] = True
            list_node = resolve_node(self.gff, node.path.parent)
            idx = node.path.steps[-1].index
            caps['move_up'] = idx > 0
            caps['move_down'] = idx + 1 < len(list_node.value)
        return caps

    def _update_action_states(self):
        if not self._action_buttons:
            return
        caps = self._capabilities_for_node(self._selected_node())
        for key, btn in self._action_buttons.items():
            btn.Enable(caps.get(key, False))

    def on_context_menu(self, event):
        if not self.editable:
            return
        item = event.GetItem()
        if item is not None and item.IsOk():
            self.tree.Select(item)
            path = self.tree.GetItemData(item)
            if isinstance(path, GFFPath):
                self._selected_path = path
                self._load_inspector_for_path(path)
                self._update_action_states()

        caps = self._capabilities_for_node(self._selected_node())
        menu = wx.Menu()
        items = [
            ('add_field', 'Add Field...', self.on_add_field),
            ('rename', 'Rename Field...', self.on_rename_field),
            ('add_item', 'Add List Item', self.on_add_list_item),
            ('duplicate', 'Duplicate List Item', self.on_duplicate_list_item),
            ('move_up', 'Move Item Up', self.on_move_item_up),
            ('move_down', 'Move Item Down', self.on_move_item_down),
            ('delete', 'Delete', self.on_delete_node),
        ]
        added = 0
        for key, label, handler in items:
            if not caps.get(key):
                continue
            mi = menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, handler, mi)
            added += 1
        if added:
            self.PopupMenu(menu)
        menu.Destroy()

    def on_add_field(self, event):
        node = self._selected_node()
        if not self.editable or node is None or node.kind not in ('root_struct', 'struct_field', 'list_item'):
            return
        dlg = _AddFieldDialog(self, node.value.entries.keys())
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            cmd = AddFieldCommand(
                self.gff,
                node.path,
                dlg.get_label(),
                dlg.get_type_name(),
                value=dlg.get_initial_value(),
            )
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
        finally:
            dlg.Destroy()

    def on_rename_field(self, event):
        node = self._selected_node()
        if not self.editable or node is None or node.parent_struct is None:
            return
        dlg = wx.TextEntryDialog(self, 'New field label:', 'Rename Field', node.field_label)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            new_label = dlg.GetValue().strip()
            if new_label == node.field_label:
                return
            cmd = RenameFieldCommand(self.gff, node.path, new_label)
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))
        finally:
            dlg.Destroy()

    def on_delete_node(self, event):
        node = self._selected_node()
        if not self.editable or node is None:
            return
        try:
            if node.kind == 'list_item':
                cmd = DeleteListItemCommand(self.gff, node.path)
            elif node.parent_struct is not None:
                cmd = DeleteFieldCommand(self.gff, node.path)
            else:
                return
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))

    def on_add_list_item(self, event):
        node = self._selected_node()
        if not self.editable or node is None:
            return
        try:
            if node.kind == 'list_field':
                cmd = InsertListItemCommand(self.gff, node.path)
            elif node.kind == 'list_item':
                idx = node.path.steps[-1].index + 1
                cmd = InsertListItemCommand(self.gff, node.path.parent, index=idx)
            else:
                return
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))

    def on_duplicate_list_item(self, event):
        node = self._selected_node()
        if not self.editable or node is None or node.kind != 'list_item':
            return
        try:
            idx = node.path.steps[-1].index + 1
            cmd = InsertListItemCommand(self.gff, node.path.parent, index=idx, item=node.value)
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))

    def on_move_item_up(self, event):
        self._move_selected_item(-1)

    def on_move_item_down(self, event):
        self._move_selected_item(1)

    def _move_selected_item(self, delta):
        node = self._selected_node()
        if not self.editable or node is None or node.kind != 'list_item':
            return
        if not node.path.steps or not isinstance(node.path.steps[-1], ListItemStep):
            return
        new_idx = node.path.steps[-1].index + delta
        try:
            cmd = MoveListItemCommand(self.gff, node.path, new_idx)
            self.workspace.execute_command(self.entry.key, cmd, source=self)
        except Exception as exc:
            self.error_label.SetLabel(str(exc))

    # ------------------------------------------------------------------
    # Inspector UI
    # ------------------------------------------------------------------
    def _build_inspector_shell(self):
        self.header_label = wx.StaticText(self.inspector, -1, 'Select a field to inspect or edit.')
        self.header_label.SetFont(self.header_label.GetFont().Bold())

        self.readonly_label = wx.StaticText(self.inspector, -1, '')
        self.readonly_label.SetForegroundColour(wx.Colour(160, 90, 0))
        if not self.editable:
            source = getattr(self.entry, 'source', 'read-only') if self.entry else 'read-only'
            self.readonly_label.SetLabel('Read-only ({})'.format(source))

        header_row = wx.BoxSizer(wx.HORIZONTAL)
        header_row.Add(self.header_label, 1, wx.ALIGN_CENTER_VERTICAL)
        header_row.Add(self.readonly_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)

        self.editor_host = wx.Panel(self.inspector)
        self.editor_sizer = wx.BoxSizer(wx.VERTICAL)
        self.editor_host.SetSizer(self.editor_sizer)

        self.error_label = wx.StaticText(self.inspector, -1, '')
        self.error_label.SetForegroundColour(wx.Colour(190, 30, 30))

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(header_row, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(wx.StaticLine(self.inspector), 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        sizer.Add(self.editor_host, 1, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.error_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self.inspector.SetSizer(sizer)

    def _clear_editor_host(self):
        self.editor_sizer.Clear(delete_windows=True)
        self.error_label.SetLabel('')

    def _show_empty_inspector(self):
        self._clear_editor_host()
        self.header_label.SetLabel('Select a node in the GFF tree.')
        self.inspector.Layout()

    def on_select(self, event):
        item = event.GetItem()
        path = self.tree.GetItemData(item) if (item is not None and item.IsOk()) else None
        if isinstance(path, GFFPath):
            self._selected_path = path
            self._load_inspector_for_path(path)
        else:
            self._selected_path = None
            self._show_empty_inspector()
        self._update_action_states()
        event.Skip()

    def _load_inspector_for_path(self, path):
        self._clear_editor_host()
        try:
            node = resolve_node(self.gff, path)
        except Exception as exc:
            self.header_label.SetLabel(path.display())
            self.error_label.SetLabel(str(exc))
            self.inspector.Layout()
            return

        self.header_label.SetLabel('{}  [{}]'.format(path.display(), node.type_name))

        if node.kind in ('root_struct', 'struct_field', 'list_item'):
            self._build_struct_editor(node)
        elif node.kind == 'list_field':
            count = len(node.value or [])
            msg = wx.StaticText(
                self.editor_host, -1,
                'List with {} item(s). Select an item to inspect or edit its fields.'.format(count),
            )
            self.editor_sizer.Add(msg, 0, wx.ALL, 4)
        elif node.type_name == 'CExoLocString':
            self._build_locstring_editor(node)
        else:
            self._build_scalar_editor(node)

        self.editor_host.Layout()
        self.inspector.Layout()

    def _build_struct_editor(self, node):
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self.editor_host, -1, 'Struct ID:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        ctrl = wx.TextCtrl(
            self.editor_host, -1, str(node.value.getType()),
            style=wx.TE_PROCESS_ENTER,
        )
        ctrl.Enable(self.editable)
        row.Add(ctrl, 1, wx.EXPAND)
        apply_btn = wx.Button(self.editor_host, -1, 'Apply')
        apply_btn.Enable(self.editable)
        row.Add(apply_btn, 0, wx.LEFT, 6)
        self.editor_sizer.Add(row, 0, wx.EXPAND)

        def on_apply(event):
            if not self.editable:
                return
            try:
                new_id = validate_struct_id(int(ctrl.GetValue().strip(), 0))
            except Exception as exc:
                self.error_label.SetLabel(str(exc))
                return
            self.error_label.SetLabel('')
            if new_id == node.value.getType():
                return
            cmd = SetStructTypeCommand(self.gff, node.path, new_id)
            self.workspace.execute_command(self.entry.key, cmd, source=self)

        apply_btn.Bind(wx.EVT_BUTTON, on_apply)
        ctrl.Bind(wx.EVT_TEXT_ENTER, on_apply)

    def _build_scalar_editor(self, node):
        multiline = node.type_name in ('CExoString', 'VOID')
        style = wx.TE_MULTILINE if multiline else wx.TE_PROCESS_ENTER
        ctrl = wx.TextCtrl(
            self.editor_host, -1, format_scalar_text(node.type_name, node.value),
            style=style,
        )
        ctrl.SetEditable(self.editable)

        hint_text = ''
        if node.type_name in INT_RANGES:
            low, high = INT_RANGES[node.type_name]
            hint_text = 'Range: {} .. {}'.format(low, high)
        elif node.type_name == 'ResRef':
            hint_text = 'Max 16 lowercase ASCII characters'
        elif node.type_name == 'VOID':
            hint_text = 'Space-separated hex bytes (e.g. 0A FF 10)'

        if multiline:
            self.editor_sizer.Add(ctrl, 1, wx.EXPAND)
            bottom = wx.BoxSizer(wx.HORIZONTAL)
            if hint_text:
                bottom.Add(wx.StaticText(self.editor_host, -1, hint_text), 1, wx.ALIGN_CENTER_VERTICAL)
            else:
                bottom.AddStretchSpacer(1)
            apply_btn = wx.Button(self.editor_host, -1, 'Apply')
            apply_btn.Enable(self.editable)
            bottom.Add(apply_btn, 0, wx.LEFT, 6)
            self.editor_sizer.Add(bottom, 0, wx.EXPAND | wx.TOP, 4)
        else:
            row = wx.BoxSizer(wx.HORIZONTAL)
            row.Add(ctrl, 1, wx.EXPAND)
            apply_btn = wx.Button(self.editor_host, -1, 'Apply')
            apply_btn.Enable(self.editable)
            row.Add(apply_btn, 0, wx.LEFT, 6)
            self.editor_sizer.Add(row, 0, wx.EXPAND)
            if hint_text:
                self.editor_sizer.Add(
                    wx.StaticText(self.editor_host, -1, hint_text),
                    0, wx.TOP, 4,
                )

        def on_apply(event):
            if not self.editable:
                return
            try:
                parsed_val = parse_scalar_text(node.type_name, ctrl.GetValue())
            except Exception as exc:
                self.error_label.SetLabel(str(exc))
                return
            self.error_label.SetLabel('')
            if parsed_val == node.value:
                return
            cmd = SetFieldValueCommand(self.gff, node.path, parsed_val)
            self.workspace.execute_command(self.entry.key, cmd, source=self)

        apply_btn.Bind(wx.EVT_BUTTON, on_apply)
        if not multiline:
            ctrl.Bind(wx.EVT_TEXT_ENTER, on_apply)

    def _build_locstring_editor(self, node):
        strref, pairs = normalize_loc_string(node.value)
        working = dict(pairs)

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        top_row.Add(wx.StaticText(self.editor_host, -1, 'StrRef:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        strref_ctrl = wx.TextCtrl(self.editor_host, -1, str(strref), size=(110, -1))
        strref_ctrl.SetEditable(self.editable)
        top_row.Add(strref_ctrl, 0, wx.RIGHT, 8)

        preview_text = ''
        if self.resolver is not None and strref >= 0:
            resolved = self.resolver.lookup(strref)
            if resolved is not None:
                preview_text = 'TLK: ' + resolved
        tlk_preview = wx.StaticText(self.editor_host, -1, preview_text)
        top_row.Add(tlk_preview, 1, wx.ALIGN_CENTER_VERTICAL)

        apply_btn = wx.Button(self.editor_host, -1, 'Apply')
        apply_btn.Enable(self.editable)
        top_row.Add(apply_btn, 0, wx.LEFT, 6)
        self.editor_sizer.Add(top_row, 0, wx.EXPAND | wx.BOTTOM, 4)

        loc_list = wx.ListCtrl(self.editor_host, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        loc_list.InsertColumn(0, 'LangID', width=70)
        loc_list.InsertColumn(1, 'Text', width=360)
        self.editor_sizer.Add(loc_list, 1, wx.EXPAND)

        def refresh_list():
            loc_list.DeleteAllItems()
            for lang_id in sorted(working):
                idx = loc_list.InsertItem(loc_list.GetItemCount(), str(lang_id))
                loc_list.SetItem(idx, 1, working[lang_id])

        refresh_list()

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        lang_ctrl = wx.TextCtrl(self.editor_host, -1, '0', size=(60, -1))
        text_ctrl = wx.TextCtrl(self.editor_host, -1, '')
        set_btn = wx.Button(self.editor_host, -1, 'Set')
        del_btn = wx.Button(self.editor_host, -1, 'Remove')
        for w in (lang_ctrl, text_ctrl, set_btn, del_btn):
            w.Enable(self.editable)
        edit_row.Add(wx.StaticText(self.editor_host, -1, 'LangID:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        edit_row.Add(lang_ctrl, 0, wx.RIGHT, 6)
        edit_row.Add(text_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        edit_row.Add(set_btn, 0, wx.RIGHT, 4)
        edit_row.Add(del_btn, 0)
        self.editor_sizer.Add(edit_row, 0, wx.EXPAND | wx.TOP, 4)

        def on_list_select(event):
            row = event.GetIndex()
            if 0 <= row < loc_list.GetItemCount():
                lang_ctrl.SetValue(loc_list.GetItemText(row, 0))
                text_ctrl.SetValue(loc_list.GetItemText(row, 1))
            event.Skip()

        def on_set_entry(event):
            try:
                lid = int(lang_ctrl.GetValue().strip(), 0)
                if lid < 0:
                    raise ValueError('LangID must be >= 0')
            except Exception as exc:
                self.error_label.SetLabel(str(exc))
                return
            self.error_label.SetLabel('')
            working[lid] = text_ctrl.GetValue()
            refresh_list()

        def on_del_entry(event):
            try:
                lid = int(lang_ctrl.GetValue().strip(), 0)
            except Exception:
                return
            working.pop(lid, None)
            refresh_list()

        def on_apply(event):
            if not self.editable:
                return
            try:
                new_strref = int(strref_ctrl.GetValue().strip(), 0)
                new_val = normalize_loc_string((new_strref, sorted(working.items())))
            except Exception as exc:
                self.error_label.SetLabel(str(exc))
                return
            self.error_label.SetLabel('')
            if new_val == normalize_loc_string(node.value):
                return
            cmd = SetFieldValueCommand(self.gff, node.path, new_val)
            self.workspace.execute_command(self.entry.key, cmd, source=self)

        loc_list.Bind(wx.EVT_LIST_ITEM_SELECTED, on_list_select)
        set_btn.Bind(wx.EVT_BUTTON, on_set_entry)
        del_btn.Bind(wx.EVT_BUTTON, on_del_entry)
        apply_btn.Bind(wx.EVT_BUTTON, on_apply)
