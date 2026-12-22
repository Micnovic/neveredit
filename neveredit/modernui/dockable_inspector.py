"""Non-modal Dockable Inspector panel for 3D area objects."""

import wx

from .instance_props_dialog import InstancePropertiesView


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
    """Side-pane inspector embedding the exact :class:`InstancePropertiesView`."""

    def __init__(self, parent, git_gff=None, workspace=None, git_key=None, resources=None):
        super().__init__(parent)
        self.git_gff = git_gff
        self.workspace = workspace
        self.git_key = git_key
        self.resources = resources
        self._obj = None
        self._obj_key = None
        self.props_view = None

        self.header = wx.StaticText(self, -1, 'No object selected')
        self.header.SetFont(self.header.GetFont().Bold())

        self._view_host = wx.Panel(self)
        self._view_sizer = wx.BoxSizer(wx.VERTICAL)
        self._view_host.SetSizer(self._view_sizer)

        self.detail_ctrl = wx.TextCtrl(
            self, -1,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
        )
        self.detail_ctrl.SetMinSize((-1, 84))
        self.detail_ctrl.SetBackgroundColour(self.GetBackgroundColour())

        self.open_bp_btn = wx.Button(self, -1, 'Open Blueprint Editor')
        self.open_bp_btn.Bind(wx.EVT_BUTTON, self._on_open_blueprint)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.header, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self._view_host, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 4)
        sizer.Add(self.detail_ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(self.open_bp_btn, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(sizer)
        self.set_object(None)

    def set_context(self, git_gff, workspace, git_key):
        self.git_gff = git_gff
        self.workspace = workspace
        self.git_key = git_key

    def set_detail_text(self, text):
        self.detail_ctrl.SetValue(str(text or ''))
        self.detail_ctrl.SetInsertionPoint(0)

    def _clear_view(self):
        if self.props_view is not None:
            old_view = self.props_view
            self.props_view = None
            self._view_sizer.Detach(old_view)
            old_view.Hide()
            wx.CallAfter(lambda v=old_view: v.Destroy() if v else None)
        self._obj_key = None

    def set_object(self, obj, multi_count=0):
        self._obj = obj
        if obj is None or self.git_gff is None or not obj.list_name or obj.list_index < 0:
            self._clear_view()
            if multi_count > 1:
                self.header.SetLabel('{} objects selected'.format(multi_count))
            else:
                self.header.SetLabel('No object selected')
            self.open_bp_btn.Enable(False)
            self._view_host.Layout()
            self.Layout()
            return

        resref = _obj_resref(obj)
        self.header.SetLabel('{} ({})'.format(obj.kind.title(), resref or obj.tag or '?'))
        self.open_bp_btn.Enable(bool(resref and _KIND_TO_EXT.get(str(obj.kind).lower())))

        new_key = (obj.list_name, obj.list_index)
        if (
            self.props_view is not None
            and self._obj_key == new_key
            and getattr(self.props_view, '_applying', False)
        ):
            return

        prev_tab = self.props_view.notebook.GetSelection() if self.props_view is not None else 0
        self._clear_view()
        try:
            self.props_view = InstancePropertiesView(
                self._view_host,
                self.git_gff,
                obj.list_name,
                obj.list_index,
                workspace=self.workspace,
                git_key=self.git_key,
                multi_row_tabs=False,
                auto_apply=True,
                resources=self.resources,
            )
            if 0 <= prev_tab < self.props_view.notebook.GetPageCount():
                self.props_view.notebook.SetSelection(prev_tab)
            self._view_sizer.Add(self.props_view, 1, wx.EXPAND)
            self._obj_key = (obj.list_name, obj.list_index)
        except Exception:
            self._clear_view()
        self._view_host.Layout()
        self.Layout()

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
            wx.CallAfter(top._open_resource_entry, entry, True)
