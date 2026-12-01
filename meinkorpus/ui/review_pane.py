"""Review tab: PRISMA-style screening, search log, extraction, appraisal, flow diagram, second reviewer."""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from meinkorpus.core import review
from meinkorpus.core.i18n import tr
from meinkorpus.core.db import Database

STAGE_COLORS = {"identified": "#eceff1", "screened": "#e3f2fd", "fulltext": "#e8eaf6", "included": "#e8f5e9", "excluded": "#ffebee"}


class _ScreenWorker(QObject):
    done = Signal(int, str, str)       # paper id, verdict, reason
    finished = Signal()

    def __init__(self, db_path, client, cfg, items, question, inclusion, exclusion):
        super().__init__()
        self.db_path, self.client, self.cfg, self.items = db_path, client, cfg, items
        self.question, self.inclusion, self.exclusion = question, inclusion, exclusion

    def run(self):
        from meinkorpus.ai import tasks
        db = Database(self.db_path)
        try:
            for pid in self.items:
                if QThread.currentThread().isInterruptionRequested():
                    break
                p = db.get_paper(pid)
                if not p:
                    continue
                try:
                    res = tasks.screen(db, self.client, self.cfg, p, self.question, self.inclusion, self.exclusion)
                    v, r = tasks.parse_screen(res.text)
                except Exception as e:  # noqa: BLE001
                    v, r = "unsure", f"error: {e}"
                self.done.emit(pid, v, r)
        finally:
            db.close()
            self.finished.emit()


class ReviewPane(QWidget):
    open_paper = Signal(int)
    data_changed = Signal()

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.list_id: int | None = None
        self.proj: dict | None = None
        self._thread: QThread | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.header = QLabel("")
        self.header.setWordWrap(True)
        lay.addWidget(self.header)
        self.start_btn = QPushButton("Make this collection a review project")
        self.start_btn.clicked.connect(self._start)
        lay.addWidget(self.start_btn)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_screening(), "Screening")
        self.tabs.addTab(self._build_setup(), "Criteria && fields")
        self.tabs.addTab(self._build_searches(), "Search log")
        self.tabs.addTab(self._build_extraction(), "Extraction")
        self.tabs.addTab(self._build_appraisal(), "Appraisal")
        self.tabs.addTab(self._build_prisma(), "PRISMA")
        self.tabs.addTab(self._build_second(), "Second reviewer")
        self.tabs.currentChanged.connect(lambda _: self.reload())
        lay.addWidget(self.tabs, 1)
        self.load(None)

    # ================================================================ load
    def load(self, list_id: int | None):
        self.list_id = list_id
        self.proj = review.project_for_list(self.db, list_id) if list_id is not None else None
        has = self.proj is not None
        self.tabs.setVisible(has)
        self.start_btn.setVisible(list_id is not None and not has)
        if list_id is None:
            self.header.setText("Select a collection in the sidebar. A review project turns it into a PRISMA screening workflow.")
            return
        name = self.db.list_info(list_id)["name"]
        if not has:
            self.header.setText(f"<b>{name}</b> " + tr("is a normal collection. As a review project it gets screening stages, "
                                "exclusion reasons, a search log, extraction fields, quality appraisal and a PRISMA diagram."))
            return
        review.sync_papers(self.db, self.proj["id"])
        self.reload()

    def _start(self):
        if self.list_id is None:
            return
        q, ok = QInputDialog.getText(self, "Review project", "Review question (can be edited later):")
        if not ok:
            return
        review.create_project(self.db, self.list_id, q.strip())
        self.load(self.list_id)
        self.tabs.setCurrentIndex(1)

    def reload(self):
        if not self.proj:
            return
        self.proj = review.project_for_list(self.db, self.list_id)
        f = review.flow(self.db, self.proj["id"])
        name = self.db.list_info(self.list_id)["name"]
        self.header.setText(f"<b>Review: {name}</b> — {self.proj['question'][:100] or tr('no question set')}<br>"
                            "<span style='color:#607d8b'>" + tr("{} records · {} excluded at title/abstract · {} full text · {} included").format(
                                f.screened, f.excluded_ta, f.fulltext, f.included) + "</span>")
        i = self.tabs.currentIndex()
        (self._reload_screening, self._reload_setup, self._reload_searches, self._reload_extraction,
         self._reload_appraisal, self._reload_prisma, self._reload_second)[i]()

    # ================================================================ screening
    def _build_screening(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        top = QHBoxLayout()
        self.stage_filter = QComboBox()
        self.stage_filter.addItem("To screen (identified)", "identified")
        self.stage_filter.addItem("Title/abstract OK → full-text screening", "screened")
        self.stage_filter.addItem("Full text OK", "fulltext")
        self.stage_filter.addItem("Included", "included")
        self.stage_filter.addItem("Excluded", "excluded")
        self.stage_filter.addItem("All", "")
        self.stage_filter.currentIndexChanged.connect(lambda _: self._reload_screening())
        top.addWidget(self.stage_filter)
        self.b_ai = QPushButton("✨ AI: suggest for all in list")
        self.b_ai.setToolTip("Local model reads title + abstract against your criteria and proposes include / exclude / unsure with a reason. "
                             "Suggestions only — nothing is decided for you.")
        self.b_ai.clicked.connect(self._ai_screen)
        self.b_ai_stop = QPushButton("Stop")
        self.b_ai_stop.setEnabled(False)
        self.b_ai_stop.clicked.connect(self._ai_stop)
        top.addStretch()
        top.addWidget(self.b_ai)
        top.addWidget(self.b_ai_stop)
        lay.addLayout(top)
        split = QSplitter(Qt.Vertical)
        self.screen_list = QListWidget()
        self.screen_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.screen_list.currentItemChanged.connect(self._show_record)
        self.screen_list.itemDoubleClicked.connect(lambda it: self.open_paper.emit(it.data(Qt.UserRole)))
        split.addWidget(self.screen_list)
        self.record = QTextBrowser()
        self.record.setOpenLinks(False)
        split.addWidget(self.record)
        split.setSizes([300, 260])
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        self.b_inc = QPushButton("✓ Include → next stage  (I)")
        self.b_inc.clicked.connect(lambda: self._decide(True))
        self.reason = QComboBox()
        self.reason.setEditable(True)
        self.reason.setMinimumWidth(220)
        self.b_exc = QPushButton("✗ Exclude with reason  (E)")
        self.b_exc.clicked.connect(lambda: self._decide(False))
        self.b_reset = QToolButton()
        self.b_reset.setText("↺ reset")
        self.b_reset.clicked.connect(self._reset)
        self.note = QLineEdit()
        self.note.setPlaceholderText("note (optional)")
        row.addWidget(self.b_inc)
        row.addWidget(self.reason)
        row.addWidget(self.b_exc)
        row.addWidget(self.note, 1)
        row.addWidget(self.b_reset)
        lay.addLayout(row)
        hint = QLabel("Keys: I include, E exclude (reason from the box), N next, P previous, O open PDF. Select several rows to decide them together.")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        for key, fn in (("I", lambda: self._decide(True)), ("E", lambda: self._decide(False)),
                        ("N", lambda: self._step(1)), ("P", lambda: self._step(-1)),
                        ("O", lambda: self.open_paper.emit(self._current_pid()) if self._current_pid() else None)):
            sc = QShortcut(QKeySequence(key), w)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        return w

    def _reload_screening(self):
        if not self.proj:
            return
        self.reason.clear()
        self.reason.addItems(self.proj["exclusion"])
        stage = self.stage_filter.currentData() or None
        cur = self._current_pid()
        self.screen_list.clear()
        for r in review.rows(self.db, self.proj["id"], stage):
            ai = {"include": "🟢", "exclude": "🔴", "unsure": "🟡"}.get(r["ai_verdict"], "")
            sec = f"  2nd: {r['second']}" if r["second"] else ""
            tag = f"[{review.STAGE_LABELS[r['stage']]}" + (f": {r['reason']}" if r["stage"] == "excluded" and r["reason"] else "") + "]"
            it = QListWidgetItem(f"{ai} {r['year'] or 'n.d.'}  {r['title'][:95]}   {tag}{sec}")
            it.setData(Qt.UserRole, r["paper_id"])
            it.setBackground(QColor(STAGE_COLORS[r["stage"]]))
            if not r["file_path"]:
                it.setForeground(QColor("#777"))
            self.screen_list.addItem(it)
        if self.screen_list.count():
            idx = 0
            for i in range(self.screen_list.count()):
                if self.screen_list.item(i).data(Qt.UserRole) == cur:
                    idx = i
                    break
            self.screen_list.setCurrentRow(idx)
        else:
            self.record.setHtml(f"<p style='color:#888'>{tr('Nothing in this stage.')}</p>")

    def _current_pid(self) -> int | None:
        it = self.screen_list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _selected_pids(self) -> list[int]:
        return [it.data(Qt.UserRole) for it in self.screen_list.selectedItems()] or ([self._current_pid()] if self._current_pid() else [])

    def _show_record(self, it, _prev=None):
        if not it or not self.proj:
            return
        p = self.db.get_paper(it.data(Qt.UserRole))
        if not p:
            return
        r = next((x for x in review.rows(self.db, self.proj["id"]) if x["paper_id"] == p.id), None)
        crit = "".join(f"<li>{c}</li>" for c in self.proj["inclusion"]) or f"<li style='color:#888'>{tr('no inclusion criteria yet (Criteria & fields)')}</li>"
        ai = ""
        if r and r["ai_verdict"]:
            col = {"include": "#2e7d32", "exclude": "#c62828", "unsure": "#ef6c00"}[r["ai_verdict"]]
            ai = f"<p><b style='color:{col}'>✨ {tr('AI suggestion')}: {tr(r['ai_verdict'])}</b> — {r['ai_reason']} <span style='color:#888'>({tr('suggestion only')})</span></p>"
        dec = ""
        if r and r["decided_at"]:
            dec = f"<p style='color:#607d8b'>{tr('Decision')}: {tr(review.STAGE_LABELS[r['stage']])}" + (f" — {r['reason']}" if r["reason"] else "") + f" ({r['decided_at'][:16].replace('T', ' ')})" + (f"<br>{tr('Note')}: {r['note']}" if r["note"] else "") + "</p>"
        self.record.setHtml(
            f"<h3 style='margin:0'>{p.title}</h3><p style='color:#607d8b'>{p.authors} · {p.year or 'n.d.'} · {p.venue}</p>"
            f"{ai}{dec}<p>{(p.abstract or '<i>no abstract — open the PDF (O)</i>')}</p>"
            f"<p style='color:#607d8b'><b>{tr('Inclusion criteria')}</b></p><ul>{crit}</ul>")

    def _decide(self, include: bool):
        if not self.proj:
            return
        pids = self._selected_pids()
        if not pids:
            return
        reason = self.reason.currentText().strip()
        if not include and not reason:
            QMessageBox.information(self, "Reason", "Choose or type an exclusion reason first.")
            return
        row = self.screen_list.currentRow()
        for pid in pids:
            review.decide(self.db, self.proj["id"], pid, include, reason if not include else "", self.note.text().strip())
        self.note.clear()
        self._reload_screening()
        if self.screen_list.count():
            self.screen_list.setCurrentRow(min(row, self.screen_list.count() - 1))
        self.reload_header_only()

    def reload_header_only(self):
        f = review.flow(self.db, self.proj["id"])
        name = self.db.list_info(self.list_id)["name"]
        self.header.setText(f"<b>Review: {name}</b> — {self.proj['question'][:100] or tr('no question set')}<br>"
                            "<span style='color:#607d8b'>" + tr("{} records · {} excluded at title/abstract · {} full text · {} included").format(
                                f.screened, f.excluded_ta, f.fulltext, f.included) + "</span>")

    def _reset(self):
        for pid in self._selected_pids():
            review.reset(self.db, self.proj["id"], pid)
        self._reload_screening()
        self.reload_header_only()

    def _step(self, d: int):
        n = self.screen_list.count()
        if n:
            self.screen_list.setCurrentRow(max(0, min(n - 1, self.screen_list.currentRow() + d)))

    def _ai_screen(self):
        from meinkorpus.ai.config import AIConfig
        from meinkorpus.ui.ai_panel import make_client
        cfg = AIConfig.load(self.db)
        if not cfg.enabled:
            QMessageBox.information(self, "AI", "Enable the local AI first (AI tab → ⚙).")
            return
        pids = [self.screen_list.item(i).data(Qt.UserRole) for i in range(self.screen_list.count())]
        if not pids:
            return
        self.b_ai.setEnabled(False)
        self.b_ai_stop.setEnabled(True)
        self._thread = QThread(self)
        self._worker = _ScreenWorker(self.db.path, make_client(cfg), cfg, pids, self.proj["question"], self.proj["inclusion"], self.proj["exclusion"])
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._ai_one)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._ai_finished)
        self._thread.start()

    def _ai_finished(self):
        self.b_ai.setEnabled(True)
        self.b_ai_stop.setEnabled(False)
        self._reload_screening()

    def _ai_one(self, pid: int, verdict: str, reason: str):
        review.set_ai(self.db, self.proj["id"], pid, verdict, reason)
        for i in range(self.screen_list.count()):
            it = self.screen_list.item(i)
            if it.data(Qt.UserRole) == pid:
                t = it.text().lstrip("🟢🔴🟡 ")
                it.setText({"include": "🟢", "exclude": "🔴", "unsure": "🟡"}[verdict] + " " + t)
        if self._current_pid() == pid:
            self._show_record(self.screen_list.currentItem())

    def _ai_stop(self):
        if self._thread and self._thread.isRunning():
            self._thread.requestInterruption()

    # ================================================================ setup
    def _build_setup(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.q_edit = QLineEdit()
        form.addRow("Review question", self.q_edit)
        self.inc_edit = QPlainTextEdit()
        self.inc_edit.setPlaceholderText("one inclusion criterion per line, e.g.\nempirical study with learners\nLLM-based tutoring or feedback\npublished 2020 or later")
        form.addRow("Inclusion criteria", self.inc_edit)
        self.exc_edit = QPlainTextEdit()
        self.exc_edit.setPlaceholderText("one exclusion reason per line (these appear in the Exclude box and in the PRISMA diagram)")
        form.addRow("Exclusion reasons", self.exc_edit)
        self.fields_edit = QPlainTextEdit()
        self.fields_edit.setPlaceholderText("one extraction field per line (population, design, outcome …)")
        form.addRow("Extraction fields", self.fields_edit)
        self.app_edit = QPlainTextEdit()
        self.app_edit.setPlaceholderText("one appraisal item per line (scored no / partly / yes)")
        form.addRow("Appraisal items", self.app_edit)
        b = QPushButton("Save")
        b.clicked.connect(self._save_setup)
        form.addRow("", b)
        for e in (self.inc_edit, self.exc_edit, self.fields_edit, self.app_edit):
            e.setMaximumHeight(110)
        return w

    def _reload_setup(self):
        p = self.proj
        self.q_edit.setText(p["question"])
        self.inc_edit.setPlainText("\n".join(p["inclusion"]))
        self.exc_edit.setPlainText("\n".join(p["exclusion"]))
        self.fields_edit.setPlainText("\n".join(p["fields"]))
        self.app_edit.setPlainText("\n".join(p["appraisal"]))

    def _save_setup(self):
        lines = lambda e: [l.strip() for l in e.toPlainText().splitlines() if l.strip()]  # noqa: E731
        review.update_project(self.db, self.proj["id"], question=self.q_edit.text().strip(), inclusion=lines(self.inc_edit),
                              exclusion=lines(self.exc_edit), fields=lines(self.fields_edit), appraisal=lines(self.app_edit))
        self.reload()

    # ================================================================ searches
    def _build_searches(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        info = QLabel("Log every database search here (needed for the methods section and the PRISMA numbers). "
                      "Hits = results in the database, imported = records you added to this collection, duplicates = removed afterwards.")
        info.setWordWrap(True)
        info.setObjectName("muted")
        lay.addWidget(info)
        self.search_table = QTableWidget(0, 7)
        self.search_table.setHorizontalHeaderLabels(["Database", "Query", "Date", "Hits", "Imported", "Duplicates", "Note"])
        self.search_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.search_table.cellChanged.connect(self._search_cell)
        lay.addWidget(self.search_table, 1)
        row = QHBoxLayout()
        b = QPushButton("+ Add search")
        b.clicked.connect(self._add_search)
        d = QPushButton("Delete selected")
        d.clicked.connect(self._del_search)
        row.addWidget(b)
        row.addWidget(d)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _reload_searches(self):
        self.search_table.blockSignals(True)
        self.search_table.setRowCount(0)
        for s in review.searches(self.db, self.proj["id"]):
            r = self.search_table.rowCount()
            self.search_table.insertRow(r)
            for c, k in enumerate(["database", "query", "date", "hits", "imported", "duplicates", "note"]):
                it = QTableWidgetItem(str(s[k]))
                it.setData(Qt.UserRole, s["id"])
                self.search_table.setItem(r, c, it)
        self.search_table.blockSignals(False)

    def _add_search(self):
        review.add_search(self.db, self.proj["id"], database="", query="", date=_dt.date.today().isoformat(), hits=0, imported=0, duplicates=0)
        self._reload_searches()
        self.search_table.setCurrentCell(self.search_table.rowCount() - 1, 0)
        self.search_table.editItem(self.search_table.item(self.search_table.rowCount() - 1, 0))

    def _del_search(self):
        r = self.search_table.currentRow()
        if r >= 0:
            review.delete_search(self.db, self.search_table.item(r, 0).data(Qt.UserRole))
            self._reload_searches()

    def _search_cell(self, r, c):
        it = self.search_table.item(r, c)
        key = ["database", "query", "date", "hits", "imported", "duplicates", "note"][c]
        val = it.text().strip()
        if key in ("hits", "imported", "duplicates"):
            try:
                val = int(val or 0)
            except ValueError:
                val = 0
        review.update_search(self.db, it.data(Qt.UserRole), **{key: val})

    # ================================================================ extraction / appraisal
    def _build_extraction(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        info = QLabel("Data-extraction form for the included studies (fields from 'Criteria & fields'). Cells save as you type. "
                      "Export the matrix as .xlsx for co-authors and import their filled copy back.")
        info.setWordWrap(True)
        info.setObjectName("muted")
        lay.addWidget(info)
        self.ext_table = QTableWidget()
        self.ext_table.cellChanged.connect(self._ext_cell)
        lay.addWidget(self.ext_table, 1)
        row = QHBoxLayout()
        b = QPushButton("Export matrix (.xlsx)")
        b.clicked.connect(self._export_matrix)
        i = QPushButton("Import filled matrix (.xlsx)")
        i.clicked.connect(self._import_matrix)
        row.addWidget(b)
        row.addWidget(i)
        self.b_ai_ext = QPushButton("✨ Fill empty cells")
        self.b_ai_ext.setToolTip("The local model reads each included study and fills the EMPTY extraction cells, each with its page. "
                                 "Values start with ✨ until you have checked them.")
        self.b_ai_ext.clicked.connect(self._ai_extract)
        self.ext_status = QLabel("")
        self.ext_status.setObjectName("muted")
        row.addWidget(self.b_ai_ext)
        row.addWidget(self.ext_status, 1)
        lay.addLayout(row)
        return w

    def _ai_extract(self):
        if not self.proj or not self.proj["fields"]:
            self.ext_status.setText(tr("Define extraction fields first (Criteria & fields)."))
            return
        rs = [r for r in review.rows(self.db, self.proj["id"], "included")]
        if not rs:
            self.ext_status.setText(tr("(no included studies yet)"))
            return
        from meinkorpus.ui.job import JobRunner, ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        proj_id, fields = self.proj["id"], list(self.proj["fields"])
        ids = [r["paper_id"] for r in rs]
        if getattr(self, "_ext_runner", None) is None:
            self._ext_runner = JobRunner(self.db, self)

        def work(db, report, cancelled):
            from meinkorpus.ai import assist
            n = 0
            for i, pid in enumerate(ids):
                if cancelled():
                    break
                have = review.values(db, proj_id, "field")
                todo = [f for f in fields if not (have.get((pid, f)) or "").strip()]
                if not todo:
                    continue
                report(f"paper {i + 1}/{len(ids)}")
                try:
                    got = assist.fill_form(db, client, cfg, pid, todo)
                except Exception:  # noqa: BLE001
                    got = {}
                for f, v in got.items():
                    review.set_value(db, proj_id, pid, "field", f, v)
                    n += 1
            return n

        def done(n):
            self.b_ai_ext.setEnabled(True)
            self.ext_status.setText(tr("✨ {} cell(s) filled — check them against the paper.").format(n))
            if self.proj and self.proj["id"] == proj_id:
                self._reload_extraction()

        def failed(msg):
            self.b_ai_ext.setEnabled(True)
            self.ext_status.setText(tr("Failed: {}").format(msg))
        if self._ext_runner.start(work, done, self.ext_status.setText, failed):
            self.b_ai_ext.setEnabled(False)
            self.ext_status.setText(tr("✨ working…"))

    def _reload_extraction(self):
        self._fill_grid(self.ext_table, "field", self.proj["fields"], review.rows(self.db, self.proj["id"], "included"))

    def _fill_grid(self, table: QTableWidget, kind: str, names: list[str], rs: list[dict]):
        table.blockSignals(True)
        table.clear()
        table.setColumnCount(1 + len(names))
        table.setHorizontalHeaderLabels(["Study"] + names)
        table.setRowCount(len(rs))
        vals = review.values(self.db, self.proj["id"], kind)
        for r, row in enumerate(rs):
            first = row["authors"].split(";")[0].split(",")[0] if row["authors"] else "?"
            head = QTableWidgetItem(f"{first} ({row['year'] or 'n.d.'})")
            head.setToolTip(row["title"])
            head.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            head.setData(Qt.UserRole, row["paper_id"])
            table.setItem(r, 0, head)
            for c, name in enumerate(names, 1):
                it = QTableWidgetItem(vals.get((row["paper_id"], name), ""))
                it.setData(Qt.UserRole, row["paper_id"])
                it.setData(Qt.UserRole + 1, name)
                table.setItem(r, c, it)
        table.resizeColumnsToContents()
        table.blockSignals(False)
        if not rs:
            table.setRowCount(1)
            table.setItem(0, 0, QTableWidgetItem("(no included studies yet)" if kind == "field" else "(no studies past title/abstract yet)"))

    def _ext_cell(self, r, c):
        it = self.ext_table.item(r, c)
        if it and it.data(Qt.UserRole + 1):
            review.set_value(self.db, self.proj["id"], it.data(Qt.UserRole), "field", it.data(Qt.UserRole + 1), it.text())

    def _export_matrix(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Extraction matrix", "extraction_matrix.xlsx", "Excel (*.xlsx)")
        if not fn:
            return
        from openpyxl import Workbook
        head, rows_ = review.extraction_rows(self.db, self.proj["id"])
        wb = Workbook()
        ws = wb.active
        ws.title = "Extraction"
        ws.append(head)
        for r in rows_:
            ws.append(r)
        wb.save(fn)
        QMessageBox.information(self, "Exported", fn)

    def _import_matrix(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Filled matrix", "", "Excel (*.xlsx)")
        if not fn:
            return
        from openpyxl import load_workbook
        ws = load_workbook(fn, read_only=True).active
        rows_ = list(ws.iter_rows(values_only=True))
        if not rows_:
            return
        head = [str(h or "") for h in rows_[0]]
        n = 0
        for row in rows_[1:]:
            d = dict(zip(head, row))
            p = self.db.paper_by_bibkey(str(d.get("bibkey") or ""))
            if not p:
                continue
            for f in self.proj["fields"]:
                if f in d and d[f] not in (None, ""):
                    review.set_value(self.db, self.proj["id"], p.id, "field", f, str(d[f]))
                    n += 1
        self._reload_extraction()
        QMessageBox.information(self, "Imported", f"{n} cell(s) imported.")

    def _build_appraisal(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        info = QLabel("Quality appraisal: score each item 0 = no, 1 = partly, 2 = yes (type the number). Items come from 'Criteria & fields'.")
        info.setWordWrap(True)
        info.setObjectName("muted")
        lay.addWidget(info)
        self.app_table = QTableWidget()
        self.app_table.cellChanged.connect(self._app_cell)
        lay.addWidget(self.app_table, 1)
        self.app_summary = QLabel("")
        self.app_summary.setObjectName("muted")
        lay.addWidget(self.app_summary)
        return w

    def _reload_appraisal(self):
        rs = [r for r in review.rows(self.db, self.proj["id"]) if r["stage"] in ("screened", "fulltext", "included")]
        self._fill_grid(self.app_table, "appraisal", self.proj["appraisal"], rs)
        sc = review.appraisal_scores(self.db, self.proj["id"])
        self.app_summary.setText("  ·  ".join(f"{self.db.get_paper(pid).first_author.split(',')[0] if self.db.get_paper(pid).first_author else '?'}: {p}/{m}"
                                              for pid, (p, m) in sc.items() if m and any(r['paper_id'] == pid for r in rs)))

    def _app_cell(self, r, c):
        it = self.app_table.item(r, c)
        if it and it.data(Qt.UserRole + 1):
            v = it.text().strip()
            if v not in ("", "0", "1", "2"):
                it.setText("")
                v = ""
            review.set_value(self.db, self.proj["id"], it.data(Qt.UserRole), "appraisal", it.data(Qt.UserRole + 1), v)
            sc = review.appraisal_scores(self.db, self.proj["id"])
            self._reload_appraisal_summary(sc)

    def _reload_appraisal_summary(self, sc):
        self.app_summary.setText("  ·  ".join(f"{(self.db.get_paper(pid).first_author or '?').split(',')[0]}: {p}/{m}" for pid, (p, m) in sc.items() if m))

    # ================================================================ PRISMA
    def _build_prisma(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        self.prisma_view = QTextBrowser()
        lay.addWidget(self.prisma_view, 1)
        row = QHBoxLayout()
        b = QPushButton("Export diagram (.svg)")
        b.clicked.connect(self._export_svg)
        m = QPushButton("Copy methods text (Markdown)")
        m.clicked.connect(self._copy_methods)
        row.addWidget(b)
        row.addWidget(m)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _reload_prisma(self):
        f = review.flow(self.db, self.proj["id"])
        rows_ = "".join(f"<tr><td style='padding:2px 12px 2px 0'>{tr(k)}</td><td align='right'><b>{v}</b></td></tr>" for k, v in review.flow_table(f))
        self.prisma_view.setHtml(f"<h3>{tr('PRISMA flow')}</h3><table>{rows_}</table>"
                                 "<p style='color:#607d8b'>" + tr("Numbers come from the search log (identified, duplicates) and the screening decisions. "
                                 "'Records screened' = records in this collection. Export the diagram as SVG (opens in Word/LibreOffice/Inkscape).") + "</p>")

    def _export_svg(self):
        fn, _ = QFileDialog.getSaveFileName(self, "PRISMA diagram", "prisma_flow.svg", "SVG (*.svg)")
        if fn:
            name = self.db.list_info(self.list_id)["name"]
            Path(fn).write_text(review.prisma_svg(review.flow(self.db, self.proj["id"]), name), encoding="utf-8")
            QMessageBox.information(self, "Exported", fn)

    def _copy_methods(self):
        QApplication.clipboard().setText(review.methods_text(self.db, self.proj["id"], self.proj))
        self.prisma_view.append(f"<p style='color:#2e7d32'>{tr('Methods text copied to clipboard.')}</p>")

    # ================================================================ second reviewer
    def _build_second(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        info = QLabel("Dual screening: export the records as CSV, your colleague fills the 'decision' column (include / exclude) and "
                      "'reason', you import the file back. Agreement is reported as Cohen's κ; conflicts are listed for discussion.")
        info.setWordWrap(True)
        info.setObjectName("muted")
        lay.addWidget(info)
        row = QHBoxLayout()
        e = QPushButton("Export screening sheet (.csv)")
        e.clicked.connect(self._export_csv)
        i = QPushButton("Import colleague's decisions (.csv)")
        i.clicked.connect(self._import_csv)
        row.addWidget(e)
        row.addWidget(i)
        row.addStretch()
        lay.addLayout(row)
        self.second_view = QTextBrowser()
        lay.addWidget(self.second_view, 1)
        return w

    def _reload_second(self):
        a = review.agreement(self.db, self.proj["id"])
        if not a["n"]:
            self.second_view.setHtml(f"<p style='color:#888'>{tr('No second-reviewer decisions imported yet.')}</p>")
            return
        k = a["kappa"]
        qual = "almost perfect" if k >= 0.81 else "substantial" if k >= 0.61 else "moderate" if k >= 0.41 else "fair" if k >= 0.21 else "slight/poor"
        html = f"<h3>{tr('Agreement')}</h3><p>" + tr("{} of {} decisions agree").format(a['agree'], a['n']) + f" · Cohen's κ = <b>{k}</b> ({tr(qual)})</p>"
        if a["conflicts"]:
            html += f"<h4>{tr('Conflicts to resolve')}</h4><ul>" + "".join(
                f"<li>{r['title'][:90]} — {tr('you')}: <b>{tr('exclude' if r['stage'] == 'excluded' else 'include')}</b>"
                + (f" ({r['reason']})" if r['reason'] else "") + f", {tr('colleague')}: <b>{tr(r['second'])}</b>"
                + (f" ({r['second_reason']})" if r['second_reason'] else "") + "</li>" for r in a["conflicts"]) + "</ul>"
        self.second_view.setHtml(html)

    def _export_csv(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Screening sheet", "screening.csv", "CSV (*.csv)")
        if fn:
            Path(fn).write_text(review.export_screening_csv(self.db, self.proj["id"]), encoding="utf-8-sig")
            QMessageBox.information(self, "Exported", fn)

    def _import_csv(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Decisions", "", "CSV (*.csv)")
        if fn:
            res = review.import_second_csv(self.db, self.proj["id"], Path(fn).read_text(encoding="utf-8-sig", errors="replace"))
            self._reload_second()
            QMessageBox.information(self, "Imported", f"{res['imported']} decision(s) imported.")
