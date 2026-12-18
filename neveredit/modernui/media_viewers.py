"""Media viewers for Audio (WAV/BMU/MP3) and replaceable Images."""

import io
import os
import shutil
import subprocess
import sys
import tempfile

import wx
from PIL import Image

from neveredit.edit import BinaryDocument, ReplaceBytesCommand


def audio_player_command(path, ext='wav', platform=None, which=shutil.which):
    """Return a subprocess command list to play *path*, or None if unavailable.

    On Windows, WAV files can also be played via ``winsound`` (handled directly
    in :class:`AudioViewer`), so this helper returns ``['__winsound__']`` for
    ``.wav`` when ``winsound`` is available, or falls back to ``ffplay`` /
    ``powershell`` for MP3/BMU.
    """
    plat = sys.platform if platform is None else platform
    ext_l = (ext or 'wav').lower()

    if plat == 'darwin':
        afplay = which('afplay')
        return [afplay, path] if afplay else None

    if plat.startswith('win'):
        if ext_l == 'wav':
            return ['__winsound__', path]
        ffplay = which('ffplay')
        if ffplay:
            return [ffplay, '-nodisp', '-autoexit', '-loglevel', 'quiet', path]
        powershell = which('powershell') or which('pwsh')
        if powershell:
            escaped = path.replace("'", "''")
            script = (
                "Add-Type -AssemblyName presentationCore; "
                "$p = New-Object System.Windows.Media.MediaPlayer; "
                "$p.Open([uri]'{}'); $p.Play(); "
                "Start-Sleep -Milliseconds 300; "
                "while ($p.Position -lt $p.NaturalDuration.TimeSpan) {{ Start-Sleep -Milliseconds 200 }}"
            ).format(escaped)
            return [powershell, '-NoProfile', '-Command', script]
        return None

    # Linux / other POSIX
    candidates = [
        ('ffplay', ['-nodisp', '-autoexit', '-loglevel', 'quiet', path]),
        ('mpv', ['--no-video', '--really-quiet', path]),
        ('pw-play', [path]),
        ('paplay', [path]),
    ]
    if ext_l == 'wav':
        candidates.append(('aplay', ['-q', path]))
    for binary, args in candidates:
        found = which(binary)
        if found:
            return [found] + args
    return None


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
        ext = str(getattr(self.entry, 'ext', 'wav')).lower()
        if ext == 'bmu':
            ext = 'mp3'
        fd, path = tempfile.mkstemp(suffix='.' + ext)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(self.raw_bytes)
            cmd = audio_player_command(path, ext=ext)
            if not cmd:
                os.unlink(path)
                self.status_label.SetLabel(
                    'No audio player found (install ffplay/mpv/paplay or use macOS/Windows).'
                )
                return
            self._temp_path = path
            if cmd[0] == '__winsound__':
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                self._proc = '__winsound__'
            else:
                self._proc = subprocess.Popen(cmd)
            self.stop_btn.Enable(True)
            self.status_label.SetLabel('Playing...')
        except Exception as exc:
            self.status_label.SetLabel('Playback failed: {}'.format(exc))
            self._stop_playback()

    def _on_stop(self, _event):
        self._stop_playback()
        self.status_label.SetLabel('Stopped.')

    def _stop_playback(self):
        if self._proc == '__winsound__':
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except Exception:
                pass
            self._proc = None
        elif self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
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
