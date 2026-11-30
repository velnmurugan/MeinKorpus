"""Citation / relation graph of the library (QGraphicsView, simple force layout, no deps)."""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem, QGraphicsScene,
    QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from meinkorpus.core import references
from meinkorpus.core.db import RELATIONS, Database

STATUS_COLORS = {"to_read": "#b0bec5", "reading": "#ffb74d", "read": "#81c784"}
REL_COLORS = {"cites": "#546e7a", "related": "#7e57c2", "extends": "#26a69a", "contradicts": "#e53935", "same_topic": "#8d6e63"}


class _Node(QGraphicsEllipseItem):
    def __init__(self, pid, title: str, r: float, color: str, view: "GraphView", external: bool = False):
        super().__init__(-r, -r, 2 * r, 2 * r)
        self.pid, self.r, self.view, self.external = pid, r, view, external
        if external:
            self.setBrush(QBrush(QColor("#ffffff")))
            self.setPen(QPen(QColor("#90a4ae"), 1.2, Qt.DashLine))
        else:
            self.setBrush(QBrush(QColor(color)))
            self.setPen(QPen(QColor("#37474f"), 1.2))
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setZValue(2)
        self.setToolTip(title)
        self.setAcceptHoverEvents(True)
        self.full_title = title.split("\n")[0]
        self.label = QGraphicsSimpleTextItem(self.full_title[:38] + ("…" if len(self.full_title) > 38 else ""), self)
        f = QFont()
        f.setPointSize(9 if r >= 15 else 8 if r >= 11 else 7)
        f.setBold(r >= 18)
        self.label.setFont(f)
        self.label.setPos(r + 3, -7)
        self.label.setBrush(QColor("#263238" if r >= 11 else "#78909c"))
        self.important = r >= 12          # labels of small nodes hide when zoomed out
        self.edges: list[_Edge] = []

    def hoverEnterEvent(self, e):
        self.setZValue(5)
        self.label.setVisible(True)
        self.label.setText(self.full_title[:90])
        self._pen0 = self.pen()
        self.setPen(QPen(QColor("#2f6fdb"), 2.5))
        for ed in self.edges:
            ed.setPen(QPen(QColor("#2f6fdb"), 1.8))
            ed.setZValue(4)
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self.setZValue(2)
        self.label.setText(self.full_title[:38] + ("…" if len(self.full_title) > 38 else ""))
        self.setPen(self._pen0)
        self.view._apply_label_visibility()
        for ed in self.edges:
            ed.restore_pen()
            ed.setZValue(0)
        super().hoverLeaveEvent(e)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for e in self.edges:
                e.update_path()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, e):
        if self.external:
            self.view.work_activated.emit(self.pid)
        else:
            self.view.paper_activated.emit(self.pid)

    def mousePressEvent(self, e):
        if not self.external:
            self.view.paper_selected.emit(self.pid)
        super().mousePressEvent(e)


class _Edge(QGraphicsPathItem):
    def restore_pen(self):
        self.setPen(self._pen0)

    def __init__(self, a: _Node, b: _Node, relation: str, auto: bool):
        super().__init__()
        self.a, self.b, self.relation = a, b, relation
        pen = QPen(QColor(REL_COLORS.get(relation, "#78909c")), 1.4)
        if auto:
            pen.setStyle(Qt.DashLine)
        self.setPen(pen)
        self._pen0 = pen
        self.setZValue(1)
        self.setToolTip(f"{a.toolTip()[:40]}  {RELATIONS.get(relation, relation)}  {b.toolTip()[:40]}")
        a.edges.append(self)
        b.edges.append(self)
        self.update_path()

    def update_path(self):
        p1, p2 = self.a.pos(), self.b.pos()
        d = p2 - p1
        L = math.hypot(d.x(), d.y()) or 1.0
        u = QPointF(d.x() / L, d.y() / L)
        start = p1 + u * self.a.r
        end = p2 - u * (self.b.r + 2)
        path = QPainterPath(start)
        path.lineTo(end)
        # arrow head
        ang = math.atan2(u.y(), u.x())
        s = 8
        left = QPointF(end.x() - s * math.cos(ang - 0.45), end.y() - s * math.sin(ang - 0.45))
        right = QPointF(end.x() - s * math.cos(ang + 0.45), end.y() - s * math.sin(ang + 0.45))
        path.addPolygon(QPolygonF([end, left, right, end]))
        self.setPath(path)


class GraphView(QWidget):
    paper_selected = Signal(int)
    paper_activated = Signal(int)
    work_activated = Signal(str)      # external cited work (work_key) double-clicked

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.focus_id: int | None = None
        self.scene = QGraphicsScene(self)
        self.view = QGraphicsView(self.scene)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        self.view.setBackgroundBrush(QColor("#fafafa"))
        self.view.wheelEvent = self._wheel

        bar = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem("Graph", "graph")
        self.mode.addItem("Timeline (year × tag)", "timeline_tag")
        self.mode.addItem("Timeline (year × collection)", "timeline_list")
        self.mode.addItem("Timeline (year × status)", "timeline_status")
        self.mode.setToolTip("Timeline: every library paper as a dot at its year, one row per tag/collection/status; size = cited by your papers; dashed arcs = citations inside the library")
        self.mode.currentIndexChanged.connect(self.rebuild)
        bar.addWidget(self.mode)
        self.scope = QComboBox()
        self.scope.addItems(["Whole library", "Selected paper: direct links", "Selected paper: 2 hops"])
        self.scope.setProperty("mk_translate", True)
        self.scope.setToolTip("Select a paper in the table, then restrict the graph to its neighbourhood")
        self.scope.currentIndexChanged.connect(self.rebuild)
        self.ext = QComboBox()
        self.ext.addItem("No external works", 0)
        self.ext.addItem("External works cited ≥ 2×", 2)
        self.ext.addItem("External works cited ≥ 3×", 3)
        self.ext.addItem("All external works", 1)
        self.ext.setToolTip("Works cited in reference lists that are NOT in your library (hollow nodes). Run Paper → Extract references first.")
        self.ext.setCurrentIndex(1)
        self.ext.currentIndexChanged.connect(self.rebuild)
        self.only_linked = QCheckBox("Hide unlinked papers")
        self.only_linked.setChecked(True)
        self.only_linked.toggled.connect(self.rebuild)
        self.rel = QComboBox()
        self.rel.addItem("All relations", "")
        for k, v in RELATIONS.items():
            self.rel.addItem(v, k)
        self.rel.currentIndexChanged.connect(self.rebuild)
        relayout = QPushButton("Re-layout")
        relayout.clicked.connect(self.rebuild)
        fit = QPushButton("Fit")
        fit.clicked.connect(self.fit)
        bar.addWidget(self.scope)
        bar.addWidget(self.rel)
        bar.addWidget(self.ext)
        bar.addWidget(self.only_linked)
        bar.addStretch()
        bar.addWidget(relayout)
        bar.addWidget(fit)
        self.mode.currentIndexChanged.connect(lambda i: self.legend.setText(self._legend_text()))
        legend = QLabel("Filled node = paper in library (size = cited by library papers, colour = status: grey to read, orange reading, green read). "
                        "Hollow node = cited work you don't have (size = how many of your papers cite it; double-click → add as reference). "
                        "Dashed arrow = detected automatically. Drag nodes, wheel zooms, double-click opens.")
        legend.setObjectName("muted")
        legend.setWordWrap(True)
        self.legend = legend
        self._legend_graph = legend.text()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(self.view)
        lay.addWidget(legend)

    def _legend_text(self) -> str:
        if self.mode.currentData() == "graph":
            return self._legend_graph
        return ("Timeline: one dot per paper at its publication year, one row per tag / collection / status. "
                "Colour = status (grey to read, orange reading, green read), size = how many of your papers cite it, "
                "dashed arcs = citations inside your library. Hover shows the title; double-click opens. "
                "Thin years and empty rows show where the corpus has gaps.")

    def _wheel(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.view.scale(f, f)
        self._apply_label_visibility()

    def _apply_label_visibility(self):
        """Small nodes show their label only when zoomed in enough (keeps big graphs readable)."""
        z = self.view.transform().m11()
        if self.mode.currentData() != "graph":
            for it in self.scene.items():
                if isinstance(it, _Node):
                    it.label.setVisible(it.pid == self.focus_id)
            return
        n_nodes = sum(1 for it in self.scene.items() if isinstance(it, _Node))
        show_all = z >= 0.9 or n_nodes <= 40
        for it in self.scene.items():
            if isinstance(it, _Node):
                it.label.setVisible(show_all or it.important or it.pid == self.focus_id)

    def set_focus(self, pid: int | None):
        self.focus_id = pid
        if self.scope.currentIndex() >= 1:
            self.rebuild()

    def rebuild(self, *_):
        self.scene.clear()
        if self.mode.currentData() != "graph":
            self._build_timeline(self.mode.currentData())
            return
        papers = {p.id: p for p in self.db.list_papers()}
        links = self.db.all_links()
        rel = self.rel.currentData()
        if rel:
            links = [l for l in links if l["relation"] == rel]
        hops = {1: 1, 2: 2}.get(self.scope.currentIndex(), 0)
        if hops and self.focus_id in papers:
            keep = {self.focus_id}
            for _ in range(hops):
                keep |= {l["from_id"] for l in links if l["to_id"] in keep}
                keep |= {l["to_id"] for l in links if l["from_id"] in keep}
            papers = {k: v for k, v in papers.items() if k in keep}
            links = [l for l in links if l["from_id"] in keep and l["to_id"] in keep]
        elif self.only_linked.isChecked():
            linked = {l["from_id"] for l in links} | {l["to_id"] for l in links}
            papers = {k: v for k, v in papers.items() if k in linked}
        all_papers = {p.id: p for p in self.db.list_papers()}
        ext_min = self.ext.currentData() or 0
        ext_works = []
        if ext_min and (not rel or rel == "cites"):
            ext_works = references.cited_works(self.db, min_count=ext_min, only_missing=True)
            if hops and self.focus_id in all_papers:
                ext_works = [w for w in ext_works if any(c in papers for c in w["citing"])]
                if hops == 1:
                    ext_works = [w for w in ext_works if self.focus_id in w["citing"]]
        if not papers and ext_works:
            # library papers are unlinked among themselves but cite external works: show the citing ones
            papers = {pid: p for pid, p in all_papers.items() if any(pid in w["citing"] for w in ext_works)}
        ext_works = [w for w in ext_works if any(c in papers for c in w["citing"])][:120]
        if not papers:
            n_ext = len(references.cited_works(self.db, min_count=1, only_missing=True))
            msg = ("No links between your papers yet." + (f" {n_ext} cited works were extracted — choose 'All external works' above to see them, "
                   "or add the cited papers to the library." if n_ext else " Use Paper → Extract references, or add relations in the Related tab."))
            t = self.scene.addText(msg)
            t.setDefaultTextColor(QColor("#888"))
            return
        cited = self.db.cited_by_counts()
        nodes: dict = {}
        n = len(papers) + len(ext_works)
        R = 60 + 18 * n
        for i, (pid, p) in enumerate(papers.items()):
            r = 9 + 3 * min(cited.get(pid, 0), 6)
            node = _Node(pid, p.title, r, STATUS_COLORS[p.status], self)
            ang = 2 * math.pi * i / n
            node.setPos(R * math.cos(ang) + random.uniform(-20, 20), R * math.sin(ang) + random.uniform(-20, 20))
            if pid == self.focus_id:
                node.setPen(QPen(QColor("#2f6fdb"), 3))
            self.scene.addItem(node)
            nodes[pid] = node
        for j, w in enumerate(ext_works):
            r = 6 + 3 * min(w["n"], 6)
            label = f"{(w['authors'].split(';')[0].split(',')[0] if w['authors'] else '?')} ({w['year'] or 'n.d.'}) {w['title'][:30]}"
            node = _Node(w["work_key"], f"{w['title']}\n{w['authors']} ({w['year'] or 'n.d.'})\ncited by {w['n']} of your papers", r, "#fff", self, external=True)
            node.label.setText(label)
            node.label.setBrush(QColor("#607d8b"))
            ang = 2 * math.pi * (len(papers) + j) / n
            node.setPos(R * math.cos(ang), R * math.sin(ang))
            self.scene.addItem(node)
            nodes[w["work_key"]] = node
        ext_links = [{"from_id": c, "to_id": w["work_key"], "relation": "cites", "auto": 1} for w in ext_works for c in w["citing"] if c in nodes]
        for l in links + ext_links:
            if l["from_id"] in nodes and l["to_id"] in nodes:
                self.scene.addItem(_Edge(nodes[l["from_id"]], nodes[l["to_id"]], l["relation"], bool(l["auto"])))
        self._force_layout(nodes, links + ext_links)
        self.fit()
        self._apply_label_visibility()

    def _build_timeline(self, kind: str):
        papers = [p for p in self.db.list_papers() if p.year]
        if not papers:
            t = self.scene.addText("No papers with a year yet.")
            t.setDefaultTextColor(QColor("#888"))
            return
        # rows
        if kind == "timeline_tag":
            tags = sorted(self.db.all_tags(), key=lambda t: -t["n"])[:14]
            rows = [t["name"] for t in tags] + ["(no tag)"]
            row_of = lambda p: [t for t in p.tags if t in rows] or ["(no tag)"]  # noqa: E731
        elif kind == "timeline_list":
            lists = self.db.list_tree()
            names = {l["id"]: l["name"] for l in lists}
            rows = [l["name"] for l in lists][:14] + ["(no collection)"]
            row_of = lambda p: [names[l] for l in self.db.lists_of(p.id) if names.get(l) in rows] or ["(no collection)"]  # noqa: E731
        else:
            from meinkorpus.core.db import STATUS_LABELS
            rows = list(STATUS_LABELS.values())
            row_of = lambda p: [STATUS_LABELS[p.status]]  # noqa: E731
        years = sorted({p.year for p in papers})
        y0, y1 = years[0], years[-1]
        span = max(1, y1 - y0)
        W = max(1000, 110 * (span + 1))
        X0, TOP, COLS, DX, DY = 190, 40, 5, 15, 15
        cited = self.db.cited_by_counts()
        import collections, math
        per: dict[tuple[int, int], int] = collections.defaultdict(int)
        for r, name in enumerate(rows):
            for p in papers:
                if name in row_of(p):
                    per[(r, p.year)] += 1
        row_h = [max(44, 20 + DY * math.ceil(max([per[(r, yr)] for yr in years] + [1]) / COLS)) for r in range(len(rows))]
        row_y = [TOP + sum(row_h[:r]) for r in range(len(rows))]
        H = TOP + sum(row_h)
        pen_grid = QPen(QColor("#e0e4e8"), 1, Qt.DashLine)
        for yr in range(y0, y1 + 1):
            x = X0 + (yr - y0) / span * (W - X0 - 40)
            self.scene.addLine(x, TOP - 10, x, H, pen_grid)
            t = self.scene.addText(str(yr))
            t.setDefaultTextColor(QColor("#607d8b"))
            t.setPos(x - 16, TOP - 34)
        nodes: dict[int, _Node] = {}
        slot_used: dict[tuple[int, int], int] = collections.defaultdict(int)
        for r, name in enumerate(rows):
            y = row_y[r] + row_h[r] / 2
            self.scene.addLine(X0 - 10, row_y[r] + row_h[r], W, row_y[r] + row_h[r], QPen(QColor("#eceff1"), 1))
            lab = self.scene.addText(name[:26])
            lab.setDefaultTextColor(QColor("#37474f"))
            lab.setPos(8, y - 10)
            for p in papers:
                if name not in row_of(p):
                    continue
                k = slot_used[(r, p.year)]
                slot_used[(r, p.year)] += 1
                n_here = per[(r, p.year)]
                n_rows = math.ceil(n_here / COLS)
                x = X0 + (p.year - y0) / span * (W - X0 - 40) + (k % COLS) * DX
                yy = row_y[r] + 12 + (k // COLS) * DY + (row_h[r] - 20 - n_rows * DY) / 2
                rad = 6 + 2.5 * min(cited.get(p.id, 0), 6)
                node = _Node(p.id, p.title, rad, STATUS_COLORS[p.status], self)
                node.label.setVisible(False)
                node.important = False
                node.setFlag(QGraphicsItem.ItemIsMovable, False)
                node.setPos(x, yy)
                if p.id == self.focus_id:
                    node.setPen(QPen(QColor("#2f6fdb"), 3))
                self.scene.addItem(node)
                nodes.setdefault(p.id, node)
        for l in self.db.all_links():
            if l["relation"] == "cites" and l["from_id"] in nodes and l["to_id"] in nodes:
                e = _Edge(nodes[l["from_id"]], nodes[l["to_id"]], "cites", bool(l["auto"]))
                e.setOpacity(0.35)
                self.scene.addItem(e)
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-20, -20, 40, 20))
        self.view.resetTransform()
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)
        if self.view.transform().m11() > 1.3:
            self.view.resetTransform()
            self.view.scale(1.3, 1.3)

    def _force_layout(self, nodes: dict[int, _Node], links: list[dict], iters: int = 250):
        ids = list(nodes)
        pos = {i: [nodes[i].pos().x(), nodes[i].pos().y()] for i in ids}
        adj = [(l["from_id"], l["to_id"]) for l in links if l["from_id"] in nodes and l["to_id"] in nodes]
        k = 90.0
        for it in range(iters):
            temp = 12.0 * (1 - it / iters) + 0.5
            disp = {i: [0.0, 0.0] for i in ids}
            for a_i, a in enumerate(ids):
                for b in ids[a_i + 1:]:
                    dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
                    d2 = dx * dx + dy * dy + 0.01
                    f = k * k / d2 * 1.2
                    disp[a][0] += dx * f / math.sqrt(d2) * 10
                    disp[a][1] += dy * f / math.sqrt(d2) * 10
                    disp[b][0] -= dx * f / math.sqrt(d2) * 10
                    disp[b][1] -= dy * f / math.sqrt(d2) * 10
            for a, b in adj:
                dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
                d = math.hypot(dx, dy) + 0.01
                f = d * d / k * 0.02
                disp[a][0] -= dx / d * f
                disp[a][1] -= dy / d * f
                disp[b][0] += dx / d * f
                disp[b][1] += dy / d * f
            for i in ids:
                dx, dy = disp[i]
                d = math.hypot(dx, dy) or 1.0
                step = min(d, temp)
                pos[i][0] += dx / d * step
                pos[i][1] += dy / d * step
        for i in ids:
            nodes[i].setPos(pos[i][0], pos[i][1])

    def fit(self):
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-60, -40, 160, 40))
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)
        if self.view.transform().m11() > 1.6:
            self.view.resetTransform()
            self.view.scale(1.6, 1.6)
        self._apply_label_visibility()
