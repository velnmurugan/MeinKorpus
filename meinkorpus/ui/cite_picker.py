"""Citation picker: a small always-on-top window to cite from any other program.

Open it with Ctrl+Alt+C from anywhere (Windows; registered as a global hotkey) or from the Paper menu. Type to
search, Enter copies the citation to the clipboard in the chosen form and — on Windows — pastes it into the window
you came from. Forms: `[@key]` marker (recommended; Paper → "Build bibliography…" turns markers into formatted
citations + reference list later), formatted in-text citation, full reference, or the BibTeX key.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget,
)

from meinkorpus.core import cite, notes
from meinkorpus.core.db import Database

WM_HOTKEY = 0x0312
HOTKEY_ID = 0xA11C
MOD_ALT, MOD_CONTROL, MOD_SHIFT = 0x0001, 0x0002, 0x0004


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, cb):
        super().__init__()
        self.cb = cb

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                import ctypes
                from ctypes import wintypes
                msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self.cb()
                    return True, 0
            except Exception:  # noqa: BLE001
                pass
        return False, 0


def register_global_hotkey(cb) -> bool:
    """Ctrl+Alt+C system-wide (Windows only). Returns True when registered."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ok = ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_ALT, ord("C"))
        if not ok:
            return False
        flt = _HotkeyFilter(cb)
        QApplication.instance().installNativeEventFilter(flt)
        QApplication.instance()._mk_hotkey_filter = flt       # keep a reference
        return True
    except Exception:  # noqa: BLE001
        return False


def _paste_into_previous_window():
    """Windows: send Ctrl+V to the foreground window (after the picker has hidden itself)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        VK_CONTROL, VK_V, KEYUP = 0x11, 0x56, 0x0002
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        user32.keybd_event(VK_V, 0, KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYUP, 0)
    except Exception:  # noqa: BLE001
        pass


class CitePicker(QWidget):
    picked = Signal(str)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.db = db
        self.setWindowTitle("Cite — MeinKorpus")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("search title / author / year / key …   (Enter = copy & paste, Esc = close)")
        self.search.textChanged.connect(self._fill)
        self.search.returnPressed.connect(self._pick)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _: self._pick())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.form = QComboBox()
        self.form.addItem("[@key] marker (build bibliography later)", "marker")
        self.form.addItem("In-text citation, formatted", "intext")
        self.form.addItem("Full reference, formatted", "ref")
        self.form.addItem("BibTeX key only", "key")
        self.form.setCurrentIndex(int(db.get_setting("picker_form", "0") or 0))
        self.form.currentIndexChanged.connect(lambda i: db.set_setting("picker_form", str(i)))
        self.style = QComboBox()
        for sid, label in cite.styles():
            self.style.addItem(label, sid)
        cur = db.get_setting("cite_style", "apa")
        self.style.setCurrentIndex(max(0, self.style.findData(cur)))
        self.style.currentIndexChanged.connect(lambda i: db.set_setting("cite_style", self.style.itemData(i)))
        self.page = QLineEdit()
        self.page.setPlaceholderText("page(s)")
        self.page.setMaximumWidth(80)
        self.page.returnPressed.connect(self._pick)
        row.addWidget(self.form)
        row.addWidget(self.style)
        row.addWidget(QLabel("p."))
        row.addWidget(self.page)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.paste = QCheckBox("paste into previous window")
        self.paste.setChecked(sys.platform == "win32")
        self.paste.setEnabled(sys.platform == "win32")
        self.pin = QCheckBox("keep open")
        row2.addWidget(self.paste)
        row2.addWidget(self.pin)
        row2.addStretch()
        b = QPushButton("Copy")
        b.clicked.connect(self._pick)
        row2.addWidget(b)
        lay.addLayout(row2)
        self.status = QLabel("Ctrl+Alt+C opens this window from any program (Windows).")
        self.status.setObjectName("muted")
        lay.addWidget(self.status)
        QShortcut(QKeySequence("Esc"), self, self.hide)
        QShortcut(QKeySequence("Down"), self.search, lambda: (self.list.setFocus(), self.list.setCurrentRow(min(self.list.count() - 1, max(0, self.list.currentRow() + 1)))))
        self._fill("")

    def popup(self):
        self._fill(self.search.text())
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        self.search.selectAll()

    def _fill(self, q: str):
        self.list.clear()
        papers = self.db.list_papers(query=q.strip() or None)[:200]
        for p in papers:
            first = p.first_author.split(",")[0] if p.first_author else "?"
            it = QListWidgetItem(f"{first} ({p.year or 'n.d.'})  {p.title[:80]}    [@{p.bibkey}]")
            it.setData(Qt.UserRole, p.id)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def text_for(self, pid: int) -> str:
        p = self.db.get_paper(pid)
        if not p:
            return ""
        form = self.form.currentData()
        page = self.page.text().strip()
        if form == "key":
            return p.bibkey
        if form == "marker":
            return f"[@{p.bibkey}, p. {page}]" if page else f"[@{p.bibkey}]"
        style = self.style.currentData() or "apa"
        try:
            if form == "intext":
                return cite.html_to_text(cite.format_citation([p], style, page=page))
            return cite.html_to_text(cite.format_bibliography([p], style)[0][1])
        except Exception:  # noqa: BLE001
            return notes.short_cite(p) if form == "intext" else p.title

    def _pick(self):
        it = self.list.currentItem()
        if not it:
            return
        text = self.text_for(it.data(Qt.UserRole))
        if not text:
            return
        QApplication.clipboard().setText(text)
        self.picked.emit(text)
        self.status.setText(f"copied: {text[:90]}")
        self.page.clear()
        if not self.pin.isChecked():
            self.hide()
            if self.paste.isChecked():
                QTimer.singleShot(150, _paste_into_previous_window)
