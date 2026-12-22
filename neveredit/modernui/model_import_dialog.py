"""Dialog for importing a Neverblender / NWN .mdl model into an open HAK."""

import os
import wx

from neveredit.edit.model_import import ModelImportOptions, ModelInspection
from neveredit.edit.module_factory import validate_resref


class ModelImportDialog(wx.Dialog):
    """Collect import options for an inspected ``.mdl`` file."""

    def __init__(self, parent, inspection: ModelInspection):
        super().__init__(
            parent,
            title='Import Model (.mdl)',
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.inspection = inspection
        self._build_ui()
        self.SetMinSize((460, 320))
        self.Fit()
        self.CentreOnParent()

    def _build_ui(self):
        root = wx.BoxSizer(wx.VERTICAL)

        fmt_label = 'Binary MDL (already compiled)' if self.inspection.is_binary else 'ASCII MDL (Neverblender / source)'
        info = wx.StaticText(
            self,
            label='File: {}\nFormat: {}'.format(
                os.path.basename(self.inspection.path), fmt_label,
            ),
        )
        root.Add(info, 0, wx.ALL | wx.EXPAND, 10)

        form = wx.FlexGridSizer(rows=0, cols=2, vgap=6, hgap=8)
        form.AddGrowableCol(1, 1)

        form.Add(wx.StaticText(self, label='Model ResRef (max 16):'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.resref_ctrl = wx.TextCtrl(self, value=self.inspection.suggested_resref)
        self.resref_ctrl.SetMaxLength(16)
        form.Add(self.resref_ctrl, 1, wx.EXPAND)

        form.Add(wx.StaticText(self, label='2DA Label:'), 0, wx.ALIGN_CENTER_VERTICAL)
        self.label_ctrl = wx.TextCtrl(self, value=self.inspection.suggested_resref)
        form.Add(self.label_ctrl, 1, wx.EXPAND)

        root.Add(form, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        self.compile_cb = wx.CheckBox(self, label='Compile ASCII MDL to binary (cleanmodels)')
        if self.inspection.is_binary:
            self.compile_cb.SetValue(False)
            self.compile_cb.Enable(False)
        else:
            self.compile_cb.SetValue(True)
        root.Add(self.compile_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.register_cb = wx.CheckBox(self, label='Register in placeables.2da')
        self.register_cb.SetValue(True)
        self.register_cb.Bind(wx.EVT_CHECKBOX, self._on_register_toggle)
        root.Add(self.register_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        opts_row = wx.BoxSizer(wx.HORIZONTAL)
        opts_row.AddSpacer(20)
        opts_row.Add(wx.StaticText(self, label='ShadowSize:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.shadow_ctrl = wx.SpinCtrl(self, min=0, max=10, initial=1, size=(60, -1))
        opts_row.Add(self.shadow_ctrl, 0, wx.RIGHT, 12)
        self.static_cb = wx.CheckBox(self, label='Static')
        self.static_cb.SetValue(False)
        opts_row.Add(self.static_cb, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(opts_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.utp_cb = wx.CheckBox(self, label='Create Placeable Blueprint (.utp) in HAK')
        self.utp_cb.SetValue(False)
        root.Add(self.utp_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.siblings_list = None
        if self.inspection.siblings:
            box = wx.StaticBoxSizer(wx.VERTICAL, self, label='Companion Files Found')
            choices = [
                '{} ({})'.format(asset.filename, asset.kind)
                for asset in self.inspection.siblings
            ]
            self.siblings_list = wx.CheckListBox(self, choices=choices, size=(-1, 100))
            for idx in range(len(choices)):
                self.siblings_list.Check(idx, True)
            box.Add(self.siblings_list, 1, wx.EXPAND | wx.ALL, 4)
            root.Add(box, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        if self.inspection.parse_warnings:
            warn_text = '\n'.join(self.inspection.parse_warnings[:5])
            warn_lbl = wx.StaticText(self, label='Warnings:\n' + warn_text)
            warn_lbl.Wrap(420)
            root.Add(warn_lbl, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        btns = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        root.Add(btns, 0, wx.ALL | wx.EXPAND, 10)

        ok_btn = self.FindWindowById(wx.ID_OK)
        if ok_btn is not None:
            ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)

        self.SetSizer(root)

    def _on_register_toggle(self, event):
        enabled = self.register_cb.GetValue()
        self.shadow_ctrl.Enable(enabled)
        self.static_cb.Enable(enabled)
        self.utp_cb.Enable(enabled)
        if not enabled:
            self.utp_cb.SetValue(False)

    def _on_ok(self, event):
        raw_resref = self.resref_ctrl.GetValue().strip()
        try:
            validate_resref(raw_resref)
        except ValueError as exc:
            wx.MessageBox(str(exc), 'Invalid ResRef', wx.OK | wx.ICON_WARNING, self)
            self.resref_ctrl.SetFocus()
            return
        event.Skip()

    def get_options(self) -> ModelImportOptions:
        selected_siblings = []
        if self.siblings_list is not None:
            for idx, asset in enumerate(self.inspection.siblings):
                if self.siblings_list.IsChecked(idx):
                    selected_siblings.append(asset)

        resref = validate_resref(self.resref_ctrl.GetValue().strip())
        label = self.label_ctrl.GetValue().strip() or resref
        return ModelImportOptions(
            resref=resref,
            label=label,
            compile_mdl=bool(self.compile_cb.GetValue()) and not self.inspection.is_binary,
            register_placeable=bool(self.register_cb.GetValue()),
            shadow_size=int(self.shadow_ctrl.GetValue()),
            static=1 if self.static_cb.GetValue() else 0,
            include_siblings=selected_siblings,
            create_utp=bool(self.utp_cb.GetValue()),
        )
