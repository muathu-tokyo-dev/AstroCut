"""Effect Controls: chuyển động, độ mờ, âm lượng có keyframe; chuyển cảnh; tốc độ."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QActionGroup, QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
                             QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..model import BLEND_MODES, INTERPOLATIONS, MASK_DEFAULT, TRANSITIONS, Clip, key_interp
from ..session import Session
from ..widgets import ScrubSpin, Section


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
            self.draw_key(p, self._x(c, k[0]), 10, key_interp(k))
        t = self.s.playhead - c.start
        if 0 <= t <= c.duration:
            x = self._x(c, t)
            p.setPen(QColor(theme.ACCENT))
            p.drawLine(QPointF(x, 0), QPointF(x, 20))
        p.end()

    @staticmethod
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

    def _key_near(self, c: Clip, px: float):
        keys = c.keyframes.get(self.attr, [])
        best = min(keys, key=lambda k: abs(self._x(c, k[0]) - px), default=None)
        return best if best is not None and abs(self._x(c, best[0]) - px) < 8 else None

    def contextMenuEvent(self, e):
        c = self.s.primary()
        if c is None:
            return
        k = self._key_near(c, e.pos().x())
        if k is None:
            return
        self.jump.emit(c.start + k[0])
        m = QMenu(self)
        grp = QActionGroup(m)
        cur = key_interp(k)
        for mode, label in INTERPOLATIONS.items():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(mode == cur)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, mode=mode, t=k[0]: self._set_interp(t, mode))
        m.addSeparator()
        m.addAction("Apply to All Keyframes", lambda: self._set_interp(None, cur))
        m.addAction("Delete Keyframe", lambda: self._delete(k[0]))
        m.exec(e.globalPos())

    def _set_interp(self, t_rel, mode):
        c = self.s.primary()
        if c is None:
            return
        keys = c.keyframes.get(self.attr, [])
        for k in (keys if t_rel is None else [c.key_at(self.attr, t_rel)]):
            if k is not None:
                c.set_interp(self.attr, k[0], mode)
        self.s.commit()
        self.update()

    def _delete(self, t_rel):
        c = self.s.primary()
        keys = c.keyframes.get(self.attr, []) if c else []
        k = c.key_at(self.attr, t_rel) if c else None
        if k is None:
            return
        if len(keys) > 1:
            keys.remove(k)
        else:   # last key: stop animating, keep its value
            c.toggle_animation(self.attr, c.start + k[0])
        self.s.commit()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        c = self.s.primary()
        if c is None:
            return
        t = (e.position().x() - 6) / max(1, self.width() - 12) * c.duration
        keys = c.keyframes.get(self.attr, [])
        best = self._key_near(c, e.position().x())
        if best is not None:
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
            if c.kind == "video":
                g = section("Time Remapping")
                self._row(g, 0, "Speed", "remap", 0, 1000, 5, 1, factor=100, suffix=" %")
                note = QLabel("Keyframe Speed to ramp or freeze (0 %). Video only — audio keeps the clip speed.")
                note.setObjectName("Dim")
                note.setWordWrap(True)
                g.addWidget(note, 1, 1, 1, 4)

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
        sp = ScrubSpin()
        sp.setToolTip("Drag left / right to change (Shift: faster, Ctrl: finer) • click to type")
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
        sp.scrubFinished.connect(self.s.commit)
        sw.toggled.connect(on_sw)
        add.clicked.connect(on_add)
        prev.clicked.connect(lambda: on_nav(-1))
        nxt.clicked.connect(lambda: on_nav(1))
        self.rows[attr] = (sp, factor, strip, sw)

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
        shape.setCurrentIndex(max(0, shape.findData(c.mask["shape"] if c.mask else None)))
        shape.setToolTip("Opacity mask: shows only part of the clip (the outline appears in the Program monitor)")
        g.addWidget(shape, row, 2, 1, 2)

        def on_shape(_=None):
            k = shape.currentData()
            for cc in self.s.selected_clips():
                if cc.kind == "audio":
                    continue
                cc.mask = None if k is None else {**MASK_DEFAULT, **(cc.mask or {}), "shape": k}
            self.s.commit()
            self.rebuild()
        shape.currentIndexChanged.connect(on_shape)
        if not c.mask:
            return
        m = {**MASK_DEFAULT, **c.mask}
        for i, (key, label, lo, hi) in enumerate(self.MASK_FIELDS, 1):
            sp = ScrubSpin()
            sp.setRange(lo, hi)
            sp.setDecimals(1)
            sp.setSuffix(" %")
            sp.setValue(m[key] * 100)
            sp.setToolTip("Drag left / right to change (Shift: faster, Ctrl: finer) • click to type")

            def on(v, key=key):
                if self._building:
                    return
                for cc in self.s.selected_clips():
                    if cc.mask:
                        cc.mask = {**cc.mask, key: round(v / 100, 4)}
                self.s.live()
            sp.valueChanged.connect(on)
            sp.scrubFinished.connect(self.s.commit)
            g.addWidget(QLabel(label), row + i, 1)
            g.addWidget(sp, row + i, 2)
        inv = QCheckBox("Inverted")
        inv.setChecked(bool(m["invert"]))

        def on_inv(v):
            for cc in self.s.selected_clips():
                if cc.mask:
                    cc.mask = {**cc.mask, "invert": bool(v)}
            self.s.commit()
        inv.toggled.connect(on_inv)
        g.addWidget(inv, row + len(self.MASK_FIELDS) + 1, 2, 1, 2)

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
