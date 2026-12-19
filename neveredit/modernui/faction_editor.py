"""Dedicated Faction (FAC) reputation matrix editor backed by EditWorkspace."""

import copy
import wx
import wx.grid

from neveredit.file.GFFFile import GFFStruct
from .entity_widgets import execute_gff_updates


class FactionEditorPanel(wx.Panel):
    """Interactive N x N Faction reputation matrix editor for ``repute.fac``."""

    def __init__(self, parent, gff, entry=None, workspace=None):
        super().__init__(parent)
        self.gff = gff
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )

        outer = wx.BoxSizer(wx.VERTICAL)
        if self.editable:
            bar = wx.BoxSizer(wx.HORIZONTAL)
            add_btn = wx.Button(self, -1, 'Add Faction', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(self, -1, 'Remove Selected Custom', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_faction)
            del_btn.Bind(wx.EVT_BUTTON, self._on_remove_faction)
            self.global_cb = wx.CheckBox(self, -1, 'Global Effect')
            self.global_cb.Bind(wx.EVT_CHECKBOX, self._on_props_changed)
            self.parent_choice = wx.Choice(self, -1, choices=['None'])
            self.parent_choice.Bind(wx.EVT_CHOICE, self._on_props_changed)
            bar.Add(add_btn, 0, wx.RIGHT, 4)
            bar.Add(del_btn, 0, wx.RIGHT, 10)
            bar.Add(self.global_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
            bar.Add(wx.StaticText(self, -1, 'Parent:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
            bar.Add(self.parent_choice, 0)
            outer.Add(bar, 0, wx.ALL, 4)

        self.grid = wx.grid.Grid(self, -1)
        self.grid.CreateGrid(0, 0)
        self.grid.EnableEditing(self.editable)
        self.grid.Bind(wx.grid.EVT_GRID_CELL_CHANGED, self._on_cell_changed)
        self.grid.Bind(wx.grid.EVT_GRID_SELECT_CELL, self._on_select_cell)
        outer.Add(self.grid, 1, wx.EXPAND)
        self.SetSizer(outer)
        self._populate()

    def _factions(self):
        return list(self.gff.getRoot().entries.get('FactionList', ([],))[0] or [])

    def _reps(self):
        return list(self.gff.getRoot().entries.get('RepList', ([],))[0] or [])

    def _populate(self):
        factions = self._factions()
        reps = self._reps()
        n = len(factions)
        if self.grid.GetNumberRows() > 0:
            self.grid.DeleteRows(0, self.grid.GetNumberRows())
        if self.grid.GetNumberCols() > 0:
            self.grid.DeleteCols(0, self.grid.GetNumberCols())
        if n == 0:
            return
        self.grid.AppendRows(n)
        self.grid.AppendCols(n)
        names = [str(f.entries.get('FactionName', ('Faction {}'.format(i),))[0] or '') for i, f in enumerate(factions)]
        for i, name in enumerate(names):
            self.grid.SetRowLabelValue(i, name)
            self.grid.SetColLabelValue(i, name)

        rep_map = {}
        for r in reps:
            if isinstance(r, GFFStruct):
                id1 = int(r.entries.get('FactionID1', (0,))[0] or 0)
                id2 = int(r.entries.get('FactionID2', (0,))[0] or 0)
                val = int(r.entries.get('FactionRep', (50,))[0] or 0)
                rep_map[(id1, id2)] = val

        for r in range(n):
            for c in range(n):
                val = 100 if r == c else rep_map.get((r, c), 50)
                self.grid.SetCellValue(r, c, str(val))
                if r == c:
                    self.grid.SetReadOnly(r, c, True)
                    self.grid.SetCellBackgroundColour(r, c, wx.Colour(230, 230, 235))
                elif val <= 10:
                    self.grid.SetCellBackgroundColour(r, c, wx.Colour(255, 200, 200))
                elif val >= 90:
                    self.grid.SetCellBackgroundColour(r, c, wx.Colour(200, 255, 205))
                else:
                    self.grid.SetCellBackgroundColour(r, c, wx.Colour(255, 255, 230))
        self.grid.AutoSizeColumns(False)

    def set_reputation(self, id1, id2, value):
        val = max(0, min(100, int(value)))
        reps = copy.deepcopy(self._reps())
        found = False
        for r in reps:
            if (int(r.entries.get('FactionID1', (-1,))[0]) == id1
                    and int(r.entries.get('FactionID2', (-1,))[0]) == id2):
                r.entries['FactionRep'] = (val, r.entries['FactionRep'][1])
                found = True
                break
        if not found:
            s = GFFStruct(0)
            s.add('FactionID1', int(id1), 'DWORD')
            s.add('FactionID2', int(id2), 'DWORD')
            s.add('FactionRep', val, 'DWORD')
            reps.append(s)
        execute_gff_updates(
            self.gff, [('RepList', 'List', reps)],
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Faction Rep',
        )
        self._populate()

    def add_faction(self, name='Custom Faction', global_effect=1):
        factions = copy.deepcopy(self._factions())
        reps = copy.deepcopy(self._reps())
        new_id = len(factions)
        f = GFFStruct(0)
        f.add('FactionName', str(name), 'CExoString')
        f.add('FactionGlobal', int(global_effect), 'WORD')
        f.add('FactionParentID', 0xFFFFFFFF, 'DWORD')
        factions.append(f)
        for other in range(new_id):
            for a, b in ((new_id, other), (other, new_id)):
                s = GFFStruct(0)
                s.add('FactionID1', a, 'DWORD')
                s.add('FactionID2', b, 'DWORD')
                s.add('FactionRep', 50, 'DWORD')
                reps.append(s)
        execute_gff_updates(
            self.gff, [('FactionList', 'List', factions), ('RepList', 'List', reps)],
            entry=self.entry, workspace=self.workspace, source=self, label='Add Faction',
        )
        self._populate()

    def _on_add_faction(self, _event):
        dlg = wx.TextEntryDialog(self, 'Faction name:', 'Add Faction', value='Custom Faction')
        if dlg.ShowModal() == wx.ID_OK and dlg.GetValue().strip():
            self.add_faction(dlg.GetValue().strip())
        dlg.Destroy()

    def remove_faction(self, index):
        """Remove custom faction at *index* (indices 0..4 are standard NWN factions)."""
        factions = copy.deepcopy(self._factions())
        if not (5 <= index < len(factions)):
            return False
        factions.pop(index)
        for f in factions:
            pid = int(f.entries.get('FactionParentID', (0xFFFFFFFF,))[0] or 0xFFFFFFFF)
            if pid == index:
                f.entries['FactionParentID'] = (0xFFFFFFFF, f.entries['FactionParentID'][1])
            elif pid != 0xFFFFFFFF and pid > index:
                f.entries['FactionParentID'] = (pid - 1, f.entries['FactionParentID'][1])
        new_reps = []
        for r in copy.deepcopy(self._reps()):
            id1 = int(r.entries.get('FactionID1', (-1,))[0])
            id2 = int(r.entries.get('FactionID2', (-1,))[0])
            if id1 == index or id2 == index:
                continue
            if id1 > index:
                r.entries['FactionID1'] = (id1 - 1, r.entries['FactionID1'][1])
            if id2 > index:
                r.entries['FactionID2'] = (id2 - 1, r.entries['FactionID2'][1])
            new_reps.append(r)
        execute_gff_updates(
            self.gff, [('FactionList', 'List', factions), ('RepList', 'List', new_reps)],
            entry=self.entry, workspace=self.workspace, source=self, label='Remove Faction',
        )
        self._populate()
        return True

    def set_faction_properties(self, index, global_effect=None, parent_id=None):
        """Update ``FactionGlobal`` and/or ``FactionParentID`` for faction *index*."""
        factions = copy.deepcopy(self._factions())
        if not (0 <= index < len(factions)):
            return False
        f = factions[index]
        if global_effect is not None:
            if 'FactionGlobal' in f.entries:
                f.entries['FactionGlobal'] = (1 if global_effect else 0, f.entries['FactionGlobal'][1])
            else:
                f.add('FactionGlobal', 1 if global_effect else 0, 'WORD')
        if parent_id is not None:
            pid = 0xFFFFFFFF if parent_id < 0 or parent_id == index else int(parent_id)
            if 'FactionParentID' in f.entries:
                f.entries['FactionParentID'] = (pid, f.entries['FactionParentID'][1])
            else:
                f.add('FactionParentID', pid, 'DWORD')
        execute_gff_updates(
            self.gff, [('FactionList', 'List', factions)],
            entry=self.entry, workspace=self.workspace, source=self, label='Edit Faction Properties',
        )
        self._populate()
        return True

    def _on_select_cell(self, event):
        row = event.GetRow()
        factions = self._factions()
        if self.editable and 0 <= row < len(factions):
            f = factions[row]
            self.global_cb.SetValue(bool(int(f.entries.get('FactionGlobal', (0,))[0] or 0)))
            names = ['None'] + [
                str(fac.entries.get('FactionName', ('Faction {}'.format(i),))[0] or '')
                for i, fac in enumerate(factions)
            ]
            self.parent_choice.Set(names)
            pid = int(f.entries.get('FactionParentID', (0xFFFFFFFF,))[0] or 0xFFFFFFFF)
            self.parent_choice.SetSelection(pid + 1 if 0 <= pid < len(factions) else 0)
        event.Skip()

    def _on_props_changed(self, _event):
        row = self.grid.GetGridCursorRow()
        if row < 0:
            return
        sel = self.parent_choice.GetSelection()
        parent_id = sel - 1 if sel > 0 else -1
        self.set_faction_properties(row, global_effect=self.global_cb.GetValue(), parent_id=parent_id)

    def _on_remove_faction(self, _event):
        row = self.grid.GetGridCursorRow()
        factions = self._factions()
        if row >= 5:
            self.remove_faction(row)
        elif len(factions) > 5:
            self.remove_faction(len(factions) - 1)

    def _on_cell_changed(self, event):
        r, c = event.GetRow(), event.GetCol()
        if r == c:
            return
        try:
            val = int(self.grid.GetCellValue(r, c).strip())
        except ValueError:
            self._populate()
            return
        self.set_reputation(r, c, val)
