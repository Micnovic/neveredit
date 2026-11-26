"""Read-only viewer pages for the modern resource browser."""

import wx
import wx.dataview
import wx.grid
import wx.propgrid
import wx.stc

from .gff_tree import populate_gff_tree
from .strrefs import StrRefResolver
from .viewer_registry import ViewerRegistry, arrange_viewer_pages


def _mono_font():
    return wx.Font(11, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)


def hex_dump(data, limit=65536):
    data = bytes(data[:limit])
    lines = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        hex_part = ' '.join('{:02X}'.format(byte) for byte in chunk)
        ascii_part = ''.join(chr(byte) if 32 <= byte < 127 else '.' for byte in chunk)
        lines.append('{:08X}  {:<47}  {}'.format(offset, hex_part, ascii_part))
    return '\n'.join(lines)


class InfoPanel(wx.Panel):
    def __init__(self, parent, entry):
        super().__init__(parent)
        sizer = wx.FlexGridSizer(cols=2, vgap=6, hgap=14)
        sizer.AddGrowableCol(1, 1)
        fields = [
            ('Name', entry.name),
            ('ResRef', entry.resref or '(empty)'),
            ('Type', '{} ({})'.format(entry.ext, entry.type_id)),
            ('Size', '{} bytes'.format(entry.size)),
            ('Source', entry.source),
        ]
        for label, value in fields:
            caption = wx.StaticText(self, -1, label + ':')
            caption.SetFont(caption.GetFont().Bold())
            sizer.Add(caption, 0, wx.ALIGN_RIGHT | wx.ALIGN_TOP)
            sizer.Add(wx.StaticText(self, -1, str(value)), 1, wx.EXPAND)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(sizer, 0, wx.EXPAND | wx.ALL, 12)
        self.SetSizer(outer)


class TextViewer(wx.Panel):
    def __init__(self, parent, text):
        super().__init__(parent)
        self.editor = wx.stc.StyledTextCtrl(self, -1)
        self.editor.StyleSetFont(wx.stc.STC_STYLE_DEFAULT, _mono_font())
        self.editor.SetLexer(wx.stc.STC_LEX_CONTAINER)
        self.editor.SetWrapMode(wx.stc.STC_WRAP_WORD)
        self.editor.SetText(text)
        self.editor.SetReadOnly(True)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.editor, 1, wx.EXPAND)
        self.SetSizer(sizer)


class HexViewer(wx.Panel):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.text = wx.TextCtrl(
            self, -1, '',
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
        )
        self.text.SetFont(_mono_font())
        self.text.SetValue(hex_dump(data))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 1, wx.EXPAND)
        self.SetSizer(sizer)


class GridViewer(wx.Panel):
    def __init__(self, parent, parsed):
        super().__init__(parent)
        self.grid = wx.grid.Grid(self, -1)
        labels = list(parsed.columnLabels)
        rows = list(parsed.getRows())
        self.grid.CreateGrid(max(1, len(rows)), max(1, len(labels)))
        for column, label in enumerate(labels):
            self.grid.SetColLabelValue(column, label)
        for row_index, row in enumerate(rows):
            for column in range(len(labels)):
                value = row[column] if column < len(row) else ''
                self.grid.SetCellValue(row_index, column, value)
        self.grid.EnableEditing(False)
        self.grid.AutoSizeColumns()
        self.grid.SetRowLabelSize(60)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.grid, 1, wx.EXPAND)
        self.SetSizer(sizer)


class GFFViewer(wx.Panel):
    def __init__(self, parent, parsed, resolver=None):
        super().__init__(parent)
        self.tree = wx.dataview.TreeListCtrl(self, -1)
        populate_gff_tree(self.tree, parsed, resolver)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.tree, 1, wx.EXPAND)
        self.SetSizer(sizer)


class ConversationViewer(wx.Panel):
    """Read-only tree of NPCs, player replies and link nodes in a DLG file."""

    def __init__(self, parent, model):
        super().__init__(parent)
        self.model = model
        self.tree = wx.dataview.TreeListCtrl(self, -1)
        self.tree.AppendColumn('Node', width=170)
        self.tree.AppendColumn('Text', width=420)
        self.tree.AppendColumn('Speaker', width=140)
        self.tree.AppendColumn('Script', width=140)
        self.tree.AppendColumn('Comment', width=180)

        root = self.tree.AppendItem(
            self.tree.GetRootItem(), model.name or 'Conversation',
        )
        self.tree.SetItemText(root, 1, model.summary)
        for node in model.roots:
            self._add_node(root, node)
        self.tree.Expand(root)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.tree, 1, wx.EXPAND)
        self.SetSizer(sizer)

    def _add_node(self, parent, node):
        item = self.tree.AppendItem(parent, node.label)
        self.tree.SetItemText(item, 1, node.text)
        self.tree.SetItemText(item, 2, node.speaker)
        self.tree.SetItemText(item, 3, node.script)
        self.tree.SetItemText(item, 4, node.comment)
        for child in node.children:
            self._add_node(item, child)
        self.tree.Expand(item)


class PropertyViewer(wx.Panel):
    """Read-only, domain-specific view of a resource's GFF fields."""

    def __init__(self, parent, rows):
        super().__init__(parent)
        self.rows = list(rows)
        self.grid = wx.propgrid.PropertyGrid(self, -1)
        self.categories = {}

        for row in self.rows:
            category = self.categories.get(row.section)
            if category is None:
                category = wx.propgrid.PropertyCategory(row.section)
                self.grid.Append(category)
                self.categories[row.section] = category
            prop = wx.propgrid.StringProperty(row.name, value=row.display)
            self.grid.AppendIn(category, prop)
            self.grid.SetPropertyReadOnly(prop)

        sizer = wx.BoxSizer(wx.VERTICAL)
        if self.rows:
            sizer.Add(self.grid, 1, wx.EXPAND)
        else:
            message = wx.StaticText(self, -1, 'No semantic properties available.')
            sizer.Add(message, 0, wx.ALL, 12)
        self.SetSizer(sizer)


class ImageViewer(wx.ScrolledWindow):
    def __init__(self, parent, image):
        super().__init__(parent)
        self.SetScrollRate(10, 10)
        self.bitmap = wx.StaticBitmap(self, -1)
        self.image = self._to_wx_image(image)
        self.Bind(wx.EVT_SIZE, self.on_size)
        self._render()

    @staticmethod
    def _to_wx_image(pil_image):
        if pil_image.mode not in ('RGB', 'RGBA'):
            pil_image = pil_image.convert('RGBA')
        rgb = pil_image.convert('RGB')
        wx_image = wx.Image(*rgb.size, rgb.tobytes())
        if pil_image.mode == 'RGBA':
            wx_image.SetAlphaData(pil_image.getchannel('A').tobytes())
        return wx_image

    def on_size(self, event):
        self._render()
        event.Skip()

    def _render(self):
        width, height = self.image.GetSize()
        if width <= 0 or height <= 0:
            return
        client_width, client_height = self.GetClientSize()
        if client_width < 20 or client_height < 20:
            client_width, client_height = 800, 600
        scale = min(1.0, (client_width - 20) / width, (client_height - 20) / height)
        target_width = max(1, int(width * scale))
        target_height = max(1, int(height * scale))
        quality = getattr(wx, 'IMAGE_QUALITY_HIGH', wx.IMAGE_QUALITY_BICUBIC)
        scaled = self.image.Scale(target_width, target_height, quality)
        self.bitmap.SetBitmap(scaled.ConvertToBitmap())
        self.SetVirtualSize((target_width, target_height))
        self.Layout()


class ViewerNotebook(wx.Notebook):
    def __init__(self, parent, registry=None, strrefs=None):
        super().__init__(parent, -1)
        self.strrefs = strrefs or StrRefResolver()
        # Injectable so tests and future specialized viewers can customize
        # dispatch without touching this widget.
        self.registry = registry or ViewerRegistry(self.strrefs)
        if registry is not None:
            if strrefs is not None:
                self.strrefs = strrefs
                self.registry.strrefs = strrefs
            else:
                self.strrefs = getattr(self.registry, 'strrefs', self.strrefs)
        self.current_entry = None

    def set_strrefs(self, resolver):
        """Update the resolver used by current and future viewer pages."""
        self.strrefs = resolver or StrRefResolver()
        self.registry.strrefs = self.strrefs

    def clear(self):
        while self.GetPageCount():
            self.DeletePage(0)
        self.current_entry = None

    def show_entry(self, entry, parsed):
        self.clear()
        self.current_entry = entry

        context_pages, hex_pages = arrange_viewer_pages(
            self.registry.create_pages(self, entry, parsed),
        )
        for page in context_pages:
            self.AddPage(page.window, page.title)
        self.AddPage(InfoPanel(self, entry), 'Info')
        for page in hex_pages:
            self.AddPage(page.window, page.title)

        self.Layout()
