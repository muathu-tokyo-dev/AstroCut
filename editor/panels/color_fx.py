"""Effects panel, Lumetri Color, Lumetri Scopes."""
from __future__ import annotations

import os

import cv2
import numpy as np
from PyQt6.QtCore import QMimeData, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QScrollArea, QSlider, QToolButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget, QCheckBox)

from .. import theme
from ..color import LUMETRI_DEFAULTS, PRESETS, apply_lumetri, lumetri_params, match_curves
from ..effects import EFFECT_CATEGORIES, EFFECT_DEFS
from ..model import TRANSITIONS
from ..session import Session
from ..timeline import EFFECT_MIME
from ..widgets import Section, gradient_slider_style, sub_label, value_label
from .color_widgets import CHANNEL_COLORS, ColorWheel, CurveEditor

# a folder is (name, [children]); a leaf is (key, name)
EFFECT_TREE = [
    ("Color Presets", [(f"lumetri:{n}", n) for n in PRESETS if n != "Original"]),
    ("Audio Effects", [("audio:dialogue", "Dialogue – denoise & clarity"),
                           ("audio:denoise", "DeNoise"),
                           ("audio:music_duck", "Music – Auto Ducking")]),
    ("Audio Transitions", [("afade", "Constant Power")]),
    ("Video Effects", [(cat, [(f"vfx:{k}", d["name"]) for k, d in EFFECT_DEFS.items() if d["cat"] == cat])
                       for cat in EFFECT_CATEGORIES]),
    ("Video Transitions", [(f"trans:{k}", v) for k, v in TRANSITIONS.items()]),
]


class _EffectTree(QTreeWidget):
    def mimeData(self, items):
        md = QMimeData()
        key = items[0].data(0, Qt.ItemDataRole.UserRole) if items else ""
        md.setData(EFFECT_MIME, (key or "").encode("utf-8"))
        return md

    def mimeTypes(self):
        return [EFFECT_MIME]


class EffectsPanel(QWidget):
    applyRequested = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search effects…")
        self.search.textChanged.connect(self.build)
        v.addWidget(self.search)
        self.tree = _EffectTree()
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.tree.itemDoubleClicked.connect(self._dbl)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.tree, 1)
        hint = QLabel("Drag an effect onto a clip in the timeline (drop near a clip edge for transitions), "
                      "or select a clip and double-click the effect.")
        hint.setWordWrap(True)
        hint.setObjectName("Dim")
        v.addWidget(hint)
        self.build()

    def build(self):
        from .. import fx_presets
        q = self.search.text().strip().lower()
        self.tree.clear()
        presets = [(f"preset:{p['name']}", p["name"]) for p in fx_presets.load()]
        def folder(name, items):
            node = QTreeWidgetItem([name])
            node.setIcon(0, theme.icon("folder", 16, "#e0b050"))
            node.setFlags(node.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            for a, b in items:
                if isinstance(b, list):          # sub-folder
                    sub = folder(a, b)
                    if sub is not None:
                        node.addChild(sub)
                    continue
                if q and q not in b.lower():
                    continue
                it = QTreeWidgetItem([b])
                it.setData(0, Qt.ItemDataRole.UserRole, a)
                it.setIcon(0, theme.icon("new", 14, "#9ab"))
                node.addChild(it)
            return node if node.childCount() else None

        for cat, items in ([("Presets", presets)] if presets else []) + EFFECT_TREE:
            top = folder(cat, items)
            if top is not None:
                self.tree.addTopLevelItem(top)
                top.setExpanded(bool(q) or cat == "Video Transitions")
                if q:                            # searching: open every sub-folder with a match
                    stack = [top]
                    while stack:
                        n = stack.pop()
                        n.setExpanded(True)
                        stack += [n.child(i) for i in range(n.childCount()) if n.child(i).childCount()]

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        key = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        if not key or not key.startswith("preset:"):
            return
        from PyQt6.QtWidgets import QMenu
        from .. import fx_presets
        m = QMenu(self)
        m.addAction("Apply to Selected Clip", lambda: self.applyRequested.emit(key))
        m.addAction("Delete Preset", lambda: (fx_presets.remove(key[7:]), self.build()))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _dbl(self, it, col):
        key = it.data(0, Qt.ItemDataRole.UserRole)
        if key:
            self.applyRequested.emit(key)


# ====================================================================== LUMETRI
SLIDERS = [
    ("White Balance", [("temperature", "Temperature", -100, 100), ("tint", "Tint", -100, 100)]),
    ("Light", [("exposure", "Exposure", -4, 4), ("contrast", "Contrast", -100, 100),
                  ("highlights", "Highlights", -100, 100), ("shadows", "Shadows", -100, 100),
                  ("whites", "Whites", -100, 100), ("blacks", "Blacks", -100, 100)]),
    ("Color", [("saturation", "Saturation", 0, 200), ("vibrance", "Vibrance", -100, 100)]),
    ("Vignette", [("vignette", "Amount", -100, 100)]),
]
SLIDER_RAMPS = {"temperature": ("#2f7de0", "#e9a23b"), "tint": ("#3fbf4a", "#d24fd8"),
                "saturation": ("#7a7a7a", "#d8554a")}


class LumetriPanel(QScrollArea):
    def __init__(self, session: Session, frame_provider):
        super().__init__()
        self.s = session
        self.frame_provider = frame_provider   # hàm trả về khung hình BGR hiện tại của clip đang chọn
        self.setWidgetResizable(True)
        self.sliders: dict[str, tuple] = {}
        self._lock = False
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 10)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(12, 8, 12, 8)
        self.target = QLabel("")
        self.target.setWordWrap(True)
        top.addWidget(self.target, 1)
        b_auto = QPushButton("Auto")
        b_auto.setToolTip("Auto-adjust exposure and contrast from the current frame")
        b_auto.clicked.connect(self.auto)
        b_reset = QPushButton("Reset")
        b_reset.setToolTip("Reset all color settings of the selected clips")
        b_reset.clicked.connect(self.reset)
        top.addWidget(b_auto)
        top.addWidget(b_reset)
        v.addLayout(top)

        def grid():
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(2)
            g.setColumnMinimumWidth(0, 84)
            g.setColumnStretch(1, 1)
            return g

        sec = Section("Basic Correction", key="lumetri.basic")
        v.addWidget(sec)
        for name, items in SLIDERS[:3]:
            sec.body.addWidget(sub_label(name))
            g = grid()
            sec.body.addLayout(g)
            for i, (key, label, lo, hi) in enumerate(items):
                self._slider(g, i, key, label, lo, hi)

        sec = Section("Creative", key="lumetri.creative")
        v.addWidget(sec)
        lr = QHBoxLayout()
        lr.setSpacing(6)
        lab = QLabel("Look")
        lab.setFixedWidth(84)
        self.lut_name = QLabel("None")
        self.lut_name.setObjectName("Dim")
        b_lut = QPushButton("Browse…")
        b_lut.setToolTip("Load a .cube LUT")
        b_lut.clicked.connect(self.pick_lut)
        b_nolut = QToolButton()
        b_nolut.setText("✕")
        b_nolut.setToolTip("Remove LUT")
        b_nolut.clicked.connect(lambda: self._set("lut", ""))
        lr.addWidget(lab)
        lr.addWidget(self.lut_name, 1)
        lr.addWidget(b_lut)
        lr.addWidget(b_nolut)
        sec.body.addLayout(lr)
        g = grid()
        sec.body.addLayout(g)
        self._slider(g, 0, "lut_intensity", "Intensity", 0, 100)
        hint = QLabel("Looks — click to apply (previews use the current frame)")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        sec.body.addSpacing(6)
        sec.body.addWidget(hint)
        self.preset_grid = QGridLayout()
        self.preset_grid.setSpacing(6)
        sec.body.addLayout(self.preset_grid)
        self.preset_buttons = []
        for i, name in enumerate(PRESETS):
            b = QToolButton()
            b.setObjectName("LookThumb")
            b.setText(name)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(100, 56))
            b.setFixedSize(110, 82)
            b.clicked.connect(lambda _, n=name: self.apply_preset(n))
            self.preset_grid.addWidget(b, i // 3, i % 3)
            self.preset_buttons.append((name, b))

        # ---- Curves
        sec = Section("Curves", key="lumetri.curves")
        v.addWidget(sec)
        sec.body.addWidget(sub_label("RGB Curves"))
        chans = QHBoxLayout()
        chans.setContentsMargins(10, 2, 10, 2)
        chans.addStretch()
        self.curve_buttons = {}
        for ch, col in CHANNEL_COLORS.items():
            b = QToolButton()
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedSize(20, 20)
            b.setToolTip(ch.capitalize())
            b.setStyleSheet(f"QToolButton {{ background: {col}; border: 2px solid #232323; border-radius: 10px; }}"
                            f"QToolButton:checked {{ border: 2px solid white; }}")
            b.clicked.connect(lambda _=False, ch=ch: self.curves.set_channel(ch))
            chans.addWidget(b)
            self.curve_buttons[ch] = b
        chans.addStretch()
        sec.body.addLayout(chans)
        self.curve_buttons["master"].setChecked(True)
        self.curves = CurveEditor()
        wrap = QHBoxLayout()
        wrap.setContentsMargins(10, 0, 10, 6)
        wrap.addWidget(self.curves)
        sec.body.addLayout(wrap)
        self.curves.edited.connect(lambda ch, pts: self._set_live("curve_" + ch, pts))
        self.curves.finished.connect(self.s.commit)

        # ---- Color Wheels
        sec = Section("Color Wheels", key="lumetri.wheels")
        v.addWidget(sec)
        row = QHBoxLayout()
        row.setContentsMargins(8, 4, 8, 8)
        self.wheels = {}
        for key, title in (("wheel_shadows", "Shadows"), ("wheel_midtones", "Midtones"),
                           ("wheel_highlights", "Highlights")):
            col = QVBoxLayout()
            col.setSpacing(4)
            lab = QLabel(title)
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wheel = ColorWheel(92)
            lum = QSlider(Qt.Orientation.Horizontal)
            lum.setRange(-100, 100)
            lum.setToolTip(f"{title} brightness • double-click the wheel to reset both")
            lum.setStyleSheet(gradient_slider_style("#111111", "#eeeeee"))
            col.addWidget(lab)
            col.addWidget(wheel, 0, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(lum)
            row.addLayout(col)
            wheel.edited.connect(lambda dx, dy, k=key: self._wheel_changed(k))
            wheel.resetRequested.connect(lambda lum=lum: lum.setValue(0))
            wheel.finished.connect(self.s.commit)
            lum.valueChanged.connect(lambda _=0, k=key: self._wheel_changed(k))
            lum.sliderReleased.connect(self.s.commit)
            self.wheels[key] = (wheel, lum)
        sec.body.addLayout(row)

        # ---- HSL Secondary
        sec = Section("HSL Secondary", key="lumetri.hsl")
        v.addWidget(sec)
        sec.body.addWidget(sub_label("Key"))
        g = grid()
        sec.body.addLayout(g)
        self._slider(g, 0, "hsl_hue", "Hue", 0, 360)
        self._slider(g, 1, "hsl_width", "Hue Range", 0, 180)
        self._slider(g, 2, "hsl_sat_min", "Min Saturation", 0, 100)
        self._slider(g, 3, "hsl_lum_min", "Luma Min", 0, 100)
        self._slider(g, 4, "hsl_lum_max", "Luma Max", 0, 100)
        self._slider(g, 5, "hsl_soft", "Softness", 0, 100)
        self.hsl_mask = QCheckBox("Show Mask")
        self.hsl_mask.setToolTip("Show the selected range as white on black while you set the key")
        self.hsl_mask.toggled.connect(lambda on: None if self._lock else self._set("hsl_show_mask", 1.0 if on else 0.0))
        g.addWidget(self.hsl_mask, 6, 1)
        sec.body.addWidget(sub_label("Correction"))
        g = grid()
        sec.body.addLayout(g)
        self._slider(g, 0, "hsl_hue_shift", "Hue Shift", -180, 180)
        self._slider(g, 1, "hsl_saturation", "Saturation", 0, 200)
        self._slider(g, 2, "hsl_exposure", "Exposure", -3, 3)
        hint = QLabel("Hue Range 0 turns the key off.")
        hint.setObjectName("Dim")
        hint.setContentsMargins(10, 2, 10, 6)
        sec.body.addWidget(hint)

        # ---- Color Match
        sec = Section("Color Match", key="lumetri.match")
        v.addWidget(sec)
        row = QHBoxLayout()
        row.setContentsMargins(10, 4, 10, 8)
        self.btn_compare = QPushButton("Comparison View")
        self.btn_compare.setToolTip("Show a reference frame next to the current one in the Program monitor")
        self.btn_match = QPushButton("Apply Match")
        self.btn_match.setObjectName("Primary")
        self.btn_match.setToolTip("Match this clip's colour to the reference frame (adjusts the R/G/B curves)")
        self.btn_match.clicked.connect(self.color_match)
        row.addWidget(self.btn_compare)
        row.addWidget(self.btn_match)
        sec.body.addLayout(row)
        self.match_info = QLabel("Turn on Comparison View, pick a reference shot, then Apply Match.")
        self.match_info.setObjectName("Dim")
        self.match_info.setWordWrap(True)
        self.match_info.setContentsMargins(10, 0, 10, 8)
        sec.body.addWidget(self.match_info)
        self.ref_provider = lambda: None     # set by MainWindow: reference frame (BGR) or None

        sec = Section("Vignette", key="lumetri.vignette")
        v.addWidget(sec)
        g = grid()
        sec.body.addLayout(g)
        self._slider(g, 0, "vignette", "Amount", -100, 100)
        v.addStretch(1)
        self.setWidget(body)
        session.selectionChanged.connect(self.load)
        session.projectReset.connect(self.load)
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.setInterval(250)
        self._thumb_timer.timeout.connect(self.update_thumbs)
        session.playheadChanged.connect(lambda _: self._thumb_timer.start() if self.isVisible() else None)
        self.load()

    def _slider(self, g, row, key, name, lo, hi):
        scale = 100 if key.endswith("exposure") else 1
        lab = QLabel(name)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(int(lo * scale), int(hi * scale))
        ramp = SLIDER_RAMPS.get(key)
        if ramp:
            sl.setStyleSheet(gradient_slider_style(*ramp))
        val = value_label("0", 44)

        def on(x):
            val.setText(f"{x / scale:.1f}" if scale != 1 else str(x))
            if not self._lock:
                self._set(key, x / scale)
        sl.valueChanged.connect(on)
        sl.setToolTip("Double-click the label to reset")
        lab.mouseDoubleClickEvent = lambda e, k=key, s=sl: s.setValue(int(LUMETRI_DEFAULTS[k] * scale))
        g.addWidget(lab, row, 0)
        g.addWidget(sl, row, 1)
        g.addWidget(val, row, 2)
        g.setColumnStretch(1, 1)
        self.sliders[key] = (sl, val, scale)

    def targets(self):
        return [c for c in self.s.selected_clips() if c.kind in ("video", "image", "adjust")]

    def load(self):
        ts = self.targets()
        c = ts[-1] if ts else None
        self.setEnabled(c is not None)
        self.target.setText(f"<span style='color:#8a8a8a'>Clip:</span> <b>{c.name}</b>" if c else
                            "<span style='color:#8a8a8a'>Select a video, image or adjustment layer clip to grade.</span>")
        p = lumetri_params(c.lumetri if c else {})
        self._lock = True
        for key, (sl, val, scale) in self.sliders.items():
            sl.setValue(int(round(p[key] * scale)))
            val.setText(f"{p[key]:.1f}" if scale != 1 else str(int(round(p[key]))))
        self.lut_name.setText(os.path.basename(p["lut"]) if p["lut"] else "None")
        self.hsl_mask.setChecked(p["hsl_show_mask"] >= 0.5)
        d = c.lumetri if c else {}
        self.curves.set_curves({ch: d.get("curve_" + ch) for ch in CHANNEL_COLORS})
        for key, (wheel, lum) in self.wheels.items():
            dx, dy, lv = (list(d.get(key) or []) + [0.0, 0.0, 0.0])[:3]
            wheel.set_offset(dx, dy)
            lum.setValue(int(round(lv * 100)))
        self._lock = False
        self._thumb_timer.start()

    def _set(self, key, value):
        for c in self.targets():
            d = dict(c.lumetri)
            if value == LUMETRI_DEFAULTS.get(key) and key != "lut_intensity":
                d.pop(key, None)
            else:
                d[key] = value
            c.lumetri = d
        if key == "lut":
            self.lut_name.setText(os.path.basename(value) if value else "None")
        self.s.live()

    def color_match(self):
        ref = self.ref_provider()
        cur = self.frame_provider()
        if ref is None or cur is None:
            self.match_info.setText("Turn on Comparison View in the Program monitor first, "
                                    "with the shot you want to match as the reference.")
            return
        cur = np.ascontiguousarray(cur[:, :, :3])
        ref = np.ascontiguousarray(ref[:, :, :3])
        for c in self.targets():
            d = dict(c.lumetri)
            for k, pts in match_curves(cur, ref, d).items():
                if pts is None:
                    d.pop(k, None)
                else:
                    d[k] = pts
            c.lumetri = d
        self.s.commit()
        self.load()
        self.match_info.setText("Matched — fine-tune with the R/G/B curves, or Undo (Ctrl+Z).")

    def _set_live(self, key, value):
        """Like _set, but None removes the key (neutral curve / wheel)."""
        if self._lock:
            return
        for c in self.targets():
            d = dict(c.lumetri)
            if value is None:
                d.pop(key, None)
            else:
                d[key] = value
            c.lumetri = d
        self.s.live()

    def _wheel_changed(self, key):
        wheel, lum = self.wheels[key]
        val = [round(wheel.dx, 4), round(wheel.dy, 4), lum.value() / 100.0]
        self._set_live(key, None if all(abs(x) < 1e-4 for x in val) else val)

    def pick_lut(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose LUT", "", "LUT (*.cube)")
        if p:
            self._set("lut", p)

    def apply_preset(self, name):
        for c in self.targets():
            lut = c.lumetri.get("lut")
            c.lumetri = dict(PRESETS[name])
            if lut:
                c.lumetri["lut"] = lut
        self.s.commit()
        self.load()

    def reset(self):
        for c in self.targets():
            c.lumetri = {}
        self.s.commit()
        self.load()

    def auto(self):
        f = self.frame_provider()
        if f is None:
            return
        y = cv2.cvtColor(np.ascontiguousarray(f[:, :, :3]), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
        mean = float(y.mean())
        lo, hi = np.percentile(y, 2), np.percentile(y, 98)
        exposure = float(np.clip(np.log2(0.45 / max(mean, 1e-3)), -2, 2))
        spread = max(0.05, hi - lo)
        contrast = float(np.clip((0.85 / spread - 1) * 60, -40, 40))
        for c in self.targets():
            d = dict(c.lumetri)
            d["exposure"] = round(exposure, 2)
            d["contrast"] = round(contrast, 1)
            c.lumetri = d
        self.s.commit()
        self.load()

    def update_thumbs(self):
        if not self.isVisible():
            return
        f = self.frame_provider()
        if f is None:
            for _, b in self.preset_buttons:
                b.setIcon(QIcon())
            return
        f = np.ascontiguousarray(f[:, :, :3])
        h = 54
        w = max(1, int(f.shape[1] * h / f.shape[0]))
        small = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
        for name, b in self.preset_buttons:
            out = np.ascontiguousarray(apply_lumetri(small, PRESETS[name]))
            q = QImage(out.data, out.shape[1], out.shape[0], out.strides[0], QImage.Format.Format_BGR888).copy()
            b.setIcon(QIcon(QPixmap.fromImage(q)))

    def showEvent(self, e):
        super().showEvent(e)
        self._thumb_timer.start()


# ====================================================================== SCOPES
class ScopesPanel(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(["Waveform (Luma)", "RGB Parade", "Histogram", "Vectorscope YUV"])
        self.mode.currentIndexChanged.connect(lambda _: self._redraw())
        top.addWidget(self.mode)
        top.addStretch(1)
        v.addLayout(top)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setMinimumSize(200, 140)
        self.view.setStyleSheet("background:#0c0c0c;")
        v.addWidget(self.view, 1)
        self.frame = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._redraw)

    def set_frame(self, arr: np.ndarray):
        if not self.isVisible():
            return
        self.frame = arr
        if not self.timer.isActive():
            self.timer.start()

    def _redraw(self):
        if self.frame is None:
            return
        f = np.ascontiguousarray(self.frame[:, :, :3])
        w = 360
        h = max(1, int(f.shape[0] * w / f.shape[1]))
        f = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
        mode = self.mode.currentIndex()
        if mode == 0:
            img = self._wave(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (220, 220, 220))
        elif mode == 1:
            parts = [self._wave(f[:, :, ch], col) for ch, col in ((2, (255, 80, 80)), (1, (80, 255, 80)),
                                                                 (0, (90, 140, 255)))]
            img = np.hstack(parts)
        elif mode == 2:
            img = self._hist(f)
        else:
            img = self._vector(f)
        img = np.ascontiguousarray(img)
        q = QImage(img.data, img.shape[1], img.shape[0], img.strides[0], QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(q).scaled(self.view.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
        self.view.setPixmap(pm)

    @staticmethod
    def _wave(ch: np.ndarray, col) -> np.ndarray:
        h, w = ch.shape
        cols = np.repeat(np.arange(w)[None, :], h, axis=0)
        idx = cols.ravel() * 256 + ch.ravel().astype(np.int64)
        counts = np.bincount(idx, minlength=w * 256).reshape(w, 256).T[::-1]
        inten = np.clip(np.log1p(counts) / np.log1p(max(1, h / 6)), 0, 1)
        out = np.zeros((256, w, 3), np.uint8)
        for i in range(3):
            out[:, :, i] = (inten * col[i]).astype(np.uint8)
        for y in (0, 64, 128, 192, 255):
            out[255 - y if y else 255, :, :] = np.maximum(out[255 - y if y else 255, :, :], 50)
        return out

    @staticmethod
    def _hist(f: np.ndarray) -> np.ndarray:
        H, W = 200, 256
        out = np.zeros((H, W, 3), np.uint8)
        for ch, rgb_i in ((2, 0), (1, 1), (0, 2)):
            hist = np.bincount(f[:, :, ch].ravel(), minlength=256).astype(np.float32)
            hist = hist / max(1.0, hist.max())
            for x in range(256):
                y = int(hist[x] * (H - 1))
                out[H - 1 - y:, x, rgb_i] = 200
        return out

    @staticmethod
    def _vector(f: np.ndarray) -> np.ndarray:
        ycc = cv2.cvtColor(f, cv2.COLOR_BGR2YCrCb)
        cr = ycc[:, :, 1].ravel().astype(np.int64)
        cb = ycc[:, :, 2].ravel().astype(np.int64)
        counts = np.bincount((255 - cr) * 256 + cb, minlength=256 * 256).reshape(256, 256)
        inten = np.clip(np.log1p(counts) / 4.0, 0, 1)
        out = np.zeros((256, 256, 3), np.uint8)
        out[:, :, 1] = (inten * 230).astype(np.uint8)
        out[:, :, 0] = (inten * 120).astype(np.uint8)
        cv2.circle(out, (128, 128), 120, (70, 70, 70), 1)
        cv2.line(out, (128, 0), (128, 255), (45, 45, 45), 1)
        cv2.line(out, (0, 128), (255, 128), (45, 45, 45), 1)
        return out
