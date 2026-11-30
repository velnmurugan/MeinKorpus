"""Batch edit: change several papers at once."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout,
)

from meinkorpus.core.db import STATUS_LABELS, Database, Paper


class BatchDialog(QDialog):
    def __init__(self, db: Database, papers: list[Paper], parent=None):
        super().__init__(parent)
        self.db, self.papers = db, papers
        self.setWindowTitle(f"Edit {len(papers)} papers")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Changes apply to the {len(papers)} selected paper(s). Empty fields are left unchanged."))
        form = QFormLayout()
        self.status = QComboBox()
        self.status.addItem("(unchanged)", "")
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, k)
        form.addRow("Status", self.status)
        self.add_tags = QLineEdit()
        self.add_tags.setPlaceholderText("comma-separated")
        form.addRow("Add tags", self.add_tags)
        self.remove_tags = QLineEdit()
        self.remove_tags.setPlaceholderText("comma-separated")
        form.addRow("Remove tags", self.remove_tags)
        self.priority = QComboBox()
        self.priority.addItem("(unchanged)", None)
        for i, lab in enumerate(["none", "low", "medium", "high"]):
            self.priority.addItem(lab, i)
        form.addRow("Priority", self.priority)
        self.rating = QComboBox()
        self.rating.addItem("(unchanged)", None)
        for i in range(0, 6):
            self.rating.addItem("★" * i if i else "no rating", i)
        form.addRow("Rating", self.rating)
        self.year = QSpinBox()
        self.year.setRange(0, 2100)
        self.year.setSpecialValueText("(unchanged)")
        form.addRow("Year", self.year)
        self.venue = QLineEdit()
        self.venue.setPlaceholderText("(unchanged)")
        form.addRow("Venue", self.venue)
        self.entry_type = QComboBox()
        self.entry_type.addItem("(unchanged)", "")
        for t in ("article", "inproceedings", "book", "incollection", "phdthesis", "techreport", "misc"):
            self.entry_type.addItem(t, t)
        form.addRow("Entry type", self.entry_type)
        self.list_id = QComboBox()
        self.list_id.addItem("(unchanged)", None)
        for l in db.list_tree():
            self.list_id.addItem(l["name"], l["id"])
        form.addRow("Add to collection", self.list_id)
        lay.addLayout(form)
        self.redetect = QCheckBox("Re-detect title/authors/year from the PDF text")
        lay.addWidget(self.redetect)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def _split(t: str) -> list[str]:
        return [x.strip() for x in t.split(",") if x.strip()]

    def _apply(self):
        fields = {}
        if self.status.currentData():
            fields["status"] = self.status.currentData()
        if self.priority.currentData() is not None:
            fields["priority"] = self.priority.currentData()
        if self.rating.currentData() is not None:
            fields["rating"] = self.rating.currentData()
        if self.year.value():
            fields["year"] = self.year.value()
        if self.venue.text().strip():
            fields["venue"] = self.venue.text().strip()
        if self.entry_type.currentData():
            fields["entry_type"] = self.entry_type.currentData()
        add, rem = self._split(self.add_tags.text()), {t.lower() for t in self._split(self.remove_tags.text())}
        from meinkorpus.core import library
        for p in self.papers:
            if fields:
                self.db.update_paper(p.id, **fields)
            if add or rem:
                tags = [t for t in p.tags if t.lower() not in rem]
                for t in add:
                    if t.lower() not in {x.lower() for x in tags}:
                        tags.append(t)
                self.db.set_tags(p.id, tags)
            if self.list_id.currentData() is not None:
                self.db.add_to_list(self.list_id.currentData(), p.id)
            if self.redetect.isChecked():
                library.redetect_metadata(self.db, p.id, force=True)
        self.db.ensure_bibkeys()
        self.accept()
