"""Built-in PDF reader (QtPdf) with page navigation, zoom, and page-anchored highlights/notes."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QSpinBox, QSplitter, QToolBar, QVBoxLayout, QWidget,
)

from paperdesk.core.db import Database, Paper

HL_COLORS = {"Yellow": "#ffe066", "Green": "#b2f2bb", "Blue": "#a5d8ff", "Pink": "#ffc9de", "Orange": "#ffd8a8"}


class PdfViewer(QWidget):
    page_changed = Signal(int)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self.doc = QPdfDocument(self)
        self.search = QPdfSearchModel(self)
        self.search.setDocument(self.doc)

        self.view = QPdfView(self)
        self.view.setDocument(self.doc)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.view.setSearchModel(self.search)
        self.nav = self.view.pageNavigator()
        self.nav.currentPageChanged.connect(self._on_page)

        tb = QToolBar()
        tb.setMovable(False)
        self.prev_btn = QAction("◀", self, triggered=lambda: self.go_to(self.nav.currentPage() - 1))
        self.next_btn = QAction("▶", self, triggered=lambda: self.go_to(self.nav.currentPage() + 1))
        self.prev_btn.setShortcut(QKeySequence("PgUp"))
        self.next_btn.setShortcut(QKeySequence("PgDown"))
        tb.addAction(self.prev_btn)
        self.page_box = QSpinBox()
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda v: self.go_to(v - 1))
        tb.addWidget(self.page_box)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addAction(self.next_btn)
        tb.addSeparator()
        self.zoom = QComboBox()
        self.zoom.addItems(["Fit width", "Fit page", "75%", "100%", "125%", "150%", "200%"])
        self.zoom.currentTextChanged.connect(self._zoom)
        tb.addWidget(self.zoom)
        tb.addSeparator()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find in PDF…")
        self.find.setMaximumWidth(180)
        self.find.returnPressed.connect(self._find_next)
        tb.addWidget(self.find)
        tb.addAction(QAction("Next", self, triggered=self._find_next))
        tb.addSeparator()
        tb.addAction(QAction("＋ Highlight / note", self, triggered=self.add_highlight))

        self.hl_list = QListWidget()
        self.hl_list.setMinimumWidth(200)
        self.hl_list.itemClicked.connect(self._jump_hl)
        self.hl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.hl_list.customContextMenuRequested.connect(self._hl_menu)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.view)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.addWidget(QLabel("Highlights & page notes"))
        rl.addWidget(self.hl_list)
        split.addWidget(right)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(tb)
        lay.addWidget(split)
        self._find_idx = -1

    # ------------------------------------------------------------- loading
    def load(self, paper: Paper | None) -> None:
        if self.paper and self.paper.id != (paper.id if paper else None):
            self._save_position()
        self.paper = paper
        self.hl_list.clear()
        if not paper or not paper.abs_path.exists():
            self.doc.close()
            self.page_total.setText(" / 0 ")
            return
        self.doc.load(str(paper.abs_path))
        n = self.doc.pageCount()
        self.page_box.setMaximum(max(1, n))
        self.page_total.setText(f" / {n} ")
        if paper.last_page and paper.last_page < n:
            self.go_to(paper.last_page)
        self.reload_highlights()

    def _save_position(self) -> None:
        if self.paper:
            self.db.update_paper(self.paper.id, last_page=self.nav.currentPage())

    def closeEvent(self, e):
        self._save_position()
        super().closeEvent(e)

    # ------------------------------------------------------------ navigate
    def go_to(self, page: int) -> None:
        if 0 <= page < self.doc.pageCount():
            self.nav.jump(page, QPointF(), self.nav.currentZoom())

    def _on_page(self, page: int) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(page + 1)
        self.page_box.blockSignals(False)
        self.page_changed.emit(page)

    def _zoom(self, text: str) -> None:
        if text == "Fit width":
            self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        elif text == "Fit page":
            self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        else:
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.view.setZoomFactor(int(text.rstrip("%")) / 100)

    def _find_next(self) -> None:
        q = self.find.text().strip()
        if not q:
            return
        if self.search.searchString() != q:
            self.search.setSearchString(q)
            self._find_idx = -1
        n = self.search.rowCount()
        if n == 0:
            return
        self._find_idx = (self._find_idx + 1) % n
        self.view.setCurrentSearchResultIndex(self._find_idx)
        r = self.search.resultAtIndex(self._find_idx)
        self.nav.jump(r.page(), r.location(), self.nav.currentZoom())

    # ---------------------------------------------------------- highlights
    def add_highlight(self) -> None:
        if not self.paper:
            return
        page = self.nav.currentPage()
        text, ok = QInputDialog.getMultiLineText(
            self, f"Highlight on page {page + 1}",
            "Paste the passage (select text in the PDF, Ctrl+C) and/or write a note:", "")
        if not ok or not text.strip():
            return
        color, ok = QInputDialog.getItem(self, "Color", "Highlight color:", list(HL_COLORS), 0, False)
        self.db.add_highlight(self.paper.id, page, text.strip(), color=HL_COLORS.get(color, "#ffe066"))
        self.reload_highlights()

    def reload_highlights(self) -> None:
        self.hl_list.clear()
        if not self.paper:
            return
        for h in self.db.highlights_of(self.paper.id):
            it = QListWidgetItem(f"p.{h['page'] + 1}  {h['text'][:120]}")
            it.setData(Qt.UserRole, h)
            it.setToolTip(h["text"] + ("\n\n" + h["comment"] if h["comment"] else ""))
            from PySide6.QtGui import QColor
            it.setBackground(QColor(h["color"]))
            self.hl_list.addItem(it)

    def _jump_hl(self, it: QListWidgetItem) -> None:
        self.go_to(it.data(Qt.UserRole)["page"])

    def _hl_menu(self, pos) -> None:
        it = self.hl_list.itemAt(pos)
        if not it:
            return
        h = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(QAction("Edit text…", self, triggered=lambda: self._edit_hl(h)))
        m.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_highlight(h["id"]), self.reload_highlights())))
        m.exec(self.hl_list.viewport().mapToGlobal(pos))

    def _edit_hl(self, h: dict) -> None:
        text, ok = QInputDialog.getMultiLineText(self, "Edit highlight", "Text / note:", h["text"])
        if ok:
            self.db.update_highlight(h["id"], text=text.strip())
            self.reload_highlights()

    def all_highlights_markdown(self) -> str:
        if not self.paper:
            return ""
        return "\n".join(f"- (p.{h['page'] + 1}) {h['text']}" for h in self.db.highlights_of(self.paper.id))
