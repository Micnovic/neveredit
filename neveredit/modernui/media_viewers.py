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


def prepare_nwn_audio_bytes(raw_bytes, ext='wav'):
    """Strip BioWare BMU / fake-RIFF MP3 headers and return ``(payload, ext)``."""
    data = bytes(raw_bytes or b'')
    out_ext = str(ext or 'wav').lower()
    if not data:
        return data, out_ext
    # BioWare BMU V1.0 is an 8-byte header prepended to an MP3 stream.
    if data[:8] == b'BMU V1.0':
        return data[8:], 'mp3'
    # BioWare MP3-in-WAV: starts with RIFF + 0x00000000 chunk size (58-byte fake header).
    if len(data) > 58 and data[:4] == b'RIFF' and data[4:8] == b'\x00\x00\x00\x00':
        return data[58:], 'mp3'
    # Raw MP3 stream stored under a .wav or .bmu extension.
    if data[:3] == b'ID3' or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return data, 'mp3'
    if out_ext == 'bmu':
        out_ext = 'mp3'
    return data, out_ext


_active_preview_proc = None
_active_preview_temp_path = None


def stop_resource_audio():
    """Stop any currently playing non-blocking preview started by :func:`play_resource_audio`."""
    global _active_preview_proc, _active_preview_temp_path
    proc = _active_preview_proc
    _active_preview_proc = None
    if proc == '__winsound__':
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except Exception:
            pass
    elif proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=1.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    tmp = _active_preview_temp_path
    _active_preview_temp_path = None
    if tmp and os.path.exists(tmp):
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _find_disk_audio_file(resources, clean_resref):
    """Search NWN game/module directories on disk for ``<clean_resref>.(wav|bmu|mp3)``."""
    search_dirs = []
    game_dir = getattr(resources, 'game_dir', None)
    if game_dir:
        for rel in ('music', os.path.join('data', 'mus'),
                    'ambient', os.path.join('data', 'amb'),
                    'override', os.path.join('data', 'ovr')):
            d = os.path.join(game_dir, rel)
            if os.path.isdir(d):
                search_dirs.append(d)
    archive_path = getattr(resources, 'archive_path', None)
    if archive_path:
        parent = os.path.dirname(os.path.dirname(os.path.abspath(archive_path)))
        for rel in ('music', 'ambient', 'override'):
            d = os.path.join(parent, rel)
            if os.path.isdir(d) and d not in search_dirs:
                search_dirs.append(d)
    wanted = {clean_resref + '.' + ext: ext for ext in ('wav', 'bmu', 'mp3')}
    for directory in search_dirs:
        try:
            for fname in os.listdir(directory):
                ext = wanted.get(fname.lower())
                if ext is not None:
                    full = os.path.join(directory, fname)
                    if os.path.isfile(full):
                        return full, ext
        except OSError:
            continue
    return None, None


def play_resource_audio(resources, resref):
    """Find and play a WAV/BMU/MP3 resource by *resref* without blocking.

    Returns ``(True, message)`` on launch or ``(False, reason)`` if unavailable.
    """
    global _active_preview_proc, _active_preview_temp_path
    if resources is None or not resref:
        return False, 'No sound resource specified.'
    clean = str(resref).strip().lower()
    if not clean:
        return False, 'No sound resource specified.'
    entry = None
    ext_found = 'wav'
    for ext in ('WAV', 'BMU', 'MP3'):
        entry = resources.find_entry(clean, ext)
        if entry is not None:
            ext_found = ext.lower()
            break
    raw = b''
    if entry is not None:
        try:
            raw = bytes(resources.read_bytes(entry) or b'')
        except Exception as exc:
            return False, 'Could not read sound: {}'.format(exc)
    else:
        disk_path, disk_ext = _find_disk_audio_file(resources, clean)
        if disk_path is None:
            return False, 'Sound "{}" not found.'.format(clean)
        ext_found = disk_ext
        try:
            with open(disk_path, 'rb') as fh:
                raw = fh.read()
        except Exception as exc:
            return False, 'Could not read sound: {}'.format(exc)
    if not raw:
        return False, 'Sound "{}" is empty.'.format(clean)
    raw, ext_found = prepare_nwn_audio_bytes(raw, ext=ext_found)
    suffix = '.' + (ext_found if ext_found in ('wav', 'mp3') else 'wav')
    stop_resource_audio()
    try:
        fd, tmp_path = tempfile.mkstemp(prefix='neveredit_sfx_', suffix=suffix)
        with os.fdopen(fd, 'wb') as fh:
            fh.write(raw)
    except Exception as exc:
        return False, 'Temp file error: {}'.format(exc)
    cmd = audio_player_command(tmp_path, ext=ext_found)
    if not cmd:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return False, 'No audio player available on this platform.'
    try:
        _active_preview_temp_path = tmp_path
        if cmd[0] == '__winsound__':
            import winsound
            winsound.PlaySound(tmp_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            _active_preview_proc = '__winsound__'
        else:
            _active_preview_proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        return True, 'Playing {}'.format(clean)
    except Exception as exc:
        stop_resource_audio()
        return False, 'Playback failed: {}'.format(exc)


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
        raw, ext = prepare_nwn_audio_bytes(
            self.raw_bytes,
            ext=str(getattr(self.entry, 'ext', 'wav')).lower(),
        )
        if not raw:
            self.status_label.SetLabel('Audio resource is empty.')
            return
        fd, path = tempfile.mkstemp(suffix='.' + ext)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(raw)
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
