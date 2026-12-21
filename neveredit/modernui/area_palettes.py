"""Tile and Object palette panels for the 3D area editor."""

import wx

from .dockable_inspector import ObjectInspectorPanel
from .model_preview import ModelPreview3D
from .object_models import ObjectModelResolver
from .object_palette_model import (
    CORE_OBJECT_CATEGORIES,
    build_object_palette,
    filter_palette_by_origin,
    filter_palette_nodes,
)
from .tile_lights_dialog import load_tile_light_colors
from .tileset_model import TilesetCatalog


TILE_MODES = (
    ('Terrains', 'terrain'),
    ('Crossers (Roads/Streams)', 'crosser'),
    ('Groups (Features)', 'group'),
    ('All Tiles (Raw)', 'raw'),
    ('Tile Lights (Paint)', 'tile_light'),
)

TILE_LIGHT_SLOTS = (
    ('Main Light 1', 'main_light1'),
    ('Main Light 2', 'main_light2'),
    ('Source Light 1', 'src_light1'),
    ('Source Light 2', 'src_light2'),
)


class TilePalettePanel(wx.Panel):
    """Palette of Terrains, Crossers, Groups, Raw Tiles, and Tile Lights."""

    def __init__(self, parent, catalog=None, on_select=None, resources=None):
        super().__init__(parent)
        self._catalog = catalog
        self._on_select = on_select
        self._resources = resources
        self._items = []

        self.tileset_label = wx.StaticText(self, -1, 'Tileset: (none)')
        self.tileset_label.SetFont(self.tileset_label.GetFont().Bold())

        self.mode_choice = wx.Choice(
            self, -1, choices=[label for label, _ in TILE_MODES],
        )
        self.mode_choice.SetSelection(0)
        self.mode_choice.Bind(wx.EVT_CHOICE, self._on_filter_changed)

        self.search = wx.SearchCtrl(self, -1)
        self.search.SetDescriptiveText('Filter tiles...')
        self.search.ShowCancelButton(True)
        self.search.Bind(wx.EVT_TEXT, self._on_filter_changed)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_search_cancel)

        self.list_box = wx.ListBox(self, -1)
        self.list_box.Bind(wx.EVT_LISTBOX, self._on_item_selected)

        # Orientation & height controls (used by Groups, Raw Tiles, Terrains)
        opts_sizer = wx.BoxSizer(wx.HORIZONTAL)
        opts_sizer.Add(wx.StaticText(self, -1, 'Rot:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.rot_choice = wx.Choice(self, -1, choices=['0°', '90°', '180°', '270°'])
        self.rot_choice.SetSelection(0)
        self.rot_choice.Bind(wx.EVT_CHOICE, self._on_option_changed)
        opts_sizer.Add(self.rot_choice, 0, wx.RIGHT, 8)

        opts_sizer.Add(wx.StaticText(self, -1, 'H:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.height_spin = wx.SpinCtrl(self, -1, value='0', min=0, max=5, size=(56, -1))
        self.height_spin.Bind(wx.EVT_SPINCTRL, self._on_option_changed)
        opts_sizer.Add(self.height_spin, 0, wx.RIGHT, 8)

        opts_sizer.Add(wx.StaticText(self, -1, 'Size:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.brush_size_choice = wx.Choice(self, -1, choices=['1x1', '2x2', '3x3'])
        self.brush_size_choice.SetSelection(0)
        self.brush_size_choice.Bind(wx.EVT_CHOICE, self._on_option_changed)
        opts_sizer.Add(self.brush_size_choice, 0)

        self.light_slot_row = wx.Panel(self)
        ls_sizer = wx.BoxSizer(wx.HORIZONTAL)
        ls_sizer.Add(wx.StaticText(self.light_slot_row, -1, 'Slot:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.light_slot_choice = wx.Choice(
            self.light_slot_row, -1, choices=[lbl for lbl, _ in TILE_LIGHT_SLOTS],
        )
        self.light_slot_choice.SetSelection(0)
        self.light_slot_choice.Bind(wx.EVT_CHOICE, self._on_option_changed)
        ls_sizer.Add(self.light_slot_choice, 1, wx.EXPAND)
        self.light_slot_row.SetSizer(ls_sizer)
        self.light_slot_row.Hide()

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.tileset_label, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.mode_choice, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        sizer.Add(self.light_slot_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        sizer.Add(self.search, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        sizer.Add(self.list_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 4)
        sizer.Add(opts_sizer, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(sizer)

        self.set_catalog(catalog)

    def set_catalog(self, catalog):
        self._catalog = catalog
        if catalog is None or not catalog.tiles:
            name = catalog.resref if catalog and catalog.resref else '(none)'
            self.tileset_label.SetLabel('Tileset: {}'.format(name))
        else:
            title = catalog.display_name or catalog.resref
            if catalog.resref and catalog.resref.casefold() not in title.casefold():
                title = '{} ({})'.format(title, catalog.resref)
            self.tileset_label.SetLabel('Tileset: {}'.format(title))
        self._rebuild_list()

    def clear_selection(self):
        self.list_box.SetSelection(wx.NOT_FOUND)

    def rotate_cw(self):
        self.rot_choice.SetSelection((self.rot_choice.GetSelection() + 1) % 4)
        self._emit_current()

    @property
    def current_mode(self):
        idx = self.mode_choice.GetSelection()
        if 0 <= idx < len(TILE_MODES):
            return TILE_MODES[idx][1]
        return 'terrain'

    @property
    def current_orientation(self):
        return max(0, self.rot_choice.GetSelection()) % 4

    @property
    def current_height(self):
        return int(self.height_spin.GetValue())

    @property
    def current_brush_size(self):
        return max(1, min(3, self.brush_size_choice.GetSelection() + 1))

    def _on_search_cancel(self, _event):
        self.search.SetValue('')
        self._rebuild_list()

    def _on_filter_changed(self, _event):
        self._rebuild_list()

    def _on_option_changed(self, _event):
        self._emit_current()

    def _rebuild_list(self):
        self.list_box.Clear()
        self._items = []
        mode = self.current_mode
        query = self.search.GetValue().strip().casefold()
        self.light_slot_row.Show(mode == 'tile_light')
        self.Layout()

        if mode == 'tile_light':
            colors = load_tile_light_colors(self._resources)
            source = [
                ('#{:02d} {}'.format(cid, name), ('tile_light', (cid, name)))
                for cid, name, _rgb in colors
            ]
        elif self._catalog is None:
            return
        elif mode == 'terrain':
            source = [
                (b.label or b.name, ('terrain', b))
                for b in self._catalog.terrains
            ]
        elif mode == 'crosser':
            source = [
                (b.label or b.name, ('crosser', b))
                for b in self._catalog.crossers
            ]
        elif mode == 'group':
            source = [
                ('{} ({}x{})'.format(b.label or b.name, b.cols, b.rows), ('group', b))
                for b in self._catalog.groups
            ]
        else:
            source = [
                ('#{:03d} {}'.format(t.tile_id, t.model or '(tile)'), ('raw', t))
                for t in self._catalog.all_tiles
            ]

        for label, payload in source:
            if query and query not in label.casefold():
                continue
            self._items.append(payload)
            self.list_box.Append(label)

    def _on_item_selected(self, _event):
        self._emit_current()

    def _emit_current(self):
        if self._on_select is None:
            return
        idx = self.list_box.GetSelection()
        if 0 <= idx < len(self._items):
            kind, obj = self._items[idx]
            if kind == 'tile_light':
                slot_idx = max(0, min(self.light_slot_choice.GetSelection(), len(TILE_LIGHT_SLOTS) - 1))
                slot_kwarg = TILE_LIGHT_SLOTS[slot_idx][1]
                cid, cname = obj
                self._on_select('tile_light', (slot_kwarg, cid, cname), 0, 0)
                return
            self._on_select(kind, obj, self.current_orientation, self.current_height)


class ObjectPalettePanel(wx.Panel):
    """Palette of placeable NWN blueprints grouped by category dropdown and tree."""

    def __init__(self, parent, resources=None, resolver=None, on_select=None,
                 on_blueprint_action=None):
        super().__init__(parent)
        self._resources = resources
        self._resolver = resolver
        self._on_select = on_select
        self._on_blueprint_action = on_blueprint_action
        self._cache = {}
        self._model_resolver = ObjectModelResolver(resources) if resources is not None else None

        self.category_choice = wx.Choice(
            self, -1, choices=[spec.label for spec in CORE_OBJECT_CATEGORIES],
        )
        self.category_choice.SetSelection(0)
        self.category_choice.Bind(wx.EVT_CHOICE, self._on_category_changed)

        self.source_choice = wx.Choice(
            self, -1, choices=['All', 'Standard', 'Custom'],
        )
        self.source_choice.SetSelection(0)
        self.source_choice.Bind(wx.EVT_CHOICE, self._on_category_changed)

        self.search = wx.SearchCtrl(self, -1)
        self.search.SetDescriptiveText('Filter objects...')
        self.search.ShowCancelButton(True)
        self.search.Bind(wx.EVT_TEXT, self._on_search_changed)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_search_cancel)

        self.tree = wx.TreeCtrl(
            self, -1,
            style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_SINGLE,
        )
        self._root = self.tree.AddRoot('Objects')
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_tree_selected)
        self.tree.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self._on_tree_right_click)

        self.preview_label = wx.StaticText(self, -1, 'Preview')
        self.preview = ModelPreview3D(
            self, resources=resources, size=(-1, 160), show_anim_controls=False,
        )
        self.preview.SetMinSize((-1, 160))

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        top_row.Add(self.category_choice, 1, wx.RIGHT, 4)
        top_row.Add(self.source_choice, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top_row, 0, wx.EXPAND | wx.ALL, 4)
        sizer.Add(self.search, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        sizer.Add(self.preview_label, 0, wx.LEFT | wx.RIGHT, 4)
        sizer.Add(self.preview, 0, wx.EXPAND | wx.ALL, 4)
        self.SetSizer(sizer)

        self._rebuild_tree()

    @property
    def current_category_key(self):
        idx = self.category_choice.GetSelection()
        if 0 <= idx < len(CORE_OBJECT_CATEGORIES):
            return CORE_OBJECT_CATEGORIES[idx].key
        return CORE_OBJECT_CATEGORIES[0].key

    def set_resources(self, resources, resolver=None):
        self._resources = resources
        self._resolver = resolver
        self._model_resolver = ObjectModelResolver(resources) if resources is not None else None
        self._cache.clear()
        self.preview.set_resources(resources)
        self.preview_label.SetLabel('Preview')
        self._rebuild_tree()

    def clear_selection(self):
        self.tree.Unselect()
        self.preview.set_model(None)
        self.preview_label.SetLabel('Preview')

    def _on_category_changed(self, _event):
        self._rebuild_tree()

    def _on_search_changed(self, _event):
        self._rebuild_tree()

    def _on_search_cancel(self, _event):
        self.search.SetValue('')
        self._rebuild_tree()

    def _get_roots(self, category_key):
        if category_key not in self._cache:
            self._cache[category_key] = build_object_palette(
                self._resources, category_key, resolver=self._resolver,
            )
        return self._cache[category_key]

    def _rebuild_tree(self):
        self.tree.DeleteChildren(self._root)
        category_key = self.current_category_key
        roots = self._get_roots(category_key)
        src_mode = ('all', 'standard', 'custom')[max(0, min(2, self.source_choice.GetSelection()))]
        roots = filter_palette_by_origin(roots, src_mode)
        query = self.search.GetValue().strip()
        filtered = filter_palette_nodes(roots, query) if query else roots
        self._populate(self._root, filtered)
        if query:
            self.tree.ExpandAll()

    def _populate(self, parent_item, nodes):
        for node in nodes:
            label = node.name
            if node.is_blueprint and node.resref and node.resref.casefold() != label.casefold():
                label = '{} [{}]'.format(label, node.resref)
            item = self.tree.AppendItem(parent_item, label)
            self.tree.SetItemData(item, node)
            if node.children:
                self._populate(item, node.children)

    def _update_preview(self, node):
        if node is None or not node.is_blueprint:
            self.preview.set_model(None)
            self.preview_label.SetLabel('Preview')
            return
        self.preview_label.SetLabel('Preview: {}'.format(node.name or node.resref))
        if self._model_resolver is None:
            self.preview.set_model(None)
            return
        try:
            models = self._model_resolver.resolve_models(
                node.category_key, template=node.resref,
            )
        except Exception:
            models = ()
        if not models:
            self.preview.set_model(None)
            return
        if len(models) == 1 and isinstance(models[0], str):
            self.preview.set_model(models[0])
        elif all(isinstance(m, str) for m in models):
            self.preview.set_model(models[0])
        else:
            self.preview.set_model_instances(models)

    def _on_tree_selected(self, event):
        item = event.GetItem()
        if not item.IsOk():
            return
        node = self.tree.GetItemData(item)
        self._update_preview(node)
        if self._on_select is None:
            return
        if node is not None and node.is_blueprint:
            self._on_select(node.category_key, node.resref, node.name)

    def _on_tree_right_click(self, event):
        if self._on_blueprint_action is None:
            return
        item = event.GetItem()
        node = self.tree.GetItemData(item) if (item and item.IsOk()) else None
        cat_key = self.current_category_key
        menu = wx.Menu()
        new_item = menu.Append(wx.ID_ANY, 'New Blueprint...')
        menu.Bind(wx.EVT_MENU, lambda _e: self._on_blueprint_action('new', cat_key, None), new_item)
        if node is not None and node.is_blueprint:
            edit_item = menu.Append(wx.ID_ANY, 'Edit Blueprint')
            menu.Bind(wx.EVT_MENU, lambda _e, r=node.resref: self._on_blueprint_action('edit', cat_key, r), edit_item)
            copy_item = menu.Append(wx.ID_ANY, 'Edit Copy...')
            menu.Bind(wx.EVT_MENU, lambda _e, r=node.resref: self._on_blueprint_action('copy', cat_key, r), copy_item)
            if getattr(node, 'source', 'game') == 'module':
                del_item = menu.Append(wx.ID_ANY, 'Delete Blueprint')
                menu.Bind(wx.EVT_MENU, lambda _e, r=node.resref: self._on_blueprint_action('delete', cat_key, r), del_item)
        self.PopupMenu(menu)
        menu.Destroy()


class AreaPalettePanel(wx.Panel):
    """Collapsible right-hand sidebar hosting the Tiles and Objects palettes."""

    def __init__(self, parent, catalog=None, resources=None, resolver=None,
                 on_select_tile=None, on_select_object=None, on_select_mode=None,
                 on_blueprint_action=None, git_gff=None, workspace=None, git_key=None):
        super().__init__(parent)
        self._on_select_mode = on_select_mode

        header = wx.BoxSizer(wx.HORIZONTAL)
        self.mode_label = wx.StaticText(
            self, -1, 'Tool: Select', style=wx.ST_ELLIPSIZE_END,
        )
        self.mode_label.SetMinSize((10, -1))
        self.mode_label.SetFont(self.mode_label.GetFont().Bold())
        self.select_btn = wx.Button(self, -1, 'Select', style=wx.BU_EXACTFIT)
        self.select_btn.Bind(wx.EVT_BUTTON, self._on_select_clicked)
        header.Add(self.mode_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 6)
        header.Add(self.select_btn, 0, wx.ALL, 4)

        self.notebook = wx.Notebook(self, -1)
        self.tile_palette = TilePalettePanel(
            self.notebook, catalog=catalog, on_select=on_select_tile, resources=resources,
        )
        self.object_palette = ObjectPalettePanel(
            self.notebook, resources=resources, resolver=resolver,
            on_select=on_select_object, on_blueprint_action=on_blueprint_action,
        )
        self.inspector = ObjectInspectorPanel(
            self.notebook, git_gff=git_gff, workspace=workspace, git_key=git_key,
        )
        self.notebook.AddPage(self.tile_palette, 'Tiles')
        self.notebook.AddPage(self.object_palette, 'Objects')
        self.notebook.AddPage(self.inspector, 'Inspector')

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(header, 0, wx.EXPAND)
        sizer.Add(self.notebook, 1, wx.EXPAND)
        self.SetSizer(sizer)

    def set_tool_label(self, text):
        self.mode_label.SetLabel(text)
        self.mode_label.SetToolTip(text)
        self.Layout()

    def clear_brush_selections(self):
        self.tile_palette.clear_selection()
        self.object_palette.clear_selection()

    def _on_select_clicked(self, _event):
        self.clear_brush_selections()
        self.set_tool_label('Tool: Select')
        if self._on_select_mode is not None:
            self._on_select_mode()
