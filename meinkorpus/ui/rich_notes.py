"""Rich notes editor (Notion-like) that stores Markdown.

The document is edited as rich text (QTextDocument) and saved as Markdown via Qt's converter, so notes
stay portable: @-citations, exports, search and the chapter bundle keep working. Images pasted from the
clipboard are written to <library>/notes_images and referenced by path.
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from PySide6.QtCore import QMimeData, QStringListModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QColor, QFont, QImage, QKeySequence, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument,
    QTextImageFormat, QTextListFormat, QTextTableFormat,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QCompleter, QHBoxLayout, QInputDialog, QLabel, QMenu, QTextEdit, QToolBar, QToolButton,
    QVBoxLayout, QWidget,
)

from meinkorpus.core import paths
from meinkorpus.core.db import Database

_IMG_DIR = "notes_images"


class RichTextEdit(QTextEdit):
    """QTextEdit with Markdown in/out, image paste, @-citation completion, checkbox toggling."""

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setAcceptRichText(True)
        self.setTabStopDistance(28)
        f = QFont()
        f.setPointSize(11)
        self.setFont(f)
        self.document().setDefaultStyleSheet("h1{font-size:20px} h2{font-size:17px} h3{font-size:14px} code{background:#f1f3f4}")
        self._items: dict[str, str] = {}
        self._completer = QCompleter(self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchContains)
        self._completer.activated.connect(self._insert_completion)
        self._prefix_start = -1

    # ------------------------------------------------------------ markdown
    def set_markdown(self, md: str) -> None:
        self.document().setMarkdown(md or "", QTextDocument.MarkdownDialectGitHub)
        self.document().setModified(False)

    def markdown(self) -> str:
        md = self.document().toMarkdown(QTextDocument.MarkdownDialectGitHub)
        md = re.sub(r"^\| \|", "|", md, flags=re.M)          # Qt table-header quirk
        md = md.replace("\\[", "[").replace("\\]", "]")      # Qt escapes brackets in list items; citations need them plain
        return md.strip("\n") + ("\n" if md.strip() else "")

    # ------------------------------------------------------------- citing
    def refresh_papers(self) -> None:
        self._items = {f"{p.bibkey}  —  {p.title[:70]}": p.bibkey for p in self.db.list_papers() if p.bibkey}
        self._completer.setModel(QStringListModel(list(self._items), self._completer))

    def _current_prefix(self):
        cur = self.textCursor()
        text = cur.block().text()
        bpos = cur.positionInBlock()
        i = bpos - 1
        while i >= 0 and (text[i].isalnum() or text[i] in "_-:."):
            i -= 1
        if i >= 0 and text[i] == "@" and (i == 0 or not text[i - 1].isalnum()):
            self._prefix_start = cur.block().position() + i
            return text[i + 1:bpos]
        return None

    def keyPressEvent(self, e):
        if self._completer.popup().isVisible() and e.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Escape, Qt.Key_Tab):
            e.ignore()
            return
        # Markdown-style shortcuts at line start: "# ", "- ", "1. ", "[] "
        if e.key() == Qt.Key_Space and self._autoformat():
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

    def _autoformat(self) -> bool:
        cur = self.textCursor()
        text = cur.block().text()[:cur.positionInBlock()]
        m = {"#": 1, "##": 2, "###": 3}.get(text)
        if m:
            self._delete_line_start(len(text))
            self.set_heading(m)
            return True
        if text in ("-", "*"):
            self._delete_line_start(len(text))
            self.toggle_list(QTextListFormat.ListDisc)
            return True
        if text == "1.":
            self._delete_line_start(2)
            self.toggle_list(QTextListFormat.ListDecimal)
            return True
        if text in ("[]", "[ ]"):
            self._delete_line_start(len(text))
            self.toggle_list(QTextListFormat.ListDisc)
            self.textCursor().block().blockFormat()
            self.set_checklist()
            return True
        if text == ">":
            self._delete_line_start(1)
            self.set_quote()
            return True
        return False

    def _delete_line_start(self, n: int):
        cur = self.textCursor()
        for _ in range(n):
            cur.deletePreviousChar()
        self.setTextCursor(cur)

    def _insert_completion(self, text: str):
        key = self._items.get(text)
        if not key or self._prefix_start < 0:
            return
        cur = self.textCursor()
        cur.setPosition(self._prefix_start)
        cur.setPosition(self.textCursor().position(), QTextCursor.KeepAnchor)
        cur.insertText(f"[@{key}]")
        self.setTextCursor(cur)
        self._prefix_start = -1

    def insert_citation(self, key: str):
        self.textCursor().insertText(f"[@{key}]")
        self.setFocus()

    # ------------------------------------------------------------ formatting
    def _merge(self, fmt: QTextCharFormat):
        cur = self.textCursor()
        if not cur.hasSelection():
            cur.select(QTextCursor.WordUnderCursor)
        cur.mergeCharFormat(fmt)
        self.mergeCurrentCharFormat(fmt)

    def toggle_bold(self):
        f = QTextCharFormat()
        f.setFontWeight(QFont.Normal if self.fontWeight() > QFont.Normal else QFont.Bold)
        self._merge(f)

    def toggle_italic(self):
        f = QTextCharFormat()
        f.setFontItalic(not self.fontItalic())
        self._merge(f)

    def toggle_strike(self):
        f = QTextCharFormat()
        f.setFontStrikeOut(not self.currentCharFormat().fontStrikeOut())
        self._merge(f)

    def toggle_code(self):
        f = QTextCharFormat()
        on = self.currentCharFormat().fontFamilies() and "monospace" in [x.lower() for x in self.currentCharFormat().fontFamilies()]
        f.setFontFamilies(["sans-serif"] if on else ["monospace"])
        f.setBackground(QColor("transparent") if on else QColor("#f1f3f4"))
        self._merge(f)

    def set_mark(self, color: str | None):
        f = QTextCharFormat()
        f.setBackground(QColor(color) if color else QColor("transparent"))
        self._merge(f)

    def set_heading(self, level: int):
        cur = self.textCursor()
        bf = cur.blockFormat()
        bf.setHeadingLevel(level)
        cur.setBlockFormat(bf)
        cf = QTextCharFormat()
        cf.setFontWeight(QFont.Bold if level else QFont.Normal)
        size = {1: 20, 2: 17, 3: 14}.get(level, 11)
        cf.setFontPointSize(size)
        cur.select(QTextCursor.BlockUnderCursor)
        cur.mergeCharFormat(cf)
        self.setTextCursor(self.textCursor())

    def toggle_list(self, style):
        cur = self.textCursor()
        lst = cur.currentList()
        if lst and lst.format().style() == style:
            bf = cur.blockFormat()
            bf.setIndent(0)
            bf.setObjectIndex(-1)
            cur.setBlockFormat(bf)
            lst.remove(cur.block())
        else:
            cur.createList(style)

    def set_checklist(self):
        cur = self.textCursor()
        if not cur.currentList():
            cur.createList(QTextListFormat.ListDisc)
        bf = cur.blockFormat()
        bf.setMarker(QTextBlockFormat.MarkerType.Unchecked)
        cur.setBlockFormat(bf)

    def toggle_check(self):
        cur = self.textCursor()
        bf = cur.blockFormat()
        m = bf.marker()
        bf.setMarker(QTextBlockFormat.MarkerType.Checked if m != QTextBlockFormat.MarkerType.Checked else QTextBlockFormat.MarkerType.Unchecked)
        cur.setBlockFormat(bf)

    def set_quote(self):
        cur = self.textCursor()
        bf = cur.blockFormat()
        bf.setLeftMargin(0 if bf.leftMargin() else 24)
        bf.setProperty(QTextBlockFormat.BlockQuoteLevel, 0 if bf.property(QTextBlockFormat.BlockQuoteLevel) else 1)
        cur.setBlockFormat(bf)

    def insert_table(self, rows: int = 3, cols: int = 3):
        fmt = QTextTableFormat()
        fmt.setCellPadding(4)
        fmt.setCellSpacing(0)
        fmt.setBorder(0.5)
        fmt.setHeaderRowCount(1)
        self.textCursor().insertTable(rows, cols, fmt)

    def _fresh_block(self, cur: QTextCursor) -> None:
        """Start a new plain paragraph (outside any list / quote / heading)."""
        cur.movePosition(QTextCursor.EndOfBlock)
        plain_bf, plain_cf = QTextBlockFormat(), QTextCharFormat()
        plain_cf.setFontPointSize(11)
        if cur.block().text().strip() or cur.currentList() or cur.blockFormat().headingLevel():
            cur.insertBlock(plain_bf, plain_cf)
        else:
            cur.setBlockFormat(plain_bf)
            cur.setCharFormat(plain_cf)
        lst = cur.currentList()
        if lst:
            lst.remove(cur.block())
            cur.setBlockFormat(plain_bf)

    def insert_timestamp(self, heading: bool = True):
        now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        cur = self.textCursor()
        self._fresh_block(cur)
        self.setTextCursor(cur)
        if heading:
            self.set_heading(3)
            cur = self.textCursor()
            cur.insertText(now)
            plain_bf, plain_cf = QTextBlockFormat(), QTextCharFormat()
            plain_cf.setFontPointSize(11)
            plain_cf.setFontWeight(QFont.Normal)
            cur.insertBlock(plain_bf, plain_cf)
            self.setTextCursor(cur)
        else:
            cur.insertText(f"{now} — ")
        self.setFocus()

    def insert_quote_block(self, text: str, cite: str = ""):
        cur = self.textCursor()
        cur.movePosition(QTextCursor.End)
        self._fresh_block(cur)
        bf = QTextBlockFormat()
        bf.setLeftMargin(24)
        bf.setProperty(QTextBlockFormat.BlockQuoteLevel, 1)
        cur.setBlockFormat(bf)
        cur.insertText(f"“{text.strip()}” {cite}".strip())
        cur.insertBlock(QTextBlockFormat(), QTextCharFormat())
        self.setTextCursor(cur)

    def insert_markdown_at_end(self, md: str):
        """Append a Markdown fragment (e.g. an AI draft) as rich text."""
        cur = self.textCursor()
        cur.movePosition(QTextCursor.End)
        self._fresh_block(cur)
        frag = QTextDocument()
        frag.setMarkdown(md, QTextDocument.MarkdownDialectGitHub)
        from PySide6.QtGui import QTextDocumentFragment
        cur.insertFragment(QTextDocumentFragment(frag))
        self.setTextCursor(cur)
        self.setFocus()

    # ---------------------------------------------------------------- images
    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData):
        if source.hasImage():
            img = QImage(source.imageData())
            if not img.isNull():
                d = paths.library_dir() / _IMG_DIR
                d.mkdir(parents=True, exist_ok=True)
                name = f"img_{_dt.datetime.now():%Y%m%d_%H%M%S_%f}.png"
                path = d / name
                img.save(str(path), "PNG")
                fmt = QTextImageFormat()
                fmt.setName(path.as_posix())
                if img.width() > 700:
                    fmt.setWidth(700)
                    fmt.setHeight(int(img.height() * 700 / img.width()))
                self.textCursor().insertImage(fmt)
                return
        if source.hasUrls():
            for u in source.urls():
                p = Path(u.toLocalFile())
                if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
                    self.textCursor().insertImage(p.as_posix())
            return
        super().insertFromMimeData(source)

    def mouseDoubleClickEvent(self, e):
        # double-click on a checklist item toggles it
        cur = self.cursorForPosition(e.position().toPoint())
        bf = cur.blockFormat()
        if bf.marker() != QTextBlockFormat.MarkerType.NoMarker and e.position().x() < 40:
            self.setTextCursor(cur)
            self.toggle_check()
            return
        super().mouseDoubleClickEvent(e)


class RichNotes(QWidget):
    """Toolbar + RichTextEdit + autosave (emits Markdown)."""
    changed = Signal(str)

    def __init__(self, db: Database, parent=None, compact: bool = False):
        super().__init__(parent)
        self.db = db
        self.edit = RichTextEdit(db)
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(800)
        self._timer.timeout.connect(self._emit)
        self.edit.textChanged.connect(lambda: None if self._loading else self._timer.start())

        tb = QToolBar()
        tb.setIconSize(tb.iconSize() * 0.8)
        tb.setStyleSheet("QToolBar{spacing:2px;border:none} QToolButton{padding:2px 6px}")

        def act(text, slot, shortcut=None, tip=None, checkable=False):
            a = QAction(text, self, triggered=slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.setToolTip((tip or text) + (f"  ({shortcut})" if shortcut else ""))
            a.setCheckable(checkable)
            tb.addAction(a)
            return a

        self.blocks = QComboBox()
        for label, lvl in (("Text", 0), ("Heading 1", 1), ("Heading 2", 2), ("Heading 3", 3)):
            self.blocks.addItem(label, lvl)
        self.blocks.setToolTip("Block style (or type #, ##, ### + space)")
        self.blocks.activated.connect(lambda i: (self.edit.set_heading(self.blocks.itemData(i)), self.edit.setFocus()))
        tb.addWidget(self.blocks)
        act("B", self.edit.toggle_bold, "Ctrl+B", "Bold").setFont(QFont("", -1, QFont.Bold))
        act("I", self.edit.toggle_italic, "Ctrl+I", "Italic")
        act("S̶", self.edit.toggle_strike, None, "Strikethrough")
        act("<>", self.edit.toggle_code, "Ctrl+`", "Inline code")
        mark = QToolButton()
        mark.setText("🖍")
        mark.setToolTip("Text highlight colour")
        mark.setPopupMode(QToolButton.InstantPopup)
        mm = QMenu(mark)
        for name, c in (("Yellow", "#fff59d"), ("Green", "#c8e6c9"), ("Blue", "#bbdefb"), ("Pink", "#f8bbd0"), ("None", None)):
            mm.addAction(QAction(name, mm, triggered=lambda _, cc=c: self.edit.set_mark(cc)))
        mark.setMenu(mm)
        tb.addWidget(mark)
        tb.addSeparator()
        act("•", lambda: self.edit.toggle_list(QTextListFormat.ListDisc), "Ctrl+Shift+8", "Bullet list (or '- ' + space)")
        act("1.", lambda: self.edit.toggle_list(QTextListFormat.ListDecimal), "Ctrl+Shift+7", "Numbered list (or '1. ')")
        act("☑", self.edit.set_checklist, "Ctrl+Shift+9", "Checklist (double-click the box to tick; or '[] ' + space)")
        act("❝", self.edit.set_quote, "Ctrl+Shift+Q", "Quote block (or '> ' + space)")
        act("▦", self._table, None, "Insert table")
        act("🖼", self._image, None, "Insert image from file (or paste a screenshot with Ctrl+V)")
        tb.addSeparator()
        act("🕒 Entry", lambda: self.edit.insert_timestamp(True), "Ctrl+T", "New dated entry (heading with date and time)")
        act("@", self._cite, "Ctrl+Shift+@", "Cite a paper (or type @)")
        tb.addSeparator()
        act("Preview", self._preview, "Ctrl+P", "Show rendered Markdown with resolved citations in a window")
        self.status = QLabel("")
        self.status.setObjectName("muted")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(tb)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.status)
        self.edit.cursorPositionChanged.connect(self._sync_block_combo)

    # ------------------------------------------------------------------ api
    def set_markdown(self, md: str, meta: str = "") -> None:
        self._timer.stop()
        self._loading = True
        self.edit.refresh_papers()
        self.edit.set_markdown(md)
        self._loading = False
        self.status.setText(meta)

    def markdown(self) -> str:
        return self.edit.markdown()

    def flush(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._emit()

    def set_external(self, md: str) -> None:
        if self.markdown().strip() != (md or "").strip():
            pos = self.edit.textCursor().position()
            self._loading = True
            self.edit.set_markdown(md)
            self._loading = False
            cur = self.edit.textCursor()
            cur.setPosition(min(pos, self.edit.document().characterCount() - 1))
            self.edit.setTextCursor(cur)

    def _emit(self):
        self.changed.emit(self.markdown())
        self.status.setText(f"saved {_dt.datetime.now():%H:%M}")

    # ---------------------------------------------------------------- slots
    def _sync_block_combo(self):
        lvl = self.edit.textCursor().blockFormat().headingLevel()
        self.blocks.blockSignals(True)
        self.blocks.setCurrentIndex(max(0, self.blocks.findData(lvl)))
        self.blocks.blockSignals(False)

    def _table(self):
        r, ok = QInputDialog.getInt(self, "Table", "Rows:", 3, 1, 50)
        if not ok:
            return
        c, ok = QInputDialog.getInt(self, "Table", "Columns:", 3, 1, 12)
        if ok:
            self.edit.insert_table(r, c)

    def _image(self):
        from PySide6.QtWidgets import QFileDialog
        fn, _ = QFileDialog.getOpenFileName(self, "Insert image", "", "Images (*.png *.jpg *.jpeg *.gif *.bmp)")
        if fn:
            self.edit.textCursor().insertImage(Path(fn).as_posix())

    def _cite(self):
        from meinkorpus.ui.collection_pane import _PickPaperDialog
        dlg = _PickPaperDialog(self.db, self.db.list_papers(), self)
        from PySide6.QtWidgets import QDialog
        if dlg.exec() == QDialog.Accepted and dlg.key():
            self.edit.insert_citation(dlg.key())

    def _preview(self):
        from meinkorpus.core import notes
        from PySide6.QtWidgets import QDialog, QTextBrowser, QVBoxLayout as VL
        d = QDialog(self)
        d.setWindowTitle("Preview")
        d.resize(760, 640)
        tb = QTextBrowser()
        tb.setMarkdown(notes.resolve_citations(self.db, self.markdown()))
        VL(d).addWidget(tb)
        d.exec()
