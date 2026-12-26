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
from ..session import Session
from ..timeline import EFFECT_MIME
from ..widgets import Section, gradient_slider_style, sub_label, value_label
from .color_widgets import CHANNEL_COLORS, ColorWheel, CurveEditor

class _EffectTree(QTreeWidget):
    def mimeData(self, items):
        md = QMimeData()
        key = items[0].data(0, Qt.ItemDataRole.UserRole) if items else ""
        md.setData(EFFECT_MIME, (key or "").encode("utf-8"))
        return md

    def mimeTypes(self):
        return [EFFECT_MIME]


PATH_ROLE = Qt.ItemDataRole.UserRole + 1        # folder: its path ("Video Effects/Distort"); leaf: its folder's
KIND_COLORS = {"video_effect": "#9ab", "audio_effect": "#7c9", "video_transition": "#c9b0e0",
               "audio_transition": "#7cb8a0", "color_preset": "#e08a6a", "preset": "#e0b050"}
FAV_COLOR = "#f2c94c"


class EffectsPanel(QWidget):
    """Effects panel: Favorites, Recently Used, Presets, then the built-in folders of fx_registry. Search
    matches names, keywords, folders and types; the tooltip gives the type and a description."""
    applyRequested = pyqtSignal(str)
    message = pyqtSignal(str, int)

    def __init__(self):
        super().__init__()
        self._expanded = None           # folder path -> open, kept across rebuilds (None: defaults)
        self._last_q = ""
        self._text_hook = None          # tests: callable(title, label, text) -> str | None
        self._file_hook = None          # tests: callable("open" | "save", title) -> path | None
        self._confirm_hook = None       # tests: callable(title, text) -> bool
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search effects, presets and transitions…")
        self.search.setClearButtonEnabled(True)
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
        self.build()

    # ------------------------------------------------------------------ tree
    def _save_view(self):
        if self._last_q or self.tree.topLevelItemCount() == 0:
            return                      # a search opens everything: keep the state from before it
        state = {}
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            n = stack.pop()
            if n.childCount():
                state[n.data(0, PATH_ROLE)] = n.isExpanded()
                stack += [n.child(i) for i in range(n.childCount())]
        self._expanded = state

    def folder_item(self, path: str):
        """The tree item of folder `path` ("Video Effects/Distort"), or None."""
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            n = stack.pop()
            if n.childCount():
                if n.data(0, PATH_ROLE) == path:
                    return n
                stack += [n.child(i) for i in range(n.childCount())]
        return None

    def build(self):
        from .. import fx_registry as reg
        q = self.search.text().strip()
        self._save_view()
        sb = self.tree.verticalScrollBar().value()
        cur = self.tree.currentItem()
        cur_key = (cur.data(0, Qt.ItemDataRole.UserRole), cur.data(0, PATH_ROLE)) if cur is not None else None
        self.tree.clear()
        favs = set(reg.favorites())
        restore = None

        def folder(name, items, parent_path):
            nonlocal restore
            path = f"{parent_path}/{name}" if parent_path else name
            node = QTreeWidgetItem([name])
            node.setIcon(0, theme.icon("folder", 16, "#e0b050"))
            node.setFlags(node.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            node.setData(0, PATH_ROLE, path)
            for x in items:
                if isinstance(x, tuple):                 # sub-folder
                    sub = folder(x[0], x[1], path)
                    if sub is not None:
                        node.addChild(sub)
                    continue
                if not x.matches(q):
                    continue
                it = QTreeWidgetItem([x.name.split("/")[-1] if x.kind=="preset" else x.name])
                it.setData(0, Qt.ItemDataRole.UserRole, x.id)
                it.setData(0, PATH_ROLE, path)
                it.setToolTip(0, x.tooltip() + ("\n★ Favorite" if x.id in favs else ""))
                it.setIcon(0, theme.icon("preset" if x.kind in ("preset", "color_preset") else "fx", 14,
                                         FAV_COLOR if x.id in favs else KIND_COLORS.get(x.kind, "#9ab")))
                node.addChild(it)
                if cur_key == (x.id, path):
                    restore = it
            return node if node.childCount() else None

        def entries(ids):
            return [e for e in (reg.get(k) for k in ids) if e is not None]

        def group(items, depth=0):
            leaves, folders = [], {}
            for item in items:
                parts = item.name.split("/")
                if depth < min(12,len(parts)-1):
                    folders.setdefault(parts[depth],[]).append(item)
                else:
                    leaves.append(item)
            return [(k,group(v,depth+1)) for k,v in folders.items()] + leaves

        sections = [("Favorites", entries(reg.favorites())), ("Recently Used", entries(reg.recently_used())),
                    ("Presets", group(reg.preset_entries()))] + reg.tree()
        for name, items in sections:
            top = folder(name, items, "")
            if top is None:
                continue
            self.tree.addTopLevelItem(top)
            stack = [top]
            while stack:
                n = stack.pop()
                p = n.data(0, PATH_ROLE)
                if q:
                    n.setExpanded(True)                  # searching: open every folder with a match
                elif self._expanded is not None and p in self._expanded:
                    n.setExpanded(self._expanded[p])
                else:
                    n.setExpanded(p in ("Favorites", "Recently Used", "Presets", "Video Transitions"))
                stack += [n.child(i) for i in range(n.childCount()) if n.child(i).childCount()]
        self.compatibility()
        self._last_q = q
        if restore is not None:
            self.tree.setCurrentItem(restore)
        if not q:
            self.tree.verticalScrollBar().setValue(sb)

    # ------------------------------------------------------------------ actions
    def compatibility(self):
        from .. import fx_registry as reg
        from PyQt6.QtGui import QBrush
        session = getattr(self,"session",None)
        if not session:
            return
        clips = session.selected_clips()
        stack = [self.tree.invisibleRootItem()]
        while stack:
            item = stack.pop()
            stack.extend(item.child(i) for i in range(item.childCount()))
            key = item.data(0,Qt.ItemDataRole.UserRole)
            if key:
                entry = reg.get(key)
                dim = clips and entry and not any(reg.accepts(entry,c,session.project) for c in clips)
                brush = QBrush(QColor("#777777")) if dim else QBrush()
                if item.foreground(0) != brush:
                    item.setForeground(0,brush)

    def _ask_text(self, title, label, text):
        if self._text_hook is not None:
            return self._text_hook(title, label, text)
        from PyQt6.QtWidgets import QInputDialog
        val, ok = QInputDialog.getText(self, title, label, text=text)
        return val if ok else None

    def _ask_file(self, mode, title, name=""):
        if self._file_hook is not None:
            return self._file_hook(mode, title)
        from .. import fx_presets
        if mode == "save":
            path, _ = QFileDialog.getSaveFileName(self, title, name + ".acpreset", fx_presets.FILE_FILTER)
        else:
            path, _ = QFileDialog.getOpenFileName(self, title, "", fx_presets.FILE_FILTER)
        return path or None

    def _confirm(self, title, text):
        if self._confirm_hook is not None:
            return bool(self._confirm_hook(title, text))
        from PyQt6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        ok = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is ok

    def toggle_favorite(self, key):
        from .. import fx_registry as reg
        on = not reg.is_favorite(key)
        reg.set_favorite(key, on)
        e = reg.get(key)
        self.message.emit(f"{e.name if e else key} {'added to' if on else 'removed from'} Favorites.", 3000)
        self.build()

    def clear_recent(self):
        from .. import fx_registry as reg
        reg.clear_recent()
        self.build()

    def rename_preset(self, name, new=None):
        from .. import fx_presets
        if new is None:
            new = self._ask_text("Rename Preset", "Preset name:", name)
            if new is None:
                return False
        if not fx_presets.rename(name, new):
            self.message.emit(f"Can't rename the preset: \"{new.strip()}\" is empty or already used.", 5000)
            return False
        self.build()
        return True

    def delete_preset(self, name):
        from .. import fx_presets
        if not self._confirm("Delete Preset", f"Delete the effect preset \"{name}\"?\nClips that use it keep "
                                              "their effects."):
            return False
        ok = fx_presets.remove(name)
        self.build()
        return ok

    def export_presets(self, names, path=None):
        from .. import fx_presets
        if path is None:
            path = self._ask_file("save", "Export Presets", names[0] if len(names) == 1 else "Effect Presets")
            if not path:
                return 0
        try:
            n = fx_presets.export_file(names, path)
        except OSError as ex:
            self.message.emit(f"Export failed: {ex}", 6000)
            return 0
        self.message.emit(f"Exported {n} preset{'s' if n != 1 else ''} to {os.path.basename(path)}.", 4000)
        return n

    def import_presets(self, path=None):
        from .. import fx_presets
        if path is None:
            path = self._ask_file("open", "Import Presets")
            if not path:
                return []
        try:
            added = fx_presets.import_file(path)
        except ValueError as ex:
            self.message.emit(f"Import failed: {ex}", 6000)
            return []
        missing = sorted({t for n in added for t in fx_presets.missing_types(n)})
        msg = f"Imported {len(added)} preset{'s' if len(added) != 1 else ''}"
        if missing:
            msg += f" (effects this version doesn't have are skipped when applied: {', '.join(missing)})"
        self.message.emit(msg + ".", 6000)
        self.build()
        return added

    def _menu(self, pos):
        from PyQt6.QtWidgets import QMenu
        from .. import fx_presets, fx_registry as reg
        it = self.tree.itemAt(pos)
        key = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        path = it.data(0, PATH_ROLE) if it is not None else None
        m = QMenu(self)
        if key:
            m.addAction("Apply to Selected Clips", lambda: self.applyRequested.emit(key))
            m.addSeparator()
            m.addAction("Remove from Favorites" if reg.is_favorite(key) else "Add to Favorites",
                        lambda: self.toggle_favorite(key))
            if key.startswith("preset:"):
                name = key[7:]
                m.addSeparator()
                m.addAction("Rename Preset…", lambda: self.rename_preset(name))
                m.addAction("Export Preset…", lambda: self.export_presets([name]))
                m.addAction("Delete Preset", lambda: self.delete_preset(name))
        elif path == "Recently Used":
            m.addAction("Clear Recently Used", self.clear_recent)
        m.addSeparator()
        m.addAction("Import Presets…", self.import_presets)
        names = [p["name"] for p in fx_presets.load()]
        if names:
            m.addAction("Export All Presets…", lambda: self.export_presets(names))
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
    sampleRequested = pyqtSignal()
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

        from .color_widgets import SelectiveCurve
        from ..color import SELECTIVE
        self.selective = SelectiveCurve()
        self.curve_type = QComboBox()
        for key, title in SELECTIVE.items():
            self.curve_type.addItem(title, key)
        self.curve_type.currentIndexChanged.connect(self.load_selective)
        controls = QHBoxLayout()
        controls.addWidget(self.curve_type, 1)
        pick = QPushButton("Sample")
        pick.setToolTip("Pick a color in the Program Monitor")
        pick.clicked.connect(self.sampleRequested.emit)
        controls.addWidget(pick)
        reset = QPushButton("Reset")
        reset.clicked.connect(self.selective.reset)
        controls.addWidget(reset)
        sec.body.addLayout(controls)
        sec.body.addWidget(self.selective)
        self.bypass_selective = QCheckBox("Bypass Hue and Saturation Curves")
        self.bypass_selective.clicked.connect(self.toggle_selective)
        sec.body.addWidget(self.bypass_selective)
        self.selective.edited.connect(self._set_live)
        self.selective.finished.connect(self.s.commit)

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
        self.btn_match = QPushButton("Legacy Match")
        self.btn_match.setObjectName("Primary")
        self.btn_match.setToolTip("Match this clip's colour to the reference frame (adjusts the R/G/B curves)")
        self.btn_match.clicked.connect(self.color_match)
        row.addWidget(self.btn_compare)
        row.addWidget(self.btn_match)
        sec.body.addLayout(row)
        self.reference_time = lambda: None
        self.region_btn = QPushButton("Match Sample Regions…")
        self.region_btn.clicked.connect(self.match_regions)
        sec.body.addWidget(self.region_btn)
        self.match_info = QLabel("Use Comparison View, then pick a reference shot and sample regions.")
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
        self.load_selective()
        self.bypass_selective.setChecked(bool(d.get("bypass_selective")))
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

    def match_regions(self):
        from .region_match import MatchDialog
        targets, t = self.targets(), self.reference_time()
        if t is None or len(targets) != 1:
            self.match_info.setText("Enable Comparison View and select one clip at the playhead.")
            return
        c = targets[0]
        if self.s.track_locked(c.track_id) or not c.start <= self.s.playhead < c.end:
            self.match_info.setText("Select an unlocked clip at the playhead.")
            return
        p = self.s.project
        if (p.settings.get("color_space", "Rec. 709") != "Rec. 709" or
                any(m.video_format.get("color_transfer") in ("smpte2084", "arib-std-b67")
                    or m.video_format.get("color_primaries") == "bt2020" for m in p.media.values())):
            self.match_info.setText("Region matching requires an SDR project. HDR conversion is not supported.")
            return
        dialog = MatchDialog(self.s, c, t, self)
        if dialog.exec():
            self.load()
        dialog.deleteLater()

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

    def load_selective(self, *_):
        targets = self.targets()
        key = self.curve_type.currentData()
        self.selective.load(key, targets[-1].lumetri.get(key) if targets else None)

    def toggle_selective(self, on):
        self._set_live("bypass_selective", True if on else None)
        self.s.commit()

    def sample_color(self, u, v):
        frame = self.frame_provider()
        if frame is None or not self.targets():
            return
        h, w = frame.shape[:2]
        pixel = frame[min(h-1, max(0, int(v*h))), min(w-1, max(0, int(u*w))), :3].astype(np.float32)/255.
        hue, sat, _ = cv2.cvtColor(pixel.reshape(1,1,3), cv2.COLOR_BGR2HSV)[0,0]
        key = self.curve_type.currentData()
        x = float(pixel @ [.0722, .7152, .2126]) if key == "curve_luma_sat" else (
            float(sat) if key == "curve_sat_sat" else float(hue)/360.)
        self.selective.sample(x)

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
        self.mode.addItems(["Waveform (Luma)", "RGB Parade", "Histogram", "Vectorscope YUV", "All Scopes"])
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

    def showEvent(self, event):
        super().showEvent(event)
        self._redraw()

    def set_frame(self, arr: np.ndarray):
        self.frame = arr
        if not self.isVisible():
            return
        if not self.timer.isActive():
            self.timer.start()

    def _redraw(self):
        if self.frame is None:
            return
        f = np.ascontiguousarray(self.frame[:, :, :3])
        w = 360
        h = max(1, int(f.shape[0] * w / f.shape[1]))
        f = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
        self._charts(f, h, None)

    def set_gpu_counts(self, counts, h):
        self.timer.stop()
        self.frame = None
        self._charts(None, h, counts)

    def _charts(self, f, h, counts):
        mode = self.mode.currentIndex()
        colors = ((255,80,80), (80,255,80), (90,140,255))

        def chart(i):
            if i == 0:
                gray = (220, 220, 220)
                if counts is not None:
                    return self._wave_plot(counts[0], h, gray)
                return self._wave(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), gray)
            if i == 1:
                if counts is not None:
                    return np.hstack([self._wave_plot(c, h, col) for c, col in zip(counts[1], colors)])
                return np.hstack([self._wave(f[:, :, ch], col) for ch, col in zip((2, 1, 0), colors)])
            if i == 2:
                return self._hist(f, counts[2] if counts is not None else None)
            return self._vector_plot(counts[3]) if counts is not None else self._vector(f)

        if mode != 4:
            img = chart(mode)
        else:
            img = np.zeros((536, 760, 3), np.uint8)
            charts = [chart(i) for i in range(4)]
            for i, chart in enumerate(charts):
                x, y = (i%2)*380, (i//2)*268
                cv2.putText(img, self.mode.itemText(i), (x+10,y+18), cv2.FONT_HERSHEY_SIMPLEX,
                            .5, (205,205,205), 1, cv2.LINE_AA)
                width = 240 if i==3 else 360
                left = x+(380-width)//2
                img[y+24:y+264,left:left+width] = cv2.resize(chart,(width,240),interpolation=cv2.INTER_AREA)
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
        return ScopesPanel._wave_plot(counts, h, col)

    @staticmethod
    def _wave_plot(counts, h, col):
        w = counts.shape[1]
        inten = np.clip(np.log1p(counts) / np.log1p(max(1, h / 6)), 0, 1)
        out = np.zeros((256, w, 3), np.uint8)
        for i in range(3):
            out[:, :, i] = (inten * col[i]).astype(np.uint8)
        for y in (0, 64, 128, 192, 255):
            out[255 - y if y else 255, :, :] = np.maximum(out[255 - y if y else 255, :, :], 50)
        return out

    @staticmethod
    def _hist(f, counts=None) -> np.ndarray:
        H, W = 200, 256
        out = np.zeros((H, W, 3), np.uint8)
        for ch, rgb_i in ((2, 0), (1, 1), (0, 2)):
            hist = counts[rgb_i] if counts is not None else np.bincount(f[:, :, ch].ravel(), minlength=256)
            hist = hist.astype(np.float32)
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
        return ScopesPanel._vector_plot(counts)

    @staticmethod
    def _vector_plot(counts):
        inten = np.clip(np.log1p(counts) / 4.0, 0, 1)
        out = np.zeros((256, 256, 3), np.uint8)
        out[:, :, 1] = (inten * 230).astype(np.uint8)
        out[:, :, 0] = (inten * 120).astype(np.uint8)
        cv2.circle(out, (128, 128), 120, (70, 70, 70), 1)
        cv2.line(out, (128, 0), (128, 255), (45, 45, 45), 1)
        cv2.line(out, (0, 128), (255, 128), (45, 45, 45), 1)
        return out
