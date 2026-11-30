"""Center table of papers: sortable, drag-to-sidebar, column chooser."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

from meinkorpus.core.db import FACETS, PRIORITY_LABELS, STATUS_LABELS, Database, Paper
from meinkorpus.ui.widgets import TagChipDelegate

COLS = ["", "Title", "Authors", "Year", "Venue", "Status", "Depth", "Priority", "Rating", "Tags", "Cited by", "Pages", "Added", "Read"]
(C_DOT, C_TITLE, C_AUTHORS, C_YEAR, C_VENUE, C_STATUS, C_DEPTH, C_PRIO, C_RATING, C_TAGS, C_CITED, C_PAGES, C_ADDED, C_READ) = range(14)
DEFAULT_HIDDEN = {C_VENUE, C_PAGES, C_READ}
STATUS_COLORS = {"to_read": "#9e9e9e", "reading": "#ff9800", "read": "#4caf50"}
SORT_ROLE = Qt.UserRole + 5
ID_ROLE = Qt.UserRole + 6


class PaperModel(QAbstractTableModel):
    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.papers: list[Paper] = []
        self.tag_colors: dict[str, str] = {}
        self.cited: dict[int, int] = {}
        self.facets: dict[int, dict[str, int]] = {}
        self.filter: dict = {}

    def reload(self) -> None:
        self.beginResetModel()
        self.tag_colors = {t["name"]: t["color"] for t in self.db.all_tags()}
        self.cited = self.db.cited_by_counts()
        self.facets = self.db.facet_counts_all()
        self.papers = self.db.list_papers(**self.filter)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.papers)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            from meinkorpus.core.i18n import tr
            return tr(COLS[section])
        return None

    def paper_at(self, row: int) -> Paper:
        return self.papers[row]

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled

    def data(self, index, role=Qt.DisplayRole):
        p = self.papers[index.row()]
        c = index.column()
        if role == ID_ROLE:
            return p.id
        if role == Qt.DisplayRole:
            if c == C_DOT:
                return "●" if p.file_path else "○"
            if c == C_TITLE:
                return p.title
            if c == C_AUTHORS:
                return _short_authors(p.authors)
            if c == C_YEAR:
                return str(p.year) if p.year else ""
            if c == C_VENUE:
                return p.venue
            if c == C_STATUS:
                from meinkorpus.core.i18n import tr
                return tr(STATUS_LABELS[p.status])
            if c == C_PRIO:
                return PRIORITY_LABELS.get(p.priority, "")
            if c == C_RATING:
                return "★" * p.rating
            if c == C_DEPTH:
                fc = self.facets.get(p.id, {})
                return "".join("●" if fc.get(k) else "○" for k in FACETS)
            if c == C_CITED:
                n = self.cited.get(p.id, 0)
                return str(n) if n else ""
            if c == C_PAGES:
                return str(p.page_count) if p.page_count else ""
            if c == C_ADDED:
                return p.added_at[:10]
            if c == C_READ:
                return (p.read_at or "")[:10]
        if role == SORT_ROLE:
            return {C_DOT: p.status, C_TITLE: p.title.lower(), C_AUTHORS: _short_authors(p.authors).lower(), C_YEAR: p.year or 0,
                    C_VENUE: p.venue.lower(), C_STATUS: list(STATUS_LABELS).index(p.status), C_PRIO: p.priority,
                    C_RATING: p.rating, C_TAGS: ", ".join(p.tags).lower(), C_CITED: self.cited.get(p.id, 0),
                    C_DEPTH: sum(1 for k in FACETS if self.facets.get(p.id, {}).get(k)),
                    C_PAGES: p.page_count, C_ADDED: p.added_at, C_READ: p.read_at or ""}[c]
        if role == Qt.UserRole and c == C_TAGS:
            return [(t, self.tag_colors.get(t, "#999")) for t in p.tags]
        if role == Qt.ForegroundRole:
            if c == C_DOT:
                return QColor(STATUS_COLORS[p.status])
            if c == C_RATING:
                return QColor("#e0a800")
            if c == C_PRIO and p.priority == 3:
                return QColor("#c62828")
            if c == C_TITLE and not p.file_path:
                return QColor("#777")
        if role == Qt.FontRole and c == C_TITLE:
            f = QFont()
            f.setBold(p.status == "to_read")
            f.setItalic(not p.file_path)
            return f
        if role == Qt.ToolTipRole and c == C_DEPTH:
            fc = self.facets.get(p.id, {})
            return "Reading depth — facets with at least one highlight:\n" + "\n".join(
                f"{'●' if fc.get(k) else '○'} {FACETS[k][0]} ({fc.get(k, 0)})" for k in FACETS)
        if role == Qt.ForegroundRole and c == C_DEPTH:
            return QColor("#2f6fdb")
        if role == Qt.ToolTipRole and c in (C_TITLE, C_AUTHORS, C_DOT):
            pdf = "" if p.file_path else "\n(no PDF attached — right-click → Attach PDF)"
            return f"{p.title}\n{p.authors}\n{p.venue} {p.year or ''}{pdf}\n\n{p.abstract[:500]}"
        if role == Qt.TextAlignmentRole and c in (C_YEAR, C_DOT, C_CITED, C_PAGES, C_DEPTH):
            return Qt.AlignCenter
        return None

    # drag support (ids) for dropping onto sidebar tags/collections
    def mimeTypes(self):
        return ["application/x-meinkorpus-ids"]

    def mimeData(self, indexes):
        ids = sorted({self.papers[ix.row()].id for ix in indexes})
        md = QMimeData()
        md.setData("application/x-meinkorpus-ids", ",".join(map(str, ids)).encode())
        return md


def _short_authors(a: str) -> str:
    from meinkorpus.core import metafix
    return metafix.short_authors(a)


class PaperTable(QTableView):
    current_paper_changed = Signal(object)  # Paper | None
    open_requested = Signal(object)         # Paper (double-click)
    tags_toggled = Signal()                 # after a number-key tag toggle

    def keyPressEvent(self, e):
        # Zotero-style: number keys 1–9 toggle the quick tags on the selected papers
        if Qt.Key_1 <= e.key() <= Qt.Key_9 and e.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
            quick = self.db.quick_tags()
            i = e.key() - Qt.Key_1
            if i < len(quick) and quick[i]:
                sel = self.selected_papers()
                if sel:
                    for p in sel:
                        self.db.toggle_tag(p.id, quick[i])
                    self.tags_toggled.emit()
                    return
        super().keyPressEvent(e)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.model_ = PaperModel(db)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model_)
        self.proxy.setSortRole(SORT_ROLE)
        self.setModel(self.proxy)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(28)
        self.setSortingEnabled(True)
        self.sortByColumn(C_ADDED, Qt.DescendingOrder)
        self.setItemDelegateForColumn(C_TAGS, TagChipDelegate(self))
        hh = self.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(C_TITLE, QHeaderView.Stretch)
        hh.setMinimumSectionSize(22)
        hh.setSectionsMovable(True)
        self._w = {C_DOT: 22, C_AUTHORS: 130, C_YEAR: 48, C_VENUE: 140, C_STATUS: 84, C_DEPTH: 78, C_PRIO: 60,
                   C_RATING: 62, C_TAGS: 150, C_CITED: 60, C_PAGES: 48, C_ADDED: 80, C_READ: 80}
        fm = hh.fontMetrics()
        for c in list(self._w):                    # a column is at least as wide as its (translated) header
            if c != C_DOT:
                self._w[c] = max(self._w[c], fm.horizontalAdvance(str(self.model_.headerData(c, Qt.Horizontal, Qt.DisplayRole) or "")) + 26)
        for c, w in self._w.items():
            self.setColumnWidth(c, w)
        self._user_hidden = set(DEFAULT_HIDDEN)
        for c in DEFAULT_HIDDEN:
            self.setColumnHidden(c, True)
        hh.sectionResized.connect(lambda c, _o, n: self._w.__setitem__(c, n) if n > 0 and c != C_TITLE and c in self._w else None)
        hh.setContextMenuPolicy(Qt.CustomContextMenu)
        hh.customContextMenuRequested.connect(self._header_menu)
        self.selectionModel().currentRowChanged.connect(self._on_row)
        self.doubleClicked.connect(lambda ix: self.open_requested.emit(self._paper_for(ix)))

    def _paper_for(self, proxy_ix) -> Paper | None:
        src = self.proxy.mapToSource(proxy_ix)
        return self.model_.paper_at(src.row()) if src.isValid() else None

    def _header_menu(self, pos):
        m = QMenu(self)
        for c in range(C_AUTHORS, len(COLS)):
            a = QAction(COLS[c], self, checkable=True, checked=not self.isColumnHidden(c))
            a.setChecked(c not in self._user_hidden)
            a.toggled.connect(lambda on, col=c: (self._user_hidden.discard(col) if on else self._user_hidden.add(col), self._fit_columns()))
            m.addAction(a)
        m.exec(self.horizontalHeader().mapToGlobal(pos))

    def _fit_columns(self):
        """The title keeps at least ~340 px: less important columns step aside when the list is narrow."""
        avail = self.viewport().width()
        show = [c for c in self._w if c not in self._user_hidden]
        for c in (C_ADDED, C_CITED, C_RATING, C_PRIO, C_READ, C_PAGES, C_VENUE, C_DEPTH, C_TAGS, C_STATUS):
            if avail - sum(self._w[x] for x in show) >= 340:
                break
            if c in show:
                show.remove(c)
        for c in self._w:
            hide = c not in show
            if self.isColumnHidden(c) != hide:
                self.setColumnHidden(c, hide)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_columns()

    def reload(self, keep_id: int | None = None) -> None:
        cur = keep_id if keep_id is not None else (self.current_paper().id if self.current_paper() else None)
        self.model_.reload()
        if cur is not None:
            for r in range(self.proxy.rowCount()):
                if self.proxy.index(r, 0).data(ID_ROLE) == cur:
                    self.selectRow(r)
                    self.scrollTo(self.proxy.index(r, C_TITLE))
                    return
        if self.proxy.rowCount():
            self.selectRow(0)
        else:
            self.current_paper_changed.emit(None)

    def set_filter(self, **f) -> None:
        self.model_.filter = f
        self.reload()

    def current_paper(self) -> Paper | None:
        ix = self.currentIndex()
        return self._paper_for(ix) if ix.isValid() else None

    def selected_papers(self) -> list[Paper]:
        rows = sorted({ix.row() for ix in self.selectionModel().selectedRows()})
        return [p for p in (self._paper_for(self.proxy.index(r, 0)) for r in rows) if p]

    def visible_papers(self) -> list[Paper]:
        return [p for p in (self._paper_for(self.proxy.index(r, 0)) for r in range(self.proxy.rowCount())) if p]

    def select_paper(self, pid: int) -> bool:
        for r in range(self.proxy.rowCount()):
            if self.proxy.index(r, 0).data(ID_ROLE) == pid:
                self.selectRow(r)
                self.scrollTo(self.proxy.index(r, C_TITLE))
                return True
        return False

    def _on_row(self, cur, _prev):
        self.current_paper_changed.emit(self._paper_for(cur) if cur.isValid() else None)
