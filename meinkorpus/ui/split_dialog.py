"""Dialog: split a proceedings PDF into papers and import them."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel, QProgressDialog,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from meinkorpus.core.i18n import tr
from meinkorpus.core import library, proceedings, references
from meinkorpus.core.db import Database, Paper


class SplitDialog(QDialog):
    def __init__(self, db: Database, paper: Paper, parent=None):
        super().__init__(parent)
        self.db, self.paper = db, paper
        self.imported: list[int] = []
        self.setWindowTitle("Split proceedings PDF into papers")
        self.resize(820, 520)
        lay = QVBoxLayout(self)
        self.info = QLabel("Detecting paper boundaries…")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Import", "First page", "Last page", "Title (editable)", "How"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        lay.addWidget(self.table, 1)
        hint = QLabel("Untick a row to merge it into the previous paper. Edit the first page if a boundary is off by one "
                      "(the previous row's last page follows). Titles are re-detected from each part on import.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.keep_orig = QCheckBox("Keep the original proceedings record in the library (tagged 'proceedings')")
        self.keep_orig.setChecked(False)
        lay.addWidget(self.keep_orig)
        self.inherit = QCheckBox("Give the new papers the tags and collections of the proceedings record")
        self.inherit.setChecked(True)
        lay.addWidget(self.inherit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Split and import")
        bb.accepted.connect(self._go)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        QApplication.processEvents()
        self.parts = proceedings.detect(paper.abs_path)
        self._fill()

    def _fill(self):
        self.table.setRowCount(0)
        n_keep = sum(1 for p in self.parts if p.keep)
        src = "PDF bookmarks" if any(p.source == "outline" for p in self.parts) else "page heuristics (abstract / e-mails / reference list)"
        self.info.setText(f"<b>{self.paper.title[:80]}</b> — " + tr("{} pages, {} paper(s) detected via {}.").format(
            self.parts[-1].end + 1 if self.parts else 0, n_keep, tr(src)))
        for p in self.parts:
            r = self.table.rowCount()
            self.table.insertRow(r)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Checked if p.keep else Qt.Unchecked)
            self.table.setItem(r, 0, cb)
            sp = QSpinBox()
            sp.setRange(1, 99999)
            sp.setValue(p.start + 1)
            sp.valueChanged.connect(lambda v, row=r: self._start_changed(row, v))
            self.table.setCellWidget(r, 1, sp)
            self.table.setItem(r, 2, QTableWidgetItem(str(p.end + 1)))
            self.table.item(r, 2).setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 3, QTableWidgetItem(p.title[:150]))
            how = QTableWidgetItem(p.source if p.source != "heuristic" else f"heuristic (score {p.score})")
            how.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 4, how)

    def _start_changed(self, row: int, v: int):
        self.parts[row].start = v - 1
        if row > 0:
            self.parts[row - 1].end = v - 2
            self.table.item(row - 1, 2).setText(str(v - 1))
        for p in self.parts:
            p.pages = p.end - p.start + 1

    def _collect(self) -> list[proceedings.Part]:
        out: list[proceedings.Part] = []
        for r, p in enumerate(self.parts):
            p.keep = self.table.item(r, 0).checkState() == Qt.Checked
            p.title = self.table.item(r, 3).text().strip()
        merged: list[proceedings.Part] = []
        for p in self.parts:
            if p.keep or not merged:
                merged.append(proceedings.Part(p.start, p.end, p.title, p.authors, p.score, p.keep, p.source))
            else:
                merged[-1].end = p.end
                merged[-1].pages = merged[-1].end - merged[-1].start + 1
        return [m for m in merged if m.keep]

    def _go(self):
        parts = self._collect()
        if not parts:
            return
        tmp = Path(tempfile.mkdtemp(prefix="mk_split_"))
        dlg = QProgressDialog("Splitting…", "Cancel", 0, len(parts), self)
        dlg.setWindowModality(Qt.WindowModal)
        files = proceedings.split(self.paper.abs_path, parts, tmp)
        tags = list(self.paper.tags) if self.inherit.isChecked() else []
        lists = self.db.lists_of(self.paper.id) if (self.inherit.isChecked() and hasattr(self.db, "lists_of")) else []
        for i, (part, f) in enumerate(files):
            if dlg.wasCanceled():
                break
            dlg.setLabelText(part.title[:60])
            dlg.setValue(i)
            QApplication.processEvents()
            r = library.import_pdf(self.db, f, tags=tags or None)
            if r.paper_id and not r.skipped:
                if part.title and part.title != self.db.get_paper(r.paper_id).title and len(part.title) > 10:
                    # user-edited title wins over detection
                    self.db.update_paper(r.paper_id, title=part.title)
                for lid in lists:
                    self.db.add_to_list(lid, r.paper_id)
                self.imported.append(r.paper_id)
        dlg.setValue(len(files))
        if self.keep_orig.isChecked():
            self.db.set_tags(self.paper.id, sorted(set(self.paper.tags) | {"proceedings"}))
        else:
            library.remove_paper(self.db, self.paper.id)
        self.db.ensure_bibkeys()
        try:
            references.rematch(self.db)
        except Exception:  # noqa: BLE001
            pass
        self.accept()
