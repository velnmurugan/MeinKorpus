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

from paperdesk.core.db import RELATIONS, Database

STATUS_COLORS = {"to_read": "#b0bec5", "reading": "#ffb74d", "read": "#81c784"}
REL_COLORS = {"cites": "#546e7a", "related": "#7e57c2", "extends": "#26a69a", "contradicts": "#e53935", "same_topic": "#8d6e63"}


class _Node(QGraphicsEllipseItem):
    def __init__(self, pid: int, title: str, r: float, color: str, view: "GraphView"):
        super().__init__(-r, -r, 2 * r, 2 * r)
        self.pid, self.r, self.view = pid, r, view
        self.setBrush(QBrush(QColor(color)))
        self.setPen(QPen(QColor("#37474f"), 1.2))
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setZValue(2)
        self.setToolTip(title)
        self.label = QGraphicsSimpleTextItem(title[:38] + ("…" if len(title) > 38 else ""), self)
        f = QFont()
        f.setPointSize(8)
        self.label.setFont(f)
        self.label.setPos(r + 3, -7)
        self.edges: list[_Edge] = []

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for e in self.edges:
                e.update_path()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, e):
        self.view.paper_activated.emit(self.pid)

    def mousePressEvent(self, e):
        self.view.paper_selected.emit(self.pid)
        super().mousePressEvent(e)


class _Edge(QGraphicsPathItem):
    def __init__(self, a: _Node, b: _Node, relation: str, auto: bool):
        super().__init__()
        self.a, self.b, self.relation = a, b, relation
        pen = QPen(QColor(REL_COLORS.get(relation, "#78909c")), 1.4)
        if auto:
            pen.setStyle(Qt.DashLine)
        self.setPen(pen)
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
        self.scope = QComboBox()
        self.scope.addItems(["Whole library", "Neighbourhood of selected paper"])
        self.scope.currentIndexChanged.connect(self.rebuild)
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
        bar.addWidget(self.only_linked)
        bar.addStretch()
        bar.addWidget(relayout)
        bar.addWidget(fit)
        legend = QLabel("Node size = cited by papers in library · colour = status (grey to read, orange reading, green read) · "
                        "dashed = detected automatically · drag nodes, double-click opens paper")
        legend.setObjectName("muted")
        legend.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(self.view)
        lay.addWidget(legend)

    def _wheel(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.view.scale(f, f)

    def set_focus(self, pid: int | None):
        self.focus_id = pid
        if self.scope.currentIndex() == 1:
            self.rebuild()

    def rebuild(self, *_):
        self.scene.clear()
        papers = {p.id: p for p in self.db.list_papers()}
        links = self.db.all_links()
        rel = self.rel.currentData()
        if rel:
            links = [l for l in links if l["relation"] == rel]
        if self.scope.currentIndex() == 1 and self.focus_id in papers:
            keep = {self.focus_id}
            keep |= {l["from_id"] for l in links if l["to_id"] == self.focus_id}
            keep |= {l["to_id"] for l in links if l["from_id"] == self.focus_id}
            papers = {k: v for k, v in papers.items() if k in keep}
            links = [l for l in links if l["from_id"] in keep and l["to_id"] in keep]
        elif self.only_linked.isChecked():
            linked = {l["from_id"] for l in links} | {l["to_id"] for l in links}
            papers = {k: v for k, v in papers.items() if k in linked}
        if not papers:
            t = self.scene.addText("No links yet. Use Paper → Detect citations, or add relations in the Related tab.")
            t.setDefaultTextColor(QColor("#888"))
            return
        cited = self.db.cited_by_counts()
        nodes: dict[int, _Node] = {}
        n = len(papers)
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
        for l in links:
            if l["from_id"] in nodes and l["to_id"] in nodes:
                self.scene.addItem(_Edge(nodes[l["from_id"]], nodes[l["to_id"]], l["relation"], bool(l["auto"])))
        self._force_layout(nodes, links)
        self.fit()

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
