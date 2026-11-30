"""Left navigation: Library (smart views), Tags, nested Reading lists (collections)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QDialog, QInputDialog, QMenu, QMessageBox, QTreeWidget, QTreeWidgetItem

from meinkorpus.core.db import STATUS_LABELS, Database

KIND, VALUE, EXTRA = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2


class Sidebar(QTreeWidget):
    """Emits selection_changed(kind, value):
         kind in {"all", "status", "no_pdf", "starred", "tag", "list"}
    """
    selection_changed = Signal(str, object)
    data_changed = Signal()
    papers_dropped = Signal(str, object, list)   # kind, value, [paper ids]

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
        self.setDropIndicatorShown(True)
        self.refresh()

    # ---------------------------------------------------------------- build
    def refresh(self, keep: tuple[str, object] | None = None) -> None:
        cur = keep or self.current_selection()
        expanded = self._expanded_lists()
        self.blockSignals(True)
        self.clear()
        c = self.db.counts()

        lib = self._section("LIBRARY")
        self._leaf(lib, f"All papers ({c.get('all', 0)})", "all", None)
        for key, label in STATUS_LABELS.items():
            self._leaf(lib, f"{label} ({c.get(key, 0)})", "status", key)
        self._leaf(lib, f"★ Favourites ({c.get('starred', 0)})", "starred", None)
        if c.get("no_pdf"):
            self._leaf(lib, f"Missing PDF ({c['no_pdf']})", "no_pdf", None)
        tc = self.db.task_counts()
        if tc["open"]:
            lab = f"☐ Tasks ({tc['open']}" + (f", {tc['overdue']} overdue" if tc["overdue"] else "") + ")"
            it = self._leaf(lib, lab, "tasks", None)
            if tc["overdue"]:
                it.setForeground(0, QColor("#c0392b"))
        due = self.db.due_count()
        it = self._leaf(lib, f"⟳ Review due ({due})", "review", None)
        it.setToolTip(0, "Self-test questions due today — click to start a review session")
        if due:
            it.setForeground(0, QColor("#c0392b"))

        tags = self._section("TAGS")
        quick = [q.lower() for q in self.db.quick_tags()]
        for t in self.db.all_tags():
            k = (quick.index(t["name"].lower()) + 1) if t["name"].lower() in quick else 0
            it = self._leaf(tags, (f"[{k}] " if k else "") + f"{t['name']} ({t['n']})", "tag", t["name"])
            it.setForeground(0, QColor(t["color"]).darker(140))
            it.setData(0, EXTRA, t["id"])

        from meinkorpus.core import smart
        sm = smart.all_lists(self.db)
        if sm:
            sec = self._section("SMART COLLECTIONS")
            for l in sm:
                it = self._leaf(sec, f"⚡ {l['name']} ({smart.count(self.db, l['rules'])})", "smart", l["id"])
                it.setToolTip(0, smart.describe(l["rules"]))

        lists = self._section("COLLECTIONS")
        rows = self.db.list_tree()
        by_parent: dict = {}
        for l in rows:
            by_parent.setdefault(l["parent_id"], []).append(l)
        items: dict[int, QTreeWidgetItem] = {}

        def add(parent_item, parent_id):
            for l in by_parent.get(parent_id, []):
                total = l["n"] + sum(x["n"] for x in rows if x["id"] in self.db.list_descendants(l["id"]) and x["id"] != l["id"])
                it = self._leaf(parent_item, f"{l['name']} ({total})", "list", l["id"])
                it.setFlags(it.flags() | Qt.ItemIsDropEnabled)
                items[l["id"]] = it
                add(it, l["id"])
                it.setExpanded(l["id"] in expanded or not expanded)
        add(lists, None)

        for i in range(self.topLevelItemCount()):
            self.topLevelItem(i).setExpanded(True)
        self.blockSignals(False)
        self._select(cur)

    def _expanded_lists(self) -> set[int]:
        out = set()
        def walk(it):
            for j in range(it.childCount()):
                ch = it.child(j)
                if ch.data(0, KIND) == "list" and ch.isExpanded():
                    out.add(ch.data(0, VALUE))
                walk(ch)
        for i in range(self.topLevelItemCount()):
            walk(self.topLevelItem(i))
        return out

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
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | (Qt.ItemIsDropEnabled if kind in ("tag", "list", "status") else Qt.NoItemFlags))
        return it

    def _iter_leaves(self):
        def walk(it):
            for j in range(it.childCount()):
                ch = it.child(j)
                if ch.data(0, KIND):
                    yield ch
                yield from walk(ch)
        for i in range(self.topLevelItemCount()):
            yield from walk(self.topLevelItem(i))

    def _select(self, sel: tuple[str, object] | None) -> None:
        kind, value = sel or ("all", None)
        for it in self._iter_leaves():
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

    # -------------------------------------------------------- drag & drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat("application/x-meinkorpus-ids"):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if it and it.data(0, KIND) in ("tag", "list", "status") and e.mimeData().hasFormat("application/x-meinkorpus-ids"):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if not it or not e.mimeData().hasFormat("application/x-meinkorpus-ids"):
            return
        ids = [int(x) for x in bytes(e.mimeData().data("application/x-meinkorpus-ids")).decode().split(",") if x]
        self.papers_dropped.emit(it.data(0, KIND), it.data(0, VALUE), ids)
        e.acceptProposedAction()

    # ------------------------------------------------------------- actions
    def new_list(self, parent_id: int | None = None) -> None:
        name, ok = QInputDialog.getText(self, "New collection", "Name:")
        if ok and name.strip():
            try:
                lid = self.db.create_list(name, parent_id=parent_id)
            except Exception:
                QMessageBox.warning(self, "Collection", "A collection with that name already exists.")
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
            menu.addAction(QAction("New sub-collection…", self, triggered=lambda: self.new_list(value)))
            menu.addAction(QAction("Rename…", self, triggered=lambda: self._rename_list(value)))
            mv = menu.addMenu("Move under")
            mv.addAction(QAction("(top level)", self, triggered=lambda: self._move_list(value, None)))
            for l in self.db.list_tree():
                if l["id"] != value and l["id"] not in self.db.list_descendants(value):
                    mv.addAction(QAction(l["name"], self, triggered=lambda _, t=l["id"]: self._move_list(value, t)))
            menu.addSeparator()
            menu.addAction(QAction("Delete collection", self, triggered=lambda: self._delete_list(value, it.text(0))))
        elif kind == "smart":
            menu.addAction(QAction("Edit rules…", self, triggered=lambda: self.edit_smart(value)))
            menu.addAction(QAction("Delete smart collection", self, triggered=lambda: self._delete_smart(value)))
        elif kind == "tag":
            tid = it.data(0, EXTRA)
            menu.addAction(QAction("Rename tag…", self, triggered=lambda: self._rename_tag(tid, value)))
            menu.addAction(QAction("Colour…", self, triggered=lambda: self._color_tag(tid)))
            qk = menu.addMenu("Number key (toggle on selected papers)")
            quick = self.db.quick_tags()
            for i in range(9):
                cur = quick[i] if i < len(quick) else ""
                a = QAction(f"{i + 1}" + (f"  — {cur}" if cur else ""), self, checkable=True, checked=cur.lower() == value.lower())
                a.triggered.connect(lambda _, n=i: self._assign_quick(n, value))
                qk.addAction(a)
            menu.addAction(QAction("Delete tag", self, triggered=lambda: self._delete_tag(tid, value)))
        else:
            menu.addAction(QAction("New collection…", self, triggered=lambda: self.new_list(None)))
        menu.exec(self.viewport().mapToGlobal(pos))

    def edit_smart(self, sid: int):
        from meinkorpus.core import smart
        from meinkorpus.ui.smart_dialog import SmartDialog
        l = smart.get(self.db, sid)
        if not l:
            return
        d = SmartDialog(self.db, l["name"], l["rules"], self)
        if d.exec() == QDialog.Accepted:
            smart.update(self.db, sid, d.name.text().strip(), d.rules())
            self.refresh(("smart", sid))
            self.data_changed.emit()

    def new_smart(self, rules: dict | None = None):
        from meinkorpus.core import smart
        from meinkorpus.ui.smart_dialog import SmartDialog
        d = SmartDialog(self.db, "", rules or {}, self)
        if d.exec() == QDialog.Accepted:
            sid = smart.add(self.db, d.name.text().strip(), d.rules())
            self.refresh(("smart", sid))
            self.data_changed.emit()
            self._select(("smart", sid))

    def _delete_smart(self, sid: int):
        from meinkorpus.core import smart
        smart.delete(self.db, sid)
        self.refresh(("all", None))
        self.data_changed.emit()

    def _move_list(self, lid, parent):
        self.db.set_list_parent(lid, parent)
        self.data_changed.emit()
        self.refresh(("list", lid))

    def _rename_list(self, lid):
        cur = next((l["name"] for l in self.db.all_lists() if l["id"] == lid), "")
        name, ok = QInputDialog.getText(self, "Rename collection", "Name:", text=cur)
        if ok and name.strip():
            self.db.rename_list(lid, name)
            self.data_changed.emit()
            self.refresh(("list", lid))

    def _delete_list(self, lid, label):
        if QMessageBox.question(self, "Delete collection", f"Delete '{label}' and its sub-collections? Papers stay in the library.") == QMessageBox.Yes:
            self.db.delete_list(lid)
            self.data_changed.emit()
            self.refresh(("all", None))

    def _color_tag(self, tid):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(parent=self, title="Tag colour")
        if c.isValid():
            self.db.set_tag_color(tid, c.name())
            self.refresh()
            self.data_changed.emit()

    def _assign_quick(self, slot: int, name: str):
        quick = self.db.quick_tags()
        quick = [q for q in quick if q.lower() != name.lower()]
        while len(quick) < 9:
            quick.append("")
        quick[slot] = name
        self.db.set_quick_tags(quick)
        self.data_changed.emit()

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
