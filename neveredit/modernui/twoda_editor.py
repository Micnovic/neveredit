"""Editable 2DA table grid panel backed by EditWorkspace."""

import wx
import wx.grid

from neveredit.edit import (
    DeleteTwoDARowCommand,
    InsertTwoDARowCommand,
    SetTwoDACellCommand,
)


class TwoDAEditorPanel(wx.Panel):
    """2DA table grid with cell editing, row add/delete and EditWorkspace sync."""

    def __init__(self, parent, parsed, entry=None, workspace=None):
        super().__init__(parent)
        self.twoda = parsed
        self.entry = entry
        self.workspace = workspace
        self.editable = bool(
            workspace is not None
            and entry is not None
            and parsed is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._updating = False

        self.grid = wx.grid.Grid(self, -1)
        self._rebuild_grid()
        self.grid.EnableEditing(self.editable)
        self.grid.Bind(wx.grid.EVT_GRID_CELL_CHANGED, self._on_cell_changed)

        sizer = wx.BoxSizer(wx.VERTICAL)
        if self.editable:
            bar = wx.BoxSizer(wx.HORIZONTAL)
            add_btn = wx.Button(self, -1, 'Add Row', style=wx.BU_EXACTFIT)
            del_btn = wx.Button(self, -1, 'Delete Row', style=wx.BU_EXACTFIT)
            add_btn.Bind(wx.EVT_BUTTON, self._on_add_row)
            del_btn.Bind(wx.EVT_BUTTON, self._on_delete_row)
            bar.Add(add_btn, 0, wx.RIGHT, 4)
            bar.Add(del_btn, 0)
            bar.AddStretchSpacer(1)
            sizer.Add(bar, 0, wx.EXPAND | wx.ALL, 4)
        sizer.Add(self.grid, 1, wx.EXPAND)
        self.SetSizer(sizer)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _rebuild_grid(self):
        self._updating = True
        try:
            labels = list(getattr(self.twoda, 'columnLabels', []))
            rows = list(self.twoda.getRows()) if hasattr(self.twoda, 'getRows') else []
            target_rows = max(1, len(rows))
            target_cols = max(1, len(labels))

            if self.grid.GetNumberRows() == 0 and self.grid.GetNumberCols() == 0:
                self.grid.CreateGrid(target_rows, target_cols)
            else:
                cur_rows = self.grid.GetNumberRows()
                if cur_rows < target_rows:
                    self.grid.AppendRows(target_rows - cur_rows)
                elif cur_rows > target_rows:
                    self.grid.DeleteRows(target_rows, cur_rows - target_rows)
                cur_cols = self.grid.GetNumberCols()
                if cur_cols < target_cols:
                    self.grid.AppendCols(target_cols - cur_cols)
                elif cur_cols > target_cols:
                    self.grid.DeleteCols(target_cols, cur_cols - target_cols)

            for column, label in enumerate(labels):
                self.grid.SetColLabelValue(column, str(label))
            for row_index, row in enumerate(rows):
                for column in range(len(labels)):
                    value = row[column] if column < len(row) else ''
                    self.grid.SetCellValue(row_index, column, str(value))
            if not rows:
                for column in range(target_cols):
                    self.grid.SetCellValue(0, column, '')
            self.grid.AutoSizeColumns()
            self.grid.SetRowLabelSize(60)
        finally:
            self._updating = False

    def set_cell_value(self, row_index, col_index, value):
        if not self.editable:
            return False
        if not (0 <= row_index < len(self.twoda.rows)):
            return False
        row = self.twoda.rows[row_index]
        old_val = row[col_index] if col_index < len(row) else ''
        cleaned = str(value).strip() or '****'
        if cleaned == old_val:
            return False
        cmd = SetTwoDACellCommand(self.twoda, row_index, col_index, cleaned)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def add_row(self):
        if not self.editable:
            return False
        cmd = InsertTwoDARowCommand(self.twoda)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def delete_row(self, row_index=None):
        if not self.editable or not self.twoda.rows:
            return False
        if row_index is None:
            row_index = self.grid.GetGridCursorRow()
        if not (0 <= row_index < len(self.twoda.rows)):
            return False
        cmd = DeleteTwoDARowCommand(self.twoda, row_index)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _on_cell_changed(self, event):
        if self._updating or not self.editable:
            event.Skip()
            return
        row = event.GetRow()
        col = event.GetCol()
        val = self.grid.GetCellValue(row, col)
        self.set_cell_value(row, col, val)
        event.Skip()

    def _on_add_row(self, _event):
        self.add_row()

    def _on_delete_row(self, _event):
        self.delete_row()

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
                self.twoda = doc.model
            self._rebuild_grid()
            return
        if event.kind == 'document_changed':
            if event.structural or not isinstance(event.path, tuple) or len(event.path) != 2:
                self._rebuild_grid()
            else:
                r, c = event.path
                if 0 <= r < len(self.twoda.rows) and c < len(self.twoda.rows[r]):
                    self._updating = True
                    try:
                        self.grid.SetCellValue(r, c, str(self.twoda.rows[r][c]))
                    finally:
                        self._updating = False
