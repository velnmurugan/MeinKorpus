"""Windows for the small AI helpers: explain a selection, search by meaning, tag suggestions."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QScrollArea, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from meinkorpus.core import metafix
from meinkorpus.core.db import Database
from meinkorpus.core.i18n import tr
from meinkorpus.ui.job import JobRunner, ai_client
from meinkorpus.ui.tools import AI_NOTE, _AIToolDialog


class ExplainPopup(QDialog):
    """Result of ✨ Explain / Simplify / Translate for a passage selected in the reader."""
    save_comment = Signal(str)      # store the selection as a highlight with this comment
    to_notes = Signal(str)          # insert into the paper's notes

    TITLES = {"explain": "✨ Explanation", "simplify": "✨ In plain language", "de": "✨ German translation", "en": "✨ English translation"}

    def __init__(self, db: Database, passage: str, mode: str, title: str, parent=None):
        super().__init__(parent)
        self.db, self.passage, self.mode = db, passage, mode
        self.setWindowTitle(self.TITLES.get(mode, "✨"))
        self.setWindowFlag(Qt.Tool, True)
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        src = QLabel("“" + " ".join(passage.split())[:320] + ("…" if len(passage) > 320 else "") + "”")
        src.setWordWrap(True)
        src.setObjectName("muted")
        lay.addWidget(src)
        self.out = QTextBrowser()
        lay.addWidget(self.out, 1)
        self.status = QLabel("✨ working…")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.b_copy = QPushButton("Copy")
        self.b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text))
        self.b_hl = QPushButton("Save as comment on a highlight")
        self.b_hl.setToolTip("Highlights the selected passage and stores this text as its comment (marked ✨)")
        self.b_hl.clicked.connect(lambda: (self.save_comment.emit("✨ " + self.text), self.close()))
        self.b_notes = QPushButton("Insert into notes")
        self.b_notes.clicked.connect(lambda: (self.to_notes.emit(self.text), self.close()))
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.close)
        for b in (self.b_copy, self.b_hl, self.b_notes):
            b.setEnabled(False)
            row.addWidget(b)
        row.addStretch()
        row.addWidget(b_close)
        lay.addLayout(row)
        self.text = ""
        self.runner = JobRunner(db, self)
        client, cfg = ai_client(db, self)
        if client is None:
            self.status.setText("")
            return

        def work(_db, _report, _cancelled):
            from meinkorpus.ai import assist
            return assist.explain(client, cfg, passage, mode, title)
        self.runner.start(work, self._done, None, self._failed)

    def _done(self, text: str):
        self.text = (text or "").strip()
        self.out.setMarkdown(self.text)
        self.status.setText(AI_NOTE)
        for b in (self.b_copy, self.b_hl, self.b_notes):
            b.setEnabled(bool(self.text))

    def _failed(self, msg: str):
        self.status.setText(tr("Failed: {}").format(msg))

    def closeEvent(self, e):
        self.runner.abandon()
        super().closeEvent(e)


class SearchDialog(_AIToolDialog):
    """Search by meaning: papers (title + abstract) and passages (for papers that have a passage index)."""
    open_paper = Signal(int)

    def __init__(self, db: Database, query: str = "", parent=None):
        super().__init__(db, "✨ Search by meaning", parent)
        intro = QLabel("Describe what you are looking for in your own words, in English or German. Papers are ranked by how close "
                       "their title and abstract are in meaning; passages come from the papers that already have a passage index.")
        intro.setWordWrap(True)
        self.lay.addWidget(intro)
        row = QHBoxLayout()
        self.q = QLineEdit(query)
        self.q.setPlaceholderText("e.g.  studies that measure whether RAG answers stay faithful to the source")
        self.q.returnPressed.connect(self._run)
        self.b_run.setText("✨ Search")
        self.b_run.clicked.connect(self._run)
        row.addWidget(self.q, 1)
        row.addWidget(self.b_run)
        row.addWidget(self.b_stop)
        self.lay.addLayout(row)
        self.lay.addWidget(self.progress)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Paper / passage", "Match", "Page"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 70)
        self.tree.setColumnWidth(2, 60)
        self.tree.setWordWrap(True)
        self.tree.itemDoubleClicked.connect(self._open)
        self.lay.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.b_index = QPushButton("✨ Index all papers for passage search")
        self.b_index.setToolTip("Reads every PDF once so that passages of all papers can be found (a few seconds per paper, one time)")
        self.b_index.clicked.connect(self._index_all)
        note = QLabel("Double-click opens the paper or the page.")
        note.setObjectName("muted")
        foot.addWidget(note, 1)
        foot.addWidget(self.b_index)
        self.lay.addLayout(foot)
        if query.strip():
            self._run()

    def _run(self):
        q = self.q.text().strip()
        if not q:
            return
        from meinkorpus.ai import assist
        self._mode = "search"
        self._begin(lambda db, client, cfg, rep, canc: assist.semantic_search(db, client, cfg, q, rep))

    def _index_all(self):
        ids = [p.id for p in self.db.list_papers(has_pdf=True)]
        if not ids:
            return
        from meinkorpus.ai import index
        self._mode = "index"

        def work(db, client, cfg, rep, canc):
            n = 0
            for i, pid in enumerate(ids):
                if canc():
                    break
                if not index.is_indexed(db, pid, cfg.embed_model):
                    rep(f"paper {i + 1}/{len(ids)}")
                    try:
                        index.index_paper(db, client, pid, cfg.embed_model)
                        n += 1
                    except Exception:  # noqa: BLE001
                        pass
            return n
        self._begin(work)

    def _done(self, res):
        if getattr(self, "_mode", "") == "index":
            self.progress.setText(tr("✨ done."))
            if self.q.text().strip():
                self._finished()
                self._run()
            return
        self.tree.clear()
        papers = {p.id: p for p in self.db.list_papers()}
        top = QTreeWidgetItem(self.tree, [tr("Papers (by title and abstract)"), "", ""])
        best = res["papers"][0][1] if res["papers"] else 1.0
        for pid, score in res["papers"]:
            p = papers.get(pid)
            if not p or score < max(0.15, best * 0.55):
                continue
            it = QTreeWidgetItem(top, [f"{metafix.short_authors(p.authors) or '—'} ({p.year or 'n.d.'})  {p.title}", f"{score:.2f}", ""])
            it.setData(0, Qt.UserRole, ("paper", pid, 0))
        sec = QTreeWidgetItem(self.tree, [tr("Passages"), "", ""])
        for c in res["passages"]:
            p = papers.get(c.paper_id)
            if not p:
                continue
            it = QTreeWidgetItem(sec, [f"{metafix.short_authors(p.authors) or '—'} ({p.year or 'n.d.'}):  “{' '.join(c.text.split())[:330]}…”", "", str(c.page + 1)])
            it.setData(0, Qt.UserRole, ("page", c.paper_id, c.page))
            it.setToolTip(0, p.title)
        for g in (top, sec):
            f = g.font(0)
            f.setBold(True)
            g.setFont(0, f)
            g.setBackground(0, QColor("#eef2f7"))
            g.setExpanded(True)
        n_pdf = len(self.db.list_papers(has_pdf=True))
        self.progress.setText(tr("✨ {} paper(s), {} passage(s). Passage index: {} of {} papers.").format(
            top.childCount(), sec.childCount(), res["indexed"], n_pdf))
        self.b_index.setVisible(res["indexed"] < n_pdf)

    def _open(self, it, _c):
        d = it.data(0, Qt.UserRole)
        if not d:
            return
        if d[0] == "page":
            self.open_page.emit(d[1], d[2])
        else:
            self.open_paper.emit(d[1])


class TagSuggestDialog(QDialog):
    """Tick the suggested tags to add. suggestions: {paper_id: [tag, …]}"""
    def __init__(self, db: Database, suggestions: dict[int, list[str]], parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("✨ Tag suggestions")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        info = QLabel("Suggested from the tags you already use. Untick what does not fit; nothing is added until you press OK.")
        info.setWordWrap(True)
        lay.addWidget(info)
        area = QScrollArea()
        area.setWidgetResizable(True)
        inner = QWidget()
        il = QVBoxLayout(inner)
        self.boxes: list[tuple[int, str, QCheckBox]] = []
        for pid, tags in suggestions.items():
            p = db.get_paper(pid)
            if not p or not tags:
                continue
            lab = QLabel(f"<b>{metafix.short_authors(p.authors) or '—'} ({p.year or 'n.d.'})</b> {p.title[:90]}")
            lab.setWordWrap(True)
            il.addWidget(lab)
            row = QHBoxLayout()
            for t in tags:
                cb = QCheckBox(t)
                cb.setChecked(True)
                row.addWidget(cb)
                self.boxes.append((pid, t, cb))
            row.addStretch()
            il.addLayout(row)
        il.addStretch()
        area.setWidget(inner)
        lay.addWidget(area, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply(self) -> int:
        n = 0
        for pid, tag, cb in self.boxes:
            if cb.isChecked():
                p = self.db.get_paper(pid)
                if p and tag not in (p.tags or []):
                    self.db.set_tags(pid, list(p.tags or []) + [tag])
                    n += 1
        return n
