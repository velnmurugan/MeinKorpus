"""Main window: sidebar | paper table | (details / PDF reader)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QLineEdit, QMainWindow, QMenu, QMessageBox, QSplitter, QStatusBar, QTabWidget, QToolBar, QWidget,
    QVBoxLayout, QProgressDialog, QApplication,
)

from paperdesk import APP_NAME, __version__
from paperdesk.core import library, paths
from paperdesk.core.db import STATUS_LABELS, Database, Paper
from paperdesk.ui.detail_pane import DetailPane
from paperdesk.ui.paper_table import PaperTable
from paperdesk.ui.pdf_viewer import PdfViewer
from paperdesk.ui.sidebar import Sidebar


class MainWindow(QMainWindow):
    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.setWindowTitle(APP_NAME)
        self.resize(1400, 860)
        self.setAcceptDrops(True)

        # --- widgets
        self.sidebar = Sidebar(db)
        self.table = PaperTable(db)
        self.details = DetailPane(db)
        self.viewer = PdfViewer(db)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search title, authors, abstract, notes…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(6, 6, 6, 0)
        cl.addWidget(self.search)
        cl.addWidget(self.table)

        self.right = QTabWidget()
        self.right.addTab(self.details, "Details")
        self.right.addTab(self.viewer, "Read PDF")
        self.right.currentChanged.connect(self._on_right_tab)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.sidebar)
        split.addWidget(center)
        split.addWidget(self.right)
        split.setSizes([210, 620, 570])
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 2)
        self.split = split
        self._browse_sizes: list[int] | None = None
        self.setCentralWidget(split)
        self.setStatusBar(QStatusBar())

        self._build_toolbar_and_menus()

        # --- wiring
        self.sidebar.selection_changed.connect(lambda *_: self._apply_filter())
        self.sidebar.data_changed.connect(self._refresh_all)
        self.table.current_paper_changed.connect(self._on_paper)
        self.table.open_requested.connect(self._open_reader)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.details.paper_saved.connect(self._after_save)
        self.viewer.notes_changed.connect(self.details.set_notes_external)
        self.details.paper_saved.connect(lambda pid: self.viewer.set_notes_external(self.db.get_paper(pid).notes) if self.viewer.paper and self.viewer.paper.id == pid else None)

        self._refresh_all()
        self._status(f"Library: {paths.library_dir()}")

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
        self.a_new_list = act("New list", self.sidebar.new_list, "Ctrl+L")
        self.a_read = act("Open reader", lambda: self._open_reader(self.table.current_paper()), "Ctrl+R")
        self.a_external = act("Open in system viewer", self._open_external, "Ctrl+Shift+R")
        self.a_delete = act("Remove", self._delete_selected, "Delete")
        self.a_bib = act("Export BibTeX", self._export_bibtex, "Ctrl+E")
        self.a_md = act("Export notes (.md)", self._export_markdown)
        self.a_folder = act("Library folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.library_dir()))))
        self.a_find = act("Find", lambda: (self.search.setFocus(), self.search.selectAll()), "Ctrl+F")
        self.a_about = act("About", self._about)
        self.a_quit = act("Quit", self.close, "Ctrl+Q")

        for a in (self.a_import, self.a_import_dir, self.a_new_list):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.a_read, self.a_bib, self.a_delete):
            tb.addAction(a)

        m = self.menuBar()
        f = m.addMenu("&File")
        for a in (self.a_import, self.a_import_dir, self.a_new_list, None, self.a_bib, self.a_md, None, self.a_folder, None, self.a_quit):
            f.addSeparator() if a is None else f.addAction(a)
        p = m.addMenu("&Paper")
        for a in (self.a_read, self.a_external, self.a_delete):
            p.addAction(a)
        p.addSeparator()
        for key, label in STATUS_LABELS.items():
            p.addAction(QAction(f"Mark as {label}", self, triggered=lambda _, k=key: self._set_status(k)))
        v = m.addMenu("&View")
        v.addAction(self.a_find)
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

    def _import_paths(self, files: list[Path]):
        files = [f for f in files if f.suffix.lower() == ".pdf"]
        if not files:
            return
        kind, value = self.sidebar.current_selection()
        auto_tags = [value] if kind == "tag" else None
        dlg = QProgressDialog("Importing…", "Cancel", 0, len(files), self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(400)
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
        self._refresh_all(keep_id=last_id)
        self._status(f"Imported {added}, skipped {skipped} duplicate(s), {failed} failed.")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.toLocalFile().lower().endswith(".pdf") or Path(u.toLocalFile()).is_dir() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        files: list[Path] = []
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            if p.is_dir():
                files += sorted(p.rglob("*.pdf"))
            elif p.suffix.lower() == ".pdf":
                files.append(p)
        self._import_paths(files)

    # -------------------------------------------------------------- state
    def _apply_filter(self):
        kind, value = self.sidebar.current_selection()
        f = {"query": self.search.text().strip() or None}
        if kind == "status":
            f["status"] = value
        elif kind == "tag":
            f["tag"] = value
        elif kind == "list":
            f["list_id"] = value
        self.table.set_filter(**f)

    def _refresh_all(self, keep_id: int | None = None):
        self.sidebar.refresh()
        self.details.set_known_tags([(t["name"], t["color"]) for t in self.db.all_tags()])
        self._apply_filter()
        if keep_id is not None:
            self.table.reload(keep_id)

    def _after_save(self, pid: int):
        self.sidebar.refresh()
        self.details.set_known_tags([(t["name"], t["color"]) for t in self.db.all_tags()])
        self.table.reload(pid)

    def _on_paper(self, paper: Paper | None):
        self.details.load(paper)
        self.viewer.load(paper)

    def _on_right_tab(self, idx: int):
        self.details.flush()
        self.viewer.flush()
        sizes = self.split.sizes()
        total = sum(sizes)
        if self.right.widget(idx) is self.viewer:
            if self._browse_sizes is None:
                self._browse_sizes = sizes
            self.split.setSizes([sizes[0], max(260, int(total * 0.22)), total - sizes[0] - max(260, int(total * 0.22))])
        elif self._browse_sizes:
            self.split.setSizes(self._browse_sizes)
            self._browse_sizes = None

    def _open_reader(self, paper: Paper | None):
        if paper:
            self.right.setCurrentWidget(self.viewer)
            if paper.status == "to_read":
                self.db.update_paper(paper.id, status="reading")
                self._after_save(paper.id)

    def _open_external(self):
        p = self.table.current_paper()
        if p:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.abs_path)))

    def _set_status(self, status: str):
        for p in self.table.selected_papers():
            self.db.update_paper(p.id, status=status)
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)

    def _delete_selected(self):
        sel = self.table.selected_papers()
        if not sel:
            return
        kind, value = self.sidebar.current_selection()
        if kind == "list":
            for p in sel:
                self.db.remove_from_list(value, p.id)
            self._refresh_all()
            self._status(f"Removed {len(sel)} paper(s) from list.")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Remove paper")
        box.setText(f"Remove {len(sel)} paper(s) from the library?")
        box.setInformativeText("The PDF copy in the library folder will also be deleted. Your original file (if imported by copy) is untouched.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        self.details.load(None)
        self.viewer.load(None)
        for p in sel:
            library.remove_paper(self.db, p.id)
        self._refresh_all()

    def _table_menu(self, pos):
        p = self.table.current_paper()
        if not p:
            return
        m = QMenu(self)
        m.addAction(self.a_read)
        m.addAction(self.a_external)
        m.addSeparator()
        st = m.addMenu("Set status")
        for key, label in STATUS_LABELS.items():
            st.addAction(QAction(label, self, triggered=lambda _, k=key: self._set_status(k)))
        lm = m.addMenu("Add to reading list")
        lists = self.db.all_lists()
        if not lists:
            lm.addAction(QAction("(no lists — create one)", self, triggered=self.sidebar.new_list))
        in_lists = set(self.db.lists_of(p.id))
        for l in lists:
            a = QAction(("✓ " if l["id"] in in_lists else "") + l["name"], self)
            a.triggered.connect(lambda _, lid=l["id"], on=l["id"] in in_lists: self._toggle_list(lid, on))
            lm.addAction(a)
        m.addSeparator()
        m.addAction(self.a_bib)
        m.addAction(self.a_md)
        m.addSeparator()
        m.addAction(self.a_delete)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _toggle_list(self, lid: int, currently_in: bool):
        for p in self.table.selected_papers():
            (self.db.remove_from_list if currently_in else self.db.add_to_list)(lid, p.id)
        self._refresh_all(keep_id=self.table.current_paper().id if self.table.current_paper() else None)

    # ------------------------------------------------------------- export
    def _export_bibtex(self):
        self.details.flush()
        sel = self.table.selected_papers() or self.table.model_.papers
        if not sel:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export BibTeX", str(Path.home() / "references.bib"), "BibTeX (*.bib)")
        if fn:
            Path(fn).write_text(library.to_bibtex(sel), encoding="utf-8")
            self._status(f"Exported {len(sel)} entries to {fn}")

    def _export_markdown(self):
        self.details.flush()
        p = self.table.current_paper()
        if not p:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export notes", str(Path.home() / f"{Path(p.file_path).stem}.md"), "Markdown (*.md)")
        if fn:
            md = library.to_markdown(self.db.get_paper(p.id))
            hl = self.viewer.all_highlights_markdown()
            if hl:
                md += "\n## Highlights\n\n" + hl + "\n"
            Path(fn).write_text(md, encoding="utf-8")
            self._status(f"Exported notes to {fn}")

    def _about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b> {__version__}<br>Offline paper library — PDFs, tags, reading lists, notes.<br>"
                          f"No network access. Data folder:<br><code>{paths.data_dir()}</code>")

    def _status(self, msg: str):
        self.statusBar().showMessage(msg, 8000)

    def closeEvent(self, e):
        self.details.flush()
        self.viewer.flush()
        self.viewer.load(None)
        self.db.close()
        super().closeEvent(e)
