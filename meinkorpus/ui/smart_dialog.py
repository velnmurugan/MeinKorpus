"""Rule editor for smart collections."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout,
)

from meinkorpus.core import smart
from meinkorpus.core.db import STATUS_LABELS, Database


class SmartDialog(QDialog):
    def __init__(self, db: Database, name: str = "", rules: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Smart collection")
        self.setMinimumWidth(520)
        rules = rules or {}
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("e.g. RAG 2024+ unread")
        form.addRow("Name", self.name)
        self.query = QLineEdit(rules.get("query", ""))
        self.query.setPlaceholderText("words in title / authors / abstract / notes (optional)")
        form.addRow("Text", self.query)
        self.fulltext = QCheckBox("search inside PDF text too")
        self.fulltext.setChecked(bool(rules.get("fulltext")))
        form.addRow("", self.fulltext)
        self.status = QComboBox()
        self.status.addItem("any", "")
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, k)
        self.status.setCurrentIndex(max(0, self.status.findData(rules.get("status", ""))))
        form.addRow("Status", self.status)
        tags = ", ".join(t["name"] for t in db.all_tags())
        self.tags_all = QLineEdit(", ".join(rules.get("tags_all", [])))
        self.tags_all.setPlaceholderText("comma-separated; paper must have ALL of them")
        self.tags_all.setToolTip("Existing tags: " + tags)
        form.addRow("Tags (all of)", self.tags_all)
        self.tags_any = QLineEdit(", ".join(rules.get("tags_any", [])))
        self.tags_any.setPlaceholderText("comma-separated; paper must have at least ONE")
        form.addRow("Tags (any of)", self.tags_any)
        self.tags_none = QLineEdit(", ".join(rules.get("tags_none", [])))
        self.tags_none.setPlaceholderText("comma-separated; exclude papers with these")
        form.addRow("Tags (none of)", self.tags_none)
        self.year_from = QSpinBox()
        self.year_from.setRange(0, 2100)
        self.year_from.setSpecialValueText("any")
        self.year_from.setValue(int(rules.get("year_from") or 0))
        self.year_to = QSpinBox()
        self.year_to.setRange(0, 2100)
        self.year_to.setSpecialValueText("any")
        self.year_to.setValue(int(rules.get("year_to") or 0))
        form.addRow("Year from", self.year_from)
        form.addRow("Year to", self.year_to)
        self.has_pdf = QComboBox()
        self.has_pdf.addItem("any", None)
        self.has_pdf.addItem("with PDF", True)
        self.has_pdf.addItem("without PDF (reference only)", False)
        if "has_pdf" in rules:
            self.has_pdf.setCurrentIndex(1 if rules["has_pdf"] else 2)
        form.addRow("PDF", self.has_pdf)
        self.min_rating = QSpinBox()
        self.min_rating.setRange(0, 5)
        self.min_rating.setSpecialValueText("any")
        self.min_rating.setValue(int(rules.get("min_rating") or 0))
        form.addRow("Rating at least", self.min_rating)
        self.min_depth = QSpinBox()
        self.min_depth.setRange(0, 5)
        self.min_depth.setSpecialValueText("any")
        self.min_depth.setValue(int(rules.get("min_depth") or 0))
        self.min_depth.setToolTip("Reading depth = number of facets (finding/method/concept/critique/relevant) with at least one highlight")
        form.addRow("Reading depth at least", self.min_depth)
        self.added_days = QSpinBox()
        self.added_days.setRange(0, 3650)
        self.added_days.setSpecialValueText("any")
        self.added_days.setValue(int(rules.get("added_days") or 0))
        form.addRow("Added in the last … days", self.added_days)
        self.list_id = QComboBox()
        self.list_id.addItem("any", None)
        for l in db.list_tree():
            self.list_id.addItem(l["name"], l["id"])
        if rules.get("list_id"):
            self.list_id.setCurrentIndex(max(0, self.list_id.findData(rules["list_id"])))
        form.addRow("In collection", self.list_id)
        lay.addLayout(form)
        self.preview = QLabel("")
        self.preview.setObjectName("muted")
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for w in (self.query, self.tags_all, self.tags_any, self.tags_none):
            w.textChanged.connect(self._preview)
        for w in (self.year_from, self.year_to, self.min_rating, self.min_depth, self.added_days):
            w.valueChanged.connect(self._preview)
        for w in (self.status, self.has_pdf, self.list_id):
            w.currentIndexChanged.connect(self._preview)
        self.fulltext.toggled.connect(self._preview)
        self._preview()

    @staticmethod
    def _split(t: str) -> list[str]:
        return [x.strip() for x in t.split(",") if x.strip()]

    def rules(self) -> dict:
        r = {
            "query": self.query.text().strip(),
            "fulltext": self.fulltext.isChecked(),
            "status": self.status.currentData(),
            "tags_all": self._split(self.tags_all.text()),
            "tags_any": self._split(self.tags_any.text()),
            "tags_none": self._split(self.tags_none.text()),
            "year_from": self.year_from.value(),
            "year_to": self.year_to.value(),
            "min_rating": self.min_rating.value(),
            "min_depth": self.min_depth.value(),
            "added_days": self.added_days.value(),
            "list_id": self.list_id.currentData(),
        }
        if self.has_pdf.currentData() is not None:
            r["has_pdf"] = self.has_pdf.currentData()
        return smart.clean(r)

    def _preview(self, *_):
        try:
            n = smart.count(self.db, self.rules())
            self.preview.setText(f"{n} paper(s) match now · {smart.describe(self.rules())}")
        except Exception as e:  # noqa: BLE001
            self.preview.setText(str(e))

    def accept(self):
        if not self.name.text().strip():
            self.name.setFocus()
            return
        super().accept()
