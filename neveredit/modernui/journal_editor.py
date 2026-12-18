"""Dedicated Journal (JRL) tree editor backed by EditWorkspace."""

import copy
import wx

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import execute_gff_updates, get_loc_text, set_loc_text


class JournalEditorPanel(wx.Panel):
    """Aurora-style Journal (JRL) editor for quest categories and entries."""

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
        self._selected = None  # ('cat', ci) or ('entry', ci, ei)

        bar = wx.BoxSizer(wx.HORIZONTAL)
        if self.editable:
            for label, handler in (
                ('Add Category', self._on_add_cat),
                ('Add Entry', self._on_add_entry),
                ('Delete', self._on_delete),
            ):
                btn = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
                btn.Bind(wx.EVT_BUTTON, handler)
                bar.Add(btn, 0, wx.RIGHT, 4)

        splitter = wx.SplitterWindow(self, -1)
        self.tree = wx.TreeCtrl(splitter, -1, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT)
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_select)

        detail = wx.Panel(splitter)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1, 1)
        grid.AddGrowableRow(4, 1)

        grid.Add(wx.StaticText(detail, -1, 'Name / Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.name_ctrl = wx.TextCtrl(detail, -1, '')
        grid.Add(self.name_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(detail, -1, 'Tag:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.tag_ctrl = wx.TextCtrl(detail, -1, '')
        grid.Add(self.tag_ctrl, 1, wx.EXPAND)

        grid.Add(wx.StaticText(detail, -1, 'XP / Entry ID:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.num_ctrl = wx.SpinCtrl(detail, -1, min=0, max=999999, initial=0)
        grid.Add(self.num_ctrl, 0)

        grid.Add(wx.StaticText(detail, -1, 'Completes Quest:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.end_cb = wx.CheckBox(detail, -1, 'End')
        grid.Add(self.end_cb, 0)

        grid.Add(wx.StaticText(detail, -1, 'Text / Comment:'), 0, wx.ALIGN_TOP)
        self.text_ctrl = wx.TextCtrl(detail, -1, '', style=wx.TE_MULTILINE)
        grid.Add(self.text_ctrl, 1, wx.EXPAND)

        d_sizer = wx.BoxSizer(wx.VERTICAL)
        d_sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 8)
        if self.editable:
            apply_btn = wx.Button(detail, -1, 'Apply')
            apply_btn.Bind(wx.EVT_BUTTON, lambda _e: self.apply_selected())
            d_sizer.Add(apply_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        detail.SetSizer(d_sizer)

        splitter.SplitVertically(self.tree, detail, 240)
        outer = wx.BoxSizer(wx.VERTICAL)
        if self.editable:
            outer.Add(bar, 0, wx.EXPAND | wx.ALL, 4)
        outer.Add(splitter, 1, wx.EXPAND)
        self.SetSizer(outer)
        self._populate()

    def _categories(self):
        root = self.gff.getRoot()
        return list(root.entries.get('Categories', ([],))[0] or [])

    def _commit_categories(self, cats, label='Edit Journal'):
        execute_gff_updates(
            self.gff, [('Categories', 'List', cats)],
            entry=self.entry, workspace=self.workspace, source=self, label=label,
        )
        self._populate()

    def _populate(self):
        self.tree.DeleteAllItems()
        root_item = self.tree.AddRoot('Journal')
        for ci, cat in enumerate(self._categories()):
            cname = get_loc_text(cat, 'Name') or str(cat.entries.get('Tag', ('Category',))[0] or 'Category')
            c_item = self.tree.AppendItem(root_item, cname)
            self.tree.SetItemData(c_item, ('cat', ci))
            for ei, ent in enumerate(cat.entries.get('EntryList', ([],))[0] or []):
                eid = int(ent.entries.get('ID', (0,))[0] or 0)
                end_mark = ' [END]' if int(ent.entries.get('End', (0,))[0] or 0) else ''
                e_item = self.tree.AppendItem(c_item, 'Entry #{}{}'.format(eid, end_mark))
                self.tree.SetItemData(e_item, ('entry', ci, ei))
            self.tree.Expand(c_item)

    def _on_select(self, event):
        item = event.GetItem()
        data = self.tree.GetItemData(item) if item and item.IsOk() else None
        self._selected = data
        cats = self._categories()
        if not data:
            return
        if data[0] == 'cat':
            cat = cats[data[1]]
            self.name_ctrl.Enable(self.editable)
            self.tag_ctrl.Enable(self.editable)
            self.end_cb.Enable(False)
            self.name_ctrl.SetValue(get_loc_text(cat, 'Name'))
            self.tag_ctrl.SetValue(str(cat.entries.get('Tag', ('',))[0] or ''))
            self.num_ctrl.SetValue(int(cat.entries.get('XP', (0,))[0] or 0))
            self.text_ctrl.SetValue(str(cat.entries.get('Comment', ('',))[0] or ''))
        elif data[0] == 'entry':
            ent = cats[data[1]].entries.get('EntryList', ([],))[0][data[2]]
            self.name_ctrl.Enable(False)
            self.tag_ctrl.Enable(False)
            self.end_cb.Enable(self.editable)
            self.name_ctrl.SetValue('')
            self.tag_ctrl.SetValue('')
            self.num_ctrl.SetValue(int(ent.entries.get('ID', (0,))[0] or 0))
            self.end_cb.SetValue(bool(int(ent.entries.get('End', (0,))[0] or 0)))
            self.text_ctrl.SetValue(get_loc_text(ent, 'Text'))

    def add_category(self, name='New Quest', tag='q_new'):
        cats = copy.deepcopy(self._categories())
        cat = GFFStruct(0)
        cat.add('Name', (-1, [(0, name)]), 'CExoLocString')
        cat.add('Tag', tag, 'CExoString')
        cat.add('XP', 0, 'DWORD')
        cat.add('Priority', 0, 'DWORD')
        cat.add('Comment', '', 'CExoString')
        cat.add('EntryList', [], 'List')
        cats.append(cat)
        self._commit_categories(cats, label='Add Journal Category')

    def add_entry(self, cat_index, entry_id=10, text='Quest update', end=False):
        cats = copy.deepcopy(self._categories())
        if not (0 <= cat_index < len(cats)):
            return
        cat = cats[cat_index]
        if 'EntryList' not in cat.entries:
            cat.add('EntryList', [], 'List')
        ent = GFFStruct(0)
        ent.add('ID', int(entry_id), 'DWORD')
        ent.add('End', 1 if end else 0, 'WORD')
        ent.add('Text', (-1, [(0, text)]), 'CExoLocString')
        cat.entries['EntryList'][0].append(ent)
        self._commit_categories(cats, label='Add Journal Entry')

    def apply_selected(self):
        if not self.editable or not self._selected:
            return
        cats = copy.deepcopy(self._categories())
        if self._selected[0] == 'cat':
            cat = cats[self._selected[1]]
            cat.entries['Name'] = (set_loc_text(cat, 'Name', self.name_ctrl.GetValue()), cat.entries['Name'][1])
            cat.entries['Tag'] = (self.tag_ctrl.GetValue(), cat.entries['Tag'][1])
            if 'XP' in cat.entries:
                cat.entries['XP'] = (int(self.num_ctrl.GetValue()), cat.entries['XP'][1])
            else:
                cat.add('XP', int(self.num_ctrl.GetValue()), 'DWORD')
            if 'Comment' in cat.entries:
                cat.entries['Comment'] = (self.text_ctrl.GetValue(), cat.entries['Comment'][1])
            else:
                cat.add('Comment', self.text_ctrl.GetValue(), 'CExoString')
            self._commit_categories(cats, label='Edit Journal Category')
        elif self._selected[0] == 'entry':
            ent = cats[self._selected[1]].entries['EntryList'][0][self._selected[2]]
            ent.entries['ID'] = (int(self.num_ctrl.GetValue()), ent.entries['ID'][1])
            if 'End' in ent.entries:
                ent.entries['End'] = (1 if self.end_cb.GetValue() else 0, ent.entries['End'][1])
            else:
                ent.add('End', 1 if self.end_cb.GetValue() else 0, 'WORD')
            ent.entries['Text'] = (set_loc_text(ent, 'Text', self.text_ctrl.GetValue()), ent.entries['Text'][1])
            self._commit_categories(cats, label='Edit Journal Entry')

    def _on_add_cat(self, _event):
        self.add_category()

    def _on_add_entry(self, _event):
        if not self._selected:
            return
        ci = self._selected[1]
        self.add_entry(ci)

    def _on_delete(self, _event):
        if not self._selected:
            return
        cats = copy.deepcopy(self._categories())
        if self._selected[0] == 'cat':
            cats.pop(self._selected[1])
            self._commit_categories(cats, label='Delete Journal Category')
        elif self._selected[0] == 'entry':
            cats[self._selected[1]].entries['EntryList'][0].pop(self._selected[2])
            self._commit_categories(cats, label='Delete Journal Entry')
        self._selected = None
