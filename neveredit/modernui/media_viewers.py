"""Media viewers for Audio (WAV/BMU/MP3) and replaceable Images."""

import io
import os
import shutil
import subprocess
import tempfile

import wx
from PIL import Image

from neveredit.edit import BinaryDocument, ReplaceBytesCommand


def _pil_to_wx_image(pil_image):
    rgb = pil_image.convert('RGB')
    width, height = rgb.size
    return wx.Image(width, height, rgb.tobytes())


class AudioViewer(wx.Panel):
    """Audio player (macOS afplay) with optional Replace from File support."""

    def __init__(self, parent, parsed, entry=None, workspace=None):
        super().__init__(parent)
        self.entry = entry
        self.workspace = workspace
        self.model = parsed if isinstance(parsed, BinaryDocument) else None
        self._raw_bytes = parsed.data if isinstance(parsed, BinaryDocument) else bytes(parsed or b'')
        self.editable = bool(
            workspace is not None
            and entry is not None
            and self.model is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )
        self._proc = None
        self._temp_path = None

        name = getattr(entry, 'name', 'Audio resource')
        self.info_label = wx.StaticText(
            self, -1, '{} ({:,} bytes)'.format(name, len(self._raw_bytes)),
        )

        self.play_btn = wx.Button(self, -1, 'Play')
        self.stop_btn = wx.Button(self, -1, 'Stop')
        self.stop_btn.Enable(False)
        self.play_btn.Bind(wx.EVT_BUTTON, self._on_play)
        self.stop_btn.Bind(wx.EVT_BUTTON, self._on_stop)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        btn_row.Add(self.play_btn, 0, wx.RIGHT, 6)
        btn_row.Add(self.stop_btn, 0, wx.RIGHT, 12)

        if self.editable:
            self.replace_btn = wx.Button(self, -1, 'Replace from File...')
            self.replace_btn.Bind(wx.EVT_BUTTON, self._on_replace)
            btn_row.Add(self.replace_btn, 0)

        self.status_label = wx.StaticText(self, -1, '')

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.info_label, 0, wx.ALL, 12)
        sizer.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        sizer.Add(self.status_label, 0, wx.LEFT | wx.RIGHT, 12)
        self.SetSizer(sizer)

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    @property
    def raw_bytes(self):
        return self.model.data if self.model is not None else self._raw_bytes

    def replace_bytes(self, new_bytes):
        if not self.editable or self.model is None:
            return False
        cmd = ReplaceBytesCommand(self.model, new_bytes)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _on_play(self, _event):
        self._stop_playback()
        player = shutil.which('afplay')
        if not player:
            self.status_label.SetLabel('Audio playback requires afplay (macOS).')
            return
        ext = str(getattr(self.entry, 'ext', 'wav')).lower()
        if ext == 'bmu':
            ext = 'mp3'
        fd, path = tempfile.mkstemp(suffix='.' + ext)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(self.raw_bytes)
            self._temp_path = path
            self._proc = subprocess.Popen([player, path])
            self.stop_btn.Enable(True)
            self.status_label.SetLabel('Playing...')
        except Exception as exc:
            self.status_label.SetLabel('Playback failed: {}'.format(exc))
            self._stop_playback()

    def _on_stop(self, _event):
        self._stop_playback()
        self.status_label.SetLabel('Stopped.')

    def _stop_playback(self):
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
        if self._temp_path and os.path.exists(self._temp_path):
            try:
                os.unlink(self._temp_path)
            except OSError:
                pass
            self._temp_path = None
        if self and self.stop_btn:
            self.stop_btn.Enable(False)

    def _on_replace(self, _event):
        with wx.FileDialog(
            self, 'Replace Audio Resource',
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            with open(dlg.GetPath(), 'rb') as fh:
                self.replace_bytes(fh.read())

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            self._stop_playback()
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if not self or not self.info_label:
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
            return
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None and isinstance(doc.model, BinaryDocument):
                self.model = doc.model
        if event.kind in ('document_changed', 'reverted'):
            self._stop_playback()
            name = getattr(self.entry, 'name', 'Audio resource')
            self.info_label.SetLabel('{} ({:,} bytes)'.format(name, len(self.raw_bytes)))


class ReplaceableImageViewer(wx.Panel):
    """Image viewer with optional Replace from File and EditWorkspace sync."""

    def __init__(self, parent, parsed, entry=None, workspace=None):
        super().__init__(parent)
        self.entry = entry
        self.workspace = workspace
        self.model = parsed if isinstance(parsed, BinaryDocument) else None
        self.editable = bool(
            workspace is not None
            and entry is not None
            and self.model is not None
            and workspace.is_editable(entry)
            and workspace.get_document(entry.key) is not None
        )

        self.scroll = wx.ScrolledWindow(self, -1)
        self.scroll.SetScrollRate(10, 10)
        self.bitmap = wx.StaticBitmap(self.scroll, -1)
        self.image = self._decode_image(parsed)

        sizer = wx.BoxSizer(wx.VERTICAL)
        if self.editable:
            bar = wx.BoxSizer(wx.HORIZONTAL)
            btn = wx.Button(self, -1, 'Replace from File...', style=wx.BU_EXACTFIT)
            btn.Bind(wx.EVT_BUTTON, self._on_replace)
            bar.Add(btn, 0, wx.ALL, 4)
            bar.AddStretchSpacer(1)
            sizer.Add(bar, 0, wx.EXPAND)
        sizer.Add(self.scroll, 1, wx.EXPAND)
        self.SetSizer(sizer)

        self.scroll.Bind(wx.EVT_SIZE, self._on_size)
        self._render()

        if self.workspace is not None:
            self.workspace.subscribe(self._on_workspace_event)
            self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    @staticmethod
    def _decode_image(parsed):
        if isinstance(parsed, Image.Image):
            return _pil_to_wx_image(parsed)
        if isinstance(parsed, BinaryDocument):
            try:
                img = Image.open(io.BytesIO(parsed.data))
                img.load()
                return _pil_to_wx_image(img)
            except Exception:
                return None
        return None

    def replace_bytes(self, new_bytes):
        if not self.editable or self.model is None:
            return False
        cmd = ReplaceBytesCommand(self.model, new_bytes)
        self.workspace.execute_command(self.entry.key, cmd, source=self)
        return True

    def _on_replace(self, _event):
        with wx.FileDialog(
            self, 'Replace Image Resource',
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            with open(dlg.GetPath(), 'rb') as fh:
                self.replace_bytes(fh.read())

    def _on_size(self, event):
        self._render()
        event.Skip()

    def _render(self):
        if self.image is None:
            return
        width, height = self.image.GetSize()
        if width <= 0 or height <= 0:
            return
        cw, ch = self.scroll.GetClientSize()
        if cw < 20 or ch < 20:
            cw, ch = 800, 600
        scale = min(1.0, (cw - 20) / width, (ch - 20) / height)
        sw = max(1, int(width * scale))
        sh = max(1, int(height * scale))
        scaled = self.image.Scale(sw, sh, wx.IMAGE_QUALITY_HIGH)
        self.bitmap.SetBitmap(wx.Bitmap(scaled))
        self.scroll.SetVirtualSize((sw + 20, sh + 20))

    def _on_destroy(self, event):
        if event.GetEventObject() is self and self.workspace is not None:
            self.workspace.unsubscribe(self._on_workspace_event)
        event.Skip()

    def _on_workspace_event(self, event):
        if not self or not self.bitmap:
            if self.workspace is not None:
                self.workspace.unsubscribe(self._on_workspace_event)
            return
        if self.entry is None or event.key != self.entry.key:
            return
        if event.kind == 'reverted':
            doc = self.workspace.get_document(self.entry.key)
            if doc is not None and isinstance(doc.model, BinaryDocument):
                self.model = doc.model
        if event.kind in ('document_changed', 'reverted') and self.model is not None:
            self.image = self._decode_image(self.model)
            self._render()
