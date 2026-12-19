"""Dedicated Aurora-style Palette (ITP) tree editor backed by EditWorkspace."""

import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import execute_gff_updates


class _PaletteNode:
    """In-memory node representing an ITP category or blueprint leaf."""

    def __init__(self, kind, name='', strref=0xFFFFFFFF, resref='', cr=None,
                 node_id=None, children=None):
        self.kind = kind  # 'category' or 'blueprint'
        self.name = str(name or '')
        self.strref = int(strref) if strref is not None else 0xFFFFFFFF
        self.resref = str(resref or '')
        self.cr = cr
        self.node_id = node_id
        self.children = list(children or [])

    def display_label(self, resolver=None):
        label = self.name
        if not label and self.strref not in (None, -1, 0xFFFFFFFF) and resolver is not None:
            label = resolver.lookup(self.strref) or ''
        if self.kind == 'category':
            return label or '(Unnamed Category)'
        base = label or self.resref or '(Unnamed Blueprint)'
        if self.resref and self.resref != base:
            return '{} [{}]'.format(base, self.resref)
        return base


def parse_itp_tree(gff):
    """Parse an ITP GFFFile's ``MAIN`` list into a list of :class:`_PaletteNode`."""
    if gff is None:
        return []
    root = gff.getRoot()
    main = root.entries.get('MAIN', ([],))[0] or []
    return [_parse_struct(st) for st in main if isinstance(st, GFFStruct)]


def _parse_struct(st):
    name = str(st.entries.get('NAME', ('',))[0] or '')
    strref = st.entries.get('STRREF', (0xFFFFFFFF,))[0]
    resref = str(st.entries.get('RESREF', ('',))[0] or '')
    cr = st.entries.get('CR', (None,))[0]
    node_id = st.entries.get('ID', (None,))[0]
    sub = st.entries.get('LIST', (None,))[0]
    if sub is not None or not resref:
        children = [_parse_struct(c) for c in (sub or []) if isinstance(c, GFFStruct)]
        return _PaletteNode(
            'category', name=name, strref=strref, node_id=node_id, children=children,
        )
    return _PaletteNode('blueprint', name=name, strref=strref, resref=resref, cr=cr)


def build_itp_structs(nodes):
    """Serialize a list of :class:`_PaletteNode` back into GFF ``MAIN`` structs."""
    out = []
    for idx, node in enumerate(nodes):
        out.append(_node_to_struct(node, idx))
    return out


def _node_to_struct(node, struct_id=0):
    st = GFFStruct(struct_id)
    if node.kind == 'category':
        if node.name:
            st.add('NAME', node.name, 'CExoString')
        elif node.strref not in (None, -1, 0xFFFFFFFF):
            st.add('STRREF', int(node.strref), 'DWORD')
        else:
            st.add('NAME', 'Category', 'CExoString')
        if node.node_id is not None:
            st.add('ID', int(node.node_id), 'BYTE')
        st.add('LIST', [_node_to_struct(c, i) for i, c in enumerate(node.children)], 'List')
    else:
        st.add('RESREF', str(node.resref).strip().lower(), 'ResRef')
        if node.name:
            st.add('NAME', node.name, 'CExoString')
        if node.strref not in (None, -1, 0xFFFFFFFF):
            st.add('STRREF', int(node.strref), 'DWORD')
        if node.cr is not None:
            st.add('CR', float(node.cr), 'FLOAT')
    return st


class ITPPaletteEditorPanel(wx.Panel):
    """Tree editor for NWN Palette (ITP) resources with category/blueprint management."""

    def __init__(self, parent, gff, resolver=None, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.resolver = resolver
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._nodes = parse_itp_tree(gff)
        self._item_to_node = {}
        self._selected_node = None

        self.tree = wx.TreeCtrl(self, -1, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT)
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_select)

        bar = wx.BoxSizer(wx.HORIZONTAL)
        self.add_cat_btn = wx.Button(self, -1, 'Add Category', style=wx.BU_EXACTFIT)
        self.add_bp_btn = wx.Button(self, -1, 'Add Blueprint', style=wx.BU_EXACTFIT)
        self.del_btn = wx.Button(self, -1, 'Delete', style=wx.BU_EXACTFIT)
        self.add_cat_btn.Bind(wx.EVT_BUTTON, self._on_add_category)
        self.add_bp_btn.Bind(wx.EVT_BUTTON, self._on_add_blueprint)
        self.del_btn.Bind(wx.EVT_BUTTON, self._on_delete)
        for btn in (self.add_cat_btn, self.add_bp_btn, self.del_btn):
            btn.Enable(self.editable)
            bar.Add(btn, 0, wx.RIGHT, 6)

        prop_grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        prop_grid.AddGrowableCol(1, 1)
        self.name_ctrl = wx.TextCtrl(self, -1, '')
        self.resref_ctrl = wx.TextCtrl(self, -1, '')
        self.update_btn = wx.Button(self, -1, 'Update Node', style=wx.BU_EXACTFIT)
        self.update_btn.Bind(wx.EVT_BUTTON, self._on_update_node)
        for ctrl in (self.name_ctrl, self.resref_ctrl, self.update_btn):
            ctrl.Enable(self.editable)
        prop_grid.Add(wx.StaticText(self, -1, 'Label / Name:'), 0, wx.ALIGN_CENTER_VERTICAL)
        prop_grid.Add(self.name_ctrl, 1, wx.EXPAND)
        prop_grid.Add(wx.StaticText(self, -1, 'Blueprint ResRef:'), 0, wx.ALIGN_CENTER_VERTICAL)
        prop_grid.Add(self.resref_ctrl, 1, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(bar, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        sizer.Add(prop_grid, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.update_btn, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self.SetSizer(sizer)
        self._rebuild_tree()

    def _rebuild_tree(self):
        self.tree.DeleteAllItems()
        self._item_to_node.clear()
        root = self.tree.AddRoot('Palette')
        for node in self._nodes:
            self._add_tree_node(root, node)

    def _add_tree_node(self, parent_item, node):
        item = self.tree.AppendItem(parent_item, node.display_label(self.resolver))
        self._item_to_node[item] = node
        for child in node.children:
            self._add_tree_node(item, child)
        if node.kind == 'category':
            self.tree.Expand(item)
        return item

    def _commit(self, label='Edit Palette'):
        execute_gff_updates(
            self.gff, [('MAIN', 'List', build_itp_structs(self._nodes))],
            entry=self.entry, workspace=self.workspace, source=self, label=label,
        )

    def _on_select(self, _event):
        item = self.tree.GetSelection()
        node = self._item_to_node.get(item) if item.IsOk() else None
        self._selected_node = node
        if node is None:
            self.name_ctrl.SetValue('')
            self.resref_ctrl.SetValue('')
            self.resref_ctrl.Enable(False)
            return
        self.name_ctrl.SetValue(node.name)
        self.resref_ctrl.SetValue(node.resref)
        self.resref_ctrl.Enable(self.editable and node.kind == 'blueprint')

    def add_category(self, name='New Category', parent_node=None):
        node = _PaletteNode('category', name=name)
        if parent_node is not None and parent_node.kind == 'category':
            parent_node.children.append(node)
        else:
            self._nodes.append(node)
        self._rebuild_tree()
        self._commit('Add Palette Category')
        return node

    def add_blueprint(self, resref, name='', parent_node=None):
        node = _PaletteNode('blueprint', name=name or resref, resref=str(resref).strip().lower())
        target = parent_node if (parent_node is not None and parent_node.kind == 'category') else None
        if target is None:
            if not self._nodes or self._nodes[0].kind != 'category':
                self._nodes.insert(0, _PaletteNode('category', name='Custom'))
            target = self._nodes[0]
        target.children.append(node)
        self._rebuild_tree()
        self._commit('Add Palette Blueprint')
        return node

    def _remove_node_from(self, container, target):
        for i, n in enumerate(container):
            if n is target:
                container.pop(i)
                return True
            if self._remove_node_from(n.children, target):
                return True
        return False

    def delete_node(self, node):
        if node is None:
            return False
        if self._remove_node_from(self._nodes, node):
            self._selected_node = None
            self._rebuild_tree()
            self._commit('Delete Palette Node')
            return True
        return False

    def _on_add_category(self, _event):
        if not self.editable:
            return
        parent = self._selected_node if (self._selected_node and self._selected_node.kind == 'category') else None
        self.add_category('New Category', parent_node=parent)

    def _on_add_blueprint(self, _event):
        if not self.editable:
            return
        parent = self._selected_node if (self._selected_node and self._selected_node.kind == 'category') else None
        resref = self.resref_ctrl.GetValue().strip() or 'new_blueprint'
        name = self.name_ctrl.GetValue().strip() or resref
        self.add_blueprint(resref, name=name, parent_node=parent)

    def _on_delete(self, _event):
        if self.editable and self._selected_node is not None:
            self.delete_node(self._selected_node)

    def _on_update_node(self, _event):
        if not self.editable or self._selected_node is None:
            return
        self._selected_node.name = self.name_ctrl.GetValue().strip()
        if self._selected_node.kind == 'blueprint':
            self._selected_node.resref = self.resref_ctrl.GetValue().strip().lower()
        self._rebuild_tree()
        self._commit('Edit Palette Node')
