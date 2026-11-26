"""Small reusable widgets."""
from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCompleter, QHBoxLayout, QLabel, QLineEdit, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget,
)


class TagLineEdit(QLineEdit):
    """Comma-separated tag editor with completion from existing tags."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("tags, comma separated")
        self._completer = QCompleter([], self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.setCompleter(self._completer)

    def set_known_tags(self, names: list[str]) -> None:
        self._completer.setModel(QStringListModel(names, self._completer))

    def tags(self) -> list[str]:
        seen, out = set(), []
        for t in self.text().split(","):
            t = t.strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
        return out

    def set_tags(self, names: list[str]) -> None:
        self.setText(", ".join(names))


class StarRating(QWidget):
    """Clickable 0–5 star rating."""
    changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0
        self.setFixedSize(5 * 18 + 4, 20)
        self.setCursor(Qt.PointingHandCursor)

    def value(self) -> int:
        return self._value

    def setValue(self, v: int) -> None:
        self._value = max(0, min(5, v))
        self.update()

    def mousePressEvent(self, e):
        star = int(e.position().x() // 18) + 1
        self.setValue(0 if star == self._value else star)
        self.changed.emit(self._value)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i in range(5):
            p.setPen(QPen(QColor("#e0a800") if i < self._value else QColor("#ccc"), 1.2))
            p.setBrush(QColor("#f5c518") if i < self._value else Qt.NoBrush)
            self._star(p, i * 18 + 9, 10, 8)

    @staticmethod
    def _star(p: QPainter, cx, cy, r):
        import math
        from PySide6.QtGui import QPolygonF
        from PySide6.QtCore import QPointF
        pts = []
        for k in range(10):
            ang = -math.pi / 2 + k * math.pi / 5
            rad = r if k % 2 == 0 else r * 0.45
            pts.append(QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        p.drawPolygon(QPolygonF(pts))


class TagChipDelegate(QStyledItemDelegate):
    """Draw tags as colored chips inside a table cell. Expects data = list[(name, color)]."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        tags = index.data(Qt.UserRole)
        if not tags:
            return super().paint(painter, option, index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        x = option.rect.x() + 4
        fm = painter.fontMetrics()
        for name, color in tags:
            w = fm.horizontalAdvance(name) + 14
            if x + w > option.rect.right():
                break
            painter.setPen(Qt.NoPen)
            c = QColor(color)
            c.setAlpha(70)
            painter.setBrush(c)
            painter.drawRoundedRect(x, option.rect.y() + 4, w, option.rect.height() - 8, 8, 8)
            painter.setPen(QColor("#333"))
            painter.drawText(x + 7, option.rect.y() + option.rect.height() / 2 + fm.ascent() / 2 - 2, name)
            x += w + 4
        painter.restore()


class StatusDot(QWidget):
    COLORS = {"to_read": "#9e9e9e", "reading": "#ff9800", "read": "#4caf50"}

    def __init__(self, status: str, label: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {self.COLORS.get(status, '#999')}")
        lay.addWidget(dot)
        lay.addWidget(QLabel(label))
        lay.addStretch()
