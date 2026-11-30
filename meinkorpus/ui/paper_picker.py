"""Choose papers with checkboxes: one by one, by collection or by tag. Used by the export dialog and the AI scope."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from meinkorpus.core import metafix
from meinkorpus.core.db import Database


class PaperPicker(QWidget):
    changed = Signal()

    def __init__(self, db: Database, preselect: list[int] | None = None, pdf_only: bool = False, parent=None):
        super().__init__(parent)
        self.db = db
        self.papers = [p for p in db.list_papers(order="p.title COLLATE NOCASE") if p.file_path or not pdf_only]
        self._checked: set[int] = set(preselect or [])
        self._busy = True

        # --- groups (collections, tags, status)
        self.groups = QTreeWidget()
        self.groups.setHeaderHidden(True)
        self.groups.itemChanged.connect(self._group_toggled)
        self._group_ids: dict[int, set[int]] = {}
        all_ids = {p.id for p in self.papers}

        def section(title):
            it = QTreeWidgetItem(self.groups, [title])
            it.setFlags(Qt.ItemIsEnabled)
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            return it

        def leaf(parent, label, ids):
            ids = set(ids) & all_ids
            it = QTreeWidgetItem(parent, [f"{label}  ({len(ids)})"])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked)
            self._group_ids[id(it)] = ids
            it.setData(0, Qt.UserRole, id(it))
            it.setDisabled(not ids)
            return it
        self._leaves: list[QTreeWidgetItem] = []
        sec = section("Everything")
        self._leaves.append(leaf(sec, "All papers", all_ids))
        lists = db.list_tree()
        if lists:
            sec = section("Collections")
            for l in lists:
                self._leaves.append(leaf(sec, ("    " * l.get("depth", 0)) + l["name"], [p.id for p in db.list_papers(list_id=l["id"])]))
        tags = db.all_tags()
        if tags:
            sec = section("Tags")
            for t in tags:
                self._leaves.append(leaf(sec, t["name"], [p.id for p in db.list_papers(tag=t["name"])]))
        from meinkorpus.core.db import STATUS_LABELS
        sec = section("Status")
        for k, v in STATUS_LABELS.items():
            self._leaves.append(leaf(sec, v, [p.id for p in self.papers if p.status == k]))
        self.groups.expandAll()

        # --- papers
        self.search = QLineEdit()
        self.search.setPlaceholderText("filter by title / author / year …")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill)
        self.list = QListWidget()
        self.list.itemChanged.connect(self._paper_toggled)
        self.count = QLabel("")
        self.count.setObjectName("muted")
        b_all = QPushButton("Tick shown")
        b_all.clicked.connect(lambda: self._set_shown(True))
        b_none = QPushButton("Untick shown")
        b_none.clicked.connect(lambda: self._set_shown(False))
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.search)
        rl.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.count, 1)
        row.addWidget(b_all)
        row.addWidget(b_none)
        rl.addLayout(row)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("Tick a collection, tag or status to add all its papers:"))
        ll.addWidget(self.groups, 1)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([260, 520])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self._busy = False
        self._fill()

    # ------------------------------------------------------------------ api
    def selected_ids(self) -> list[int]:
        return [p.id for p in self.papers if p.id in self._checked]

    def set_selected(self, ids: list[int]) -> None:
        self._checked = set(ids)
        self._fill()

    # ------------------------------------------------------------- internals
    def _label(self, p) -> str:
        return f"{metafix.short_authors(p.authors) or '—'} ({p.year or 'n.d.'})  {p.title[:110]}" + ("" if p.file_path else "   [no PDF]")

    def _fill(self, *_):
        q = self.search.text().strip().lower()
        self._busy = True
        self.list.clear()
        for p in self.papers:
            if q and q not in f"{p.title} {p.authors} {p.year} {' '.join(p.tags)}".lower():
                continue
            it = QListWidgetItem(self._label(p))
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p.id in self._checked else Qt.Unchecked)
            it.setData(Qt.UserRole, p.id)
            it.setToolTip(p.title)
            self.list.addItem(it)
        self._busy = False
        self._update()

    def _update(self):
        self.count.setText(f"{len(self._checked)} of {len(self.papers)} papers ticked")
        self._busy = True
        for it in self._leaves:
            ids = self._group_ids[it.data(0, Qt.UserRole)]
            if ids:
                it.setCheckState(0, Qt.Checked if ids <= self._checked else (Qt.PartiallyChecked if ids & self._checked else Qt.Unchecked))
        self._busy = False
        self.changed.emit()

    def _paper_toggled(self, it: QListWidgetItem):
        if self._busy:
            return
        pid = it.data(Qt.UserRole)
        (self._checked.add if it.checkState() == Qt.Checked else self._checked.discard)(pid)
        self._update()

    def _group_toggled(self, it: QTreeWidgetItem, _col: int):
        if self._busy or it.data(0, Qt.UserRole) is None:
            return
        ids = self._group_ids[it.data(0, Qt.UserRole)]
        if it.checkState(0) == Qt.Checked:
            self._checked |= ids
        elif it.checkState(0) == Qt.Unchecked:
            self._checked -= ids
        self._fill()

    def _set_shown(self, on: bool):
        ids = {self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())}
        self._checked = (self._checked | ids) if on else (self._checked - ids)
        self._fill()


class PaperPickerDialog(QDialog):
    def __init__(self, db: Database, title: str, preselect: list[int] | None = None, pdf_only: bool = False,
                 hint: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 600)
        lay = QVBoxLayout(self)
        if hint:
            h = QLabel(hint)
            h.setWordWrap(True)
            h.setObjectName("muted")
            lay.addWidget(h)
        self.picker = PaperPicker(db, preselect, pdf_only)
        lay.addWidget(self.picker, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def ids(self) -> list[int]:
        return self.picker.selected_ids()
