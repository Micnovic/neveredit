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


DEFAULT_TILE_LIGHT_COLORS = (
    (0, 'Black (Off)', (0, 0, 0)),
    (1, 'Dim White', (128, 128, 128)),
    (2, 'White', (200, 200, 200)),
    (3, 'Bright White', (255, 255, 255)),
    (4, 'Pale Yellow', (255, 255, 192)),
    (5, 'Yellow', (255, 255, 96)),
    (6, 'Pale Dark Yellow', (192, 192, 96)),
    (7, 'Dark Yellow', (160, 160, 48)),
    (8, 'Pale Green', (160, 255, 160)),
    (9, 'Green', (64, 224, 64)),
    (10, 'Pale Dark Green', (96, 160, 96)),
    (11, 'Dark Green', (32, 128, 32)),
    (12, 'Pale Aqua', (160, 255, 255)),
    (13, 'Aqua', (64, 224, 224)),
    (14, 'Pale Dark Aqua', (96, 160, 160)),
    (15, 'Dark Aqua', (32, 128, 128)),
    (16, 'Pale Blue', (160, 192, 255)),
    (17, 'Blue', (64, 128, 255)),
    (18, 'Pale Dark Blue', (96, 112, 160)),
    (19, 'Dark Blue', (32, 64, 160)),
    (20, 'Pale Purple', (224, 160, 255)),
    (21, 'Purple', (192, 64, 255)),
    (22, 'Pale Dark Purple', (144, 96, 160)),
    (23, 'Dark Purple', (112, 32, 160)),
    (24, 'Pale Red', (255, 160, 160)),
    (25, 'Red', (255, 64, 64)),
    (26, 'Pale Dark Red', (160, 96, 96)),
    (27, 'Dark Red', (160, 32, 32)),
    (28, 'Pale Orange', (255, 208, 144)),
    (29, 'Orange', (255, 144, 32)),
    (30, 'Pale Dark Orange', (176, 128, 80)),
    (31, 'Dark Orange', (160, 80, 16)),
)


def load_tile_light_colors(resources=None):
    """Return ``[(id, name, (r, g, b)), ...]`` from ``lightcolor.2da`` or NWN defaults."""
    if resources is not None:
        try:
            entry = resources.find_entry('lightcolor', '2DA')
            if entry is not None:
                tda = resources.parse_entry(entry)
                rows = getattr(tda, 'rows', None) or []
                cols = [str(c).casefold() for c in (getattr(tda, 'columns', None) or [])]
                if rows and cols:
                    out = []
                    for idx, row in enumerate(rows):
                        if not isinstance(row, (list, tuple)):
                            continue
                        rmap = {cols[i]: row[i] for i in range(min(len(cols), len(row)))}
                        name = str(rmap.get('name') or rmap.get('label') or '').strip()
                        if not name or name == '****':
                            continue
                        try:
                            r = max(0, min(255, int(float(rmap.get('red', 0) or 0))))
                            g = max(0, min(255, int(float(rmap.get('green', 0) or 0))))
                            b = max(0, min(255, int(float(rmap.get('blue', 0) or 0))))
                        except Exception:
                            r, g, b = (200, 200, 200)
                        out.append((idx, name, (r, g, b)))
                    if out:
                        return out
        except Exception:
            pass
    return list(DEFAULT_TILE_LIGHT_COLORS)


class TileLightsDialog(wx.Dialog):
    """Edit ``Tile_MainLight1/2`` and ``Tile_SrcLight1/2`` on a selected ARE tile."""

    def __init__(self, parent, are_gff, tile_index, workspace=None, are_key=None, resources=None):
        super().__init__(parent, -1, 'Tile Lights (Tile #{})'.format(tile_index), size=(360, 230))
        self.are_gff = are_gff
        self.tile_index = int(tile_index)
        self.workspace = workspace
        self.are_key = are_key
        path = GFFPath((FieldStep('Tile_List'), ListItemStep(self.tile_index)))
        st = resolve_node(are_gff, path).value
        self._colors = load_tile_light_colors(resources)
        self._id_to_idx = {cid: i for i, (cid, _nm, _rgb) in enumerate(self._colors)}
        choices = ['#{:02d} {}'.format(cid, nm) for cid, nm, _rgb in self._colors]

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=10)
        grid.AddGrowableCol(1, 1)
        self.ctrls = {}
        for field, label in (
            ('Tile_MainLight1', 'Main Light 1:'),
            ('Tile_MainLight2', 'Main Light 2:'),
            ('Tile_SrcLight1', 'Source Light 1:'),
            ('Tile_SrcLight2', 'Source Light 2:'),
        ):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            val = max(0, min(255, int(st.entries.get(field, (0,))[0] or 0)))
            ctrl = wx.Choice(self, -1, choices=choices)
            ctrl.SetSelection(self._id_to_idx.get(val, 0))
            grid.Add(ctrl, 1, wx.EXPAND)
            self.ctrls[field] = ctrl

        self.anim_cbs = {}
        anim_row = wx.BoxSizer(wx.HORIZONTAL)
        for field, label in (
            ('Tile_AnimLoop1', 'Anim Loop 1'),
            ('Tile_AnimLoop2', 'Anim Loop 2'),
            ('Tile_AnimLoop3', 'Anim Loop 3'),
        ):
            cb = wx.CheckBox(self, -1, label)
            cb.SetValue(bool(int(st.entries.get(field, (1,))[0] or 0)))
            anim_row.Add(cb, 0, wx.RIGHT, 10)
            self.anim_cbs[field] = cb

        btns = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        sizer.Add(anim_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizerAndFit(sizer)
        best = self.GetSize()
        self.SetSize((max(360, best.width), best.height))
        self.SetMinSize(self.GetSize())
        self.CentreOnParent()

    def _selected_color_id(self, field):
        sel = self.ctrls[field].GetSelection()
        if 0 <= sel < len(self._colors):
            return int(self._colors[sel][0])
        return 0

    def apply_changes(self):
        cmd = EditAreaTileCommand(
            self.are_gff,
            self.tile_index,
            main_light1=self._selected_color_id('Tile_MainLight1'),
            main_light2=self._selected_color_id('Tile_MainLight2'),
            src_light1=self._selected_color_id('Tile_SrcLight1'),
            src_light2=self._selected_color_id('Tile_SrcLight2'),
            anim_loop1=1 if self.anim_cbs['Tile_AnimLoop1'].GetValue() else 0,
            anim_loop2=1 if self.anim_cbs['Tile_AnimLoop2'].GetValue() else 0,
            anim_loop3=1 if self.anim_cbs['Tile_AnimLoop3'].GetValue() else 0,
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
