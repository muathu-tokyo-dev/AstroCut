"""Effect Controls: thuộc tính bên trái, một timeline keyframe chung bên phải (như Premiere)."""
from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, QEvent, QMimeData, QObject, QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QActionGroup, QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                             QInputDialog, QLabel, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                             QToolButton, QVBoxLayout, QWidget)

import copy
import math

from .. import fx_presets, theme
from ..effects import EFFECT_DEFS, fx_attr
from ..model import (BLEND_MODES, CURVE_MODES, INTERPOLATIONS, MASK_DEFAULT, POS_ATTRS, SPATIAL_MODES, TRANSITIONS,
                     Clip, key_infl, key_interp, key_tangent, keys_velocity)
from ..session import Session
from ..transitions import bounded_duration, video_edge, video_target
from ..widgets import ScrubSpin, Section

FX_MIME = "application/x-astrocut-fx"     # an effect section header dragged to reorder the stack


class _FxHeaderDrag(QObject):
    """Drag an effect's section header onto another effect's header to move it there."""

    def __init__(self, ec: "EffectControls", fid: str):
        super().__init__(ec)
        self.ec, self.fid, self._p0 = ec, fid, None

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._p0 = e.position().toPoint()
        elif t == QEvent.Type.MouseMove and self._p0 is not None and e.buttons() & Qt.MouseButton.LeftButton:
            if (e.position().toPoint() - self._p0).manhattanLength() >= QApplication.startDragDistance():
                self._p0 = None
                md = QMimeData()
                md.setData(FX_MIME, self.fid.encode("utf-8"))
                drag = QDrag(obj)
                drag.setMimeData(md)
                drag.setPixmap(obj.grab())
                drag.exec(Qt.DropAction.MoveAction)
                return True
        elif t == QEvent.Type.MouseButtonRelease:
            self._p0 = None
        elif t in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if e.mimeData().hasFormat(FX_MIME):
                e.acceptProposedAction()
                return True
        elif t == QEvent.Type.Drop and e.mimeData().hasFormat(FX_MIME):
            src = bytes(e.mimeData().data(FX_MIME)).decode("utf-8")
            below = e.position().y() > obj.height() / 2
            e.acceptProposedAction()
            self.ec.fx_drop(src, self.fid, below)
            return True
        return False
LANE_PAD = 10          # px margin left / right of the clip span in the keyframe area
# default of each built-in property (the reset button at the end of its row)
DEFAULTS = {"pos_x": 0.5, "pos_y": 0.5, "scale": 1.0, "rotation": 0.0, "anchor_x": 0.5, "anchor_y": 0.5,
            "opacity": 1.0, "remap": 1.0, "volume": 1.0, "pan": 0.0, "audio_fade_in": 0.0, "audio_fade_out": 0.0}
MOTION_ATTRS = ("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y")


def draw_key(p: QPainter, x: float, y: float, mode: str):
    """Keyframe glyph: ◆ linear, ● bezier / auto / continuous, ■ hold, half-round for ease in / ease out."""
    if mode in ("auto_bezier", "continuous"):
        mode = "bezier"
    if mode == "linear":
        p.drawPolygon(QPolygonF([QPointF(x, y - 6), QPointF(x + 5, y), QPointF(x, y + 6), QPointF(x - 5, y)]))
    elif mode == "hold":
        p.drawRect(QRectF(x - 4, y - 5, 8, 10))
    elif mode == "bezier":
        p.drawEllipse(QPointF(x, y), 5, 5)
    else:  # ease in: round on the left (arrival); ease out: round on the right (departure)
        left_round = mode == "ease_in"
        p.drawChord(QRectF(x - 5, y - 5, 10, 10), (90 if left_round else -90) * 16, 180 * 16)
        sx = 1 if left_round else -1
        p.drawPolygon(QPolygonF([QPointF(x, y - 5), QPointF(x + 5 * sx, y), QPointF(x, y + 5)]))


class _AttrKeys:
    """Per-property handle kept in EffectControls.rows[attr][2] (menu actions for one property)."""

    def __init__(self, lanes: "KeyLanes", attr: str, prev, nxt):
        self.lanes, self.attr = lanes, attr
        self.prev, self.nxt = prev, nxt

    def sync_navigation(self, clip, keys, t):
        keys = self.lanes.visible_keys(clip, keys or [])
        # Keys are sorted. Use the same tolerance as on_nav, including at a key.
        self.prev.setEnabled(bool(keys and keys[0][0] < t - 1e-3))
        self.nxt.setEnabled(bool(keys and keys[-1][0] > t + 1e-3))

    def _set_interp(self, t_rel, mode):
        c, attr = self.lanes.ec.target(self.attr)
        if c is None:
            return
        keys = c.keyframes.get(attr, [])
        for k in (keys if t_rel is None else [c.key_at(attr, t_rel)]):
            if k is not None:
                c.set_interp(attr, k[0], mode)
        self.lanes.s.commit()
        self.lanes.update()

    def update(self):
        self.lanes.update()


class EcRuler(QWidget):
    """Time ruler above the keyframe area: click / drag to move the playhead smoothly."""

    def __init__(self, lanes: "KeyLanes"):
        super().__init__()
        self.lanes = lanes
        self.setFixedHeight(39)
        self.setMouseTracking(False)
        self._drag = False

    def ticks(self, metrics, clip):
        """Frame-aligned ticks with independent spacing for measured labels."""
        lanes, clock = self.lanes, self.lanes.s.project.clock
        a, b = lanes.span()
        dx, fps = self._dx(), clock.fps
        frame_px = lanes.pps() / fps
        if frame_px <= 0:
            return
        width = max(metrics.horizontalAdvance(clock.show(clip.start + t)) for t in (a, b)) + 16
        steps = [1, 2, 5, 10, 15, 20, 25, 30, 50]
        steps.extend(clock.base * n for n in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600))
        major = next((n for n in sorted(set(steps)) if n * frame_px >= width), steps[-1])
        while major * frame_px < width:
            major *= 2
        count = min(48, max(1, int(major * frame_px / 4)))
        minor = major // next(n for n in range(count, 0, -1) if major % n == 0)
        limit = 0
        for i in range(math.ceil(a * fps / minor - 1e-7) * minor, math.floor(b * fps + 1e-6)+1, minor):
            x = round(lanes.x_of(i / fps) + dx)
            label = ""
            if i % major == 0:
                text = clock.show(clip.start + i / fps)
                end = x + 2 + metrics.horizontalAdvance(text)
                if limit <= x + 2 and end <= self.width():
                    label, limit = text, end + 12
            yield x, i % major == 0, label

    def _dx(self) -> float:
        return self.lanes.mapToGlobal(QPoint(0, 0)).x() - self.mapToGlobal(QPoint(0, 0)).x()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        c = self.lanes.s.primary()
        L = self.lanes
        if c is None or not L.isVisible():
            p.end()
            return
        dx = self._dx()
        x0, x1 = max(-1., L.x_of(0) + dx), min(self.width()+1., L.x_of(c.duration) + dx)
        f = QFont(theme.UI_FONT)
        f.setPixelSize(10)
        p.setFont(f)
        for x, major, label in self.ticks(p.fontMetrics(), c):
            p.setPen(QColor("#969696" if major else "#565656"))
            p.drawLine(x, 13 if major else 17, x, 21)
            if label:
                p.setPen(QColor("#cccccc"))
                p.drawText(x + 2, 11, label)
        if x1 > x0:
            color = {"audio": "#307048", "text": "#c675bd", "shape": "#c675bd"}.get(c.kind, "#398995")
            p.fillRect(QRectF(x0, 22, x1-x0, 16), QColor(color))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#161616" if c.kind in ("text", "shape") else "#ffffff"))
            width = max(0, int(x1-x0-8))
            p.drawText(QRectF(x0 + 4, 22, width, 16), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(c.name, Qt.TextElideMode.ElideRight, width))
        ph = self.lanes.s.playhead - c.start
        if -1e-6 <= ph <= c.duration + 1e-6:
            x = L.x_of(ph) + dx
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setBrush(QColor(theme.PLAYHEAD))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([QPointF(x - 5, 13), QPointF(x + 6, 13), QPointF(x + 0.5, 22)]))
            p.setPen(QPen(QColor(theme.PLAYHEAD), 1))
            p.drawLine(QPointF(x + 0.5, 18), QPointF(x + 0.5, self.height()))
        p.end()

    def _seek(self, x):
        c = self.lanes.s.primary()
        if c is not None:
            t = self.lanes.t_of(x - self._dx())
            self.lanes.s.set_playhead(c.start + max(0.0, min(c.duration, t)))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            if getattr(win, "playing", False):
                win.stop()
            self.lanes.setFocus(Qt.FocusReason.MouseFocusReason)
            self._drag = True
            self._seek(e.position().x())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._seek(e.position().x())

    def mouseReleaseEvent(self, e):
        self._drag = False


class GraphScale(QWidget):
    """Scales share the property's grid row, outside the draggable curves."""
    def __init__(self, ec, key, spacer):
        super().__init__()
        self.ec, self.key, self.spacer = ec, key, spacer
        default = (64, 60) if key == "scale" else (100, 92)
        self.set_heights(*ec.graph_sizes.get(key, default))
        self.setToolTip("Double-click Velocity to edit a selected keyframe or one at the playhead.")

    def set_heights(self, value, velocity):
        self.value_h, self.velocity_h = value, velocity
        height = value + velocity + 24
        self.spacer.setFixedHeight(height)
        self.setFixedHeight(height)
        self.update()

    def current(self):
        c, a = self.ec.target(self.key)
        keys = c.keyframes.get(a, [])
        t = self.ec.s.playhead - c.start
        lanes = self.ec.lanes
        hit = c.key_at(a, t)
        if hit is None or not lanes.key_visible(c, hit):
            hit = next((k for k in lanes.visible_keys(c, keys) if id(k) in lanes.sel), None)
        return c, a, keys, t, hit

    def mouseDoubleClickEvent(self, event):
        if event.position().y() > self.value_h + 8 and event.button() == Qt.MouseButton.LeftButton:
            hit = self.current()[-1]
            if hit is not None:
                self.ec.lanes.velocity_dialog(self.key, hit)

    def paintEvent(self, event):
        if self.key not in self.ec.rows or not self.ec.s.primary():
            return
        lanes = self.ec.lanes
        c, a, keys, t, hit = self.current()
        spin, factor = self.ec.rows[self.key][:2]
        lo, hi = lanes._range(c, self.key)
        top = lanes._vel_scale(self.key)
        unit = lanes.vel_unit(self.key)
        value = c.value(a, c.start + t) * factor
        side = "i" if keys and abs(t - keys[-1][0]) < 1e-6 else "o"
        drag = lanes._drag or {}
        influence = None
        if drag.get("attr") == self.key and drag["mode"] in ("vel", "speed", "handle"):
            key, side = drag["k"], drag["side"]
            t, value = key[0], key[1] * factor
            index = next((j for j, k in enumerate(keys) if k is key), None)
            if index is not None:
                influence = key_tangent(keys, index, side)[0] * 100
        speed = keys_velocity(keys, t, side) * factor
        if not lanes.signed_velocity:
            speed = abs(speed)
        p = QPainter(self)
        f = QFont(theme.UI_FONT)
        f.setPixelSize(11)
        p.setFont(f)
        w = self.width() - 5
        for y, h, name, low, high, readout in (
                (4, self.value_h, "Value", lo, hi, f"{value:.1f}{spin.suffix()}"),
                (self.value_h + 16, self.velocity_h, "Velocity", -top if lanes.signed_velocity else 0., top, f"{speed:.1f} {unit}")):
            p.setPen(QColor("#444444"))
            p.drawLine(0, y - 3, self.width(), y - 3)
            p.setPen(QColor("#a9a9a9"))
            p.drawText(2, y + h // 2 + 4, name)
            if name == "Velocity" and influence is not None:
                p.drawText(2, y + h // 2 + 20, f"Influence  {influence:.1f}%")
            for baseline, v in ((y + 10, high), (y + h - 2, low)):
                txt = f"{v * factor:.1f}"
                p.drawText(w - p.fontMetrics().horizontalAdvance(txt), baseline, txt)
            p.setPen(QColor(theme.ACCENT_2))
            p.drawText(max(58, w - p.fontMetrics().horizontalAdvance(readout)), y + h // 2 + 4, readout)
        p.end()


class GraphRect(QRectF):
    """Value plot geometry, with an independently resizable velocity plot below it."""
    def __init__(self, x, y, width, scale):
        super().__init__(x, y, width, scale.value_h)
        self.velocity_h = scale.velocity_h


class KeyLanes(QWidget):
    """Shared keyframe timeline: one lane per animatable property (aligned with its row on the left).
    Click a key to select it (Shift / Ctrl add), drag on empty space for a selection box, drag keys to
    move them, right-click for interpolation. Expanded properties (▸) also show a value graph: drag a
    point up / down to change its value, drag the round handles to shape the curve."""

    def __init__(self, ec: "EffectControls"):
        super().__init__()
        self.ec = ec
        self.s = ec.s
        self.setMouseTracking(True)
        self._copied_keys = None
        self.signed_velocity = False
        self.pinned = True
        self._last_time = 0.
        self.sel: set[int] = set()            # id() of selected key lists
        self._drag = None
        self.view = None                      # (t0, t1) clip time shown; None = the whole clip
        self.setMinimumWidth(160)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # A layout pass may resize the splitter panes after the panel itself.
        self.ec._sync()

    # ---- geometry
    def span(self) -> tuple[float, float]:
        """Clip time shown in the keyframe area (zoomed with the bar under it, Ctrl / Alt + wheel, = and -)."""
        dur = self.extent()
        if self.view is None:
            return 0.0, dur
        a, b = self.view
        return max(0.0, a), min(dur, b) if b > a else dur

    def pps(self) -> float:
        a, b = self.span()
        return (self.width() - 2 * LANE_PAD) / max(1e-6, b - a)

    def x_of(self, t_rel: float) -> float:
        return LANE_PAD + (t_rel - self.span()[0]) * self.pps()

    def t_of(self, x: float) -> float:
        return (x - LANE_PAD) / max(1e-6, self.pps()) + self.span()[0]

    def set_view(self, a: float, b: float):
        dur = self.extent()
        min_len = min(dur, 2.0 / self.s.project.clock.fps)      # at most ~2 frames across
        b = max(b, a + min_len)
        if b - a >= dur - 1e-6:
            self.view = None
        else:
            if a < 0:
                a, b = 0.0, b - a
            if b > dur:
                a, b = max(0.0, a - (b - dur)), dur
            self.view = (a, b)
        self.ec.view_changed()
        self.update()

    def zoom(self, factor: float, at_x: float | None = None):
        a, b = self.span()
        t = self.t_of(at_x) if at_x is not None else (self.s.playhead - self.s.primary().start
                                                       if self.s.primary() else (a + b) / 2)
        t = max(a, min(b, t))
        self.set_view(t - (t - a) / factor, t + (b - t) / factor)

    def wheelEvent(self, e):
        mods = e.modifiers()
        dy = e.angleDelta().y()
        if dy and mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            self.zoom(1.25 if dy > 0 else 0.8, e.position().x())
            e.accept()
            return
        dx = e.angleDelta().x()
        if dx and self.view is not None:          # sideways wheel / touchpad: scroll the zoomed view
            a, b = self.span()
            sh = -dx / 120 * (b - a) * 0.1
            self.set_view(a + sh, b + sh)
            e.accept()
            return
        super().wheelEvent(e)

    def lanes(self):
        """(attr, lane rect, graph rect or None) for each visible property row."""
        out = []
        for attr, (sp, factor, _, sw) in self.ec.rows.items():
            if attr.startswith("plain:") or sp is None or not sp.isVisible():
                continue
            box = self.ec.row_boxes.get(attr)
            top = sp.mapTo(self.ec.body, QPoint(0, 0)).y() - self.mapTo(self.ec.body, QPoint(0, 0)).y()
            lane = QRectF(0, top, self.width(), sp.height())
            graph = None
            if attr in self.ec.axes and box is not None:
                graph = GraphRect(LANE_PAD, lane.bottom() + 4, self.width() - 2 * LANE_PAD,
                                  self.ec.axes[attr])
            out.append((attr, lane, graph))
        return out

    @staticmethod
    def _tangents(keys):
        """Visible control points in clip time and property units."""
        for i, k in enumerate(keys):
            mode = key_interp(k)
            if mode not in CURVE_MODES or isinstance(k[1], list):
                continue
            for side, j in (("o", i + 1), ("i", i - 1)):
                if not 0 <= j < len(keys) or (mode == "ease_in" and side == "o") or (mode == "ease_out" and side == "i"):
                    continue
                influence, speed = key_tangent(keys, i, side)
                dt = (keys[j][0] - k[0]) * influence
                yield i, side, k[0] + dt, k[1] + speed * dt

    def _range(self, c: Clip, attr: str):
        frozen = getattr(self, "_frozen", None)
        if frozen and attr in frozen:         # while dragging in a graph its scale stays put
            return frozen[attr]
        c, attr = self.ec.target(attr)
        keys = c.keyframes.get(attr, [])
        vals = [k[1] for k in keys] or [c.base_value(attr)]
        if not all(isinstance(v, (int, float)) for v in vals):
            return 0.0, 1.0               # a mask path: no value graph
        # A cubic stays inside its control polygon. Include the handles themselves,
        # even when the curve barely overshoots or the keys are very close together.
        vals.extend(y for _, _, _, y in self._tangents(keys))
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-6:
            pad = max(abs(hi) * 0.25, 0.1)
        else:
            pad = (hi - lo) * 0.15
        return lo - pad, hi + pad

    def _gy(self, g: QRectF, v, lo, hi) -> float:
        return g.bottom() - (v - lo) / max(1e-9, hi - lo) * g.height()

    def _handles(self, c: Clip, attr: str, g: QRectF):
        """Bezier handles in the value graph, like Premiere: (key, side, handle point, key point). The handle's
        distance along time is the influence, its slope the speed leaving / arriving at the key."""
        lo, hi = self._range(c, attr)
        c, attr = self.ec.target(attr)
        keys = c.keyframes.get(attr, [])
        return [(keys[i], side, QPointF(self.x_of(t), self._gy(g, y, lo, hi)),
                 QPointF(self.x_of(keys[i][0]), self._gy(g, keys[i][1], lo, hi)))
                for i, side, t, y in self._tangents(keys) if self.key_visible(c, keys[i])]

    def key_visible(self, clip, key):
        # The unpinned ruler extends past Out but still starts at local time zero.
        return clip.contains_key_time(key[0]) or (not self.pinned and key[0] >= 0)

    def visible_keys(self, clip, keys):
        return [k for k in keys if self.key_visible(clip, k)]

    def key_points(self, c: Clip):
        """(attr, key, QPointF) for every keyframe glyph: in its lane and, if expanded, in its graph."""
        pts = []
        for attr, lane, g in self.lanes():
            keys = self.ec.target(attr)[0].keyframes.get(self.ec.target(attr)[1], [])
            lo, hi = self._range(c, attr)
            if g is not None:
                vr, top = self.vel_rect(g), self._vel_scale(attr)
            for j, k in enumerate(keys):
                if not self.key_visible(c, k):
                    continue
                pts.append((attr, k, QPointF(self.x_of(k[0]), lane.center().y()), "lane"))
                if g is not None:
                    pts.append((attr, k, QPointF(self.x_of(k[0]), self._gy(g, k[1], lo, hi)), "graph"))
                    if isinstance(k[1], (int, float)):
                        sp = Clip.key_speed(keys, j, "o" if j < len(keys) - 1 else "i")
                        pts.append((attr, k, QPointF(self.x_of(k[0]), self._vy(vr, sp, top)), "vel"))
        return pts

    def all_keys(self, c: Clip):
        out = []
        for attr, _, _ in self.lanes():
            cc, a = self.ec.target(attr)
            out += [(attr, k) for k in self.visible_keys(cc, cc.keyframes.get(a, []))]
        return out

    # ---- painting
    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(30, 30, 30))
        c = self.s.primary()
        if c is None:
            p.end()
            return
        x0, x1 = self.x_of(0), self.x_of(c.duration)
        p.fillRect(QRectF(x0, 0, x1 - x0, self.height()), QColor(36, 36, 36))
        for attr, lane, g in self.lanes():
            p.fillRect(QRectF(0, lane.bottom(), self.width(), 1), QColor(44, 44, 44))
            if g is not None:
                self._paint_graph(p, c, attr, g)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for attr, k, pt, where in self.key_points(c):
            on = id(k) in self.sel
            p.setPen(QPen(QColor(255, 255, 255), 1) if on else Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT_2) if on else QColor(205, 205, 205))
            if where == "lane":
                draw_key(p, pt.x(), pt.y(), key_interp(k))
            else:
                p.setBrush(QColor(theme.ACCENT_2 if on else "#dedede"))
                p.drawRect(QRectF(pt.x() - 3, pt.y() - 3, 6, 6))
        d = self._drag
        if d and d["mode"] == "marquee" and d.get("rect") is not None:
            p.setPen(QPen(QColor(theme.ACCENT_2), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor(77, 161, 255, 40))
            p.drawRect(d["rect"])
        ph = self.s.playhead - c.start
        if -1e-6 <= ph <= c.duration + 1e-6:
            x = self.x_of(ph)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setPen(QPen(QColor(theme.PLAYHEAD), 1))
            p.drawLine(QPointF(x + 0.5, 0), QPointF(x + 0.5, self.height()))
        p.end()

    @staticmethod
    def vel_rect(g: QRectF) -> QRectF:
        """The velocity graph under a value graph (both in the expanded property's lane)."""
        return QRectF(g.left(), g.bottom() + 12, g.width(), g.velocity_h)

    def velocities(self, attr: str, n: int):
        """[(clip time, value / second)] of a property, sampled across the shown span: the derivative of the
        interpolation inside each segment (0 on Hold and outside the keys, no spike at a jump)."""
        cc, a = self.ec.target(attr)
        keys = cc.keyframes.get(a, [])
        t0, t1 = self.span()
        return [(t, keys_velocity(keys, t)) for t in (t0 + (t1 - t0) * i / max(1, n) for i in range(n + 1))]

    def _vel_scale(self, attr: str) -> float:
        """Largest speed magnitude shown, kept still while a handle is dragged."""
        frozen = getattr(self, "_vel_frozen", None)
        if frozen and attr in frozen:
            return frozen[attr]
        cc, a = self.ec.target(attr)
        keys = cc.keyframes.get(a, [])
        if len(keys) < 2 or isinstance(keys[0][1], list):
            return 1.0
        vals = [abs(v) for _, v in self.velocities(attr, 60)]
        # Short eased segments can fit between samples with zero speed at both ends.
        step = (self.span()[1] - self.span()[0]) / 60
        for left, right in zip(keys, keys[1:]):
            if right[0] - left[0] < 3 * step:
                vals.append(abs(keys_velocity(keys, (left[0] + right[0]) / 2)))
        vals += [abs(Clip.key_speed(keys, j, sd)) for j in range(len(keys)) for sd in ("i", "o")]
        top = max(vals, default=0.0)
        return top * 1.2 if top > 1e-9 else 1.0

    def _vy(self, vr: QRectF, v: float, top: float) -> float:
        if self.signed_velocity:
            return vr.center().y() - v / max(1e-12, top) * (vr.height() / 2 - 3)
        return vr.bottom() - 5 - abs(v) / max(1e-12, top) * (vr.height() - 9)

    def _direction(self, keys, index, side):
        if self.signed_velocity:
            return 1
        speed = Clip.key_speed(keys, index, side)
        if abs(speed) < 1e-10:
            j = index if side == "o" else index - 1
            speed = keys[j+1][1] - keys[j][1]
        return -1 if speed < 0 else 1

    def _drag_speed(self, speed, dy, height, top, sign):
        if self.signed_velocity:
            return speed + dy * top / max(1., height/2-3)
        return sign * max(0., abs(speed) + dy * top / max(1., height-9))

    def set_signed_velocity(self, on):
        self.signed_velocity = on
        for axis in self.ec.axes.values():
            axis.update()
        self.update()

    def vel_unit(self, attr: str) -> str:
        """Unit of the velocity scale: the property's own unit per second (px/s, %/s, °/s)."""
        suf = self.ec.rows[attr][0].suffix().strip() if attr in self.ec.rows else ""
        return f"{suf}/s" if suf else "/s"

    def _vel_handles(self, c: Clip, attr: str, g: QRectF):
        """Velocity Graph handles: (key, side, handle point, key point). Height = the speed leaving (out) or
        arriving at (in) the key, length along time = its influence (same keys as the value graph's)."""
        vr, top = self.vel_rect(g), self._vel_scale(attr)
        cc, a = self.ec.target(attr)
        keys = cc.keyframes.get(a, [])
        out = []
        for i, side, t, _ in self._tangents(keys):
            if not self.key_visible(cc, keys[i]):
                continue
            y = self._vy(vr, Clip.key_speed(keys, i, side), top)
            out.append((keys[i], side, QPointF(self.x_of(t), y), QPointF(self.x_of(keys[i][0]), y)))
        return out

    def _hit_vel_handle(self, c: Clip, pos: QPointF):
        for attr, lane, g in self.lanes():
            if g is None or not self.vel_rect(g).adjusted(-6, -6, 6, 6).contains(pos):
                continue
            for k, side, hp, kp in self._vel_handles(c, attr, g):
                if abs(hp.x() - pos.x()) < 6 and abs(hp.y() - pos.y()) < 6:
                    return attr, k, side, g, hp
        return None

    def _snapshot(self, attrs):
        """The keys of these properties as they are now (Esc while dragging puts them back)."""
        out = []
        for attr in set(attrs):
            cc, a = self.ec.target(attr)
            keys = cc.keyframes.get(a)
            if keys is not None:
                out.append((keys, list(keys), [copy.deepcopy(list(k)) for k in keys]))
        return out

    @staticmethod
    def _restore_snapshot(snap):
        for keys, order, saved in snap:
            for k, v in zip(order, saved):
                k[:] = v
            keys[:] = order

    def _plot(self, p, rect, points, zero=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(rect, QColor("#191919"))
        p.setPen(QColor("#343434"))
        p.drawLine(rect.topLeft(), rect.topRight())
        p.drawLine(rect.bottomLeft(), rect.bottomRight())
        if zero is not None:
            p.setPen(QColor("#626262"))
            p.drawLine(QPointF(rect.left(), zero), QPointF(rect.right(), zero))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath(points[0])
        for pt in points[1:]:
            path.lineTo(pt)
        p.setPen(QPen(QColor("#ababab"), 1.25))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _draw_handles(self, p, handles):
        for k, side, hp, kp in handles:
            selected = id(k) in self.sel
            color = QColor(theme.ACCENT_2 if selected else "#438bc1")
            p.setPen(QPen(color, 1.35 if selected else 1))
            p.drawLine(kp, hp)
            p.setBrush(color)
            radius = 3.2 if selected else 2.2
            p.drawEllipse(hp, radius, radius)
            p.drawRect(QRectF(kp.x() - 2, kp.y() - 2, 4, 4))

    def _paint_graph(self, p: QPainter, c: Clip, attr: str, g: QRectF):
        cc, a = self.ec.target(attr)
        keys = cc.keyframes.get(a, [])
        lo, hi = self._range(c, attr)
        t0, t1 = self.span()
        n = max(2, int(g.width() / 2))
        pixels_per_second = self.pps()
        times = {t0 + (t1 - t0) * i / n for i in range(n + 1)}
        # Include key times exactly. Both sides of a speed discontinuity share one x.
        knots = {k[0] for k in keys if t0 <= k[0] <= t1}
        vr, top = self.vel_rect(g), self._vel_scale(attr)
        values, speeds = [], []
        held = {right[0]: left[1] for left, right in zip(keys, keys[1:]) if key_interp(left) == "hold"}
        for t in sorted(times | knots):
            x = g.left() + (t - t0) * pixels_per_second
            if t in held:
                values.append(QPointF(x, self._gy(g, held[t], lo, hi)))
            values.append(QPointF(x, self._gy(g, cc.value(a, cc.start + t), lo, hi)))
            if t in knots:
                speeds.append(QPointF(x, self._vy(vr, keys_velocity(keys, t, "i"), top)))
            speeds.append(QPointF(x, self._vy(vr, keys_velocity(keys, t), top)))
        for rect, points, zero, handles in (
                (g, values, None, self._handles(c, attr, g)),
                (vr, speeds, self._vy(vr, 0., top), self._vel_handles(c, attr, g))):
            p.save()
            p.setClipRect(rect.adjusted(-5, -4, 5, 4))
            self._plot(p, rect, points, zero)
            self._draw_handles(p, handles)
            p.restore()

    def resize_edge(self, pos):
        for attr, lane, g in self.lanes():
            if g is not None:
                for index, y in enumerate((g.bottom() + 6, self.vel_rect(g).bottom() + 5)):
                    if abs(pos.y() - y) <= 3 and g.left() <= pos.x() <= g.right():
                        return attr, index
        return None

    def resize_graph(self, attr, index, sizes, delta):
        new = list(sizes)
        new[index] = max(54, min(520, sizes[index] + round(delta)))
        self.ec.graph_sizes[attr] = tuple(new)
        axis = self.ec.axes[attr]
        axis.set_heights(*new)
        # Refresh nested size hints before the page can compress a resized
        # graph over its numeric field for one layout pass.
        widget = axis.spacer.parentWidget()
        while widget is not None:
            if widget.layout() is not None:
                widget.layout().invalidate()
            if widget is self.ec._page:
                self.ec._update_page_height()
                break
            widget = widget.parentWidget()
        self.updateGeometry()
        self.update()

    # ---- hit tests
    def _hit_key(self, c: Clip, pos: QPointF):
        best, bd = None, 8.0
        for attr, k, pt, where in self.key_points(c):
            d = abs(pt.x() - pos.x()) + abs(pt.y() - pos.y()) * 0.8
            if d < bd:
                best, bd = (attr, k, where), d
        return best

    def _hit_handle(self, c: Clip, pos: QPointF):
        for attr, lane, g in self.lanes():
            if g is None or not g.adjusted(-6, -6, 6, 6).contains(pos):
                continue
            for k, side, hp, kp in self._handles(c, attr, g):
                if abs(hp.x() - pos.x()) < 6 and abs(hp.y() - pos.y()) < 6:
                    return attr, k, side, g
        return None

    # ---- mouse
    def mousePressEvent(self, e):
        c = self.s.primary()
        if c is None or e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        edge = self.resize_edge(pos)
        if edge:
            attr, index = edge
            scale = self.ec.axes[attr]
            self._drag = {"mode": "resize", "attr": attr, "index": index, "y": e.globalPosition().y(),
                          "sizes": (scale.value_h, scale.velocity_h)}
            return
        mods = e.modifiers()
        add = bool(mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        vh = self._hit_vel_handle(c, pos)
        if vh is not None:
            attr, k, side, g, hp = vh
            cc, a = self.ec.target(attr)
            keys = cc.keyframes.get(a, [])
            i = next(j for j, kk in enumerate(keys) if kk is k)
            split = bool(mods & Qt.KeyboardModifier.ControlModifier)
            self._vel_frozen = {attr: self._vel_scale(attr)}
            if id(k) not in self.sel:
                self.sel = {id(k)}
            self._drag = {"mode": "vel", "attr": attr, "k": k, "side": side, "g": g, "moved": False,
                          "x0": pos.x(), "y0": pos.y(), "off": hp - pos, "split": split,
                          "speed": Clip.key_speed(keys, i, side), "sign": self._direction(keys, i, side),
                          "joined": not split and 0 < i < len(keys) - 1 and not Clip.velocity_split(keys, i),
                          "saved": self._snapshot([attr])}
            self.update()
            return
        h = self._hit_handle(c, pos)
        if h is not None:
            attr, k, side, g = h
            self.sel = {id(k)}
            self.update()
            self._frozen = {attr: self._range(c, attr)}
            self._drag = {"mode": "handle", "attr": attr, "k": k, "side": side, "moved": False, "g": g,
                          "saved": self._snapshot([attr])}
            return
        hit = self._hit_key(c, pos)
        if hit is not None:
            attr, k, where = hit
            if add:
                self.sel ^= {id(k)}
            elif id(k) not in self.sel:
                self.sel = {id(k)}
            if where == "vel":
                cc, a = self.ec.target(attr)
                keys = cc.keyframes[a]
                if len(keys) > 1 and id(k) in self.sel:
                    i = next(j for j, key in enumerate(keys) if key is k)
                    side = "i" if i == len(keys) - 1 else "o"
                    self._vel_frozen = {attr: self._vel_scale(attr)}
                    self._drag = {"mode": "speed", "attr": attr, "k": k, "i": i, "side": side,
                                  "y": pos.y(), "moved": False, "speed": Clip.key_speed(keys, i, side),
                                  "sign": self._direction(keys, i, side),
                                  "influence": key_tangent(keys, i, side)[0],
                                  "joined": not Clip.velocity_split(keys, i), "saved": self._snapshot([attr])}
                self.update()
                return
            grabbed = [(a, kk, kk[0], kk[1]) for a, kk in self.all_keys(c) if id(kk) in self.sel]
            g = next((gr for a, ln, gr in self.lanes() if a == attr), None)
            self._frozen = {attr: self._range(c, attr)}
            self._drag = {"mode": "move", "x0": pos.x(), "y0": pos.y(), "keys": grabbed, "moved": False,
                          "grab": (attr, k, k[0], k[1]), "graph": g if where == "graph" else None,
                          "saved": self._snapshot([x[0] for x in grabbed])}
            self.update()
            return
        if not add:
            self.sel = set()
        self._drag = {"mode": "marquee", "p0": pos, "rect": None, "base": set(self.sel), "moved": False}
        self.update()

    def mouseMoveEvent(self, e):
        d = self._drag
        c = self.s.primary()
        if d is None:
            self.setCursor(Qt.CursorShape.SizeVerCursor if self.resize_edge(e.position())
                           else Qt.CursorShape.ArrowCursor)
            return
        if c is None:
            return
        if d.get("attr") in self.ec.axes:
            self.ec.axes[d["attr"]].update()
        if d["mode"] == "resize":
            self.resize_graph(d["attr"], d["index"], d["sizes"], e.globalPosition().y() - d["y"])
            return
        pos = e.position()
        if d["mode"] == "marquee":
            r = QRectF(d["p0"], pos).normalized()
            if r.width() + r.height() < 4 and not d["moved"]:
                return
            d["moved"] = True
            d["rect"] = r
            self.sel = set(d["base"]) | {id(k) for _, k, pt, _ in self.key_points(c) if r.contains(pt)}
            self.update()
            return
        if d["mode"] == "speed":
            delta = d["y"] - pos.y()
            if not d["moved"] and abs(delta) < 3:
                return
            attr = d["attr"]
            cc, a = self.ec.target(attr)
            height = self.ec.axes[attr].velocity_h
            speed = self._drag_speed(d["speed"], delta, height, self._vel_scale(attr), d["sign"])
            Clip.set_velocity(cc.keyframes[a], d["i"], d["side"], d["influence"], speed, d["joined"])
            d["moved"] = True
            self.s.live(audio=a == "volume")
            self.update()
            return
        if d["mode"] == "vel":
            # up / down = speed (both sides unless split: Ctrl, or already broken), along time = influence
            if not d["moved"] and abs(pos.x() - d["x0"]) < 3 and abs(pos.y() - d["y0"]) < 3:
                return
            attr, k, side, g = d["attr"], d["k"], d["side"], d["g"]
            cc, a = self.ec.target(attr)
            keys = cc.keyframes.get(a, [])
            i = next((j for j, kk in enumerate(keys) if kk is k), None)
            if i is None:
                return
            j = i + 1 if side == "o" else i - 1
            if not 0 <= j < len(keys):
                return
            hp = pos + d["off"]
            speed = self._drag_speed(d["speed"], d["y0"]-pos.y(), self.vel_rect(g).height(),
                                     self._vel_scale(attr), d["sign"])
            seg = abs(keys[j][0] - k[0]) * self.pps()
            infl = (hp.x() - self.x_of(k[0])) * (1 if side == "o" else -1) / max(1e-6, seg)
            Clip.set_velocity(keys, i, side, infl, speed, d["joined"])
            d["moved"] = True
            self.s.live(audio=a == "volume")
            self.update()
            return
        if d["mode"] == "handle":
            # Premiere: along time = influence, up / down = speed leaving (out) or arriving at (in) the key
            attr, k, side, g = d["attr"], d["k"], d["side"], d["g"]
            cc, a = self.ec.target(attr)
            keys = cc.keyframes.get(a, [])
            i = next((j for j, kk in enumerate(keys) if kk is k), None)
            if i is None:
                return
            lo, hi = self._range(c, attr)
            t = self.t_of(pos.x())
            v = lo + (g.bottom() - pos.y()) / max(1.0, g.height()) * (hi - lo)
            if side == "o" and i < len(keys) - 1:
                span, dtp = keys[i + 1][0] - k[0], max(1e-4, t - k[0])
                Clip.set_handle(keys, i, "o", dtp / max(1e-6, span), (v - k[1]) / dtp)
            elif side == "i" and i > 0:
                span, dtp = k[0] - keys[i - 1][0], max(1e-4, k[0] - t)
                Clip.set_handle(keys, i, "i", dtp / max(1e-6, span), (k[1] - v) / dtp)
            d["moved"] = True
            self.s.live(audio=a == "volume")
            self.update()
            return
        if d["mode"] == "move":
            if not d["moved"] and abs(pos.x() - d["x0"]) < 3 and abs(pos.y() - d["y0"]) < 3:
                return
            d["moved"] = True
            dt = (pos.x() - d["x0"]) / max(1e-6, self.pps())
            ga, gk, gt0, gv0 = d["grab"]
            if d["graph"] is not None:
                # Only the marker lane can retime a key. Preserve exact times, even off frame.
                if pos.y() == d["y0"]:
                    gk[1] = gv0
                    self.s.live(audio=ga.endswith("volume"))
                    self.update()
                    return
                lo, hi = self._range_fixed(d, c, ga)
                spin, factor = self.ec.rows[ga][:2]
                value = gv0 - (pos.y() - d["y0"]) / d["graph"].height() * (hi - lo)
                gk[1] = min(spin.maximum(), max(spin.minimum(), value * factor)) / factor
                self.s.live(audio=ga.endswith("volume"))
                self.update()
                return
            # snap the grabbed key to the playhead
            ph = self.s.playhead - c.start
            if abs((gt0 + dt - ph) * self.pps()) < 6:
                dt = ph - gt0
            touched = set()
            # Keep the group intact even if the last pasted keys are past Out.
            times = [item[2] for item in d["keys"]]
            dt = max(-min(times), min(dt, max(0., c.duration - max(times))))
            for attr, k, t0, v0 in d["keys"]:
                k[0] = round(t0 + dt, 4)
                touched.add(attr)
            for attr in touched:
                cc, a = self.ec.target(attr)
                cc.keyframes[a].sort(key=lambda kk: kk[0])
            self.s.live(audio=any(x.endswith("volume") for x in touched))
            self.update()

    def _range_fixed(self, d, c, attr):
        if "range" not in d:
            d["range"] = self._range(c, attr)
        return d["range"]

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        self._frozen = None
        self._vel_frozen = None
        c = self.s.primary()
        if d is None or c is None:
            return
        if d.get("attr") in self.ec.axes:
            self.ec.axes[d["attr"]].update()
        if d["mode"] == "resize":
            # The last mouse move may have been coalesced.
            self.resize_graph(d["attr"], d["index"], d["sizes"], e.globalPosition().y() - d["y"])
            return
        if d["mode"] == "vel" and not d["moved"] and d["split"]:      # Ctrl + click: join the handles again
            cc, a = self.ec.target(d["attr"])
            keys = cc.keyframes.get(a, [])
            i = next((j for j, kk in enumerate(keys) if kk is d["k"]), None)
            if i is not None and Clip.join_velocity(keys, i):
                self.s.commit()
        elif d["mode"] == "speed" and not d["moved"]:
            self.s.set_playhead(c.start + d["k"][0])
        elif d["mode"] in ("move", "handle", "vel", "speed") and d["moved"]:
            if d["mode"] == "move" and d["graph"] is None:  # Position keys moved: their path handles go with them
                c.move_spatial([(t0, k[0]) for a, k, t0, v0 in d["keys"] if a in POS_ATTRS])
            self.s.commit()
        elif d["mode"] == "move":                     # plain click on a key: jump to it
            self.s.set_playhead(c.start + d["grab"][1][0])
        elif d["mode"] == "marquee" and not d["moved"]:   # click on empty space: move the playhead
            t = max(0.0, min(c.duration, self.t_of(e.position().x())))
            self.s.set_playhead(c.start + t)
        self.update()

    def mouseDoubleClickEvent(self, e):
        c = self.s.primary()
        if c is None:
            return
        vh = self._hit_vel_handle(c, e.position())
        if vh is not None:
            self.velocity_dialog(vh[0], vh[1])
            return
        hit = self._hit_key(c, e.position())
        if hit and hit[2] == "vel":
            self.velocity_dialog(hit[0], hit[1])
            return
        for attr, lane, g in self.lanes():          # double-click a lane: add a keyframe there
            cc, a = self.ec.target(attr)
            if lane.contains(e.position()) and cc.animated(a):
                t = max(0.0, min(cc.duration, self.t_of(e.position().x())))
                cc.set_value(a, cc.start + t, cc.value(a, cc.start + t))
                self.s.commit()
                return

    def contextMenuEvent(self, e):
        c = self.s.primary()
        if c is None:
            return
        hit = self._hit_key(c, QPointF(e.pos()))
        if hit is not None and id(hit[1]) not in self.sel:
            self.sel = {id(hit[1])}
            self.update()
        chosen = [(a, k) for a, k in self.all_keys(c) if id(k) in self.sel]
        m = QMenu(self)
        history = self.s.history
        m.addAction("Undo", self.s.undo).setEnabled(history.index > 0)
        m.addAction("Redo", self.s.redo).setEnabled(history.index + 1 < len(history.states))
        m.addSeparator()

        def cut_keys():
            self.copy_keys()
            self.delete_selected()

        m.addAction("Cut", cut_keys).setEnabled(bool(chosen))
        m.addAction("Copy", self.copy_keys).setEnabled(bool(chosen))
        m.addAction("Paste", self.paste_keys).setEnabled(bool(self._copied_keys))
        m.addAction("Clear", self.delete_selected).setEnabled(bool(chosen))
        m.addSeparator()
        m.addAction("Select All", self.select_all)
        m.addSeparator()
        if chosen:
            grp = QActionGroup(m)
            for mode, label in INTERPOLATIONS.items():
                if mode == "ease_in":
                    m.addSeparator()
                a = m.addAction(label)
                a.setCheckable(True)
                a.setChecked(all(key_interp(k) == mode for _, k in chosen))
                grp.addAction(a)
                a.triggered.connect(lambda _=False, mode=mode: self.set_interp_selected(mode))
            m.addSeparator()
            pos = [(a, k) for a, k in chosen if a in POS_ATTRS]
            if pos:                                   # Position keys: the motion path (Program Monitor)
                sm = {c.spatial_mode(k[0]) for _, k in pos}
                now = SPATIAL_MODES[sm.pop()] if len(sm) == 1 else "Mixed"
                sub2 = m.addMenu(f"Spatial Interpolation: {now}")
                sub2.setToolTip("The shape of the motion path through this Position keyframe")
                grp2 = QActionGroup(m)
                for mode, label in SPATIAL_MODES.items():
                    a = sub2.addAction(label)
                    a.setCheckable(True)
                    a.setChecked(all(c.spatial_mode(k[0]) == mode for _, k in pos))
                    grp2.addAction(a)
                    a.triggered.connect(lambda _=False, mode=mode: self.set_spatial_selected(mode))
            m.addAction("Reset Curve Handles", self.reset_curves)
            if len(chosen) == 1:
                va = m.addAction("Keyframe Velocity…", lambda: self.velocity_dialog(*chosen[0]))
                cc, a = self.ec.target(chosen[0][0])
                va.setEnabled(len(cc.keyframes.get(a, [])) > 1 and isinstance(chosen[0][1][1], (int, float)))
            m.addSeparator()
        signed = m.addAction("Signed Velocity")
        signed.setCheckable(True)
        signed.setChecked(self.signed_velocity)
        signed.toggled.connect(self.set_signed_velocity)
        pin = m.addAction("Pin To Clip")
        pin.setCheckable(True)
        pin.setChecked(self.pinned)
        pin.triggered.connect(self.pin_to_clip)
        m.exec(e.globalPos())
        m.deleteLater()

    def event(self, e):
        # Delete / Ctrl+A here act on keyframes, not on the app's shortcuts (Delete would remove the clip)
        if e.type() == QEvent.Type.ShortcutOverride:
            if (e.key() == Qt.Key.Key_Escape and self._drag is not None) or \
                    (e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.sel) or \
                    e.key() in (Qt.Key.Key_Equal, Qt.Key.Key_Plus, Qt.Key.Key_Minus) or \
                    (e.key() == Qt.Key.Key_A and e.modifiers() & Qt.KeyboardModifier.ControlModifier):
                e.accept()
                return True
        return super().event(e)

    def cancel_drag(self) -> bool:
        """Esc while dragging keys or handles: everything goes back to how it was, no undo step."""
        d = self._drag
        if d is None:
            return False
        self._drag = None
        self._frozen = None
        self._vel_frozen = None
        if d.get("attr") in self.ec.axes:
            self.ec.axes[d["attr"]].update()
        if d["mode"] == "resize":
            self.resize_graph(d["attr"], d["index"], d["sizes"], 0)
            # Flush the new minimum size before hit testing the restored handle.
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        if d.get("saved") is not None and d.get("moved"):
            self._restore_snapshot(d["saved"])
            self.s.commit()                  # same state as the last step: nothing is added to the history
        self.update()
        return True

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.cancel_drag():
            return
        if e.key() in (Qt.Key.Key_Equal, Qt.Key.Key_Plus):
            self.zoom(1.5)
        elif e.key() == Qt.Key.Key_Minus:
            self.zoom(1 / 1.5)
        elif e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif e.key() == Qt.Key.Key_A and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.select_all()
        else:
            super().keyPressEvent(e)

    def velocity_dialog(self, attr: str, k) -> bool:
        """Type the speed (in the property's unit per second) and influence of a key's handles."""
        cc, a = self.ec.target(attr)
        keys = cc.keyframes.get(a, [])
        i = next((j for j, kk in enumerate(keys) if kk is k), None)
        if i is None or len(keys) < 2 or isinstance(k[1], list):
            return False
        factor = self.ec.rows[attr][1] if attr in self.ec.rows else 1.0
        cur = {}
        for side, j in (("i", i - 1), ("o", i + 1)):
            if 0 <= j < len(keys):
                cur[side] = (Clip.key_speed(keys, i, side) * factor, key_tangent(keys, i, side)[0] * 100)
        cur["joined"] = len(cur) == 2 and not Clip.velocity_split(keys, i)
        hook = getattr(self, "_velocity_hook", None)
        res = hook(dict(cur)) if hook else _VelocityDialog(self, cur, self.vel_unit(attr)).values()
        if res is None:
            return False
        sides = {sd: (res[sd][0] / factor, res[sd][1] / 100) for sd in ("i", "o") if sd in cur and sd in res}
        Clip.set_key_velocity(keys, i, sides, bool(res.get("joined")))
        self.s.commit()
        self.update()
        return True

    # ---- actions
    def select_all(self):
        c = self.s.primary()
        if c is not None:
            self.sel = {id(k) for _, k in self.all_keys(c)}
            self.update()

    def set_interp_selected(self, mode):
        c = self.s.primary()
        if c is None:
            return
        for attr, k in self.all_keys(c):
            if id(k) in self.sel:
                cc, a = self.ec.target(attr)
                cc.set_interp(a, k[0], mode)
        self.s.commit()
        self.update()

    def set_spatial_selected(self, mode):
        """Spatial Interpolation of the selected Position keys (one undo step)."""
        c = self.s.primary()
        if c is None:
            return
        for attr, k in self.all_keys(c):
            if id(k) in self.sel and attr in POS_ATTRS:
                c.set_spatial(k[0], mode)
        self.s.commit()
        self.update()

    def reset_curves(self):
        c = self.s.primary()
        for attr, k in (self.all_keys(c) if c else []):
            if id(k) in self.sel and len(k) > 3:
                del k[3:]
        self.s.commit()
        self.update()

    def copy_keys(self):
        """Capture independent key lists, including spatial and temporal handles."""
        c = self.s.primary()
        if c is None or self._drag:
            return
        rows = []
        for row, _, _ in self.lanes():
            clip, attr = self.ec.target(row)
            keys = [k for k in self.visible_keys(clip, clip.keyframes.get(attr, [])) if id(k) in self.sel]
            if not keys:
                continue
            fx = None
            if attr.startswith("fx:"):
                fid = attr.split(":", 2)[1]
                effect = next(e for e in clip.effects if e["id"] == fid)
                kind = effect["type"]
                peers = [e for e in clip.effects if e["type"] == kind]
                fx = (kind, peers.index(effect))
            rows.append((attr, fx, copy.deepcopy(keys)))
        if not rows:
            self.s.message.emit("Select keyframes to copy.", 3000)
            return
        start = min(k[0] for _, _, keys in rows for k in keys)
        spatial = {k[0]: copy.deepcopy(c.spatial_at(k[0])) for attr, _, keys in rows
                   if attr in POS_ATTRS for k in keys}
        self._copied_keys = (c.id, start, rows, spatial)
        self.s.message.emit(f"Copied {sum(len(keys) for _, _, keys in rows)} keyframes.", 2500)

    def _paste_row(self, c, source, attr, fx):
        if attr == "volume" and c.kind != "audio":
            return "@a:volume" if self.ec._aclip else None
        if fx:
            _, fid, param = attr.split(":", 2)
            kind, index = fx
            peers = [e["id"] for e in c.effects if e["type"] == kind]
            if source == c.id:
                return attr if fid in peers else None
            return f"fx:{peers[index]}:{param}" if index < len(peers) else None
        return attr

    def paste_keys(self):
        c = self.s.primary()
        if not c or self._drag or not self._copied_keys:
            self.s.message.emit("Select a target clip and copy keyframes first.", 3000)
            return
        offset = self.s.playhead - c.start
        if not -1e-6 <= offset <= c.duration + 1e-6:
            self.s.message.emit("Move the playhead inside the target clip.", 3500)
            return
        source, start, rows, spatial = self._copied_keys
        inserted = set()
        skipped = beyond = 0
        for attr, fx, keys in rows:
            row = self._paste_row(c, source, attr, fx)
            if row not in self.ec.rows:
                skipped += len(keys)
                continue
            clip, prop = self.ec.target(row)
            if self.s.track_locked(clip.track_id):
                skipped += len(keys)
                continue
            # Merge by local time, never push later keys or flatten keys past Out.
            new = copy.deepcopy(keys)
            for k in new:
                old = k[0]
                k[0] = round(offset + (old - start), 4)
                if prop in POS_ATTRS:
                    clip.set_spatial(k[0], "linear")
                    if spatial[old]:
                        clip.spatial[f"{k[0]:.4f}"] = copy.deepcopy(spatial[old])
                inserted.add(id(k))
                beyond += k[0] > clip.duration + 1e-4
            # Match Clip.key_at's tolerance, including frame times rounded on save.
            keep = []
            j = 0
            for existing in clip.keyframes.get(prop, []):
                while j < len(new) and new[j][0] < existing[0] - 1e-3:
                    j += 1
                if j == len(new) or abs(new[j][0] - existing[0]) >= 1e-3:
                    keep.append(existing)
            clip.keyframes[prop] = sorted(keep + new, key=lambda k: k[0])
        if inserted:
            self.sel = inserted
            self.setFocus()
            self.s.commit()
            if self.view and not self.span()[0] <= offset <= self.span()[1]:
                self.set_view(0, self.extent())
        msg = f"Pasted {len(inserted)} keyframes."
        if skipped:
            msg += f" Skipped {skipped} (missing property or locked track)."
        if beyond:
            msg += f" {beyond} past Out." + (" Uncheck Pin To Clip to see them." if self.pinned else "")
        self.s.message.emit(msg, 5000)

    def extent(self):
        c = self.s.primary()
        if c is None:
            return 1.0
        if self.pinned:
            return c.duration
        return max(c.duration, self._last_time)

    def pin_to_clip(self, on):
        self.pinned = on
        self.view = None
        self.ec.refresh()
        self.ec.view_changed()
        self.update()

    def delete_selected(self):
        c = self.s.primary()
        if c is None or not self.sel:
            return
        for attr, _, _ in self.lanes():
            cc, a = self.ec.target(attr)
            keys = cc.keyframes.get(a, [])
            gone = [k for k in self.visible_keys(cc, keys) if id(k) in self.sel]
            if not gone:
                continue
            if len(gone) == len(keys):       # all keys of the property: stop animating, keep the value here
                cc.toggle_animation(a, self.s.playhead)
            else:
                for k in gone:
                    keys.remove(k)
        self.sel = set()
        self.s.commit()


class _VelocityDialog(QDialog):
    """Keyframe Velocity: incoming / outgoing speed and influence of one key, typed in."""

    def __init__(self, parent, cur: dict, unit: str):
        super().__init__(parent)
        self.setWindowTitle("Keyframe Velocity")
        self.cur = cur
        form = QFormLayout(self)
        self.fields = {}
        for side, name in (("i", "Incoming"), ("o", "Outgoing")):
            if side not in cur:
                continue
            v = QDoubleSpinBox()
            v.setRange(-1e7, 1e7)
            v.setDecimals(2)
            v.setSuffix(" " + unit)
            v.setValue(cur[side][0])
            f = QDoubleSpinBox()
            f.setRange(2, 100)
            f.setDecimals(1)
            f.setSuffix(" %")
            f.setValue(cur[side][1])
            form.addRow(f"{name} Velocity:", v)
            form.addRow(f"{name} Influence:", f)
            self.fields[side] = (v, f)
        self.lock = QCheckBox("Continuous (same speed on both sides)")
        self.lock.setChecked(bool(cur.get("joined")))
        self.lock.setEnabled(len(self.fields) == 2)
        form.addRow(self.lock)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        if "o" in self.fields and "i" in self.fields:
            self.fields["o"][0].valueChanged.connect(lambda v: self.lock.isChecked() and self.fields["i"][0].setValue(v))
            self.fields["i"][0].valueChanged.connect(lambda v: self.lock.isChecked() and self.fields["o"][0].setValue(v))

    def values(self):
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        out = {sd: (v.value(), f.value()) for sd, (v, f) in self.fields.items()}
        out["joined"] = self.lock.isChecked()
        return out


class EffectControls(QWidget):
    """Left: properties (collapsible sections). Right: one keyframe timeline shared by all of them."""

    def __init__(self, session: Session, controller):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.rows: dict[str, tuple] = {}
        self.row_boxes: dict[str, QWidget] = {}
        self.expanded: set[str] = set()
        self.graph_sizes = {}
        self.axes = {}
        self._building = False
        self._confirm_hook = None                # tests: callable(title, text) -> bool instead of the dialog
        self.setObjectName("EffectControls")     # scopes the Effect Controls value-field style (theme.py)
        self.setStyleSheet("""
            QMenu, QComboBox QAbstractItemView {
                background: white; color: #202124; border: 1px solid #bfc2c7;
                selection-background-color: #d9ebff; selection-color: #14283e;
            }
            QMenu::item { padding: 4px 26px; background: transparent; color: #202124; }
            QMenu::item:selected { background: #d9ebff; }
            QMenu::item:disabled { color: #85888c; }
            QMenu::separator { height: 1px; background: #ddd; margin: 3px 7px; }
        """)
        self._trash = QWidget()                  # holds rebuilt-away widgets until deleteLater runs
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(theme.DOCK_GAP)
        # top row: clip name | ruler
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(0)
        self.head = QLabel("")
        self.head.setContentsMargins(10, 4, 10, 4)
        self.lanes = KeyLanes(self)
        self.ruler = EcRuler(self.lanes)
        # không dùng setFixedWidth: bề rộng cố định khoá min-width của dock → mỗi lần đổi
        # workspace cửa sổ bị đẩy rộng thêm (che mép phải). Max-width + stretch lớn = căn thẳng ruler.
        self.head.setMinimumWidth(0)
        self.head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.head, 1000)
        top.addWidget(self.ruler, 1)
        v.addLayout(top)
        self._text_update = QTimer(self)
        self._text_update.setSingleShot(True)
        self._text_update.timeout.connect(self.s.itemsChanged.emit)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QWidget()
        bl = QHBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.left = QWidget()
        self.left_layout = QVBoxLayout(self.left)
        self.left_layout.setContentsMargins(0, 0, 0, 8)
        self.left_layout.setSpacing(0)
        self.split.addWidget(self.left)
        self.split.addWidget(self.lanes)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([360, 400])
        self.split.splitterMoved.connect(lambda *_: self._sync())
        bl.addWidget(self.split)
        self.scroll.setWidget(self.body)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _: self.lanes.update())
        self.scroll.horizontalScrollBar().valueChanged.connect(lambda _: self._sync())
        v.addWidget(self.scroll, 1)
        # zoom / scroll bar of the keyframe area (like the Timeline's): drag its ends to zoom in
        from ..timeline import ZoomScrollBar
        zrow = QHBoxLayout()
        zrow.setContentsMargins(0, 2, 0, 2)
        zrow.setSpacing(0)
        self.zoom_left = QWidget()
        self.zoom_left.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.zoombar = ZoomScrollBar()
        self.zoombar.setToolTip("Drag the ends to zoom the keyframe area, the middle to scroll; double-click: "
                                "whole clip (also Ctrl / Alt + mouse wheel, = and - over the keyframes)")
        self.zoombar.rangeChanged.connect(lambda a, b: self.lanes.set_view(a, b))
        self.zoombar.fitRequested.connect(lambda: self.lanes.set_view(0.0, 1e9))
        zrow.addWidget(self.zoom_left, 1000)
        zrow.addWidget(self.zoombar, 1)
        v.addLayout(zrow)
        self._view_clip = None          # clip whose zoomed view is kept (a new clip: whole clip)
        self._aclip = None              # linked audio clip shown under "Audio" (rows "@a:<attr>")
        self._clipboard = None          # Copy / Paste of an effect between clips
        session.selectionChanged.connect(self._on_selection)
        # undo / redo send selectionChanged right after projectReset: rebuild once, then
        session.projectReset.connect(lambda: None if session.restoring else self._on_selection())
        session.structureChanged.connect(self.rebuild)
        session.changed.connect(self.refresh)
        session.changed.connect(self.sync_transitions)
        session.playheadChanged.connect(self._follow_time)
        self.rebuild()

    def widget(self) -> QWidget:
        """Content widget (same call as when this panel was a QScrollArea)."""
        return self.body

    def _on_selection(self):
        self.lanes.sel = set()
        self.rebuild()

    def _sync(self):
        # Follow the actual lane origin even after horizontal scrolling.
        start = max(1, self.lanes.mapTo(self, QPoint(0, 0)).x())
        self.head.setMaximumWidth(start)
        self.zoom_left.setMaximumWidth(start)
        self.lanes.update()
        self.ruler.update()

    def view_changed(self):
        c = self.s.primary()
        if c is not None:
            a, b = self.lanes.span()
            self.zoombar.set_view(self.lanes.extent(), a, b)
        self.ruler.update()

    # ------------------------------------------------ which clip a row edits
    def target(self, key: str):
        """(clip, property) of a row: "@a:<attr>" = the linked audio clip shown under "Audio"."""
        c = self.s.primary()
        if key.startswith("plain:"):
            key = key[6:]
        if key.startswith("@a:"):
            a = self.s.project.clip(self._aclip) if self._aclip else None
            return (a or c), key[3:]
        return c, key

    def _linked_audio(self, c):
        """The audio clip linked to a video clip, when it covers the same time (edited together)."""
        for x in self.s.project.linked(c):
            if x.kind == "audio" and abs(x.start - c.start) < 1e-4 and abs(x.duration - c.duration) < 1e-4:
                return x
        return None

    def default_value(self, clip, attr):
        if attr.startswith("fx:"):
            _, fid, key = attr.split(":", 2)
            if key.startswith("mask:"):
                return MASK_DEFAULT.get(key[5:])
            e = clip.effect(fid)
            from ..effects import param_spec
            spec = param_spec(e["type"], key) if e else None
            return spec["default"] if spec else None
        if attr.startswith("mask:"):
            return MASK_DEFAULT.get(attr[5:]) if attr != "mask:pts" else None
        return DEFAULTS.get(attr)

    def _reset_button(self, key):
        b = QToolButton()
        b.setIcon(theme.icon("reset", 14, "#a8a8a8"))
        b.setToolTip("Reset Parameter (to its default; with animation on, a keyframe at the playhead)")
        b.setFixedSize(22, 22)
        c, a = self.target(key)
        b.setEnabled(c is not None and self.default_value(c, a) is not None)
        b.clicked.connect(lambda: self.reset_param(key))
        return b

    def reset_param(self, key: str):
        """One property back to its default (Premiere's reset arrow at the end of each row)."""
        c, a = self.target(key)
        if c is None:
            return
        dv = self.default_value(c, a)
        if dv is None:
            return
        for target, prop in self._edit_targets(c, a):
            if key.startswith("plain:"):
                setattr(target, prop, dv)
            else:
                target.set_value(prop, self.s.playhead, dv)
        self.s.commit()
        self.refresh()

    # ------------------------------------------------ right-click on an effect's header
    def _section_menu(self, fill, header, pos):
        m = QMenu(self)
        fill(m)
        self._last_menu = m                 # tests read the entries
        m.exec(header.mapToGlobal(pos))

    def _reset_attrs(self, attrs, clip=None, **extra):
        cs = [clip] if clip is not None else [c for c in self.s.selected_clips() if c.kind != "audio"]
        for c in cs:
            if self.s.track_locked(c.track_id):
                continue
            for a in attrs:
                c.keyframes.pop(a, None)
                setattr(c, a, DEFAULTS[a])
            for k, v in extra.items():
                setattr(c, k, v)
        self.s.commit()
        self.rebuild()

    def copy_effect(self, what, clip=None, fid=None):
        """Copy an effect's settings and keyframes (paste them on other clips)."""
        c = clip or self.s.primary()
        if c is None:
            return
        if fid is not None:
            e = c.effect(fid)
            keys = {a[len(f"fx:{fid}:"):]: copy.deepcopy(k) for a, k in c.keyframes.items()
                    if a.startswith(f"fx:{fid}:")}
            from ..stabilize import source_range
            self._clipboard = {"kind": "fx", "effect": copy.deepcopy(e), "keys": keys,
                               "source": source_range(c), "name": EFFECT_DEFS[e["type"]]["name"]}
            return
        attrs = {"motion": MOTION_ATTRS, "opacity": ("opacity",), "remap": ("remap",), "volume": ("volume",)}[what]
        vals = {a: getattr(c, a) for a in attrs}
        if what == "opacity":
            vals["blend"] = c.blend
        self._clipboard = {"kind": what, "vals": vals,
                           "keys": {a: copy.deepcopy(c.keyframes[a]) for a in attrs if a in c.keyframes}}

    def can_paste(self, kind) -> bool:
        cb = self._clipboard
        return cb is not None and (cb["kind"] == kind or (kind == "fx" and cb["kind"] == "fx"))

    def paste_effect(self, audio=False):
        """Paste the copied effect on the selected clips (an effect is added; built-in ones are replaced)."""
        cb = self._clipboard
        if cb is None:
            return
        from ..model import new_id
        if audio:
            targets = [self.target("@a:volume")[0]] if self._aclip else \
                [c for c in self.s.selected_clips() if c.kind == "audio"]
        else:
            targets = [c for c in self.s.selected_clips() if c.kind != "audio"]
        targets = [c for c in targets if c is not None and not self.s.track_locked(c.track_id)]
        if not targets:
            return
        from ..stabilize import check_pasted_motion
        analyze = False
        for c in targets:
            if cb["kind"] == "fx":
                e = copy.deepcopy(cb["effect"])
                analyze |= check_pasted_motion(e, cb.get("source"), c)
                e["id"] = new_id()
                c.effects.append(e)
                for k, keys in cb["keys"].items():
                    c.keyframes[f"fx:{e['id']}:{k}"] = copy.deepcopy(keys)
                continue
            for a, v in cb["vals"].items():
                setattr(c, a, v)
                if a in DEFAULTS:
                    c.keyframes.pop(a, None)
            for a, keys in cb["keys"].items():
                c.keyframes[a] = copy.deepcopy(keys)
        self.s.commit()
        self.rebuild()
        if analyze:
            self.s.message.emit("Warp Stabilizer: click Analyze for the new source range.", 5000)

    def _menu_intrinsic(self, what, title, reset):
        def fill(m):
            m.addAction(f"Reset {title}", reset)
            m.addSeparator()
            m.addAction(f"Copy {title}", lambda: self.copy_effect(what))
            a = m.addAction(f"Paste {title}", lambda: self.paste_effect(audio=what == "volume"))
            a.setEnabled(self.can_paste(what))
            if self.can_paste("fx"):
                m.addAction(f"Paste Effect: {self._clipboard['name']}", self.paste_effect)
        return fill

    def _menu_fx(self, fid):
        def fill(m):
            c, e = self._fx_target(fid)
            if e is None:
                return
            idx = c.effects.index(e)
            m.addAction("Clear", lambda: self.fx_remove(fid))
            m.addAction("Reset Effect", lambda: self.fx_reset(fid))
            on = m.addAction("Effect On")
            on.setCheckable(True)
            on.setChecked(e.get("on", True))
            on.triggered.connect(lambda v: self.fx_enable(fid, v))
            m.addSeparator()
            up = m.addAction("Move Up", lambda: self.fx_move(fid, -1))
            up.setEnabled(idx > 0)
            dn = m.addAction("Move Down", lambda: self.fx_move(fid, 1))
            dn.setEnabled(idx < len(c.effects) - 1)
            m.addSeparator()
            m.addAction("Copy", lambda: self.copy_effect("fx", c, fid))
            pa = m.addAction("Paste", self.paste_effect)
            pa.setEnabled(self.can_paste("fx"))
            m.addAction("Save Preset…", lambda: self.save_preset([fid]))
        return fill

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync()

    def _update_page_height(self):
        height = self._page.minimumSizeHint().height()
        if self.axes:
            # Linked audio can lower the page minimum below the combined
            # section hints. Scroll the page instead of squeezing a graph.
            height = max(height, self._page.sizeHint().height())
        self.body.setMinimumHeight(height + 8)

    def eventFilter(self, obj, e):
        if obj is getattr(self, "_page", None) and e.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show, QEvent.Type.Resize):
            self._update_page_height()
        if e.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.lanes.update()
        return False

    # ------------------------------------------------ dựng
    def sync_transitions(self, *_):
        # A transition changes two existing editors, not the layout. Keep
        # focus and avoid a deferred deletion of the entire linked A/V page.
        c = self.s.primary()
        if c is None or c is not getattr(self, "_transition_clip", None):
            return
        for attr, combo, spin in self._transition_inputs:
            value = video_edge(self.s.project, c, attr)
            with QSignalBlocker(combo), QSignalBlocker(spin):
                combo.setCurrentIndex(max(0, combo.findData(value["type"] if value else None)))
                spin.setValue(value["dur"] if value else 1.)

    def focus_text(self):
        def focus():
            field = getattr(self, "text_field", None)
            if field:
                field.parentWidget().parentWidget().set_open(True)
            if field and field.isVisible():
                self.scroll.ensureWidgetVisible(field)
                field.setFocus()
                field.selectAll()
        QTimer.singleShot(0, focus)

    def _text_controls(self, grid, c):
        from PyQt6.QtWidgets import QPlainTextEdit, QFontComboBox, QSpinBox
        from .. import synthetic as sy
        from .text_panels import color_button

        def apply(attr, value):
            if self.s.primary() is not c or self.s.track_locked(c.track_id):
                return
            setattr(c, attr, value)
            item = self.s.project.synthetic(c.syn_ref)
            if item and item.get("original") == c.id:
                item["style"] = sy.text_style(c)
                item["name"] = c.name
                self._text_update.start(120)
            self.s.live()

        field = self.text_field = QPlainTextEdit(c.text)
        field.setFixedHeight(60)
        field.textChanged.connect(lambda: apply("text", field.toPlainText()))
        grid.addWidget(field, 0, 0, 1, 4)
        font = QFontComboBox()
        font.setMinimumContentsLength(6)
        font.setCurrentFont(QFont(c.font_family))
        font.currentFontChanged.connect(lambda f: apply("font_family", f.family()))
        grid.addWidget(font, 1, 0, 1, 3)
        size = QSpinBox()
        size.setRange(6, 600)
        size.setValue(c.font_size)
        size.valueChanged.connect(lambda n: apply("font_size", n))
        grid.addWidget(size, 1, 3)
        for i, attr in enumerate(("bold", "italic")):
            b = QCheckBox(attr.title())
            b.setChecked(getattr(c, attr))
            b.toggled.connect(lambda on, key=attr: apply(key, on))
            grid.addWidget(b, 2, i)
        grid.addWidget(QLabel("Fill"), 2, 2)
        grid.addWidget(color_button(lambda: c.color, lambda x: apply("color", x)), 2, 3)
        stroke = QDoubleSpinBox()
        stroke.setRange(0, 30)
        stroke.setSuffix(" px")
        stroke.setValue(c.outline_width)
        stroke.valueChanged.connect(lambda value: apply("outline_width", value))
        grid.addWidget(QLabel("Stroke"), 3, 0)
        grid.addWidget(stroke, 3, 1)
        grid.addWidget(color_button(lambda: c.outline_color, lambda x: apply("outline_color", x)), 3, 3)
        background = QCheckBox("Background")
        background.setChecked(c.bg_enabled)
        background.toggled.connect(lambda on: apply("bg_enabled", on))
        grid.addWidget(background, 4, 0, 1, 2)
        grid.addWidget(color_button(lambda: c.bg_color, lambda x: apply("bg_color", x)), 4, 3)
        if self.s.track_locked(c.track_id) or any(l.get("base") and l.get("locked") for l in c.graphic_layers):
            grid.parentWidget().setEnabled(False)

    def rebuild(self):
        self.text_field = None
        c = self.s.primary()
        # A structure signal may be followed immediately by a selection signal for the same clip.
        key = None
        if c is not None and c.kind in ("video","color") and not c.link_id and not c.mask:
            key = (id(c), repr(vars(c)), tuple(id(fx) for fx in c.effects),
                   repr(self.graph_sizes), frozenset(self.expanded), getattr(self.s,"geometry_focus",None))
        if key is not None and getattr(self,"_built_page",None)==key:
            self.refresh()
            self.view_changed()
            return
        self._built_page = key
        self._transition_inputs = []
        self._transition_clip = c
        self._building = True
        outer = self.left_layout
        # everything sits on one page widget: moving that single widget out (instead of every section,
        # ~3 ms each) is what keeps a selection change quick
        while outer.count():
            it = outer.takeAt(0)
            old = it.widget()
            if old is not None:
                old.hide()
                old.setParent(self._trash)       # out of the panel now; Qt deletes it later
                old.deleteLater()
        page = self._page = QWidget()
        page.installEventFilter(self)
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        outer.addWidget(page, 1)
        self.rows = {}
        self.row_boxes = {}
        self.axes = {}
        c = self.s.primary()
        self.lanes.setVisible(c is not None)
        self.ruler.setVisible(c is not None)
        self.zoombar.setVisible(c is not None)
        if c is None or c.id != self._view_clip:
            self.lanes.view = None              # another clip: show all of it
            self._view_clip = c.id if c is not None else None
        self._aclip = None
        aud = None
        if c is not None:
            aud = c if c.kind == "audio" else self._linked_audio(c)
            self._aclip = aud.id if aud is not None and aud is not c else None
        if c is None:
            editor = getattr(getattr(self.ctl, "timeline", None), "transitions", None)
            if editor and (target := editor.current()):
                self.head.setText(editor.title(target, editor.selected[1]))
                editor.controls(v)
                self._building = False
                return
            self.head.setText("")
            lab = QLabel("(no clip selected)\n\nSelect a clip in the timeline to edit\nmotion, opacity, volume and keyframes.")
            lab.setObjectName("Dim")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addStretch(1)
            v.addWidget(lab)
            v.addStretch(2)
            self._building = False
            return
        self.head.setText(f"<span style='color:#8b8b8b'>Source •</span> {c.name}"
                          f"&nbsp;&nbsp;<span style='color:#8b8b8b'>›</span>&nbsp;&nbsp;"
                          f"<span style='color:{theme.ACCENT_2}'>Sequence • {c.name}</span>")
        self.head.setTextFormat(Qt.TextFormat.RichText)
        self.grid = None
        pr = self.s.project

        def band(title):
            lab = QLabel(title)
            lab.setObjectName("SubHeader")
            v.addWidget(lab)

        def section(title, reset=None, extra=(), key=None, menu=None):
            right = list(extra)
            if reset is not None:
                rb = QToolButton()
                rb.setIcon(theme.icon("reset", 14, "#a8a8a8"))
                rb.setToolTip(f"Reset {title}")
                rb.setFixedSize(22, 22)
                rb.clicked.connect(reset)
                right.append(rb)
            g = QGridLayout()
            g.setHorizontalSpacing(4)
            g.setVerticalSpacing(1)
            g.setColumnMinimumWidth(0, 38)
            g.setColumnMinimumWidth(1, 90)
            g.setColumnStretch(2, 1)
            sec = Section(title, key="ec." + (key or title), fx=True, right=right, layout=g)
            g.setContentsMargins(4, 2, 6, 6)
            if menu is not None:                # right-click the header: the effect's own commands
                sec.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                sec.header.customContextMenuRequested.connect(
                    lambda pos, h=sec.header, fill=menu: self._section_menu(fill, h, pos))
            v.addWidget(sec)
            return g

        if c.kind != "audio":
            graphic = c.kind in ("text", "shape")
            band("Graphics" if graphic else "Video")
            g = section("Vector Motion", key="Vector Motion" if graphic else "Motion", reset=self._reset_motion,
                        menu=self._menu_intrinsic("motion", "Motion", self._reset_motion))
            self._row(g, 0, "Position X", "pos_x", -2 * pr.width, 3 * pr.width, 1, 1, factor=pr.width, suffix=" px")
            self._row(g, 1, "Position Y", "pos_y", -2 * pr.height, 3 * pr.height, 1, 1, factor=pr.height, suffix=" px")
            self._row(g, 2, "Scale", "scale", 0, 2000, 1, 1, factor=100, suffix=" %")
            self._row(g, 3, "Rotation", "rotation", -3600, 3600, 1, 1, suffix=" °")
            self._row(g, 4, "Anchor Point X", "anchor_x", -2 * pr.width, 3 * pr.width, 1, 1, factor=pr.width,
                      suffix=" px")
            self._row(g, 5, "Anchor Point Y", "anchor_y", -2 * pr.height, 3 * pr.height, 1, 1, factor=pr.height,
                      suffix=" px")
            if c.kind == "text":
                self._text_controls(section("Text", key="GraphicText"), c)
            if graphic:
                band("Video")
            reset_op = lambda: self._reset_attrs(("opacity",), blend="normal")
            g = section("Opacity", reset=reset_op, menu=self._menu_intrinsic("opacity", "Opacity", reset_op))
            self._row(g, 0, "Opacity", "opacity", 0, 100, 1, 1, factor=100, suffix=" %")
            g.addWidget(QLabel("Blend Mode"), 1, 1)
            self.blend = QComboBox()
            for k, n in BLEND_MODES.items():
                self.blend.addItem(n, k)
            self.blend.setCurrentIndex(max(0, self.blend.findData(c.blend)))
            self.blend.setToolTip("How this clip combines with the tracks below it")
            self.blend.currentIndexChanged.connect(self._set_blend)
            g.addWidget(self.blend, 1, 2, 1, 2)
            self._mask_rows(g, 2, c)
            if c.kind in ("video", "nest"):
                reset_rm = lambda: self._reset_attrs(("remap",))
                g = section("Time Remapping", reset=reset_rm,
                            menu=self._menu_intrinsic("remap", "Time Remapping", reset_rm))
                self._row(g, 0, "Speed", "remap", 0, 1000, 5, 1, factor=100, suffix=" %")

            for e in list(c.effects):
                if e.get("type") in EFFECT_DEFS:
                    self._effect_section(section, c, e)

            g = section("Transitions")
            for i, (attr, lab) in enumerate((("trans_in", "Clip Start"), ("trans_out", "Clip End"))):
                g.addWidget(QLabel(lab), i, 0)
                cb = QComboBox()
                cb.addItem("None", None)
                for k, n in TRANSITIONS.items():
                    cb.addItem(n, k)
                cur = video_edge(self.s.project, c, attr)
                cb.setCurrentIndex(max(0, cb.findData(cur["type"] if cur else None)))
                sp = QDoubleSpinBox()
                sp.setDecimals(3)
                sp.setRange(.001, 600)
                sp.setToolTip("Duration snaps to whole frames (minimum one frame).")
                sp.setSingleStep(0.25)
                sp.setSuffix(" s")
                sp.setValue(cur["dur"] if cur else 1.0)
                sp.setKeyboardTracking(False)

                self._transition_inputs.append((attr, cb, sp))

                def on(_=None, attr=attr, cb=cb, sp=sp):
                    k = cb.currentData()
                    changed = False
                    for cc in self.s.selected_clips():
                        if cc.kind == "audio":
                            continue
                        target = video_target(self.s.project, cc, attr == "trans_in", sp.value())
                        if not target:
                            continue
                        owner, at_start, label, _, length = target
                        side = "trans_in" if at_start else "trans_out"
                        if attr == "trans_out" and cc.trans_out:
                            # Preserve a legacy one-sided fade at a touching cut.
                            owner, side, label = cc, attr, "Clip end"
                            length = min(sp.value(), cc.duration)
                        old = getattr(owner, side) or {}
                        prev = self.s.project.neighbors(owner)[0] if label == "Between clips" else None
                        fps = self.s.project.fps
                        seconds = old.get("dur", sp.value()) if old.get("type") != k else sp.value()
                        length = bounded_duration(owner, prev, round(seconds * fps), fps,
                                                  old.get("before", .5))
                        value = dict(old, type=k, dur=length) if k else None
                        if prev:
                            prev.trans_out = None
                        setattr(owner, side, value)
                        changed = True
                    if changed:
                        self.s.commit()
                    self.sync_transitions()
                cb.currentIndexChanged.connect(on)
                sp.valueChanged.connect(on)
                g.addWidget(cb, i, 1)
                g.addWidget(sp, i, 2)

        if aud is not None:
            # the clip's sound: an audio clip, or the audio linked to a video clip (Premiere shows both)
            pre = "" if aud is c else "@a:"
            band("Audio")
            from ..sound import EQ_PRESETS
            eq_grid = section("Essential Sound EQ")
            eq = QComboBox()
            eq.setObjectName("ClipEQ")
            eq.addItem("Off", "")
            for key, (label, _) in EQ_PRESETS.items():
                if key:
                    eq.addItem(label, key)
            eq.setCurrentIndex(max(0, eq.findData(aud.eq)))
            eq.setEnabled(bool(aud.role))
            eq.setToolTip("Assign an audio type in Essential Sound to activate EQ.")

            def change_eq():
                aud.eq = eq.currentData()
                self.s.commit()

            eq.currentIndexChanged.connect(change_eq)
            eq_grid.addWidget(QLabel("Preset" if aud.role else "Set audio type first"), 0, 1)
            eq_grid.addWidget(eq, 0, 2, 1, 2)
            reset_vol = lambda: self._reset_attrs(("volume",), clip=aud)
            g = section("Volume", reset=reset_vol, menu=self._menu_intrinsic("volume", "Volume", reset_vol))
            self._row(g, 0, "Level", pre + "volume", 0, 400, 1, 1, factor=100, suffix=" %")
            mute = QCheckBox("Bypass (mute this clip)")
            mute.setChecked(aud.muted)
            mute.toggled.connect(lambda on, a=aud: (setattr(a, "muted", bool(on)), self.s.commit()))
            g.addWidget(mute, 1, 1, 1, 3)
            reset_pan = lambda: (setattr(aud, "pan", 0.0), self.s.commit(), self.rebuild())
            g = section("Panner", reset=reset_pan, menu=lambda m: m.addAction("Reset Panner", reset_pan))
            self._plain(g, 0, "Balance", pre + "pan", -100, 100, 5, 0, factor=100, audio=True)
            clear_f = lambda: (setattr(aud, "audio_fade_in", 0.0), setattr(aud, "audio_fade_out", 0.0),
                               self.s.commit(), self.rebuild())
            g = section("Audio Fades", menu=lambda m: m.addAction("Clear Fades", clear_f))
            self._plain(g, 0, "Fade In", pre + "audio_fade_in", 0, 30, 0.25, 2, suffix=" s", audio=True)
            self._plain(g, 1, "Fade Out", pre + "audio_fade_out", 0, 30, 0.25, 2, suffix=" s", audio=True)
            for r_, side in ((0, "in"), (1, "out")):
                g.addWidget(self._fade_curve_combo(aud, side), r_, 3)

        if c.kind in ("video", "audio", "nest"):
            g = section("Speed / Duration")
            info = QLabel(f"Speed {c.speed * 100:g}%  •  Duration {c.duration:.2f}s")
            info.setObjectName("Dim")
            g.addWidget(info, 0, 0, 1, 2)
            b = QPushButton("Change… (Ctrl+R)")
            b.clicked.connect(self.ctl.speed_dialog)
            g.addWidget(b, 0, 2)
        if c.has_lumetri():
            g = section("Color Grading (enabled)")
            b = QPushButton("Open Color panel")
            b.clicked.connect(lambda: self.ctl.set_workspace("Color"))
            g.addWidget(b, 0, 0, 1, 2)
            b2 = QPushButton("Disable Color Grading")
            b2.clicked.connect(self._clear_lumetri)
            g.addWidget(b2, 0, 2)
        v.addStretch(1)
        self._building = False
        for attr, (sp, *_rest) in self.rows.items():
            if sp is not None:
                sp.installEventFilter(self)
        self._sync()
        if not self.lanes.pinned:
            self.refresh()
        self.view_changed()

    # ------------------------------------------------ video effects (Clip.effects)
    def _effect_section(self, section, c, e):
        d = EFFECT_DEFS[e["type"]]
        fid = e["id"]
        idx = c.effects.index(e)
        on = QToolButton()
        on.setText("fx")
        on.setCheckable(True)
        on.setChecked(e.get("on", True))
        on.setToolTip("Toggle the effect on / off")
        on.setObjectName("FxToggle")
        on.setStyleSheet("QToolButton { border:1px solid #555; border-radius:3px; color:#777; padding:0 3px; "
                         "font-weight:700; } QToolButton:checked { color:%s; border-color:%s; }"
                         % (theme.ACCENT_2, theme.ACCENT_2))
        on.toggled.connect(lambda v: self.fx_enable(fid, v))
        extra = [on]
        if e["type"] in ("corner_pin", "crop"):
            edit = QToolButton()
            edit.setText("Edit on Program")
            edit.setCheckable(True)
            edit.setChecked(getattr(self.s,"geometry_focus",None) == (c.id, fid))
            def toggle(enabled):
                self.s.geometry_focus = (c.id, fid) if enabled else None
                self.ctl.program.view.update()
                QTimer.singleShot(0, self.rebuild)
            edit.toggled.connect(toggle)
            extra.append(edit)
        for ic, tip, step, ok in (("up", "Move effect up (effects run top to bottom)", -1, idx > 0),
                                  ("down", "Move effect down", 1, idx < len(c.effects) - 1)):
            b = QToolButton()
            b.setIcon(theme.icon(ic, 12, "#a8a8a8"))
            b.setToolTip(tip)
            b.setEnabled(ok)
            b.clicked.connect(lambda _, st=step: self.fx_move(fid, st))
            extra.append(b)
        dl = QToolButton()
        dl.setIcon(theme.icon("trash", 14, "#a8a8a8"))
        dl.setToolTip("Remove matching effect from selected clips")
        dl.clicked.connect(lambda: self.fx_remove(fid))
        extra.append(dl)
        pb = QToolButton()
        pb.setIcon(theme.icon("preset", 14, "#a8a8a8"))
        pb.setToolTip("Save Preset… (keeps the settings and keyframes; find it under Effects › Presets)")
        pb.clicked.connect(lambda: self.save_preset([fid]))
        extra.insert(0, pb)
        g = section(d["name"], reset=lambda: self.fx_reset(fid), extra=extra, key="fx." + fid,
                    menu=self._menu_fx(fid))
        hdr = g.parentWidget().parentWidget().header
        hdr.setToolTip("Drag onto another effect to change the order (effects run top to bottom)")
        hdr.setAcceptDrops(True)
        filt = _FxHeaderDrag(self, fid)
        filt.setParent(hdr)                     # goes away with the header
        hdr.installEventFilter(filt)
        row = 0
        for p in d["params"]:
            if p.get("visible_if") and not e["params"].get(p["visible_if"]):
                continue
            if p.get("group"):
                title = QLabel(p["group"])
                title.setObjectName("Dim")
                g.addWidget(title, row, 1, 1, 3)
                row += 1
            if p["kind"] == "curve":
                if p["key"] != "curve_master":
                    continue
                from .color_widgets import CurveEditor
                curve = CurveEditor()
                channels = QComboBox()
                points = {}
                for spec in d["params"]:
                    if spec["kind"] == "curve":
                        ch = spec["key"].removeprefix("curve_")
                        channels.addItem(spec["label"], ch)
                        points[ch] = e["params"].get(spec["key"])
                curve.set_curves(points)
                channels.currentIndexChanged.connect(lambda _: curve.set_channel(channels.currentData()))

                def update_curve(channel, value):
                    e["params"]["curve_" + channel] = value
                    self.s.live()

                curve.edited.connect(update_curve)
                curve.finished.connect(lambda: self.s.commit(audio=False))
                g.addWidget(channels, row, 1, 1, 3)
                row += 1
                g.addWidget(curve, row, 1, 1, 3)
            elif p["kind"] == "lut":
                from PyQt6.QtWidgets import QFileDialog, QMessageBox
                import os
                path = e["params"].get("lut", "")
                pick = QPushButton(os.path.basename(path) or p["label"])
                pick.setToolTip(path or "Select a .cube file")

                def browse():
                    from ..color import load_cube
                    filename, _ = QFileDialog.getOpenFileName(self, "Load LUT", "", "Cube LUT (*.cube)")
                    if filename:
                        if load_cube(filename) is None:
                            QMessageBox.warning(self, "Load LUT", "Cannot read this cube.")
                        else:
                            self.fx_set(fid, "lut", filename)

                pick.clicked.connect(browse)
                remove = QPushButton("Clear")
                remove.setEnabled(bool(path))
                remove.clicked.connect(lambda: self.fx_set(fid, "lut", ""))
                g.addWidget(pick, row, 1, 1, 2)
                g.addWidget(remove, row, 3)
            elif p["kind"] == "num":
                self._row(g, row, p["label"], fx_attr(e, p["key"]), p["lo"], p["hi"], p["step"], p["dec"],
                          suffix=p["suffix"])
            elif p["kind"] == "bool":
                cb = QCheckBox(p["label"])
                cb.setChecked(bool(e["params"].get(p["key"], p["default"])))
                cb.toggled.connect(lambda v, k=p["key"]: self.fx_set(fid, k, bool(v)))
                g.addWidget(cb, row, 1, 1, 3)
            elif p["kind"] == "choice":
                g.addWidget(QLabel(p["label"]), row, 1)
                cbx = QComboBox()
                for val, name in p["choices"]:
                    cbx.addItem(name, val)
                cbx.setCurrentIndex(max(0, cbx.findData(e["params"].get(p["key"], p["default"]))))
                cbx.currentIndexChanged.connect(lambda _, k=p["key"], w=cbx: self.fx_set(fid, k, w.currentData()))
                g.addWidget(cbx, row, 2, 1, 2)
            elif p["kind"] == "color":
                g.addWidget(QLabel(p["label"]), row, 1)
                col = e["params"].get(p["key"], p["default"])
                sw_ = QPushButton()
                sw_.setObjectName("ColorSwatch")
                sw_.setFixedSize(44, 18)
                sw_.setToolTip(f"{col} — click to pick a color")
                sw_.setStyleSheet(f"QPushButton {{ background:{col}; border:1px solid #666; border-radius:2px; }}")
                sw_.clicked.connect(lambda _, k=p["key"], cur=col: self._fx_pick_color(fid, k, cur))
                g.addWidget(sw_, row, 2, Qt.AlignmentFlag.AlignLeft)
                ed = QToolButton()
                ed.setIcon(theme.icon("eyedropper", 14, "#a8a8a8"))
                ed.setToolTip("Eyedropper: click in the Program Monitor to sample a color (right-click cancels)")
                ed.setFixedSize(22, 20)
                ed.clicked.connect(lambda _, k=p["key"]: self.fx_eyedropper(fid, k))
                g.addWidget(ed, row, 3, Qt.AlignmentFlag.AlignLeft)
            row += 1
        row = self._fx_mask_rows(g, row, c, e)
        if e["type"] == "warp_stabilizer":
            busy = hasattr(self.ctl, "stabilizing") and self.ctl.stabilizing(c.id, fid)
            n = len((e.get("analysis") or {}).get("traj", []))
            st = QLabel("Analyzing in background…" if busy else
                        (f"Analyzed: {n} frames" if n else "Not analyzed"))
            st.setObjectName("Dim")
            g.addWidget(st, row, 1)
            ab = QPushButton("Analyze")
            ab.setToolTip("Analyze the clip's camera motion again (after trimming or changing speed)")
            ab.setEnabled(not busy and c.kind == "video")
            ab.clicked.connect(lambda: self.ctl.analyze_stabilizer(c.id, fid))
            g.addWidget(ab, row, 2, 1, 2)
            row += 1
        if not d["params"]:
            lab = QLabel("No settings — turns the clip black and white.")
            lab.setObjectName("Dim")
            g.addWidget(lab, 0, 1, 1, 3)

    FX_MASK_FIELDS = (("x", "Center X", -100, 200), ("y", "Center Y", -100, 200), ("w", "Width", 0, 300),
                      ("h", "Height", 0, 300), ("feather", "Feather", 0, 100), ("expansion", "Expansion", -50, 50),
                      ("opacity", "Opacity", 0, 100))

    def _tracking_rows(self, g, r, c, mask, fid=None):
        if c.kind == "video":
            g.addWidget(QLabel("Track Object"), r, 1)
            busy = hasattr(self.ctl, "tracking") and self.ctl.tracking(c.id)
            trow = QHBoxLayout()
            trow.setContentsMargins(0, 0, 0, 0)
            for txt, back, tip in (("◀ Track Backward", True, "from the playhead back to the start of the clip"),
                                   ("Track Forward ▶", False, "from the playhead to the end of the clip")):
                tb = QPushButton("Tracking…" if busy else txt)
                tb.setToolTip(f"Follow the image under the mask {tip} (adds Mask position keyframes on every frame)")
                tb.setEnabled(not busy)
                tb.clicked.connect(lambda _, b=back: self.ctl.track_mask(c.id, backward=b, effect_id=fid))
                trow.addWidget(tb)
            g.addLayout(trow, r, 2, 1, 2)
            r += 1
            tools = QHBoxLayout()
            for label,options in (("−1",dict(single=True,backward=True)),("Both",dict(both=True)),
                                  ("+1",dict(single=True))):
                button = QPushButton(label)
                button.setEnabled(not busy)
                button.setToolTip("Track both directions" if "both" in options else "Track one source frame")
                button.clicked.connect(lambda _,opts=options:self.ctl.track_mask(c.id, effect_id=fid, **opts))
                tools.addWidget(button)
            pins = mask.get("protected",[])
            pin = QPushButton(f"Protect ({len(pins)})")
            pin.setToolTip("Toggle protection at the playhead. Protected source times (s) "
                           +", ".join(f"{t:.3f}" for t in sorted(pins)))
            pin.setEnabled(not busy)
            pin.clicked.connect(lambda:self.ctl.protect_mask(c, fid))
            tools.addWidget(pin)
            g.addLayout(tools,r,2,1,2)
            r += 1
        return r

    def _draw_button(self, g, row, c, fid=None):
        button = QPushButton("Draw Mask")
        button.setObjectName("FxDrawMask" if fid else "OpacityDrawMask")
        hint = "Click around the object in Program. Drag for curves. Click the first point to close. Esc cancels."
        button.setToolTip(hint)

        def begin():
            if self.s.track_locked(c.track_id) or c is not self.s.primary():
                return
            view = self.ctl.program.view
            view.cancel_pen()
            self.s.mask_focus = self.s.pen_graphic = None
            self.s.pen_effect = (c.id, fid) if fid else None
            self.s.set_tool("pen")
            view.setFocus()
            self.s.message.emit(hint, 9000)

        button.clicked.connect(begin)
        g.addWidget(button, row, 2, 1, 2)
        return row+1

    def _fx_mask_rows(self, g, row, c, e) -> int:
        """Mask of one effect (Premiere: the effect only shows inside it). Ellipse / rectangle."""
        fid = e["id"]
        g.addWidget(QLabel("Mask"), row, 1)
        shape = QComboBox()
        shape.setObjectName("FxMaskShape")
        for name, val in (("None", None), ("Ellipse", "ellipse"), ("Rectangle", "rect")):
            shape.addItem(name, val)
        shape.addItem("Free Draw Bezier", "path")
        m = e.get("mask")
        shape.setCurrentIndex(max(0, shape.findData(m["shape"] if m else None)))
        shape.setToolTip("Limit this effect to an area of the clip")
        shape.currentIndexChanged.connect(lambda _: self.fx_set_mask(fid, shape.currentData()))
        g.addWidget(shape, row, 2, 1, 2)
        row = self._draw_button(g, row+1, c, fid)
        if not m:
            return row
        if m.get("shape") == "path":
            self._row(g, row, "Mask Path", fx_attr(e, "mask:pts"), 0, 10000, 1, 0)
            row += 1
        row = self._tracking_rows(g, row, c, m, fid)
        for key, label, lo, hi in self.FX_MASK_FIELDS:
            if m.get("shape") == "path" and key in ("x","y","w","h"):
                continue
            self._row(g, row, "Mask " + label, fx_attr(e, "mask:" + key), lo, hi, 0.5, 1, factor=100, suffix=" %")
            row += 1
            if key == "h":
                self._row(g, row, "Mask Rotation", fx_attr(e, "mask:rotation"), -3600, 3600, 1, 1, suffix="°")
                row += 1
        inv = QCheckBox("Inverted")
        inv.setChecked(bool(m.get("invert")))
        inv.toggled.connect(lambda v: self.fx_mask_field(fid, "invert", bool(v)))
        g.addWidget(inv, row, 1)
        ed = QPushButton("Edit in Program Monitor")
        ed.setObjectName("FxMaskEdit")
        ed.setCheckable(True)
        ed.setChecked(self.s.mask_focus == (c.id, fid))
        ed.setToolTip("Show this effect's mask handles in the Program Monitor (Selection tool)")
        ed.toggled.connect(lambda v: self.fx_mask_focus(c.id, fid, v))
        g.addWidget(ed, row, 2, 1, 2)
        return row + 1

    def fx_set_mask(self, fid, shape):
        """None removes the effect's mask (and its keyframes); a shape adds / changes it."""
        c, e = self._fx_target(fid)
        if e is None:
            return
        if shape == "path":
            self.s.pen_effect = (c.id, fid)
            self.s.set_tool("pen")
            self.ctl.program.view.setFocus()
            return
        self.s.pen_effect = None
        pre = f"fx:{fid}:mask:"
        for a in [a for a in c.keyframes if a.startswith(pre)]:
            if shape is None or (e.get("mask") or {}).get("shape") != shape:
                del c.keyframes[a]
        if shape is None:
            e.pop("mask", None)
            if self.s.mask_focus == (c.id, fid):
                self.s.mask_focus = None
        else:
            from ..model import MASK_DEFAULT
            e["mask"] = {**MASK_DEFAULT, **(e.get("mask") or {}), "shape": shape}
            self.s.mask_focus = (c.id, fid)     # ready to place it on the monitor
        self.s.commit()
        QTimer.singleShot(0, self.rebuild)

    def fx_mask_field(self, fid, key, v):
        c, e = self._fx_target(fid)
        if e is None or not e.get("mask"):
            return
        e["mask"] = {**e["mask"], key: v}
        self.s.commit()

    def fx_mask_focus(self, cid, fid, on):
        self.s.mask_focus = (cid, fid) if on else None
        if on:
            c = self.s.project.clip(cid)
            e = c.effect(fid) if c else None
            self.s.set_tool("pen" if e and (e.get("mask") or {}).get("shape") == "path" else "select")
        self.s.changed.emit()

    def _fx_pick_color(self, fid, key, cur):
        from PyQt6.QtWidgets import QColorDialog
        col = QColorDialog.getColor(QColor(cur), self, "Pick Color")
        if col.isValid():
            self.fx_set(fid, key, col.name())

    def fx_eyedropper(self, fid, key):
        """Sample the Program Monitor (this effect and later ones off) into a color setting of the effect."""
        view = getattr(getattr(self.ctl, "program", None), "view", None)
        if view is None:
            return

        def done(u, v):
            c, e = self._fx_target(fid)
            if e is None:
                return
            pr = self.s.project
            W = max(2, min(960, pr.width))
            H = max(2, int(W * pr.height / max(1, pr.width)))
            # the layer as this effect sees it: this effect and the ones after it are off
            later = c.effects[c.effects.index(e):]
            was = [x.get("on", True) for x in later]
            for x in later:
                x["on"] = False
            try:
                img, arr = self.ctl.renderer.render(pr, self.s.playhead, W, H)
                x = min(W - 1, max(0, int(u * W)))
                y = min(H - 1, max(0, int(v * H)))
                px = arr[max(0, y - 1):y + 2, max(0, x - 1):x + 2, :3].reshape(-1, 3).astype(float).mean(0)
                del img
            finally:
                for x, on in zip(later, was):
                    x["on"] = on
            self.fx_set(fid, key, QColor(int(px[2] + 0.5), int(px[1] + 0.5), int(px[0] + 0.5)).name())
        view.start_pick(done)
        self.s.message.emit("Eyedropper: click in the Program Monitor to pick the color (right-click cancels).", 5000)

    def fx_drop(self, src, dst, below=False) -> bool:
        """Move effect `src` to where effect `dst` is (after it when dropped on its lower half)."""
        c = self.s.primary()
        if c is None or src == dst or c.effect(src) is None or c.effect(dst) is None:
            return False
        e = c.effect(src)
        c.effects.remove(e)
        j = c.effects.index(c.effect(dst)) + (1 if below else 0)
        c.effects.insert(j, e)
        self.s.commit()
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, self.rebuild)       # the header that got the drop is rebuilt away
        return True

    def save_preset(self, fids, name: str | None = None):
        c = self.s.primary()
        if c is None:
            return None
        if name is None:
            e = c.effect(fids[0]) if fids else None
            default = EFFECT_DEFS[e["type"]]["name"] + " Preset" if e else "Preset"
            name, ok = QInputDialog.getText(self, "Save Preset", "Name (use / for folders)", text=default)
            if not ok:
                return None
            if fx_presets.get(name.strip()) is not None and not self.confirm_replace_preset(name.strip()):
                return None
        p = fx_presets.save(name, c, fids)
        if p is not None:
            fx = getattr(self.ctl, "effects", None)
            if fx is not None and hasattr(fx, "build"):
                fx.build()
            self.s.message.emit(f"Saved preset \"{p['name']}\" (Effects › Presets).", 4000)
        return p

    def _fx_target(self, fid):
        c = self.s.primary()
        return (c, c.effect(fid)) if c is not None and c.effect(fid) is not None else (None, None)

    def _matching_effects(self, fid):
        """Resolve the same occurrence of an effect, even when stacks differ."""
        primary, effect = self._fx_target(fid)
        if effect is None:
            return []
        kind = effect["type"]
        index = [e for e in primary.effects if e["type"] == kind].index(effect)
        matches = []
        for clip in self.s.selected_clips():
            if self.s.track_locked(clip.track_id) or (clip.kind == "audio") != (primary.kind == "audio"):
                continue
            peers = [e for e in clip.effects if e["type"] == kind]
            if index < len(peers):
                matches.append((clip, peers[index]))
        return matches

    def _edit_targets(self, clip, attr):
        if attr in ("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y", "opacity"):
            return [(c, attr) for c in self.s.selected_clips()
                    if c.kind != "audio" and not self.s.track_locked(c.track_id)]
        if attr.startswith("fx:"):
            _, fid, param = attr.split(":", 2)
            if not param.startswith("mask:"):
                return [(c, f"fx:{e['id']}:{param}") for c, e in self._matching_effects(fid)]
        return [(clip, attr)] if clip and not self.s.track_locked(clip.track_id) else []

    def fx_set(self, fid, key, value):
        """Set a non-keyframed effect setting (checkbox / list / color)."""
        if self._building:
            return
        matches = self._matching_effects(fid)
        for _, e in matches:
            e["params"][key] = copy.deepcopy(value)
        if matches:
            self.s.commit()
            self.rebuild()

    def fx_enable(self, fid, on):
        if self._building:
            return
        matches = self._matching_effects(fid)
        for _, e in matches:
            e["on"] = bool(on)
        if matches:
            self.s.commit()

    def fx_move(self, fid, step):
        c, e = self._fx_target(fid)
        if e is None:
            return
        i = c.effects.index(e)
        j = max(0, min(len(c.effects) - 1, i + step))
        if i != j:
            c.effects.insert(j, c.effects.pop(i))
            self.s.commit()
            self.rebuild()

    def fx_remove(self, fid):
        matches = self._matching_effects(fid)
        if not matches:
            return
        for c, e in matches:
            c.effects.remove(e)
            prefix = f"fx:{e['id']}:"
            for a in list(c.keyframes):
                if a.startswith(prefix):
                    del c.keyframes[a]
            if getattr(self.s, "geometry_focus", None) == (c.id, e["id"]):
                self.s.geometry_focus = None
        self.s.commit()
        self.rebuild()

    def fx_reset(self, fid):
        matches = self._matching_effects(fid)
        if not matches:
            return
        for c, e in matches:
            for p in EFFECT_DEFS[e["type"]]["params"]:
                e["params"][p["key"]] = copy.deepcopy(p["default"])
                c.keyframes.pop(fx_attr(e, p["key"]), None)
        self.s.commit()
        self.rebuild()

    def toggle_graph(self, attr):
        if attr in self.expanded:
            self.expanded.discard(attr)
        else:
            self.expanded.add(attr)
        self.rebuild()
        if attr in self.axes:
            axis = self.axes[attr]

            def reveal_graph():
                if self.axes.get(attr) is not axis or not axis.isVisible():
                    return
                # A narrow dock can put the entire curve beyond the viewport.
                viewport = self.scroll.viewport()
                if self.lanes.mapTo(viewport, QPoint()).x() + self.lanes.width() // 2 <= viewport.width():
                    return
                edge = self.lanes.mapTo(self.body, QPoint(self.lanes.width(), 0)).x()
                middle = axis.mapTo(self.body, axis.rect().center()).y()
                self.scroll.ensureVisible(edge, middle, 0, axis.height() // 2)

            QTimer.singleShot(0, reveal_graph)

    def _row(self, g, r, label, key, lo, hi, step, dec, factor=1.0, suffix=""):
        """A keyframable property row. key = the property ("@a:volume": of the linked audio clip)."""
        c, attr = self.target(key)
        top = Qt.AlignmentFlag.AlignTop
        arrow = QToolButton()
        arrow.setObjectName("Twisty")
        open_ = key in self.expanded and not isinstance(c.value(attr, self.s.playhead), list)
        arrow.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)
        arrow.setToolTip("Show or hide Value and Velocity graphs")
        arrow.setFixedSize(16, 20)
        arrow.setStyleSheet("QToolButton { border:none; background:transparent; padding:2px; color:#b8b8b8; }")
        arrow.clicked.connect(lambda: self.toggle_graph(key))
        sw = QToolButton()
        sw.setIcon(theme.icon("stopwatch", 16, "#9a9a9a", theme.ACCENT_2))
        sw.setToolTip("Toggle animation")
        sw.setCheckable(True)
        sw.setChecked(c.animated(attr))
        sw.setFixedSize(22, theme.PANEL_ROW)
        lead = QWidget()
        ll = QHBoxLayout(lead)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addWidget(arrow)
        ll.addWidget(sw)
        sp = ScrubSpin()
        sp.setToolTip("Drag left / right to change (Shift: faster, Ctrl: finer) • click to type")
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(dec)
        sp.setSuffix(suffix)
        sp.setKeyboardTracking(False)
        sp.setMinimumWidth(92)
        sp.setMinimumHeight(theme.PANEL_ROW)
        v0 = c.value(attr, self.s.playhead)
        if isinstance(v0, list):     # Mask Path: the spin box only shows the point count
            arrow.setEnabled(False)
            arrow.setArrowType(Qt.ArrowType.NoArrow)
            sp.setEnabled(False)
            sp.setSuffix(" points")
            sp.setDecimals(0)
            sp.setToolTip("Keyframes of the Pen mask's points: with the Pen Tool, drag points at another time")
            v0 = len(v0)
        sp.setValue(v0 * factor)
        prev = QToolButton()
        prev.setIcon(theme.icon("prev", 12, theme.TEXT_BRIGHT))
        prev.setToolTip("Go to Previous Keyframe")
        add = QToolButton()
        add.setIcon(theme.icon("diamond", 12))
        add.setToolTip("Add / Remove Keyframe")
        nxt = QToolButton()
        nxt.setIcon(theme.icon("next", 12, theme.TEXT_BRIGHT))
        nxt.setToolTip("Go to Next Keyframe")
        nav = QHBoxLayout()
        nav.setSpacing(0)
        for b in (prev, add, nxt):
            b.setFixedSize(20, theme.PANEL_ROW)
            nav.addWidget(b)
        navw = QWidget()
        navw.setLayout(nav)
        nav.setContentsMargins(0, 0, 0, 0)
        # label cell grows by the graph height when the property is expanded
        box = QWidget()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(0)
        lab = QLabel(label)
        lab.setMinimumHeight(sp.sizeHint().height())
        bv.addWidget(lab)
        if open_:
            spacer = QWidget()
            bv.addWidget(spacer)
            axis = self.axes[key] = GraphScale(self, key, spacer)
            g.addWidget(axis, r, 1, 1, 4, Qt.AlignmentFlag.AlignBottom)
        g.addWidget(lead, r, 0, top)
        g.addWidget(box, r, 1, top)
        g.addWidget(sp, r, 2, top)
        g.addWidget(navw, r, 3, top)
        self.row_boxes[key] = box
        if open_:
            axis.raise_()

        def on_val(v):
            if self._building:
                return
            cc = self.target(key)[0]
            for target, prop in self._edit_targets(cc, attr):
                target.set_value(prop, self.s.playhead, v / factor)
            self.s.live(audio=attr == "volume")

        def on_sw(on):
            cc = self.target(key)[0]
            if on == cc.animated(attr):
                return
            n = len(cc.keyframes.get(attr, [])) if not on else 0
            if n and not self.confirm_clear_keys(self.prop_name(key, label), n):
                sw.blockSignals(True)            # Cancel: the button, the keys and the history stay as they were
                sw.setChecked(True)
                sw.blockSignals(False)
                return
            cc.toggle_animation(attr, self.s.playhead)   # keeps the value at the playhead as the static value
            self.s.commit()

        def on_add():
            cc = self.target(key)[0]
            t = round(self.s.playhead - cc.start, 4)
            if not cc.animated(attr):
                cc.toggle_animation(attr, self.s.playhead)
                sw.setChecked(True)
            else:
                keys = cc.keyframes[attr]
                hit = next((k for k in keys if abs(k[0] - t) < 1e-3), None)
                if hit and len(keys) > 1:
                    keys.remove(hit)
                elif not hit:
                    cc.set_value(attr, self.s.playhead, cc.value(attr, self.s.playhead))
            self.s.commit()

        def on_nav(direction):
            cc = self.target(key)[0]
            keys = self.lanes.visible_keys(cc, cc.keyframes.get(attr, []))
            t = self.s.playhead - cc.start
            if direction < 0:
                cand = [k[0] for k in keys if k[0] < t - 1e-3]
                if cand:
                    self.s.set_playhead(cc.start + max(cand))
            else:
                cand = [k[0] for k in keys if k[0] > t + 1e-3]
                if cand:
                    self.s.set_playhead(cc.start + min(cand))

        sp.valueChanged.connect(on_val)
        sp.scrubFinished.connect(self.s.commit)
        sw.toggled.connect(on_sw)
        add.clicked.connect(on_add)
        prev.clicked.connect(lambda: on_nav(-1))
        nxt.clicked.connect(lambda: on_nav(1))
        g.addWidget(self._reset_button(key), r, 4, top)
        strip = _AttrKeys(self.lanes, key, prev, nxt)
        strip.sync_navigation(c, c.keyframes.get(attr), self.s.playhead - c.start)
        self.rows[key] = (sp, factor, strip, sw)

    def prop_name(self, key, label):
        """The property's name for messages: effect parameters carry their effect, linked audio says so."""
        c, attr = self.target(key)
        name = label
        if attr.startswith("fx:") and c is not None:
            fid = attr.split(":")[1]
            e = next((e for e in c.effects if e.get("id") == fid), None)
            if e is not None:
                name = f"{EFFECT_DEFS.get(e.get('type'), {}).get('name', e.get('type'))} › {label}"
        if key.startswith("@a:"):
            name = f"Audio › {name}"
        return name

    def _fade_curve_combo(self, aud, side):
        """Curve of a clip fade: Linear (the old fade inside the clip) or an audio transition; a typed fade
        meeting a typed fade of the touching clip is a crossfade on the cut."""
        from ..model import AUDIO_TRANSITIONS
        cb = QComboBox()
        cb.setObjectName(f"FadeCurve_{side}")
        cb.addItem("Linear (inside clip)", "")
        for k, n in AUDIO_TRANSITIONS.items():
            cb.addItem(n, k)
        cb.setCurrentIndex(max(0, cb.findData(getattr(aud, f"audio_fade_{side}_type", ""))))
        cb.setToolTip("Fade curve. Constant Power / Constant Gain / Exponential Fade on both sides of a cut "
                      "make one crossfade centred on the cut.")

        def on(i, a=aud):
            setattr(a, f"audio_fade_{side}_type", cb.itemData(i))
            self.s.commit()
        cb.currentIndexChanged.connect(on)
        return cb

    def confirm_replace_preset(self, name):
        """Save Preset with the name of an existing preset updates it: ask first (Cancel is the default)."""
        title = "Replace Preset"
        text = f"A preset named \"{name}\" already exists.\nReplace it with the selected effects?"
        if self._confirm_hook is not None:
            return bool(self._confirm_hook(title, text))
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        ok = box.addButton("Replace", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is ok

    def confirm_clear_keys(self, name, n):
        """Turning the stopwatch off deletes the keyframes: ask first (Cancel is the default and Esc)."""
        title = "Turn Off Animation"
        text = (f"Turning off the stopwatch for \"{name}\" deletes its {n} keyframe{'s' if n != 1 else ''}.\n"
                "The value at the current time is kept.")
        if self._confirm_hook is not None:
            return bool(self._confirm_hook(title, text))
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=self)
        ok = box.addButton("Delete Keyframes", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is ok

    def _plain(self, g, r, label, key, lo, hi, step, dec, factor=1.0, suffix="", audio=False):
        c, attr = self.target(key)
        sp = ScrubSpin()
        sp.setToolTip("Drag left / right to change (Shift: faster, Ctrl: finer) • click to type")
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(dec)
        sp.setSuffix(suffix)
        sp.setKeyboardTracking(False)
        sp.setValue(getattr(c, attr) * factor)

        def on(v):
            if self._building:
                return
            for cc in self.s.selected_clips():
                if cc.kind == c.kind and not self.s.track_locked(cc.track_id):
                    setattr(cc, attr, v / factor)
            self.s.live(audio=audio)
        sp.valueChanged.connect(on)
        sp.scrubFinished.connect(self.s.commit)
        g.addWidget(QLabel(label), r, 1)
        g.addWidget(sp, r, 2)
        g.addWidget(self._reset_button("plain:" + key), r, 4)
        self.rows["plain:" + key] = (sp, factor, None, None)

    def _follow_time(self, t):
        c = self.s.primary()
        if c is None:
            return
        linked = self.s.project.clip(self._aclip) if self._aclip else None
        if self.s.project._frame_index is None or c.keyframes or (linked and linked.keyframes):
            self.refresh()
            return
        # Only the two playhead guides move for static controls.
        visible = c.start - 1e-6 <= t <= c.end + 1e-6
        if visible or getattr(self, "_head_visible", True):
            self.lanes.update()
            self.ruler.update()
        self._head_visible = visible

    def refresh(self):
        self._head_visible = True
        c = self.s.primary()
        if c is None or self._building:
            return
        self._building = True
        last = 0.0
        for attr, (sp, factor, strip, sw) in self.rows.items():
            cc, a = self.target(attr)
            if attr.startswith("plain:"):
                val = getattr(cc, a) * factor
            else:
                val = cc.value(a, self.s.playhead)
                val = (len(val) if isinstance(val, list) else val) * factor
            if abs(sp.value() - val) > 1e-6 and not sp.hasFocus():
                sp.blockSignals(True)
                sp.setValue(val)
                sp.blockSignals(False)
            if strip is not None:
                keys = cc.keyframes.get(a)
                strip.sync_navigation(cc, keys, self.s.playhead - cc.start)
                if keys:
                    last = max(last, keys[-1][0])
                if sw.isChecked() != bool(keys):
                    sw.blockSignals(True)
                    sw.setChecked(bool(keys))
                    sw.blockSignals(False)
                strip.update()
                if attr in self.axes:
                    self.axes[attr].update()
        if not self.lanes.pinned and self.lanes._drag is None and self.lanes._last_time != last:
            self.lanes._last_time = last
            if self.lanes.view and self.lanes.view[1] > self.lanes.extent():
                self.lanes.view = None
            self.view_changed()
        self._building = False
        self.lanes.update()
        self.ruler.update()

    def _reset_motion(self):
        for c in self.s.selected_clips():
            if c.kind == "audio" or self.s.track_locked(c.track_id):
                continue
            for a in ("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y"):
                c.keyframes.pop(a, None)
            c.pos_x, c.pos_y, c.scale, c.rotation = 0.5, 0.5, 1.0, 0.0
            c.anchor_x = c.anchor_y = 0.5
        self.s.commit()
        self.rebuild()

    MASK_FIELDS = (("x", "Mask Center X", -100, 200), ("y", "Mask Center Y", -100, 200),
                   ("w", "Mask Width", 0, 300), ("h", "Mask Height", 0, 300),
                   ("feather", "Mask Feather", 0, 100), ("expansion", "Mask Expansion", -50, 50),
                   ("opacity", "Mask Opacity", 0, 100))

    def _mask_rows(self, g, row, c):
        g.addWidget(QLabel("Mask"), row, 1)
        shape = QComboBox()
        shape.addItem("None", None)
        shape.addItem("Ellipse", "ellipse")
        shape.addItem("Rectangle", "rect")
        shape.addItem("Free Draw (Pen)", "path")
        shape.setCurrentIndex(max(0, shape.findData(c.mask["shape"] if c.mask else None)))
        shape.setToolTip("Opacity mask: shows only part of the clip (the outline appears in the Program monitor)\n"
                         "Free Draw: draw it with the Pen Tool (P) — click points on the clip, click the first "
                         "point to close; with the Pen Tool, drag a point to move it")
        g.addWidget(shape, row, 2, 1, 2)

        def on_shape(_=None):
            k = shape.currentData()
            self.s.mask_focus = self.s.pen_effect = None
            for cc in self.s.selected_clips():
                if cc.kind == "audio":
                    continue
                if k is None:
                    cc.clear_mask()
                    continue
                if cc.mask and cc.mask.get("shape") != k:     # another kind of shape: old keys don't apply
                    for a in [a for a in cc.keyframes if a.startswith("mask:")]:
                        del cc.keyframes[a]
                cc.mask = {**MASK_DEFAULT, **(cc.mask or {}), "shape": k}
                if k == "path" and not cc.mask.get("pts"):
                    cc.mask["pts"] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
            self.s.commit()
            if k == "path":
                self.s.set_tool("pen")          # ready to reshape / redraw it
            self.rebuild()
        shape.currentIndexChanged.connect(on_shape)
        self._draw_button(g, row+1, c)
        row += 1
        if not c.mask:
            return
        m = {**MASK_DEFAULT, **c.mask}
        r = row + 1
        if m["shape"] == "path":
            self._row(g, r, "Mask Path", "mask:pts", 0, 10000, 1, 0)
            r += 1
        for key, label, lo, hi in self.MASK_FIELDS:
            if m["shape"] == "path" and key in ("x", "y", "w", "h"):
                continue                       # a Pen path is placed by its points
            self._row(g, r, label, "mask:" + key, lo, hi, 0.5, 1, factor=100, suffix=" %")
            r += 1
            if key == "h" and m["shape"] != "path":
                self._row(g, r, "Mask Rotation", "mask:rotation", -3600, 3600, 1, 1, suffix="°")
                r += 1
        r = self._tracking_rows(g, r, c, m)
        inv = QCheckBox("Inverted")
        inv.setChecked(bool(m["invert"]))

        def on_inv(v):
            for cc in self.s.selected_clips():
                if cc.mask:
                    cc.mask = {**cc.mask, "invert": bool(v)}
            self.s.commit()
        inv.toggled.connect(on_inv)
        g.addWidget(inv, r, 2, 1, 2)

    def _set_blend(self):
        if self._building:
            return
        mode = self.blend.currentData()
        for c in self.s.selected_clips():
            if c.kind != "audio" and not self.s.track_locked(c.track_id):
                c.blend = mode
        self.s.commit()

    def _clear_lumetri(self):
        for c in self.s.selected_clips():
            c.lumetri = {}
        self.s.commit()
        self.rebuild()
