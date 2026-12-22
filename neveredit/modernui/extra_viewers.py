"""Specialized viewers for SSF soundsets, SET tilesets, MDL models, and NCS bytecode."""

import configparser
import io
import struct
import wx

from neveredit.file.NCSDisassembler import disassemble_ncs


SSF_SLOT_NAMES = (
    'Attack', 'Battlecry 1', 'Battlecry 2', 'Battlecry 3', 'Heal Me', 'Help',
    'Enemies Sighted', 'Flee', 'Taunt', 'Guard Me', 'Hold', 'Attack Grunt 1',
    'Attack Grunt 2', 'Attack Grunt 3', 'Pain Grunt 1', 'Pain Grunt 2',
    'Pain Grunt 3', 'Near Death', 'Death', 'Poisoned', 'Spell Failed',
    'Weapon Ineffective', 'Follow Me', 'Look Here', 'Group Party', 'Move Over',
    'Pick Lock', 'Search', 'Go Stealth', 'Can Do', 'Cannot Do', 'Task Complete',
    'Encumbered', 'Selected', 'Hello', 'Yes', 'No', 'Stop', 'Rest', 'Bored',
    'Goodbye', 'Thank You', 'Laugh', 'Cuss', 'Cheer', 'Something To Say',
    'Good Idea', 'Bad Idea', 'Threaten',
)


def parse_ssf_bytes(data):
    """Parse BioWare ``SSF V1.0`` binary data into ``[(slot, resref, strref), ...]``."""
    raw = bytes(data or b'')
    if len(raw) < 16 or raw[:8] != b'SSF V1.0':
        return []
    count, table_off = struct.unpack('<II', raw[8:16])
    rows = []
    for i in range(min(count, 128)):
        pos = table_off + i * 4
        if pos + 4 > len(raw):
            break
        entry_off = struct.unpack('<I', raw[pos:pos + 4])[0]
        if entry_off + 20 > len(raw):
            continue
        resref = raw[entry_off:entry_off + 16].split(b'\0', 1)[0].decode('latin1', errors='replace')
        strref = struct.unpack('<i', raw[entry_off + 16:entry_off + 20])[0]
        rows.append((i, resref, strref))
    return rows


class SSFViewerPanel(wx.Panel):
    """Table viewer for BioWare SSF soundsets with direct audio playback."""

    def __init__(self, parent, data, resolver=None, resources=None):
        super().__init__(parent)
        self.resources = resources
        self._rows = parse_ssf_bytes(data)

        toolbar = wx.BoxSizer(wx.HORIZONTAL)
        self.play_btn = wx.Button(self, -1, 'Play Selected', style=wx.BU_EXACTFIT)
        self.play_btn.Bind(wx.EVT_BUTTON, self._on_play_selected)
        self.status_lbl = wx.StaticText(self, -1, '')
        toolbar.Add(self.play_btn, 0, wx.RIGHT, 8)
        toolbar.Add(self.status_lbl, 1, wx.ALIGN_CENTER_VERTICAL)

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Slot', width=50)
        self.list_ctrl.InsertColumn(1, 'Action', width=140)
        self.list_ctrl.InsertColumn(2, 'Sound ResRef', width=150)
        self.list_ctrl.InsertColumn(3, 'StrRef', width=75)
        self.list_ctrl.InsertColumn(4, 'Text', width=260)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_play_selected)

        for slot, resref, strref in self._rows:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), str(slot))
            label = SSF_SLOT_NAMES[slot] if slot < len(SSF_SLOT_NAMES) else 'Slot {}'.format(slot)
            self.list_ctrl.SetItem(r, 1, label)
            self.list_ctrl.SetItem(r, 2, resref)
            self.list_ctrl.SetItem(r, 3, str(strref) if strref >= 0 else '')
            txt = ''
            if strref >= 0 and resolver is not None:
                txt = resolver.lookup(strref) or ''
            self.list_ctrl.SetItem(r, 4, txt)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(toolbar, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND)
        self.SetSizer(sizer)

    def play_slot(self, index):
        if not (0 <= index < len(self._rows)):
            return False, 'No sound slot selected.'
        _slot, resref, _strref = self._rows[index]
        if not resref:
            msg = 'Selected slot has no sound ResRef.'
            self.status_lbl.SetLabel(msg)
            return False, msg
        from .media_viewers import play_resource_audio
        ok, msg = play_resource_audio(self.resources, resref)
        self.status_lbl.SetLabel(msg)
        return ok, msg

    def _on_play_selected(self, _event):
        idx = self.list_ctrl.GetFirstSelected()
        self.play_slot(idx)


class SETViewerPanel(wx.Panel):
    """Searchable table viewer for BioWare SET tileset definitions."""

    def __init__(self, parent, text):
        super().__init__(parent)
        parser = configparser.ConfigParser()
        try:
            parser.read_string(str(text or ''))
        except Exception:
            pass
        self._tiles = []
        for sec in parser.sections():
            if sec.upper().startswith('TILE') and sec[4:].isdigit():
                tid = int(sec[4:])
                model = parser.get(sec, 'Model', fallback='')
                img = parser.get(sec, 'ImageMap2D', fallback='')
                corners = '{}/{}/{}/{}'.format(
                    parser.get(sec, 'TopLeft', fallback=''),
                    parser.get(sec, 'TopRight', fallback=''),
                    parser.get(sec, 'BottomLeft', fallback=''),
                    parser.get(sec, 'BottomRight', fallback=''),
                )
                self._tiles.append((tid, model, img, corners))
        self._tiles.sort(key=lambda t: t[0])

        self.search = wx.SearchCtrl(self, -1)
        self.search.SetDescriptiveText('Filter tiles by ID, model, or terrain...')
        self.search.Bind(wx.EVT_TEXT, self._on_filter)

        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Tile ID', width=70)
        self.list_ctrl.InsertColumn(1, 'Model', width=160)
        self.list_ctrl.InsertColumn(2, 'ImageMap2D', width=160)
        self.list_ctrl.InsertColumn(3, 'Corners (TL/TR/BL/BR)', width=240)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.search, 0, wx.EXPAND | wx.ALL, 6)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self._populate(self._tiles)

    def _populate(self, rows):
        self.list_ctrl.DeleteAllItems()
        for tid, model, img, corners in rows:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), str(tid))
            self.list_ctrl.SetItem(r, 1, model)
            self.list_ctrl.SetItem(r, 2, img)
            self.list_ctrl.SetItem(r, 3, corners)

    def _on_filter(self, _event):
        q = self.search.GetValue().strip().lower()
        if not q:
            self._populate(self._tiles)
        else:
            self._populate([
                t for t in self._tiles
                if q in str(t[0]) or q in t[1].lower() or q in t[2].lower() or q in t[3].lower()
            ])


class MDLViewerPanel(wx.Panel):
    """Standalone MDL model inspector showing 3D preview, nodes, meshes, and animations."""

    def __init__(self, parent, text_or_bytes, resources=None, resref=None):
        super().__init__(parent)
        if isinstance(text_or_bytes, (bytes, bytearray)):
            raw_bytes = bytes(text_or_bytes)
            raw_text = raw_bytes.decode('latin1', errors='replace')
        else:
            raw_text = str(text_or_bytes or '')
            raw_bytes = None

        nodes = []
        anims = []
        model_name = ''
        supermodel = ''
        for line in raw_text.splitlines():
            parts = line.strip().split()
            if not parts:
                continue
            head = parts[0].lower()
            if head == 'newmodel' and len(parts) >= 2:
                model_name = parts[1]
            elif head == 'setsupermodel' and len(parts) >= 3:
                supermodel = parts[2]
            elif head == 'node' and len(parts) >= 3:
                nodes.append((parts[1], parts[2]))
            elif head == 'newanim' and len(parts) >= 2:
                anims.append(parts[1])

        if not model_name and (raw_bytes is not None or (resources is not None and resref)):
            try:
                from .model_loader import ModelLoader
                from neveredit.vendor.cleanmodels import decompile, is_binary_mdl
                parsed_mdl = None
                if raw_bytes and is_binary_mdl(raw_bytes):
                    parsed_mdl = decompile(raw_bytes)
                elif resources is not None and resref:
                    parsed_mdl = ModelLoader(resources).get(resref)
                if parsed_mdl is not None:
                    model_name = str(getattr(parsed_mdl, 'name', '') or '')
                    supermodel = str(
                        getattr(parsed_mdl, 'super_model', None)
                        or getattr(parsed_mdl, 'supermodel', None)
                        or ''
                    )
                    nodes = [
                        (
                            str(getattr(n, 'node_type', None) or getattr(n, 'kind', 'node')),
                            str(getattr(n, 'name', '')),
                        )
                        for n in (getattr(parsed_mdl, 'nodes', None) or ())
                    ]
                    anims = [
                        str(getattr(a, 'name', ''))
                        for a in (getattr(parsed_mdl, 'animations', None) or ())
                    ]
            except Exception:
                pass

        summary = 'Model: {}   Supermodel: {}   Nodes: {}   Animations: {}'.format(
            model_name or '(binary/unknown)', supermodel or 'NULL', len(nodes), len(anims),
        )
        header = wx.StaticText(self, -1, summary)
        self.list_ctrl = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, 'Kind', width=120)
        self.list_ctrl.InsertColumn(1, 'Name', width=320)
        for ntype, nname in nodes:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), 'node:' + ntype)
            self.list_ctrl.SetItem(r, 1, nname)
        for aname in anims:
            r = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), 'animation')
            self.list_ctrl.SetItem(r, 1, aname)

        self.model_preview = None
        mdl_resref = str(resref or model_name or '').strip().lower()
        body = wx.BoxSizer(wx.HORIZONTAL)
        body.Add(self.list_ctrl, 1, wx.EXPAND)
        if resources is not None or mdl_resref:
            from .preview_widgets import create_model_preview
            self.model_preview = create_model_preview(
                self, resources=resources, resref=mdl_resref or None, size=(240, 240),
            )
            body.Add(self.model_preview, 1, wx.EXPAND | wx.LEFT, 6)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(header, 0, wx.ALL, 8)
        sizer.Add(body, 1, wx.EXPAND)
        self.SetSizer(sizer)


class NCSViewerPanel(wx.Panel):
    """Read-only NWScript bytecode disassembler viewer for ``.ncs`` resources."""

    def __init__(self, parent, data):
        super().__init__(parent)
        self.text = wx.TextCtrl(
            self, -1, disassemble_ncs(data),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
        )
        self.text.SetFont(wx.Font(
            11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
        ))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 1, wx.EXPAND)
        self.SetSizer(sizer)
