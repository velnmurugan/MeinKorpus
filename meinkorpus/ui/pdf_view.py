"""Annotatable PDF page view.

Renders pages from QPdfDocument into images, lays them out vertically, and supports:
  * text selection by dragging (uses QPdfDocument.getSelection), Ctrl+C to copy
  * highlighter tool: drag over text -> persistent colored highlight
  * sticky notes: click to place a note anchored at a point on the page
  * drawing stored highlights back on the page, click a highlight to select/edit it
All coordinates stored in PDF points with origin top-left (what QtPdf uses).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions, QPdfSearchModel
from PySide6.QtWidgets import QAbstractScrollArea, QToolTip

GAP = 12          # px between pages
MARGIN = 16       # px around pages
DPI = 96.0


@dataclass
class Annot:
    id: int
    page: int
    kind: str                 # 'highlight' | 'note'
    color: str
    text: str
    comment: str = ""
    rects: list = field(default_factory=list)   # [[x,y,w,h], ...] points


def fix_pdf_text(t: str) -> str:
    """Some PDFs make QtPdf return text as UTF-16 byte pairs packed into one character each ('洀攀渀琀' for 'ment').
    Detect that pattern and unpack it; real CJK text is left alone."""
    if not t:
        return t
    cand = [c for c in t if not c.isspace()]
    if not cand:
        return t

    def packed(c: str) -> bool:
        o = ord(c)
        return 0x2000 <= o <= 0x7EFF and 0x20 <= (o >> 8) <= 0x7E and (o & 0xFF) <= 0x7E
    if sum(packed(c) for c in cand) / len(cand) < 0.6:
        return t
    out = []
    for c in t:
        if packed(c):
            o = ord(c)
            out.append(chr(o >> 8))
            if o & 0xFF:
                out.append(chr(o & 0xFF))
        else:
            out.append(c)
    return "".join(out)


class PdfView(QAbstractScrollArea):
    page_changed = Signal(int)
    selection_changed = Signal(str)                 # selected text ('' when none)
    highlight_requested = Signal(int, str, list)    # page, text, rects  -> caller stores
    note_requested = Signal(int, float, float)      # page, x, y -> caller opens dialog
    text_requested = Signal(int, float, float)      # page, x, y -> caller asks for the text of a text box
    annot_clicked = Signal(int)                     # annot id
    zoom_changed = Signal(float)
    context_requested = Signal(object)              # global position of a right-click on the page

    TOOL_SELECT, TOOL_HIGHLIGHT, TOOL_NOTE, TOOL_TEXT = "select", "highlight", "note", "text"
    TEXT_BOX_W = 190.0          # width of a text box in PDF points
    TEXT_BOX_PT = 9.5           # font size in PDF points

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = QPdfDocument(self)
        self.search = QPdfSearchModel(self)
        self.search.setDocument(self.doc)
        self.zoom = 1.0
        self.fit_width = True
        self.tool = self.TOOL_SELECT
        self.highlight_color = "#ffe066"
        self.annots: list[Annot] = []
        self.selected_annot: int | None = None
        self.search_results: list[tuple[int, list[QRectF]]] = []
        self._cache: dict[int, QImage] = {}
        self._page_sizes: list[QSizeF] = []
        self._offsets: list[int] = []
        self._content_h = 0
        self._drag_start: tuple[int, QPointF] | None = None
        self._sel_page = -1
        self._sel_polys: list[QPolygonF] = []
        self._sel_text = ""
        self._cur_page = 0
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.viewport().setCursor(Qt.IBeamCursor)

    # ------------------------------------------------------------- loading
    def load(self, path: str | None) -> None:
        self.doc.close()
        self._cache.clear()
        self.annots = []
        self.search_results = []
        self._clear_selection()
        if path:
            self.doc.load(path)
        self._page_sizes = [self.doc.pagePointSize(i) for i in range(self.doc.pageCount())]
        self._relayout()
        self.verticalScrollBar().setValue(0)
        self.viewport().update()

    def page_count(self) -> int:
        return len(self._page_sizes)

    def set_annots(self, annots: list[Annot]) -> None:
        self.annots = annots
        self.viewport().update()

    # -------------------------------------------------------------- layout
    def _scale(self) -> float:
        return self.zoom * DPI / 72.0

    def _relayout(self) -> None:
        if not self._page_sizes:
            self._offsets, self._content_h = [], 0
            self.verticalScrollBar().setRange(0, 0)
            return
        if self.fit_width:
            avail = self.viewport().width() - 2 * MARGIN
            widest = max(s.width() for s in self._page_sizes)
            self.zoom = max(0.1, avail / (widest * DPI / 72.0))
            self.zoom_changed.emit(self.zoom)
        sc = self._scale()
        y = MARGIN
        self._offsets = []
        for s in self._page_sizes:
            self._offsets.append(y)
            y += int(s.height() * sc) + GAP
        self._content_h = y - GAP + MARGIN
        widest_px = int(max(s.width() for s in self._page_sizes) * sc) + 2 * MARGIN
        self.verticalScrollBar().setRange(0, max(0, self._content_h - self.viewport().height()))
        self.verticalScrollBar().setPageStep(self.viewport().height())
        self.verticalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setRange(0, max(0, widest_px - self.viewport().width()))
        self.horizontalScrollBar().setPageStep(self.viewport().width())
        self._cache.clear()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()
        self.viewport().update()

    def set_zoom(self, zoom: float | None) -> None:
        """zoom=None -> fit width."""
        frac = self._scroll_fraction()
        if zoom is None:
            self.fit_width = True
        else:
            self.fit_width = False
            self.zoom = max(0.2, min(6.0, zoom))
            self.zoom_changed.emit(self.zoom)
        self._relayout()
        self._set_scroll_fraction(frac)
        self.viewport().update()

    def _scroll_fraction(self) -> float:
        return self.verticalScrollBar().value() / max(1, self._content_h)

    def _set_scroll_fraction(self, f: float) -> None:
        self.verticalScrollBar().setValue(int(f * self._content_h))

    def page_rect(self, page: int) -> QRect:
        """Rect of page in viewport pixels (accounts for scrolling)."""
        sc = self._scale()
        s = self._page_sizes[page]
        w, h = int(s.width() * sc), int(s.height() * sc)
        x = MARGIN + max(0, (self.viewport().width() - 2 * MARGIN - w) // 2) - self.horizontalScrollBar().value()
        return QRect(x, self._offsets[page] - self.verticalScrollBar().value(), w, h)

    def _page_at(self, pos: QPoint) -> int:
        for i in range(len(self._offsets)):
            r = self.page_rect(i)
            if r.top() - GAP // 2 <= pos.y() <= r.bottom() + GAP // 2:
                return i
        return -1

    def to_page_pt(self, page: int, pos: QPoint) -> QPointF:
        r = self.page_rect(page)
        sc = self._scale()
        return QPointF((pos.x() - r.x()) / sc, (pos.y() - r.y()) / sc)

    def from_page_pt(self, page: int, pt: QPointF) -> QPointF:
        r = self.page_rect(page)
        sc = self._scale()
        return QPointF(r.x() + pt.x() * sc, r.y() + pt.y() * sc)

    def _rect_px(self, page: int, rc) -> QRectF:
        x, y, w, h = rc
        sc = self._scale()
        r = self.page_rect(page)
        return QRectF(r.x() + x * sc, r.y() + y * sc, w * sc, h * sc)

    # ----------------------------------------------------------- navigation
    def go_to(self, page: int, y_pt: float = 0.0) -> None:
        if 0 <= page < len(self._offsets):
            self.verticalScrollBar().setValue(int(self._offsets[page] + y_pt * self._scale() - 8))

    def current_page(self) -> int:
        return self._cur_page

    def _on_scroll(self, _v):
        mid = self.viewport().height() // 3
        page = 0
        for i in range(len(self._offsets)):
            if self.page_rect(i).top() <= mid:
                page = i
        if page != self._cur_page:
            self._cur_page = page
            self.page_changed.emit(page)
        self.viewport().update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1))
            e.accept()
            return
        super().wheelEvent(e)

    # ------------------------------------------------------------ rendering
    def _image(self, page: int) -> QImage:
        img = self._cache.get(page)
        if img is None:
            sc = self._scale()
            s = self._page_sizes[page]
            size = QSize(max(1, int(s.width() * sc)), max(1, int(s.height() * sc)))
            img = self.doc.render(page, size, QPdfDocumentRenderOptions())
            self._cache[page] = img
            # keep cache small
            if len(self._cache) > 8:
                for k in list(self._cache)[:-6]:
                    if abs(k - page) > 3:
                        self._cache.pop(k, None)
        return img

    def paintEvent(self, _e):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor("#eceff1"))
        if not self._page_sizes:
            p.setPen(QColor("#999"))
            p.drawText(self.viewport().rect(), Qt.AlignCenter, "No PDF loaded")
            return
        vp = self.viewport().rect()
        for i in range(len(self._page_sizes)):
            r = self.page_rect(i)
            if r.bottom() < vp.top() or r.top() > vp.bottom():
                continue
            p.fillRect(r.adjusted(2, 2, 2, 2), QColor(0, 0, 0, 40))
            p.fillRect(r, Qt.white)
            p.drawImage(r.topLeft(), self._image(i))
            self._paint_annots(p, i)
            self._paint_search(p, i)
            if i == self._sel_page and self._sel_polys:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(51, 122, 255, 80))
                for poly in self._sel_polys:
                    p.drawPolygon(self._poly_px(i, poly))

    def _poly_px(self, page: int, poly: QPolygonF) -> QPolygonF:
        return QPolygonF([self.from_page_pt(page, pt) for pt in poly])

    def _paint_annots(self, p: QPainter, page: int):
        p.setRenderHint(QPainter.Antialiasing)
        for a in self.annots:
            if a.page != page:
                continue
            c = QColor(a.color)
            if a.kind == "highlight":
                c.setAlpha(110 if a.id != self.selected_annot else 170)
                p.setBrush(c)
                p.setPen(QPen(QColor(a.color).darker(130), 1) if a.id == self.selected_annot else Qt.NoPen)
                for rc in a.rects:
                    p.drawRect(self._rect_px(page, rc))
            elif a.kind == "text":      # text box written onto the page
                if not a.rects:
                    continue
                x, y, w = a.rects[0][0], a.rects[0][1], (a.rects[0][2] or self.TEXT_BOX_W)
                sc = self._scale()
                tl = self.from_page_pt(page, QPointF(x, y))
                f = QFont()
                f.setPixelSize(max(6, int(self.TEXT_BOX_PT * sc)))
                p.setFont(f)
                pad = 3 * sc
                box = QRectF(tl.x(), tl.y(), w * sc, 10000)
                need = p.boundingRect(box.adjusted(pad, pad, -pad, 0), Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, a.text)
                frame = QRectF(tl.x(), tl.y(), w * sc, need.height() + 2 * pad)
                bg = QColor(a.color)
                bg.setAlpha(235)
                p.setBrush(bg)
                p.setPen(QPen(QColor("#2f6fdb") if a.id == self.selected_annot else QColor(a.color).darker(140), 1.2))
                p.drawRect(frame)
                p.setPen(QColor("#1a1a1a"))
                p.drawText(frame.adjusted(pad, pad, -pad, -pad), Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, a.text)
            else:  # note icon
                if not a.rects:
                    continue
                x, y = a.rects[0][0], a.rects[0][1]
                pt = self.from_page_pt(page, QPointF(x, y))
                r = QRectF(pt.x() - 9, pt.y() - 9, 20, 20)
                p.setBrush(c)
                p.setPen(QPen(QColor(a.color).darker(150), 1.5 if a.id == self.selected_annot else 1))
                path = QPainterPath()
                path.addRoundedRect(r, 4, 4)
                p.drawPath(path)
                p.setPen(QColor("#333"))
                f = QFont()
                f.setPointSize(9)
                f.setBold(True)
                p.setFont(f)
                p.drawText(r, Qt.AlignCenter, "✎")

    def _paint_search(self, p: QPainter, page: int):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 140, 0, 90))
        for pg, rects in self.search_results:
            if pg == page:
                for rf in rects:
                    p.drawRect(self._rect_px(page, (rf.x(), rf.y(), rf.width(), rf.height())))

    # ------------------------------------------------------------ selection
    def _clear_selection(self):
        self._sel_page, self._sel_polys, self._sel_text = -1, [], ""
        self.selection_changed.emit("")

    def selected_text(self) -> str:
        return self._sel_text

    def _update_selection(self, page: int, a: QPointF, b: QPointF):
        sel = self.doc.getSelection(page, a, b)
        if sel.isValid():
            self._sel_page, self._sel_polys, self._sel_text = page, sel.bounds(), fix_pdf_text(sel.text())
        else:
            self._sel_page, self._sel_polys, self._sel_text = page, [], ""
        self.selection_changed.emit(self._sel_text)
        self.viewport().update()

    def _selection_rects(self) -> list[list[float]]:
        out = []
        for poly in self._sel_polys:
            br = poly.boundingRect()
            out.append([round(br.x(), 2), round(br.y(), 2), round(br.width(), 2), round(br.height(), 2)])
        return _merge_line_rects(out)

    def copy_selection(self):
        if self._sel_text:
            QGuiApplication.clipboard().setText(self._sel_text)

    def keyPressEvent(self, e):
        if e.matches(e.StandardKey.Copy):
            self.copy_selection()
        elif e.key() == Qt.Key_Escape:
            self._clear_selection()
            self.selected_annot = None
            self.viewport().update()
        else:
            super().keyPressEvent(e)

    # ---------------------------------------------------------------- mouse
    def set_tool(self, tool: str):
        self.tool = tool
        self.viewport().setCursor({self.TOOL_SELECT: Qt.IBeamCursor, self.TOOL_HIGHLIGHT: Qt.CrossCursor,
                                   self.TOOL_NOTE: Qt.PointingHandCursor, self.TOOL_TEXT: Qt.CrossCursor}[tool])

    def _annot_at(self, page: int, pt: QPointF) -> Annot | None:
        sc = self._scale()
        for a in reversed(self.annots):
            if a.page != page:
                continue
            if a.kind == "note" and a.rects:
                x, y = a.rects[0][0], a.rects[0][1]
                if abs(pt.x() - x) * sc <= 11 and abs(pt.y() - y) * sc <= 11:
                    return a
            else:
                for x, y, w, h in a.rects:
                    if x <= pt.x() <= x + w and y <= pt.y() <= y + h:
                        return a
        return None

    def contextMenuEvent(self, e):
        self.context_requested.emit(e.globalPos())

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        page = self._page_at(e.position().toPoint())
        if page < 0:
            return
        pt = self.to_page_pt(page, e.position().toPoint())
        if self.tool == self.TOOL_NOTE:
            self.note_requested.emit(page, pt.x(), pt.y())
            return
        if self.tool == self.TOOL_TEXT:
            self.text_requested.emit(page, pt.x(), pt.y())
            return
        hit = self._annot_at(page, pt)
        if hit and self.tool == self.TOOL_SELECT:
            self.selected_annot = hit.id
            self._clear_selection()
            self.annot_clicked.emit(hit.id)
            self.viewport().update()
            return
        self.selected_annot = None
        self._drag_start = (page, pt)
        self._update_selection(page, pt, pt)

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._drag_start:
            page, start = self._drag_start
            # clamp to the same page
            r = self.page_rect(page)
            clamped = QPoint(min(max(pos.x(), r.left()), r.right()), min(max(pos.y(), r.top()), r.bottom()))
            self._update_selection(page, start, self.to_page_pt(page, clamped))
        else:
            page = self._page_at(pos)
            if page >= 0:
                a = self._annot_at(page, self.to_page_pt(page, pos))
                if a:
                    QToolTip.showText(e.globalPosition().toPoint(), (a.text[:300] + ("\n— " + a.comment if a.comment else "")), self.viewport())
                    self.viewport().setCursor(Qt.PointingHandCursor)
                    return
            self.set_tool(self.tool)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self._drag_start:
            return
        self._drag_start = None
        if self.tool == self.TOOL_HIGHLIGHT and self._sel_text.strip():
            self.highlight_requested.emit(self._sel_page, self._sel_text, self._selection_rects())
            self._clear_selection()
            self.viewport().update()

    def mouseDoubleClickEvent(self, e):
        """Double-click selects the word under the cursor."""
        page = self._page_at(e.position().toPoint())
        if page < 0:
            return
        pt = self.to_page_pt(page, e.position().toPoint())
        sel = self.doc.getSelection(page, QPointF(pt.x() - 1, pt.y()), QPointF(pt.x() + 1, pt.y()))
        if sel.isValid():
            idx = sel.startIndex()
            text = self.doc.getAllText(page).text()
            s = idx
            while s > 0 and not text[s - 1].isspace():
                s -= 1
            t = idx
            while t < len(text) and not text[t].isspace():
                t += 1
            word = self.doc.getSelectionAtIndex(page, s, max(1, t - s))
            if word.isValid():
                self._sel_page, self._sel_polys, self._sel_text = page, word.bounds(), fix_pdf_text(word.text())
                self.selection_changed.emit(self._sel_text)
                self.viewport().update()

    # --------------------------------------------------------------- search
    def set_search(self, query: str) -> int:
        self.search.setSearchString(query)
        self.search_results = []
        if query.strip():
            for page in range(self.page_count()):
                for r in self.search.resultsOnPage(page):
                    self.search_results.append((page, r.rectangles()))
        self.viewport().update()
        return len(self.search_results)

    def go_to_result(self, i: int) -> None:
        if 0 <= i < len(self.search_results):
            page, rects = self.search_results[i]
            y = rects[0].y() if rects else 0
            self.go_to(page, max(0.0, y - 60))


def _merge_line_rects(rects: list[list[float]]) -> list[list[float]]:
    """Merge rectangles on the same text line (same y/height) into one span."""
    rects = sorted(rects, key=lambda r: (round(r[1]), r[0]))
    out: list[list[float]] = []
    for r in rects:
        if out and abs(out[-1][1] - r[1]) < 2 and abs(out[-1][3] - r[3]) < 2 and r[0] <= out[-1][0] + out[-1][2] + 3:
            last = out[-1]
            x2 = max(last[0] + last[2], r[0] + r[2])
            last[2] = round(x2 - last[0], 2)
        else:
            out.append(list(r))
    return out
