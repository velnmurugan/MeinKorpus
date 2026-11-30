"""Tag editor: chips for current tags, a line edit that completes the token being typed,
and a dropdown listing every existing tag with checkmarks (Zotero-style picker)."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, QStringListModel, Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QCompleter, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget,
)


class _TokenCompleter(QCompleter):
    """Completes only the last comma-separated token of the line edit."""

    def splitPath(self, path: str):
        return [path.split(",")[-1].strip()]

    def pathFromIndex(self, index):
        chosen = super().pathFromIndex(index)
        current = self.widget().text()
        head = current.rsplit(",", 1)[0] + ", " if "," in current else ""
        return head + chosen + ", "


class _Chip(QWidget):
    removed = Signal(str)

    def __init__(self, name: str, color: str, parent=None):
        super().__init__(parent)
        self.name = name
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 1, 4, 1)
        lay.setSpacing(4)
        lab = QLabel(name)
        x = QToolButton()
        x.setText("×")
        x.setAutoRaise(True)
        x.setCursor(Qt.PointingHandCursor)
        x.setToolTip(f"Remove tag '{name}'")
        x.clicked.connect(lambda: self.removed.emit(self.name))
        lay.addWidget(lab)
        lay.addWidget(x)
        c = QColor(color)
        self.setStyleSheet(f"background: rgba({c.red()},{c.green()},{c.blue()},0.28); border-radius: 10px;")


class _FlowRow(QWidget):
    """Simple wrapping row of chips."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = _FlowLayout(self)
        self.setLayout(self._lay)

    def clear(self):
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def add(self, w: QWidget):
        self._lay.addWidget(w)


class _FlowLayout(QLayout):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(4)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(0, 0, w, True)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._do(r.x(), r.y(), r.width(), False)

    def sizeHint(self):
        return QSize(200, self.heightForWidth(200))

    def minimumSize(self):
        return QSize(60, 0)

    def _do(self, x0, y0, width, test):
        x, y, row_h = x0, y0, 0
        sp = self.spacing()
        for it in self._items:
            s = it.sizeHint()
            if x + s.width() > x0 + width and row_h:
                x, y, row_h = x0, y + row_h + sp, 0
            if not test:
                it.setGeometry(QRect(x, y, s.width(), s.height()))
            x += s.width() + sp
            row_h = max(row_h, s.height())
        return y + row_h - y0


class TagEditor(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tags: list[str] = []
        self._known: list[tuple[str, str]] = []   # (name, color)

        self.chips = _FlowRow()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Add tag… (Enter; comma for several)")
        self.edit.setClearButtonEnabled(True)
        self._completer = _TokenCompleter(self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchContains)
        self._completer.setModel(QStringListModel([], self._completer))
        self.edit.setCompleter(self._completer)
        self.edit.returnPressed.connect(self._commit)
        self._completer.activated.connect(lambda _: self._commit())
        self.edit.editingFinished.connect(self._commit)

        self.pick = QToolButton()
        self.pick.setText("▾ Tags")
        self.pick.setToolTip("Choose from existing tags")
        self.pick.setPopupMode(QToolButton.InstantPopup)
        self.pick.setMenu(QMenu(self))
        self.pick.menu().aboutToShow.connect(self._fill_menu)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(self.pick)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addLayout(row)
        lay.addWidget(self.chips)

    # ---------------------------------------------------------------- api
    def set_known_tags(self, tags: list[tuple[str, str]]) -> None:
        self._known = tags
        self._completer.model().setStringList([n for n, _ in tags])

    def tags(self) -> list[str]:
        return list(self._tags)

    def set_tags(self, names: list[str]) -> None:
        self._tags = []
        for n in names:
            self._add_silent(n)
        self._render()

    # ------------------------------------------------------------ internal
    def _color(self, name: str) -> str:
        for n, c in self._known:
            if n.lower() == name.lower():
                return c
        return "#bbb"

    def _add_silent(self, name: str) -> bool:
        name = name.strip()
        if not name or any(t.lower() == name.lower() for t in self._tags):
            return False
        # reuse canonical casing of an existing tag
        for n, _ in self._known:
            if n.lower() == name.lower():
                name = n
                break
        self._tags.append(name)
        return True

    def _commit(self):
        text = self.edit.text()
        if not text.strip():
            return
        import re as _re
        added = any([self._add_silent(t) for t in _re.split(r"[;,]", text)])
        self.edit.clear()
        if added:
            self._render()
            self.changed.emit()

    def _remove(self, name: str):
        self._tags = [t for t in self._tags if t != name]
        self._render()
        self.changed.emit()

    def _render(self):
        self.chips.clear()
        for t in self._tags:
            chip = _Chip(t, self._color(t))
            chip.removed.connect(self._remove)
            self.chips.add(chip)
        self.chips.setVisible(bool(self._tags))
        self.chips.updateGeometry()

    def _fill_menu(self):
        m = self.pick.menu()
        m.clear()
        if not self._known:
            a = m.addAction("No tags yet — type one above")
            a.setEnabled(False)
            return
        for name, color in self._known:
            a = QAction(name, m, checkable=True, checked=any(t.lower() == name.lower() for t in self._tags))
            a.toggled.connect(lambda on, n=name: self._toggle(n, on))
            m.addAction(a)

    def _toggle(self, name: str, on: bool):
        if on:
            if self._add_silent(name):
                self._render()
                self.changed.emit()
        else:
            self._remove(name)
