"""Effect Controls: chuyển động, độ mờ, âm lượng có keyframe; chuyển cảnh; tốc độ."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..model import TRANSITIONS, Clip
from ..session import Session
from ..widgets import Section


class KeyStrip(QWidget):
    """Dải keyframe nhỏ của một thuộc tính (bấm để nhảy đến keyframe)."""
    jump = pyqtSignal(float)

    def __init__(self, session: Session, attr: str):
        super().__init__()
        self.s = session
        self.attr = attr
        self.setFixedHeight(20)
        self.setMinimumWidth(120)

    def _x(self, c: Clip, t_rel):
        return 6 + (self.width() - 12) * (t_rel / max(1e-6, c.duration))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(24, 24, 24))
        c = self.s.primary()
        if c is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        keys = c.keyframes.get(self.attr, [])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(210, 210, 210))
        for k in keys:
            x = self._x(c, k[0])
            p.drawPolygon(QPolygonF([QPointF(x, 4), QPointF(x + 5, 10), QPointF(x, 16), QPointF(x - 5, 10)]))
        t = self.s.playhead - c.start
        if 0 <= t <= c.duration:
            x = self._x(c, t)
            p.setPen(QColor(theme.ACCENT))
            p.drawLine(QPointF(x, 0), QPointF(x, 20))
        p.end()

    def mousePressEvent(self, e):
        c = self.s.primary()
        if c is None:
            return
        t = (e.position().x() - 6) / max(1, self.width() - 12) * c.duration
        keys = c.keyframes.get(self.attr, [])
        best = min(keys, key=lambda k: abs(k[0] - t), default=None)
        if best is not None and abs(self._x(c, best[0]) - e.position().x()) < 8:
            t = best[0]
        self.jump.emit(c.start + max(0.0, min(c.duration, t)))


class EffectControls(QScrollArea):
    def __init__(self, session: Session, controller):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.setWidgetResizable(True)
        self.rows: dict[str, tuple] = {}
        self._building = False
        session.selectionChanged.connect(self.rebuild)
        session.projectReset.connect(self.rebuild)
        session.structureChanged.connect(self.rebuild)
        session.changed.connect(self.refresh)
        session.playheadChanged.connect(lambda _: self.refresh())
        self.rebuild()

    # ------------------------------------------------ dựng
    def rebuild(self):
        self._building = True
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 8)
        v.setSpacing(0)
        self.rows = {}
        c = self.s.primary()
        if c is None:
            lab = QLabel("(no clip selected)\n\nSelect a clip in the timeline to edit\nmotion, opacity, volume and keyframes.")
            lab.setObjectName("Dim")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addStretch(1)
            v.addWidget(lab)
            v.addStretch(2)
            self.setWidget(body)
            self._building = False
            return
        head = QLabel(f"<span style='color:#8b8b8b'>Source •</span> {c.name}"
                      f"&nbsp;&nbsp;<span style='color:#8b8b8b'>›</span>&nbsp;&nbsp;"
                      f"<span style='color:{theme.ACCENT_2}'>Sequence • {c.name}</span>")
        head.setContentsMargins(10, 7, 10, 7)
        v.addWidget(head)
        self.grid = None
        pr = self.s.project

        def band(title):
            lab = QLabel(title)
            lab.setObjectName("SubHeader")
            v.addWidget(lab)

        def section(title, reset=None):
            right = []
            if reset is not None:
                rb = QToolButton()
                rb.setIcon(theme.icon("reset", 14, "#a8a8a8"))
                rb.setToolTip(f"Reset {title}")
                rb.clicked.connect(reset)
                right.append(rb)
            g = QGridLayout()
            g.setHorizontalSpacing(4)
            g.setVerticalSpacing(1)
            sec = Section(title, key="ec." + title, fx=True, right=right, layout=g)
            g.setContentsMargins(8, 2, 6, 6)
            v.addWidget(sec)
            return g

        if c.kind != "audio":
            band("Video")
            g = section("Motion", reset=self._reset_motion)
            self._row(g, 0, "Position X", "pos_x", -2 * pr.width, 3 * pr.width, 1, 1, factor=pr.width, suffix=" px")
            self._row(g, 1, "Position Y", "pos_y", -2 * pr.height, 3 * pr.height, 1, 1, factor=pr.height, suffix=" px")
            self._row(g, 2, "Scale", "scale", 0, 2000, 1, 1, factor=100, suffix=" %")
            self._row(g, 3, "Rotation", "rotation", -3600, 3600, 1, 1, suffix=" °")
            g = section("Opacity")
            self._row(g, 0, "Opacity", "opacity", 0, 100, 1, 1, factor=100, suffix=" %")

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

        if c.kind in ("video", "audio"):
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
        self.setWidget(body)
        self._building = False

    def _row(self, g, r, label, attr, lo, hi, step, dec, factor=1.0, suffix=""):
        c = self.s.primary()
        sw = QToolButton()
        sw.setIcon(theme.icon("stopwatch", 16, "#9a9a9a", theme.ACCENT_2))
        sw.setToolTip("Toggle animation")
        sw.setCheckable(True)
        sw.setChecked(c.animated(attr))
        sp = QDoubleSpinBox()
        sp.setObjectName("Value")
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(dec)
        sp.setSuffix(suffix)
        sp.setKeyboardTracking(False)
        sp.setMinimumWidth(92)
        sp.setValue(c.value(attr, self.s.playhead) * factor)
        prev = QToolButton()
        prev.setIcon(theme.icon("prev", 12))
        prev.setToolTip("Go to Previous Keyframe")
        add = QToolButton()
        add.setIcon(theme.icon("diamond", 12))
        add.setToolTip("Add / Remove Keyframe")
        nxt = QToolButton()
        nxt.setIcon(theme.icon("next", 12))
        nxt.setToolTip("Go to Next Keyframe")
        strip = KeyStrip(self.s, attr)
        strip.jump.connect(self.s.set_playhead)
        nav = QHBoxLayout()
        nav.setSpacing(0)
        for b in (prev, add, nxt):
            b.setFixedSize(20, 20)
            nav.addWidget(b)
        navw = QWidget()
        navw.setLayout(nav)
        nav.setContentsMargins(0, 0, 0, 0)
        g.addWidget(sw, r, 0)
        lab = QLabel(label)
        g.addWidget(lab, r, 1)
        g.addWidget(sp, r, 2)
        g.addWidget(navw, r, 3)
        g.addWidget(strip, r, 4)
        g.setColumnStretch(4, 1)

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
        sw.toggled.connect(on_sw)
        add.clicked.connect(on_add)
        prev.clicked.connect(lambda: on_nav(-1))
        nxt.clicked.connect(lambda: on_nav(1))
        self.rows[attr] = (sp, factor, strip, sw)

    def _plain(self, g, r, label, attr, lo, hi, step, dec, factor=1.0, suffix="", audio=False):
        c = self.s.primary()
        sp = QDoubleSpinBox()
        sp.setObjectName("Value")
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
                val = c.value(attr, self.s.playhead) * factor
            if abs(sp.value() - val) > 1e-6 and not sp.hasFocus():
                sp.blockSignals(True)
                sp.setValue(val)
                sp.blockSignals(False)
            if strip is not None:
                strip.update()
        self._building = False

    def _reset_motion(self):
        for c in self.s.selected_clips():
            if c.kind == "audio":
                continue
            for a in ("pos_x", "pos_y", "scale", "rotation"):
                c.keyframes.pop(a, None)
            c.pos_x, c.pos_y, c.scale, c.rotation = 0.5, 0.5, 1.0, 0.0
        self.s.commit()
        self.rebuild()

    def _clear_lumetri(self):
        for c in self.s.selected_clips():
            c.lumetri = {}
        self.s.commit()
        self.rebuild()
