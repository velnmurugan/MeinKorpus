"""Custom export: which papers, what content, which format."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout,
)

from meinkorpus.core import cite, custom_export as ce
from meinkorpus.core.db import Database
from meinkorpus.ui.paper_picker import PaperPicker


class ExportDialog(QDialog):
    def __init__(self, db: Database, preselect: list[int], parent=None):
        super().__init__(parent)
        self.db = db
        self.written: Path | None = None
        self.setWindowTitle("Export")
        self.resize(1100, 720)
        lay = QHBoxLayout(self)

        # ---- left: papers
        left = QGroupBox("1 · Which papers")
        ll = QVBoxLayout(left)
        self.picker = PaperPicker(db, preselect)
        ll.addWidget(self.picker)
        lay.addWidget(left, 3)

        # ---- right: content, format, target
        right = QVBoxLayout()
        box = QGroupBox("2 · What to include")
        grid = QGridLayout(box)
        saved = set((db.get_setting("export_content", "") or "").split(",")) - {""}
        self.checks: dict[str, QCheckBox] = {}
        for i, (key, label, default) in enumerate(ce.CONTENT):
            cb = QCheckBox(label)
            cb.setChecked(key in saved if saved else default)
            self.checks[key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        row = QHBoxLayout()
        b_all = QPushButton("All")
        b_all.clicked.connect(lambda: [c.setChecked(True) for c in self.checks.values()])
        b_none = QPushButton("None")
        b_none.clicked.connect(lambda: [c.setChecked(False) for c in self.checks.values()])
        b_notes = QPushButton("Only my notes && highlights")
        b_notes.clicked.connect(lambda: [c.setChecked(k in ("biblio", "notes", "highlights", "comments", "summary")) for k, c in self.checks.items()])
        for b in (b_all, b_none, b_notes):
            row.addWidget(b)
        row.addStretch()
        grid.addLayout(row, (len(ce.CONTENT) + 1) // 2, 0, 1, 2)
        right.addWidget(box)

        box = QGroupBox("3 · Format")
        fl = QGridLayout(box)
        self.fmt = QComboBox()
        for key, label, _f in ce.FORMATS:
            self.fmt.addItem(label, key)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(db.get_setting("export_format", "md"))))
        self.fmt.currentIndexChanged.connect(self._fmt_changed)
        fl.addWidget(QLabel("File type"), 0, 0)
        fl.addWidget(self.fmt, 0, 1)
        self.group = QComboBox()
        for key, label in ce.GROUPS:
            self.group.addItem(label, key)
        self.group.setCurrentIndex(max(0, self.group.findData(db.get_setting("export_group", "none"))))
        fl.addWidget(QLabel("Order / grouping"), 1, 0)
        fl.addWidget(self.group, 1, 1)
        self.style = QComboBox()
        for sid, label in cite.styles():
            self.style.addItem(label, sid)
        self.style.setCurrentIndex(max(0, self.style.findData(db.get_setting("cite_style", "apa"))))
        fl.addWidget(QLabel("Citation style"), 2, 0)
        fl.addWidget(self.style, 2, 1)
        self.title = QLineEdit(db.get_setting("export_title", "") or "MeinKorpus export")
        fl.addWidget(QLabel("Document title"), 3, 0)
        fl.addWidget(self.title, 3, 1)
        right.addWidget(box)

        box = QGroupBox("4 · Save as")
        tl = QHBoxLayout(box)
        self.path = QLineEdit()
        b = QPushButton("Choose…")
        b.clicked.connect(self._choose)
        tl.addWidget(self.path, 1)
        tl.addWidget(b)
        right.addWidget(box)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        right.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_ok = bb.addButton("Export", QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self._export)
        bb.rejected.connect(self.reject)
        right.addWidget(bb)
        lay.addLayout(right, 2)
        self.picker.changed.connect(self._update)
        self._fmt_changed()

    def _fmt_changed(self, *_):
        fmt = self.fmt.currentData()
        refs_only = fmt in ("bib", "ris")
        for c in self.checks.values():
            c.setEnabled(not refs_only)
        self.group.setEnabled(fmt in ("md", "docx", "html", "txt"))
        self.title.setEnabled(fmt in ("md", "docx", "html", "txt"))
        self.style.setEnabled(not refs_only)
        self.path.clear()
        self._update()

    def _update(self, *_):
        n = len(self.picker.selected_ids())
        self.summary.setText(f"{n} paper(s) will be exported." if n else "Tick at least one paper on the left.")
        self.b_ok.setEnabled(n > 0)

    def _choose(self):
        fmt = self.fmt.currentData()
        if fmt == "md_folder":
            d = QFileDialog.getExistingDirectory(self, "Folder for the Markdown files")
            if d:
                self.path.setText(d)
            return
        filt = next(f for k, _l, f in ce.FORMATS if k == fmt)
        ext = filt.split("*")[-1].rstrip(")")
        fn, _ = QFileDialog.getSaveFileName(self, "Export", f"meinkorpus_export{ext}", filt)
        if fn:
            self.path.setText(fn if fn.lower().endswith(ext) else fn + ext)

    def _export(self):
        if not self.path.text().strip():
            self._choose()
            if not self.path.text().strip():
                return
        content = {k for k, c in self.checks.items() if c.isChecked()}
        ids = set(self.picker.selected_ids())
        papers = [p for p in self.db.list_papers() if p.id in ids]
        fmt = self.fmt.currentData()
        try:
            n = ce.export(self.db, papers, content, fmt, Path(self.path.text().strip()), self.group.currentData(),
                          self.style.currentData(), self.title.text().strip() or "MeinKorpus export")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Export", f"Could not export: {e}")
            return
        self.db.set_setting("export_content", ",".join(sorted(content)))
        self.db.set_setting("export_format", fmt)
        self.db.set_setting("export_group", self.group.currentData())
        self.db.set_setting("export_title", self.title.text().strip())
        self.written = Path(self.path.text().strip())
        QMessageBox.information(self, "Exported", f"{len(papers)} paper(s) → {self.written}" + (f"\n{n} files" if n > 1 else ""))
        self.accept()
