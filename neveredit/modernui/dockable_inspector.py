"""Non-modal Dockable Inspector panel for 3D area objects."""

import math

import wx

from neveredit.edit import (
    CompoundCommand,
    FieldStep,
    GFFPath,
    ListItemStep,
    MoveAreaObjectCommand,
    RotateAreaObjectCommand,
    ScaleAreaObjectCommand,
    SetFieldValueCommand,
    resolve_node,
)


_COMMON_SCRIPTS = (
    'OnHeartbeat', 'OnPerception', 'OnSpellCastAt', 'OnPhysicalAttacked',
    'OnDamaged', 'OnDisturbed', 'OnEndCombatRound', 'OnConversation',
    'OnSpawn', 'OnRested', 'OnDeath', 'OnUserDefined', 'OnBlocked',
    'OnOpen', 'OnClosed', 'OnLock', 'OnUnlock', 'OnUsed', 'OnClick',
    'OnEnter', 'OnExit', 'OnTrapTriggered', 'OnDisarm',
)


_KIND_TO_EXT = {
    'creature': 'UTC',
    'item': 'UTI',
    'placeable': 'UTP',
    'door': 'UTD',
    'waypoint': 'UTW',
    'trigger': 'UTT',
    'encounter': 'UTE',
    'merchant': 'UTM',
    'store': 'UTM',
    'sound': 'UTS',
}


def _obj_resref(obj):
    return str(getattr(obj, 'template', None) or getattr(obj, 'resref', None) or '')


class ObjectInspectorPanel(wx.Panel):
    """Side-pane inspector for quick non-modal editing of selected GIT objects."""

    def __init__(self, parent, git_gff=None, workspace=None, git_key=None):
        super().__init__(parent)
        self.git_gff = git_gff
        self.workspace = workspace
        self.git_key = git_key
        self._obj = None
        self._syncing = False

        self.header = wx.StaticText(self, -1, 'No object selected')
        self.header.SetFont(self.header.GetFont().Bold())

        grid = wx.FlexGridSizer(cols=2, vgap=4, hgap=6)
        grid.AddGrowableCol(1, 1)

        self.tag_ctrl = wx.TextCtrl(self, -1)
        self.resref_ctrl = wx.TextCtrl(self, -1, style=wx.TE_READONLY)
        self.x_ctrl = wx.TextCtrl(self, -1)
        self.y_ctrl = wx.TextCtrl(self, -1)
        self.z_ctrl = wx.TextCtrl(self, -1)
        self.bearing_ctrl = wx.TextCtrl(self, -1)
        self.scale_ctrl = wx.TextCtrl(self, -1)

        for label, ctrl in (
            ('Tag:', self.tag_ctrl),
            ('ResRef:', self.resref_ctrl),
            ('X:', self.x_ctrl),
            ('Y:', self.y_ctrl),
            ('Z:', self.z_ctrl),
            ('Bearing°:', self.bearing_ctrl),
            ('Scale:', self.scale_ctrl),
        ):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)

        self.apply_btn = wx.Button(self, -1, 'Apply Transform / Tag')
        self.apply_btn.Bind(wx.EVT_BUTTON, self._on_apply)
        self.open_bp_btn = wx.Button(self, -1, 'Open Blueprint Editor')
        self.open_bp_btn.Bind(wx.EVT_BUTTON, self._on_open_blueprint)

        self.scripts_label = wx.StaticText(self, -1, 'Scripts:')
        self.scripts_label.SetFont(self.scripts_label.GetFont().Bold())
        self.scripts_list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.scripts_list.InsertColumn(0, 'Event', width=110)
        self.scripts_list.InsertColumn(1, 'Script', width=110)
        self.scripts_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_edit_script)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.header, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(grid, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        sizer.Add(self.apply_btn, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(self.open_bp_btn, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.scripts_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(self.scripts_list, 1, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(sizer)
        self.set_object(None)

    def set_context(self, git_gff, workspace, git_key):
        self.git_gff = git_gff
        self.workspace = workspace
        self.git_key = git_key

    def set_object(self, obj, multi_count=0):
        self._syncing = True
        try:
            self._obj = obj
            self.scripts_list.DeleteAllItems()
            if obj is None:
                if multi_count > 1:
                    self.header.SetLabel('{} objects selected'.format(multi_count))
                else:
                    self.header.SetLabel('No object selected')
                for c in (self.tag_ctrl, self.resref_ctrl, self.x_ctrl, self.y_ctrl,
                          self.z_ctrl, self.bearing_ctrl, self.scale_ctrl):
                    c.SetValue('')
                    c.Enable(False)
                self.apply_btn.Enable(False)
                self.open_bp_btn.Enable(False)
                return

            resref = _obj_resref(obj)
            self.header.SetLabel('{} ({})'.format(obj.kind.title(), resref or obj.tag or '?'))
            for c in (self.tag_ctrl, self.x_ctrl, self.y_ctrl,
                      self.z_ctrl, self.bearing_ctrl, self.scale_ctrl):
                c.Enable(True)
            self.resref_ctrl.Enable(True)
            self.apply_btn.Enable(self.workspace is not None and self.git_gff is not None)
            self.open_bp_btn.Enable(bool(resref and _KIND_TO_EXT.get(str(obj.kind).lower())))

            self.tag_ctrl.SetValue(str(obj.tag or ''))
            self.resref_ctrl.SetValue(resref)
            self.x_ctrl.SetValue('{:.3f}'.format(float(obj.x)))
            self.y_ctrl.SetValue('{:.3f}'.format(float(obj.y)))
            self.z_ctrl.SetValue('{:.3f}'.format(float(obj.z)))
            self.bearing_ctrl.SetValue('{:.1f}'.format(float(obj.bearing)))

            scale = 1.0
            if self.git_gff is not None and obj.list_name and obj.list_index >= 0:
                try:
                    path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
                    st = resolve_node(self.git_gff, path).value
                    scale = float(st.entries.get('Scale', (1.0,))[0] or 1.0)
                    for ev in _COMMON_SCRIPTS:
                        if ev in st.entries:
                            val = str(st.entries[ev][0] or '')
                            row = self.scripts_list.InsertItem(self.scripts_list.GetItemCount(), ev)
                            self.scripts_list.SetItem(row, 1, val)
                except Exception:
                    pass
            self.scale_ctrl.SetValue('{:.3f}'.format(scale))
        finally:
            self._syncing = False

    def _on_apply(self, _event=None):
        if self._syncing or self._obj is None or self.workspace is None or self.git_gff is None:
            return
        obj = self._obj
        if not obj.list_name or obj.list_index < 0:
            return
        cmds = []
        try:
            nx = float(self.x_ctrl.GetValue())
            ny = float(self.y_ctrl.GetValue())
            nz = float(self.z_ctrl.GetValue())
            if abs(nx - obj.x) > 1e-4 or abs(ny - obj.y) > 1e-4 or abs(nz - obj.z) > 1e-4:
                cmds.append(MoveAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index, nx, ny, nz))
        except ValueError:
            pass
        try:
            nb = float(self.bearing_ctrl.GetValue()) % 360.0
            if abs(nb - (obj.bearing % 360.0)) > 1e-3:
                cmds.append(RotateAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index, nb))
        except ValueError:
            pass
        try:
            ns = float(self.scale_ctrl.GetValue())
            if ns > 0.0:
                path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index)))
                st = resolve_node(self.git_gff, path).value
                cur_s = float(st.entries.get('Scale', (1.0,))[0] or 1.0)
                if abs(ns - cur_s) > 1e-4:
                    cmds.append(ScaleAreaObjectCommand(self.git_gff, obj.list_name, obj.list_index, ns))
        except Exception:
            pass

        new_tag = self.tag_ctrl.GetValue().strip()
        if new_tag != (obj.tag or ''):
            try:
                tag_path = GFFPath((FieldStep(obj.list_name), ListItemStep(obj.list_index), FieldStep('Tag')))
                resolve_node(self.git_gff, tag_path)
                cmds.append(SetFieldValueCommand(self.git_gff, tag_path, new_tag))
            except Exception:
                pass

        if cmds:
            cmd = cmds[0] if len(cmds) == 1 else CompoundCommand(cmds, label='Inspector edit')
            self.workspace.execute_command(self.git_key, cmd, source=self)

    def _on_open_blueprint(self, _event=None):
        resref = _obj_resref(self._obj) if self._obj is not None else ''
        if not resref:
            return
        ext = _KIND_TO_EXT.get(str(self._obj.kind).lower())
        if not ext:
            return
        top = wx.GetTopLevelParent(self)
        if top is None or not hasattr(top, 'library') or not hasattr(top, '_open_resource_entry'):
            return
        entry = top.library.find_entry(resref, ext)
        if entry is not None:
            top._open_resource_entry(entry)

    def _on_edit_script(self, event):
        if self._obj is None or self.workspace is None or self.git_gff is None:
            return
        row = event.GetIndex()
        ev_name = self.scripts_list.GetItemText(row, 0)
        cur_val = self.scripts_list.GetItemText(row, 1)
        dlg = wx.TextEntryDialog(self, 'Script ResRef for {}:'.format(ev_name), 'Edit Script', cur_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.GetValue().strip()[:16]
            try:
                path = GFFPath((
                    FieldStep(self._obj.list_name),
                    ListItemStep(self._obj.list_index),
                    FieldStep(ev_name),
                ))
                cmd = SetFieldValueCommand(self.git_gff, path, new_val)
                self.workspace.execute_command(self.git_key, cmd, source=self)
                self.scripts_list.SetItem(row, 1, new_val)
            except Exception:
                pass
        dlg.Destroy()
