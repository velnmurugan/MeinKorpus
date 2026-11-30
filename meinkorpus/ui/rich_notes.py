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
    QTextFrameFormat, QTextImageFormat, QTextLength, QTextListFormat, QTextTable, QTextTableFormat,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QCompleter, QHBoxLayout, QInputDialog, QLabel, QMenu, QTextEdit, QToolBar, QToolButton,
    QVBoxLayout, QWidget,
)

from meinkorpus.core import paths
from meinkorpus.core.db import Database

_IMG_DIR = "notes_images"
_TABLE_HINT = re.compile(r"\n?<!-- mk:tables ([\d.,;]*) -->\s*$")
_CITE_AT = re.compile(r"\[@([\w:.\-]+)(?:[^\]]*?p+\.?\s*(\d+))?[^\]]*\]")

def _fix_md_tables(md: str) -> str:
    """Qt writes empty table cells as '||', which Markdown readers (Qt's own included) no longer see as a table."""
    out = []
    for line in md.split("\n"):
        st = line.strip()
        if st.startswith("|") and st.endswith("|") and len(st) > 1:
            cells = st[1:-1].split("|")
            if all(re.fullmatch(r"[\s:\-]*", c) for c in cells) and any("-" in c for c in cells):
                cells = [c if "-" in c else "---" for c in cells]
            else:
                cells = [c if c.strip() else " " for c in cells]
            line = "|" + "|".join(cells) + "|"
        out.append(line)
    return "\n".join(out)


TEMPLATES = {
    "Paper summary (6 questions)": (
        "## Research question\n\n\n## Method and data\n\n\n## Key findings\n\n\n## Limitations\n\n\n"
        "## Relevance to my work\n\n\n## Open questions\n\n- [ ] \n"),
    "Critical reading (claim – evidence – warrant)": (
        "## Central claim\n\n\n## Evidence offered\n\n\n## Warrant: why would the evidence support the claim?\n\n\n"
        "## Weak points / alternative explanations\n\n\n## My position\n\n"),
    "Method card": (
        "| Aspect | Details |\n|---|---|\n| Design |  |\n| Sample / data |  |\n| Instruments |  |\n| Analysis |  |\n| Validity threats |  |\n"),
    "Comparison table": (
        "| Aspect | This paper | Other paper | Comment |\n|---|---|---|---|\n| Question |  |  |  |\n| Method |  |  |  |\n| Result |  |  |  |\n"),
    "Idea / meeting note": (
        "## Context\n\n\n## Idea\n\n\n## Next steps\n\n- [ ] \n- [ ] \n"),
    "Quotes to use": (
        "| Quote | Page | Where I will use it |\n|---|---|---|\n|  |  |  |\n|  |  |  |\n"),
}


class RichTextEdit(QTextEdit):
    cite_clicked = Signal(str, int)        # bibkey, page (1-based; 0 = none)   — Ctrl+click on a [@key, p. N] citation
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
        md = md or ""
        widths: list[list[float]] = []
        m = _TABLE_HINT.search(md)
        if m:
            md = md[:m.start()]
            for part in m.group(1).split(";"):
                try:
                    widths.append([float(x) for x in part.split(",") if x])
                except ValueError:
                    widths.append([])
        self.document().setMarkdown(md, QTextDocument.MarkdownDialectGitHub)
        self.style_tables(widths)
        self.document().setModified(False)

    def markdown(self) -> str:
        md = self.document().toMarkdown(QTextDocument.MarkdownDialectGitHub)
        md = re.sub(r"^\| \|", "|", md, flags=re.M)          # Qt table-header quirk
        md = md.replace("\\[", "[").replace("\\]", "]")      # Qt escapes brackets in list items; citations need them plain
        md = _fix_md_tables(md)
        md = md.strip("\n") + ("\n" if md.strip() else "")
        tables = self.tables()
        if tables and md:
            hint = ";".join(",".join(f"{w:.1f}" for w in self._col_widths(t)) for t in tables)
            md += f"\n<!-- mk:tables {hint} -->\n"        # column widths (Markdown itself cannot store them)
        return md

    # -------------------------------------------------------------- tables
    def tables(self) -> list[QTextTable]:
        out: list[QTextTable] = []

        def walk(frame):
            for f in frame.childFrames():
                if isinstance(f, QTextTable):
                    out.append(f)
                walk(f)
        walk(self.document().rootFrame())
        return out

    @staticmethod
    def _col_widths(t: QTextTable) -> list[float]:
        cons = t.format().columnWidthConstraints()
        n = t.columns()
        if len(cons) == n and all(c.type() == QTextLength.PercentageLength for c in cons):
            return [c.rawValue() for c in cons]
        return [100.0 / n] * n

    @staticmethod
    def _apply_table_format(t: QTextTable, widths: list[float] | None = None) -> None:
        n = t.columns()
        if not widths or len(widths) != n or sum(widths) <= 0:
            widths = [100.0 / n] * n
        tot = sum(widths)
        fmt = t.format()
        fmt.setBorder(1)
        fmt.setBorderBrush(QColor("#000000"))
        fmt.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
        fmt.setBorderCollapse(True)
        fmt.setCellPadding(5)
        fmt.setCellSpacing(0)
        fmt.setTopMargin(6)
        fmt.setBottomMargin(6)
        fmt.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        fmt.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, w * 100.0 / tot) for w in widths])
        fmt.setHeaderRowCount(1)
        t.setFormat(fmt)

    def style_tables(self, widths: list[list[float]] | None = None) -> None:
        """Black grid lines, full width, stored column widths — applied after loading Markdown."""
        for i, t in enumerate(self.tables()):
            cur = self._col_widths(t) if not widths else (widths[i] if i < len(widths) else None)
            self._apply_table_format(t, cur)

    def current_table(self) -> QTextTable | None:
        return self.textCursor().currentTable()

    def table_op(self, op: str) -> None:
        t = self.current_table()
        if not t:
            return
        cell = t.cellAt(self.textCursor())
        r, c = cell.row(), cell.column()
        widths = self._col_widths(t)
        cur = self.textCursor()
        cur.beginEditBlock()
        if op == "row_above":
            t.insertRows(r, 1)
        elif op == "row_below":
            t.insertRows(r + 1, 1)
        elif op == "col_left":
            t.insertColumns(c, 1)
            widths.insert(c, sum(widths) / len(widths))
        elif op == "col_right":
            t.insertColumns(c + 1, 1)
            widths.insert(c + 1, sum(widths) / len(widths))
        elif op == "del_row":
            if t.rows() > 1:
                t.removeRows(r, 1)
        elif op == "del_col":
            if t.columns() > 1:
                t.removeColumns(c, 1)
                widths.pop(c)
        elif op == "del_table":
            t.removeRows(0, t.rows())
            cur.endEditBlock()
            return
        elif op == "even":
            widths = [1.0] * t.columns()
        elif op in ("wider", "narrower"):
            delta = 5.0 if op == "wider" else -5.0
            tot = sum(widths)
            pct = [w * 100.0 / tot for w in widths]
            other = c + 1 if c + 1 < len(pct) else c - 1
            if other >= 0 and pct[c] + delta >= 5 and pct[other] - delta >= 5:
                pct[c] += delta
                pct[other] -= delta
            widths = pct
        self._apply_table_format(t, widths)
        cur.endEditBlock()

    def table_menu(self, parent=None) -> QMenu:
        m = QMenu("Table", parent or self)
        for label, op in (("Insert row above", "row_above"), ("Insert row below", "row_below"), ("Insert column left", "col_left"),
                          ("Insert column right", "col_right"), (None, None), ("Delete row", "del_row"), ("Delete column", "del_col"),
                          ("Delete table", "del_table"), (None, None), ("Column wider", "wider"), ("Column narrower", "narrower"),
                          ("Equal column widths", "even")):
            if label is None:
                m.addSeparator()
            else:
                m.addAction(QAction(label, m, triggered=lambda _=False, o=op: self.table_op(o)))
        return m

    def contextMenuEvent(self, e):
        cur = self.cursorForPosition(e.pos())
        m = self.createStandardContextMenu()
        if cur.currentTable():
            self.setTextCursor(cur)
            m.addSeparator()
            m.addMenu(self.table_menu(m))
        m.exec(e.globalPos())

    # column borders can be dragged with the mouse, as in a word processor
    def _boundary_at(self, pos):
        layout = self.document().documentLayout()
        dx, dy = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        for t in self.tables():
            rect = layout.frameBoundingRect(t)
            x, y = pos.x() + dx, pos.y() + dy
            if not (rect.top() <= y <= rect.bottom()):
                continue
            pct = self._col_widths(t)
            tot = sum(pct)
            acc = 0.0
            for k in range(len(pct) - 1):
                acc += pct[k]
                bx = rect.left() + rect.width() * acc / tot
                if abs(x - bx) <= 4:
                    return t, k, rect
        return None

    def mouseMoveEvent(self, e):
        drag = getattr(self, "_col_drag", None)
        if drag:
            t, k, rect = drag
            pct = self._col_widths(t)
            tot = sum(pct)
            pct = [p * 100.0 / tot for p in pct]
            left = sum(pct[:k])
            x = e.position().x() + self.horizontalScrollBar().value()
            new = (x - rect.left()) / max(1.0, rect.width()) * 100.0 - left
            pair = pct[k] + pct[k + 1]
            new = max(4.0, min(pair - 4.0, new))
            pct[k], pct[k + 1] = new, pair - new
            self._apply_table_format(t, pct)
            return
        self.viewport().setCursor(Qt.SplitHCursor if self._boundary_at(e.position().toPoint()) else Qt.IBeamCursor)
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            hit = self._boundary_at(e.position().toPoint())
            if hit:
                self._col_drag = hit
                self.textCursor().beginEditBlock()
                return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if getattr(self, "_col_drag", None):
            self._col_drag = None
            self.textCursor().endEditBlock()
            self.textChanged.emit()
            return
        if e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier:
            cur = self.cursorForPosition(e.position().toPoint())
            text, at = cur.block().text(), cur.positionInBlock()
            for m in _CITE_AT.finditer(text):
                if m.start() <= at <= m.end():
                    self.cite_clicked.emit(m.group(1), int(m.group(2)) if m.group(2) else 0)
                    return
        super().mouseReleaseEvent(e)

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
        cur = self.textCursor()
        if cur.currentTable():                      # no table inside a table: continue after it
            cur.movePosition(QTextCursor.End)
        self._fresh_block(cur)
        t = cur.insertTable(rows, cols)
        self._apply_table_format(t)
        self.setTextCursor(t.cellAt(0, 0).firstCursorPosition())
        after = QTextCursor(self.document())
        after.movePosition(QTextCursor.End)
        if after.currentTable():                    # always keep a paragraph below the table to continue writing
            after.insertBlock()
        self.setFocus()

    def _fresh_block(self, cur: QTextCursor) -> None:
        """Start a new plain paragraph (outside any list / quote / heading / table)."""
        t = cur.currentTable()
        if t is not None:                      # never write a new entry into a table cell: continue below the table
            pos = t.lastCursorPosition().position() + 1
            if pos >= self.document().characterCount():
                cur.movePosition(QTextCursor.End)
                cur.insertBlock()
            else:
                cur.setPosition(pos)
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
        self.style_tables()
        end = QTextCursor(self.document())
        end.movePosition(QTextCursor.End)
        if end.currentTable():
            end.insertBlock()
        self.setTextCursor(end)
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
        tbl = QToolButton()
        tbl.setText("▦ Table")
        tbl.setToolTip("Insert a table; inside a table: add / remove rows and columns, change widths (or drag a column border, or right-click)")
        tbl.setPopupMode(QToolButton.InstantPopup)
        tm = QMenu(tbl)
        tm.addAction(QAction("Insert table…", tm, triggered=self._table))
        tm.addSeparator()
        for a in self.edit.table_menu(tm).actions():
            tm.addAction(a)
        tbl.setMenu(tm)
        tb.addWidget(tbl)
        act("🖼", self._image, None, "Insert image from file (or paste a screenshot with Ctrl+V)")
        tb.addSeparator()
        act("🕒 Entry", lambda: self.edit.insert_timestamp(True), "Ctrl+T", "New dated entry (heading with date and time)")
        act("@", self._cite, "Ctrl+Shift+@", "Cite a paper (or type @)")
        tb.addSeparator()
        tpl = QToolButton()
        tpl.setText("Template")
        tpl.setToolTip("Insert a note structure: summary questions, critical reading, method card, comparison table …")
        tpl.setPopupMode(QToolButton.InstantPopup)
        tpm = QMenu(tpl)
        for name, md in TEMPLATES.items():
            tpm.addAction(QAction(name, tpm, triggered=lambda _=False, t=md: self.edit.insert_markdown_at_end(__import__('meinkorpus.core.i18n', fromlist=['tr_markdown']).tr_markdown(t))))
        tpl.setMenu(tpm)
        tb.addWidget(tpl)
        act("Preview", self._preview, "Ctrl+P", "Show rendered Markdown with resolved citations in a window")
        exp = QToolButton()
        exp.setText("Export")
        exp.setToolTip("Save these notes as Word, PDF, Markdown, HTML or text")
        exp.setPopupMode(QToolButton.InstantPopup)
        em = QMenu(exp)
        for label, fmt in (("Word (.docx)", "docx"), ("PDF (.pdf)", "pdf"), ("Markdown (.md)", "md"), ("HTML (.html)", "html"), ("Plain text (.txt)", "txt")):
            em.addAction(QAction(label, em, triggered=lambda _=False, f=fmt: self.export(f)))
        em.addSeparator()
        em.addAction(QAction("Copy all as Markdown", em, triggered=lambda: QApplication.clipboard().setText(self.clean_markdown())))
        exp.setMenu(em)
        tb.addWidget(exp)
        self.export_title = "Notes"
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
        if _TABLE_HINT.sub("", self.markdown()).strip() != _TABLE_HINT.sub("", md or "").strip():
            pos = self.edit.textCursor().position()
            self._loading = True
            self.edit.set_markdown(md)
            self._loading = False
            cur = self.edit.textCursor()
            cur.setPosition(min(pos, self.edit.document().characterCount() - 1))
            self.edit.setTextCursor(cur)

    def _emit(self):
        self.changed.emit(self.markdown())
        words = len(self.edit.toPlainText().split())
        self.status.setText(f"saved {_dt.datetime.now():%H:%M} · {words} words · Ctrl+click a [@key, p. N] citation to jump to the page")

    def clean_markdown(self) -> str:
        return _TABLE_HINT.sub("", self.markdown()).rstrip() + "\n"

    def export(self, fmt: str) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        name = re.sub(r"[^\w\- ]+", "", self.export_title)[:80].strip() or "notes"
        filt = {"docx": "Word (*.docx)", "pdf": "PDF (*.pdf)", "md": "Markdown (*.md)", "html": "HTML (*.html)", "txt": "Text (*.txt)"}[fmt]
        fn, _ = QFileDialog.getSaveFileName(self, "Export notes", f"{name}.{fmt}", filt)
        if not fn:
            return
        if not fn.lower().endswith("." + fmt):
            fn += "." + fmt
        try:
            if fmt == "md":
                Path(fn).write_text(f"# {self.export_title}\n\n" + self.clean_markdown(), encoding="utf-8")
            elif fmt == "txt":
                Path(fn).write_text(self.export_title + "\n\n" + self.edit.toPlainText(), encoding="utf-8")
            elif fmt == "html":
                Path(fn).write_text(self.edit.document().toHtml(), encoding="utf-8")
            elif fmt == "pdf":
                from PySide6.QtGui import QPageSize, QPdfWriter
                w = QPdfWriter(fn)
                w.setPageSize(QPageSize(QPageSize.A4))
                w.setTitle(self.export_title)
                doc = self.edit.document().clone(self)
                cur = QTextCursor(doc)
                cur.insertHtml(f"<h2>{self.export_title}</h2><br>")
                doc.print_(w)
            elif fmt == "docx":
                import docx
                from meinkorpus.core.custom_export import markdown_into_docx
                d = docx.Document()
                d.add_heading(self.export_title, 0)
                markdown_into_docx(d, self.clean_markdown())
                d.save(fn)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Export", f"Could not export: {e}")
            return
        self.status.setText(f"exported → {fn}")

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
        tb.setMarkdown(notes.resolve_citations(self.db, self.clean_markdown()))
        VL(d).addWidget(tb)
        d.exec()
