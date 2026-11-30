"""Review and apply corrected titles / authors / years (heuristics, optionally the local model)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from meinkorpus.core.i18n import tr
from meinkorpus.core import metafix
from meinkorpus.core.db import Database, Paper


_KEEP_ALIVE: list = []      # threads that were still busy when their dialog closed (they finish in the background)


class _Worker(QObject):
    found = Signal(int, dict)
    step = Signal(int, int, str)
    finished = Signal()

    def __init__(self, db_path, ids, client, model, force):
        super().__init__()
        self.db_path, self.ids, self.client, self.model, self.force = db_path, ids, client, model, force

    def run(self):
        db = Database(self.db_path)
        try:
            for i, pid in enumerate(self.ids):
                if QThread.currentThread().isInterruptionRequested():
                    break
                p = db.get_paper(pid)
                if not p:
                    continue
                self.step.emit(i, len(self.ids), p.title[:60])
                try:
                    ch = metafix.propose(db, p, self.client, self.model, self.force)
                except Exception:  # noqa: BLE001
                    ch = {}
                if ch:
                    self.found.emit(pid, ch)
        finally:
            db.close()
            self.finished.emit()


class MetaFixDialog(QDialog):
    def __init__(self, db: Database, papers: list[Paper], parent=None, whole_library: bool = False):
        super().__init__(parent)
        self.db, self.papers = db, papers
        self.applied = 0
        self._thread: QThread | None = None
        self.setWindowTitle("Fix details: title, authors, year")
        self.resize(1100, 640)
        lay = QVBoxLayout(self)
        n_bad = sum(1 for p in papers if metafix.problems(p))
        info = QLabel(tr("<b>{} paper(s)</b>, {} with details that look wrong (file-name titles, authors that are not "
                         "names, impossible years). The first page of each PDF is read again; nothing changes until you press Apply. "
                         "Proposed values can be edited in the table.").format(len(papers), n_bad))
        info.setWordWrap(True)
        lay.addWidget(info)
        row = QHBoxLayout()
        from meinkorpus.ai.config import AIConfig
        self.cfg = AIConfig.load(db)
        self.use_ai = QCheckBox(f"✨ Use the local AI model ({self.cfg.gen_model}) — slower (a few seconds per paper), handles difficult layouts")
        self.use_ai.setEnabled(self.cfg.enabled)
        self.use_ai.setChecked(self.cfg.enabled)
        if not self.cfg.enabled:
            self.use_ai.setText("Use the local AI model — enable it first in the AI tab (⚙)")
        self.only_bad = QCheckBox("Only papers that look wrong")
        self.only_bad.setChecked(whole_library and n_bad > 0)
        self.b_start = QPushButton("Find corrections")
        self.b_start.clicked.connect(self._start)
        row.addWidget(self.use_ai)
        row.addWidget(self.only_bad)
        row.addStretch()
        row.addWidget(self.b_start)
        lay.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Apply", "Field", "Current", "Proposed (editable)"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setWordWrap(True)
        lay.addWidget(self.table, 1)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        lay.addWidget(self.status)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_apply = bb.addButton("Apply ticked changes", QDialogButtonBox.AcceptRole)
        self.b_apply.setEnabled(False)
        all_btn = bb.addButton("Tick all", QDialogButtonBox.ActionRole)
        none_btn = bb.addButton("Untick all", QDialogButtonBox.ActionRole)
        all_btn.clicked.connect(lambda: self._tick(True))
        none_btn.clicked.connect(lambda: self._tick(False))
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _tick(self, on: bool):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.flags() & Qt.ItemIsUserCheckable:
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _start(self):
        ids = [p.id for p in self.papers if not self.only_bad.isChecked() or metafix.problems(p)]
        if not ids:
            self.status.setText("Nothing to check.")
            return
        client = None
        if self.use_ai.isChecked() and self.cfg.enabled:
            from meinkorpus.ui.ai_panel import make_client
            client = make_client(self.cfg)
        self.table.setRowCount(0)
        self.b_start.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, len(ids))
        self._release_thread()
        self._thread = QThread(self)
        self._worker = _Worker(self.db.path, ids, client, self.cfg.gen_model, force=False)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.found.connect(self._add)
        self._worker.step.connect(self._on_step)        # a bound method: runs in the GUI thread (a lambda would not)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._done)
        self._thread.start()

    def _on_step(self, i: int, n: int, title: str):
        self.bar.setValue(i)
        self.bar.setFormat(f"{i + 1}/{n}  {title}")

    def _add(self, pid: int, changes: dict):
        p = self.db.get_paper(pid)
        probs = metafix.problems(p) if p else []
        r = self.table.rowCount()
        self.table.insertRow(r)
        head = QTableWidgetItem(f"{p.title[:90]}" + (f"   — {', '.join(probs)}" if probs else ""))
        head.setFlags(Qt.ItemIsEnabled)
        head.setBackground(QColor("#eef2f7"))
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        self.table.setItem(r, 0, head)
        self.table.setSpan(r, 0, 1, 4)
        for field, (old, new) in changes.items():
            r = self.table.rowCount()
            self.table.insertRow(r)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            wrong = (field == "title" and metafix.title_problem(p.title)) or (field == "authors" and not metafix.plausible_authors(p.authors)) \
                or (field == "year" and metafix.year_problem(p.year)) or field == "venue"
            extends = field == "title" and str(new).lower().startswith(str(old).lower().rstrip("*∗ ")) and len(str(old)) > 15
            sure = wrong or extends or field == "year" or (field == "authors" and str(new).startswith(str(old).split(";")[0].strip()[:8] or "\0"))
            cb.setCheckState(Qt.Checked if sure else Qt.Unchecked)
            cb.setData(Qt.UserRole, (pid, field, old))
            self.table.setItem(r, 0, cb)
            fi = QTableWidgetItem(field)
            fi.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 1, fi)
            oi = QTableWidgetItem("" if old is None else str(old))
            oi.setFlags(Qt.ItemIsEnabled)
            oi.setForeground(QColor("#b71c1c" if wrong else "#555"))
            self.table.setItem(r, 2, oi)
            self.table.setItem(r, 3, QTableWidgetItem("" if new is None else str(new)))
        self.table.resizeRowsToContents()

    def _done(self):
        if self._thread is not None:
            self._thread.wait(3000)
        self.bar.hide()
        self.b_start.setEnabled(True)
        n = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 1))
        self.status.setText(f"{n} proposed change(s). Red = current value looks wrong. Untick what you do not want." if n
                            else "No corrections found." + ("" if self.use_ai.isChecked() else " Try again with the local AI model."))
        self.b_apply.setEnabled(n > 0)

    def _apply(self):
        per: dict[int, dict] = {}
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if not it or not self.table.item(r, 1) or it.checkState() != Qt.Checked:
                continue
            pid, field, old = it.data(Qt.UserRole)
            new = self.table.item(r, 3).text().strip()
            if field == "year":
                new = int(new) if new.isdigit() else None
            elif not new:
                continue
            per.setdefault(pid, {})[field] = (old, new)
        for pid, ch in per.items():
            metafix.apply(self.db, pid, ch)
        self.applied = len(per)
        self.accept()

    def _release_thread(self):
        """Never destroy a running thread (that crashes the application): let it finish on its own."""
        th = self._thread
        if th is None or not th.isRunning():
            return
        th.requestInterruption()
        for sig in (self._worker.found, self._worker.step):
            try:
                sig.disconnect()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._worker.finished.disconnect(self._done)
        except Exception:  # noqa: BLE001
            pass
        th.setParent(None)
        pair = (th, self._worker)
        _KEEP_ALIVE.append(pair)
        th.finished.connect(lambda: _KEEP_ALIVE.remove(pair) if pair in _KEEP_ALIVE else None)
        self._thread = None

    def done(self, r):
        self._release_thread()
        super().done(r)

    def closeEvent(self, e):
        self._release_thread()
        super().closeEvent(e)
