"""Right pane: Info (metadata), Summary, Notes, Review (your extraction fields), Related (links). Auto-saves."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from meinkorpus.core.i18n import tr, tr_markdown
from meinkorpus.core.db import FACETS, PRIORITY_LABELS, RELATIONS, STATUS_LABELS, Database, Paper
from meinkorpus.core import cite, notes as notes_core
from meinkorpus.ui.cite_editor import CiteTextEdit
from meinkorpus.ui.rich_notes import RichNotes
from meinkorpus.ui.tag_editor import TagEditor
from meinkorpus.ui.widgets import StarRating

ENTRY_TYPES = ["article", "inproceedings", "book", "incollection", "phdthesis", "mastersthesis", "techreport", "misc"]


class DetailPane(QWidget):
    paper_saved = Signal(int)
    open_paper = Signal(int)          # jump to another paper (from Related tab)
    open_collection = Signal(int)     # jump to a collection (backlink)
    detect_requested = Signal()       # run citation detection

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self.save)
        self._field_edits: dict[str, QPlainTextEdit] = {}

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_info(), "Info")
        self.tabs.addTab(self._build_text("summary"), "Summary")
        self.tabs.addTab(self._build_rich_notes(), "Notes")
        self.tabs.addTab(self._build_review(), "Key points")
        self.tabs.addTab(self._build_related(), "Related")
        self._selftest_tab = self._build_selftest()
        self.tabs.addTab(self._selftest_tab, "Self-test")
        self.tabs.setTabVisible(self.tabs.indexOf(self._selftest_tab), False)      # switched off for now
        self.tabs.addTab(self._build_tasks(), "Tasks")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tabs)
        self.setEnabled(False)

    # ----------------------------------------------------------- builders
    def _build_info(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setLabelAlignment(Qt.AlignRight)
        self.title = QPlainTextEdit()
        self.title.setMaximumHeight(64)
        self.authors = QLineEdit()
        self.authors.setPlaceholderText("Last, First; Last, First")
        self.year = QSpinBox()
        self.year.setRange(0, 2100)
        self.year.setSpecialValueText("—")
        self.entry_type = QComboBox()
        self.entry_type.addItems(ENTRY_TYPES)
        self.entry_type.setProperty("mk_keep", True)
        self.venue = QLineEdit()
        self.venue.setPlaceholderText("journal / conference / publisher")
        self.doi = QLineEdit()
        self.url = QLineEdit()
        self.volume = QLineEdit()
        self.pages = QLineEdit()
        self.status = QComboBox()
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, k)
        self.priority = QComboBox()
        for k, v in PRIORITY_LABELS.items():
            self.priority.addItem(v, k)
        self.rating = StarRating()
        self.tags = TagEditor()
        self.abstract = QPlainTextEdit()
        self.abstract.setMaximumHeight(150)
        self.file_label = QLabel()
        self.file_label.setObjectName("muted")
        self.file_label.setWordWrap(True)
        self.cite_label = QLineEdit()
        self.cite_label.setReadOnly(True)
        self.cite_label.setObjectName("muted")
        self.bibkey = QLineEdit()
        self.bibkey.setPlaceholderText("citation key for @-citations and BibTeX")
        self.bibkey.editingFinished.connect(self._save_bibkey)

        ai_row = QHBoxLayout()
        self.b_ai_fill = QPushButton("✨ Fill with AI")
        self.b_ai_fill.setToolTip("Read the first page with the local model and fill title, authors, year, venue and abstract. "
                                  "Only values found on the page are accepted; filled fields are marked ✨ until you edit them.")
        self.b_ai_fill.clicked.connect(self._ai_fill)
        self.b_ai_undo = QPushButton("Undo AI fill")
        self.b_ai_undo.setEnabled(False)
        self.b_ai_undo.clicked.connect(self._ai_undo)
        self.ai_fill_status = QLabel("")
        self.ai_fill_status.setObjectName("muted")
        self.ai_fill_status.setWordWrap(True)
        ai_row.addWidget(self.b_ai_fill)
        ai_row.addWidget(self.b_ai_undo)
        ai_row.addWidget(self.ai_fill_status, 1)
        form.addRow("", ai_row)
        self._ai_old: dict | None = None
        form.addRow("Title", self.title)
        form.addRow("Authors", self.authors)
        row = QHBoxLayout()
        row.addWidget(self.year)
        row.addWidget(QLabel("Type"))
        row.addWidget(self.entry_type, 1)
        form.addRow("Year", row)
        form.addRow("Venue", self.venue)
        row2 = QHBoxLayout()
        row2.addWidget(self.volume)
        row2.addWidget(QLabel("Pages"))
        row2.addWidget(self.pages)
        form.addRow("Volume", row2)
        form.addRow("DOI", self.doi)
        form.addRow("URL", self.url)
        form.addRow("Status", self.status)
        form.addRow("Priority", self.priority)
        form.addRow("Rating", self.rating)
        tagbox = QWidget()
        tl = QHBoxLayout(tagbox)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.tags, 1)
        self.b_ai_tags = QToolButton()
        self.b_ai_tags.setText("✨")
        self.b_ai_tags.setToolTip("Let the local model suggest tags for this paper from the tags you already use")
        self.b_ai_tags.clicked.connect(self._ai_tags)
        tl.addWidget(self.b_ai_tags, 0, Qt.AlignTop)
        form.addRow("Tags", tagbox)
        form.addRow("Abstract", self.abstract)
        cite_row = QHBoxLayout()
        self.style = QComboBox()
        for sid, label in cite.styles():
            self.style.addItem(label, sid)
        self.style.setCurrentIndex(max(0, self.style.findData(self.db.get_setting("cite_style", "apa"))))
        self.style.currentIndexChanged.connect(lambda _i: (self.db.set_setting("cite_style", self.style.currentData()), self._refresh_cite()))
        b1 = QToolButton()
        b1.setText("Copy citation")
        b1.setToolTip("In-text citation in the chosen style, e.g. (Doe & Roe, 2024) — paste into Word")
        b1.clicked.connect(lambda: self._copy_cite(False))
        b2 = QToolButton()
        b2.setText("Copy reference")
        b2.setToolTip("Formatted bibliography entry (with italics) — paste into Word")
        b2.clicked.connect(lambda: self._copy_cite(True))
        cite_row.addWidget(self.style)
        cite_row.addWidget(b1)
        cite_row.addWidget(b2)
        cite_row.addStretch()
        form.addRow("Style", cite_row)
        form.addRow("Reference", self.cite_label)
        form.addRow("Cite key", self.bibkey)
        form.addRow("File", self.file_label)

        for w_ in (self.authors, self.venue, self.doi, self.url, self.volume, self.pages):
            w_.textChanged.connect(self._dirty)
        self.tags.changed.connect(self._dirty)
        self.title.textChanged.connect(self._dirty)
        self.abstract.textChanged.connect(self._dirty)
        self.year.valueChanged.connect(self._dirty)
        self.entry_type.currentIndexChanged.connect(self._dirty)
        self.status.currentIndexChanged.connect(self._dirty)
        self.priority.currentIndexChanged.connect(self._dirty)
        self.rating.changed.connect(self._dirty)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(w)
        scroll.setFrameShape(QScrollArea.NoFrame)
        return scroll

    def _build_text(self, field: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        hint = QLabel({"summary": "Your own summary (Markdown): contribution, method, result, what it means for your work. Type @ to cite another paper.",
                       "notes": "Free notes, quotes, criticism, to-dos (Markdown). Also editable in the reader. Type @ to cite another paper."}[field])
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        edit = CiteTextEdit(self.db)
        edit.setPlaceholderText("Write here…")
        edit.textChanged.connect(self._dirty)
        setattr(self, field, edit)
        head = QHBoxLayout()
        head.addWidget(hint, 1)
        if field == "summary":
            tpl = QToolButton()
            tpl.setText("Insert template")
            tpl.setToolTip("Structured summary template: contribution, RQ, method, findings, critique, relevance")
            tpl.clicked.connect(lambda: edit.insert_at_cursor(tr_markdown(notes_core.SUMMARY_TEMPLATE)))
            head.addWidget(tpl)
            self.btn_draft = QToolButton()
            self.btn_draft.setText("Draft from highlights")
            self.btn_draft.setToolTip("Insert your facet highlights grouped as a draft (finding / method / concept / critique / relevant)")
            self.btn_draft.clicked.connect(lambda: edit.insert_at_cursor(notes_core.summary_draft(self.db, self.paper.id)) if self.paper else None)
            head.addWidget(self.btn_draft)
            self.b_ai_sum = QToolButton()
            self.b_ai_sum.setText("✨ Summarise with AI")
            self.b_ai_sum.setToolTip("The local model reads the paper and writes a structured summary with page citations at the cursor. It is a draft: check it against the paper.")
            self.b_ai_sum.clicked.connect(self._ai_summary)
            head.addWidget(self.b_ai_sum)
            self.nudge = QLabel("")
            self.nudge.setObjectName("muted")
            self.nudge.setWordWrap(True)
            lay.addWidget(self.nudge)
        lay.addLayout(head)
        lay.addWidget(edit)
        return w

    def _build_rich_notes(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        self.notes_rich = RichNotes(self.db)
        self.notes_rich.edit.setPlaceholderText("Notes (also editable while reading). Ctrl+T = dated entry, @ = cite, paste screenshots, '- ' / '1. ' / '[] ' / '# ' + space.")
        self.notes_rich.changed.connect(self._notes_rich_changed)
        lay.addWidget(self.notes_rich, 1)
        return w

    def _notes_rich_changed(self, md: str):
        if self.paper and not self._loading and md != self.paper.notes:
            self.db.update_paper(self.paper.id, notes=md)
            self.paper = self.db.get_paper(self.paper.id)
            self.paper_saved.emit(self.paper.id)

    @property
    def notes(self):
        """Compatibility: main window inserts drafts via .notes.insert_at_cursor."""
        return _NotesProxy(self.notes_rich)

    # ----------------------------------------------------------------- AI fill
    _AI_STYLE = "background:#f3e8ff;"

    def _runner(self):
        if not hasattr(self, "_job_runner"):
            from meinkorpus.ui.job import JobRunner
            self._job_runner = JobRunner(self.db, self)
        return self._job_runner

    def _ai_fill(self):
        if not self.paper:
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        self.flush()
        pid = self.paper.id

        def work(db, report, _cancelled):
            from meinkorpus.core import metafix, pdfmeta
            p = db.get_paper(pid)
            report("reading the first page…")
            ch = metafix.propose(db, p, client, cfg.gen_model, force=False)
            if not p.abstract and db.has_text(pid):
                ab = pdfmeta._guess_abstract("\n".join(db.text_of(pid)[:2]))
                if ab:
                    ch["abstract"] = ("", ab)
            return pid, ch
        if self._runner().start(work, self._ai_fill_done, self.ai_fill_status.setText, self._ai_fill_failed):
            self.b_ai_fill.setEnabled(False)
            self.ai_fill_status.setText("✨ working…")

    def _ai_fill_failed(self, msg: str):
        self.b_ai_fill.setEnabled(True)
        self.ai_fill_status.setText(f"failed: {msg}")

    def _ai_fill_done(self, res):
        self.b_ai_fill.setEnabled(True)
        pid, ch = res
        if not self.paper or self.paper.id != pid:
            return
        if not ch:
            self.ai_fill_status.setText("✨ nothing to change — the details already match the first page.")
            return
        widgets = {"title": self.title, "authors": self.authors, "year": self.year, "venue": self.venue, "abstract": self.abstract}
        self._ai_old = {"id": pid}
        self._loading = True
        for k, (old, new) in ch.items():
            w = widgets.get(k)
            if w is None:
                continue
            self._ai_old[k] = old
            if k in ("title", "abstract"):
                w.setPlainText(str(new or ""))
            elif k == "year":
                w.setValue(int(new or 0))
            else:
                w.setText(str(new or ""))
            w.setStyleSheet(self._AI_STYLE)
            w.setToolTip(f"✨ filled by the local model — was: {old if old not in (None, '') else '(empty)'}")
        self._loading = False
        self.save()
        self.paper = self.db.get_paper(pid)
        self.paper_saved.emit(pid)
        self.b_ai_undo.setEnabled(True)
        self.ai_fill_status.setText("✨ filled: " + ", ".join(k for k in ch if k in widgets) + " — check them; Undo restores the old values.")

    def _ai_undo(self):
        old = self._ai_old
        if not old or not self.paper or self.paper.id != old.get("id"):
            return
        self._loading = True
        if "title" in old:
            self.title.setPlainText(old["title"] or "")
        if "authors" in old:
            self.authors.setText(old["authors"] or "")
        if "year" in old:
            self.year.setValue(int(old["year"] or 0))
        if "venue" in old:
            self.venue.setText(old["venue"] or "")
        if "abstract" in old:
            self.abstract.setPlainText(old["abstract"] or "")
        self._loading = False
        self._clear_ai_marks()
        self.save()
        self.paper = self.db.get_paper(old["id"])
        self.paper_saved.emit(old["id"])
        self.ai_fill_status.setText("restored.")

    def _clear_ai_marks(self):
        for w in (self.title, self.authors, self.year, self.venue, self.abstract):
            w.setStyleSheet("")
            w.setToolTip("")
        self._ai_old = None
        self.b_ai_undo.setEnabled(False)

    def _ai_similar(self):
        if not self.paper:
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        pid = self.paper.id

        def work(db, report, _cancelled):
            from meinkorpus.ai import assist
            return pid, assist.similar(db, client, cfg, pid, 8, report)

        def done(res):
            self.b_similar.setEnabled(True)
            rid, rows = res
            if not self.paper or self.paper.id != rid:
                return
            self.similar.clear()
            for other, score in rows:
                o = self.db.get_paper(other)
                if not o or score < 0.2:
                    continue
                it = QListWidgetItem(f"{score:.2f}   {o.first_author_last or '—'} ({o.year or 'n.d.'})  {o.title}")
                it.setData(Qt.UserRole, other)
                self.similar.addItem(it)
            self.similar.setVisible(self.similar.count() > 0)
            self.similar_status.setText(tr("✨ by content; double-click opens") if self.similar.count() else tr("✨ nothing similar found"))

        def failed(msg):
            self.b_similar.setEnabled(True)
            self.similar_status.setText(tr("Failed: {}").format(msg))
        if self._runner().start(work, done, self.similar_status.setText, failed):
            self.b_similar.setEnabled(False)
            self.similar_status.setText(tr("✨ working…"))

    def _ai_tags(self):
        if not self.paper:
            return
        if not self.db.all_tags():
            QMessageBox.information(self, "✨ Tag suggestions", "There are no tags yet. Create a few tags first; suggestions are chosen from your own tags.")
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        self.flush()
        pid = self.paper.id

        def work(db, _report, _cancelled):
            from meinkorpus.ai import assist
            return pid, assist.suggest_tags(db, client, cfg, pid)

        def done(res):
            self.b_ai_tags.setEnabled(True)
            rid, tags = res
            if not self.paper or self.paper.id != rid:
                return
            m = QMenu(self)
            if not tags:
                a = m.addAction(tr("✨ No fitting tags found among your existing tags."))
                a.setEnabled(False)
            for t in tags:
                m.addAction(QAction("✨ + " + t, self, triggered=lambda _=False, name=t: self._add_suggested_tag(name)))
            m.exec(self.b_ai_tags.mapToGlobal(self.b_ai_tags.rect().bottomLeft()))
        if self._runner().start(work, done, None, lambda msg: self.b_ai_tags.setEnabled(True)):
            self.b_ai_tags.setEnabled(False)

    def _add_suggested_tag(self, name: str):
        if not self.paper:
            return
        p = self.db.get_paper(self.paper.id)
        if name not in (p.tags or []):
            self.db.set_tags(p.id, list(p.tags or []) + [name])
        self.load(self.db.get_paper(p.id))
        self.paper_saved.emit(p.id)

    def _ai_summary(self):
        if not self.paper or not self.paper.file_path:
            QMessageBox.information(self, "✨ Summary", "Select a paper that has a PDF.")
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        self.flush()
        pid = self.paper.id

        def work(db, report, _cancelled):
            from meinkorpus.ai import tasks
            report("reading")
            res = tasks.structured_summary(db, client, cfg, db.get_paper(pid))
            return pid, tasks._strip_think(res.text), cfg.gen_model
        if self._runner().start(work, self._ai_sum_done, None, self._ai_sum_failed):
            self.b_ai_sum.setEnabled(False)
            self.b_ai_sum.setText("✨ summarising…")

    def _ai_sum_failed(self, msg: str):
        self.b_ai_sum.setEnabled(True)
        self.b_ai_sum.setText("✨ Summarise with AI")
        QMessageBox.warning(self, "✨ Summary", f"The model could not write the summary: {msg}")

    def _ai_sum_done(self, res):
        import datetime as _dt
        self.b_ai_sum.setEnabled(True)
        self.b_ai_sum.setText("✨ Summarise with AI")
        pid, text, model = res
        block = tr(f"_✨ AI draft ({model}, {_dt.date.today().isoformat()}) — verify every page citation before use._") + "\n\n" + text.strip() + "\n"
        if self.paper and self.paper.id == pid:
            cur = self.summary.toPlainText().rstrip()
            self.summary.setPlainText((cur + "\n\n" if cur else "") + block)
            self.tabs.setCurrentIndex(1)
            self._dirty()
        else:                                   # the user moved on: store it with the paper it belongs to
            p = self.db.get_paper(pid)
            self.db.update_paper(pid, summary=((p.summary.rstrip() + "\n\n") if p.summary.strip() else "") + block)

    def _ai_key_points(self):
        if not self.paper:
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        self.flush()
        pid = self.paper.id

        def work(db, report, _cancelled):
            from meinkorpus.ai import research
            return pid, research.key_points(db, client, cfg, pid, report)
        if self._runner().start(work, self._ai_kp_done, self._ai_kp_progress, self._ai_kp_failed):
            self.b_ai_kp.setEnabled(False)
            self.b_ai_kp.setText("✨ reading…")

    def _ai_kp_progress(self, msg: str):
        self.b_ai_kp.setToolTip(msg)

    def _ai_kp_failed(self, msg: str):
        self.b_ai_kp.setEnabled(True)
        self.b_ai_kp.setText("✨ Fill key points")
        QMessageBox.warning(self, "✨ Key points", f"The model could not fill the form: {msg}")

    def _ai_kp_done(self, res):
        self.b_ai_kp.setEnabled(True)
        self.b_ai_kp.setText("✨ Fill key points")
        pid, written = res
        if self.paper and self.paper.id == pid:
            self.load(self.db.get_paper(pid))
            self.tabs.setCurrentIndex(3)
        if not written:
            QMessageBox.information(self, "✨ Key points", "Nothing was filled: either all fields already have content, or the paper has no readable text.")

    def _build_review(self) -> QWidget:
        w = QWidget()
        self.review_lay = QVBoxLayout(w)
        self.review_lay.setContentsMargins(4, 4, 4, 4)
        head = QHBoxLayout()
        hint = QLabel("Structured extraction for your literature review. These fields become columns in File → Export → Review matrix.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        head.addWidget(hint, 1)
        self.b_ai_kp = QToolButton()
        self.b_ai_kp.setText("✨ Fill key points")
        self.b_ai_kp.setToolTip("The local model reads the paper and fills the EMPTY fields, each with its page. "
                                "Filled values start with ✨ — correct them and remove the mark once you have checked them.")
        self.b_ai_kp.clicked.connect(self._ai_key_points)
        head.addWidget(self.b_ai_kp)
        btn = QToolButton()
        btn.setText("Edit fields…")
        btn.clicked.connect(self._edit_fields)
        head.addWidget(btn)
        self.review_lay.addLayout(head)
        self.review_form_host = QWidget()
        self.review_form = QFormLayout(self.review_form_host)
        self.review_form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.review_form_host)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.review_lay.addWidget(scroll)
        self._rebuild_review_form()
        return w

    def _rebuild_review_form(self):
        while self.review_form.rowCount():
            self.review_form.removeRow(0)
        self._field_edits = {}
        feeds = {f: k for k, (_l, _c, fields) in FACETS.items() for f in fields}
        self._field_facet_btns: dict[str, QToolButton] = {}
        for name in self.db.review_fields():
            e = QPlainTextEdit()
            e.setMaximumHeight(72)
            e.setPlaceholderText("…")
            e.textChanged.connect(self._dirty)
            self._field_edits[name] = e
            if name in feeds:
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(2)
                bl.addWidget(e)
                btn = QToolButton()
                btn.setText("↓ from highlights")
                btn.setToolTip(tr("Insert your '{}' highlights as a draft").format(tr(FACETS[feeds[name]][0])))
                btn.clicked.connect(lambda _=False, n=name, k=feeds[name]: self._fill_from_facet(n, k))
                bl.addWidget(btn, alignment=Qt.AlignRight)
                self._field_facet_btns[name] = btn
                self.review_form.addRow(tr(name).replace('&', '&&'), box)
            else:
                self.review_form.addRow(tr(name).replace('&', '&&'), e)

    def _fill_from_facet(self, field: str, facet: str) -> None:
        if not self.paper:
            return
        d = notes_core.facet_draft(self.db, self.paper.id, facet)
        if not d:
            return
        e = self._field_edits[field]
        cur = e.toPlainText()
        e.setPlainText((cur.rstrip() + "\n" if cur.strip() else "") + d.rstrip())

    def _edit_fields(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Review fields")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("One field per line. Order = column order in the review matrix. Renaming a field keeps its values only if the name is unchanged."))
        edit = QPlainTextEdit("\n".join(self.db.review_fields()))
        lay.addWidget(edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() == QDialog.Accepted:
            self.flush()
            self.db.set_review_fields([l.strip() for l in edit.toPlainText().splitlines() if l.strip()])
            self._rebuild_review_form()
            self.load(self.paper)

    def _build_related(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        hint = QLabel("Links to other papers in your library. → outgoing, ← incoming. Dashed/auto = detected from the reference list. Double-click to jump.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.links = QListWidget()
        self.links.itemDoubleClicked.connect(lambda it: self.open_paper.emit(it.data(Qt.UserRole)["other_id"]))
        self.links.setContextMenuPolicy(Qt.CustomContextMenu)
        self.links.customContextMenuRequested.connect(self._link_menu)
        lay.addWidget(self.links)
        srow = QHBoxLayout()
        self.b_similar = QPushButton("✨ Find similar papers")
        self.b_similar.setToolTip("Papers in your library that are close in content (title and abstract), whether or not they cite each other")
        self.b_similar.clicked.connect(self._ai_similar)
        self.similar_status = QLabel("")
        self.similar_status.setObjectName("muted")
        srow.addWidget(self.b_similar)
        srow.addWidget(self.similar_status, 1)
        lay.addLayout(srow)
        self.similar = QListWidget()
        self.similar.setMaximumHeight(190)
        self.similar.setVisible(False)
        self.similar.itemDoubleClicked.connect(lambda it: self.open_paper.emit(it.data(Qt.UserRole)))
        lay.addWidget(self.similar)
        self.backlinks_label = QLabel("<b>Mentioned in</b> — where your own notes cite this paper (@key)")
        lay.addWidget(self.backlinks_label)
        self.backlinks = QListWidget()
        self.backlinks.setMaximumHeight(220)
        self.backlinks.setWordWrap(True)
        self.backlinks.setToolTip("Collection syntheses, memos, claims and other papers' notes that cite this paper via @key. Double-click opens.")
        self.backlinks.itemDoubleClicked.connect(self._open_backlink)
        lay.addWidget(self.backlinks)
        row = QHBoxLayout()
        add = QPushButton("＋ Add relation…")
        add.clicked.connect(self._add_link)
        det = QPushButton("Detect citations")
        det.setToolTip("Scan reference lists of all PDFs for other papers in the library")
        det.clicked.connect(self.detect_requested.emit)
        row.addWidget(add)
        row.addWidget(det)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _build_selftest(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        hint = QLabel("Retrieval practice beats rereading. Write questions whose answers you should be able to give about this paper "
                      "(or make them from highlights in the reader). Due questions appear under 'Review due' in the sidebar.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.qlist = QListWidget()
        self.qlist.setWordWrap(True)
        self.qlist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.qlist.customContextMenuRequested.connect(self._q_menu)
        self.qlist.itemDoubleClicked.connect(lambda it: self._edit_question(it.data(Qt.UserRole)))
        lay.addWidget(self.qlist, 1)
        row = QHBoxLayout()
        add = QPushButton("＋ New question")
        add.clicked.connect(self._new_question)
        auto = QPushButton("Suggest from highlights")
        auto.setToolTip("One question per 'finding' highlight, answer = the highlight")
        auto.clicked.connect(self._suggest_questions)
        row.addWidget(add)
        row.addWidget(auto)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _build_tasks(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        hint = QLabel("To-dos for this paper (read again, extract fields, discuss, verify citation…) with optional due date. "
                      "Open tasks appear under ☐ Tasks in the sidebar.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tasklist = QListWidget()
        self.tasklist.itemChanged.connect(self._task_toggled)
        self.tasklist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tasklist.customContextMenuRequested.connect(self._task_menu)
        lay.addWidget(self.tasklist, 1)
        row = QHBoxLayout()
        self.task_preset = QComboBox()
        self.task_preset.setEditable(True)
        self.task_preset.addItems(self.db.TASK_PRESETS)
        self.task_preset.setCurrentText("")
        self.task_preset.lineEdit().setPlaceholderText("task…")
        from PySide6.QtWidgets import QDateEdit
        from PySide6.QtCore import QDate
        self.task_due = QDateEdit()
        self.task_due.setCalendarPopup(True)
        self.task_due.setDisplayFormat("yyyy-MM-dd")
        self.task_due.setSpecialValueText("no date")
        self.task_due.setMinimumDate(QDate(2000, 1, 1))
        self.task_due.setDate(QDate(2000, 1, 1))
        add = QPushButton("＋ Add")
        add.clicked.connect(self._add_task)
        row.addWidget(self.task_preset, 1)
        row.addWidget(self.task_due)
        row.addWidget(add)
        lay.addLayout(row)
        return w

    def reload_tasks(self):
        self.tasklist.blockSignals(True)
        self.tasklist.clear()
        if self.paper:
            import datetime
            today = datetime.date.today().isoformat()
            for t in self.db.tasks_of(self.paper.id):
                due = f"  · due {t['due']}" if t["due"] else ""
                it = QListWidgetItem(t["text"] + due)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if t["done"] else Qt.Unchecked)
                it.setData(Qt.UserRole, t)
                if t["due"] and t["due"] < today and not t["done"]:
                    it.setForeground(QColor("#c0392b"))
                self.tasklist.addItem(it)
        self.tasklist.blockSignals(False)

    def _add_task(self):
        text = self.task_preset.currentText().strip()
        if not self.paper or not text:
            return
        d = self.task_due.date()
        due = d.toString("yyyy-MM-dd") if d.year() > 2000 else None
        self.db.add_task(self.paper.id, text, due)
        self.task_preset.setCurrentText("")
        self.reload_tasks()
        self.paper_saved.emit(self.paper.id)

    def _task_toggled(self, it):
        t = it.data(Qt.UserRole)
        self.db.update_task(t["id"], done=1 if it.checkState() == Qt.Checked else 0)
        self.reload_tasks()
        self.paper_saved.emit(self.paper.id)

    def _task_menu(self, pos):
        it = self.tasklist.itemAt(pos)
        if not it:
            return
        t = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(QAction("Edit…", self, triggered=lambda: self._edit_task(t)))
        m.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_task(t["id"]), self.reload_tasks(), self.paper_saved.emit(self.paper.id))))
        m.exec(self.tasklist.viewport().mapToGlobal(pos))

    def _edit_task(self, t):
        text, ok = QInputDialog.getText(self, "Edit task", "Task:", text=t["text"])
        if not ok or not text.strip():
            return
        due, ok2 = QInputDialog.getText(self, "Due date", "Due (YYYY-MM-DD, empty = none):", text=t["due"] or "")
        self.db.update_task(t["id"], text=text.strip(), due=(due.strip() or None) if ok2 else t["due"])
        self.reload_tasks()

    def reload_questions(self):
        self.qlist.clear()
        if not self.paper:
            return
        for q in self.db.questions_of(self.paper.id):
            due = q["due"]
            it = QListWidgetItem(f"{q['question']}\n   → {q['answer'][:120] if q['answer'] else '(no answer)'}\n   due {due} · reviewed {q['reps']}×")
            it.setData(Qt.UserRole, q)
            self.qlist.addItem(it)

    def _new_question(self):
        if not self.paper:
            return
        q, ok = QInputDialog.getText(self, "New question", "Question:")
        if not ok or not q.strip():
            return
        a, _ = QInputDialog.getMultiLineText(self, "Answer", "Answer (optional):")
        self.db.add_question(self.paper.id, q, a)
        self.reload_questions()

    def _edit_question(self, q):
        text, ok = QInputDialog.getText(self, "Edit question", "Question:", text=q["question"])
        if not ok:
            return
        a, ok2 = QInputDialog.getMultiLineText(self, "Answer", "Answer:", q["answer"])
        self.db.update_question(q["id"], question=text.strip() or q["question"], answer=a if ok2 else q["answer"])
        self.reload_questions()

    def _suggest_questions(self):
        if not self.paper:
            return
        who = self.paper.first_author.split(",")[0] if self.paper.first_author else "the authors"
        existing = {q["source_hl"] for q in self.db.questions_of(self.paper.id)}
        n = 0
        for h in self.db.highlights_by_facet(self.paper.id, "finding"):
            if h["id"] in existing:
                continue
            words = " ".join(h["text"].split()[:6])
            self.db.add_question(self.paper.id, f"What do {who} ({self.paper.year or 'n.d.'}) find regarding “{words}…”? (p. {h['page'] + 1})",
                                 h["text"].strip(), source_hl=h["id"])
            n += 1
        self.reload_questions()

    def _q_menu(self, pos):
        it = self.qlist.itemAt(pos)
        if not it:
            return
        q = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(QAction("Edit…", self, triggered=lambda: self._edit_question(q)))
        m.addAction(QAction("Reset schedule", self, triggered=lambda: (self.db.update_question(q["id"], interval=1, reps=0, due=__import__("datetime").date.today().isoformat()), self.reload_questions())))
        m.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_question(q["id"]), self.reload_questions())))
        m.exec(self.qlist.viewport().mapToGlobal(pos))

    # ----------------------------------------------------------- data
    def set_known_tags(self, tags: list[tuple[str, str]]) -> None:
        self.tags.set_known_tags(tags)

    def load(self, paper: Paper | None) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self.save()
        if getattr(self, "_ai_old", None) and (paper is None or paper.id != self._ai_old.get("id")):
            self._clear_ai_marks()
            self.ai_fill_status.setText("")
        self.paper = paper
        self.setEnabled(paper is not None)
        if not paper:
            return
        self._loading = True
        self.title.setPlainText(paper.title)
        self.authors.setText(paper.authors)
        self.year.setValue(paper.year or 0)
        self.entry_type.setCurrentText(paper.entry_type if paper.entry_type in ENTRY_TYPES else "article")
        self.venue.setText(paper.venue)
        self.doi.setText(paper.doi)
        self.url.setText(paper.url)
        self.volume.setText(paper.volume)
        self.pages.setText(paper.pages)
        self.status.setCurrentIndex(self.status.findData(paper.status))
        self.priority.setCurrentIndex(self.priority.findData(paper.priority))
        self.rating.setValue(paper.rating)
        self.tags.set_tags(paper.tags)
        self.abstract.setPlainText(paper.abstract)
        self.summary.setPlainText(paper.summary)
        self.notes_rich.set_markdown(paper.notes, f"last change {paper.updated_at[:16]}")
        self._refresh_cite()
        self.bibkey.setText(paper.bibkey)
        self.summary.refresh_papers()
        if paper.file_path:
            self.file_label.setText(f"{paper.file_path}  ·  {paper.page_count} pages  ·  added {paper.added_at[:10]}")
        else:
            self.file_label.setText("No PDF attached (reference only). Right-click the paper → Attach PDF…")
        vals = self.db.fields_of(paper.id)
        for name, e in self._field_edits.items():
            e.setPlainText(vals.get(name, ""))
        counts = self.db.facet_counts(paper.id)
        feeds = {f: k for k, (_l, _c, fields) in FACETS.items() for f in fields}
        for name, btn in self._field_facet_btns.items():
            n = counts.get(feeds[name], 0)
            btn.setText(f"↓ from {n} highlight{'s' if n != 1 else ''}")
            btn.setEnabled(n > 0)
        total = sum(counts.values()) + len([h for h in self.db.highlights_of(paper.id) if not h.get("facet")])
        if total and not paper.summary.strip():
            self.nudge.setText(f"{total} highlights but no summary yet. Highlights are raw material — write what the paper means for you ('Draft from highlights' gives a grouped start).")
        else:
            self.nudge.setText("")
        self.btn_draft.setEnabled(bool(counts))
        sess = self.db.sessions_of(paper.id)
        if sess:
            mins = sum(int(x["minutes"] or 0) for x in sess)
            self.file_label.setText(self.file_label.text() + f"\nReading log: {len(sess)} session(s), {mins} min, last {sess[0]['started'][:16]}")
        self.reload_links()
        self.reload_questions()
        self.reload_tasks()
        self._loading = False

    def reload_links(self):
        if hasattr(self, "similar"):
            self.similar.clear()
            self.similar.setVisible(False)
            self.similar_status.setText("")
        self.links.clear()
        if not self.paper:
            return
        for l in self.db.links_of(self.paper.id):
            arrow = "→" if l["direction"] == "out" else "←"
            label = tr(RELATIONS.get(l["relation"], l["relation"]))
            if l["direction"] == "in" and l["relation"] == "cites":
                label = tr("cited by")
            ctx = l.get("context") or ""
            it = QListWidgetItem(f"{arrow} {label}: {l['other_title'][:90]}" + ("  (auto)" if l["auto"] else "")
                                 + (f"\n   {l['note']}" if l["note"] else "") + (f"\n   “…{ctx}…”" if ctx else ""))
            it.setData(Qt.UserRole, l)
            self.links.addItem(it)
        self.backlinks.clear()
        for b in self.db.backlinks(self.paper.id):
            icon = {"collection": "📁", "claim": "⚖", "paper": "📄", "memo": "📝"}.get(b["kind"], "•")
            head = f"{icon} {b['name'][:90]}" + (f"  ({b['n']}×)" if b.get("n", 1) > 1 else "")
            body = "\n".join(f"    “{s[:220]}”" for s in b.get("snippets", [])[:2])
            it = QListWidgetItem(head + ("\n" + body if body else ""))
            it.setData(Qt.UserRole, b)
            self.backlinks.addItem(it)
        self.backlinks_label.setVisible(self.backlinks.count() > 0)
        self.backlinks.setVisible(self.backlinks.count() > 0)

    def _open_backlink(self, it):
        b = it.data(Qt.UserRole)
        if b["kind"] == "paper":
            self.open_paper.emit(b["id"])
        else:
            self.open_collection.emit(b["id"])   # collection, memo and claim all live in the collection workspace

    def _link_menu(self, pos):
        it = self.links.itemAt(pos)
        if not it:
            return
        l = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(QAction("Open paper", self, triggered=lambda: self.open_paper.emit(l["other_id"])))
        m.addAction(QAction("Remove relation", self, triggered=lambda: (self.db.delete_link(l["id"]), self.reload_links(), self.paper_saved.emit(self.paper.id))))
        m.exec(self.links.viewport().mapToGlobal(pos))

    def _add_link(self):
        if not self.paper:
            return
        dlg = _LinkDialog(self.db, self.paper, self)
        if dlg.exec() == QDialog.Accepted and dlg.target_id():
            a, b = (self.paper.id, dlg.target_id()) if dlg.direction.currentIndex() == 0 else (dlg.target_id(), self.paper.id)
            self.db.add_link(a, b, dlg.relation.currentData(), dlg.note.text().strip())
            self.reload_links()
            self.paper_saved.emit(self.paper.id)

    def _refresh_cite(self):
        if not self.paper:
            return
        try:
            entries = cite.format_bibliography([self.paper], self.style.currentData() or "apa")
            self.cite_label.setText(cite.html_to_text(entries[0][1]) if entries else "")
        except Exception as e:  # noqa: BLE001
            self.cite_label.setText(f"(style error: {e})")

    def _copy_cite(self, full: bool):
        if not self.paper:
            return
        from PySide6.QtCore import QMimeData
        from PySide6.QtWidgets import QApplication
        style = self.style.currentData() or "apa"
        try:
            html = cite.format_bibliography([self.paper], style)[0][1] if full else cite.format_citation([self.paper], style)
        except Exception as e:  # noqa: BLE001
            html = f"(style error: {e})"
        md = QMimeData()
        md.setHtml(html)
        md.setText(cite.html_to_text(html))
        QApplication.clipboard().setMimeData(md)

    def _save_bibkey(self):
        if self.paper and not self._loading:
            key = self.bibkey.text().strip()
            if key != self.paper.bibkey and not self.db.set_bibkey(self.paper.id, key):
                self.bibkey.setText(self.paper.bibkey)
            else:
                self.paper = self.db.get_paper(self.paper.id)

    def _dirty(self, *_):
        if not self._loading and self.paper:
            self._timer.start()

    def save(self) -> None:
        if not self.paper or self._loading:
            return
        pid = self.paper.id
        self.db.update_paper(
            pid,
            title=self.title.toPlainText().strip() or self.paper.title,
            authors=self.authors.text().strip(),
            year=self.year.value() or None,
            entry_type=self.entry_type.currentText(),
            venue=self.venue.text().strip(),
            doi=self.doi.text().strip(),
            url=self.url.text().strip(),
            volume=self.volume.text().strip(),
            pages=self.pages.text().strip(),
            status=self.status.currentData(),
            priority=self.priority.currentData(),
            rating=self.rating.value(),
            abstract=self.abstract.toPlainText().strip(),
            summary=self.summary.toPlainText(),
            notes=self.notes_rich.markdown() if self.notes_rich.markdown().strip() or not self.paper.notes.strip() else self.paper.notes,
        )
        self.db.set_tags(pid, self.tags.tags())
        for name, e in self._field_edits.items():
            self.db.set_field(pid, name, e.toPlainText().strip())
        self.paper = self.db.get_paper(pid)
        self.paper_saved.emit(pid)

    def set_notes_external(self, pid: int, text: str) -> None:
        if self.paper and self.paper.id == pid:
            self._loading = True
            self.notes_rich.set_external(text)
            self._loading = False
            self.paper = self.db.get_paper(pid)

    def flush(self) -> None:
        self.notes_rich.flush()
        if self._timer.isActive():
            self._timer.stop()
            self.save()


class _NotesProxy:
    def __init__(self, rich):
        self.rich = rich

    def insert_at_cursor(self, text: str):
        self.rich.edit.insert_markdown_at_end(text)

    def toPlainText(self):
        return self.rich.markdown()


class _LinkDialog(QDialog):
    def __init__(self, db: Database, paper: Paper, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Add relation")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search paper in library…")
        self.search.textChanged.connect(self._fill)
        self.list = QListWidget()
        row = QHBoxLayout()
        self.direction = QComboBox()
        self.direction.addItems(["This paper →", "← This paper"])
        self.direction.setProperty("mk_translate", True)
        self.relation = QComboBox()
        for k, v in RELATIONS.items():
            self.relation.addItem(v, k)
        self.relation.setCurrentIndex(1)
        row.addWidget(self.direction)
        row.addWidget(self.relation)
        self.note = QLineEdit()
        self.note.setPlaceholderText("optional note (why related?)")
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        lay.addLayout(row)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.paper = paper
        self._fill("")
        self.list.itemDoubleClicked.connect(lambda _: self.accept())

    def _fill(self, q: str):
        self.list.clear()
        for p in self.db.list_papers(query=q or None):
            if p.id == self.paper.id:
                continue
            it = QListWidgetItem(f"{p.title[:90]}  ({p.year or 'n.d.'})")
            it.setData(Qt.UserRole, p.id)
            self.list.addItem(it)

    def target_id(self) -> int | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None
