"""Duplicate finder dialog: shows groups, lets the user pick the record to keep, merges the rest."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from meinkorpus.core import dupes
from meinkorpus.core.db import Database


class DupesDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.merged = 0
        self.setWindowTitle("Find duplicates")
        self.resize(820, 520)
        lay = QVBoxLayout(self)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Keep", "Title", "Authors", "Year", "PDF", "Notes/HL"])
        self.tree.setColumnWidth(0, 50)
        self.tree.setColumnWidth(1, 360)
        self.tree.setColumnWidth(2, 160)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.b_merge = QPushButton("Merge selected groups")
        self.b_merge.setToolTip("In each group the checked record is kept; tags, collections, notes, highlights, fields, links, questions and tasks of the others are moved into it, then they are deleted.")
        self.b_merge.clicked.connect(self._merge)
        rescan = QPushButton("Rescan")
        rescan.clicked.connect(self._scan)
        row.addWidget(self.b_merge)
        row.addWidget(rescan)
        row.addStretch()
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._scan()

    def _scan(self):
        self.tree.clear()
        groups = dupes.find_duplicates(self.db)
        self.info.setText(f"{len(groups)} probable duplicate group(s) — same DOI, same title, or very similar title with same first author or year. "
                          "Tick the record to keep in each group (default: the one with a PDF / oldest).")
        for g in groups:
            top = QTreeWidgetItem(self.tree, ["", f"{len(g)} records"])
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            top.setCheckState(0, Qt.Checked)
            top.setToolTip(0, "untick to skip this group")
            for i, p in enumerate(g):
                it = QTreeWidgetItem(top, ["", p.title[:100], p.authors[:40], str(p.year or ""), "yes" if p.file_path else "",
                                           f"{len(p.notes) + len(p.summary)} chars / {len(self.db.highlights_of(p.id))} hl"])
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if i == 0 else Qt.Unchecked)
                it.setData(0, Qt.UserRole, p.id)
            top.setExpanded(True)
        self.tree.itemChanged.connect(self._radio)

    def _radio(self, it, col):
        """Only one 'keep' per group."""
        if col != 0 or it.parent() is None or it.checkState(0) != Qt.Checked:
            return
        self.tree.blockSignals(True)
        par = it.parent()
        for j in range(par.childCount()):
            ch = par.child(j)
            if ch is not it:
                ch.setCheckState(0, Qt.Unchecked)
        self.tree.blockSignals(False)

    def _merge(self):
        plan = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.checkState(0) != Qt.Checked:
                continue
            keep, drop = None, []
            for j in range(top.childCount()):
                ch = top.child(j)
                (keep := ch.data(0, Qt.UserRole)) if ch.checkState(0) == Qt.Checked else drop.append(ch.data(0, Qt.UserRole))
            if keep and drop:
                plan.append((keep, drop))
        if not plan:
            return
        n = sum(len(d) for _k, d in plan)
        if QMessageBox.question(self, "Merge", f"Merge {len(plan)} group(s), deleting {n} duplicate record(s)? Their notes, tags, highlights etc. are moved to the kept record.") != QMessageBox.Yes:
            return
        for keep, drop in plan:
            dupes.merge(self.db, keep, drop)
            self.merged += len(drop)
        self.tree.itemChanged.disconnect(self._radio)
        self._scan()
