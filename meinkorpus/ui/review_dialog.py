"""Spaced-review session over due self-test questions (retrieval practice instead of rereading)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from meinkorpus.core.db import Database


class ReviewDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Review due questions")
        self.resize(640, 420)
        self.queue = db.due_questions()
        self.done = 0
        lay = QVBoxLayout(self)
        self.progress = QLabel("")
        self.progress.setObjectName("muted")
        self.paper = QLabel("")
        self.paper.setObjectName("muted")
        self.paper.setWordWrap(True)
        self.question = QLabel("")
        self.question.setObjectName("title")
        self.question.setWordWrap(True)
        self.answer = QTextBrowser()
        self.answer.hide()
        lay.addWidget(self.progress)
        lay.addWidget(self.paper)
        lay.addWidget(self.question)
        lay.addWidget(self.answer, 1)
        self.hint = QLabel("Try to recall the answer, then press Space to reveal.")
        self.hint.setObjectName("muted")
        lay.addWidget(self.hint)
        row = QHBoxLayout()
        self.btn_show = QPushButton("Show answer (Space)")
        self.btn_show.clicked.connect(self._show)
        row.addWidget(self.btn_show)
        self.grade_btns = []
        for i, (label, tip) in enumerate((("Again (1)", "forgot — ask again tomorrow"), ("Hard (2)", "recalled with effort"),
                                           ("Good (3)", "recalled"), ("Easy (4)", "trivial — long interval"))):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, g=i: self._grade(g))
            b.hide()
            row.addWidget(b)
            self.grade_btns.append(b)
            QShortcut(QKeySequence(str(i + 1)), self, activated=lambda g=i: self._grade(g) if self.answer.isVisible() else None)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self._show)
        lay.addLayout(row)
        self._next()

    def _next(self):
        if not self.queue:
            self.question.setText("All done." if self.done else "Nothing due. Make questions from highlights (reader → right-click a highlight) or in the Self-test tab.")
            self.paper.setText("")
            self.answer.hide()
            self.btn_show.hide()
            self.hint.setText(f"{self.done} question(s) reviewed.")
            for b in self.grade_btns:
                b.hide()
            return
        q = self.queue[0]
        self.progress.setText(f"{self.done + 1} / {self.done + len(self.queue)}")
        self.paper.setText(f"{q['authors'].split(';')[0]} ({q['year'] or 'n.d.'}) — {q['title'][:90]}")
        self.question.setText(q["question"])
        self.answer.setMarkdown(q["answer"] or "_(no answer stored — judge yourself)_")
        self.answer.hide()
        self.btn_show.show()
        self.hint.setText("Try to recall the answer, then press Space to reveal.")
        for b in self.grade_btns:
            b.hide()

    def _show(self):
        if not self.queue:
            return
        self.answer.show()
        self.btn_show.hide()
        self.hint.setText("How well did you recall it?  1 again · 2 hard · 3 good · 4 easy")
        for b in self.grade_btns:
            b.show()

    def _grade(self, g: int):
        if not self.queue:
            return
        q = self.queue.pop(0)
        self.db.review_question(q["id"], g)
        self.done += 1
        self._next()
