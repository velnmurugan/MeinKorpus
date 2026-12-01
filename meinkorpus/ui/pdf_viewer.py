"""Reader: toolbar + annotatable PDF view | side panel (highlights & notes, live notes editor)."""
from __future__ import annotations

import re

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import (
    QTreeWidget, QTreeWidgetItem, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QSpinBox, QSplitter, QTabWidget, QToolBar, QToolButton, QVBoxLayout,
    QWidget,
)

from meinkorpus.core.i18n import tr
from meinkorpus.core.db import FACETS, Database, Paper
from meinkorpus.ui.pdf_view import Annot, PdfView
from meinkorpus.ui.rich_notes import RichNotes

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


_STD_HEADINGS = re.compile(r"^(abstract|introduction|related work|background|literature review|methods?|methodology|materials and methods|"
                           r"experiments?|experimental setup|results?|results and discussion|evaluation|discussion|limitations?|"
                           r"conclusions?|conclusion and future work|future work|acknowledge?ments?|references|bibliography|"
                           r"appendix( [a-z])?|zusammenfassung|einleitung|methode|ergebnisse|diskussion|fazit|literatur)$", re.I)
_NUM_HEADING = re.compile(r"^(\d{1,2})((?:\.\d{1,2}){0,2})\.?\s+([A-ZÄÖÜ][^\n]{2,80})$")


def detect_headings(pages: list[str]) -> list[tuple[int, str, int]]:
    """(level, title, page) for section headings recognised in the page text (numbered or standard names)."""
    out: list[tuple[int, str, int]] = []
    top = 0
    seen: set[str] = set()
    for pg, text in enumerate(pages):
        for raw in (text or "").splitlines():
            l = " ".join(raw.split())
            if not (3 <= len(l) <= 90):
                continue
            m = _NUM_HEADING.match(l)
            if m:
                n, sub, title = int(m.group(1)), m.group(2), m.group(3)
                if title.endswith((".", ",", ";")) or len(title.split()) > 12 or re.search(r"\d{4}|\bet al\b|[=<>]", title):
                    continue
                if not sub:
                    if n != top + 1:
                        continue
                    top = n
                    out.append((1, f"{n} {title}", pg))
                elif n == top:
                    out.append((2, f"{n}{sub} {title}", pg))
                continue
            if _STD_HEADINGS.match(l) and l.lower() not in seen:
                seen.add(l.lower())
                out.append((1, l.title() if l.isupper() else l, pg))
    return out if len(out) >= 2 else []


class PdfViewer(QWidget):
    page_changed = Signal(int)
    notes_changed = Signal(int, str)     # paper id, notes text (for syncing the Details pane)
    highlights_changed = Signal()        # a highlight / note / text box was added, edited or removed

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self.view = PdfView(self)
        self.view.page_changed.connect(self._on_page)
        self.view.highlight_requested.connect(self._store_highlight)
        self.view.note_requested.connect(self._new_note)
        self.view.text_requested.connect(self._new_text_box)
        self.view.context_requested.connect(self._ai_menu)
        self.view.annot_clicked.connect(self._select_in_list)
        self.view.selection_changed.connect(self._on_selection)
        self.view.zoom_changed.connect(self._on_zoom)
        self._find_idx = -1
        self._session_id = None
        self._session_hl = 0

        tb = self._build_toolbar()

        # --- outline (PDF bookmarks)
        self.outline = QTreeWidget()
        self.outline.setHeaderHidden(True)
        self.outline.itemClicked.connect(lambda it, _c: self.go_to(it.data(0, Qt.UserRole)) if it.data(0, Qt.UserRole) is not None else None)
        self.outline.hide()
        self.a_outline = QAction("Outline", self, checkable=True, toolTip="Show the PDF's section outline (O)")
        self.a_outline.setShortcut(QKeySequence("O"))
        self.a_outline.toggled.connect(self._toggle_outline)
        self.tb2.addSeparator()
        self.tb2.addAction(self.a_outline)

        # --- side panel: highlights list + notes editor
        self.hl_list = QListWidget()
        self.hl_list.setWordWrap(True)
        self.hl_list.setSpacing(2)
        self.hl_list.itemClicked.connect(self._jump_hl)
        self.hl_list.itemDoubleClicked.connect(lambda it: self._edit_annot(it.data(Qt.UserRole)))
        self.hl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.hl_list.customContextMenuRequested.connect(self._hl_menu)

        self.rich = RichNotes(db)
        self.rich.edit.setPlaceholderText("Notes while reading. Ctrl+T starts a dated entry; paste screenshots with Ctrl+V; type @ to cite; '- ', '1. ', '[] ', '# ' + space format as in Notion.")
        self.rich.changed.connect(self._save_notes_md)
        self.rich.edit.cite_clicked.connect(self._cite_clicked)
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
        self.hl_summary = QLabel("")
        self.hl_summary.setObjectName("muted")
        self.hl_summary.setWordWrap(True)
        hl_lay.addWidget(self.hl_summary)
        hl_lay.addWidget(self.hl_list)

        notes_box = QWidget()
        n_lay = QVBoxLayout(notes_box)
        n_lay.setContentsMargins(4, 4, 0, 0)
        n_head = QHBoxLayout()
        self.notes_title = QLabel("<b>Notes</b>")
        n_head.addWidget(self.notes_title)
        n_head.addStretch()
        ins = QToolButton()
        ins.setText("⤵ Insert selection as quote")
        ins.setToolTip("Insert the currently selected PDF text as a quote with page (Ctrl+Shift+I)")
        ins.setShortcut(QKeySequence("Ctrl+Shift+I"))
        ins.clicked.connect(self._insert_selection)
        n_head.addWidget(ins)
        n_lay.addLayout(n_head)
        n_lay.addWidget(self.rich, 1)

        # Notes and Highlights are shown by the main window in the right-hand pane
        self.notes_box = notes_box
        self.hl_box = hl_box
        self.focus_notes = lambda: None      # set by the main window

        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.outline)
        self.split.addWidget(self.view)
        self.split.setSizes([180, 900])
        self.split.setStretchFactor(1, 3)
        self.split.setOpaqueResize(False)
        self.split.setHandleWidth(7)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(tb)
        lay.addWidget(self.tb2)
        lay.addWidget(self.split)

    # ------------------------------------------------------------ toolbar
    def _build_toolbar(self) -> QToolBar:
        tb = QToolBar()
        tb.setMovable(False)
        self.tb1 = tb
        grp = QActionGroup(self)
        grp.setExclusive(True)
        self.a_select = QAction("Select", self, checkable=True, checked=True, toolTip="Select text (drag), Ctrl+C to copy, double-click = word")
        self.a_note = QAction("Sticky note", self, checkable=True, toolTip="Click on the page to add a note (N)")
        self.a_select.setShortcut(QKeySequence("V"))
        self.a_note.setShortcut(QKeySequence("N"))
        grp.addAction(self.a_select)
        self.a_select.triggered.connect(lambda _=False: self.view.set_tool(PdfView.TOOL_SELECT))
        tb.addAction(self.a_select)
        # semantic facet highlighters, keys 1-5
        self.facet = ""
        self.facet_actions: dict[str, QAction] = {}
        for i, (key, (label, color, _f)) in enumerate(FACETS.items(), 1):
            a = QAction(tr(f"{i} {label.split(' /')[0]}"), self, checkable=True)
            a.setToolTip(tr("Highlighter: {}  (key {}). Drag over text.").format(tr(label), i))
            a.setShortcut(QKeySequence(str(i)))
            from PySide6.QtGui import QPixmap, QIcon
            pm = QPixmap(14, 14)
            pm.fill(QColor(color))
            a.setIcon(QIcon(pm))
            a.triggered.connect(lambda _=False, k=key, c=color: self._set_facet(k, c))
            grp.addAction(a)
            tb.addAction(a)
            self.facet_actions[key] = a
        self.a_hl = QAction("Plain", self, checkable=True, toolTip="Highlighter without facet (H), colour below")
        self.a_hl.setShortcut(QKeySequence("H"))
        self.a_hl.triggered.connect(lambda _=False: self._set_facet("", self.color.currentData()))
        grp.addAction(self.a_hl)
        tb.addAction(self.a_hl)
        self.color = QComboBox()
        for name, hexv in HL_COLORS:
            self.color.addItem(name, hexv)
            self.color.setItemData(self.color.count() - 1, QColor(hexv), Qt.DecorationRole)
        self.color.setMaximumWidth(90)
        self.color.currentIndexChanged.connect(lambda i: setattr(self.view, "highlight_color", self.color.itemData(i)) if not self.facet else None)
        tb.addWidget(self.color)
        grp.addAction(self.a_note)
        self.a_note.triggered.connect(lambda _=False: self.view.set_tool(PdfView.TOOL_NOTE))
        tb.addAction(self.a_note)
        self.a_text = QAction("Text box", self, checkable=True, toolTip="Click on the page and type: the text is written onto the page (T). "
                                                                        "It is saved into the PDF with Paper → Export PDF with annotations.")
        self.a_text.setShortcut(QKeySequence("T"))
        grp.addAction(self.a_text)
        self.a_text.triggered.connect(lambda _=False: self.view.set_tool(PdfView.TOOL_TEXT))
        tb.addAction(self.a_text)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tb2 = QToolBar()
        self.tb2.setMovable(False)
        tb = self.tb2
        self.a_hl_sel = QAction("Highlight selection", self, triggered=self._highlight_selection)
        self.a_hl_sel.setShortcut(QKeySequence("Ctrl+H"))
        self.a_hl_sel.setEnabled(False)
        tb.addAction(self.a_hl_sel)
        self.a_ai_sel = QAction("✨ Explain", self, triggered=lambda: self._ai_menu(None))
        self.a_ai_sel.setToolTip("Explain, simplify or translate the selected passage with the local model (or right-click the selection)")
        self.a_ai_sel.setEnabled(False)
        tb.addAction(self.a_ai_sel)
        tb.addSeparator()

        tb.addAction(QAction("◀ Prev", self, triggered=lambda: self.go_to(self.view.current_page() - 1), shortcut=QKeySequence("PgUp")))
        self.page_box = QSpinBox()
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda v: self.go_to(v - 1))
        tb.addWidget(self.page_box)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addAction(QAction("Next ▶", self, triggered=lambda: self.go_to(self.view.current_page() + 1), shortcut=QKeySequence("PgDown")))
        tb.addSeparator()
        self.zoom = QComboBox()
        self.zoom.addItems([tr("Fit width"), "75%", "100%", "125%", "150%", "200%"])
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
        return self.tb1

    def _set_facet(self, key: str, color: str) -> None:
        self.facet = key
        self.view.highlight_color = color
        self.view.set_tool(PdfView.TOOL_HIGHLIGHT)

    # ------------------------------------------------------------- loading
    def load(self, paper: Paper | None) -> None:
        if self.paper and paper and self.paper.id == paper.id and self.view.page_count():
            # same paper re-selected (e.g. after a metadata save): keep document, scroll and session
            self.paper = paper
            self.set_notes_external(paper.notes)
            self.reload_highlights()
            return
        self.rich.flush()
        if self.paper and (paper is None or self.paper.id != paper.id):
            self._save_position()
            self._save_notes()
            self._end_session()
        self.paper = paper
        self._session_id = None
        self._session_hl = 0
        self.hl_list.clear()
        self._loading = True
        if paper:
            self.rich.set_markdown(paper.notes, f"last change {paper.updated_at[:16].replace('T', ' ')}")
            self.notes_title.setText(f"<b>Notes</b> — {paper.first_author_last} ({paper.year or 'n.d.'}) {paper.title[:50]}")
            self.rich.export_title = f"Notes — {paper.first_author_last} ({paper.year or 'n.d.'}) {paper.title}"
        else:
            self.rich.set_markdown("")
            self.notes_title.setText("<b>Notes</b>")
        self.rich.setEnabled(paper is not None)
        if not paper or not paper.file_path or not paper.abs_path.exists():
            self.view.load(None)
            self.outline.clear()
            self.page_total.setText(" / 0 ")
            self._loading = False
            return
        self.view.load(str(paper.abs_path))
        self._load_outline(paper)
        n = self.view.page_count()
        self.page_box.setMaximum(max(1, n))
        self.page_total.setText(f" / {n} ")
        self._loading = False
        if paper.last_page and paper.last_page < n:
            QTimer.singleShot(0, lambda: self.go_to(paper.last_page))
        self.reload_highlights()

    def _load_outline(self, paper: Paper) -> None:
        self.outline.clear()
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(paper.abs_path))
            outlines = reader.outline
        except Exception:
            outlines = []

        def add(parent, items):
            for it in items:
                if isinstance(it, list):
                    add(parent.child(parent.childCount() - 1) if parent.childCount() else parent, it)
                    continue
                try:
                    page = reader.get_destination_page_number(it)
                except Exception:
                    page = None
                node = QTreeWidgetItem(parent, [str(it.title)])
                node.setData(0, Qt.UserRole, page)
                node.setToolTip(0, f"p.{page + 1}" if page is not None else "")
        add(self.outline.invisibleRootItem(), outlines)
        if self.outline.topLevelItemCount() == 0:
            # no bookmarks in the file: build the outline from the section headings found in the text
            parent = None
            for level, title, page in detect_headings(self.db.text_of(paper.id) if self.db.has_text(paper.id) else []):
                node = QTreeWidgetItem(parent if (level > 1 and parent is not None) else self.outline, [title])
                node.setData(0, Qt.UserRole, page)
                node.setToolTip(0, f"p.{page + 1}")
                if level == 1:
                    parent = node
        if self.outline.topLevelItemCount() == 0:
            QTreeWidgetItem(self.outline, ["(no sections found in this PDF)"])
        self.outline.expandToDepth(1)

    def _save_position(self) -> None:
        if self.paper:
            self.db.update_paper(self.paper.id, last_page=self.view.current_page())

    def start_session(self) -> None:
        """Called when the reader becomes visible."""
        if self.paper and self.paper.file_path and self._session_id is None:
            self._session_id = self.db.start_session(self.paper.id, self.view.current_page())
            self._session_hl = 0

    def _end_session(self) -> None:
        if self._session_id is not None:
            self.db.end_session(self._session_id, self.view.current_page(), self._session_hl)
            self._session_id = None

    def _save_notes_md(self, md: str) -> None:
        if self.paper and md != self.db.get_paper(self.paper.id).notes:
            self.db.update_paper(self.paper.id, notes=md)
            self.notes_changed.emit(self.paper.id, md)

    def _save_notes(self) -> None:
        self.rich.flush()

    def _cite_clicked(self, key: str, page: int) -> None:
        if self.paper and page and key == self.paper.bibkey:
            self.go_to(page - 1)

    def set_notes_external(self, text: str) -> None:
        """Called when the Details pane changed the notes."""
        self.rich.set_external(text)

    def _toggle_outline(self, on: bool) -> None:
        self.outline.setVisible(on)
        if on:
            total = max(400, self.split.width())
            w = min(260, total // 3)
            self.split.setSizes([w, total - w])

    def set_compact(self, on: bool) -> None:
        """Preview (compact): no annotation tools, no outline. Read mode: everything."""
        self.tb1.setVisible(not on)
        self.a_hl_sel.setVisible(not on)
        self.a_ai_sel.setVisible(not on)
        self.a_outline.setVisible(not on)
        if on:
            self.a_select.trigger()
            self.a_outline.setChecked(False)
        self.find.setMaximumWidth(120 if on else 200)

    def enter_read_mode(self, on: bool) -> None:      # kept for compatibility
        pass

    def flush(self) -> None:
        self.rich.flush()
        self._save_position()

    def hide_reader(self) -> None:
        """Called when the reader tab is left."""
        self.flush()
        self._end_session()

    # ------------------------------------------------------------ navigate
    def go_to(self, page: int) -> None:
        self.view.go_to(page)

    def _on_page(self, page: int) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(page + 1)
        self.page_box.blockSignals(False)
        self.page_changed.emit(page)

    def _zoom(self, text: str) -> None:
        self.view.set_zoom(None if not text.rstrip("%").strip().isdigit() else int(text.rstrip("%")) / 100)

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
        self.a_ai_sel.setEnabled(bool(text.strip()))

    # ---------------------------------------------------------- ✨ on a selection
    def _ai_menu(self, global_pos) -> None:
        text = self.view.selected_text().strip()
        m = QMenu(self)
        if text:
            m.addAction(QAction("Copy text", self, triggered=self.view.copy_selection))
            m.addAction(QAction("Highlight selection", self, triggered=self._highlight_selection))
            m.addSeparator()
            from meinkorpus.core import i18n
            modes = [("explain", "✨ Explain this passage"), ("simplify", "✨ Say it in plain language"),
                     ("de", "✨ Translate to German"), ("en", "✨ Translate to English")]
            if i18n.language() == "de":
                modes = [modes[0], modes[1], modes[2]]
            for mode, label in modes:
                m.addAction(QAction(label, self, triggered=lambda _=False, mo=mode: self._ai_explain(mo)))
        else:
            a = QAction("Select text first (drag with the Select tool), then right-click for ✨ Explain / Translate", self)
            a.setEnabled(False)
            m.addAction(a)
        from PySide6.QtGui import QCursor
        m.exec(global_pos if global_pos is not None else QCursor.pos())

    def _ai_explain(self, mode: str) -> None:
        text = self.view.selected_text().strip()
        if not text or not self.paper:
            return
        from meinkorpus.ui.assist_ui import ExplainPopup
        page, rects = self.view._sel_page, self.view._selection_rects()
        pop = ExplainPopup(self.db, text, mode, self.paper.title, self)
        pop.save_comment.connect(lambda c, pg=page, t=text, r=rects: self._store_commented(pg, t, r, c))
        pop.to_notes.connect(lambda t, pg=page: (self.focus_notes(), self.rich.edit.insert_quote_block("✨ " + " ".join(t.split()), self._cite_tag(pg))))
        self._explain_pop = pop
        from meinkorpus.core import i18n
        i18n.translate_widget(pop)
        pop.show()

    def _store_commented(self, page: int, text: str, rects: list, comment: str) -> None:
        if not self.paper:
            return
        self.db.add_highlight(self.paper.id, page, text.strip(), color=self.view.highlight_color, kind="highlight", rects=rects,
                              facet=self.facet, comment=comment)
        self._session_hl += 1
        self.view._clear_selection()
        self.reload_highlights()

    # ---------------------------------------------------------- annotations
    def _highlight_selection(self) -> None:
        if self.view.selected_text().strip():
            self._store_highlight(self.view._sel_page, self.view.selected_text(), self.view._selection_rects())
            self.view._clear_selection()
            self.view.viewport().update()

    def _store_highlight(self, page: int, text: str, rects: list) -> None:
        if not self.paper:
            return
        self.db.add_highlight(self.paper.id, page, text.strip(), color=self.view.highlight_color, kind="highlight", rects=rects, facet=self.facet)
        self._session_hl += 1
        self.reload_highlights()

    @staticmethod
    def _text_box_height(text: str) -> float:
        """Approximate height in PDF points (for clicking / exporting); the page painter wraps the text exactly."""
        from PySide6.QtGui import QFont, QFontMetricsF
        from PySide6.QtCore import QRectF
        f = QFont()
        f.setPixelSize(100)
        fm = QFontMetricsF(f)
        w = PdfView.TEXT_BOX_W * 100 / PdfView.TEXT_BOX_PT
        r = fm.boundingRect(QRectF(0, 0, w - 60, 1e6), int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), text)
        return round(r.height() * PdfView.TEXT_BOX_PT / 100 + 6, 1)

    def _new_text_box(self, page: int, x: float, y: float) -> None:
        if not self.paper:
            return
        text, ok = QInputDialog.getMultiLineText(self, f"Text box on page {page + 1}", "Text to write on the page:")
        text = text.strip()
        if not ok or not text:
            return
        self.db.add_highlight(self.paper.id, page, text, color="#fff9c4", kind="text",
                              rects=[[round(x, 2), round(y, 2), PdfView.TEXT_BOX_W, self._text_box_height(text)]])
        self._session_hl += 1
        self.reload_highlights()
        self.a_select.trigger()

    def _new_note(self, page: int, x: float, y: float) -> None:
        if not self.paper:
            return
        sel = " ".join(self.view.selected_text().split()) if self.view._sel_page in (page, None) else ""
        dlg = _AnnotDialog(f"Sticky note on page {page + 1}", sel, "", self)
        dlg.text.setPlaceholderText("The passage this note refers to (optional — select text in the PDF before clicking to fill it in)")
        dlg.comment.setPlaceholderText("Your comment / thought about this passage…")
        if sel:
            dlg.comment.setFocus()
        if dlg.exec() != QDialog.Accepted:
            return
        passage, comment = dlg.text.toPlainText().strip(), dlg.comment.toPlainText().strip()
        if not passage and not comment:
            return
        self.db.add_highlight(self.paper.id, page, passage, comment=comment,
                              color="#a5d8ff", kind="note", rects=[[round(x, 2), round(y, 2), 0, 0]])
        self.reload_highlights()
        self.a_select.trigger()

    def reload_highlights(self) -> None:
        self.hl_list.clear()
        self.highlights_changed.emit()
        if not self.paper:
            self.view.set_annots([])
            return
        rows = self.db.highlights_of(self.paper.id)
        self.view.set_annots([Annot(h["id"], h["page"], h["kind"], h["color"], h["text"], h["comment"], h["rects"]) for h in rows])
        self.hl_summary.setText(self._nudge_text(rows))
        for h in rows:
            icon = "✎ " if h["kind"] == "note" else ("🅣 " if h["kind"] == "text" else "")
            if h.get("facet") in FACETS:
                icon += f"[{tr(FACETS[h['facet']][0].split(' /')[0])}] "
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

    @staticmethod
    def _nudge_text(rows: list[dict]) -> str:
        if not rows:
            return "No highlights yet. Keys 1–5 pick a facet: finding, method, concept, critique, relevant."
        hl = [h for h in rows if h["kind"] == "highlight"]
        no_comment = sum(1 for h in hl if not h["comment"])
        facets = {h["facet"] for h in hl if h.get("facet")}
        missing = [tr(FACETS[k][0].split(" /")[0]) for k in FACETS if k not in facets]
        parts = [tr("{} highlights").format(len(hl))]
        if no_comment >= 3:
            parts.append(tr("{} without a comment — highlights are raw material; add why it matters (double-click)").format(no_comment))
        if missing and len(hl) >= 3:
            parts.append(tr("no highlight yet for: {}").format(", ".join(missing[:3])))
        return " · ".join(parts)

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
        fm = m.addMenu("Facet")
        for k, (label, color, _f) in FACETS.items():
            fm.addAction(QAction(("✓ " if h.get("facet") == k else "") + tr(label), self,
                                 triggered=lambda _, kk=k, c=color: (self.db.update_highlight(h["id"], facet=kk, color=c), self.reload_highlights())))
        fm.addAction(QAction("(none)", self, triggered=lambda: (self.db.update_highlight(h["id"], facet=""), self.reload_highlights())))
        cm = m.addMenu("Color")
        for name, hexv in HL_COLORS:
            cm.addAction(QAction(name, self, triggered=lambda _, c=hexv: (self.db.update_highlight(h["id"], color=c), self.reload_highlights())))
        m.addAction(QAction("Make self-test question from this", self, triggered=lambda: self._question_from(h)))
        m.addAction(QAction("Copy text", self, triggered=lambda: __import__("PySide6.QtGui", fromlist=["QGuiApplication"]).QGuiApplication.clipboard().setText(h["text"])))
        m.addAction(QAction("Insert into notes as quote", self, triggered=lambda: self._insert_quote(h)))
        m.addSeparator()
        m.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_highlight(h["id"]), self.reload_highlights())))
        m.exec(self.hl_list.viewport().mapToGlobal(pos))

    def _edit_annot(self, h: dict) -> None:
        if h["kind"] == "text":
            text, ok = QInputDialog.getMultiLineText(self, "Text box", "Text on the page:", h["text"])
            if ok and text.strip():
                rc = (h["rects"] or [[0, 0, PdfView.TEXT_BOX_W, 0]])[0]
                import json as _json
                self.db.update_highlight(h["id"], text=text.strip(), rects=_json.dumps([[rc[0], rc[1], rc[2] or PdfView.TEXT_BOX_W, self._text_box_height(text.strip())]]))
                self.reload_highlights()
            return
        is_note = h["kind"] == "note"
        dlg = _AnnotDialog("Edit note" if is_note else "Highlight", h["text"], h["comment"], self, text_editable=is_note)
        if dlg.exec() == QDialog.Accepted:
            self.db.update_highlight(h["id"], text=dlg.text.toPlainText().strip() or h["text"], comment=dlg.comment.toPlainText().strip())
            self.reload_highlights()

    def _question_from(self, h: dict) -> None:
        q, ok = QInputDialog.getText(self, "Self-test question", "Question (answer = this highlight):",
                                     text=f"What does {self.paper.first_author.split(',')[0] if self.paper.first_author else 'the paper'} ({self.paper.year or 'n.d.'}) say about …?")
        if ok and q.strip():
            self.db.add_question(self.paper.id, q.strip(), h["text"].strip(), source_hl=h["id"])

    # ---------------------------------------------------------------- notes
    def _cite_tag(self, page: int) -> str:
        return f"[@{self.paper.bibkey}, p. {page + 1}]" if self.paper and self.paper.bibkey else f"(p. {page + 1})"

    def _insert_selection(self) -> None:
        t = self.view.selected_text().strip()
        if t:
            self.focus_notes()
            self.rich.edit.insert_quote_block(" ".join(t.split()), self._cite_tag(self.view._sel_page))

    def _insert_quote(self, h: dict) -> None:
        self.focus_notes()
        self.rich.edit.insert_quote_block(" ".join(h["text"].split()), self._cite_tag(h["page"]))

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
