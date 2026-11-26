"""Right pane: editable metadata, tags, status, summary and notes. Auto-saves."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from paperdesk.core.db import PRIORITY_LABELS, STATUS_LABELS, Database, Paper
from paperdesk.ui.tag_editor import TagEditor
from paperdesk.ui.widgets import StarRating


class DetailPane(QWidget):
    paper_saved = Signal(int)   # paper id, after a save -> table/sidebar refresh

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.paper: Paper | None = None
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self.save)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_info(), "Info")
        self.tabs.addTab(self._build_text("summary"), "Summary")
        self.tabs.addTab(self._build_text("notes"), "Notes")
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
        self.venue = QLineEdit()
        self.doi = QLineEdit()
        self.status = QComboBox()
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, k)
        self.priority = QComboBox()
        for k, v in PRIORITY_LABELS.items():
            self.priority.addItem(v, k)
        self.rating = StarRating()
        self.tags = TagEditor()
        self.abstract = QPlainTextEdit()
        self.abstract.setMaximumHeight(160)
        self.file_label = QLabel()
        self.file_label.setObjectName("muted")
        self.file_label.setWordWrap(True)

        form.addRow("Title", self.title)
        form.addRow("Authors", self.authors)
        form.addRow("Year", self.year)
        form.addRow("Venue", self.venue)
        form.addRow("DOI", self.doi)
        form.addRow("Status", self.status)
        form.addRow("Priority", self.priority)
        form.addRow("Rating", self.rating)
        form.addRow("Tags", self.tags)
        form.addRow("Abstract", self.abstract)
        form.addRow("File", self.file_label)

        for w_ in (self.authors, self.venue, self.doi):
            w_.textChanged.connect(self._dirty)
        self.tags.changed.connect(self._dirty)
        self.title.textChanged.connect(self._dirty)
        self.abstract.textChanged.connect(self._dirty)
        self.year.valueChanged.connect(self._dirty)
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
        hint = QLabel({"summary": "Your own summary of the paper (Markdown). Key contribution, method, what it means for your work.",
                       "notes": "Free notes, quotes, criticism, to-dos (Markdown)."}[field])
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        edit = QPlainTextEdit()
        edit.setPlaceholderText("Write here…")
        edit.textChanged.connect(self._dirty)
        setattr(self, field, edit)
        lay.addWidget(hint)
        lay.addWidget(edit)
        return w

    # ----------------------------------------------------------- data
    def set_known_tags(self, tags: list[tuple[str, str]]) -> None:
        self.tags.set_known_tags(tags)

    def load(self, paper: Paper | None) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self.save()
        self.paper = paper
        self.setEnabled(paper is not None)
        if not paper:
            return
        self._loading = True
        self.title.setPlainText(paper.title)
        self.authors.setText(paper.authors)
        self.year.setValue(paper.year or 0)
        self.venue.setText(paper.venue)
        self.doi.setText(paper.doi)
        self.status.setCurrentIndex(self.status.findData(paper.status))
        self.priority.setCurrentIndex(self.priority.findData(paper.priority))
        self.rating.setValue(paper.rating)
        self.tags.set_tags(paper.tags)
        self.abstract.setPlainText(paper.abstract)
        self.summary.setPlainText(paper.summary)
        self.notes.setPlainText(paper.notes)
        self.file_label.setText(f"{paper.file_path}  ·  {paper.page_count} pages  ·  added {paper.added_at[:10]}")
        self._loading = False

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
            venue=self.venue.text().strip(),
            doi=self.doi.text().strip(),
            status=self.status.currentData(),
            priority=self.priority.currentData(),
            rating=self.rating.value(),
            abstract=self.abstract.toPlainText().strip(),
            summary=self.summary.toPlainText(),
            notes=self.notes.toPlainText(),
        )
        self.db.set_tags(pid, self.tags.tags())
        self.paper = self.db.get_paper(pid)
        self.paper_saved.emit(pid)

    def set_notes_external(self, pid: int, text: str) -> None:
        """Reader changed the notes; mirror without triggering a save."""
        if self.paper and self.paper.id == pid and self.notes.toPlainText() != text:
            self._loading = True
            self.notes.setPlainText(text)
            self._loading = False
            self.paper = self.db.get_paper(pid)

    def flush(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self.save()
