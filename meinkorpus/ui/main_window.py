"""Main window: sidebar | filter bar + paper table | (Details / Read PDF / Graph)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QProgressDialog, QPushButton, QSpinBox, QSplitter, QInputDialog, QStackedWidget, QStatusBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from meinkorpus.core.i18n import tr as _i18n_tr
from meinkorpus import APP_NAME, __version__
from meinkorpus.core import cite, citations, exporters, importers, library, notes, paths, pdfannots, references
from meinkorpus.core.db import STATUS_LABELS, Database, Paper
from meinkorpus.ui.collection_pane import CollectionPane
from meinkorpus.ui.detail_pane import DetailPane
from meinkorpus.ui.graph_view import GraphView
from meinkorpus.ui.paper_table import PaperTable
from meinkorpus.ui.pdf_viewer import PdfViewer
from meinkorpus.ui.review_dialog import ReviewDialog
from meinkorpus.ui.ai_panel import AIPanel, AISettingsDialog
from meinkorpus.ui.review_pane import ReviewPane
from meinkorpus.ui.dupes_dialog import DupesDialog
from meinkorpus.ui.citations_pane import CitationsPane
from meinkorpus.ui.sidebar import Sidebar


def pdfmeta_ok(p) -> bool:
    from meinkorpus.core import pdfmeta
    return bool(p) and pdfmeta.looks_like_title(p.title, p.abs_path)


class MainWindow(QMainWindow):
    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.setWindowTitle(APP_NAME)
        self.resize(1480, 900)
        self.setAcceptDrops(True)

        # --- widgets
        self.sidebar = Sidebar(db)
        self.table = PaperTable(db)
        self.details = DetailPane(db)
        self.viewer = PdfViewer(db)
        self.graph = GraphView(db)
        self.collection = CollectionPane(db)
        self.ai = AIPanel(db)
        self.cites = CitationsPane(db)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search title, authors, abstract, notes…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        self.fulltext = QCheckBox("in PDF text")
        self.fulltext.setToolTip("Also search inside the full text of all PDFs")
        self.fulltext.toggled.connect(self._apply_filter)
        self.year_from = QSpinBox()
        self.year_to = QSpinBox()
        for sb in (self.year_from, self.year_to):
            sb.setRange(0, 2100)
            sb.setSpecialValueText(_i18n_tr("any"))
            sb.setKeyboardTracking(False)
            sb.valueChanged.connect(self._apply_filter)
        self.sort_hint = QLabel("")
        self.sort_hint.setObjectName("muted")

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.search, 1)
        self.b_sem = QToolButton()
        self.b_sem.setText("✨")
        self.b_sem.setToolTip("Search by meaning with the local model: describe what you are looking for (uses the text in the search field)")
        self.b_sem.clicked.connect(lambda: self._tool_search(self.search.text()))
        bar.addWidget(self.b_sem)
        bar.addWidget(self.fulltext)
        bar.addWidget(QLabel("Year"))
        bar.addWidget(self.year_from)
        bar.addWidget(QLabel("–"))
        bar.addWidget(self.year_to)
        self.count_label = QLabel("")
        self.count_label.setObjectName("muted")
        table_box = QWidget()
        cl = QVBoxLayout(table_box)
        cl.setContentsMargins(6, 6, 6, 0)
        cl.addLayout(bar)
        cl.addWidget(self.table)
        cl.addWidget(self.count_label)

        # read-mode page: the PDF with all annotation tools (shown instead of the table)
        reader_box = QWidget()
        rl = QVBoxLayout(reader_box)
        rl.setContentsMargins(6, 4, 6, 0)
        rl.setSpacing(2)
        rh = QHBoxLayout()
        back = QToolButton()
        back.setText("☰ Back to list")
        back.setToolTip("Leave read mode and show the paper list again (Esc)")
        back.clicked.connect(lambda: self.toggle_read_mode(False))
        rh.addWidget(back)
        self.reader_title = QLabel("")
        self.reader_title.setObjectName("muted")
        self.reader_title.setMinimumWidth(50)
        rh.addWidget(self.reader_title, 1)
        rl.addLayout(rh)
        self.reader_lay = rl
        self.reader_box = reader_box

        self.center = QStackedWidget()
        self.center.addWidget(table_box)
        self.center.addWidget(reader_box)
        self.table_box = table_box

        # preview page (first tab of the right pane while browsing): the same viewer, without annotation tools
        self.preview_box = QWidget()
        pl = QVBoxLayout(self.preview_box)
        pl.setContentsMargins(4, 4, 0, 0)
        pl.setSpacing(2)
        ph = QHBoxLayout()
        self.preview_hint = QLabel("")
        self.preview_hint.setObjectName("muted")
        self.preview_hint.setMinimumWidth(50)
        ph.addWidget(self.preview_hint, 1)
        b_read = QToolButton()
        b_read.setText("📖 Read mode")
        b_read.setToolTip("Open this paper for reading: PDF with highlighters on the left, notes and tools on the right (F11 or double-click)")
        b_read.clicked.connect(lambda: self.toggle_read_mode(True))
        ph.addWidget(b_read)
        pl.addLayout(ph)
        pl.addWidget(self.viewer, 1)
        self.preview_lay = pl
        self.viewer.set_compact(True)

        self.right = QTabWidget()
        self.right.addTab(self.preview_box, "Preview")
        self.right.addTab(self.details, "Details")
        self.right.addTab(self.viewer.notes_box, "Notes")
        self.right.addTab(self.viewer.hl_box, "Highlights")
        self.right.addTab(self.ai, "✨ AI")
        self.right.addTab(self.graph, "Graph")
        self.right.addTab(self.cites, "Citations")
        self.right.addTab(self.collection, "Collection")
        self.review = ReviewPane(self.db)
        self.review.open_paper.connect(self._open_paper_id)
        self.right.addTab(self.review, "Review")
        self.right.currentChanged.connect(self._on_right_tab)
        self.right.setMinimumWidth(320)
        self.right.setUsesScrollButtons(True)
        hide_r = QToolButton()
        hide_r.setText("✕")
        hide_r.setAutoRaise(True)
        hide_r.setToolTip("Hide this pane (the list gets the full width). A click on a paper shows it again.")
        hide_r.clicked.connect(lambda: self._show_right(False))
        self.right.setCornerWidget(hide_r)
        self.viewer.focus_notes = lambda: self.right.setCurrentWidget(self.viewer.notes_box)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.sidebar)
        split.addWidget(self.center)
        split.addWidget(self.right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 3)
        split.setStretchFactor(2, 2)
        split.setCollapsible(1, False)
        self.right.hide()                 # start with the list only; a click on a paper opens the preview
        self._ready = False
        QTimer.singleShot(0, lambda: setattr(self, "_ready", True))
        split.setOpaqueResize(False)      # drag shows a guide line and resizes on release: no lag from re-rendering the PDF while dragging
        split.setHandleWidth(7)
        self.split = split
        self._browse_sizes: list[int] | None = None
        self.setCentralWidget(split)
        self.setStatusBar(QStatusBar())

        self._build_toolbar_and_menus()

        # --- wiring
        self.sidebar.selection_changed.connect(self._on_sidebar)
        self.sidebar.data_changed.connect(self._refresh_all)
        self.sidebar.papers_dropped.connect(self._on_drop_to_sidebar)
        self.table.current_paper_changed.connect(self._on_paper)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.ai.set_selection([p.id for p in self.table.selected_papers()]))
        from meinkorpus.ui.cite_picker import register_global_hotkey
        self._hotkey_ok = register_global_hotkey(self._show_picker)
        self.ai.selection_provider = lambda: [p.id for p in self.table.selected_papers()] or ([self.table.current_paper().id] if self.table.current_paper() else [])
        self.table.open_requested.connect(self._open_reader)
        self.table.clicked.connect(lambda _i: self._show_right(True) if not self.right.isVisible() else None)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.tags_toggled.connect(lambda: self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None))
        self.details.paper_saved.connect(self._after_save)
        self.details.open_paper.connect(self._jump_to)
        self.details.detect_requested.connect(self._detect_citations)
        self.details.open_collection.connect(self._open_collection)
        self.collection.open_paper.connect(self._jump_to)
        self.collection.data_changed.connect(lambda: self.table.reload())
        self.ai.insert_summary.connect(lambda t: (self.right.setCurrentWidget(self.details), self.details.tabs.setCurrentIndex(1), self.details.summary.insert_at_cursor(t)))
        self.ai.insert_notes.connect(lambda t: (self.right.setCurrentWidget(self.viewer.notes_box), self.viewer.rich.edit.insert_markdown_at_end(t)))
        self.ai.insert_synthesis.connect(lambda t: (self.right.setCurrentWidget(self.collection), self.collection.tabs.setCurrentIndex(0), self.collection.notes.edit.insert_at_cursor(t)))
        self.ai.add_questions.connect(self._add_questions)
        self.ai.open_page.connect(self._open_page)
        self.cites.open_paper.connect(self._jump_to)
        self.cites.data_changed.connect(lambda: (self.table.reload(), self.sidebar.refresh()))
        self.cites.extract_requested.connect(self._extract_references)
        self.graph.work_activated.connect(lambda key: (references.promote(self.db, key), self._refresh_all(), self.graph.rebuild()))
        self.viewer.notes_changed.connect(self.details.set_notes_external)
        self.viewer.highlights_changed.connect(self.collection.refresh_highlights)
        self.details.paper_saved.connect(lambda pid: self.viewer.set_notes_external(self.db.get_paper(pid).notes) if self.viewer.paper and self.viewer.paper.id == pid else None)
        self.graph.paper_selected.connect(lambda pid: self.table.select_paper(pid))
        self.graph.paper_activated.connect(self._jump_to)

        self._refresh_all()
        QTimer.singleShot(300, self._backfill_text)
        st = self.db.reading_stats()
        self._status(f"Library: {paths.library_dir()}   ·   last 7 days: {st['sessions_7d']} reading sessions, {st['minutes_7d']} min, {st['papers_7d']} papers")

    # ------------------------------------------------------------ actions
    def _build_toolbar_and_menus(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)

        def act(text, slot, shortcut=None, tip=None):
            a = QAction(text, self, triggered=slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            return a

        self.a_import = act("＋ Import PDFs", self.import_files, "Ctrl+I", "Add PDF files (or drag & drop onto the window)")
        self.a_import_dir = act("Import folder", self.import_folder, "Ctrl+Shift+I")
        self.a_import_refs = act("Import references (BibTeX / RIS / CSV / Zotero)…", self.import_references, "Ctrl+Alt+I")
        self.a_match = act("Attach PDFs from folder to references…", self.match_pdfs, tip="Find PDFs for reference-only records by DOI/title")
        self.a_attach = act("Attach PDF…", self._attach_pdf)
        self.a_new_ref = act("New reference (no PDF)…", self._new_reference)
        self.a_new_list = act("New collection", lambda: self.sidebar.new_list(None), "Ctrl+L")
        self.a_new_smart = act("Save current filter as smart collection…", self._save_smart, tip="A smart collection is a saved search that updates itself (rules: text, status, tags, year, rating, depth…)")
        self.a_read = act("Open reader", lambda: self._open_reader(self.table.current_paper()), "Ctrl+R")
        self.a_external = act("Open in system viewer", self._open_external, "Ctrl+Shift+R")
        self.a_delete = act("Remove", self._delete_selected, "Delete")
        self.a_detect = act("Detect citations between papers", self._detect_citations)
        self.a_dupes = act("Find duplicates…", self._find_dupes)
        self.a_refs = act("Extract references (all papers)", self._extract_references, tip="Parse every PDF's reference list; builds the cited-works view and citation links")
        self.a_redetect = act("Fix details of selected papers (title, authors, year)…", self._redetect_meta, tip="Read title, authors and year again from the first page — with the local AI model if enabled — and review the changes")
        self.a_picker = act("Citation picker (cite in any program)", self._show_picker, "Ctrl+Shift+C", tip="Always-on-top window: search, Enter copies/pastes the citation. Global hotkey Ctrl+Alt+C on Windows.")
        self.a_bibliography = act("Build bibliography for a document…", self._bibliography, tip="Replace [@key] markers in a .docx/.md/.tex with formatted citations and append the reference list")
        self.a_t_source = act("✨ Find a source / check my draft…", self._tool_source, "Ctrl+Shift+F", "Paste a sentence or paragraph: the local model finds passages in your library that support each sentence")
        self.a_t_search = act("✨ Search by meaning…", lambda: self._tool_search(""), "Ctrl+Shift+M", "Find papers and passages by what they are about, not by exact words")
        self.a_t_tags = act("✨ Suggest tags (selected papers)…", self._tool_tags, tip="The local model proposes tags from the ones you already use; you confirm them")
        self.a_t_keypoints = act("✨ Fill key points with AI (selected papers)…", self._tool_keypoints, tip="The local model fills the empty Key-points fields of the selected papers, each with its page")
        self.a_t_gaps = act("✨ Gap finder (limitations and future work)…", self._tool_gaps, tip="Limitations and future-work statements of a set of papers, grouped into themes")
        self.a_t_claim = act("✨ Claim map: who supports / contradicts…", self._tool_claim, tip="For a claim you type: which papers support, contradict or qualify it, with the decisive sentence")
        self.a_t_glossary = act("Concept glossary…", self._tool_glossary, tip="All passages you highlighted as Concept, grouped by term")
        self.a_t_digest = act("Weekly digest…", self._tool_digest, tip="What you read, highlighted and noted in the last days — for supervisor meetings")
        self.a_t_compare = act("Compare two papers side by side…", self._tool_compare, tip="Two PDFs next to each other with their key points")
        self.a_batch = act("Edit selected papers…", self._batch_edit, "Ctrl+E", tip="Change status, tags, priority, rating, year, venue for all selected papers at once")
        self.a_lookup_on = act("Allow online metadata lookup (Crossref / OpenAlex)", self._toggle_lookup, tip="OFF by default. When on, 'Look up metadata online' sends only the DOI or title of the chosen paper to api.crossref.org / api.openalex.org.")
        self.a_lookup_on.setCheckable(True)
        self.a_lookup = act("Look up metadata online for selected…", self._lookup, tip="Fetch title, authors, year, venue, DOI, abstract from Crossref/OpenAlex and show what would change")
        self.a_ocr = act("OCR scanned PDFs (Tesseract)…", self._ocr, tip="Recognise text in PDFs that have no text layer, so search, references and AI work on them")
        self.a_split = act("Split proceedings PDF into papers…", self._split_proceedings, tip="One conference/journal PDF → one library entry per paper (detects boundaries via bookmarks or abstracts)")
        self.a_fix_titles = act("Fix details in whole library…", self._fix_titles, tip="Find papers whose title, authors or year look wrong and propose corrections for review")
        self.a_annot_in = act("Re-import annotations from PDF", self._import_annots, tip="Read highlights/notes made in Acrobat, Zotero etc. from this paper's PDF")
        self.a_annot_out = act("Export PDF with annotations…", self._export_annots, tip="Save a copy of the PDF with your highlights and notes as standard PDF annotations")
        self.a_exp_bibl = act("Formatted bibliography (HTML / text)…", self._export_bibliography)
        self.a_copy_bibl = act("Copy formatted bibliography", self._copy_bibliography, "Ctrl+Shift+C", "Formatted references of the selection in the chosen style → paste into Word")
        self.a_location = act("Library location (sync folder / USB)…", self._location, tip="Keep the library in a synced or external folder to use it on two PCs")
        self.a_folder = act("Open library folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.library_dir()))))
        self.a_find = act("Find", lambda: (self.search.setFocus(), self.search.selectAll()), "Ctrl+F")
        self.a_readmode = act("Read mode", self.toggle_read_mode, "F11", "Read the selected paper: PDF with highlighters on the left half, notes and tools on the right half (F11 or Esc goes back to the list)")
        self.a_readmode.setCheckable(True)
        self.a_split_left = act("Move split left", lambda: self._nudge_split(-1), "Ctrl+Shift+Left")
        self.a_split_right = act("Move split right", lambda: self._nudge_split(+1), "Ctrl+Shift+Right")
        self.a_toggle_table = act("Show / hide right pane (preview, details, notes…)", lambda: self._show_right(not self.right.isVisible()), "Ctrl+Shift+T")
        self.a_close_reader = act("Leave read mode", self._close_reader, "Ctrl+W")
        self.a_layout_browse = act("Layout: browse", lambda: self._set_layout("browse"), "Ctrl+1")
        self.a_layout_read = act("Layout: reading", lambda: self._set_layout("read"), "Ctrl+2")
        self.a_layout_write = act("Layout: writing", lambda: self._set_layout("write"), "Ctrl+3")
        self.a_about = act("About", self._about)
        self.a_quit = act("Quit", self.close, "Ctrl+Q")

        # exports
        self.a_exp_bib = act("BibTeX (.bib)…", lambda: self._export_refs("bib"), "Ctrl+E")
        self.a_exp_ris = act("RIS (.ris)…", lambda: self._export_refs("ris"))
        self.a_exp_table = act("Library table (Excel / CSV)…", self._export_table)
        self.a_exp_matrix = act("Review matrix (Excel / CSV / Markdown)…", self._export_matrix)
        self.a_exp_md = act("Markdown notes folder (Obsidian)…", self._export_md_folder)
        self.a_exp_md_one = act("This paper's notes (.md)…", self._export_markdown)
        self.a_exp_hl = act("Highlights report (.md)…", self._export_highlights)
        self.a_exp_json = act("Everything as JSON…", self._export_json)
        self.a_backup = act("Full backup (.zip with PDFs)…", self._export_backup)
        self.a_chapter = act("Chapter bundle for this collection (.md + .bib + evidence + matrix)…", self._export_chapter)

        for a in (self.a_import, self.a_import_dir, self.a_new_list):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.a_read, self.a_readmode, self.a_delete):
            tb.addAction(a)
        tb.addSeparator()
        exp_btn = QMenu("Export", self)
        self.a_exp_custom = QAction("Custom export… (choose papers, content, format)", self, triggered=self._export_custom)
        self.a_exp_custom.setShortcut(QKeySequence("Ctrl+Shift+E"))
        exp_btn.addAction(self.a_exp_custom)
        exp_btn.addSeparator()
        for a in (self.a_exp_bib, self.a_exp_ris, self.a_exp_bibl, self.a_copy_bibl, self.a_exp_table, self.a_exp_matrix, None, self.a_chapter, self.a_exp_md, self.a_exp_md_one, self.a_exp_hl, None, self.a_exp_json, self.a_backup):
            exp_btn.addSeparator() if a is None else exp_btn.addAction(a)
        self.export_menu = exp_btn
        exp_act = QAction("Export ▾", self)
        exp_act.setMenu(exp_btn)
        exp_act.triggered.connect(lambda: exp_btn.exec(self.cursor().pos()))
        tb.addAction(exp_act)

        m = self.menuBar()
        f = m.addMenu("&File")
        self._tools_actions = (self.a_t_source, self.a_t_search, self.a_t_claim, self.a_t_gaps, self.a_t_keypoints, self.a_t_tags, None, self.a_t_glossary, self.a_t_digest, self.a_t_compare)
        for a in (self.a_import, self.a_import_dir, self.a_import_refs, self.a_match, self.a_new_ref, None, self.a_new_list, self.a_new_smart):
            f.addSeparator() if a is None else f.addAction(a)
        f.addSeparator()
        f.addMenu(exp_btn)
        f.addSeparator()
        f.addAction(self.a_folder)
        f.addAction(self.a_location)
        f.addSeparator()
        f.addAction(self.a_quit)
        from meinkorpus.core import lookup as _lookup
        self.a_lookup_on.setChecked(_lookup.enabled(self.db))
        self.a_lookup.setEnabled(_lookup.enabled(self.db))
        p = m.addMenu("&Paper")
        for a in (self.a_read, self.a_external, self.a_attach, self.a_delete):
            p.addAction(a)
        p.addSeparator()
        for key, label in STATUS_LABELS.items():
            p.addAction(QAction(_i18n_tr("Mark as {}").format(_i18n_tr(label)), self, triggered=lambda _, k=key: self._set_status(k)))
        p.addSeparator()
        p.addAction(self.a_detect)
        p.addAction(self.a_refs)
        p.addAction(self.a_dupes)
        p.addSeparator()
        p.addSeparator()
        p.addAction(self.a_picker)
        p.addAction(self.a_bibliography)
        p.addSeparator()
        p.addAction(self.a_batch)
        p.addAction(self.a_redetect)
        p.addAction(self.a_fix_titles)
        p.addAction(self.a_split)
        p.addAction(self.a_ocr)
        p.addSeparator()
        p.addAction(self.a_lookup_on)
        p.addAction(self.a_lookup)
        p.addSeparator()
        p.addAction(self.a_annot_in)
        p.addAction(self.a_annot_out)
        v = m.addMenu("&View")
        v.addAction(self.a_find)
        v.addAction(self.a_readmode)
        t = m.addMenu("&Tools")
        for a in self._tools_actions:
            t.addSeparator() if a is None else t.addAction(a)
        from meinkorpus.core import i18n as _i18n
        lang_menu = v.addMenu("Language")
        for code, label in _i18n.LANGS.items():
            la = QAction(label + _i18n_tr("  — AI answers and interface in German" if code == "de" else "  — AI answers and interface in English"), self, checkable=True)
            la.setChecked(_i18n.language() == code)
            la.triggered.connect(lambda _=False, c=code: self._set_language(c))
            lang_menu.addAction(la)
        v.addSeparator()
        for a in (self.a_layout_browse, self.a_layout_read, self.a_layout_write, self.a_split_left, self.a_split_right, self.a_toggle_table, self.a_close_reader):
            v.addAction(a)
        v.addSeparator()
        v.addAction(QAction("Show graph", self, triggered=lambda: self.right.setCurrentWidget(self.graph), shortcut=QKeySequence("Ctrl+G")))
        v.addAction(QAction("Review due questions…", self, triggered=self._review_due, shortcut=QKeySequence("Ctrl+Shift+V")))
        t = m.addMenu("&AI")
        t.addAction(QAction("AI settings (local Ollama)…", self, triggered=self.ai.open_settings))
        t.addAction(QAction("Show AI panel", self, triggered=lambda: self.right.setCurrentWidget(self.ai), shortcut=QKeySequence("Ctrl+J")))
        h = m.addMenu("&Help")
        h.addAction(self.a_about)
        self.addAction(self.a_find)

    # ------------------------------------------------------------- import
    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Import PDFs", str(Path.home()), "PDF files (*.pdf)")
        if files:
            self._import_paths([Path(f) for f in files])

    def import_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Import all PDFs in folder", str(Path.home()))
        if d:
            self._import_paths(sorted(Path(d).rglob("*.pdf")))

    def _progress(self, title: str, n: int) -> QProgressDialog:
        dlg = QProgressDialog(title, "Cancel", 0, n, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(400)
        return dlg

    def _import_paths(self, files: list[Path]):
        files = [f for f in files if f.suffix.lower() == ".pdf"]
        if not files:
            return
        kind, value = self.sidebar.current_selection()
        auto_tags = [value] if kind == "tag" else None
        dlg = self._progress("Importing…", len(files))
        added = skipped = failed = 0
        last_id = None
        new_ids: list[int] = []
        for i, f in enumerate(files):
            if dlg.wasCanceled():
                break
            dlg.setLabelText(f.name)
            dlg.setValue(i)
            QApplication.processEvents()
            r = library.import_pdf(self.db, f, tags=auto_tags)
            if r.error:
                failed += 1
            elif r.skipped:
                skipped += 1
            else:
                added += 1
                last_id = r.paper_id
                new_ids.append(r.paper_id)
                if kind == "list":
                    self.db.add_to_list(value, r.paper_id)
        dlg.setValue(len(files))
        if added:
            try:
                references.rematch(self.db)
            except Exception:
                pass
        self._refresh_all(keep_id=last_id)
        self._status(f"Imported {added}, skipped {skipped} duplicate(s), {failed} failed.")
        if added and self.db.get_setting("ai_enabled", "0") == "1" and self.db.all_tags() and new_ids:
            if QMessageBox.question(self, "✨ Tag suggestions", f"Let the local model suggest tags for the {len(new_ids)} imported paper(s)? "
                                                               "It proposes only tags you already use; you confirm them.") == QMessageBox.Yes:
                self._tool_tags(new_ids)

    def import_references(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Import references", str(Path.home()),
                                            "Reference files (*.bib *.ris *.csv);;BibTeX (*.bib);;RIS (*.ris);;CSV (*.csv)")
        if not fn:
            return
        try:
            entries = importers.parse_any(Path(fn))
        except Exception as e:
            QMessageBox.warning(self, "Import", f"Could not read file:\n{e}")
            return
        if not entries:
            QMessageBox.information(self, "Import", "No entries found in that file.")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Import references")
        box.setText(f"{len(entries)} entries found. Do you also want to pick a folder with the PDFs (e.g. the Zotero export folder or your storage folder) so they get attached?")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("Choose PDF folder")
        box.button(QMessageBox.No).setText("Import without PDFs")
        r = box.exec()
        if r == QMessageBox.Cancel:
            return
        bases = [Path(fn).parent]
        if r == QMessageBox.Yes:
            d = QFileDialog.getExistingDirectory(self, "Folder containing the PDFs", str(Path(fn).parent))
            if d:
                bases.insert(0, Path(d))
        kind, value = self.sidebar.current_selection()
        dlg = self._progress("Importing references…", len(entries))

        def prog(i, n, title):
            dlg.setLabelText(title[:70])
            dlg.setValue(i)
            QApplication.processEvents()

        stats = importers.import_entries(self.db, entries, pdf_bases=bases, list_id=value if kind == "list" else None, progress=prog)
        dlg.setValue(len(entries))
        self._refresh_all()
        self._status(f"References: {stats['added']} added, {stats['updated']} updated, {stats['skipped']} already present, {stats['attached']} PDFs attached.")

    def match_pdfs(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with PDFs", str(Path.home()))
        if d:
            n = importers.match_pdfs_to_references(self.db, Path(d))
            self._refresh_all()
            self._status(f"Attached {n} PDF(s) to reference records.")

    def _attach_pdf(self):
        p = self.table.current_paper()
        if not p:
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Attach PDF", str(Path.home()), "PDF files (*.pdf)")
        if fn:
            err = library.attach_pdf(self.db, p.id, Path(fn))
            if err:
                QMessageBox.warning(self, "Attach PDF", err)
            self._refresh_all(keep_id=p.id)

    def _new_reference(self):
        from PySide6.QtWidgets import QInputDialog
        title, ok = QInputDialog.getText(self, "New reference", "Title:")
        if ok and title.strip():
            pid = library.add_reference(self.db, title=title.strip())
            kind, value = self.sidebar.current_selection()
            if kind == "list":
                self.db.add_to_list(value, pid)
            self._refresh_all(keep_id=pid)
            self.right.setCurrentWidget(self.details)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files: list[Path] = []
        refs: list[Path] = []
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            if p.is_dir():
                files += sorted(p.rglob("*.pdf"))
            elif p.suffix.lower() == ".pdf":
                files.append(p)
            elif p.suffix.lower() in (".bib", ".ris", ".csv"):
                refs.append(p)
        if files:
            self._import_paths(files)
        for r in refs:
            try:
                stats = importers.import_entries(self.db, importers.parse_any(r), pdf_bases=[r.parent])
                self._status(f"{r.name}: {stats['added']} added, {stats['attached']} PDFs attached.")
            except Exception as ex:
                QMessageBox.warning(self, "Import", f"{r.name}: {ex}")
        if refs:
            self._refresh_all()

    # -------------------------------------------------------------- state
    def _apply_filter(self, *_):
        kind, value = self.sidebar.current_selection()
        f = {"query": self.search.text().strip() or None, "fulltext": self.fulltext.isChecked(),
             "year_from": self.year_from.value() or None, "year_to": self.year_to.value() or None}
        if kind == "status":
            f["status"] = value
        elif kind == "tag":
            f["tag"] = value
        elif kind == "list":
            f["list_id"] = value
        elif kind == "no_pdf":
            f["has_pdf"] = False
        elif kind == "starred":
            f["order"] = "rating DESC, added_at DESC"
        elif kind == "tasks":
            f["ids"] = self.db.papers_with_open_tasks()
        elif kind == "smart":
            from meinkorpus.core import smart
            l = smart.get(self.db, value)
            f["ids"] = [p.id for p in smart.evaluate(self.db, l["rules"])] if l else []
        self.table.set_filter(**f)
        if kind == "starred":
            self.table.model_.papers = [p for p in self.table.model_.papers if p.rating >= 4]
            self.table.model_.layoutChanged.emit()
        self.count_label.setText(f"{self.table.proxy.rowCount()} papers")

    def _save_smart(self):
        kind, value = self.sidebar.current_selection()
        rules = {"query": self.search.text().strip(), "fulltext": self.fulltext.isChecked(),
                 "year_from": self.year_from.value(), "year_to": self.year_to.value()}
        if kind == "status":
            rules["status"] = value
        elif kind == "tag":
            rules["tags_all"] = [value]
        elif kind == "list":
            rules["list_id"] = value
        elif kind == "no_pdf":
            rules["has_pdf"] = False
        elif kind == "starred":
            rules["min_rating"] = 4
        self.sidebar.new_smart(rules)

    def _on_sidebar(self, kind: str, value):
        if kind == "review":
            self.sidebar._select(("all", None))
            self._review_due()
            return
        self._apply_filter()
        if kind == "list":
            self._load_collection(value)
            if self.right.isVisible() and self.right.currentWidget() in (self.collection, self.review):
                from meinkorpus.core import review as _rv
                self.right.setCurrentWidget(self.review if _rv.project_for_list(self.db, value) else self.collection)
        else:
            self.ai.set_collection(None)

    def _load_collection(self, list_id: int):
        self.collection.load(list_id)
        self.review.load(list_id)
        self.ai.set_collection(list_id, self.db.list_info(list_id)["name"])

    def _need_collection(self) -> bool:
        """Collection / Review tabs work on one collection: take the sidebar's, else ask which one (or create one)."""
        kind, value = self.sidebar.current_selection()
        if kind == "list":
            if self.collection.list_id != value:
                self._load_collection(value)
            return True
        if self.collection.list_id is not None and self.db.list_info(self.collection.list_id):
            return True
        lists = self.db.list_tree()
        new_label = "＋ New collection…"
        if lists:
            names = [l["name"] for l in lists] + [new_label]
            name, ok = QInputDialog.getItem(self, "Collection", "These tabs work on one collection (a reading list / topic / chapter).\nWhich one?", names, 0, False)
            if not ok:
                return False
        else:
            if QMessageBox.question(self, "Collection", "A collection groups papers for a topic, a chapter or a review. The Collection tab holds its "
                                    "synthesis notes, claims and matrix; the Review tab its PRISMA screening.\n\nYou have no collection yet. Create one now?") != QMessageBox.Yes:
                return False
            name = new_label
        if name == new_label:
            name, ok = QInputDialog.getText(self, "New collection", "Name:")
            if not ok or not name.strip():
                return False
            lid = self.db.create_list(name.strip())
            sel = self.table.selected_papers()
            if len(sel) > 1 and QMessageBox.question(self, "Add papers", f"Add the {len(sel)} selected papers to “{name.strip()}”?") == QMessageBox.Yes:
                for p in sel:
                    self.db.add_to_list(lid, p.id)
            self.sidebar.refresh()
        else:
            lid = next(l["id"] for l in lists if l["name"] == name)
        self._load_collection(lid)
        return True

    def _review_due(self):
        self.details.flush()
        ReviewDialog(self.db, self).exec()
        self.sidebar.refresh()
        if self.details.paper:
            self.details.reload_questions()

    def _add_questions(self, pid: int, qs: list):
        for q, a in qs:
            self.db.add_question(pid, q, a)
        if self.details.paper and self.details.paper.id == pid:
            self.details.reload_questions()
        self.sidebar.refresh()
        self._status(f"Added {len(qs)} self-test questions.")

    def _open_page(self, pid: int, page: int):
        if self.table.select_paper(pid) or True:
            p = self.db.get_paper(pid)
            if p and p.file_path:
                self.details.load(p)
                self.viewer.load(p)
                self._show_reader()
                self.viewer.go_to(page)

    def _open_collection(self, list_id: int):
        self.sidebar._select(("list", list_id))
        self._show_right(True)
        self.right.setCurrentWidget(self.collection)

    def _refresh_all(self, keep_id: int | None = None):
        self.sidebar.refresh()
        self.details.set_known_tags([(t["name"], t["color"]) for t in self.db.all_tags()])
        self._apply_filter()
        if keep_id is not None:
            self.table.reload(keep_id)
        if self.right.currentWidget() is self.graph:
            self.graph.rebuild()
        kind, value = self.sidebar.current_selection()
        if kind == "list" and self.collection.list_id == value:
            self.collection.flush()
            self.collection.load(value)

    def _after_save(self, pid: int):
        self.sidebar.refresh()
        self.details.set_known_tags([(t["name"], t["color"]) for t in self.db.all_tags()])
        self.table.reload(pid)

    def _on_paper(self, paper: Paper | None):
        self.details.load(paper)
        self.viewer.load(paper)
        self._update_titles(paper)
        if paper and self._ready and not self.right.isVisible() and self.table.hasFocus():
            self._show_right(True)
        if paper and not self.a_readmode.isChecked():
            # preview needs a PDF; reference-only records open on Details
            if not paper.has_pdf and self.right.currentWidget() is self.preview_box:
                self._auto_details = True
                self.right.setCurrentWidget(self.details)
            elif paper.has_pdf and getattr(self, "_auto_details", False) and self.right.currentWidget() is self.details:
                self._auto_details = False
                self.right.setCurrentWidget(self.preview_box)
        self.ai.set_paper(paper)
        self.cites.set_paper(paper)
        self.graph.set_focus(paper.id if paper else None)

    def _jump_to(self, pid: int):
        if not self.table.select_paper(pid):
            self.sidebar._select(("all", None))
            self.search.clear()
            self.table.select_paper(pid)
        self._show_right(True)
        self.right.setCurrentWidget(self.details)

    # ------------------------------------------------------------- layouts
    def _nudge_split(self, direction: int):
        sizes = self.split.sizes()
        total = sum(sizes)
        step = max(40, total // 12) * direction
        mid = max(0, sizes[1] + step)
        right = max(200, total - sizes[0] - mid)
        self.split.setSizes([sizes[0], total - sizes[0] - right, right])

    def _update_titles(self, p: Paper | None):
        if not p:
            self.reader_title.setText("")
            self.preview_hint.setText("")
            return
        who = f"{p.first_author_last} {p.year or ''}".strip()
        self.reader_title.setText(f"<b>{p.title[:110]}</b> · {who}")
        self.preview_hint.setText(f"{who} — preview" if p.has_pdf else "No PDF attached to this record (Paper → Attach PDF)")

    def _show_right(self, show: bool):
        """Show / hide the right pane while browsing; the list keeps most of the width."""
        if self.a_readmode.isChecked():
            return
        if show and not self.right.isVisible():
            self.right.show()
            total = self.split.width()
            side = self.split.sizes()[0] if self.sidebar.isVisible() else 0
            rest = max(600, total - side)
            self.split.setSizes([side, int(rest * 0.58), rest - int(rest * 0.58)])
        elif not show:
            self.details.flush()
            self.viewer.rich.flush()
            self.right.hide()

    def _set_layout(self, name: str):
        if name == "read":
            self.toggle_read_mode(True)
            return
        if self.a_readmode.isChecked():
            self.toggle_read_mode(False)
        self._show_right(True)
        total = self.split.width()
        if name == "browse":
            self.split.setSizes([210, int((total - 210) * 0.58), total - 210 - int((total - 210) * 0.58)])
        elif name == "write":
            self.split.setSizes([180, int((total - 180) * 0.4), total - 180 - int((total - 180) * 0.4)])
            self.right.setCurrentWidget(self.collection if self.collection.list_id is not None else self.viewer.notes_box)

    def toggle_read_mode(self, on: bool | None = None, keep_tab: bool = False):
        on = self.a_readmode.isChecked() if on is None else on
        if on == getattr(self, "_reading", False):
            self.a_readmode.setChecked(on)
            return
        if on:
            p = self.viewer.paper or self.table.current_paper()
            if not p or not p.has_pdf:
                self.a_readmode.setChecked(False)
                if p and QMessageBox.question(self, "No PDF", "This record has no PDF yet. Attach one now?") == QMessageBox.Yes:
                    self._attach_pdf()
                elif not p:
                    self._status("Select a paper first.")
                return
            if not self.viewer.paper or self.viewer.paper.id != p.id:
                self.viewer.load(p)
            self._reading = True
            self.a_readmode.setChecked(True)
            self._pre_read = (self.split.sizes(), self.right.isVisible(), self.right.currentWidget(), self.sidebar.isVisible())
            cur = self.right.currentWidget()
            self.reader_lay.addWidget(self.viewer, 1)
            self.viewer.set_compact(False)
            self.viewer.show()
            self.center.setCurrentWidget(self.reader_box)
            self.sidebar.hide()
            self.right.show()
            self.right.setTabVisible(self.right.indexOf(self.preview_box), False)
            self.right.setCurrentWidget(cur if (keep_tab and cur is not self.preview_box) else self.viewer.notes_box)
            total = self.split.width()
            self.split.setSizes([0, total // 2, total - total // 2])
            self._update_titles(p)
            self.viewer.start_session()
            if p.status == "to_read":
                self.db.update_paper(p.id, status="reading")
                self._after_save(p.id)
        else:
            self._reading = False
            self.a_readmode.setChecked(False)
            self.viewer.hide_reader()
            self.preview_lay.addWidget(self.viewer, 1)
            self.viewer.set_compact(True)
            self.viewer.show()
            self.center.setCurrentWidget(self.table_box)
            sizes, right_vis, cur, side_vis = getattr(self, "_pre_read", ([210, 900, 600], True, self.preview_box, True))
            self.sidebar.setVisible(side_vis)
            self.right.setTabVisible(self.right.indexOf(self.preview_box), True)
            self.right.setVisible(True)
            self.right.setCurrentWidget(self.preview_box)
            total = self.split.width()
            side = sizes[0] or 210
            self.split.setSizes([side, int((total - side) * 0.58), total - side - int((total - side) * 0.58)])
            self.table.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.a_readmode.isChecked():
            self.toggle_read_mode(False)
        else:
            super().keyPressEvent(e)

    def _on_right_tab(self, idx: int):
        self.details.flush()
        self.collection.flush()
        self.viewer.rich.flush()
        w = self.right.widget(idx)
        if w is self.cites:
            self.cites.reload()
        elif w is self.graph:
            self.graph.rebuild()
        elif w in (self.collection, self.review):
            if not self._need_collection():
                self.right.blockSignals(True)
                self.right.setCurrentWidget(self.details)
                self.right.blockSignals(False)
            elif w is self.collection:
                self.collection.load(self.collection.list_id)
            else:
                self.review.load(self.review.list_id)
        elif w is self.details and self.details.paper:
            self.details.reload_links()

    def _show_reader(self, keep_tab: bool = False):
        """Enter read mode for the paper loaded in the viewer."""
        self.toggle_read_mode(True, keep_tab=keep_tab)

    def _close_reader(self):
        self.toggle_read_mode(False)

    def _open_reader(self, paper: Paper | None):
        if not paper:
            return
        if not self.viewer.paper or self.viewer.paper.id != paper.id:
            self.viewer.load(paper)
        self.toggle_read_mode(True)

    def _open_external(self):
        p = self.table.current_paper()
        if p and p.file_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.abs_path)))

    def _set_status(self, status: str):
        for p in self.table.selected_papers():
            self.db.update_paper(p.id, status=status)
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)

    def _on_drop_to_sidebar(self, kind: str, value, ids: list[int]):
        for pid in ids:
            if kind == "list":
                self.db.add_to_list(value, pid)
            elif kind == "tag":
                p = self.db.get_paper(pid)
                self.db.set_tags(pid, sorted(set(p.tags) | {value}))
            elif kind == "status":
                self.db.update_paper(pid, status=value)
        self._refresh_all(keep_id=ids[0] if ids else None)
        self._status(f"{len(ids)} paper(s) → {kind} '{value}'")

    def _delete_selected(self):
        sel = self.table.selected_papers()
        if not sel:
            return
        kind, value = self.sidebar.current_selection()
        if kind == "list":
            for p in sel:
                self.db.remove_from_list(value, p.id)
            self._refresh_all()
            self._status(f"Removed {len(sel)} paper(s) from collection.")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Remove paper")
        box.setText(f"Remove {len(sel)} paper(s) from the library?")
        box.setInformativeText("The PDF copy in the library folder, notes, highlights and links will be deleted. Your original file is untouched.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        self.details.load(None)
        self.viewer.load(None)
        for p in sel:
            library.remove_paper(self.db, p.id)
        self._refresh_all()

    def _detect_citations(self):
        self.details.flush()
        dlg = self._progress("Scanning reference lists…", max(1, self.db.counts()["all"]))

        def prog(i, n, title):
            dlg.setMaximum(n)
            dlg.setLabelText(title[:70])
            dlg.setValue(i)
            QApplication.processEvents()

        n = citations.detect(self.db, progress=prog)
        dlg.close()
        self.details.reload_links()
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)
        self._status(f"Citation detection: {n} new link(s).")
        if n:
            self.right.setCurrentWidget(self.graph)

    def _backfill_text(self):
        """Papers imported before text caching existed: extract once so search, citation detection and AI work."""
        todo = library.papers_missing_text(self.db)
        if not todo:
            return
        dlg = self._progress(f"Extracting text of {len(todo)} older PDF(s) for search and AI…", len(todo))

        def prog(i, n, title):
            dlg.setLabelText(title[:70])
            dlg.setValue(i)
            QApplication.processEvents()

        n = library.ensure_texts(self.db, prog)
        dlg.setValue(len(todo))
        self._status(f"Text extracted for {n} paper(s).")

    def _extract_references(self):
        self.details.flush()
        dlg = self._progress("Extracting reference lists…", max(1, self.db.counts()["all"]))

        def prog(i, n, title):
            dlg.setMaximum(n)
            dlg.setLabelText(title[:70])
            dlg.setValue(i)
            QApplication.processEvents()

        n = references.extract_all(self.db, prog, only_missing=False)
        dlg.close()
        m = references.rematch(self.db)
        self.cites.reload()
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)
        st = references.stats(self.db)
        self._status(f"References: {n} parsed, {st['works']} distinct works, {st['matched']} in library.")
        self.right.setCurrentWidget(self.cites)

    def _location(self):
        from meinkorpus.ui.location_dialog import LocationDialog
        d = LocationDialog(self)
        d.exec()
        if d.changed:
            self._status("Library location changed — restart MeinKorpus to use it.")

    # ------------------------------------------------------------------ tools
    def _tool_ids(self) -> list[int]:
        sel = [p.id for p in self.table.selected_papers() if p.file_path]
        return sel if len(sel) > 1 else []

    def _keep(self, dlg):
        """Tools are non-modal windows: keep a reference so they stay alive, and let them open pages."""
        if not hasattr(self, "_tool_windows"):
            self._tool_windows = []
        self._tool_windows = [d for d in self._tool_windows if d.isVisible()] + [dlg]
        if hasattr(dlg, "open_page"):
            dlg.open_page.connect(self._open_page)
        from meinkorpus.core import i18n
        i18n.translate_widget(dlg)
        dlg.show()
        dlg.raise_()

    def _tool_search(self, query: str = ""):
        from meinkorpus.ui.assist_ui import SearchDialog
        d = SearchDialog(self.db, query or "", self)
        d.open_paper.connect(self._jump_to)
        self._keep(d)

    def _tool_tags(self, ids=None):
        if not isinstance(ids, list):
            ids = [p.id for p in (self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])) if p]
        if not ids:
            QMessageBox.information(self, "✨ Tag suggestions", "Select one or more papers first.")
            return
        if not self.db.all_tags():
            QMessageBox.information(self, "✨ Tag suggestions", "There are no tags yet. Create a few tags first; suggestions are chosen from your own tags.")
            return
        from meinkorpus.ui.job import JobRunner, ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        dlg = QProgressDialog("✨ Reading…", "Stop", 0, 0, self)
        dlg.setWindowTitle("✨ Tag suggestions")
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        runner = JobRunner(self.db, self)
        self._tag_runner = runner

        def work(db, report, cancelled):
            from meinkorpus.ai import assist
            out = {}
            for i, pid in enumerate(ids):
                if cancelled():
                    break
                report(f"paper {i + 1}/{len(ids)}")
                try:
                    tags = assist.suggest_tags(db, client, cfg, pid)
                except Exception:  # noqa: BLE001
                    tags = []
                if tags:
                    out[pid] = tags
            return out

        def done(sugg):
            dlg.close()
            if not sugg:
                self._status("✨ No fitting tags found among your existing tags.")
                return
            from meinkorpus.ui.assist_ui import TagSuggestDialog
            d = TagSuggestDialog(self.db, sugg, self)
            if d.exec() == TagSuggestDialog.Accepted:
                n = d.apply()
                self._refresh_all(keep_id=ids[0])
                self._status(f"✨ {n} tag(s) added.")
        dlg.canceled.connect(runner.cancel)
        runner.start(work, done, dlg.setLabelText, lambda msg: (dlg.close(), QMessageBox.warning(self, "✨ Tag suggestions", msg)))
        dlg.show()

    def _tool_source(self):
        from meinkorpus.ui.tools import FindSourceDialog
        self._keep(FindSourceDialog(self.db, self.collection.list_id if self.sidebar.current_selection()[0] == "list" else None, self))

    def _tool_gaps(self):
        from meinkorpus.ui.tools import GapDialog
        lid = self.collection.list_id if self.sidebar.current_selection()[0] == "list" else None
        d = GapDialog(self.db, lid, self._tool_ids(), self)
        if lid is not None:
            d.insert_requested.connect(lambda md: (self._show_right(True), self.right.setCurrentWidget(self.collection),
                                                   self.collection.tabs.setCurrentIndex(0), self.collection.notes.edit.insert_at_cursor("\n" + md + "\n")))
        self._keep(d)

    def _tool_claim(self):
        from meinkorpus.ui.tools import ClaimMapDialog
        lid = self.collection.list_id if self.sidebar.current_selection()[0] == "list" else None
        d = ClaimMapDialog(self.db, lid, self._tool_ids(), self)
        d.saved.connect(lambda: self.collection.load(self.collection.list_id) if self.collection.list_id is not None else None)
        self._keep(d)

    def _tool_keypoints(self):
        sel = [p for p in (self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])) if p and p.file_path]
        if not sel:
            QMessageBox.information(self, "✨ Key points", "Select one or more papers with a PDF first.")
            return
        from meinkorpus.ui.job import JobRunner, ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        if len(sel) > 1 and QMessageBox.question(self, "✨ Key points", f"Fill the empty key-points fields of {len(sel)} papers with the local model?\n"
                                                 f"About 20–60 s per paper; existing entries are kept.") != QMessageBox.Yes:
            return
        self.details.flush()
        ids = [p.id for p in sel]
        dlg = QProgressDialog("✨ Reading…", "Stop", 0, 0, self)
        dlg.setWindowTitle("✨ Key points")
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        runner = JobRunner(self.db, self)
        self._kp_runner = runner

        def work(db, report, cancelled):
            from meinkorpus.ai import research
            n = 0
            for i, pid in enumerate(ids):
                if cancelled():
                    break
                report(f"paper {i + 1}/{len(ids)}")
                try:
                    n += 1 if research.key_points(db, client, cfg, pid, report) else 0
                except Exception as e:  # noqa: BLE001
                    report(f"paper {i + 1}: {e}")
            return n

        def done(n):
            dlg.close()
            self._refresh_all(keep_id=ids[0])
            cur = self.table.current_paper()
            if cur:
                self.details.load(self.db.get_paper(cur.id))
            self._status(f"✨ Key points filled for {n} of {len(ids)} paper(s) — values start with ✨ until you have checked them.")
        dlg.canceled.connect(runner.cancel)
        runner.start(work, done, dlg.setLabelText, lambda msg: (dlg.close(), QMessageBox.warning(self, "✨ Key points", msg)))
        dlg.show()

    def _tool_glossary(self):
        from meinkorpus.core import digest
        from meinkorpus.ui.tools import ReportDialog
        md, n, loose = digest.glossary(self.db)
        d = ReportDialog(self.db, "Concept glossary", f"{n} term(s) from your “Concept” highlights (key 3 in read mode); {loose} highlight(s) have no term yet. "
                         "To name a term, write it (1–4 words) into the comment of the highlight.", self, ai=False)
        d.default_name = "glossary.md"
        d.show_md(md)
        if loose:
            b = QPushButton("✨ Name the terms without a name")
            b.setToolTip("The local model reads each Concept highlight that has no comment and writes the term (1–4 words from the passage) into its comment, marked ✨")

            def run():
                def work(db, client, cfg, rep, canc):
                    from meinkorpus.ai import assist
                    hl = [dict(r) for r in db.conn.execute("SELECT * FROM highlights WHERE facet = 'concept'")]
                    return assist.name_terms(db, client, cfg, hl, rep, canc)
                d._done = lambda n: (d.show_md(digest.glossary(self.db)[0]), d.progress.setText(_i18n_tr("✨ {} term(s) named.").format(n)))
                d._begin(work)
            b.clicked.connect(run)
            d.top.addWidget(b)
            d.top.addWidget(d.b_stop)
            d.top.addStretch()
        self._keep(d)

    def _tool_digest(self):
        from meinkorpus.core import digest
        from meinkorpus.ui.tools import ReportDialog
        days, ok = QInputDialog.getInt(self, "Weekly digest", "Cover the last … days:", 7, 1, 120)
        if not ok:
            return
        self.details.flush()
        self.viewer.rich.flush()
        d = ReportDialog(self.db, "Reading digest", f"What you read, highlighted and noted in the last {days} days, plus open tasks — "
                         "save it as Word or Markdown for your supervisor meeting.", self, ai=False)
        d.default_name = "reading_digest.md"
        d.show_md(digest.weekly(self.db, days))
        b = QPushButton("✨ Add a three-sentence summary")
        b.setToolTip("The local model writes three sentences on top of the digest: what you read, what you found, what is open")

        def run():
            base = d.md

            def work(db, client, cfg, rep, canc):
                from meinkorpus.ai import assist
                return assist.digest_summary(client, cfg, base)

            def done(text):
                if (text or "").strip():
                    head, _, rest = base.partition("\n")
                    d.show_md(f"{head}\n\n> ✨ {' '.join(text.split())}\n{rest}")
                    b.setEnabled(False)
                d.progress.setText(_i18n_tr("✨ done."))
            d._done = done
            d._begin(work)
        b.clicked.connect(run)
        d.top.addWidget(b)
        d.top.addWidget(d.b_stop)
        d.top.addStretch()
        self._keep(d)

    def _tool_compare(self):
        sel = [p for p in self.table.selected_papers() if p.file_path]
        if len(sel) != 2:
            from meinkorpus.ui.paper_picker import PaperPickerDialog
            pk = PaperPickerDialog(self.db, "Compare: tick exactly two papers", [p.id for p in sel][:2], pdf_only=True,
                                   hint="Tick exactly two papers with a PDF.", parent=self)
            if pk.exec() != PaperPickerDialog.Accepted:
                return
            ids = pk.ids()
            if len(ids) != 2:
                QMessageBox.information(self, "Compare", "Please tick exactly two papers.")
                return
        else:
            ids = [sel[0].id, sel[1].id]
        from meinkorpus.ui.tools import CompareDialog
        self._keep(CompareDialog(self.db, ids[0], ids[1], self))

    def _set_language(self, code: str):
        from meinkorpus.core import i18n
        if code == i18n.language():
            return
        i18n.save(self.db, code)
        msg = ("Sprache: Deutsch. MeinKorpus wird jetzt neu gestartet, damit die gesamte Oberfläche deutsch ist.\n\nJetzt neu starten?"
               if code == "de" else
               "Language: English. MeinKorpus restarts now so that the whole interface is English.\n\nRestart now?")
        if QMessageBox.question(self, "Language / Sprache", msg) != QMessageBox.Yes:
            return
        import sys
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        self.details.flush()
        try:
            self.viewer.rich.flush()
        except Exception:  # noqa: BLE001
            pass
        args = sys.argv[1:] if getattr(sys, "frozen", False) else ["-m", "meinkorpus"] + sys.argv[1:]
        QProcess.startDetached(sys.executable, args)
        QApplication.quit()

    def _show_picker(self):
        if not hasattr(self, "_picker"):
            from meinkorpus.ui.cite_picker import CitePicker
            self._picker = CitePicker(self.db)
        self._picker.popup()

    def _bibliography(self):
        from meinkorpus.ui.bibliography_dialog import BibliographyDialog
        BibliographyDialog(self.db, self).exec()

    def _open_paper_id(self, pid: int):
        """From the Review tab: open the PDF in the reader but stay on the Review tab."""
        p = self.db.get_paper(pid)
        if not p:
            return
        self.details.load(p)
        self.ai.set_paper(p)
        if p.has_pdf:
            self.viewer.load(p)
            self._show_reader(keep_tab=True)

    def _batch_edit(self):
        sel = self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])
        if not sel:
            return
        self.details.flush()
        from meinkorpus.ui.batch_dialog import BatchDialog
        d = BatchDialog(self.db, sel, self)
        if d.exec() == BatchDialog.Accepted:
            self._refresh_all(keep_id=sel[0].id)

    def _toggle_quick(self, name: str):
        for p in self.table.selected_papers():
            self.db.toggle_tag(p.id, name)
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)

    def _toggle_lookup(self):
        from meinkorpus.core import lookup
        on = self.a_lookup_on.isChecked()
        if on and QMessageBox.question(self, "Online lookup",
                                       "This switches on the only internet feature of MeinKorpus.\n\nWhen you use "
                                       "'Look up metadata online', the DOI or title of that one paper is sent to "
                                       "api.crossref.org or api.openalex.org. Nothing else ever leaves this computer, and "
                                       "nothing is sent automatically.\n\nSwitch it on?") != QMessageBox.Yes:
            self.a_lookup_on.setChecked(False)
            return
        lookup.set_enabled(self.db, on)
        self.a_lookup.setEnabled(on)
        self._status("Online lookup " + ("enabled (only on request)." if on else "disabled."))

    def _lookup(self):
        from meinkorpus.core import lookup
        if not lookup.enabled(self.db):
            QMessageBox.information(self, "Online lookup", "Switch on Paper → Allow online metadata lookup first.")
            return
        sel = self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])
        self.details.flush()
        changed = 0
        for p in sel[:25]:
            try:
                rec = lookup.lookup(self.db, p)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Online lookup", f"{p.title[:60]}: {e}")
                break
            if not rec:
                self._status(f"No match online for: {p.title[:60]}")
                continue
            d = lookup.diff(p, rec)
            if not d:
                continue
            lines = "\n".join(f"• {k}: {str(old)[:60] or '—'}  →  {str(new)[:60]}" for k, (old, new) in d.items())
            if QMessageBox.question(self, f"Apply from {rec['source']}?", f"{p.title[:80]}\n\n{lines}") == QMessageBox.Yes:
                self.db.update_paper(p.id, **{k: new for k, (_, new) in d.items()})
                changed += 1
        if changed:
            self.db.ensure_bibkeys()
            self._refresh_all(keep_id=sel[0].id if sel else None)
        self._status(f"Metadata updated for {changed} paper(s).")

    def _ocr(self):
        from meinkorpus.core import ocr
        if not ocr.binary():
            QMessageBox.information(self, "OCR", ocr.install_hint())
            return
        self.details.flush()
        sel = self.table.selected_papers()
        if len(sel) <= 1:
            sel = ocr.scanned_papers(self.db)
            if not sel:
                QMessageBox.information(self, "OCR", "No scanned PDFs found — every PDF already has a text layer.\n"
                                        "Select papers in the table to OCR them anyway.")
                return
            if QMessageBox.question(self, "OCR", f"{len(sel)} PDF(s) have no usable text layer:\n\n"
                                    + "\n".join(f"• {p.title[:70]}" for p in sel[:12]) + ("\n…" if len(sel) > 12 else "")
                                    + f"\n\nRun Tesseract ({ocr.default_lang()}) on them now? This can take ~1–3 s per page.") != QMessageBox.Yes:
                return
        dlg = self._progress("OCR…", len(sel))
        done = 0
        for i, p in enumerate(sel):
            if dlg.wasCanceled():
                break
            dlg.setLabelText(p.title[:60])
            dlg.setValue(i)
            QApplication.processEvents()

            def prog(j, n, msg):
                dlg.setLabelText(f"{p.title[:40]} — {msg}")
                QApplication.processEvents()
            try:
                chars = ocr.ocr_paper(self.db, p.id, progress=prog)
                done += 1 if chars else 0
                if not pdfmeta_ok(self.db.get_paper(p.id)):
                    library.redetect_metadata(self.db, p.id, force=False)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "OCR", f"{p.title[:60]}: {e}")
                break
        dlg.close()
        try:
            references.rematch(self.db)
        except Exception:  # noqa: BLE001
            pass
        self._refresh_all(keep_id=sel[0].id if sel else None)
        self._status(f"OCR finished for {done} paper(s).")

    def _split_proceedings(self):
        p = self.table.current_paper()
        if not p or not p.file_path or not p.abs_path.exists():
            QMessageBox.information(self, "Split", "Select a paper that has a PDF.")
            return
        self.details.flush()
        from meinkorpus.ui.split_dialog import SplitDialog
        d = SplitDialog(self.db, p, self)
        if d.exec() == SplitDialog.Accepted:
            self.viewer.load(None)
            self._refresh_all(keep_id=d.imported[0] if d.imported else None)
            self._status(f"Imported {len(d.imported)} paper(s) from the proceedings.")

    def _redetect_meta(self):
        self._fix_details(selected_only=True)

    def _fix_titles(self):
        self._fix_details(selected_only=False)

    def _fix_details(self, selected_only: bool):
        self.details.flush()
        if selected_only:
            papers = self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])
        else:
            papers = self.db.list_papers()
        papers = [p for p in papers if p]
        if not papers:
            return
        from meinkorpus.ui.metafix_dialog import MetaFixDialog
        d = MetaFixDialog(self.db, papers, self, whole_library=not selected_only)
        if d.exec() == MetaFixDialog.Accepted and d.applied:
            try:
                references.rematch(self.db)
            except Exception:  # noqa: BLE001
                pass
            self._refresh_all(keep_id=papers[0].id)
            self._status(f"Details corrected for {d.applied} paper(s).")

    def _find_dupes(self):
        self.details.flush()
        d = DupesDialog(self.db, self)
        d.exec()
        if d.merged:
            self.details.load(None)
            self.viewer.load(None)
            self._refresh_all()
            self._status(f"Merged {d.merged} duplicate record(s).")

    def _import_annots(self):
        p = self.table.current_paper()
        if not p or not p.file_path:
            return
        n = pdfannots.import_into(self.db, p.id, p.abs_path)
        self.viewer.reload_highlights()
        self._refresh_all(keep_id=p.id)
        self._status(f"Imported {n} annotation(s) from the PDF.")

    def _export_annots(self):
        p = self.table.current_paper()
        if not p or not p.file_path:
            return
        path = self._save_as("Export PDF with annotations", f"{Path(p.file_path).stem}_annotated.pdf", "PDF (*.pdf)")
        if path:
            n = pdfannots.export_into(self.db, p.id, p.abs_path, path)
            self._status(f"Wrote {n} annotation(s) → {path}")

    def _bibliography_html(self, papers: list[Paper]) -> str:
        style = self.db.get_setting("cite_style", "apa")
        entries = cite.format_bibliography(papers, style)
        return "\n".join(f"<p>{h}</p>" for _p, h in entries)

    def _copy_bibliography(self):
        papers = self._scope()
        if not papers:
            return
        from PySide6.QtCore import QMimeData
        html = self._bibliography_html(papers)
        md = QMimeData()
        md.setHtml(html)
        md.setText("\n".join(cite.html_to_text(x) for x in html.split("\n")))
        QApplication.clipboard().setMimeData(md)
        self._status(f"Copied {len(papers)} formatted reference(s) ({self.db.get_setting('cite_style', 'apa')}).")

    def _export_bibliography(self):
        papers = self._scope()
        path = self._save_as("Export formatted bibliography", "bibliography.html", "HTML (opens in Word) (*.html);;Text (*.txt)")
        if path and papers:
            html = self._bibliography_html(papers)
            if path.suffix.lower() == ".txt":
                path.write_text("\n".join(cite.html_to_text(x) for x in html.split("\n")), encoding="utf-8")
            else:
                path.write_text(f"<html><head><meta charset='utf-8'></head><body>{html}</body></html>", encoding="utf-8")
            self._status(f"Exported bibliography ({len(papers)}) → {path}")

    def _table_menu(self, pos):
        p = self.table.current_paper()
        if not p:
            return
        m = QMenu(self)
        m.addAction(self.a_read)
        m.addAction(self.a_external)
        m.addAction(self.a_attach)
        m.addSeparator()
        m.addAction(self.a_batch)
        qt = m.addMenu("Toggle tag (number keys)")
        for i, name in enumerate(self.db.quick_tags()):
            if name:
                qt.addAction(QAction(f"{i + 1}  {name}", self, triggered=lambda _, n=name: self._toggle_quick(n)))
        if qt.isEmpty():
            qt.addAction(QAction("(assign number keys to tags: right-click a tag in the sidebar)", self)).setEnabled(False)
        st = m.addMenu("Set status")
        for key, label in STATUS_LABELS.items():
            st.addAction(QAction(label, self, triggered=lambda _, k=key: self._set_status(k)))
        lm = m.addMenu("Add to collection")
        lists = self.db.list_tree()
        if not lists:
            lm.addAction(QAction("(no collections — create one)", self, triggered=lambda: self.sidebar.new_list(None)))
        in_lists = set(self.db.lists_of(p.id))
        names = {l["id"]: l["name"] for l in lists}
        for l in lists:
            path = l["name"]
            par = l["parent_id"]
            while par:
                path = names.get(par, "") + " / " + path
                par = next((x["parent_id"] for x in lists if x["id"] == par), None)
            a = QAction(("✓ " if l["id"] in in_lists else "") + path, self)
            a.triggered.connect(lambda _, lid=l["id"], on=l["id"] in in_lists: self._toggle_list(lid, on))
            lm.addAction(a)
        m.addSeparator()
        m.addMenu(self.export_menu)
        m.addSeparator()
        m.addAction(self.a_delete)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _toggle_list(self, lid: int, currently_in: bool):
        for p in self.table.selected_papers():
            (self.db.remove_from_list if currently_in else self.db.add_to_list)(lid, p.id)
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)

    # ------------------------------------------------------------- export
    def _scope(self) -> list[Paper]:
        """Selected papers if more than one is selected, otherwise everything in the current view."""
        self.details.flush()
        sel = self.table.selected_papers()
        return sel if len(sel) > 1 else self.table.visible_papers()

    def _save_as(self, title: str, default: str, filt: str) -> Path | None:
        fn, _ = QFileDialog.getSaveFileName(self, title, str(Path.home() / default), filt)
        return Path(fn) if fn else None

    def _export_custom(self):
        self.details.flush()
        self.viewer.rich.flush()
        sel = [p.id for p in self.table.selected_papers()]
        if len(sel) <= 1:
            sel = [self.table.model_.paper_at(self.table.proxy.mapToSource(self.table.proxy.index(r, 0)).row()).id
                   for r in range(self.table.proxy.rowCount())]
        from meinkorpus.ui.export_dialog import ExportDialog
        d = ExportDialog(self.db, sel, self)
        if d.exec() == ExportDialog.Accepted and d.written:
            self._status(f"Exported → {d.written}")

    def _export_refs(self, fmt: str):
        papers = self._scope()
        if not papers:
            return
        path = self._save_as("Export references", f"references.{fmt}", "BibTeX (*.bib)" if fmt == "bib" else "RIS (*.ris)")
        if path:
            path.write_text(library.to_bibtex(papers) if fmt == "bib" else exporters.to_ris(papers), encoding="utf-8")
            self._status(f"Exported {len(papers)} references → {path}")

    def _export_table(self):
        papers = self._scope()
        path = self._save_as("Export library table", "meinkorpus_library.xlsx", "Excel (*.xlsx);;CSV (*.csv)")
        if path and papers:
            exporters.export_table(self.db, papers, path)
            self._status(f"Exported table of {len(papers)} papers → {path}")

    def _export_matrix(self):
        papers = self._scope()
        path = self._save_as("Export review matrix", "review_matrix.xlsx", "Excel (*.xlsx);;CSV (*.csv);;Markdown table (*.md)")
        if path and papers:
            exporters.export_review_matrix(self.db, papers, path)
            self._status(f"Exported review matrix ({len(papers)} papers) → {path}")

    def _export_md_folder(self):
        papers = self._scope()
        d = QFileDialog.getExistingDirectory(self, "Folder for Markdown files", str(Path.home()))
        if d and papers:
            n = exporters.export_markdown_folder(self.db, papers, Path(d))
            self._status(f"Wrote {n} Markdown files → {d}")

    def _export_chapter(self):
        kind, value = self.sidebar.current_selection()
        if kind != "list":
            QMessageBox.information(self, "Chapter bundle", "Select a collection in the sidebar first.")
            return
        self.collection.flush()
        d = QFileDialog.getExistingDirectory(self, "Folder for the chapter bundle", str(Path.home()))
        if d:
            resolved = QMessageBox.question(self, "Citations", "Keep pandoc citations [@key] (Yes) or resolve them to (Author, Year) text (No)?",
                                            QMessageBox.Yes | QMessageBox.No) == QMessageBox.No
            files = notes.export_chapter_bundle(self.db, value, Path(d), resolved=resolved)
            self._status("Chapter bundle: " + ", ".join(f.name for f in files))

    def _export_markdown(self):
        self.details.flush()
        p = self.table.current_paper()
        if not p:
            return
        path = self._save_as("Export notes", f"{Path(p.file_path).stem or 'paper'}.md", "Markdown (*.md)")
        if path:
            path.write_text(exporters.paper_markdown(self.db, self.db.get_paper(p.id)), encoding="utf-8")
            self._status(f"Exported notes → {path}")

    def _export_highlights(self):
        papers = self._scope()
        path = self._save_as("Export highlights report", "highlights.md", "Markdown (*.md)")
        if path and papers:
            path.write_text(exporters.highlights_report(self.db, papers), encoding="utf-8")
            self._status(f"Exported highlights → {path}")

    def _export_json(self):
        self.details.flush()
        path = self._save_as("Export JSON", "meinkorpus_export.json", "JSON (*.json)")
        if path:
            exporters.export_json(self.db, path)
            self._status(f"Exported JSON → {path}")

    def _export_backup(self):
        self.details.flush()
        path = self._save_as("Full backup", "meinkorpus_backup.zip", "Zip (*.zip)")
        if not path:
            return
        dlg = self._progress("Backing up…", 1)

        def prog(i, n, name):
            dlg.setMaximum(n)
            dlg.setLabelText(name)
            dlg.setValue(i)
            QApplication.processEvents()

        n = exporters.export_backup(self.db, path, progress=prog)
        dlg.close()
        self._status(f"Backup with {n} files → {path}")

    def _about(self):
        QMessageBox.about(self, f"{_i18n_tr('About')} {APP_NAME}",
                          f"<b>{APP_NAME}</b> {__version__}<br>" + _i18n_tr("Offline paper library — PDFs, tags, collections, notes, highlights, review matrix, citation graph.")
                          + "<br>" + _i18n_tr("No network access. Data folder:") + f"<br><code>{paths.data_dir()}</code>")

    def _status(self, msg: str):
        self.statusBar().showMessage(msg, 10000)

    def closeEvent(self, e):
        self.details.flush()
        self.viewer.hide_reader()
        self.collection.flush()
        self.viewer.load(None)
        self.db.close()
        super().closeEvent(e)
