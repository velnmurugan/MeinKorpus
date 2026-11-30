"""AI assistant panel: local-only, opt-in, every output is a verifiable draft."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMenu, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
    QApplication,
)

from meinkorpus.core.i18n import tr
from meinkorpus.ai import chat as chatmod, index, setup, tasks, verify
from meinkorpus.ai.config import EMBED_PRESETS, GEN_PRESETS, AIConfig
from meinkorpus.ai.ollama import AIError, OllamaClient
from meinkorpus.core.db import Database, Paper


def make_client(cfg: AIConfig):
    if os.environ.get("MEINKORPUS_FAKE_AI"):
        from meinkorpus.ai.fake import FakeClient
        return FakeClient()
    return OllamaClient(cfg.host, cfg.port)


# ------------------------------------------------------------------ worker
def html_escape(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class _Worker(QObject):
    token = Signal(str)
    progress = Signal(int, int, str)
    done = Signal(object)        # tasks.Result
    failed = Signal(str)

    def __init__(self, fn, db_path, client, cfg, *args, **kw):
        super().__init__()
        self.fn, self.db_path, self.client, self.cfg, self.args, self.kw = fn, db_path, client, cfg, args, kw

    def run(self):
        db = None
        try:
            db = Database(self.db_path)   # sqlite connections are thread-bound: open our own
            extra = {"progress": lambda i, n, pid: self.progress.emit(i, n, str(pid))} if "progress" in self.fn.__code__.co_varnames else {}
            res = self.fn(db, self.client, self.cfg, *self.args, on_token=self.token.emit, **extra, **self.kw)
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))
        finally:
            if db:
                db.close()


# ----------------------------------------------------------------- settings
class AISettingsDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.cfg = AIConfig.load(db)
        self.setWindowTitle("AI assistant (local only)")
        self.resize(600, 560)
        form = QFormLayout(self)
        intro = QLabel("Runs entirely on this computer through Ollama (http://127.0.0.1:11434). MeinKorpus refuses any other host. "
                       "Nothing leaves your machine; the only download is the model files via Ollama, once.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        form.addRow(intro)
        self.enabled = QCheckBox("Enable AI features")
        self.enabled.setChecked(self.cfg.enabled)
        form.addRow(self.enabled)
        self.gen = QComboBox()
        self.gen.setEditable(True)
        for name, vram, note in GEN_PRESETS:
            self.gen.addItem(f"{name}", name)
        self.gen.setCurrentText(self.cfg.gen_model)
        self.gen_note = QLabel("")
        self.gen_note.setObjectName("muted")
        self.gen_note.setWordWrap(True)
        self.gen.currentTextChanged.connect(self._notes)
        form.addRow("Generation model", self.gen)
        form.addRow("", self.gen_note)
        self.emb = QComboBox()
        self.emb.setEditable(True)
        for name, vram, note in EMBED_PRESETS:
            self.emb.addItem(name, name)
        self.emb.setCurrentText(self.cfg.embed_model)
        self.emb.currentTextChanged.connect(self._notes)
        form.addRow("Embedding model", self.emb)
        self.ctx = QComboBox()
        for v in (8192, 12288, 16384, 24576, 32768):
            self.ctx.addItem(f"{v} tokens", v)
        self.ctx.setCurrentIndex(self.ctx.findData(self.cfg.num_ctx))
        self.ctx.currentIndexChanged.connect(self._notes)
        form.addRow("Context window", self.ctx)
        self.temp = QDoubleSpinBox()
        self.temp.setRange(0.0, 1.0)
        self.temp.setSingleStep(0.1)
        self.temp.setValue(self.cfg.temperature)
        form.addRow("Temperature", self.temp)
        self.profile = QPlainTextEdit(self.cfg.profile)
        self.profile.setPlaceholderText("Optional, a few words: who you are and what your project is about, e.g. “PhD in vocational education; "
                                        "building a RAG-based learning assistant for technical trainees; interested in scaffolding, hints, evaluation.”")
        self.profile.setMaximumHeight(70)
        self.profile_count = QLabel("")
        self.profile_count.setObjectName("muted")
        self.profile.textChanged.connect(lambda: self.profile_count.setText(
            f"{len(self.profile.toPlainText())}/400 characters — used to choose emphasis and relevance, never as a source; costs ~100 tokens per question"))
        form.addRow("About me / my project", self.profile)
        form.addRow("", self.profile_count)
        self.profile.textChanged.emit()
        self.vram = QLabel("")
        self.vram.setWordWrap(True)
        self.vram.setObjectName("muted")
        form.addRow("VRAM estimate", self.vram)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        form.addRow("Status", self.status)
        row = QHBoxLayout()
        chk = QPushButton("Check Ollama")
        chk.clicked.connect(self._check)
        pull = QPushButton("Download models")
        pull.clicked.connect(self._pull)
        row.addWidget(chk)
        row.addWidget(pull)
        row.addStretch()
        form.addRow(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self._notes()
        self._check()

    def _current(self) -> AIConfig:
        c = AIConfig.load(self.db)
        c.enabled = self.enabled.isChecked()
        c.gen_model = self.gen.currentText().strip()
        c.embed_model = self.emb.currentText().strip()
        c.num_ctx = self.ctx.currentData()
        c.profile = self.profile.toPlainText().strip()[:400]
        c.temperature = self.temp.value()
        return c

    def _notes(self, *_):
        g = self.gen.currentText().strip()
        self.gen_note.setText(next((f"~{v} GB · {n}" for name, v, n in GEN_PRESETS if name == g), "custom model"))
        self.vram.setText(setup.vram_estimate(self._current()))

    def _check(self):
        cfg = self._current()
        try:
            client = make_client(cfg)
            if not client.is_up() and not setup.try_start(cfg):
                self.status.setText("<span style='color:#c0392b'>Ollama not running.</span> " + setup.install_hint())
                return
            missing = setup.missing_models(cfg) if not os.environ.get("MEINKORPUS_FAKE_AI") else []
            if missing:
                self.status.setText(f"<span style='color:#b26a00'>Ollama running; models to download: {', '.join(missing)}</span>")
            else:
                self.status.setText("<span style='color:#2e7d32'>Ollama running, models available.</span>")
        except AIError as e:
            self.status.setText(f"<span style='color:#c0392b'>{e}</span>")

    def _pull(self):
        cfg = self._current()
        client = make_client(cfg)
        if not client.is_up() and not setup.try_start(cfg):
            QMessageBox.warning(self, "Ollama", setup.install_hint())
            return
        for m in (cfg.gen_model, cfg.embed_model):
            dlg = QProgressDialog(f"Downloading {m} … (internet needed once)", "Cancel", 0, 100, self)
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)

            def prog(status, done, total):
                dlg.setLabelText(f"{m}: {status}")
                if total:
                    dlg.setValue(int(done * 100 / total))
                QApplication.processEvents()

            try:
                client.pull(m, prog)
            except AIError as e:
                QMessageBox.warning(self, "Download failed", str(e))
                dlg.close()
                return
            dlg.close()
        self._check()

    def _accept(self):
        self._current().save(self.db)
        self.accept()


# -------------------------------------------------------------------- panel
class AIPanel(QWidget):
    """Lives as a tab on the right. Scope = current paper or current collection."""
    insert_summary = Signal(str)          # text to insert into Summary tab
    insert_notes = Signal(str)            # text to insert into paper notes
    insert_synthesis = Signal(str)        # text to insert into collection synthesis
    add_questions = Signal(int, list)     # paper id, [(q, a)]
    open_page = Signal(int, int)          # paper id, page (0-based)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self.collection_id: int | None = None
        self.collection_name = ""
        self.result: tasks.Result | None = None
        self._thread: QThread | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.header = QLabel("")
        self.header.setObjectName("muted")
        self.header.setWordWrap(True)
        lay.addWidget(self.header)
        row = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.setToolTip("Which papers the question is asked over")
        self.scope.addItem("This paper", "paper")
        self.scope.addItem("Choose papers…", "selected")
        self.scope.addItem("Current collection", "collection")
        self.scope.addItem("Papers with tags…", "tags")
        self.scope.addItem("Whole library", "library")
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.tag_btn = QToolButton()
        self.tag_btn.setText("tags ▾")
        self.tag_btn.setPopupMode(QToolButton.InstantPopup)
        self.tag_btn.setMenu(QMenu(self))
        self.tag_btn.menu().aboutToShow.connect(self._fill_tag_menu)
        self.tag_btn.hide()
        self._tags: set[str] = set()
        self._selected_ids: list[int] = []
        self.pick_btn = QToolButton()
        self.pick_btn.setText("choose…")
        self.pick_btn.setToolTip("Tick the papers (or whole collections / tags) the questions should be answered from")
        self.pick_btn.clicked.connect(self._pick_papers)
        self.pick_btn.hide()
        self.scope.activated.connect(lambda i: self._pick_papers() if self.scope.itemData(i) == "selected" else None)
        row.addWidget(self.scope)
        row.addWidget(self.pick_btn)
        row.addWidget(self.tag_btn)
        self.b_summary = QPushButton("✨ Structured summary")
        self.b_summary.setToolTip("Five facets (finding / method / concept / critique / relevant) with page citations — a draft")
        self.b_summary.clicked.connect(self._do_summary)
        self.b_questions = QPushButton("Self-test questions")
        self.b_questions.clicked.connect(self._do_questions)
        self.b_settings = QToolButton()
        self.b_settings.setText("⚙")
        self.b_settings.setToolTip("AI settings (model, context, enable/disable)")
        self.b_settings.clicked.connect(self.open_settings)
        row.addWidget(self.b_summary)
        row.addWidget(self.b_questions)
        self.b_questions.hide()
        row.addStretch()
        row.addWidget(self.b_settings)
        lay.addLayout(row)
        qrow = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("Ask the paper / the collection… (Enter)")
        self.question.returnPressed.connect(self._do_ask)
        self.b_ask = QPushButton("✨ Ask")
        self.b_ask.clicked.connect(self._do_ask)
        self.b_claim = QPushButton("✨ Check claim")
        self.b_claim.setToolTip("Treat the text as a claim: which selected papers support / contradict it, with warrants")
        self.b_claim.clicked.connect(self._do_claim)
        qrow.addWidget(self.question, 1)
        qrow.addWidget(self.b_ask)
        qrow.addWidget(self.b_claim)
        self.b_new = QToolButton()
        self.b_new.setText("New chat")
        self.b_new.setToolTip("Start a fresh conversation for this scope (the old one stays in History)")
        self.b_new.clicked.connect(self._new_chat)
        self.b_hist = QToolButton()
        self.b_hist.setText("History ▾")
        self.b_hist.setPopupMode(QToolButton.InstantPopup)
        self.b_hist.setMenu(QMenu(self))
        self.b_hist.menu().aboutToShow.connect(self._fill_history)
        qrow.addWidget(self.b_new)
        qrow.addWidget(self.b_hist)
        lay.addLayout(qrow)
        self.chat_id: int | None = None
        self._pending_html = ""      # transcript html while a task runs
        self.out = QTextBrowser()
        self.out.setOpenLinks(False)
        self.out.anchorClicked.connect(self._anchor)
        self.out.setPlaceholderText("Ask a question; follow-ups ('and the effect size?', 'why?') use the last 3 turns as context. "
                                    "Blue = citation (click opens the page). Red = cited passage does not clearly support the sentence. "
                                    "Yellow = no source cited. Verify before use.")
        lay.addWidget(self.out, 1)
        self.verdict = QLabel("")
        self.verdict.setObjectName("muted")
        self.verdict.setWordWrap(True)
        lay.addWidget(self.verdict)
        brow = QHBoxLayout()
        self.b_insert = QPushButton("Insert as draft ▾")
        self.b_insert.setEnabled(False)
        self.b_insert.clicked.connect(self._insert_menu)
        self.b_stop = QPushButton("Stop")
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self._stop)
        self.b_index = QPushButton("Index for Q&A")
        self.b_index.setToolTip("Embed the text of the selected paper(s) for retrieval (done automatically on first question)")
        self.b_index.clicked.connect(self._do_index)
        brow.addWidget(self.b_insert)
        brow.addWidget(self.b_stop)
        brow.addStretch()
        brow.addWidget(self.b_index)
        lay.addLayout(brow)
        self.refresh_header()
        self._load_chat()

    # ------------------------------------------------------------ context
    def set_paper(self, paper: Paper | None):
        changed = (paper.id if paper else None) != (self.paper.id if self.paper else None)
        self.paper = paper
        self.refresh_header()
        if changed and self.scope.currentData() == "paper":
            self._load_chat()

    def set_collection(self, list_id: int | None, name: str = ""):
        self.collection_id, self.collection_name = list_id, name
        if list_id is not None:
            self.scope.setCurrentIndex(self.scope.findData("collection"))
        elif self.scope.currentData() == "collection":
            self.scope.setCurrentIndex(0)
        self.refresh_header()
        if self.scope.currentData() == "collection":
            self._load_chat()

    def set_selection(self, ids: list[int]):
        """Table selection no longer drives the scope; papers are chosen with the 'Choose papers…' dialog."""
        return

    selection_provider = None   # callable -> list[int]; set by the main window (read at ask time)

    def _pick_papers(self):
        from meinkorpus.ui.paper_picker import PaperPickerDialog
        pre = list(self._selected_ids)
        if not pre and self.selection_provider:
            sel = list(self.selection_provider())
            pre = sel if len(sel) > 1 else ([self.paper.id] if self.paper else [])
        d = PaperPickerDialog(self.db, "Papers to ask", pre, pdf_only=True,
                              hint="Tick the papers the AI should read for your questions — single papers, or a whole collection / tag on the left. "
                                   "Only papers with a PDF can be used.", parent=self)
        if d.exec() == PaperPickerDialog.Accepted:
            self._selected_ids = d.ids()
            self.pick_btn.setText(f"{len(self._selected_ids)} papers ✎")
            self.refresh_header()
            self._load_chat()

    def _scope_changed(self, *_):
        self.tag_btn.setVisible(self.scope.currentData() == "tags")
        self.pick_btn.setVisible(self.scope.currentData() == "selected")
        self.pick_btn.setText(f"{len(self._selected_ids)} papers ✎" if self._selected_ids else "choose…")
        self.refresh_header()
        self._load_chat()

    # ---------------------------------------------------------------- chats
    def _scope_key(self) -> str:
        kind = self.scope.currentData()
        if kind == "paper":
            return f"paper:{self.paper.id}" if self.paper else "paper:none"
        if kind == "collection":
            return f"collection:{self.collection_id}"
        if kind == "tags":
            return "tags:" + ",".join(sorted(self._tags))
        if kind == "selected":
            return "sel:" + ",".join(str(i) for i in sorted(self._scope_ids()))
        return "library"

    def _scope_label(self) -> str:
        kind = self.scope.currentData()
        if kind == "paper" and self.paper:
            return self.paper.title[:80]
        if kind == "collection":
            return f"collection {self.collection_name}"
        if kind == "tags":
            return "tags " + ", ".join(sorted(self._tags))
        if kind == "selected":
            return f"{len(self._scope_ids())} selected papers"
        return "whole library"

    def _load_chat(self, chat_id: int | None = None):
        if self._thread and self._thread.isRunning():
            return
        self.chat_id = chat_id if chat_id is not None else chatmod.latest_chat(self.db, self._scope_key())
        self.result = None
        self.b_insert.setEnabled(False)
        self._render()

    def _new_chat(self):
        self.chat_id = None
        self.result = None
        self._render()
        self.question.setFocus()

    def _fill_history(self):
        m = self.b_hist.menu()
        m.clear()
        rows = chatmod.chats_for_scope(self.db, self._scope_key())
        others = [c for c in chatmod.all_chats(self.db) if c["scope_key"] != self._scope_key()][:15]
        if not rows and not others:
            a = m.addAction("(no conversations yet)")
            a.setEnabled(False)
            return
        for c in rows:
            a = m.addAction(f"{c['updated_at'][:16].replace('T', ' ')} · {c['title'][:60] or tr('(empty)')} · {c['n'] // 2} {tr('turns')}")
            a.triggered.connect(lambda _, cid=c["id"]: self._load_chat(cid))
        if others:
            sub = m.addMenu("Other scopes")
            for c in others:
                a = sub.addAction(f"{c['updated_at'][:10]} · {c['scope_label'][:30]} · {c['title'][:50]}")
                a.triggered.connect(lambda _, cid=c["id"]: self._load_chat(cid))
        if self.chat_id:
            m.addSeparator()
            m.addAction(QAction("Delete this conversation", m, triggered=self._delete_chat))

    def _delete_chat(self):
        if self.chat_id:
            chatmod.delete_chat(self.db, self.chat_id)
            self._new_chat()

    def _bubble(self, m: dict) -> str:
        t = m["created_at"][11:16]
        if m["role"] == "user":
            lab = tr({"claim_check": "Claim", "structured_summary": "Summary", "questions": "Questions"}.get(m["task"], "Q"))
            return (f"<table width='100%' cellspacing='0' cellpadding='6' style='margin-top:8px'><tr><td style='background:#e8f0fe;border-radius:6px'>"
                    f"<b>{lab}</b> <span style='color:#90a4ae;font-size:10px'>{t}</span><br>{html_escape(m['content'])}</td></tr></table>")
        body = m["html"] or html_escape(m["content"]).replace("\n", "<br>")
        v = f"<div style='color:#607d8b;font-size:10px;margin-top:2px'>{html_escape(m['verdict'])}</div>" if m.get("verdict") else ""
        return (f"<table width='100%' cellspacing='0' cellpadding='6'><tr><td style='background:#fafafa;border:1px solid #eceff1;border-radius:6px'>"
                f"<span style='color:#90a4ae;font-size:10px' title='{tr('generated by the local model — not verified')}'>✨ {tr('answer')} {t} · {tr('local model, verify before use')}</span><br>{body}{v}</td></tr></table>")

    def _transcript_html(self) -> str:
        if not self.chat_id:
            return ""
        return "".join(self._bubble(m) for m in chatmod.messages(self.db, self.chat_id))

    def _render(self, extra: str = ""):
        html = self._transcript_html() + extra
        self.out.setHtml(html)
        self.out.moveCursor(QTextCursor.End)
        if not html:
            self.out.clear()

    def _fill_tag_menu(self):
        m = self.tag_btn.menu()
        m.clear()
        for t in self.db.all_tags():
            a = QAction(f"{t['name']} ({t['n']})", m, checkable=True, checked=t["name"] in self._tags)
            a.toggled.connect(lambda on, n=t["name"]: (self._tags.add(n) if on else self._tags.discard(n), self.refresh_header()))
            m.addAction(a)
        if not self.db.all_tags():
            a = m.addAction("(no tags yet)")
            a.setEnabled(False)

    def refresh_header(self):
        cfg = AIConfig.load(self.db)
        if not cfg.enabled:
            self.header.setText("AI is off. Click ⚙ to enable (local Ollama only, nothing leaves this computer).")
        else:
            ids = self._scope_ids()
            kind = self.scope.currentData()
            if kind == "paper":
                desc = f"paper: {self.paper.title[:70]}" if self.paper else "no paper selected"
            elif kind == "selected":
                desc = f"{len(ids)} selected paper(s) in the table"
            elif kind == "collection":
                desc = f"collection '{self.collection_name}': {len(ids)} papers with PDF" if self.collection_id is not None else "no collection selected (click one in the sidebar)"
            elif kind == "tags":
                desc = (f"tags {', '.join(sorted(self._tags))}: {len(ids)} papers" if self._tags else "choose tags ▾")
            else:
                desc = f"whole library: {len(ids)} papers with PDF"
            self.header.setText(f"{cfg.gen_model} · {cfg.num_ctx} ctx · {tr('scope')} → {tr(desc)}")
            self.b_summary.setEnabled(kind == "paper" and self.paper is not None)
            self.b_questions.setEnabled(kind == "paper" and self.paper is not None)
        for b in (self.b_ask, self.b_claim, self.b_index):
            b.setEnabled(cfg.enabled)
        if not cfg.enabled:
            self.b_summary.setEnabled(False)
            self.b_questions.setEnabled(False)

    def open_settings(self):
        if AISettingsDialog(self.db, self).exec() == QDialog.Accepted:
            self.refresh_header()

    def _scope_ids(self) -> list[int]:
        kind = self.scope.currentData()
        if kind == "selected":
            ids = list(self._selected_ids)
            if not ids and self.paper:
                ids = [self.paper.id]
            return [i for i in ids if (p := self.db.get_paper(i)) and p.file_path]
        if kind == "collection":
            return [p.id for p in self.db.list_papers(list_id=self.collection_id) if p.file_path] if self.collection_id is not None else []
        if kind == "tags":
            ids: set[int] = set()
            for t in self._tags:
                ids |= {p.id for p in self.db.list_papers(tag=t) if p.file_path}
            return sorted(ids)
        if kind == "library":
            return [p.id for p in self.db.list_papers(has_pdf=True)]
        return [self.paper.id] if self.paper and self.paper.file_path else []

    def _ready(self) -> AIConfig | None:
        cfg = AIConfig.load(self.db)
        if not cfg.enabled:
            self.open_settings()
            cfg = AIConfig.load(self.db)
            if not cfg.enabled:
                return None
        client = make_client(cfg)
        if not client.is_up() and not setup.try_start(cfg):
            QMessageBox.warning(self, "Ollama", setup.install_hint())
            return None
        if self._thread and self._thread.isRunning():
            QMessageBox.information(self, "AI", "A task is still running.")
            return None
        return cfg

    # ------------------------------------------------------------- actions
    def _run(self, fn, *args, label: str):
        cfg = self._ready()
        if cfg is None:
            return
        client = make_client(cfg)
        if self.chat_id is None:
            self.chat_id = chatmod.new_chat(self.db, self._scope_key(), self._scope_label())
        if self._user_text:
            chatmod.add_message(self.db, self.chat_id, "user", self._user_text, task=self._task_name)
        self._pending_html = self._transcript_html()
        self._stage = "preparing"
        self._t0 = __import__("time").time()
        self._label = label
        self.verdict.setText(f"{label} … (local model {cfg.gen_model})")
        self.b_insert.setEnabled(False)
        self.b_stop.setEnabled(True)
        for b in (self.b_ask, self.b_claim, self.b_summary, self.b_questions, self.b_index):
            b.setEnabled(False)
        self._buf = []
        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self._show_progress)
        self._tick.start()
        self._show_progress()
        self._thread = QThread(self)
        self._worker = _Worker(fn, self.db.path, client, cfg, *args, **self._kw)
        self._kw = {}
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.token.connect(self._on_token)
        self._worker.progress.connect(lambda i, n, pid: setattr(self, "_stage", pid if i < 0 else f"indexing paper {i + 1}/{n} (embedding text, first time only)"))
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.start()

    def _show_progress(self):
        import time
        el = int(time.time() - self._t0)
        dots = "." * (el % 4)
        if not self._buf:
            stage = self._stage if self._stage != "preparing" else ("retrieving passages" if el > 1 else "preparing")
            self._render(f"<p style='color:#607d8b'>⏳ {self._label}: {stage}{dots}<br>"
                         f"<span style='font-size:11px'>{el}s elapsed · local model, first call loads it into the GPU (10–30 s)</span></p>")
        self.verdict.setText(f"{self._label} … {tr(self._stage) if self._buf == [] else tr('generating')} · {el}s")

    def _on_token(self, tok: str):
        if not self._buf:
            self._stage = "generating"
        self._buf.append(tok)
        txt = html_escape("".join(self._buf)).replace("\n", "<br>")
        self._render(f"<table width='100%' cellspacing='0' cellpadding='6'><tr><td style='background:#fafafa;border:1px solid #eceff1;border-radius:6px'>"
                     f"<span style='color:#90a4ae;font-size:10px'>✨ {tr('answer')} · {tr('generating…')}</span><br>{txt}</td></tr></table>")

    def _finish_ui(self):
        if getattr(self, "_tick", None):
            self._tick.stop()
        self.b_stop.setEnabled(False)
        self.refresh_header()

    def _on_done(self, res: tasks.Result):
        self._finish_ui()
        import time
        el = int(time.time() - self._t0)
        keys = {p.id: p.bibkey for p in self.db.list_papers()}
        res.text = verify.repair_citations(res.text, res.evidence, keys)
        self.result = res
        sents = res.sentences if getattr(res, "sentences", None) else verify.check(res.text, res.evidence, keys)
        ok, total = verify.summary(sents)
        html = verify.to_html(sents)
        # make citations clickable
        html = verify.CITE.sub(lambda m: f'<a href="cite:{m.group(1) or ""}:{m.group(2)}" style="color:#2f6fdb;text-decoration:none">{m.group(0)}</a>', html)
        bad = total - ok
        short = tr(f"{ok}/{total} sentences supported" + (f", {bad} to verify (red/yellow)" if bad else "") + f" · {el}s")
        if res.rewritten:
            html = f"<p style='color:#607d8b;font-size:10px;margin:0'>{tr('understood as')}: {html_escape(res.rewritten)}</p>" + html
        if res.evidence:
            pages = sorted({(c.paper_id, c.page + 1) for c in res.evidence})
            multi = len({p for p, _ in pages}) > 1
            lab = ", ".join((f"{self.db.get_paper(p).bibkey} p.{pg}" if multi else f"p.{pg}") for p, pg in pages)
            html += f"<p style='color:#90a4ae;font-size:10px;margin:4px 0 0 0'>{tr('retrieved passages')} ({len(res.evidence)}): {html_escape(lab)}</p>"
        if self.chat_id is not None:
            chatmod.add_message(self.db, self.chat_id, "assistant", res.text, task=res.task, html=html, evidence=res.evidence, verdict=short)
        self._render()
        self.verdict.setText(f"Done in {el}s. {ok}/{total} sentences supported by their cited passage" + (f" — {bad} to verify (red/yellow)." if bad else ".")
                             + " Click a citation to open the page. This is a draft, not a summary.")
        self.b_insert.setEnabled(True)
        self.question.clear()
        self.question.setFocus()

    def _on_failed(self, msg: str):
        self._finish_ui()
        self._render(f"<p style='color:#c0392b'>Failed: {msg}</p>")
        self.verdict.setText(f"Failed: {msg}")

    def _stop(self):
        if self._thread and self._thread.isRunning():
            self._thread.requestInterruption()
            self._thread.quit()
            self.verdict.setText("Stopped (the model may finish its current step in the background).")
            self._finish_ui()

    _user_text = ""
    _task_name = ""
    _kw: dict = {}

    def _do_summary(self):
        if not self.paper:
            return
        self._user_text, self._task_name, self._kw = tr("Structured summary of this paper"), "structured_summary", {}
        self._run(tasks.structured_summary, self.paper, label="Structured summary")

    def _do_questions(self):
        if not self.paper:
            return
        self._user_text, self._task_name, self._kw = "Self-test questions for this paper", "questions", {}
        self._run(tasks.suggest_questions, self.paper, label="Self-test questions")

    def _do_ask(self):
        q = self.question.text().strip()
        ids = self._scope_ids()
        if q and ids:
            hist = chatmod.history_pairs(self.db, self.chat_id) if self.chat_id else []
            self._user_text, self._task_name, self._kw = q, "ask", {"history": hist}
            self._run(tasks.ask, q, ids, label="Answering")

    def _do_claim(self):
        q = self.question.text().strip()
        ids = self._scope_ids()
        if q and ids:
            self._user_text, self._task_name, self._kw = q, "claim_check", {}
            self._run(tasks.claim_check, q, ids, label="Checking claim")

    def _do_index(self):
        cfg = self._ready()
        if not cfg:
            return
        ids = self._scope_ids()
        client = make_client(cfg)
        dlg = QProgressDialog("Indexing…", "Cancel", 0, max(1, len(ids)), self)
        dlg.setWindowModality(Qt.WindowModal)
        n = 0
        for i, pid in enumerate(ids):
            if dlg.wasCanceled():
                break
            dlg.setLabelText(self.db.get_paper(pid).title[:60])
            dlg.setValue(i)
            QApplication.processEvents()
            if not index.is_indexed(self.db, pid, cfg.embed_model):
                n += index.index_paper(self.db, client, pid, cfg.embed_model, cfg.chunk_tokens)
        dlg.setValue(len(ids))
        client.unload(cfg.embed_model)
        self.verdict.setText(f"Indexed {len(ids)} paper(s), {n} new chunks.")

    # -------------------------------------------------------------- output
    def _anchor(self, url):
        s = url.toString()
        if s.startswith("cite:"):
            _, key, page = s.split(":")
            pid = self.paper.id if (not key and self.paper) else None
            if key:
                p = self.db.paper_by_bibkey(key)
                pid = p.id if p else None
            if pid is not None:
                self.open_page.emit(pid, int(page) - 1)

    def _insert_menu(self):
        if not self.result:
            return
        text = self.result.text.strip()
        m = QMenu(self)
        if False and self.result.task == "questions" and self.paper:
            qs = tasks.parse_questions(text)
            m.addAction(QAction(f"Add {len(qs)} self-test questions to this paper", self, triggered=lambda: self.add_questions.emit(self.paper.id, qs)))
        if self.paper:
            m.addAction(QAction("Into Summary (as draft)", self, triggered=lambda: self.insert_summary.emit(self._draft(text))))
            m.addAction(QAction("Into Notes", self, triggered=lambda: self.insert_notes.emit(self._draft(text))))
        if self.collection_id is not None:
            m.addAction(QAction(f"Into synthesis of '{self.collection_name}'", self, triggered=lambda: self.insert_synthesis.emit(self._draft(text))))
        m.addAction(QAction("Copy", self, triggered=lambda: QApplication.clipboard().setText(text)))
        if self.chat_id and self.paper:
            m.addSeparator()
            m.addAction(QAction("Whole conversation into Notes (dated)", self,
                                triggered=lambda: self.insert_notes.emit(self._draft_chat())))
        m.exec(self.b_insert.mapToGlobal(self.b_insert.rect().bottomLeft()))

    def _draft_chat(self) -> str:
        cfg = AIConfig.load(self.db)
        return (f"### ✨ AI conversation ({cfg.gen_model}, {self._scope_label()[:50]}) — verify every citation before use\n\n"
                + chatmod.chat_markdown(self.db, self.chat_id) + "\n")

    def _draft(self, text: str) -> str:
        cfg = AIConfig.load(self.db)
        head = f"_✨ AI draft ({cfg.gen_model}, {self.result.task}: {self.result.scope[:60]}) — verify every citation before use._\n\n"
        return head + text + "\n"
