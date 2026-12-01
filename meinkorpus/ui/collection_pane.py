"""Collection workspace: Synthesis notes (with @cite), Evidence, Claims, Matrix."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QTableWidget,
    QTableWidgetItem, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from meinkorpus.core.i18n import tr
from meinkorpus.core import notes
from meinkorpus.core.db import FACETS, Database, Paper
from meinkorpus.ui.cite_editor import MarkdownNotes

STANCES = {"supports": "supports", "contradicts": "contradicts", "mixed": "mixed / partial"}
STANCE_COLORS = {"supports": "#c8e6c9", "contradicts": "#ffcdd2", "mixed": "#fff9c4"}


class CollectionPane(QWidget):
    open_paper = Signal(int)
    data_changed = Signal()

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.list_id: int | None = None
        self.papers: list[Paper] = []

        self.header = QLabel("")
        self.header.setObjectName("title")
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_synthesis(), "Synthesis")
        self.tabs.addTab(self._build_evidence(), "Evidence")
        self.tabs.addTab(self._build_claims(), "Claims")
        self.tabs.addTab(self._build_matrix(), "Matrix")
        self.tabs.addTab(self._build_glossary(), "Glossary")
        self.tabs.addTab(self._build_questions(), "Open questions")
        self.tabs.addTab(self._build_memos(), "Memos")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.header)
        lay.addWidget(self.tabs)
        self.setEnabled(False)

    # ------------------------------------------------------------ builders
    def _build_synthesis(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Write the synthesis of this theme. Type <b>@</b> to cite a paper (inserts [@key], pandoc syntax). "
                      "Ctrl+P toggles the preview with resolved citations. Export → Chapter bundle gives .md + .bib.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.notes = MarkdownNotes(self.db, "Start with a template (button below) or just write…")
        self.notes.changed.connect(self._save_notes)
        lay.addWidget(self.notes, 1)
        row = QHBoxLayout()
        tpl = QPushButton("Insert template")
        tpl.clicked.connect(self._insert_template)
        cite = QPushButton("Cite paper…")
        cite.clicked.connect(self._cite_dialog)
        row.addWidget(tpl)
        row.addWidget(cite)
        row.addStretch()
        self.word_count = QLabel("")
        self.word_count.setObjectName("muted")
        row.addWidget(self.word_count)
        lay.addLayout(row)
        self.notes.edit.textChanged.connect(self._update_count)
        return w

    def _build_evidence(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("All highlights and sticky notes from papers in this collection. Double-click inserts the quote with citation and page into the synthesis. Filter by text.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.ev_filter = QLineEdit()
        self.ev_filter.setPlaceholderText("filter evidence…")
        self.ev_filter.textChanged.connect(self._fill_evidence)
        self.ev_group = QComboBox()
        self.ev_group.addItems(["Group by paper", "Group by facet"])
        self.ev_group.setProperty("mk_translate", True)
        self.ev_group.currentIndexChanged.connect(self._fill_evidence)
        row.addWidget(self.ev_filter, 1)
        row.addWidget(self.ev_group)
        lay.addLayout(row)
        self.evidence = QTreeWidget()
        self.evidence.setHeaderLabels(["Quote / note", "p."])
        self.evidence.setColumnWidth(0, 520)
        self.evidence.setWordWrap(True)
        self.evidence.itemDoubleClicked.connect(self._insert_evidence)
        self.evidence.setContextMenuPolicy(Qt.CustomContextMenu)
        self.evidence.customContextMenuRequested.connect(self._evidence_menu)
        self.evidence.setSelectionMode(QTreeWidget.ExtendedSelection)
        lay.addWidget(self.evidence, 1)
        foot = QHBoxLayout()
        self.b_draft = QPushButton("✨ Draft paragraph from selected evidence")
        self.b_draft.setToolTip("Select 2–12 entries (Ctrl+click). The local model writes one paragraph that uses only these quotes, "
                                "each statement with its [@key, p. N]. It is appended to the synthesis as a marked draft.")
        self.b_draft.clicked.connect(self._ai_draft)
        self.draft_status = QLabel("")
        self.draft_status.setObjectName("muted")
        self.draft_status.setWordWrap(True)
        foot.addWidget(self.b_draft)
        foot.addWidget(self.draft_status, 1)
        lay.addLayout(foot)
        return w

    def _job(self):
        from meinkorpus.ui.job import JobRunner
        if getattr(self, "_job_runner", None) is None:
            self._job_runner = JobRunner(self.db, self)
        return self._job_runner

    def _ai_draft(self):
        items = []
        for it in self.evidence.selectedItems():
            h = it.data(0, Qt.UserRole)
            if h and (h.get("text") or "").strip():
                items.append({"bibkey": h["bibkey"], "page": h["page"] + 1, "text": h["text"], "comment": h.get("comment") or "",
                              "label": f"{(h.get('authors') or '').split(';')[0].split(',')[0]} ({h.get('year') or 'n.d.'})"})
        if len(items) < 2:
            self.draft_status.setText(tr("Select at least two evidence entries first (Ctrl+click)."))
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return
        topic = (self.db.list_info(self.list_id) or {}).get("name", "") if self.list_id is not None else ""
        lid = self.list_id

        def work(_db, _report, _cancelled):
            from meinkorpus.ai import assist
            return assist.draft_paragraph(client, cfg, items, topic), cfg.gen_model

        def done(res):
            (text, problems), model = res
            self.b_draft.setEnabled(True)
            if not text.strip() or self.list_id != lid:
                self.draft_status.setText(tr("✨ no usable paragraph — try again with other evidence."))
                return
            import datetime as _dt
            block = "\n" + tr("_✨ AI draft ({}) — verify every page citation before use._").format(f"{model}, {_dt.date.today().isoformat()}") + "\n\n" + text + "\n"
            self.notes.edit.insert_at_cursor(block)
            self.tabs.setCurrentIndex(0)
            self.draft_status.setText(tr("✨ paragraph added to the synthesis.") + (" " + tr("{} citation(s) outside the selected evidence were removed.").format(len(problems)) if problems else ""))

        def failed(msg):
            self.b_draft.setEnabled(True)
            self.draft_status.setText(tr("Failed: {}").format(msg))
        if self._job().start(work, done, None, failed):
            self.b_draft.setEnabled(False)
            self.draft_status.setText(tr("✨ working…"))

    def _ai_terms(self):
        hl = [h for h in self.db.highlights_for_papers([p.id for p in self.papers]) if h.get("facet") == "concept"]
        if not [h for h in hl if not (h.get("comment") or "").strip()]:
            self.term_status.setText(tr("Every Concept highlight here already has a term."))
            return
        from meinkorpus.ui.job import ai_client
        client, cfg = ai_client(self.db, self)
        if client is None:
            return

        def work(db, report, cancelled):
            from meinkorpus.ai import assist
            return assist.name_terms(db, client, cfg, hl, report, cancelled)

        def done(n):
            self.b_terms.setEnabled(True)
            self.term_status.setText(tr("✨ {} term(s) named.").format(n))
            self._fill_facet_trees()

        def failed(msg):
            self.b_terms.setEnabled(True)
            self.term_status.setText(tr("Failed: {}").format(msg))
        if self._job().start(work, done, self.term_status.setText, failed):
            self.b_terms.setEnabled(False)

    def _build_claims(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Claims you want to make in this chapter and the papers that support or contradict them, each with a warrant "
                      "(why the evidence bears on the claim). Right-click a claim to attach papers. Exported as an argument table.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.claims = QTreeWidget()
        self.claims.setHeaderLabels(["Claim / evidence", "Stance", "Warrant"])
        self.claims.setColumnWidth(0, 420)
        self.claims.setColumnWidth(1, 100)
        self.claims.setWordWrap(True)
        self.claims.setContextMenuPolicy(Qt.CustomContextMenu)
        self.claims.customContextMenuRequested.connect(self._claims_menu)
        self.claims.itemDoubleClicked.connect(self._claim_dblclick)
        lay.addWidget(self.claims, 1)
        row = QHBoxLayout()
        add = QPushButton("＋ New claim")
        add.clicked.connect(self._new_claim)
        ins = QPushButton("Insert claims table into synthesis")
        ins.clicked.connect(lambda: self.notes.edit.insert_at_cursor("\n" + notes.claims_markdown(self.db, self.list_id)))
        row.addWidget(add)
        row.addWidget(ins)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _build_matrix(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Synthesis matrix: papers × your review fields, editable here (double-click a cell). Same data as the Review tab of each paper.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.matrix = QTableWidget()
        self.matrix.setWordWrap(True)
        self.matrix.verticalHeader().setDefaultSectionSize(64)
        self.matrix.horizontalHeader().setDefaultSectionSize(180)
        self.matrix.setSelectionMode(QAbstractItemView.SingleSelection)
        self.matrix.cellChanged.connect(self._matrix_changed)
        lay.addWidget(self.matrix, 1)
        return w

    def _build_glossary(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Concept / definition highlights (facet 3) across the collection — compare how different authors define a term. "
                      "Double-click → insert as quote. Use the comment on a highlight for the term itself.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.glossary = QTreeWidget()
        self.glossary.setHeaderLabels(["Term / definition", "Paper", "p."])
        self.glossary.setColumnWidth(0, 480)
        self.glossary.setColumnWidth(1, 220)
        self.glossary.setWordWrap(True)
        self.glossary.itemDoubleClicked.connect(self._insert_evidence)
        lay.addWidget(self.glossary, 1)
        foot = QHBoxLayout()
        self.b_terms = QPushButton("✨ Name the terms without a name")
        self.b_terms.setToolTip("The local model reads each Concept highlight that has no comment and writes the term (1–4 words from the passage) into its comment, marked ✨")
        self.b_terms.clicked.connect(self._ai_terms)
        self.term_status = QLabel("")
        self.term_status.setObjectName("muted")
        foot.addWidget(self.b_terms)
        foot.addWidget(self.term_status, 1)
        lay.addLayout(foot)
        return w

    def _build_questions(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Critique / question highlights (facet 4) across the collection — the raw material for the 'gap' section. "
                      "Double-click → insert into synthesis.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.openq = QTreeWidget()
        self.openq.setHeaderLabels(["Critique / open question", "Paper", "p."])
        self.openq.setColumnWidth(0, 480)
        self.openq.setColumnWidth(1, 220)
        self.openq.setWordWrap(True)
        self.openq.itemDoubleClicked.connect(self._insert_evidence)
        lay.addWidget(self.openq, 1)
        btn = QPushButton("Insert all as 'Gap' bullet list")
        btn.clicked.connect(self._insert_gap_list)
        lay.addWidget(btn, alignment=Qt.AlignLeft)
        return w

    def _build_memos(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        hint = QLabel("Literature-review diary: dated memos on how your thinking about this theme changes (decisions, doubts, next steps). Newest first.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.memo_edit = QPlainTextEdit()
        self.memo_edit.setPlaceholderText("New memo… (Ctrl+Enter to add)")
        self.memo_edit.setMaximumHeight(90)
        lay.addWidget(self.memo_edit)
        row = QHBoxLayout()
        add = QPushButton("Add memo")
        add.setShortcut("Ctrl+Return")
        add.clicked.connect(self._add_memo)
        row.addWidget(add)
        row.addStretch()
        lay.addLayout(row)
        self.memos = QListWidget()
        self.memos.setWordWrap(True)
        self.memos.setContextMenuPolicy(Qt.CustomContextMenu)
        self.memos.customContextMenuRequested.connect(self._memo_menu)
        lay.addWidget(self.memos, 1)
        return w

    def _fill_facet_trees(self):
        hls = self.db.highlights_for_papers([p.id for p in self.papers])
        for tree, facet in ((self.glossary, "concept"), (self.openq, "critique")):
            tree.clear()
            for h in hls:
                if h.get("facet") != facet:
                    continue
                text = (f"{h['comment'].strip()}: " if h["comment"] else "") + " ".join(h["text"].split())
                it = QTreeWidgetItem(tree, [text[:400], f"{h['title'][:40]} [@{h['bibkey']}]", str(h["page"] + 1)])
                it.setData(0, Qt.UserRole, h)
                it.setBackground(0, QColor(h["color"]).lighter(118))

    def _insert_gap_list(self):
        lines = ["## Gap / open questions", ""]
        for i in range(self.openq.topLevelItemCount()):
            h = self.openq.topLevelItem(i).data(0, Qt.UserRole)
            lines.append(f"- {' '.join(h['text'].split())} [@{h['bibkey']}, p. {h['page'] + 1}]")
        if len(lines) > 2:
            self.notes.edit.insert_at_cursor("\n".join(lines) + "\n")
            self.tabs.setCurrentIndex(0)

    def _fill_memos(self):
        self.memos.clear()
        for m in self.db.memos_of(self.list_id):
            it = QListWidgetItem(f"{m['created_at'][:16]}\n{m['text']}")
            it.setData(Qt.UserRole, m)
            self.memos.addItem(it)

    def _add_memo(self):
        t = self.memo_edit.toPlainText().strip()
        if t and self.list_id is not None:
            self.db.add_memo(self.list_id, t)
            self.memo_edit.clear()
            self._fill_memos()

    def _memo_menu(self, pos):
        it = self.memos.itemAt(pos)
        if not it:
            return
        m_ = it.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction(QAction("Edit…", self, triggered=lambda: self._edit_memo(m_)))
        menu.addAction(QAction("Insert into synthesis", self, triggered=lambda: self.notes.edit.insert_at_cursor(f"> _{m_['created_at'][:10]}_: {m_['text']}\n")))
        menu.addAction(QAction("Delete", self, triggered=lambda: (self.db.delete_memo(m_["id"]), self._fill_memos())))
        menu.exec(self.memos.viewport().mapToGlobal(pos))

    def _edit_memo(self, m_):
        t, ok = QInputDialog.getMultiLineText(self, "Edit memo", "Memo:", m_["text"])
        if ok and t.strip():
            self.db.update_memo(m_["id"], t)
            self._fill_memos()

    # ----------------------------------------------------------------- load
    def refresh_highlights(self) -> None:
        """Evidence, glossary and open questions follow the highlights made in the reader."""
        if self.list_id is None or not self.isVisible():
            self._stale = True
            return
        self._stale = False
        self._fill_evidence()
        self._fill_facet_trees()

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_stale", False):
            self.refresh_highlights()

    def load(self, list_id: int | None) -> None:
        self.flush()
        self.list_id = list_id
        self.setEnabled(list_id is not None)
        if list_id is None:
            return
        info = self.db.list_info(list_id)
        self.papers = self.db.list_papers(list_id=list_id)
        self.header.setText(f"{info['name']}  ·  {len(self.papers)} papers")
        self.notes.edit.refresh_papers()
        self.notes.set_text(info.get("notes", ""))
        self._update_count()
        self._fill_evidence()
        self._fill_claims()
        self._fill_matrix()
        self._fill_facet_trees()
        self._fill_memos()

    def flush(self) -> None:
        if self.list_id is not None:
            self.notes.flush()

    def _save_notes(self, text: str) -> None:
        if self.list_id is not None:
            self.db.set_list_notes(self.list_id, text)

    def _update_count(self):
        t = self.notes.text()
        self.word_count.setText(f"{len(t.split())} words · {len(notes.cited_keys(t))} citations")

    def _insert_template(self):
        info = self.db.list_info(self.list_id)
        if self.notes.text().strip() and QMessageBox.question(self, "Template", "Insert the template at the cursor (notes are not empty)?") != QMessageBox.Yes:
            return
        self.notes.edit.insert_at_cursor(notes.COLLECTION_TEMPLATE.format(name=info["name"]))

    def _cite_dialog(self):
        dlg = _PickPaperDialog(self.db, self.papers, self)
        if dlg.exec() == QDialog.Accepted and dlg.key():
            self.notes.edit.insert_citation(dlg.key())

    # ------------------------------------------------------------- evidence
    def _fill_evidence(self, *_):
        self.evidence.clear()
        q = self.ev_filter.text().strip().lower()
        hls = self.db.highlights_for_papers([p.id for p in self.papers])
        groups: dict = {}
        by_facet = self.ev_group.currentIndex() == 1
        if by_facet:
            order = {k: i for i, k in enumerate(FACETS)}
            hls = sorted(hls, key=lambda h: (order.get(h.get("facet"), 99), h["year"] or 0, h["page"]))
        for h in hls:
            if q and q not in h["text"].lower() and q not in h["comment"].lower():
                continue
            key = (h.get("facet") or "other") if by_facet else h["paper_id"]
            g = groups.get(key)
            if g is None:
                title = tr(FACETS[key][0] if key in FACETS else "Other / unfaceted") if by_facet else f"{h['title'][:90]}  [@{h['bibkey']}]"
                g = QTreeWidgetItem(self.evidence, [title, ""])
                g.setFlags(Qt.ItemIsEnabled)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                groups[key] = g
            facet_tag = f"[{tr(FACETS[h['facet']][0].split(' /')[0])}] " if h.get("facet") in FACETS and not by_facet else ""
            src = f"  — {h['title'][:50]} [@{h['bibkey']}]" if by_facet else ""
            it = QTreeWidgetItem(g, [("✎ " if h["kind"] == "note" else "") + facet_tag + h["text"][:300] + src + (f"\n— {h['comment']}" if h["comment"] else ""), str(h["page"] + 1)])
            it.setData(0, Qt.UserRole, h)
            it.setBackground(0, QColor(h["color"]).lighter(118))
            it.setToolTip(0, "Double-click to insert as quote into the synthesis")
        self.evidence.expandAll()

    def _insert_evidence(self, it: QTreeWidgetItem, _col):
        h = it.data(0, Qt.UserRole)
        if h:
            self.notes.edit.insert_at_cursor(notes.quote_block(h))
            self.tabs.setCurrentIndex(0)

    def _evidence_menu(self, pos):
        it = self.evidence.itemAt(pos)
        h = it.data(0, Qt.UserRole) if it else None
        if not h:
            return
        m = QMenu(self)
        m.addAction(QAction("Insert as quote", self, triggered=lambda: self._insert_evidence(it, 0)))
        m.addAction(QAction("Open paper", self, triggered=lambda: self.open_paper.emit(h["paper_id"])))
        cl = m.addMenu("Attach to claim")
        for c in self.db.claims_of(self.list_id):
            for st, label in STANCES.items():
                cl.addAction(QAction(f"{c['text'][:50]}  →  {label}", self,
                                     triggered=lambda _, cid=c["id"], s=st: (self.db.set_claim_paper(cid, h["paper_id"], s, h["text"][:120]), self._fill_claims())))
        m.exec(self.evidence.viewport().mapToGlobal(pos))

    # --------------------------------------------------------------- claims
    def _fill_claims(self):
        self.claims.clear()
        for c in self.db.claims_of(self.list_id):
            top = QTreeWidgetItem(self.claims, [c["text"], "", c["note"]])
            top.setData(0, Qt.UserRole, ("claim", c))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            n_s = sum(1 for p in c["papers"] if p["stance"] == "supports")
            n_c = sum(1 for p in c["papers"] if p["stance"] == "contradicts")
            top.setText(1, f"+{n_s} / −{n_c}")
            for pp in c["papers"]:
                ch = QTreeWidgetItem(top, [f"{pp['title'][:80]}  [@{pp['bibkey']}]", STANCES[pp["stance"]], pp["note"]])
                ch.setData(0, Qt.UserRole, ("paper", c, pp))
                for col in range(3):
                    ch.setBackground(col, QColor(STANCE_COLORS[pp["stance"]]))
        self.claims.expandAll()

    def _new_claim(self):
        text, ok = QInputDialog.getMultiLineText(self, "New claim", "Claim (one sentence you intend to argue):")
        if ok and text.strip():
            cid = self.db.add_claim(self.list_id, text.strip())
            self._fill_claims()
            self._attach_papers(cid)

    def _attach_papers(self, claim_id: int):
        dlg = _StanceDialog(self.db, self.papers, self)
        if dlg.exec() == QDialog.Accepted:
            for pid in dlg.paper_ids():
                self.db.set_claim_paper(claim_id, pid, dlg.stance.currentData(), dlg.note.text().strip())
            self._fill_claims()
            self.data_changed.emit()

    def _claims_menu(self, pos):
        it = self.claims.itemAt(pos)
        m = QMenu(self)
        if not it:
            m.addAction(QAction("New claim…", self, triggered=self._new_claim))
        else:
            kind, *rest = it.data(0, Qt.UserRole)
            if kind == "claim":
                c = rest[0]
                m.addAction(QAction("Attach papers…", self, triggered=lambda: self._attach_papers(c["id"])))
                m.addAction(QAction("Edit claim…", self, triggered=lambda: self._edit_claim(c)))
                m.addAction(QAction("Insert into synthesis", self, triggered=lambda: self.notes.edit.insert_at_cursor(self._claim_sentence(c))))
                m.addSeparator()
                m.addAction(QAction("Delete claim", self, triggered=lambda: (self.db.delete_claim(c["id"]), self._fill_claims(), self.data_changed.emit())))
            else:
                c, pp = rest
                st = m.addMenu("Change stance")
                for k, label in STANCES.items():
                    st.addAction(QAction(label, self, triggered=lambda _, s=k: (self.db.set_claim_paper(c["id"], pp["paper_id"], s, pp["note"]), self._fill_claims())))
                m.addAction(QAction("Edit note…", self, triggered=lambda: self._edit_stance_note(c, pp)))
                m.addAction(QAction("Open paper", self, triggered=lambda: self.open_paper.emit(pp["paper_id"])))
                m.addAction(QAction("Detach", self, triggered=lambda: (self.db.remove_claim_paper(c["id"], pp["paper_id"]), self._fill_claims(), self.data_changed.emit())))
        m.exec(self.claims.viewport().mapToGlobal(pos))

    def _claim_dblclick(self, it, _col):
        kind, *rest = it.data(0, Qt.UserRole)
        if kind == "claim":
            self._edit_claim(rest[0])
        else:
            self.open_paper.emit(rest[1]["paper_id"])

    def _edit_claim(self, c):
        text, ok = QInputDialog.getMultiLineText(self, "Edit claim", "Claim:", c["text"])
        if ok and text.strip():
            note, ok2 = QInputDialog.getText(self, "Claim note", "Note (optional, e.g. strength of evidence):", text=c["note"])
            self.db.update_claim(c["id"], text=text.strip(), note=note.strip() if ok2 else c["note"])
            self._fill_claims()

    def _edit_stance_note(self, c, pp):
        note, ok = QInputDialog.getText(self, "Warrant", "Warrant — why/how does this paper support or contradict the claim?", text=pp["note"])
        if ok:
            self.db.set_claim_paper(c["id"], pp["paper_id"], pp["stance"], note.strip())
            self._fill_claims()

    @staticmethod
    def _claim_sentence(c) -> str:
        sup = [f"@{p['bibkey']}" for p in c["papers"] if p["stance"] == "supports"]
        con = [f"@{p['bibkey']}" for p in c["papers"] if p["stance"] == "contradicts"]
        s = c["text"].rstrip(".") + (f" [{', '.join(sup)}]" if sup else "") + "."
        if con:
            s += f" However, [{', '.join(con)}] report contrary findings."
        return s + "\n"

    # --------------------------------------------------------------- matrix
    def _fill_matrix(self):
        self.matrix.blockSignals(True)
        fields = self.db.review_fields()
        allf = self.db.all_fields()
        self.matrix.clear()
        self.matrix.setColumnCount(len(fields) + 1)
        self.matrix.setHorizontalHeaderLabels(["Paper"] + fields)
        self.matrix.setRowCount(len(self.papers))
        for r, p in enumerate(self.papers):
            head = QTableWidgetItem(f"{notes.short_cite(p)}\n{p.title[:60]}")
            head.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            head.setData(Qt.UserRole, p.id)
            head.setToolTip(p.title)
            self.matrix.setItem(r, 0, head)
            vals = allf.get(p.id, {})
            for c, f in enumerate(fields, 1):
                it = QTableWidgetItem(vals.get(f, ""))
                it.setToolTip(vals.get(f, ""))
                self.matrix.setItem(r, c, it)
        self.matrix.setColumnWidth(0, 200)
        self.matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.matrix.blockSignals(False)

    def _matrix_changed(self, row: int, col: int):
        if col == 0:
            return
        pid = self.matrix.item(row, 0).data(Qt.UserRole)
        field = self.matrix.horizontalHeaderItem(col).text()
        self.db.set_field(pid, field, self.matrix.item(row, col).text().strip())
        self.data_changed.emit()


class _PickPaperDialog(QDialog):
    def __init__(self, db: Database, papers: list[Paper], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cite paper")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("search whole library…")
        self.list = QListWidget()
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.db, self.papers = db, papers
        self.search.textChanged.connect(self._fill)
        self._fill("")
        self.list.itemDoubleClicked.connect(lambda _: self.accept())

    def _fill(self, q):
        self.list.clear()
        src = self.papers if not q else self.db.list_papers(query=q)
        for p in src:
            it = QListWidgetItem(f"[@{p.bibkey}]  {p.title[:80]} ({p.year or 'n.d.'})")
            it.setData(Qt.UserRole, p.bibkey)
            self.list.addItem(it)

    def key(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None


class _StanceDialog(QDialog):
    def __init__(self, db: Database, papers: list[Paper], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Attach papers to claim")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Select one or more papers (collection papers listed; search for others):"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("search library…")
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.MultiSelection)
        row = QHBoxLayout()
        self.stance = QComboBox()
        for k, v in STANCES.items():
            self.stance.addItem(v, k)
        self.note = QLineEdit()
        self.note.setPlaceholderText("warrant: why does this support / contradict the claim?")
        row.addWidget(QLabel("Stance"))
        row.addWidget(self.stance)
        row.addWidget(self.note, 1)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.db, self.papers = db, papers
        self.search.textChanged.connect(self._fill)
        self._fill("")

    def _fill(self, q):
        self.list.clear()
        for p in (self.papers if not q else self.db.list_papers(query=q)):
            it = QListWidgetItem(f"{p.title[:80]} ({p.year or 'n.d.'})")
            it.setData(Qt.UserRole, p.id)
            self.list.addItem(it)

    def paper_ids(self) -> list[int]:
        return [it.data(Qt.UserRole) for it in self.list.selectedItems()]
