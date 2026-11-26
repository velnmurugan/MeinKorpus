"""Center table of papers with a model backed by the DB."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from paperdesk.core.db import PRIORITY_LABELS, STATUS_LABELS, Database, Paper
from paperdesk.ui.widgets import TagChipDelegate

COLS = ["", "Title", "Authors", "Year", "Status", "Priority", "Rating", "Tags", "Added"]
C_DOT, C_TITLE, C_AUTHORS, C_YEAR, C_STATUS, C_PRIO, C_RATING, C_TAGS, C_ADDED = range(9)
STATUS_COLORS = {"to_read": "#9e9e9e", "reading": "#ff9800", "read": "#4caf50"}


class PaperModel(QAbstractTableModel):
    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.papers: list[Paper] = []
        self.tag_colors: dict[str, str] = {}
        self.filter: dict = {}

    def reload(self) -> None:
        self.beginResetModel()
        self.tag_colors = {t["name"]: t["color"] for t in self.db.all_tags()}
        self.papers = self.db.list_papers(**self.filter)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.papers)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLS[section]
        return None

    def paper_at(self, row: int) -> Paper:
        return self.papers[row]

    def data(self, index, role=Qt.DisplayRole):
        p = self.papers[index.row()]
        c = index.column()
        if role == Qt.DisplayRole:
            if c == C_DOT:
                return "●"
            if c == C_TITLE:
                return p.title
            if c == C_AUTHORS:
                return p.authors.replace(";", ",")
            if c == C_YEAR:
                return str(p.year) if p.year else ""
            if c == C_STATUS:
                return STATUS_LABELS[p.status]
            if c == C_PRIO:
                return PRIORITY_LABELS.get(p.priority, "")
            if c == C_RATING:
                return "★" * p.rating
            if c == C_ADDED:
                return p.added_at[:10]
        if role == Qt.UserRole and c == C_TAGS:
            return [(t, self.tag_colors.get(t, "#999")) for t in p.tags]
        if role == Qt.ForegroundRole:
            if c == C_DOT:
                return QColor(STATUS_COLORS[p.status])
            if c == C_RATING:
                return QColor("#e0a800")
            if c == C_PRIO and p.priority == 3:
                return QColor("#c62828")
        if role == Qt.FontRole and c == C_TITLE and p.status == "to_read":
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ToolTipRole and c == C_TITLE:
            return f"{p.title}\n{p.authors}\n{p.abstract[:400]}"
        if role == Qt.TextAlignmentRole and c in (C_YEAR, C_DOT):
            return Qt.AlignCenter
        return None


class PaperTable(QTableView):
    current_paper_changed = Signal(object)  # Paper | None
    open_requested = Signal(object)         # Paper (double-click)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.model_ = PaperModel(db)
        self.setModel(self.model_)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(28)
        self.setSortingEnabled(False)
        self.setItemDelegateForColumn(C_TAGS, TagChipDelegate(self))
        hh = self.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(C_TITLE, QHeaderView.Stretch)
        hh.setMinimumSectionSize(22)
        for c, w in ((C_DOT, 22), (C_AUTHORS, 150), (C_YEAR, 48), (C_STATUS, 66), (C_PRIO, 60), (C_RATING, 62), (C_TAGS, 150), (C_ADDED, 80)):
            self.setColumnWidth(c, w)
        self.setColumnHidden(C_ADDED, True)  # toggle via header context menu
        hh.setContextMenuPolicy(Qt.CustomContextMenu)
        hh.customContextMenuRequested.connect(self._header_menu)
        self.selectionModel().currentRowChanged.connect(self._on_row)
        self.doubleClicked.connect(lambda ix: self.open_requested.emit(self.model_.paper_at(ix.row())))

    def _header_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QAction
        m = QMenu(self)
        for c in range(C_AUTHORS, len(COLS)):
            a = QAction(COLS[c], self, checkable=True, checked=not self.isColumnHidden(c))
            a.toggled.connect(lambda on, col=c: self.setColumnHidden(col, not on))
            m.addAction(a)
        m.exec(self.horizontalHeader().mapToGlobal(pos))

    def reload(self, keep_id: int | None = None) -> None:
        cur = keep_id if keep_id is not None else (self.current_paper().id if self.current_paper() else None)
        self.model_.reload()
        if cur is not None:
            for r, p in enumerate(self.model_.papers):
                if p.id == cur:
                    self.selectRow(r)
                    return
        if self.model_.papers:
            self.selectRow(0)
        else:
            self.current_paper_changed.emit(None)

    def set_filter(self, **f) -> None:
        self.model_.filter = f
        self.reload()

    def current_paper(self) -> Paper | None:
        ix = self.currentIndex()
        return self.model_.paper_at(ix.row()) if ix.isValid() and ix.row() < len(self.model_.papers) else None

    def selected_papers(self) -> list[Paper]:
        rows = sorted({ix.row() for ix in self.selectionModel().selectedRows()})
        return [self.model_.paper_at(r) for r in rows]

    def _on_row(self, cur, _prev):
        self.current_paper_changed.emit(self.model_.paper_at(cur.row()) if cur.isValid() else None)
