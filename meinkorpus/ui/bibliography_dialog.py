"""Build a bibliography for a document that contains [@key] markers."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QVBoxLayout,
)

from meinkorpus.core import cite, citewrite
from meinkorpus.core.db import Database


class BibliographyDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.scan: citewrite.Scan | None = None
        self.setWindowTitle("Build bibliography for a document")
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        intro = QLabel("Write <b>[@key]</b>, <b>[@key, p. 12]</b> or <b>[@a; @b]</b> in Word, Markdown, LaTeX or plain text "
                       "(the citation picker, Ctrl+Alt+C, inserts them). This replaces the markers with formatted citations "
                       "and appends the reference list; the original file is not changed.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("document (.docx, .md, .txt, .tex)")
        b = QPushButton("Choose…")
        b.clicked.connect(self._choose)
        row.addWidget(self.path, 1)
        row.addWidget(b)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Style"))
        self.style = QComboBox()
        for sid, label in cite.styles():
            self.style.addItem(label, sid)
        self.style.setCurrentIndex(max(0, self.style.findData(db.get_setting("cite_style", "apa"))))
        row2.addWidget(self.style)
        row2.addWidget(QLabel("Locale"))
        self.locale = QComboBox()
        self.locale.addItems(["en-US", "de-DE"])
        self.locale.setProperty("mk_keep", True)
        row2.addWidget(self.locale)
        row2.addWidget(QLabel("Heading"))
        self.heading = QLineEdit("References")
        row2.addWidget(self.heading)
        row2.addStretch()
        lay.addLayout(row2)
        self.found = QListWidget()
        lay.addWidget(self.found, 1)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_build = bb.addButton("Build document", QDialogButtonBox.AcceptRole)
        self.b_bib = bb.addButton("Export .bib for these keys", QDialogButtonBox.ActionRole)
        self.b_bib.clicked.connect(self._export_bib)
        bb.accepted.connect(self._build)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.path.editingFinished.connect(self._scan)
        self.b_build.setEnabled(False)

    def _choose(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Document", "", "Documents (*.docx *.md *.markdown *.txt *.tex);;All files (*)")
        if fn:
            self.path.setText(fn)
            self._scan()

    def _scan(self):
        p = Path(self.path.text().strip())
        self.found.clear()
        if not p.is_file():
            self.summary.setText("")
            self.b_build.setEnabled(False)
            return
        try:
            self.scan = citewrite.scan(self.db, p)
        except Exception as e:  # noqa: BLE001
            self.summary.setText(f"Cannot read: {e}")
            return
        for k in self.scan.keys:
            pp = self.scan.resolved.get(k)
            self.found.addItem(f"✓ [@{k}]  {pp.title[:70]} ({pp.year or 'n.d.'})" if pp else f"✗ [@{k}]  — not in library")
        self.summary.setText(f"{self.scan.n_citations} citation(s), {len(self.scan.keys)} distinct keys, "
                             f"{len(self.scan.unresolved)} unknown" + (" — unknown markers are left as they are." if self.scan.unresolved else "."))
        self.b_build.setEnabled(bool(self.scan.keys))

    def _build(self):
        p = Path(self.path.text().strip())
        try:
            out, sc = citewrite.build(self.db, p, self.style.currentData(), self.locale.currentText(), self.heading.text().strip() or "References")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Build", str(e))
            return
        self.db.set_setting("cite_style", self.style.currentData())
        QMessageBox.information(self, "Done", f"Written:\n{out}\n\n{len(sc.resolved)} references formatted in {self.style.currentText()}.")
        self.accept()

    def _export_bib(self):
        if not self.scan:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "BibTeX", str(Path(self.path.text()).with_suffix(".bib")), "BibTeX (*.bib)")
        if fn:
            Path(fn).write_text(citewrite.bib_subset(self.db, self.scan.keys), encoding="utf-8")
            self.summary.setText(f"Written {fn}")
