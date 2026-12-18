"""Global Find in Module search (wx-free core + dialog)."""

from dataclasses import dataclass
from typing import List
import wx

from neveredit.file.GFFFile import GFFFile


@dataclass(frozen=True)
class SearchHit:
    """One match returned by :func:`search_module_resources`."""

    entry: object
    location: str
    snippet: str


def search_module_resources(
    library,
    query,
    search_names=True,
    search_scripts=True,
    search_dialogs=True,
    search_gff_tags=True,
) -> List[SearchHit]:
    """Search module resources by name, script text, DLG text, and GFF tags."""
    needle = str(query or '').strip().lower()
    if not needle or library is None:
        return []

    hits: List[SearchHit] = []
    for entry in library.list_entries(source='module'):
        ext = entry.ext.upper()
        if search_names and needle in entry.name.lower():
            hits.append(SearchHit(entry, 'Resource Name', entry.name))

        if search_scripts and ext in ('NSS', 'TXT', 'INI', '2DA'):
            try:
                text = library.read_bytes(entry).decode('latin1', errors='replace')
            except Exception:
                continue
            for line_no, line in enumerate(text.splitlines(), 1):
                if needle in line.lower():
                    hits.append(SearchHit(entry, 'Line {}'.format(line_no), line.strip()[:120]))
                    break

        elif search_dialogs and ext == 'DLG':
            try:
                gff = library.parse_entry(entry)
                if isinstance(gff, GFFFile) and gff.getRoot() is not None:
                    root = gff.getRoot()
                    for list_name in ('EntryList', 'ReplyList'):
                        for idx, st in enumerate(root.entries.get(list_name, ([],))[0] or []):
                            txt = str(st.entries.get('Text', ('',))[0] or '')
                            if needle in txt.lower():
                                hits.append(SearchHit(
                                    entry, '{}[{}]'.format(list_name, idx), txt[:120],
                                ))
                                break
            except Exception:
                pass

        elif search_gff_tags and ext in (
            'ARE', 'GIT', 'IFO', 'UTC', 'UTI', 'UTP', 'UTD', 'UTW', 'UTT', 'UTS', 'UTE', 'UTM', 'JRL',
        ):
            try:
                gff = library.parse_entry(entry)
                if isinstance(gff, GFFFile) and gff.getRoot() is not None:
                    root = gff.getRoot()
                    for field in ('Tag', 'Mod_Tag', 'TemplateResRef', 'Conversation'):
                        val = str(root.entries.get(field, ('',))[0] or '')
                        if val and needle in val.lower():
                            hits.append(SearchHit(entry, field, val[:120]))
                            break
            except Exception:
                pass

    return hits


class FindInModuleDialog(wx.Dialog):
    """Dialog for searching across all resources in the open module."""

    def __init__(self, parent, library, on_open_entry=None):
        super().__init__(
            parent, -1, 'Find in Module',
            size=(640, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.library = library
        self._on_open_entry = on_open_entry
        self._hits: List[SearchHit] = []

        top = wx.BoxSizer(wx.HORIZONTAL)
        self.query_ctrl = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.query_ctrl.SetDescriptiveText('Search tag, script, dialogue, resource name...')
        self.query_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_search)
        search_btn = wx.Button(self, -1, 'Search')
        search_btn.Bind(wx.EVT_BUTTON, self._on_search)
        top.Add(self.query_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
        top.Add(search_btn, 0)

        scopes = wx.BoxSizer(wx.HORIZONTAL)
        self.cb_names = wx.CheckBox(self, -1, 'Names')
        self.cb_scripts = wx.CheckBox(self, -1, 'Scripts/Text')
        self.cb_dialogs = wx.CheckBox(self, -1, 'Dialogues')
        self.cb_tags = wx.CheckBox(self, -1, 'GFF Tags')
        for cb in (self.cb_names, self.cb_scripts, self.cb_dialogs, self.cb_tags):
            cb.SetValue(True)
            scopes.Add(cb, 0, wx.RIGHT, 10)

        self.results = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.results.InsertColumn(0, 'Resource', width=160)
        self.results.InsertColumn(1, 'Location', width=120)
        self.results.InsertColumn(2, 'Match', width=320)
        self.results.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)

        self.status = wx.StaticText(self, -1, '')
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(scopes, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(self.results, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.status, 0, wx.ALL, 8)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def _on_search(self, _event):
        self._hits = search_module_resources(
            self.library,
            self.query_ctrl.GetValue(),
            search_names=bool(self.cb_names.GetValue()),
            search_scripts=bool(self.cb_scripts.GetValue()),
            search_dialogs=bool(self.cb_dialogs.GetValue()),
            search_gff_tags=bool(self.cb_tags.GetValue()),
        )
        self.results.DeleteAllItems()
        for hit in self._hits:
            r = self.results.InsertItem(self.results.GetItemCount(), hit.entry.name)
            self.results.SetItem(r, 1, hit.location)
            self.results.SetItem(r, 2, hit.snippet)
        self.status.SetLabel('{} match(es) found.'.format(len(self._hits)))

    def _on_activate(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self._hits) and callable(self._on_open_entry):
            self._on_open_entry(self._hits[idx].entry)
