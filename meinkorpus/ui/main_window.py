"""Main window: sidebar | filter bar + paper table | (Details / Read PDF / Graph)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QProgressDialog, QSpinBox, QSplitter, QStatusBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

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
            sb.setSpecialValueText("any")
            sb.setKeyboardTracking(False)
            sb.valueChanged.connect(self._apply_filter)
        self.sort_hint = QLabel("")
        self.sort_hint.setObjectName("muted")

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.search, 1)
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

        # reader with a small header row (close button) below the table
        reader_box = QWidget()
        rl = QVBoxLayout(reader_box)
        rl.setContentsMargins(6, 0, 6, 0)
        rl.setSpacing(0)
        rh = QHBoxLayout()
        self.reader_title = QLabel("")
        self.reader_title.setObjectName("muted")
        rh.addWidget(self.reader_title, 1)
        self.b_table = QToolButton()
        self.b_table.setText("▲ Table")
        self.b_table.setToolTip("Show / hide the paper table above the PDF (Ctrl+Shift+T)")
        self.b_table.setCheckable(True)
        self.b_table.setChecked(True)
        self.b_table.toggled.connect(self._toggle_table)
        rh.addWidget(self.b_table)
        close_r = QToolButton()
        close_r.setText("✕ Close reader")
        close_r.clicked.connect(self._close_reader)
        rh.addWidget(close_r)
        rl.addLayout(rh)
        rl.addWidget(self.viewer, 1)
        self.reader_box = reader_box

        self.center = QSplitter(Qt.Vertical)
        self.center.addWidget(table_box)
        self.center.addWidget(reader_box)
        self.center.setStretchFactor(0, 1)
        self.center.setStretchFactor(1, 3)
        self.center.setOpaqueResize(False)
        self.center.setHandleWidth(7)
        self.center.setCollapsible(0, True)
        reader_box.hide()

        self.right = QTabWidget()
        self.right.addTab(self.details, "Details")
        self.right.addTab(self.viewer.notes_box, "Notes")
        self.right.addTab(self.viewer.hl_box, "Highlights")
        self.right.addTab(self.ai, "AI")
        self.right.addTab(self.graph, "Graph")
        self.right.addTab(self.cites, "Citations")
        self.right.addTab(self.collection, "Collection")
        self.right.setTabEnabled(self.right.indexOf(self.collection), False)
        self.review = ReviewPane(self.db)
        self.review.open_paper.connect(self._open_paper_id)
        self.right.addTab(self.review, "Review")
        self.right.setTabEnabled(self.right.indexOf(self.review), False)
        self.right.currentChanged.connect(self._on_right_tab)
        self.viewer.focus_notes = lambda: self.right.setCurrentWidget(self.viewer.notes_box)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.sidebar)
        split.addWidget(self.center)
        split.addWidget(self.right)
        split.setSizes([220, 760, 480])
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 2)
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
        self.a_redetect = act("Re-detect title/authors from PDF", self._redetect_meta, tip="Read title, authors, year, DOI again from the PDF's first page (fixes 'inr-019.dvi'-style titles)")
        self.a_picker = act("Citation picker (cite in any program)", self._show_picker, "Ctrl+Shift+C", tip="Always-on-top window: search, Enter copies/pastes the citation. Global hotkey Ctrl+Alt+C on Windows.")
        self.a_bibliography = act("Build bibliography for a document…", self._bibliography, tip="Replace [@key] markers in a .docx/.md/.tex with formatted citations and append the reference list")
        self.a_batch = act("Edit selected papers…", self._batch_edit, "Ctrl+E", tip="Change status, tags, priority, rating, year, venue for all selected papers at once")
        self.a_lookup_on = act("Allow online metadata lookup (Crossref / OpenAlex)", self._toggle_lookup, tip="OFF by default. When on, 'Look up metadata online' sends only the DOI or title of the chosen paper to api.crossref.org / api.openalex.org.")
        self.a_lookup_on.setCheckable(True)
        self.a_lookup = act("Look up metadata online for selected…", self._lookup, tip="Fetch title, authors, year, venue, DOI, abstract from Crossref/OpenAlex and show what would change")
        self.a_ocr = act("OCR scanned PDFs (Tesseract)…", self._ocr, tip="Recognise text in PDFs that have no text layer, so search, references and AI work on them")
        self.a_split = act("Split proceedings PDF into papers…", self._split_proceedings, tip="One conference/journal PDF → one library entry per paper (detects boundaries via bookmarks or abstracts)")
        self.a_fix_titles = act("Fix junk titles in whole library…", self._fix_titles, tip="Find papers whose title looks like a file name or 'Proceedings of…' and re-detect them")
        self.a_annot_in = act("Re-import annotations from PDF", self._import_annots, tip="Read highlights/notes made in Acrobat, Zotero etc. from this paper's PDF")
        self.a_annot_out = act("Export PDF with annotations…", self._export_annots, tip="Save a copy of the PDF with your highlights and notes as standard PDF annotations")
        self.a_exp_bibl = act("Formatted bibliography (HTML / text)…", self._export_bibliography)
        self.a_copy_bibl = act("Copy formatted bibliography", self._copy_bibliography, "Ctrl+Shift+C", "Formatted references of the selection in the chosen style → paste into Word")
        self.a_location = act("Library location (sync folder / USB)…", self._location, tip="Keep the library in a synced or external folder to use it on two PCs")
        self.a_folder = act("Open library folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.library_dir()))))
        self.a_find = act("Find", lambda: (self.search.setFocus(), self.search.selectAll()), "Ctrl+F")
        self.a_readmode = act("Read mode", self.toggle_read_mode, "F11", "Hide library and table: PDF left, notes right (F11 toggles back)")
        self.a_readmode.setCheckable(True)
        self.a_split_left = act("Move split left", lambda: self._nudge_split(-1), "Ctrl+Shift+Left")
        self.a_split_right = act("Move split right", lambda: self._nudge_split(+1), "Ctrl+Shift+Right")
        self.a_toggle_table = act("Show / hide table above PDF", lambda: self._toggle_table(not self.b_table.isChecked()), "Ctrl+Shift+T")
        self.a_close_reader = act("Close reader", self._close_reader, "Ctrl+W")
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
        for a in (self.a_exp_bib, self.a_exp_ris, self.a_exp_bibl, self.a_copy_bibl, self.a_exp_table, self.a_exp_matrix, None, self.a_chapter, self.a_exp_md, self.a_exp_md_one, self.a_exp_hl, None, self.a_exp_json, self.a_backup):
            exp_btn.addSeparator() if a is None else exp_btn.addAction(a)
        self.export_menu = exp_btn
        exp_act = QAction("Export ▾", self)
        exp_act.setMenu(exp_btn)
        exp_act.triggered.connect(lambda: exp_btn.exec(self.cursor().pos()))
        tb.addAction(exp_act)

        m = self.menuBar()
        f = m.addMenu("&File")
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
            p.addAction(QAction(f"Mark as {label}", self, triggered=lambda _, k=key: self._set_status(k)))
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
            self.collection.load(value)
            self.review.load(value)
            self.right.setTabEnabled(self.right.indexOf(self.collection), True)
            self.right.setTabEnabled(self.right.indexOf(self.review), True)
            from meinkorpus.core import review as _rv
            self.right.setCurrentWidget(self.review if _rv.project_for_list(self.db, value) else self.collection)
            self.ai.set_collection(value, self.db.list_info(value)["name"])
        else:
            self.collection.load(None)
            self.review.load(None)
            self.right.setTabEnabled(self.right.indexOf(self.collection), False)
            self.right.setTabEnabled(self.right.indexOf(self.review), False)
            if self.right.currentWidget() is self.review:
                self.right.setCurrentWidget(self.details)
            self.ai.set_collection(None)
            if self.right.currentWidget() is self.collection:
                self.right.setCurrentWidget(self.details)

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
        self.ai.set_paper(paper)
        self.cites.set_paper(paper)
        self.graph.set_focus(paper.id if paper else None)

    def _jump_to(self, pid: int):
        if not self.table.select_paper(pid):
            self.sidebar._select(("all", None))
            self.search.clear()
            self.table.select_paper(pid)
        self.right.setCurrentWidget(self.details)

    # ------------------------------------------------------------- layouts
    def _nudge_split(self, direction: int):
        sizes = self.split.sizes()
        total = sum(sizes)
        step = max(40, total // 12) * direction
        mid = max(0, sizes[1] + step)
        right = max(200, total - sizes[0] - mid)
        self.split.setSizes([sizes[0], total - sizes[0] - right, right])

    def _set_layout(self, name: str):
        total = sum(self.split.sizes())
        if name == "browse":
            self.split.setSizes([220, int(total * 0.55), total - 220 - int(total * 0.55)])
            self._toggle_table(True)
            self.right.setCurrentWidget(self.details)
        elif name == "read":
            self.split.setSizes([0, int(total * 0.55), total - int(total * 0.55)])
            if self.viewer.paper:
                self._show_reader()
                self._toggle_table(False)
            self.right.setCurrentWidget(self.viewer.notes_box)
        elif name == "write":
            self.split.setSizes([200, int(total * 0.35), total - 200 - int(total * 0.35)])
            self.right.setCurrentWidget(self.collection if self.collection.list_id is not None else self.viewer.notes_box)

    def _toggle_table(self, show: bool):
        self.b_table.blockSignals(True)
        self.b_table.setChecked(show)
        self.b_table.setText("▲ Table" if show else "▼ Table")
        self.b_table.blockSignals(False)
        sizes = self.center.sizes()
        total = sum(sizes) or 900
        if show:
            self.center.setSizes([max(int(total * 0.3), 160), total - max(int(total * 0.3), 160)])
        else:
            self.center.setSizes([0, total])

    def toggle_read_mode(self, on: bool | None = None):
        on = self.a_readmode.isChecked() if on is None else on
        self.a_readmode.setChecked(on)
        total = sum(self.split.sizes())
        if on:
            self._pre_read_sizes = self.split.sizes()
            self._pre_center = self.center.sizes()
            self.menuBar().setVisible(False)
            if self.viewer.paper:
                self._show_reader()
            self._toggle_table(False)
            self.split.setSizes([0, total // 2, total - total // 2])
            self.viewer.enter_read_mode(True)
            self.right.setCurrentWidget(self.viewer.notes_box)
        else:
            self.menuBar().setVisible(True)
            self.viewer.enter_read_mode(False)
            self.split.setSizes(getattr(self, "_pre_read_sizes", None) or [220, 760, 480])
            pc = getattr(self, "_pre_center", None)
            if pc and pc[0] > 0:
                self.center.setSizes(pc)
                self._toggle_table(True)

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
        elif w is self.collection and self.collection.list_id is not None:
            self.collection.load(self.collection.list_id)
        elif w is self.review and self.review.list_id is not None:
            self.review.load(self.review.list_id)
        elif w is self.details and self.details.paper:
            self.details.reload_links()

    def _show_reader(self):
        """Show the PDF pane below the table and start a reading session."""
        if not self.reader_box.isVisible():
            self.reader_box.show()
            total = sum(self.center.sizes()) or self.center.height() or 900
            self.center.setSizes([max(int(total * 0.3), 160), total - max(int(total * 0.3), 160)])
            self._toggle_table(True)
        p = self.viewer.paper
        if p:
            self.reader_title.setText(f"<b>{p.title[:90]}</b> · {p.first_author.split(',')[0] if p.first_author else ''} {p.year or ''}")
        self.viewer.start_session()
        if self.right.currentWidget() not in (self.viewer.notes_box, self.viewer.hl_box, self.ai):
            self.right.setCurrentWidget(self.viewer.notes_box)

    def _close_reader(self):
        self.viewer.hide_reader()
        self.reader_box.hide()
        if self.a_readmode.isChecked():
            self.toggle_read_mode(False)
        self._toggle_table(True)
        self.right.setCurrentWidget(self.details)

    def _open_reader(self, paper: Paper | None):
        if not paper:
            return
        if not paper.file_path:
            if QMessageBox.question(self, "No PDF", "This record has no PDF yet. Attach one now?") == QMessageBox.Yes:
                self._attach_pdf()
            return
        self._show_reader()
        if paper.status == "to_read":
            self.db.update_paper(paper.id, status="reading")
            self._after_save(paper.id)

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
            cur = self.right.currentWidget()
            self._show_reader()
            self.right.setCurrentWidget(cur)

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
        self.details.flush()
        sel = self.table.selected_papers() or ([self.table.current_paper()] if self.table.current_paper() else [])
        n = 0
        for p in sel:
            if p and library.redetect_metadata(self.db, p.id, force=True):
                n += 1
        self._refresh_all(keep_id=sel[0].id if sel else None)
        self._status(f"Metadata re-detected for {n} paper(s).")

    def _fix_titles(self):
        self.details.flush()
        bad = library.papers_with_bad_titles(self.db)
        if not bad:
            QMessageBox.information(self, "Titles", "No junk titles found.")
            return
        names = "\n".join(f"• {p.title[:70]}" for p in bad[:15]) + ("\n…" if len(bad) > 15 else "")
        if QMessageBox.question(self, "Fix titles", f"{len(bad)} paper(s) have a file-name-like title:\n\n{names}\n\nRe-detect title and authors from the PDF text?") != QMessageBox.Yes:
            return
        n = sum(1 for p in bad if library.redetect_metadata(self.db, p.id, force=False))
        references.rematch(self.db)
        self._refresh_all()
        self._status(f"Re-detected {n} of {len(bad)} titles.")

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
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b> {__version__}<br>Offline paper library — PDFs, tags, collections, notes, highlights, "
                          f"review matrix, citation graph.<br>No network access. Data folder:<br><code>{paths.data_dir()}</code>")

    def _status(self, msg: str):
        self.statusBar().showMessage(msg, 10000)

    def closeEvent(self, e):
        self.details.flush()
        self.viewer.hide_reader()
        self.collection.flush()
        self.viewer.load(None)
        self.db.close()
        super().closeEvent(e)
