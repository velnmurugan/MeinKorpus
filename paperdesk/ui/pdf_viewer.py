"""Reader: toolbar + annotatable PDF view | side panel (highlights & notes, live notes editor)."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QSpinBox, QSplitter, QTabWidget, QToolBar, QToolButton, QVBoxLayout,
    QWidget,
)

from paperdesk.core.db import Database, Paper
from paperdesk.ui.pdf_view import Annot, PdfView

HL_COLORS = [("Yellow", "#ffe066"), ("Green", "#b2f2bb"), ("Blue", "#a5d8ff"), ("Pink", "#ffc9de"), ("Orange", "#ffd8a8")]


class _AnnotDialog(QDialog):
    def __init__(self, title: str, text: str, comment: str, parent=None, text_editable=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 360)
        form = QFormLayout(self)
        self.text = QPlainTextEdit(text)
        self.text.setReadOnly(not text_editable)
        self.text.setMaximumHeight(140)
        self.comment = QPlainTextEdit(comment)
        self.comment.setPlaceholderText("Your comment / thought about this passage…")
        form.addRow("Passage" if text_editable else "Highlighted text", self.text)
        form.addRow("Comment", self.comment)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        (self.comment if not text_editable else self.text).setFocus()


class PdfViewer(QWidget):
    page_changed = Signal(int)
    notes_changed = Signal(int, str)     # paper id, notes text (for syncing the Details pane)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self.view = PdfView(self)
        self.view.page_changed.connect(self._on_page)
        self.view.highlight_requested.connect(self._store_highlight)
        self.view.note_requested.connect(self._new_note)
        self.view.annot_clicked.connect(self._select_in_list)
        self.view.selection_changed.connect(self._on_selection)
        self.view.zoom_changed.connect(self._on_zoom)
        self._find_idx = -1

        tb = self._build_toolbar()

        # --- side panel: highlights list + notes editor
        self.hl_list = QListWidget()
        self.hl_list.setWordWrap(True)
        self.hl_list.setSpacing(2)
        self.hl_list.itemClicked.connect(self._jump_hl)
        self.hl_list.itemDoubleClicked.connect(lambda it: self._edit_annot(it.data(Qt.UserRole)))
        self.hl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.hl_list.customContextMenuRequested.connect(self._hl_menu)

        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes while reading (Markdown). Saved automatically; same text as the Notes tab.")
        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(700)
        self._notes_timer.timeout.connect(self._save_notes)
        self.notes.textChanged.connect(lambda: self._notes_timer.start() if self.paper and not self._loading else None)
        self._loading = False

        hl_box = QWidget()
        hl_lay = QVBoxLayout(hl_box)
        hl_lay.setContentsMargins(4, 4, 0, 0)
        hl_head = QHBoxLayout()
        hl_head.addWidget(QLabel("<b>Highlights & notes</b>"))
        hl_head.addStretch()
        copy_all = QToolButton()
        copy_all.setText("Copy all")
        copy_all.setToolTip("Copy all highlights as Markdown")
        copy_all.clicked.connect(self._copy_all)
        hl_head.addWidget(copy_all)
        hl_lay.addLayout(hl_head)
        hl_lay.addWidget(self.hl_list)

        notes_box = QWidget()
        n_lay = QVBoxLayout(notes_box)
        n_lay.setContentsMargins(4, 4, 0, 0)
        n_head = QHBoxLayout()
        n_head.addWidget(QLabel("<b>Reading notes</b>"))
        n_head.addStretch()
        ins = QToolButton()
        ins.setText("Insert selection")
        ins.setToolTip("Insert the currently selected PDF text as a quote (Ctrl+Shift+Q)")
        ins.setShortcut(QKeySequence("Ctrl+Shift+Q"))
        ins.clicked.connect(self._insert_selection)
        n_head.addWidget(ins)
        n_lay.addLayout(n_head)
        n_lay.addWidget(self.notes)

        side = QSplitter(Qt.Vertical)
        side.addWidget(hl_box)
        side.addWidget(notes_box)
        side.setSizes([300, 400])

        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.view)
        self.split.addWidget(side)
        self.split.setSizes([700, 320])
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(tb)
        lay.addWidget(self.split)

    # ------------------------------------------------------------ toolbar
    def _build_toolbar(self) -> QToolBar:
        tb = QToolBar()
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)

        grp = QActionGroup(self)
        grp.setExclusive(True)
        self.a_select = QAction("Select", self, checkable=True, checked=True, toolTip="Select text (drag), Ctrl+C to copy, double-click = word")
        self.a_hl = QAction("Highlighter", self, checkable=True, toolTip="Drag over text to highlight it (H)")
        self.a_note = QAction("Sticky note", self, checkable=True, toolTip="Click on the page to add a note (N)")
        self.a_select.setShortcut(QKeySequence("V"))
        self.a_hl.setShortcut(QKeySequence("H"))
        self.a_note.setShortcut(QKeySequence("N"))
        for a, t in ((self.a_select, PdfView.TOOL_SELECT), (self.a_hl, PdfView.TOOL_HIGHLIGHT), (self.a_note, PdfView.TOOL_NOTE)):
            grp.addAction(a)
            a.triggered.connect(lambda _=False, tool=t: self.view.set_tool(tool))
            tb.addAction(a)
        self.color = QComboBox()
        for name, hexv in HL_COLORS:
            self.color.addItem(name, hexv)
            self.color.setItemData(self.color.count() - 1, QColor(hexv), Qt.DecorationRole)
        self.color.currentIndexChanged.connect(lambda i: setattr(self.view, "highlight_color", self.color.itemData(i)))
        tb.addWidget(self.color)
        self.a_hl_sel = QAction("Highlight selection", self, triggered=self._highlight_selection)
        self.a_hl_sel.setShortcut(QKeySequence("Ctrl+H"))
        self.a_hl_sel.setEnabled(False)
        tb.addAction(self.a_hl_sel)
        tb.addSeparator()

        tb.addAction(QAction("◀", self, triggered=lambda: self.go_to(self.view.current_page() - 1), shortcut=QKeySequence("PgUp")))
        self.page_box = QSpinBox()
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda v: self.go_to(v - 1))
        tb.addWidget(self.page_box)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addAction(QAction("▶", self, triggered=lambda: self.go_to(self.view.current_page() + 1), shortcut=QKeySequence("PgDown")))
        tb.addSeparator()
        self.zoom = QComboBox()
        self.zoom.addItems(["Fit width", "75%", "100%", "125%", "150%", "200%"])
        self.zoom.setEditable(False)
        self.zoom.currentTextChanged.connect(self._zoom)
        tb.addWidget(self.zoom)
        tb.addAction(QAction("−", self, triggered=lambda: self.view.set_zoom(self.view.zoom / 1.15), shortcut=QKeySequence.ZoomOut))
        tb.addAction(QAction("+", self, triggered=lambda: self.view.set_zoom(self.view.zoom * 1.15), shortcut=QKeySequence.ZoomIn))
        tb.addSeparator()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find in PDF…  (Enter = next)")
        self.find.setMaximumWidth(200)
        self.find.setClearButtonEnabled(True)
        self.find.returnPressed.connect(self._find_next)
        self.find.textChanged.connect(lambda _t: setattr(self, "_find_idx", -1))
        tb.addWidget(self.find)
        self.find_label = QLabel("")
        tb.addWidget(self.find_label)
        return tb

    # ------------------------------------------------------------- loading
    def load(self, paper: Paper | None) -> None:
        if self.paper and (paper is None or self.paper.id != paper.id):
            self._save_position()
            self._notes_timer.stop()
            self._save_notes()
        self.paper = paper
        self.hl_list.clear()
        self._loading = True
        if not paper or not paper.abs_path.exists():
            self.view.load(None)
            self.notes.setPlainText("")
            self.page_total.setText(" / 0 ")
            self._loading = False
            return
        self.view.load(str(paper.abs_path))
        n = self.view.page_count()
        self.page_box.setMaximum(max(1, n))
        self.page_total.setText(f" / {n} ")
        self.notes.setPlainText(paper.notes)
        self._loading = False
        if paper.last_page and paper.last_page < n:
            QTimer.singleShot(0, lambda: self.go_to(paper.last_page))
        self.reload_highlights()

    def _save_position(self) -> None:
        if self.paper:
            self.db.update_paper(self.paper.id, last_page=self.view.current_page())

    def _save_notes(self) -> None:
        if self.paper:
            text = self.notes.toPlainText()
            if text != self.db.get_paper(self.paper.id).notes:
                self.db.update_paper(self.paper.id, notes=text)
                self.notes_changed.emit(self.paper.id, text)

    def set_notes_external(self, text: str) -> None:
        """Called when the Details pane changed the notes."""
        if self.notes.toPlainText() != text:
            self._loading = True
            cur = self.notes.textCursor()
            self.notes.setPlainText(text)
            self.notes.setTextCursor(cur)
            self._loading = False

    def flush(self) -> None:
        self._notes_timer.stop()
        self._save_notes()
        self._save_position()

    # ------------------------------------------------------------ navigate
    def go_to(self, page: int) -> None:
        self.view.go_to(page)

    def _on_page(self, page: int) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(page + 1)
        self.page_box.blockSignals(False)
        self.page_changed.emit(page)

    def _zoom(self, text: str) -> None:
        self.view.set_zoom(None if text == "Fit width" else int(text.rstrip("%")) / 100)

    def _on_zoom(self, z: float) -> None:
        if not self.view.fit_width:
            self.zoom.blockSignals(True)
            self.zoom.setCurrentText(f"{int(round(z * 100))}%") if f"{int(round(z * 100))}%" in [self.zoom.itemText(i) for i in range(self.zoom.count())] else None
            self.zoom.blockSignals(False)

    def _find_next(self) -> None:
        q = self.find.text().strip()
        if not q:
            self.view.set_search("")
            self.find_label.setText("")
            return
        if self.view.search.searchString() != q or self._find_idx < 0 and not self.view.search_results:
            n = self.view.set_search(q)
            self._find_idx = -1
        n = len(self.view.search_results)
        if n == 0:
            self.find_label.setText("no matches")
            return
        self._find_idx = (self._find_idx + 1) % n
        self.find_label.setText(f"{self._find_idx + 1}/{n}")
        self.view.go_to_result(self._find_idx)

    def _on_selection(self, text: str) -> None:
        self.a_hl_sel.setEnabled(bool(text.strip()))

    # ---------------------------------------------------------- annotations
    def _highlight_selection(self) -> None:
        if self.view.selected_text().strip():
            self._store_highlight(self.view._sel_page, self.view.selected_text(), self.view._selection_rects())
            self.view._clear_selection()
            self.view.viewport().update()

    def _store_highlight(self, page: int, text: str, rects: list) -> None:
        if not self.paper:
            return
        self.db.add_highlight(self.paper.id, page, text.strip(), color=self.view.highlight_color, kind="highlight", rects=rects)
        self.reload_highlights()

    def _new_note(self, page: int, x: float, y: float) -> None:
        if not self.paper:
            return
        dlg = _AnnotDialog(f"Sticky note on page {page + 1}", "", "", self)
        dlg.text.setPlaceholderText("Your note…")
        if dlg.exec() != QDialog.Accepted or not dlg.text.toPlainText().strip():
            return
        self.db.add_highlight(self.paper.id, page, dlg.text.toPlainText().strip(), comment=dlg.comment.toPlainText().strip(),
                              color="#a5d8ff", kind="note", rects=[[round(x, 2), round(y, 2), 0, 0]])
        self.reload_highlights()
        self.a_select.trigger()

    def reload_highlights(self) -> None:
        self.hl_list.clear()
        if not self.paper:
            self.view.set_annots([])
            return
        rows = self.db.highlights_of(self.paper.id)
        self.view.set_annots([Annot(h["id"], h["page"], h["kind"], h["color"], h["text"], h["comment"], h["rects"]) for h in rows])
        for h in rows:
            icon = "✎ " if h["kind"] == "note" else ""
            body = h["text"][:160] + ("…" if len(h["text"]) > 160 else "")
            if h["comment"]:
                body += f"\n— {h['comment'][:120]}"
            it = QListWidgetItem(f"p.{h['page'] + 1}  {icon}{body}")
            it.setData(Qt.UserRole, h)
            it.setToolTip(h["text"] + ("\n\n" + h["comment"] if h["comment"] else ""))
            c = QColor(h["color"])
            c.setAlpha(90)
            it.setBackground(c)
            self.hl_list.addItem(it)

    def _jump_hl(self, it: QListWidgetItem) -> None:
        h = it.data(Qt.UserRole)
        y = h["rects"][0][1] if h["rects"] else 0
        self.view.selected_annot = h["id"]
        self.view.go_to(h["page"], max(0.0, y - 80))
        self.view.viewport().update()

    def _select_in_list(self, annot_id: int) -> None:
        for i in range(self.hl_list.count()):
            it = self.hl_list.item(i)
            if it.data(Qt.UserRole)["id"] == annot_id:
                self.hl_list.setCurrentItem(it)
                self.hl_list.scrollToItem(it)
                return

    def _hl_menu(self, pos) -> None:
        it = self.hl_list.itemAt(pos)
        if not it:
            return
        h = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(QAction("Edit / comment…", self, triggered=lambda: self._edit_annot(h)))
        cm = m.addMenu("Color")
        for name, hexv in HL_COLORS:
            cm.addAction(QAction(name, self, triggered=lambda _, c=hexv: (self.db.update_highlight(h["id"], color=c), self.reload_highlights())))
        m.addAction(QAction("Copy text", self, triggered=lambda: __import__("PySide6.QtGui", fromlist=["QGuiApplication"]).QGuiApplication.clipboard().setText(h["text"])))
        m.addAction(QAction("Insert into notes as quote", self, triggered=lambda: self._insert_quote(h)))
        m.addSeparator()
        m.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_highlight(h["id"]), self.reload_highlights())))
        m.exec(self.hl_list.viewport().mapToGlobal(pos))

    def _edit_annot(self, h: dict) -> None:
        is_note = h["kind"] == "note"
        dlg = _AnnotDialog("Edit note" if is_note else "Highlight", h["text"], h["comment"], self, text_editable=is_note)
        if dlg.exec() == QDialog.Accepted:
            self.db.update_highlight(h["id"], text=dlg.text.toPlainText().strip() or h["text"], comment=dlg.comment.toPlainText().strip())
            self.reload_highlights()

    # ---------------------------------------------------------------- notes
    def _insert_selection(self) -> None:
        t = self.view.selected_text().strip()
        if t:
            self._append_notes(f"> {t} (p.{self.view._sel_page + 1})\n\n")

    def _insert_quote(self, h: dict) -> None:
        self._append_notes(f"> {h['text'].strip()} (p.{h['page'] + 1})\n\n")

    def _append_notes(self, text: str) -> None:
        cur = self.notes.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        if self.notes.toPlainText() and not self.notes.toPlainText().endswith("\n"):
            cur.insertText("\n")
        cur.insertText(text)
        self.notes.setTextCursor(cur)
        self.notes.setFocus()

    def _copy_all(self) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.all_highlights_markdown())

    def all_highlights_markdown(self) -> str:
        if not self.paper:
            return ""
        lines = []
        for h in self.db.highlights_of(self.paper.id):
            tag = "Note" if h["kind"] == "note" else "Highlight"
            lines.append(f"- **p.{h['page'] + 1}** ({tag}): {h['text'].strip()}" + (f"  \n  _{h['comment'].strip()}_" if h["comment"] else ""))
        return "\n".join(lines)
