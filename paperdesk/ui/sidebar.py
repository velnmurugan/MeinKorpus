"""Left navigation: Library (status filters), Tags, Reading lists."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox, QTreeWidget, QTreeWidgetItem

from paperdesk.core.db import STATUS_LABELS, Database

KIND, VALUE = Qt.UserRole, Qt.UserRole + 1


class Sidebar(QTreeWidget):
    """Emits selection_changed(kind, value):
         kind in {"all", "status", "tag", "list"}; value = status key / tag name / list id
    """
    selection_changed = Signal(str, object)
    data_changed = Signal()

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setMinimumWidth(190)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.currentItemChanged.connect(self._on_current)
        self.setAcceptDrops(True)
        self.refresh()

    # ---------------------------------------------------------------- build
    def refresh(self, keep: tuple[str, object] | None = None) -> None:
        cur = keep or self.current_selection()
        self.blockSignals(True)
        self.clear()
        counts = self.db.counts()

        lib = self._section("LIBRARY")
        self._leaf(lib, f"All papers ({counts.get('all', 0)})", "all", None)
        for key, label in STATUS_LABELS.items():
            self._leaf(lib, f"{label} ({counts.get(key, 0)})", "status", key)

        tags = self._section("TAGS")
        for t in self.db.all_tags():
            it = self._leaf(tags, f"{t['name']} ({t['n']})", "tag", t["name"])
            it.setForeground(0, QColor(t["color"]).darker(140))
            it.setData(0, Qt.UserRole + 2, t["id"])

        lists = self._section("READING LISTS")
        for l in self.db.all_lists():
            self._leaf(lists, f"{l['name']} ({l['n']})", "list", l["id"])

        self.expandAll()
        self.blockSignals(False)
        self._select(cur)

    def _section(self, title: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem(self, [title])
        it.setFlags(Qt.ItemIsEnabled)
        f = it.font(0)
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() - 1.5)
        it.setFont(0, f)
        it.setForeground(0, QColor("#888"))
        return it

    def _leaf(self, parent: QTreeWidgetItem, text: str, kind: str, value) -> QTreeWidgetItem:
        it = QTreeWidgetItem(parent, [text])
        it.setData(0, KIND, kind)
        it.setData(0, VALUE, value)
        return it

    def _select(self, sel: tuple[str, object] | None) -> None:
        kind, value = sel or ("all", None)
        for i in range(self.topLevelItemCount()):
            sec = self.topLevelItem(i)
            for j in range(sec.childCount()):
                it = sec.child(j)
                if it.data(0, KIND) == kind and it.data(0, VALUE) == value:
                    self.setCurrentItem(it)
                    return
        if self.topLevelItemCount() and self.topLevelItem(0).childCount():
            self.setCurrentItem(self.topLevelItem(0).child(0))

    def current_selection(self) -> tuple[str, object]:
        it = self.currentItem()
        if it and it.data(0, KIND):
            return it.data(0, KIND), it.data(0, VALUE)
        return "all", None

    def _on_current(self, cur, _prev):
        if cur and cur.data(0, KIND):
            self.selection_changed.emit(cur.data(0, KIND), cur.data(0, VALUE))

    # ------------------------------------------------------------- actions
    def new_list(self) -> None:
        name, ok = QInputDialog.getText(self, "New reading list", "Name:")
        if ok and name.strip():
            try:
                lid = self.db.create_list(name)
            except Exception:
                QMessageBox.warning(self, "Reading list", "A list with that name already exists.")
                return
            self.data_changed.emit()
            self.refresh(("list", lid))

    def _context_menu(self, pos):
        it = self.itemAt(pos)
        if not it:
            return
        kind, value = it.data(0, KIND), it.data(0, VALUE)
        menu = QMenu(self)
        if kind == "list":
            menu.addAction(QAction("Rename list…", self, triggered=lambda: self._rename_list(value)))
            menu.addAction(QAction("Delete list", self, triggered=lambda: self._delete_list(value, it.text(0))))
        elif kind == "tag":
            tid = it.data(0, Qt.UserRole + 2)
            menu.addAction(QAction("Rename tag…", self, triggered=lambda: self._rename_tag(tid, value)))
            menu.addAction(QAction("Delete tag", self, triggered=lambda: self._delete_tag(tid, value)))
        elif it.text(0) == "READING LISTS" or kind in ("all", "status"):
            menu.addAction(QAction("New reading list…", self, triggered=self.new_list))
        if menu.actions():
            menu.exec(self.viewport().mapToGlobal(pos))

    def _rename_list(self, lid):
        name, ok = QInputDialog.getText(self, "Rename list", "Name:")
        if ok and name.strip():
            self.db.rename_list(lid, name)
            self.data_changed.emit()
            self.refresh(("list", lid))

    def _delete_list(self, lid, label):
        if QMessageBox.question(self, "Delete list", f"Delete '{label}'? Papers stay in the library.") == QMessageBox.Yes:
            self.db.delete_list(lid)
            self.data_changed.emit()
            self.refresh(("all", None))

    def _rename_tag(self, tid, old):
        name, ok = QInputDialog.getText(self, "Rename tag", "Name:", text=old)
        if ok and name.strip():
            self.db.rename_tag(tid, name)
            self.data_changed.emit()
            self.refresh(("tag", name.strip()))

    def _delete_tag(self, tid, name):
        if QMessageBox.question(self, "Delete tag", f"Remove tag '{name}' from all papers?") == QMessageBox.Yes:
            self.db.delete_tag(tid)
            self.data_changed.emit()
            self.refresh(("all", None))
