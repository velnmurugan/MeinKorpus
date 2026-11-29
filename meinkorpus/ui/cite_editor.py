"""Markdown editor with @-citation completion and an optional rendered preview."""
from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QCompleter, QHBoxLayout, QLabel, QPlainTextEdit, QSplitter, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from meinkorpus.core import notes
from meinkorpus.core.db import Database


class CiteTextEdit(QPlainTextEdit):
    """Type '@' to get a popup of papers; Enter inserts [@bibkey]."""

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self._items: dict[str, str] = {}   # display -> key
        self._completer = QCompleter(self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchContains)
        self._completer.setMaxVisibleItems(12)
        self._completer.activated.connect(self._insert_completion)
        self._prefix_start = -1
        f = QFont()
        f.setPointSize(11)
        self.setFont(f)
        self.setTabStopDistance(28)

    def refresh_papers(self) -> None:
        self._items = {}
        for p in self.db.list_papers():
            if p.bibkey:
                self._items[f"{p.bibkey}  —  {p.title[:70]}"] = p.bibkey
        self._completer.setModel(QStringListModel(list(self._items), self._completer))

    def _current_prefix(self) -> str | None:
        cur = self.textCursor()
        pos = cur.position()
        block_text = cur.block().text()
        bpos = pos - cur.block().position()
        i = bpos - 1
        while i >= 0 and (block_text[i].isalnum() or block_text[i] in "_-:."):
            i -= 1
        if i >= 0 and block_text[i] == "@" and (i == 0 or not block_text[i - 1].isalnum()):
            self._prefix_start = cur.block().position() + i
            return block_text[i + 1:bpos]
        return None

    def keyPressEvent(self, e):
        if self._completer.popup().isVisible() and e.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Escape, Qt.Key_Tab):
            e.ignore()
            return
        super().keyPressEvent(e)
        prefix = self._current_prefix()
        if prefix is None:
            self._completer.popup().hide()
            return
        if not self._items:
            self.refresh_papers()
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            self._completer.popup().hide()
            return
        self._completer.popup().setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(520)
        self._completer.complete(rect)

    def _insert_completion(self, text: str) -> None:
        key = self._items.get(text)
        if not key or self._prefix_start < 0:
            return
        cur = self.textCursor()
        cur.setPosition(self._prefix_start)
        cur.setPosition(self.textCursor().position(), QTextCursor.KeepAnchor)
        # if the @ sits inside [...] already, insert bare key; else wrap
        before = self.document().toPlainText()[max(0, self._prefix_start - 1):self._prefix_start]
        cur.insertText(f"@{key}" if before == "[" else f"[@{key}]")
        self.setTextCursor(cur)
        self._prefix_start = -1

    def insert_at_cursor(self, text: str) -> None:
        cur = self.textCursor()
        if cur.positionInBlock() and not cur.block().text().endswith("\n"):
            cur.insertText("\n")
        cur.insertText(text)
        self.setTextCursor(cur)
        self.setFocus()

    def insert_citation(self, key: str) -> None:
        self.textCursor().insertText(f"[@{key}]")
        self.setFocus()


class MarkdownNotes(QWidget):
    """CiteTextEdit + preview toggle + autosave signal."""
    changed = Signal(str)

    def __init__(self, db: Database, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.db = db
        self.edit = CiteTextEdit(db)
        self.edit.setPlaceholderText(placeholder)
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(False)
        self.preview.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(700)
        self._timer.timeout.connect(self._emit)
        self._loading = False
        self.edit.textChanged.connect(lambda: None if self._loading else self._timer.start())
        self.edit.textChanged.connect(self._maybe_preview)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("")
        self.title.setObjectName("muted")
        head.addWidget(self.title, 1)
        self.btn_preview = QToolButton()
        self.btn_preview.setText("Preview")
        self.btn_preview.setCheckable(True)
        self.btn_preview.setToolTip("Show rendered Markdown with resolved citations (Ctrl+P)")
        self.btn_preview.setShortcut(QKeySequence("Ctrl+P"))
        self.btn_preview.toggled.connect(self._toggle_preview)
        head.addWidget(self.btn_preview)
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.edit)
        self.split.addWidget(self.preview)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(head)
        lay.addWidget(self.split, 1)

    def set_text(self, text: str) -> None:
        self._timer.stop()
        self._loading = True
        if self.edit.toPlainText() != text:
            self.edit.setPlainText(text)
        self._loading = False
        self._maybe_preview()

    def text(self) -> str:
        return self.edit.toPlainText()

    def flush(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._emit()

    def _emit(self):
        self.changed.emit(self.edit.toPlainText())

    def _toggle_preview(self, on: bool):
        self.preview.setVisible(on)
        if on:
            self.split.setSizes([1, 1])
            self._maybe_preview()

    def _maybe_preview(self):
        if self.btn_preview.isChecked():
            self.preview.setMarkdown(notes.resolve_citations(self.db, self.edit.toPlainText()))
