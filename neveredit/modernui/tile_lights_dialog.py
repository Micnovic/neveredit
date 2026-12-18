"""Dialogs for editing ARE tile lighting and GIT polygon vertices."""

import wx

from neveredit.edit import (
    EditAreaTileCommand,
    EditObjectGeometryCommand,
    FieldStep,
    GFFPath,
    ListItemStep,
    resolve_node,
)


class TileLightsDialog(wx.Dialog):
    """Edit ``Tile_MainLight1/2`` and ``Tile_SrcLight1/2`` on a selected ARE tile."""

    def __init__(self, parent, are_gff, tile_index, workspace=None, are_key=None):
        super().__init__(parent, -1, 'Tile Lights (Tile #{})'.format(tile_index), size=(320, 220))
        self.are_gff = are_gff
        self.tile_index = int(tile_index)
        self.workspace = workspace
        self.are_key = are_key
        path = GFFPath((FieldStep('Tile_List'), ListItemStep(self.tile_index)))
        st = resolve_node(are_gff, path).value

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        self.ctrls = {}
        for field, label in (
            ('Tile_MainLight1', 'Main Light 1:'),
            ('Tile_MainLight2', 'Main Light 2:'),
            ('Tile_SrcLight1', 'Source Light 1:'),
            ('Tile_SrcLight2', 'Source Light 2:'),
        ):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(0, min(255, int(st.entries.get(field, (0,))[0] or 0)))
            ctrl = wx.SpinCtrl(self, -1, min=0, max=255, initial=val)
            grid.Add(ctrl, 0)
            self.ctrls[field] = ctrl

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.ALL, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(sizer)
        self.CentreOnParent()

    def apply_changes(self):
        cmd = EditAreaTileCommand(
            self.are_gff,
            self.tile_index,
            main_light1=self.ctrls['Tile_MainLight1'].GetValue(),
            main_light2=self.ctrls['Tile_MainLight2'].GetValue(),
            src_light1=self.ctrls['Tile_SrcLight1'].GetValue(),
            src_light2=self.ctrls['Tile_SrcLight2'].GetValue(),
        )
        if not cmd._changes:
            return None
        if self.workspace is not None and self.are_key is not None:
            self.workspace.execute_command(self.are_key, cmd, source=self)
        else:
            cmd.execute()
        return cmd

    def _on_ok(self, _event):
        self.apply_changes()
        self.EndModal(wx.ID_OK)


class PolygonVerticesDialog(wx.Dialog):
    """Edit local-space ``Geometry`` vertices of a selected Trigger or Encounter."""

    def __init__(self, parent, git_gff, list_name, list_index, workspace=None, git_key=None):
        super().__init__(parent, -1, 'Edit Polygon Vertices', size=(420, 340))
        self.git_gff = git_gff
        self.list_name = list_name
        self.list_index = int(list_index)
        self.workspace = workspace
        self.git_key = git_key

        path = GFFPath((FieldStep(list_name), ListItemStep(self.list_index)))
        st = resolve_node(git_gff, path).value
        self._points = []
        for pt in (st.entries.get('Geometry', ([],))[0] or []):
            px = pt.entries.get('PointX', pt.entries.get('X', (0.0,)))[0]
            py = pt.entries.get('PointY', pt.entries.get('Y', (0.0,)))[0]
            pz = pt.entries.get('PointZ', pt.entries.get('Z', (0.0,)))[0]
            self._points.append([float(px), float(py), float(pz)])

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for col, (t, w) in enumerate((('#', 35), ('X', 110), ('Y', 110), ('Z', 110))):
            self.list_ctrl.InsertColumn(col, t, width=w)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)

        edit_row = wx.BoxSizer(wx.HORIZONTAL)
        self.x_ctrl = wx.TextCtrl(self, -1, '0.0', size=(70, -1))
        self.y_ctrl = wx.TextCtrl(self, -1, '0.0', size=(70, -1))
        self.z_ctrl = wx.TextCtrl(self, -1, '0.0', size=(70, -1))
        set_b = wx.Button(self, -1, 'Update', style=wx.BU_EXACTFIT)
        add_b = wx.Button(self, -1, 'Add', style=wx.BU_EXACTFIT)
        del_b = wx.Button(self, -1, 'Delete', style=wx.BU_EXACTFIT)
        set_b.Bind(wx.EVT_BUTTON, self._on_update)
        add_b.Bind(wx.EVT_BUTTON, self._on_add)
        del_b.Bind(wx.EVT_BUTTON, self._on_del)
        for ctrl in (self.x_ctrl, self.y_ctrl, self.z_ctrl, set_b, add_b, del_b):
            edit_row.Add(ctrl, 0, wx.RIGHT, 4)

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(edit_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self._refresh()
        self.CentreOnParent()

    def _refresh(self):
        self.list_ctrl.DeleteAllItems()
        for i, (px, py, pz) in enumerate(self._points):
            r = self.list_ctrl.InsertItem(i, str(i))
            self.list_ctrl.SetItem(r, 1, '{:.3f}'.format(px))
            self.list_ctrl.SetItem(r, 2, '{:.3f}'.format(py))
            self.list_ctrl.SetItem(r, 3, '{:.3f}'.format(pz))

    def _on_select(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self._points):
            px, py, pz = self._points[idx]
            self.x_ctrl.SetValue('{:.3f}'.format(px))
            self.y_ctrl.SetValue('{:.3f}'.format(py))
            self.z_ctrl.SetValue('{:.3f}'.format(pz))

    def _on_update(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self._points):
            self._points[idx] = [
                float(self.x_ctrl.GetValue()),
                float(self.y_ctrl.GetValue()),
                float(self.z_ctrl.GetValue()),
            ]
            self._refresh()

    def _on_add(self, _event):
        self._points.append([
            float(self.x_ctrl.GetValue()),
            float(self.y_ctrl.GetValue()),
            float(self.z_ctrl.GetValue()),
        ])
        self._refresh()

    def _on_del(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self._points) and len(self._points) > 3:
            self._points.pop(idx)
            self._refresh()

    def apply_changes(self):
        cmd = EditObjectGeometryCommand(
            self.git_gff, self.list_name, self.list_index, self._points,
        )
        if self.workspace is not None and self.git_key is not None:
            self.workspace.execute_command(self.git_key, cmd, source=self)
        else:
            cmd.execute()
        return cmd

    def _on_ok(self, _event):
        self.apply_changes()
        self.EndModal(wx.ID_OK)
