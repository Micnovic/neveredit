"""2D Tetris-style NWN inventory grid model (10x6 x 6 pages) and wx canvas widget."""

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class GridItem:
    resref: str
    width: int = 1
    height: int = 1
    page: int = 0
    x: int = 0
    y: int = 0
    base_item_id: int = -1


def resolve_item_grid_size(resref, resources=None, twoda=None) -> Tuple[int, int]:
    """Return ``(width, height)`` in inventory cells from ``UTI`` + ``baseitems.2da``."""
    if resources is None or not resref:
        return (1, 1)
    try:
        ent = resources.find_entry(str(resref).strip().lower(), 'UTI')
        if ent is None:
            return (1, 1)
        gff = resources.parse_entry(ent)
        if gff is None or gff.getRoot() is None:
            return (1, 1)
        base_id = int(gff.getRoot().entries.get('BaseItem', (-1,))[0])
        if base_id >= 0 and twoda is not None:
            row = twoda.get_row('baseitems', base_id)
            if row:
                w = max(1, min(10, int(row.get('InvSlotWidth') or 1)))
                h = max(1, min(6, int(row.get('InvSlotHeight') or 1)))
                return (w, h)
    except Exception:
        pass
    return (1, 1)


class InventoryGridModel:
    """wx-free 10x6 x 6-page NWN inventory packing & collision model."""

    def __init__(self, cols: int = 10, rows: int = 6, pages: int = 6):
        self.cols = int(cols)
        self.rows = int(rows)
        self.pages = int(pages)
        self.items: List[GridItem] = []

    def can_place(self, page: int, x: int, y: int, w: int, h: int, ignore_idx: Optional[int] = None) -> bool:
        if page < 0 or page >= self.pages:
            return False
        if x < 0 or y < 0 or x + w > self.cols or y + h > self.rows:
            return False
        for idx, it in enumerate(self.items):
            if ignore_idx is not None and idx == ignore_idx:
                continue
            if it.page != page:
                continue
            if not (x + w <= it.x or it.x + it.width <= x or y + h <= it.y or it.y + it.height <= y):
                return False
        return True

    def find_free_slot(self, w: int, h: int) -> Optional[Tuple[int, int, int]]:
        for page in range(self.pages):
            for y in range(self.rows - h + 1):
                for x in range(self.cols - w + 1):
                    if self.can_place(page, x, y, w, h):
                        return (page, x, y)
        return None

    def add_item(
        self, resref: str, w: int = 1, h: int = 1,
        page: Optional[int] = None, x: Optional[int] = None, y: Optional[int] = None,
        base_item_id: int = -1,
    ) -> Optional[int]:
        w = max(1, min(self.cols, int(w)))
        h = max(1, min(self.rows, int(h)))
        if page is not None and x is not None and y is not None and self.can_place(page, x, y, w, h):
            slot = (int(page), int(x), int(y))
        else:
            slot = self.find_free_slot(w, h)
        if slot is None:
            return None
        p, px, py = slot
        self.items.append(GridItem(str(resref), w, h, p, px, py, base_item_id))
        return len(self.items) - 1

    def move_item(self, idx: int, page: int, x: int, y: int) -> bool:
        if not (0 <= idx < len(self.items)):
            return False
        it = self.items[idx]
        if not self.can_place(page, x, y, it.width, it.height, ignore_idx=idx):
            return False
        it.page = int(page)
        it.x = int(x)
        it.y = int(y)
        return True

    def item_at(self, page: int, cell_x: int, cell_y: int) -> Optional[int]:
        for idx, it in enumerate(self.items):
            if it.page == page and it.x <= cell_x < it.x + it.width and it.y <= cell_y < it.y + it.height:
                return idx
        return None


try:
    import wx

    class InventoryGridCanvas(wx.Panel):
        """Interactive 10x6 paged inventory grid panel."""

        CELL = 32

        def __init__(self, parent, model: InventoryGridModel, editable: bool = True, on_moved=None):
            super().__init__(parent)
            self.model = model
            self.editable = editable
            self._on_moved = on_moved
            self.page = 0
            self.selected_idx = None

            self.page_choice = wx.Choice(
                self, -1, choices=['Page {}'.format(i + 1) for i in range(model.pages)],
            )
            self.page_choice.SetSelection(0)
            self.page_choice.Bind(wx.EVT_CHOICE, self._on_page_changed)

            self.canvas = wx.Panel(
                self, -1, size=(model.cols * self.CELL + 2, model.rows * self.CELL + 2),
            )
            self.canvas.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            self.canvas.Bind(wx.EVT_PAINT, self._on_paint)
            self.canvas.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)

            sizer = wx.BoxSizer(wx.VERTICAL)
            sizer.Add(self.page_choice, 0, wx.ALL, 4)
            sizer.Add(self.canvas, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
            self.SetSizer(sizer)

        def set_model(self, model: InventoryGridModel):
            self.model = model
            self.selected_idx = None
            self.canvas.Refresh()

        def _on_page_changed(self, _event=None):
            self.page = max(0, self.page_choice.GetSelection())
            self.canvas.Refresh()

        def _on_left_down(self, event):
            cx = event.GetX() // self.CELL
            cy = event.GetY() // self.CELL
            hit = self.model.item_at(self.page, cx, cy)
            if hit is not None:
                self.selected_idx = hit
                self.canvas.Refresh()
                return
            if self.editable and self.selected_idx is not None:
                if self.model.move_item(self.selected_idx, self.page, cx, cy):
                    if self._on_moved is not None:
                        self._on_moved(self.selected_idx, self.model.items[self.selected_idx])
                    self.canvas.Refresh()

        def _on_paint(self, _event):
            dc = wx.AutoBufferedPaintDC(self.canvas)
            dc.SetBackground(wx.Brush(wx.Colour(30, 32, 38)))
            dc.Clear()
            c = self.CELL
            dc.SetPen(wx.Pen(wx.Colour(65, 70, 82), 1))
            for x in range(self.model.cols + 1):
                dc.DrawLine(x * c, 0, x * c, self.model.rows * c)
            for y in range(self.model.rows + 1):
                dc.DrawLine(0, y * c, self.model.cols * c, y * c)

            for idx, it in enumerate(self.model.items):
                if it.page != self.page:
                    continue
                rx, ry = it.x * c + 1, it.y * c + 1
                rw, rh = it.width * c - 2, it.height * c - 2
                if idx == self.selected_idx:
                    dc.SetBrush(wx.Brush(wx.Colour(88, 130, 195)))
                    dc.SetPen(wx.Pen(wx.Colour(255, 230, 100), 2))
                else:
                    dc.SetBrush(wx.Brush(wx.Colour(62, 82, 112)))
                    dc.SetPen(wx.Pen(wx.Colour(140, 165, 200), 1))
                dc.DrawRectangle(rx, ry, rw, rh)
                dc.SetTextForeground(wx.Colour(240, 244, 250))
                dc.DrawText(it.resref[:10], rx + 3, ry + 3)
except Exception:
    InventoryGridCanvas = None
