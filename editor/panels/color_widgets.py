"""Curves editor and color wheel widgets for the Color panel."""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import QSizePolicy, QWidget

from ..color import curve_values

CHANNEL_COLORS = {"master": "#e6e6e6", "red": "#ff5a5a", "green": "#5ad46a", "blue": "#5a9cff"}
IDENTITY = [[0.0, 0.0], [1.0, 1.0]]


class CurveEditor(QWidget):
    """RGB curves: click to add a point, drag to move, right-click (or drag out) to delete,
    double-click empty space to reset the channel."""
    edited = pyqtSignal(str, object)     # channel, points (None = identity) — live while dragging
    finished = pyqtSignal()

    PAD = 8

    def __init__(self):
        super().__init__()
        self.curves: dict[str, list] = {k: [list(p) for p in IDENTITY] for k in CHANNEL_COLORS}
        self.channel = "master"
        self._drag = None
        # fixed height: resizing with the width would fight the scroll area's scrollbar (layout loop)
        self.setFixedHeight(236)
        self.setMinimumWidth(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip("Click to add a point • drag to adjust • right-click a point to delete • "
                        "double-click empty space to reset")

    def sizeHint(self):
        return QSize(240, 240)

    # data -------------------------------------------------------------------
    def set_curves(self, d: dict):
        for k in CHANNEL_COLORS:
            pts = d.get(k)
            self.curves[k] = [list(p) for p in pts] if pts else [list(p) for p in IDENTITY]
        self.update()

    def set_channel(self, ch: str):
        self.channel = ch
        self.update()

    def _pts(self):
        return self.curves[self.channel]

    def _emit(self):
        pts = self._pts()
        ident = len(pts) == 2 and all(abs(x - y) < 1e-4 for x, y in pts)
        self.edited.emit(self.channel, None if ident else [[round(x, 4), round(y, 4)] for x, y in pts])

    # geometry -----------------------------------------------------------------
    def _area(self) -> QRectF:
        s = min(self.width(), self.height()) - 2 * self.PAD
        return QRectF((self.width() - s) / 2, self.PAD, s, s)

    def _to_px(self, x, y) -> QPointF:
        a = self._area()
        return QPointF(a.left() + x * a.width(), a.bottom() - y * a.height())

    def _from_px(self, p: QPointF):
        a = self._area()
        return (p.x() - a.left()) / a.width(), (a.bottom() - p.y()) / a.height()

    def _hit(self, pos: QPointF):
        for i, (x, y) in enumerate(self._pts()):
            q = self._to_px(x, y)
            if abs(q.x() - pos.x()) < 7 and abs(q.y() - pos.y()) < 7:
                return i
        return None

    # painting -----------------------------------------------------------------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        a = self._area()
        p.fillRect(a, QColor("#161616"))
        p.setPen(QPen(QColor("#2e2e2e"), 1))
        for i in range(1, 4):
            p.drawLine(QPointF(a.left() + a.width() * i / 4, a.top()), QPointF(a.left() + a.width() * i / 4, a.bottom()))
            p.drawLine(QPointF(a.left(), a.top() + a.height() * i / 4), QPointF(a.right(), a.top() + a.height() * i / 4))
        p.setPen(QPen(QColor("#3a3a3a"), 1, Qt.PenStyle.DashLine))
        p.drawLine(self._to_px(0, 0), self._to_px(1, 1))
        # inactive modified channels, faint
        for ch, col in CHANNEL_COLORS.items():
            if ch != self.channel and not self._is_identity(ch):
                c = QColor(col)
                c.setAlpha(90)
                self._draw_curve(p, ch, QPen(c, 1.2))
        self._draw_curve(p, self.channel, QPen(QColor(CHANNEL_COLORS[self.channel]), 1.8))
        p.setPen(QPen(QColor(CHANNEL_COLORS[self.channel]), 1.5))
        p.setBrush(QColor("#161616"))
        for x, y in self._pts():
            q = self._to_px(x, y)
            p.drawRect(QRectF(q.x() - 3.5, q.y() - 3.5, 7, 7))
        p.setPen(QPen(QColor("#3a3a3a"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(a)
        p.end()

    def _is_identity(self, ch):
        pts = self.curves[ch]
        return len(pts) == 2 and all(abs(x - y) < 1e-4 for x, y in pts)

    def _draw_curve(self, p: QPainter, ch: str, pen: QPen):
        ys = curve_values(self.curves[ch], 96)
        path = QPainterPath(self._to_px(0, float(ys[0])))
        for i, y in enumerate(ys[1:], 1):
            path.lineTo(self._to_px(i / 95, float(y)))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    # mouse ----------------------------------------------------------------------
    def mousePressEvent(self, e):
        pos = e.position()
        i = self._hit(pos)
        pts = self._pts()
        if e.button() == Qt.MouseButton.RightButton:
            if i is not None and 0 < i < len(pts) - 1:
                pts.pop(i)
                self._emit()
                self.finished.emit()
                self.update()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if i is None:
            x, y = self._from_px(pos)
            if not (0 < x < 1):
                return
            x = min(max(x, 0.0), 1.0)
            pts.append([x, min(max(y, 0.0), 1.0)])
            pts.sort(key=lambda q: q[0])
            i = next(k for k, q in enumerate(pts) if q[0] == x)
            self._emit()
        self._drag = i
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is None:
            self.setCursor(Qt.CursorShape.SizeAllCursor if self._hit(pos) is not None else Qt.CursorShape.CrossCursor)
            return
        pts = self._pts()
        i = self._drag
        x, y = self._from_px(pos)
        a = self._area()
        if 0 < i < len(pts) - 1 and (pos.y() < a.top() - 24 or pos.y() > a.bottom() + 24):
            pts.pop(i)             # dragged out of the box: delete the point
            self._drag = None
            self._emit()
            self.update()
            return
        if i == 0:
            x = 0.0
        elif i == len(pts) - 1:
            x = 1.0
        else:
            x = min(max(x, pts[i - 1][0] + 0.01), pts[i + 1][0] - 0.01)
        pts[i] = [x, min(max(y, 0.0), 1.0)]
        self._emit()
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None or e.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.finished.emit()

    def mouseDoubleClickEvent(self, e):
        if self._hit(e.position()) is None:
            self.curves[self.channel] = [list(p) for p in IDENTITY]
            self._emit()
            self.finished.emit()
            self.update()


class SelectiveCurve(CurveEditor):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(145)
        self.load("curve_hue_sat", None)

    def load(self, key, points):
        self.channel = key
        self._drag = None
        self.curves[key] = [list(p) for p in points] if points else [[0., .5], [1., .5]]
        self.update()

    def _area(self):
        return QRectF(9, 8, self.width()-18, self.height()-26)

    def _emit(self):
        pts = self._pts()
        if self.channel.startswith("curve_hue_"):
            if self._drag == len(pts)-1:
                pts[0][1] = pts[-1][1]
            else:
                pts[-1][1] = pts[0][1]
        self.edited.emit(self.channel, [list(p) for p in pts])

    def reset(self):
        self.load(self.channel, None)
        self.edited.emit(self.channel, None)
        self.finished.emit()

    def mouseDoubleClickEvent(self, e):
        if self._hit(e.position()) is None:
            self.reset()

    def sample(self, x):
        from ..color import selective_values
        pts = self._pts()
        wrap = self.channel.startswith("curve_hue_")
        positions = [(x+k)%1 if wrap else max(0., min(1., x+k)) for k in (-.075, 0., .075)]
        for pos in positions:
            if not any(abs(px-pos) < .01 for px, _ in pts):
                pts.append([pos, float(selective_values(self.channel, pts, pos))])
                pts.sort()
        self._emit()
        self.finished.emit()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self._area()
        p.fillRect(area, QColor("#181818"))
        p.setPen(QPen(QColor("#414141"), 1))
        for v in (.25, .5, .75):
            p.drawLine(self._to_px(v, 0), self._to_px(v, 1))
            p.drawLine(self._to_px(0, v), self._to_px(1, v))
        for i in range(int(area.width())):
            x = i/area.width()
            if self.channel == "curve_luma_sat":
                color = QColor.fromRgbF(x, x, x)
            elif self.channel == "curve_sat_sat":
                color = QColor.fromHsvF(.55, x, 1.)
            else:
                color = QColor.fromHsvF(x, 1., 1.)
            p.fillRect(QRectF(area.left()+i, area.bottom()+3, 1., 8.), color)
        p.setPen(QPen(QColor("#d5dbe0"), 1.6))
        pts = [self._to_px(x, y) for x,y in self._pts()]
        for a,b in zip(pts, pts[1:]):
            p.drawLine(a,b)
        p.setBrush(QColor("#388bdf"))
        for q in pts:
            p.drawEllipse(q, 3.5, 3.5)
        p.end()


class ColorWheel(QWidget):
    """Hue/saturation wheel: drag the puck to tint, double-click to reset."""
    edited = pyqtSignal(float, float)    # dx, dy in the unit disc (y up), live
    resetRequested = pyqtSignal()        # double-click: the panel also zeroes the brightness slider
    finished = pyqtSignal()

    def __init__(self, size: int = 96):
        super().__init__()
        self.dx = self.dy = 0.0
        self._dragging = False
        self.setFixedSize(size, size)
        self.setToolTip("Drag to tint • double-click to reset")

    def set_offset(self, dx: float, dy: float):
        self.dx, self.dy = dx, dy
        self.update()

    def _geom(self):
        r = min(self.width(), self.height()) / 2 - 3
        return QPointF(self.width() / 2, self.height() / 2), r

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c, r = self._geom()
        cg = QConicalGradient(c, 0)
        for i in range(13):           # counter-clockwise from 3 o'clock, same as color.wheel_tint
            cg.setColorAt(i / 12, QColor.fromHsvF((i / 12) % 1.0, 0.75, 0.62))
        p.setPen(QPen(QColor("#111"), 1.5))
        p.setBrush(QBrush(cg))
        p.drawEllipse(c, r, r)
        rg = QRadialGradient(c, r)
        rg.setColorAt(0, QColor(70, 70, 70, 255))
        rg.setColorAt(1, QColor(70, 70, 70, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(rg))
        p.drawEllipse(c, r, r)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        p.drawLine(QPointF(c.x() - 5, c.y()), QPointF(c.x() + 5, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 5), QPointF(c.x(), c.y() + 5))
        puck = QPointF(c.x() + self.dx * r, c.y() - self.dy * r)
        p.setPen(QPen(QColor("white"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(puck, 4.5, 4.5)
        p.end()

    def _set_from(self, pos: QPointF, fine: bool):
        c, r = self._geom()
        dx, dy = (pos.x() - c.x()) / r, -(pos.y() - c.y()) / r
        if fine and self._last is not None:      # Shift: finer movement
            dx = self.dx + (dx - self._last[0]) * 0.2
            dy = self.dy + (dy - self._last[1]) * 0.2
            self._last = ((pos.x() - c.x()) / r, -(pos.y() - c.y()) / r)
        else:
            self._last = (dx, dy)
        n = math.hypot(dx, dy)
        if n > 1:
            dx, dy = dx / n, dy / n
        self.dx, self.dy = dx, dy
        self.edited.emit(dx, dy)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._last = None
            self._set_from(e.position(), False)

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._set_from(e.position(), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            self.finished.emit()

    def mouseDoubleClickEvent(self, e):
        self.dx = self.dy = 0.0
        self.edited.emit(0.0, 0.0)
        self.resetRequested.emit()
        self.finished.emit()
        self.update()
