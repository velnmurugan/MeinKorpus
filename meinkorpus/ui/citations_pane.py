"""Citations workspace: cited works across the library (what you have / what you are missing),
and the parsed reference list of the selected paper."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSpinBox, QSplitter, QTabWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QApplication,
)

from meinkorpus.core import references
from meinkorpus.core.db import Database, Paper


class CitationsPane(QWidget):
    open_paper = Signal(int)
    data_changed = Signal()
    extract_requested = Signal()

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.stats = QLabel("")
        self.stats.setObjectName("muted")
        self.stats.setWordWrap(True)
        lay.addWidget(self.stats)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_works(), "Cited works (library-wide)")
        self.tabs.addTab(self._build_reflist(), "Reference list of this paper")
        lay.addWidget(self.tabs, 1)

    def _build_works(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Every work cited in the reference lists of your papers, ranked by how many of your papers cite it. "
                      "✓ = in your library. Hollow = you don't have it → right-click: add as reference, or search it in the table.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("filter title / author…")
        self.filter.textChanged.connect(self.reload)
        self.min_n = QSpinBox()
        self.min_n.setRange(1, 50)
        self.min_n.setValue(1)
        self.min_n.setPrefix("cited ≥ ")
        self.min_n.valueChanged.connect(self.reload)
        self.only_missing = QCheckBox("only missing")
        self.only_missing.toggled.connect(self.reload)
        run = QPushButton("Extract references (all papers)")
        run.clicked.connect(self.extract_requested.emit)
        row.addWidget(self.filter, 1)
        row.addWidget(self.min_n)
        row.addWidget(self.only_missing)
        row.addWidget(run)
        lay.addLayout(row)
        self.works = QTreeWidget()
        self.works.setHeaderLabels(["Cited by", "Work", "Year", "Venue", "In library"])
        self.works.setColumnWidth(0, 70)
        self.works.setColumnWidth(1, 460)
        self.works.setColumnWidth(2, 50)
        self.works.setColumnWidth(3, 200)
        self.works.setSortingEnabled(True)
        self.works.sortByColumn(0, Qt.DescendingOrder)
        self.works.setContextMenuPolicy(Qt.CustomContextMenu)
        self.works.customContextMenuRequested.connect(self._works_menu)
        self.works.itemDoubleClicked.connect(self._work_dbl)
        lay.addWidget(self.works, 1)
        return w

    def _build_reflist(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Parsed reference list of the selected paper (raw text in the tooltip). ✓ = reference is in your library.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.reflist = QTreeWidget()
        self.reflist.setHeaderLabels(["#", "Authors", "Year", "Title", "Venue", "Lib"])
        self.reflist.setColumnWidth(0, 36)
        self.reflist.setColumnWidth(1, 180)
        self.reflist.setColumnWidth(2, 50)
        self.reflist.setColumnWidth(3, 380)
        self.reflist.setColumnWidth(4, 200)
        self.reflist.itemDoubleClicked.connect(self._ref_dbl)
        self.reflist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.reflist.customContextMenuRequested.connect(self._ref_menu)
        lay.addWidget(self.reflist, 1)
        row = QHBoxLayout()
        btn = QPushButton("Extract references of this paper")
        btn.clicked.connect(self._extract_one)
        row.addWidget(btn)
        row.addStretch()
        lay.addLayout(row)
        return w

    # ----------------------------------------------------------------- data
    def set_paper(self, paper: Paper | None):
        self.paper = paper
        self._fill_reflist()

    def reload(self, *_):
        st = references.stats(self.db)
        self.stats.setText(f"{st['refs']} references parsed from {st['papers']} papers · {st['works']} distinct works · {st['matched']} point to papers in your library.")
        self.works.clear()
        q = self.filter.text().strip().lower()
        for w in references.cited_works(self.db, min_count=self.min_n.value(), only_missing=self.only_missing.isChecked()):
            text = f"{w['authors'][:60]} — {w['title'][:120]}"
            if q and q not in text.lower():
                continue
            it = QTreeWidgetItem([str(w["n"]), text, str(w["year"] or ""), (w["venue"] or "")[:60], "✓" if w["matched_id"] else ""])
            it.setData(0, Qt.UserRole, w)
            it.setTextAlignment(0, Qt.AlignCenter)
            if not w["matched_id"]:
                it.setForeground(1, QColor("#607d8b"))
            it.setToolTip(1, f"{w['title']}\n{w['authors']}\nDOI: {w['doi'] or '–'}\ncited by paper ids: {w['citing']}")
            self.works.addTopLevelItem(it)
        self._fill_reflist()

    def _fill_reflist(self):
        self.reflist.clear()
        if not self.paper:
            return
        for r in references.refs_of(self.db, self.paper.id):
            it = QTreeWidgetItem([str(r["idx"] + 1), r["authors"][:60], str(r["year"] or ""), r["title"][:120], (r["venue"] or "")[:60], "✓" if r["matched_id"] else ""])
            it.setData(0, Qt.UserRole, r)
            it.setToolTip(3, r["raw"])
            if r["matched_id"]:
                it.setForeground(3, QColor("#2e7d32"))
            self.reflist.addTopLevelItem(it)

    def _extract_one(self):
        if self.paper and self.paper.file_path:
            n = references.extract_for_paper(self.db, self.paper.id)
            self.reload()
            self.data_changed.emit()
            self.stats.setText(self.stats.text() + f"  (this paper: {n} references)")

    # --------------------------------------------------------------- actions
    def _works_menu(self, pos):
        it = self.works.itemAt(pos)
        if not it:
            return
        w = it.data(0, Qt.UserRole)
        m = QMenu(self)
        if w["matched_id"]:
            m.addAction(QAction("Open paper", self, triggered=lambda: self.open_paper.emit(w["matched_id"])))
        else:
            m.addAction(QAction("Add to library as reference (no PDF)", self, triggered=lambda: self._promote(w["work_key"])))
        m.addAction(QAction("Copy title", self, triggered=lambda: QApplication.clipboard().setText(w["title"])))
        if w["doi"]:
            m.addAction(QAction("Copy DOI", self, triggered=lambda: QApplication.clipboard().setText(w["doi"])))
        cit = m.addMenu("Cited by")
        for pid in w["citing"]:
            p = self.db.get_paper(pid)
            if p:
                cit.addAction(QAction(p.title[:70], self, triggered=lambda _, i=pid: self.open_paper.emit(i)))
        m.exec(self.works.viewport().mapToGlobal(pos))

    def _work_dbl(self, it, _col):
        w = it.data(0, Qt.UserRole)
        if w["matched_id"]:
            self.open_paper.emit(w["matched_id"])
        else:
            self._promote(w["work_key"])

    def _promote(self, key: str):
        pid = references.promote(self.db, key)
        if pid:
            self.reload()
            self.data_changed.emit()
            self.open_paper.emit(pid)

    def _ref_dbl(self, it, _col):
        r = it.data(0, Qt.UserRole)
        if r["matched_id"]:
            self.open_paper.emit(r["matched_id"])

    def _ref_menu(self, pos):
        it = self.reflist.itemAt(pos)
        if not it:
            return
        r = it.data(0, Qt.UserRole)
        m = QMenu(self)
        if r["matched_id"]:
            m.addAction(QAction("Open paper", self, triggered=lambda: self.open_paper.emit(r["matched_id"])))
        else:
            m.addAction(QAction("Add to library as reference (no PDF)", self, triggered=lambda: self._promote(r["work_key"])))
        m.addAction(QAction("Copy raw reference", self, triggered=lambda: QApplication.clipboard().setText(r["raw"])))
        m.exec(self.reflist.viewport().mapToGlobal(pos))
