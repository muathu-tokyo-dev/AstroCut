"""Effect Controls: thuộc tính bên trái, một timeline keyframe chung bên phải (như Premiere)."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QActionGroup, QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
                             QInputDialog, QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                             QToolButton, QVBoxLayout, QWidget)

from .. import fx_presets, theme
from ..effects import EFFECT_DEFS, fx_attr
from ..model import BLEND_MODES, INTERPOLATIONS, MASK_DEFAULT, TRANSITIONS, Clip, key_infl, key_interp
from ..session import Session
from ..widgets import ScrubSpin, Section

GRAPH_H = 130          # height of an expanded value graph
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


def draw_key(p: QPainter, x: float, y: float, mode: str):
    """Keyframe glyph: ◆ linear, ● bezier, ■ hold, half-round for ease in / ease out."""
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

    def __init__(self, lanes: "KeyLanes", attr: str):
        self.lanes, self.attr = lanes, attr

    def _set_interp(self, t_rel, mode):
        c = self.lanes.s.primary()
        if c is None:
            return
        keys = c.keyframes.get(self.attr, [])
        for k in (keys if t_rel is None else [c.key_at(self.attr, t_rel)]):
            if k is not None:
                c.set_interp(self.attr, k[0], mode)
        self.lanes.s.commit()
        self.lanes.update()

    def update(self):
        self.lanes.update()


class EcRuler(QWidget):
    """Time ruler above the keyframe area: click / drag to move the playhead smoothly."""

    def __init__(self, lanes: "KeyLanes"):
        super().__init__()
        self.lanes = lanes
        self.setFixedHeight(26)
        self.setMouseTracking(False)
        self._drag = False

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
        x0, x1 = L.x_of(0) + dx, L.x_of(c.duration) + dx
        p.fillRect(QRectF(x0, 16, x1 - x0, 9), QColor(58, 138, 150) if c.kind != "audio" else QColor(48, 112, 72))
        f = QFont(theme.UI_FONT)
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(235, 235, 235))
        p.drawText(QRectF(x0 + 4, 15, max(0.0, x1 - x0 - 8), 11), Qt.AlignmentFlag.AlignVCenter, c.name)
        fps = self.lanes.s.project.fps
        step = next((s for s in (1 / fps, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60) if s * L.pps() >= 70), 120)
        p.setPen(QColor(150, 150, 150))
        t = 0.0
        n = 0
        while t <= c.duration + 1e-6 and n < 400:
            x = L.x_of(t) + dx
            p.drawLine(QPointF(x, 10), QPointF(x, 15))
            sec = c.start + t
            lab = f"{int(sec // 60):02d}:{int(sec % 60):02d}:{int(round((sec % 1) * fps)) % fps:02d}"
            p.drawText(QPointF(x + 2, 9), lab)
            t += step
            n += 1
        ph = self.lanes.s.playhead - c.start
        if -1e-6 <= ph <= c.duration + 1e-6:
            x = L.x_of(ph) + dx
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setBrush(QColor(theme.PLAYHEAD))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([QPointF(x - 5, 0), QPointF(x + 6, 0), QPointF(x + 0.5, 9)]))
            p.setPen(QPen(QColor(theme.PLAYHEAD), 1))
            p.drawLine(QPointF(x + 0.5, 0), QPointF(x + 0.5, self.height()))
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
            self._drag = True
            self._seek(e.position().x())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._seek(e.position().x())

    def mouseReleaseEvent(self, e):
        self._drag = False


class KeyLanes(QWidget):
    """Shared keyframe timeline: one lane per animatable property (aligned with its row on the left).
    Click a key to select it (Shift / Ctrl add), drag on empty space for a selection box, drag keys to
    move them, right-click for interpolation. Expanded properties (▸) also show a value graph: drag a
    point up / down to change its value, drag the round handles to shape the curve."""

    def __init__(self, ec: "EffectControls"):
        super().__init__()
        self.ec = ec
        self.s = ec.s
        self.sel: set[int] = set()            # id() of selected key lists
        self._drag = None
        self.setMinimumWidth(160)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    # ---- geometry
    def pps(self) -> float:
        c = self.s.primary()
        return (self.width() - 2 * LANE_PAD) / max(1e-6, c.duration if c else 1.0)

    def x_of(self, t_rel: float) -> float:
        return LANE_PAD + t_rel * self.pps()

    def t_of(self, x: float) -> float:
        return (x - LANE_PAD) / max(1e-6, self.pps())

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
            if attr in self.ec.expanded and box is not None:
                bt = box.mapTo(self.ec.body, QPoint(0, 0)).y() - self.mapTo(self.ec.body, QPoint(0, 0)).y()
                gtop = lane.bottom() + 4
                graph = QRectF(LANE_PAD, gtop, self.width() - 2 * LANE_PAD, max(30.0, bt + box.height() - gtop - 4))
            out.append((attr, lane, graph))
        return out

    def _range(self, c: Clip, attr: str):
        vals = [k[1] for k in c.keyframes.get(attr, [])] or [c.base_value(attr)]
        if not all(isinstance(v, (int, float)) for v in vals):
            return 0.0, 1.0               # a mask path: no value graph
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-6:
            pad = max(abs(hi) * 0.25, 0.1)
        else:
            pad = (hi - lo) * 0.15
        return lo - pad, hi + pad

    def _gy(self, g: QRectF, v, lo, hi) -> float:
        return g.bottom() - (v - lo) / max(1e-9, hi - lo) * g.height()

    def _handles(self, c: Clip, attr: str, g: QRectF):
        """Curve handles in the graph: (key, side, QPointF of handle, QPointF of key)."""
        keys = c.keyframes.get(attr, [])
        lo, hi = self._range(c, attr)
        out = []
        for i, k in enumerate(keys):
            m = key_interp(k)
            kp = QPointF(self.x_of(k[0]), self._gy(g, k[1], lo, hi))
            inf = key_infl(k)
            if i < len(keys) - 1 and m in ("bezier", "ease_out"):
                ht = k[0] + inf.get("o", 1 / 3) * (keys[i + 1][0] - k[0])
                out.append((k, "o", QPointF(self.x_of(ht), kp.y()), kp))
            if i > 0 and m in ("bezier", "ease_in"):
                ht = k[0] - inf.get("i", 1 / 3) * (k[0] - keys[i - 1][0])
                out.append((k, "i", QPointF(self.x_of(ht), kp.y()), kp))
        return out

    def key_points(self, c: Clip):
        """(attr, key, QPointF) for every keyframe glyph: in its lane and, if expanded, in its graph."""
        pts = []
        for attr, lane, g in self.lanes():
            keys = c.keyframes.get(attr, [])
            lo, hi = self._range(c, attr)
            for k in keys:
                pts.append((attr, k, QPointF(self.x_of(k[0]), lane.center().y()), "lane"))
                if g is not None:
                    pts.append((attr, k, QPointF(self.x_of(k[0]), self._gy(g, k[1], lo, hi)), "graph"))
        return pts

    def all_keys(self, c: Clip):
        return [(attr, k) for attr, _, _ in self.lanes() for k in c.keyframes.get(attr, [])]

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
            draw_key(p, pt.x(), pt.y(), key_interp(k))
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

    def _paint_graph(self, p: QPainter, c: Clip, attr: str, g: QRectF):
        p.fillRect(g, QColor(24, 24, 24))
        p.setPen(QColor(48, 48, 48))
        for i in range(1, 4):
            y = g.top() + g.height() * i / 4
            p.drawLine(QPointF(g.left(), y), QPointF(g.right(), y))
        lo, hi = self._range(c, attr)
        f = QFont(theme.UI_FONT)
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(QColor(120, 120, 120))
        factor = self.ec.rows[attr][1]
        p.drawText(QPointF(g.left() + 3, g.top() + 10), f"{hi * factor:.1f}")
        p.drawText(QPointF(g.left() + 3, g.bottom() - 3), f"{lo * factor:.1f}")
        path = QPainterPath()
        n = max(2, int(g.width() / 2))
        for i in range(n + 1):
            t = c.duration * i / n
            pt = QPointF(self.x_of(t), self._gy(g, c.value(attr, c.start + t), lo, hi))
            path.lineTo(pt) if i else path.moveTo(pt)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(theme.ACCENT_2), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        for k, side, hp, kp in self._handles(c, attr, g):
            p.setPen(QPen(QColor(200, 200, 200, 170), 1))
            p.drawLine(kp, hp)
            p.setBrush(QColor(240, 240, 240))
            p.drawEllipse(hp, 3.5, 3.5)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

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
        mods = e.modifiers()
        add = bool(mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        h = self._hit_handle(c, pos)
        if h is not None:
            attr, k, side, g = h
            self._drag = {"mode": "handle", "attr": attr, "k": k, "side": side, "moved": False}
            return
        hit = self._hit_key(c, pos)
        if hit is not None:
            attr, k, where = hit
            if add:
                self.sel ^= {id(k)}
            elif id(k) not in self.sel:
                self.sel = {id(k)}
            grabbed = [(a, kk, kk[0], kk[1]) for a, kk in self.all_keys(c) if id(kk) in self.sel]
            g = next((gr for a, ln, gr in self.lanes() if a == attr), None)
            self._drag = {"mode": "move", "x0": pos.x(), "y0": pos.y(), "keys": grabbed, "moved": False,
                          "grab": (attr, k, k[0], k[1]), "graph": g if where == "graph" else None}
            self.update()
            return
        if not add:
            self.sel = set()
        self._drag = {"mode": "marquee", "p0": pos, "rect": None, "base": set(self.sel), "moved": False}
        self.update()

    def mouseMoveEvent(self, e):
        d = self._drag
        c = self.s.primary()
        if d is None or c is None:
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
        if d["mode"] == "handle":
            attr, k, side = d["attr"], d["k"], d["side"]
            keys = c.keyframes.get(attr, [])
            i = next((j for j, kk in enumerate(keys) if kk is k), None)
            if i is None:
                return
            t = self.t_of(pos.x())
            if side == "o" and i < len(keys) - 1:
                Clip.set_influence(k, "o", (t - k[0]) / max(1e-6, keys[i + 1][0] - k[0]))
            elif side == "i" and i > 0:
                Clip.set_influence(k, "i", (k[0] - t) / max(1e-6, k[0] - keys[i - 1][0]))
            d["moved"] = True
            self.s.live(audio=attr == "volume")
            self.update()
            return
        if d["mode"] == "move":
            if not d["moved"] and abs(pos.x() - d["x0"]) < 3 and abs(pos.y() - d["y0"]) < 3:
                return
            d["moved"] = True
            dt = (pos.x() - d["x0"]) / max(1e-6, self.pps())
            ga, gk, gt0, gv0 = d["grab"]
            # snap the grabbed key to the playhead
            ph = self.s.playhead - c.start
            if abs((gt0 + dt - ph) * self.pps()) < 6:
                dt = ph - gt0
            touched = set()
            for attr, k, t0, v0 in d["keys"]:
                k[0] = round(max(0.0, min(c.duration, t0 + dt)), 4)
                touched.add(attr)
            g = d["graph"]
            if g is not None:          # dragging in the value graph also changes the value
                lo, hi = self._range_fixed(d, c, ga)
                gk[1] = gv0 - (pos.y() - d["y0"]) / max(1.0, g.height()) * (hi - lo)
            for attr in touched:
                c.keyframes[attr].sort(key=lambda kk: kk[0])
            self.s.live(audio="volume" in touched)
            self.update()

    def _range_fixed(self, d, c, attr):
        if "range" not in d:
            d["range"] = self._range(c, attr)
        return d["range"]

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        c = self.s.primary()
        if d is None or c is None:
            return
        if d["mode"] in ("move", "handle") and d["moved"]:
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
        for attr, lane, g in self.lanes():          # double-click a lane: add a keyframe there
            if lane.contains(e.position()) and c.animated(attr):
                t = max(0.0, min(c.duration, self.t_of(e.position().x())))
                c.set_value(attr, c.start + t, c.value(attr, c.start + t))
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
        if chosen:
            cur = key_interp(chosen[0][1])
            grp = QActionGroup(m)
            sub = m.addMenu(f"Interpolation ({len(chosen)} keyframe{'s' if len(chosen) > 1 else ''})")
            for mode, label in INTERPOLATIONS.items():
                a = sub.addAction(label)
                a.setCheckable(True)
                a.setChecked(all(key_interp(k) == mode for _, k in chosen))
                grp.addAction(a)
                a.triggered.connect(lambda _=False, mode=mode: self.set_interp_selected(mode))
            m.addAction("Reset Curve Handles", self.reset_curves)
            m.addSeparator()
            m.addAction("Delete", self.delete_selected)
        m.addAction("Select All Keyframes (Ctrl+A)", self.select_all)
        m.exec(e.globalPos())

    def event(self, e):
        # Delete / Ctrl+A here act on keyframes, not on the app's shortcuts (Delete would remove the clip)
        if e.type() == QEvent.Type.ShortcutOverride:
            if (e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.sel) or \
                    (e.key() == Qt.Key.Key_A and e.modifiers() & Qt.KeyboardModifier.ControlModifier):
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif e.key() == Qt.Key.Key_A and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.select_all()
        else:
            super().keyPressEvent(e)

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
                c.set_interp(attr, k[0], mode)
        self.s.commit()
        self.update()

    def reset_curves(self):
        c = self.s.primary()
        for attr, k in (self.all_keys(c) if c else []):
            if id(k) in self.sel and len(k) > 3:
                del k[3:]
        self.s.commit()
        self.update()

    def delete_selected(self):
        c = self.s.primary()
        if c is None or not self.sel:
            return
        for attr in list(c.keyframes):
            keys = c.keyframes[attr]
            gone = [k for k in keys if id(k) in self.sel]
            if not gone:
                continue
            if len(gone) == len(keys):       # all keys of the property: stop animating, keep the value here
                c.toggle_animation(attr, self.s.playhead)
            else:
                for k in gone:
                    keys.remove(k)
        self.sel = set()
        self.s.commit()


class EffectControls(QWidget):
    """Left: properties (collapsible sections). Right: one keyframe timeline shared by all of them."""

    def __init__(self, session: Session, controller):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.rows: dict[str, tuple] = {}
        self.row_boxes: dict[str, QWidget] = {}
        self.expanded: set[str] = set()
        self._building = False
        self._trash = QWidget()                  # holds rebuilt-away widgets until deleteLater runs
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(4)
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
        v.addWidget(self.scroll, 1)
        session.selectionChanged.connect(self._on_selection)
        # undo / redo send selectionChanged right after projectReset: rebuild once, then
        session.projectReset.connect(lambda: None if session.restoring else self._on_selection())
        session.structureChanged.connect(self.rebuild)
        session.changed.connect(self.refresh)
        session.playheadChanged.connect(lambda _: self.refresh())
        self.rebuild()

    def widget(self) -> QWidget:
        """Content widget (same call as when this panel was a QScrollArea)."""
        return self.body

    def _on_selection(self):
        self.lanes.sel = set()
        self.rebuild()

    def _sync(self):
        self.head.setMaximumWidth(max(1, self.left.width()))
        self.lanes.update()
        self.ruler.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync()

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.lanes.update()
        return False

    # ------------------------------------------------ dựng
    def rebuild(self):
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
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        outer.addWidget(page, 1)
        self.rows = {}
        self.row_boxes = {}
        c = self.s.primary()
        self.lanes.setVisible(c is not None)
        self.ruler.setVisible(c is not None)
        if c is None:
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

        def section(title, reset=None, extra=(), key=None):
            right = list(extra)
            if reset is not None:
                rb = QToolButton()
                rb.setIcon(theme.icon("reset", 14, "#a8a8a8"))
                rb.setToolTip(f"Reset {title}")
                rb.clicked.connect(reset)
                right.append(rb)
            g = QGridLayout()
            g.setHorizontalSpacing(4)
            g.setVerticalSpacing(1)
            sec = Section(title, key="ec." + (key or title), fx=True, right=right, layout=g)
            g.setContentsMargins(4, 2, 6, 6)
            v.addWidget(sec)
            return g

        if c.kind != "audio":
            band("Video")
            g = section("Motion", reset=self._reset_motion)
            self._row(g, 0, "Position X", "pos_x", -2 * pr.width, 3 * pr.width, 1, 1, factor=pr.width, suffix=" px")
            self._row(g, 1, "Position Y", "pos_y", -2 * pr.height, 3 * pr.height, 1, 1, factor=pr.height, suffix=" px")
            self._row(g, 2, "Scale", "scale", 0, 2000, 1, 1, factor=100, suffix=" %")
            self._row(g, 3, "Rotation", "rotation", -3600, 3600, 1, 1, suffix=" °")
            self._row(g, 4, "Anchor Point X", "anchor_x", -2 * pr.width, 3 * pr.width, 1, 1, factor=pr.width,
                      suffix=" px")
            self._row(g, 5, "Anchor Point Y", "anchor_y", -2 * pr.height, 3 * pr.height, 1, 1, factor=pr.height,
                      suffix=" px")
            g = section("Opacity")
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
                g = section("Time Remapping")
                self._row(g, 0, "Speed", "remap", 0, 1000, 5, 1, factor=100, suffix=" %")
                note = QLabel("Keyframe Speed to ramp or freeze (0 %). Video only — audio keeps the clip speed.")
                note.setObjectName("Dim")
                note.setWordWrap(True)
                g.addWidget(note, 1, 1, 1, 4)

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
                cur = getattr(c, attr)
                cb.setCurrentIndex(max(0, cb.findData(cur["type"] if cur else None)))
                sp = QDoubleSpinBox()
                sp.setRange(0.1, 10)
                sp.setSingleStep(0.25)
                sp.setSuffix(" s")
                sp.setValue(cur["dur"] if cur else 1.0)
                sp.setKeyboardTracking(False)

                def on(_=None, attr=attr, cb=cb, sp=sp):
                    k = cb.currentData()
                    for cc in self.s.selected_clips():
                        if cc.kind != "audio":
                            setattr(cc, attr, {"type": k, "dur": sp.value()} if k else None)
                    self.s.live()
                cb.currentIndexChanged.connect(on)
                sp.valueChanged.connect(on)
                g.addWidget(cb, i, 1)
                g.addWidget(sp, i, 2)

        if c.kind == "audio":
            band("Audio")
            g = section("Volume")
            self._row(g, 0, "Level", "volume", 0, 400, 1, 1, factor=100, suffix=" %")
            g = section("Panner")
            self._plain(g, 0, "Balance", "pan", -100, 100, 5, 0, factor=100, audio=True)
            g = section("Constant Power")
            self._plain(g, 0, "Fade In", "audio_fade_in", 0, 30, 0.25, 2, suffix=" s", audio=True)
            self._plain(g, 1, "Fade Out", "audio_fade_out", 0, 30, 0.25, 2, suffix=" s", audio=True)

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
        dl.setToolTip("Remove effect")
        dl.clicked.connect(lambda: self.fx_remove(fid))
        extra.append(dl)
        pb = QToolButton()
        pb.setIcon(theme.icon("preset", 14, "#a8a8a8"))
        pb.setToolTip("Save Preset… (keeps the settings and keyframes; find it under Effects › Presets)")
        pb.clicked.connect(lambda: self.save_preset([fid]))
        extra.insert(0, pb)
        g = section(d["name"], reset=lambda: self.fx_reset(fid), extra=extra, key="fx." + fid)
        hdr = g.parentWidget().parentWidget().header
        hdr.setToolTip("Drag onto another effect to change the order (effects run top to bottom)")
        hdr.setAcceptDrops(True)
        filt = _FxHeaderDrag(self, fid)
        filt.setParent(hdr)                     # goes away with the header
        hdr.installEventFilter(filt)
        row = 0
        for p in d["params"]:
            if p["kind"] == "num":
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

    def _fx_mask_rows(self, g, row, c, e) -> int:
        """Mask of one effect (Premiere: the effect only shows inside it). Ellipse / rectangle."""
        fid = e["id"]
        g.addWidget(QLabel("Mask"), row, 1)
        shape = QComboBox()
        shape.setObjectName("FxMaskShape")
        for name, val in (("None", None), ("Ellipse", "ellipse"), ("Rectangle", "rect")):
            shape.addItem(name, val)
        m = e.get("mask")
        shape.setCurrentIndex(max(0, shape.findData(m["shape"] if m else None)))
        shape.setToolTip("Limit this effect to an area of the clip")
        shape.currentIndexChanged.connect(lambda _: self.fx_set_mask(fid, shape.currentData()))
        g.addWidget(shape, row, 2, 1, 2)
        row += 1
        if not m:
            return row
        for key, label, lo, hi in self.FX_MASK_FIELDS:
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
            name, ok = QInputDialog.getText(self, "Save Preset", "Preset name:", text=default)
            if not ok:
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

    def fx_set(self, fid, key, value):
        """Set a non-keyframed effect setting (checkbox / list / color)."""
        if self._building:
            return
        c, e = self._fx_target(fid)
        if e is not None:
            e["params"][key] = value
            self.s.commit()
            self.rebuild()

    def fx_enable(self, fid, on):
        if self._building:
            return
        c, e = self._fx_target(fid)
        if e is not None:
            e["on"] = bool(on)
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
        c, e = self._fx_target(fid)
        if e is None:
            return
        c.effects.remove(e)
        for a in [a for a in c.keyframes if a.startswith(f"fx:{fid}:")]:
            c.keyframes.pop(a, None)
        self.s.commit()
        self.rebuild()

    def fx_reset(self, fid):
        c, e = self._fx_target(fid)
        if e is None:
            return
        for p in EFFECT_DEFS[e["type"]]["params"]:
            e["params"][p["key"]] = p["default"]
            c.keyframes.pop(fx_attr(e, p["key"]), None)
        self.s.commit()
        self.rebuild()

    def toggle_graph(self, attr):
        if attr in self.expanded:
            self.expanded.discard(attr)
        else:
            self.expanded.add(attr)
        self.rebuild()

    def _row(self, g, r, label, attr, lo, hi, step, dec, factor=1.0, suffix=""):
        c = self.s.primary()
        top = Qt.AlignmentFlag.AlignTop
        arrow = QToolButton()
        arrow.setObjectName("Twisty")
        open_ = attr in self.expanded
        arrow.setText("▾" if open_ else "▸")
        arrow.setToolTip("Show / hide the value graph (shape the curve between keyframes)")
        arrow.setFixedSize(16, 20)
        arrow.setStyleSheet("QToolButton { border:none; color:#b8b8b8; font-size:11px; }")
        arrow.clicked.connect(lambda: self.toggle_graph(attr))
        sw = QToolButton()
        sw.setIcon(theme.icon("stopwatch", 16, "#9a9a9a", theme.ACCENT_2))
        sw.setToolTip("Toggle animation")
        sw.setCheckable(True)
        sw.setChecked(c.animated(attr))
        sw.setFixedSize(22, 22)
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
        v0 = c.value(attr, self.s.playhead)
        if isinstance(v0, list):     # Mask Path: the spin box only shows the point count
            arrow.setEnabled(False)
            arrow.setText("")
            sp.setEnabled(False)
            sp.setSuffix(" points")
            sp.setDecimals(0)
            sp.setToolTip("Keyframes of the Pen mask's points: with the Pen Tool, drag points at another time")
            v0 = len(v0)
        sp.setValue(v0 * factor)
        prev = QToolButton()
        prev.setIcon(theme.icon("prev", 12))
        prev.setToolTip("Go to Previous Keyframe")
        add = QToolButton()
        add.setIcon(theme.icon("diamond", 12))
        add.setToolTip("Add / Remove Keyframe")
        nxt = QToolButton()
        nxt.setIcon(theme.icon("next", 12))
        nxt.setToolTip("Go to Next Keyframe")
        nav = QHBoxLayout()
        nav.setSpacing(0)
        for b in (prev, add, nxt):
            b.setFixedSize(20, 20)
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
            spacer.setFixedHeight(GRAPH_H)
            bv.addWidget(spacer)
        g.addWidget(lead, r, 0, top)
        g.addWidget(box, r, 1, top)
        g.addWidget(sp, r, 2, top)
        g.addWidget(navw, r, 3, top)
        self.row_boxes[attr] = box

        def on_val(v):
            if self._building:
                return
            cc = self.s.primary()
            cc.set_value(attr, self.s.playhead, v / factor)
            self.s.live(audio=attr == "volume")

        def on_sw(on):
            cc = self.s.primary()
            if on != cc.animated(attr):
                cc.toggle_animation(attr, self.s.playhead)
                self.s.commit()

        def on_add():
            cc = self.s.primary()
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
            cc = self.s.primary()
            keys = cc.keyframes.get(attr, [])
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
        self.rows[attr] = (sp, factor, _AttrKeys(self.lanes, attr), sw)

    def _plain(self, g, r, label, attr, lo, hi, step, dec, factor=1.0, suffix="", audio=False):
        c = self.s.primary()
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
                if cc.kind == c.kind:
                    setattr(cc, attr, v / factor)
            self.s.live(audio=audio)
        sp.valueChanged.connect(on)
        sp.scrubFinished.connect(self.s.commit)
        g.addWidget(QLabel(label), r, 1)
        g.addWidget(sp, r, 2)
        self.rows["plain:" + attr] = (sp, factor, None, None)

    def refresh(self):
        c = self.s.primary()
        if c is None or self._building:
            return
        self._building = True
        for attr, (sp, factor, strip, sw) in self.rows.items():
            if attr.startswith("plain:"):
                val = getattr(c, attr[6:]) * factor
            else:
                val = c.value(attr, self.s.playhead)
                val = (len(val) if isinstance(val, list) else val) * factor
            if abs(sp.value() - val) > 1e-6 and not sp.hasFocus():
                sp.blockSignals(True)
                sp.setValue(val)
                sp.blockSignals(False)
            if strip is not None:
                strip.update()
        self._building = False
        self.lanes.update()
        self.ruler.update()

    def _reset_motion(self):
        for c in self.s.selected_clips():
            if c.kind == "audio":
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
        if c.kind == "video":
            busy = hasattr(self.ctl, "tracking") and self.ctl.tracking(c.id)
            trow = QHBoxLayout()
            trow.setContentsMargins(0, 0, 0, 0)
            for txt, back, tip in (("◀ Track Backward", True, "from the playhead back to the start of the clip"),
                                   ("Track Forward ▶", False, "from the playhead to the end of the clip")):
                tb = QPushButton("Tracking…" if busy else txt)
                tb.setToolTip(f"Follow the image under the mask {tip} (adds Mask position keyframes on every frame)")
                tb.setEnabled(not busy)
                tb.clicked.connect(lambda _, b=back: self.ctl.track_mask(c.id, backward=b))
                trow.addWidget(tb)
            g.addLayout(trow, r, 2, 1, 2)
            r += 1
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
            if c.kind != "audio":
                c.blend = mode
        self.s.commit()

    def _clear_lumetri(self):
        for c in self.s.selected_clips():
            c.lumetri = {}
        self.s.commit()
        self.rebuild()
