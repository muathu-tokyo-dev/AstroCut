"""Export Settings dialog laid out like Premiere Pro 2021 (File > Export > Media, Ctrl+M).

Left: Source / Output tabs (crop in Source, Source Scaling in Output), the frame preview, the timecode, In/Out
ruler, zoom and Source Range. Right: Export Settings (Match Sequence Settings, Format, Preset with save / import /
delete, Comments, Output Name link, Export Video / Audio, Summary), the Effects | Video | Audio | Multiplexer |
Captions | Publish tabs with twirl-down sections, the render options, Estimated File Size and
Metadata… / Queue / Export / Cancel. Queue adds the job to the Export Queue panel; Export encodes now."""
from __future__ import annotations

import os

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QStackedWidget, QTabBar,
                             QToolButton, QVBoxLayout, QWidget)

from .. import export_settings as es
from .. import ffmpeg_utils as fu
from .. import theme
from ..model import Project
from ..render import Renderer
from ..timecode import exact_rate
from ..widgets import ScrubSpin

BLUE = "#2d8ceb"
RATES = (10.0, 12.0, 12.5, 15.0, 23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0)
ZOOMS = [("Fit", 0), ("10%", 10), ("25%", 25), ("50%", 50), ("75%", 75), ("100%", 100), ("150%", 150),
         ("200%", 200), ("400%", 400)]
PROPORTIONS = [("None", None), ("1:1", 1.0), ("4:3", 4 / 3), ("16:9", 16 / 9), ("9:16", 9 / 16), ("4:5", 0.8)]


def _rate_text(r: float) -> str:
    return f"{r:.3f}".rstrip("0").rstrip(".") if abs(r - round(r)) > 1e-6 else f"{r:g}"


class Section(QWidget):
    """A twirl-down group ("▾ Basic Video Settings"); checkable for an export effect."""
    toggled = pyqtSignal(bool)

    def __init__(self, title: str, checkable: bool = False):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 4)
        v.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.twirl = QToolButton()
        self.twirl.setArrowType(Qt.ArrowType.DownArrow)
        self.twirl.setAutoRaise(True)
        self.twirl.setFixedSize(16, 16)
        self.twirl.clicked.connect(self.flip)
        head.addWidget(self.twirl)
        self.check = QCheckBox(title) if checkable else None
        if self.check:
            self.check.setStyleSheet("font-weight: bold;")
            self.check.toggled.connect(self.toggled)
            head.addWidget(self.check)
        else:
            lab = QLabel(f"<b>{title}</b>")
            head.addWidget(lab)
        head.addStretch(1)
        self.head = head
        v.addLayout(head)
        self.body = QFrame()
        self.body.setObjectName("SectionBody")
        self.body.setStyleSheet("#SectionBody { border: 1px solid #333333; border-radius: 3px; }")
        self.form = QFormLayout(self.body)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.form.setContentsMargins(10, 8, 10, 8)
        self.form.setHorizontalSpacing(10)
        self.form.setVerticalSpacing(6)
        v.addWidget(self.body)
        self.title = title

    def flip(self):
        self.set_open(self.body.isHidden())

    def set_open(self, on: bool):
        self.body.setVisible(on)
        self.twirl.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def on(self) -> bool:
        return bool(self.check and self.check.isChecked())


def hot(lo: float, hi: float, decimals: int = 0, step: float = 1.0, suffix: str = "") -> ScrubSpin:
    """Premiere's blue "hot text" number: drag to change, click to type."""
    s = ScrubSpin()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    s.setSuffix(suffix)
    s.setStyleSheet(f"QDoubleSpinBox {{ color: {BLUE}; }}")
    s.setMinimumWidth(64)
    return s


class ExportRuler(QWidget):
    """The time ruler under the preview: playhead, In / Out triangles and the blue range bar."""
    seek = pyqtSignal(float)
    range_changed = pyqtSignal(float, float)

    def __init__(self, duration: float):
        super().__init__()
        self.setMinimumHeight(26)
        self.setMouseTracking(True)
        self.dur = max(1e-3, duration)
        self.a, self.b, self.t = 0.0, self.dur, 0.0
        self._drag = None

    def x_of(self, t: float) -> float:
        return 8 + (self.width() - 16) * t / self.dur

    def t_of(self, x: float) -> float:
        return max(0.0, min(self.dur, (x - 8) / max(1, self.width() - 16) * self.dur))

    def set_state(self, a: float, b: float, t: float):
        self.a, self.b, self.t = a, b, t
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        y = 14
        p.fillRect(QRectF(8, y - 2, self.width() - 16, 4), QColor("#3a3a3a"))
        p.fillRect(QRectF(self.x_of(self.a), y - 2, self.x_of(self.b) - self.x_of(self.a), 4), QColor(BLUE))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#d0d0d0"))
        xa, xb = self.x_of(self.a), self.x_of(self.b)
        p.drawPolygon(QPolygonF([QPointF(xa, y + 3), QPointF(xa, y + 11), QPointF(xa + 8, y + 11)]))
        p.drawPolygon(QPolygonF([QPointF(xb, y + 3), QPointF(xb, y + 11), QPointF(xb - 8, y + 11)]))
        xt = self.x_of(self.t)
        p.setBrush(QColor(BLUE))
        p.drawPolygon(QPolygonF([QPointF(xt - 5, 1), QPointF(xt + 5, 1), QPointF(xt + 5, 6), QPointF(xt, 11),
                                 QPointF(xt - 5, 6)]))
        p.setPen(QPen(QColor(BLUE), 1))
        p.drawLine(QPointF(xt, 10), QPointF(xt, y + 2))
        p.end()

    def mousePressEvent(self, e):
        x, y = e.position().x(), e.position().y()
        if y > 15 and abs(x - self.x_of(self.a)) < 9:
            self._drag = "a"
        elif y > 15 and abs(x - self.x_of(self.b)) < 9:
            self._drag = "b"
        else:
            self._drag = "t"
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        t = self.t_of(e.position().x())
        if self._drag == "t":
            self.seek.emit(t)
        elif self._drag == "a":
            self.range_changed.emit(min(t, self.b - 1e-3), self.b)
        else:
            self.range_changed.emit(self.a, max(t, self.a + 1e-3))

    def mouseReleaseEvent(self, e):
        self._drag = None


class ExportPreview(QWidget):
    """The Source / Output picture. In the Source tab with the crop tool on, the crop box can be dragged."""
    crop_dragged = pyqtSignal(tuple)

    def __init__(self):
        super().__init__()
        self.img: QImage | None = None
        self.zoom = 0
        self.crop = None            # (l, t, r, b) in source pixels while cropping
        self.src_size = (1, 1)
        self._drag = None
        self.setMinimumSize(360, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)

    def target(self) -> QRectF:
        if self.img is None or self.img.isNull():
            return QRectF()
        iw, ih = self.src_size if self.crop is not None else (self.img.width(), self.img.height())
        if self.zoom:
            s = self.zoom / 100
        else:
            s = min((self.width() - 20) / max(1, iw), (self.height() - 20) / max(1, ih))
        w, h = iw * s, ih * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1e1e1e"))
        r = self.target()
        if not r.isEmpty():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(r, self.img)
            if self.crop is not None:
                l, t, rr, b = self.crop
                sw, sh = self.src_size
                k = r.width() / max(1, sw)
                box = QRectF(r.left() + l * k, r.top() + t * k, r.width() - (l + rr) * k, r.height() - (t + b) * k)
                shade = QColor(0, 0, 0, 140)
                p.fillRect(QRectF(r.left(), r.top(), r.width(), box.top() - r.top()), shade)
                p.fillRect(QRectF(r.left(), box.bottom(), r.width(), r.bottom() - box.bottom()), shade)
                p.fillRect(QRectF(r.left(), box.top(), box.left() - r.left(), box.height()), shade)
                p.fillRect(QRectF(box.right(), box.top(), r.right() - box.right(), box.height()), shade)
                p.setPen(QPen(QColor(BLUE), 1))
                p.drawRect(box)
                p.setBrush(QColor(BLUE))
                for pt in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
                    p.drawRect(QRectF(pt.x() - 3, pt.y() - 3, 6, 6))
        p.end()

    def _edges(self, x: float, y: float) -> str:
        r = self.target()
        if self.crop is None or r.isEmpty():
            return ""
        l, t, rr, b = self.crop
        k = r.width() / max(1, self.src_size[0])
        box = QRectF(r.left() + l * k, r.top() + t * k, r.width() - (l + rr) * k, r.height() - (t + b) * k)
        got = ""
        if abs(x - box.left()) < 7:
            got += "l"
        if abs(x - box.right()) < 7:
            got += "r"
        if abs(y - box.top()) < 7:
            got += "t"
        if abs(y - box.bottom()) < 7:
            got += "b"
        return got

    def mousePressEvent(self, e):
        self._drag = self._edges(e.position().x(), e.position().y()) or None

    def mouseMoveEvent(self, e):
        x, y = e.position().x(), e.position().y()
        if not self._drag:
            edges = self._edges(x, y)
            self.setCursor(Qt.CursorShape.SizeHorCursor if edges in ("l", "r") else
                           Qt.CursorShape.SizeVerCursor if edges in ("t", "b") else
                           Qt.CursorShape.SizeFDiagCursor if edges else Qt.CursorShape.ArrowCursor)
            return
        r = self.target()
        k = r.width() / max(1, self.src_size[0])
        sw, sh = self.src_size
        l, t, rr, b = self.crop
        sx, sy = (x - r.left()) / k, (y - r.top()) / k
        if "l" in self._drag:
            l = max(0, min(int(sx), sw - rr - 16))
        if "r" in self._drag:
            rr = max(0, min(int(sw - sx), sw - l - 16))
        if "t" in self._drag:
            t = max(0, min(int(sy), sh - b - 16))
        if "b" in self._drag:
            b = max(0, min(int(sh - sy), sh - t - 16))
        self.crop_dragged.emit((l, t, rr, b))

    def mouseReleaseEvent(self, e):
        self._drag = None


class ExportDialog(QDialog):
    queued = pyqtSignal(dict)        # Queue: the job goes to the Export Queue panel
    export_now = pyqtSignal(dict)    # Export: encode now (the main window shows the progress)

    def __init__(self, project: Project, default_dir: str, base: str, preview: QPixmap | None = None, parent=None,
                 playhead: float = 0.0, settings=None, reserved=()):
        super().__init__(parent)
        self.pr = project
        self.view_pr = Project.from_dict(project.to_dict())        # what the preview draws (never edited)
        self.store = settings if settings is not None else getattr(parent, "settings", None)
        if self.store is None:
            from ..recent import settings as app_settings
            self.store = app_settings()
        self.reserved = set(reserved)
        self.out_path = os.path.join(default_dir, base + ".mp4")
        self.rend = Renderer()
        self._loading = False
        self.custom = False
        self.user_presets = es.load_user_presets(self.store)
        self.effects_values = {}
        self.metadata: dict = {}
        self.crop = (0, 0, 0, 0)
        d = project.duration()
        self.custom_range = (0.0, d)
        self.t = max(0.0, min(playhead, max(0.0, d - 1e-3)))
        self.warnings = []
        self.setWindowTitle("Export Settings")
        self.setMinimumSize(860, 450)
        screen = self.screen().availableGeometry()
        self.resize(max(860, min(1280, screen.width()-24)), max(450, min(820, screen.height()-56)))
        self._build(preview)
        from .delivery import preflight
        self.warnings = preflight(project)
        self.preflight_btn.setText(f"Preflight ({len(self.warnings)})" if self.warnings else "Preflight…")
        self.preflight_btn.setToolTip("\n".join(self.warnings) or "No offline media, missing fonts or LUTs.")
        self._quick = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._render_preview)
        self._format_changed()
        self._update()

    # ------------------------------------------------------------------ build
    def _build(self, preview):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        outer.addWidget(split)
        split.addWidget(self._build_left())
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([760, 520])
        if preview is not None:
            self.preview.img = preview.toImage()

    def quick_mode(self):
        """Reuse H.264 presets, preflight and conflict handling without the preview."""
        self._quick = True
        self.setWindowTitle("Quick Export")
        self._timer.stop()
        self.layout().itemAt(0).widget().hide()
        self.setMinimumSize(0, 0)
        self.layout().setContentsMargins(18, 16, 18, 16)
        self.layout().setSpacing(16)
        form = QFormLayout()
        form.setSpacing(10)
        self.layout().addLayout(form)
        self.range.removeItem(self.range.findData("custom"))
        self.out_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        form.addRow("Output Name", self.out_link)
        form.addRow("Format", QLabel("H.264 (.mp4)"))
        form.addRow("Preset", self.preset)
        form.addRow("Source Range", self.range)
        form.addRow(self.est_label)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.export_btn.setDefault(True)
        buttons.addWidget(self.export_btn)
        self.layout().addLayout(buttons)
        self.resize(438, self.sizeHint().height())

    def _build_left(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 8, 6, 8)
        v.setSpacing(6)
        self.view_tabs = QTabBar()
        self.view_tabs.setDrawBase(False)
        self.view_tabs.addTab("Source")
        self.view_tabs.addTab("Output")
        self.view_tabs.setCurrentIndex(1)
        self.view_tabs.currentChanged.connect(self._view_changed)
        v.addWidget(self.view_tabs, 0, Qt.AlignmentFlag.AlignLeft)
        self.tools = QStackedWidget()
        self.tools.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        src = QWidget()
        sh = QHBoxLayout(src)
        sh.setContentsMargins(0, 0, 0, 0)
        self.crop_tool = QToolButton()
        self.crop_tool.setIcon(theme.icon("rect", 16, "#c0c0c0", BLUE))
        self.crop_tool.setCheckable(True)
        self.crop_tool.setToolTip("Crop the output video")
        self.crop_tool.toggled.connect(lambda _: self._refresh())
        sh.addWidget(self.crop_tool)
        self.crop_spins = []
        for name in ("Left", "Top", "Right", "Bottom"):
            sh.addWidget(QLabel(name + ":"))
            s = QSpinBox()
            s.setRange(0, 16384)
            s.setStyleSheet(f"QSpinBox {{ color: {BLUE}; }}")
            s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            s.valueChanged.connect(self._crop_from_spins)
            self.crop_spins.append(s)
            sh.addWidget(s)
        sh.addWidget(QLabel("Crop Proportions:"))
        self.proportions = QComboBox()
        for n, r in PROPORTIONS:
            self.proportions.addItem(n, r)
        self.proportions.currentIndexChanged.connect(self._apply_proportions)
        sh.addWidget(self.proportions)
        sh.addStretch(1)
        crop_scroll = self._scroll(src)
        crop_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tools.addWidget(crop_scroll)
        outt = QWidget()
        oh = QHBoxLayout(outt)
        oh.setContentsMargins(0, 0, 0, 0)
        oh.addWidget(QLabel("Source Scaling:"))
        self.scaling = QComboBox()
        for k, n in es.SCALING:
            self.scaling.addItem(n, k)
        self.scaling.currentIndexChanged.connect(self._scaling_changed)
        oh.addWidget(self.scaling)
        oh.addStretch(1)
        self.tools.addWidget(outt)
        self.tools.setCurrentIndex(1)
        self.tools.setFixedHeight(max(26, outt.sizeHint().height()))
        self.view_tabs.currentChanged.connect(lambda i: self.tools.setFixedHeight(
            src.sizeHint().height()+18 if i == 0 else max(26, outt.sizeHint().height())))
        v.addWidget(self.tools)
        self.preview = ExportPreview()
        self.preview.crop_dragged.connect(self._set_crop)
        v.addWidget(self.preview, 1)
        bar = QHBoxLayout()
        self.tc = QLabel()
        self.tc.setStyleSheet(f"color: {BLUE}; font-weight: bold; font-size: 14px;")
        bar.addWidget(self.tc)
        bar.addStretch(1)
        for name, slot, tip in (("in", self._set_in, "Set In Point"), ("out", self._set_out, "Set Out Point")):
            b = QToolButton()
            b.setIcon(theme.icon(name, 16, "#c0c0c0"))
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addStretch(1)
        self.zoom = QComboBox()
        for n, z in ZOOMS:
            self.zoom.addItem(n, z)
        self.zoom.currentIndexChanged.connect(self._zoom_changed)
        bar.addWidget(self.zoom)
        bar.addStretch(1)
        self.dur_label = QLabel()
        self.dur_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        self.dur_label.setToolTip("Duration of the export range")
        bar.addWidget(self.dur_label)
        v.addLayout(bar)
        self.ruler = ExportRuler(self.pr.duration())
        self.ruler.seek.connect(self._seek)
        self.ruler.range_changed.connect(self._ruler_range)
        v.addWidget(self.ruler)
        rr = QHBoxLayout()
        rr.addStretch(1)
        rr.addWidget(QLabel("Source Range:"))
        self.range = QComboBox()
        self.range.addItem("Entire Sequence", "all")
        if self.pr.in_point >= 0 or self.pr.out_point >= 0:
            self.range.addItem("Sequence In/Out", "io")
            self.range.setCurrentIndex(1)
        self.range.addItem("Custom", "custom")
        self.range.currentIndexChanged.connect(self._range_changed)
        rr.addWidget(self.range)
        rr.addStretch(1)
        v.addLayout(rr)
        return w

    @staticmethod
    def _scroll(widget):
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(widget)
        return area

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_settings()

    def _fit_settings(self):
        if not hasattr(self, "options_scroll"):
            return
        # The page and the action bar remain available even on short screens.
        h = self.height()
        self.header_scroll.setFixedHeight(min(self.head_section.sizeHint().height()+4, max(201, h-385),
                                              max(188, int(h*.49))))
        self.options_scroll.setFixedHeight(min(self.options_scroll.widget().sizeHint().height()+4,
                                               max(54, h-450)))

    def _build_right(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(470)
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 8, 10, 8)
        v.setSpacing(6)
        head = Section("Export Settings")
        f = head.form
        self.match_seq = QCheckBox("Match Sequence Settings")
        self.match_seq.toggled.connect(self._match_sequence)
        f.addRow(self.match_seq)
        self.fmt = QComboBox()
        for k in es.FORMAT_ORDER:
            self.fmt.addItem(es.FORMAT_NAMES[k], k)
        self.fmt.setCurrentIndex(self.fmt.findData("mp4_h264"))
        self.fmt.currentIndexChanged.connect(self._format_changed)
        f.addRow("Format:", self.fmt)
        prow = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.preset.activated.connect(self._preset_chosen)
        prow.addWidget(self.preset, 1)
        for icon, tip, slot in (("import", "Save Preset", self._save_preset_clicked),
                                ("folder", "Import Preset", self._import_preset_clicked),
                                ("trash", "Delete Preset", self._delete_preset_clicked)):
            b = QToolButton()
            b.setIcon(theme.icon(icon, 16, "#c0c0c0"))
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(slot)
            prow.addWidget(b)
            if icon == "trash":
                self.delete_btn = b
        f.addRow("Preset:", prow)
        self.comments = QLineEdit()
        f.addRow("Comments:", self.comments)
        self.out_link = QLabel()
        self.out_link.setWordWrap(True)
        self.out_link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.out_link.linkActivated.connect(lambda _: self._browse())
        self.out_link.setToolTip("Click to choose the file name and folder")
        f.addRow("Output Name:", self.out_link)
        er = QHBoxLayout()
        self.video = QCheckBox("Export Video")
        self.video.setChecked(True)
        self.audio = QCheckBox("Export Audio")
        self.audio.setChecked(True)
        er.addWidget(self.video)
        er.addWidget(self.audio)
        er.addStretch(1)
        f.addRow(er)
        self.summary_sec = Section("Summary")
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("color: #b8b8b8;")
        self.summary_sec.form.addRow(self.summary)
        f.addRow(self.summary_sec)
        self.summary.setMinimumWidth(1)
        self.header_scroll = self._scroll(head)
        v.addWidget(self.header_scroll)
        self.head_section = head
        for sec in (head, self.summary_sec):
            sec.twirl.clicked.connect(lambda: QTimer.singleShot(0, self._fit_settings))
        # ---- tabs
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        for n in ("Effects", "Video", "Audio", "Multiplexer", "Captions", "Publish"):
            self.tabs.addTab(n)
        v.addWidget(self.tabs)
        self.pages = QStackedWidget()
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        for builder in (self._tab_effects, self._tab_video, self._tab_audio, self._tab_mux, self._tab_captions,
                        self._tab_publish):
            page = QWidget()
            pv = QVBoxLayout(page)
            pv.setContentsMargins(2, 4, 8, 4)
            builder(pv)
            pv.addStretch(1)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(page)
            self.pages.addWidget(sc)
        self.tabs.setCurrentIndex(1)
        self.pages.setCurrentIndex(1)
        v.addWidget(self.pages, 1)
        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet("background: #111111;")
        v.addWidget(line)
        # ---- render options
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        self.mrq = QCheckBox("Use Maximum Render Quality")
        self.mrq.setToolTip("Scale with area averaging from the full-size frame when the output is smaller.")
        g.addWidget(self.mrq, 0, 0)
        self.use_previews = QCheckBox("Use Previews")
        self.use_previews.setEnabled(False)
        cache = getattr(self.parent(), "previews", None)
        self.preview_file = str(cache.location()) if cache else ""
        g.addWidget(self.use_previews, 0, 1)
        self.import_into = QCheckBox("Import into project")
        g.addWidget(self.import_into, 1, 0)
        self.qc = QCheckBox("Check Output After Export")
        self.qc.setChecked(True)
        self.qc.setToolTip("Verify duration and streams, then measure loudness and true peak. "
                           "View the report in Export Queue. The file is never modified.")
        g.addWidget(self.qc, 1, 1)
        tcr = QHBoxLayout()
        self.set_tc = QCheckBox("Set Start Timecode")
        self.start_tc = QLineEdit(self.pr.clock.label(self.pr.clock.start))
        self.start_tc.setMaximumWidth(110)
        self.start_tc.setEnabled(False)
        self.set_tc.toggled.connect(self.start_tc.setEnabled)
        tcr.addWidget(self.set_tc)
        tcr.addWidget(self.start_tc)
        tcr.addStretch(1)
        g.addLayout(tcr, 2, 0)
        self.alpha_only = QCheckBox("Render Alpha Channel Only")
        g.addWidget(self.alpha_only, 2, 1)
        ti = QHBoxLayout()
        ti.addWidget(QLabel("Time Interpolation:"))
        self.interp = QComboBox()
        for k, n in es.INTERP:
            self.interp.addItem(n, k)
        self.interp.setToolTip("Used when the export frame rate differs from the sequence frame rate.")
        ti.addWidget(self.interp)
        ti.addStretch(1)
        g.addLayout(ti, 3, 0)
        self.use_proxies = QCheckBox("Use Proxies")
        g.addWidget(self.use_proxies, 3, 1)
        self.use_proxies.toggled.connect(self._update)
        options = QWidget()
        g.setContentsMargins(0, 0, 0, 0)
        options.setLayout(g)
        self.options_scroll = self._scroll(options)
        v.addWidget(self.options_scroll)
        self.est_label = QLabel()
        v.addWidget(self.est_label)
        btns = QHBoxLayout()
        meta = QPushButton("Metadata…")
        meta.clicked.connect(self._metadata_clicked)
        btns.addWidget(meta)
        self.preflight_btn = QPushButton("Preflight…")
        self.preflight_btn.clicked.connect(self.report)
        btns.addWidget(self.preflight_btn)
        btns.addStretch(1)
        self.queue_btn = QPushButton("Queue")
        self.queue_btn.setDefault(True)
        self.queue_btn.setToolTip("Add to the Export Queue and keep editing")
        self.queue_btn.clicked.connect(self._go)
        self.export_btn = QPushButton("Export")
        self.export_btn.setToolTip("Encode now")
        self.export_btn.clicked.connect(self._export)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for b in (self.queue_btn, self.export_btn, cancel):
            b.setMinimumWidth(74)
            btns.addWidget(b)
        v.addLayout(btns)
        for wdg in (self.video, self.audio, self.mrq, self.alpha_only, self.set_tc):
            wdg.toggled.connect(self._changed)
        self.interp.currentIndexChanged.connect(self._changed)
        self.comments.textChanged.connect(self._changed)
        self.start_tc.textChanged.connect(self._changed)
        return w

    # ---- Effects tab
    def _tab_effects(self, v):
        def pos_combo(default):
            c = QComboBox()
            for p in es.POSITIONS:
                c.addItem(p)
            c.setCurrentText(default)
            return c

        def offset_row():
            h = QHBoxLayout()
            x, y = hot(-4000, 4000), hot(-4000, 4000)
            h.addWidget(x)
            h.addWidget(y)
            h.addStretch(1)
            return h, x, y

        self.reference = QComboBox()
        for i, tr in enumerate(reversed(self.pr.tracks_of("video")), 1):
            self.reference.addItem(f"V{i} · {tr.name}", tr.id)
        self.reference.setToolTip("Source overlays follow the edit point and the original media, including proxy reviews. "
                                  "Hidden tracks and gaps show Gap. Missing source timecode shows No TC.")
        row = QFormLayout()
        row.addRow("Reference Track:", self.reference)
        v.addLayout(row)
        self.fx = {}
        s = Section("Lumetri Look/LUT", checkable=True)
        lut_row = QHBoxLayout()
        self.lut_path = QLineEdit()
        self.lut_path.setPlaceholderText("Select a .cube file")
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: self._pick_file(self.lut_path, "LUT (*.cube)"))
        lut_row.addWidget(self.lut_path, 1)
        lut_row.addWidget(b)
        s.form.addRow("Applied:", lut_row)
        self.lut_intensity = hot(0, 100, suffix=" %")
        self.lut_intensity.setValue(100)
        s.form.addRow("Intensity:", self.lut_intensity)
        self.fx["lut"] = s
        v.addWidget(s)

        s = Section("Image Overlay", checkable=True)
        img_row = QHBoxLayout()
        self.img_path = QLineEdit()
        self.img_path.setPlaceholderText("Select an image")
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: self._pick_file(self.img_path, "Images (*.png *.jpg *.jpeg *.bmp *.webp)"))
        img_row.addWidget(self.img_path, 1)
        img_row.addWidget(b)
        s.form.addRow("Applied:", img_row)
        self.img_pos = pos_combo("Bottom Right")
        s.form.addRow("Position:", self.img_pos)
        row, self.img_dx, self.img_dy = offset_row()
        s.form.addRow("Offset:", row)
        self.img_size = hot(1, 400, suffix=" %")
        self.img_size.setValue(100)
        s.form.addRow("Size:", self.img_size)
        self.img_opacity = hot(0, 100, suffix=" %")
        self.img_opacity.setValue(100)
        s.form.addRow("Opacity:", self.img_opacity)
        self.fx["image"] = s
        v.addWidget(s)

        s = Section("Name Overlay", checkable=True)
        self.name_prefix, self.name_suffix = QLineEdit(), QLineEdit()
        s.form.addRow("Prefix:", self.name_prefix)
        s.form.addRow("Suffix:", self.name_suffix)
        self.name_format = QComboBox()
        self.name_format.addItem("Sequence Name", "sequence")
        self.name_format.addItem("Output File Name", "output")
        self.name_format.addItem("Source File Name", "file")
        self.name_format.addItem("Camera Name", "camera")
        s.form.addRow("Format:", self.name_format)
        self.name_pos = pos_combo("Top Left")
        s.form.addRow("Position:", self.name_pos)
        row, self.name_dx, self.name_dy = offset_row()
        s.form.addRow("Offset:", row)
        self.name_size = hot(1, 30, suffix=" %")
        self.name_size.setValue(5)
        s.form.addRow("Size:", self.name_size)
        self.name_opacity = hot(0, 100, suffix=" %")
        self.name_opacity.setValue(100)
        s.form.addRow("Opacity:", self.name_opacity)
        self.fx["name"] = s
        v.addWidget(s)

        s = Section("Timecode Overlay", checkable=True)
        self.tc_source = QComboBox()
        self.tc_source.addItem("Sequence Timecode", "sequence")
        self.tc_source.addItem("Generate Timecode", "generate")
        self.tc_source.addItem("Source Timecode", "source")
        s.form.addRow("Time Source:", self.tc_source)
        self.tc_prefix = QLineEdit()
        s.form.addRow("Prefix:", self.tc_prefix)
        self.tc_pos = pos_combo("Bottom Center")
        s.form.addRow("Position:", self.tc_pos)
        row, self.tc_dx, self.tc_dy = offset_row()
        s.form.addRow("Offset:", row)
        self.tc_size = hot(1, 30, suffix=" %")
        self.tc_size.setValue(5)
        s.form.addRow("Size:", self.tc_size)
        self.tc_opacity = hot(0, 100, suffix=" %")
        self.tc_opacity.setValue(100)
        s.form.addRow("Opacity:", self.tc_opacity)
        self.fx["timecode"] = s
        v.addWidget(s)

        s = Section("Video Limiter", checkable=True)
        self.lim_min = hot(-10, 50, 1, 0.5, " %")
        self.lim_max = hot(50, 110, 1, 0.5, " %")
        self.lim_max.setValue(100)
        s.form.addRow("Signal Min:", self.lim_min)
        s.form.addRow("Signal Max:", self.lim_max)
        self.lim_method = QComboBox()
        self.lim_method.addItems(["Luma", "Chroma", "Luma and Chroma", "Smart Limit"])
        s.form.addRow("Reduction Method:", self.lim_method)
        self.fx["limiter"] = s
        v.addWidget(s)

        s = Section("Loudness Normalization", checkable=True)
        self.loud_std = QComboBox()
        for n, target in es.LOUDNESS:
            self.loud_std.addItem(n, target)
        s.form.addRow("Loudness Standard:", self.loud_std)
        self.loud_target = hot(-40, -5, 1, 0.5, " LUFS")
        self.loud_target.setValue(-23)
        s.form.addRow("Target Loudness:", self.loud_target)
        tp = QLabel("−1.5 dBTP")
        tp.setStyleSheet("color: #9a9a9a;")
        s.form.addRow("Max True Peak Level:", tp)
        self.loud_std.currentIndexChanged.connect(self._loud_std_changed)
        self.fx["loudness"] = s
        self.loud = s.check            # compatibility: dialog.loud.isChecked()
        v.addWidget(s)
        for sec in self.fx.values():
            sec.toggled.connect(self._changed)
        for wdg in (self.lut_path, self.img_path, self.name_prefix, self.name_suffix, self.tc_prefix):
            wdg.textChanged.connect(self._changed)
        for wdg in (self.lut_intensity, self.img_dx, self.img_dy, self.img_size, self.img_opacity, self.name_dx,
                    self.name_dy, self.name_size, self.name_opacity, self.tc_dx, self.tc_dy, self.tc_size,
                    self.tc_opacity, self.lim_min, self.lim_max, self.loud_target):
            wdg.valueChanged.connect(self._changed)
        for wdg in (self.reference, self.img_pos, self.name_format, self.name_pos, self.tc_source, self.tc_pos, self.lim_method):
            wdg.currentIndexChanged.connect(self._changed)

    # ---- Video tab
    def _tab_video(self, v):
        s = Section("Basic Video Settings")
        top = QHBoxLayout()
        top.addStretch(1)
        self.match_source_btn = QPushButton("Match Source")
        self.match_source_btn.clicked.connect(self._match_source)
        top.addWidget(self.match_source_btn)
        s.form.addRow(top)
        self.codec = QComboBox()
        for i, n in enumerate(es.PRORES):
            self.codec.addItem(n, i)
        self.codec.setCurrentIndex(3)
        s.form.addRow("Video Codec:", self.codec)
        size = QHBoxLayout()
        col = QVBoxLayout()
        wr = QHBoxLayout()
        wr.addWidget(QLabel("Width:"))
        self.width_ = hot(16, 8192)
        wr.addWidget(self.width_)
        hr = QHBoxLayout()
        hr.addWidget(QLabel("Height:"))
        self.height_ = hot(16, 8192)
        hr.addWidget(self.height_)
        col.addLayout(wr)
        col.addLayout(hr)
        size.addLayout(col)
        self.chain = QToolButton()
        self.chain.setIcon(theme.icon("link", 16, "#8a8a8a", BLUE))
        self.chain.setCheckable(True)
        self.chain.setChecked(True)
        self.chain.setToolTip("Maintain the frame aspect ratio")
        size.addWidget(self.chain)
        size.addStretch(1)
        self.size_match = QCheckBox()
        self.size_match.setToolTip("Match the source")
        size.addWidget(self.size_match)
        s.form.addRow(size)
        fr = QHBoxLayout()
        self.fps = QComboBox()
        for r in RATES:
            self.fps.addItem(_rate_text(r), r)
        fr.addWidget(self.fps, 1)
        self.fps_match = QCheckBox()
        self.fps_match.setToolTip("Match the source")
        fr.addWidget(self.fps_match)
        s.form.addRow("Frame Rate:", fr)
        self.field = QComboBox()
        self.field.addItem("Progressive")
        self.field.setEnabled(False)
        s.form.addRow("Field Order:", self.field)
        self.aspect = QComboBox()
        self.aspect.addItem("Square Pixels (1.0)")
        self.aspect.setEnabled(False)
        s.form.addRow("Aspect:", self.aspect)
        pr_row = QHBoxLayout()
        self.profile = QComboBox()
        pr_row.addWidget(self.profile, 1)
        self.profile_match = QCheckBox()
        self.profile_match.setToolTip("Let the encoder choose")
        pr_row.addWidget(self.profile_match)
        s.form.addRow("Profile:", pr_row)
        lv = QHBoxLayout()
        self.level = QComboBox()
        for n in es.H264_LEVELS:
            self.level.addItem(n)
        self.level.setCurrentText("4.2")
        lv.addWidget(self.level, 1)
        self.level_match = QCheckBox()
        self.level_match.setToolTip("Let the encoder choose (software encoding only)")
        lv.addWidget(self.level_match)
        s.form.addRow("Level:", lv)
        self.max_depth = QCheckBox("Render at Maximum Depth")
        self.max_depth.setEnabled(False)
        self.max_depth.setToolTip("AstroCut renders 8 bits per channel.")
        s.form.addRow(self.max_depth)
        self.basic_video = s
        v.addWidget(s)
        s = Section("Encoding Settings")
        self.hw = QComboBox()
        self._fill_encoders("h264")
        self.hw.setToolTip("Auto may retry a failed hardware encode once using software.")
        s.form.addRow("Performance:", self.hw)
        self.gpu_export = QComboBox()
        for label, key in (("Auto", "auto"), ("On", "on"), ("Off", "off")):
            self.gpu_export.addItem(label, key)
        self.gpu_export.setToolTip(
            "Auto uses direct GPU rendering on compatible Intel QSV jobs. "
            "On also attempts NVENC and AMF. Incompatible 8-bit jobs restart with standard rendering.")
        if fu.LINUX:
            self.gpu_export.setToolTip("OpenGL effects and compositing, independent of encoding. "
                                       "Auto compares rendering times. Unsupported scenes use the CPU.")
        s.form.addRow("GPU Rendering:", self.gpu_export)
        self.gpu_depth = QComboBox()
        for label, code in (("8-bit SDR", 8), ("Main10 SDR", 10), ("Main10 HDR PQ", 16), ("Main10 HLG", 18)):
            self.gpu_depth.addItem(label, code)
        self.gpu_depth.setToolTip(
            "Main10 requires hardware HEVC. FP16 mixes SDR and limited-range BT.2020 PQ/HLG video. "
            "SDR white is 203 nits in HDR. SDR output tone maps HDR. Unsupported Main10 jobs stop.")
        s.form.addRow("HEVC Output:", self.gpu_depth)
        self.enc_section = s
        v.addWidget(s)
        s = Section("Bitrate Settings")
        self.rate_mode = QComboBox()
        for k, n in es.BITRATE_MODES:
            self.rate_mode.addItem(n, k)
        s.form.addRow("Bitrate Encoding:", self.rate_mode)
        self.target = QSlider(Qt.Orientation.Horizontal)
        self.target.setRange(1, 300)
        self.target_val = hot(1, 300, 1, 0.5)
        tr = QHBoxLayout()
        tr.addWidget(self.target, 1)
        tr.addWidget(self.target_val)
        s.form.addRow("Target Bitrate [Mbps]:", tr)
        self.maxrate = QSlider(Qt.Orientation.Horizontal)
        self.maxrate.setRange(1, 300)
        self.maxrate_val = hot(1, 300, 1, 0.5)
        mr = QHBoxLayout()
        mr.addWidget(self.maxrate, 1)
        mr.addWidget(self.maxrate_val)
        s.form.addRow("Maximum Bitrate [Mbps]:", mr)
        self.bitrate_section = s
        v.addWidget(s)
        s = Section("Advanced Settings")
        kr = QHBoxLayout()
        self.key_on = QCheckBox("Key Frame Distance:")
        self.key_dist = hot(1, 1000)
        self.key_dist.setValue(90)
        self.key_dist.setEnabled(False)
        self.key_on.toggled.connect(self.key_dist.setEnabled)
        kr.addWidget(self.key_on)
        kr.addWidget(self.key_dist)
        kr.addStretch(1)
        s.form.addRow(kr)
        self.adv_section = s
        v.addWidget(s)
        self.no_video = QLabel("This format has no video.")
        self.no_video.setStyleSheet("color: #9a9a9a;")
        v.addWidget(self.no_video)
        self.target.valueChanged.connect(lambda x: self.target_val.setValue(x))
        self.maxrate.valueChanged.connect(lambda x: self.maxrate_val.setValue(x))
        self.target_val.valueChanged.connect(self._target_changed)
        self.maxrate_val.valueChanged.connect(self._max_changed)
        self._custom_size = self._custom_fps = None
        self.fps.currentIndexChanged.connect(self._fps_edited)
        self.width_.valueChanged.connect(lambda _: self._size_edited("w"))
        self.height_.valueChanged.connect(lambda _: self._size_edited("h"))
        for c in (self.size_match, self.fps_match, self.profile_match, self.level_match, self.key_on, self.chain):
            c.toggled.connect(self._changed)
        for c in (self.profile, self.level, self.hw, self.rate_mode, self.codec, self.gpu_export, self.gpu_depth):
            c.currentIndexChanged.connect(self._changed)
        self.key_dist.valueChanged.connect(self._changed)

    # ---- Audio tab
    def _tab_audio(self, v):
        s = Section("Audio Format Settings")
        self.audio_format = QComboBox()
        s.form.addRow("Audio Format:", self.audio_format)
        self.afmt_section = s
        v.addWidget(s)
        s = Section("Basic Audio Settings")
        self.audio_codec = QComboBox()
        s.form.addRow("Audio Codec:", self.audio_codec)
        self.arate = QComboBox()
        for k in (32000, 44100, 48000):
            self.arate.addItem(f"{k} Hz", k)
        sr = int(self.pr.settings.get("sample_rate", 48000))
        self.arate.setCurrentIndex(max(0, self.arate.findData(sr)))
        s.form.addRow("Sample Rate:", self.arate)
        self.channels = QComboBox()
        self.channels.addItem("Mono", 1)
        self.channels.addItem("Stereo", 2)
        if "surround" in self.pr.settings:
            self.channels.addItem("5.1", 6)
        self.channels.setCurrentIndex(1)
        s.form.addRow("Channels:", self.channels)
        self.bits = QComboBox()
        self.bits.addItem("16 bit", 16)
        self.bits.addItem("24 bit", 24)
        s.form.addRow("Sample Size:", self.bits)
        self.basic_audio = s
        v.addWidget(s)
        s = Section("Bitrate Settings")
        self.abitrate = QComboBox()
        for k in (128, 160, 192, 256, 320):
            self.abitrate.addItem(str(k), k)
        self.abitrate.setCurrentIndex(4)
        s.form.addRow("Bitrate [kbps]:", self.abitrate)
        self.abit_section = s
        v.addWidget(s)
        self.no_audio = QLabel("This format has no audio.")
        self.no_audio.setStyleSheet("color: #9a9a9a;")
        v.addWidget(self.no_audio)
        for c in (self.arate, self.channels, self.bits, self.abitrate):
            c.currentIndexChanged.connect(self._changed)

    def _tab_mux(self, v):
        s = Section("Basic Settings")
        self.mux = QComboBox()
        self.mux.addItem("MP4")
        s.form.addRow("Multiplexing:", self.mux)
        self.compat = QComboBox()
        self.compat.addItem("Standard")
        s.form.addRow("Stream Compatibility:", self.compat)
        self.mux_section = s
        v.addWidget(s)
        self.no_mux = QLabel("This format has no multiplexer settings.")
        self.no_mux.setStyleSheet("color: #9a9a9a;")
        v.addWidget(self.no_mux)

    def _tab_captions(self, v):
        s = Section("Captions")
        self.captions = QComboBox()
        for k, n in es.CAPTIONS:
            self.captions.addItem(n, k)
        has = any(self.pr.track(c.track_id) and self.pr.track(c.track_id).kind == "caption" for c in self.pr.clips)
        self.captions.setCurrentIndex(1 if has else 0)
        s.form.addRow("Export Options:", self.captions)
        self.cap_format = QComboBox()
        self.cap_format.addItem("SubRip Subtitle Format (.srt)")
        s.form.addRow("File Format:", self.cap_format)
        self.caption_track = QComboBox()
        self.caption_rows = {}
        tracks = es.caption_tracks(self.pr)
        for key, label in tracks:
            self.caption_track.addItem(label, key)
        visible = next((k for k, _ in tracks if not self.pr.track(k).hidden), None)
        self.caption_track.setCurrentIndex(self.caption_track.findData(visible) if visible else -1)
        if not visible:
            self.captions.setCurrentIndex(0)
        s.form.addRow("Caption Track:", self.caption_track)
        self.caption_track.currentIndexChanged.connect(self._changed)
        self.split_srt = QCheckBox("Choose separate SRT files and suffixes")
        self.split_srt.toggled.connect(self._changed)
        s.form.addRow(self.split_srt)
        for i, (key, label) in enumerate(tracks, 1):
            check, suffix = QCheckBox(label), QLineEdit(f"C{i}")
            check.setChecked(not self.pr.track(key).hidden)
            check.toggled.connect(self._changed)
            suffix.textChanged.connect(self._changed)
            s.form.addRow(check, suffix)
            self.caption_rows[key] = check, suffix
        v.addWidget(s)
        note = QLabel("" if has else "This sequence has no captions.")
        note.setStyleSheet("color: #9a9a9a;")
        v.addWidget(note)
        self.captions.currentIndexChanged.connect(self._changed)
        check = QPushButton("Check Captions…")
        check.clicked.connect(self.check_captions)
        check.setEnabled(has and hasattr(self.parent(), "s"))
        v.insertWidget(0, check)
        self.srt = self.captions          # compatibility name

    def check_captions(self):
        from .caption_check import CaptionCheck
        st = self.collect()
        ids = [key for key, _ in st["caption_files"]]
        if st["caption_track"]:
            ids.append(st["caption_track"])
        dialog = CaptionCheck(self.parent().s, self, selection=list(dict.fromkeys(ids)),
                              span=st["range"], jump=self._seek)
        dialog.exec()
        dialog.deleteLater()
        self.view_pr = Project.from_dict(self.pr.to_dict())
        self._refresh()

    def _tab_publish(self, v):
        lab = QLabel("Publishing to online services is not available in AstroCut.\n"
                     "Export the file, then upload it in your web browser.")
        lab.setWordWrap(True)
        lab.setStyleSheet("color: #9a9a9a;")
        v.addWidget(lab)

    # ------------------------------------------------------------------ state helpers
    def _video_fmt(self) -> bool:
        return self.fmt.currentData() in es.VIDEO_FORMATS

    def _size(self):
        if self.size_match.isChecked() or not self._video_fmt():
            l, t, r, b = self.crop
            if self.scaling.currentData() == "match":
                return max(2, self.pr.width - l - r) // 2 * 2, max(2, self.pr.height - t - b) // 2 * 2
            return self.pr.width // 2 * 2, self.pr.height // 2 * 2
        return int(self.width_.value()) // 2 * 2, int(self.height_.value()) // 2 * 2

    def _fps(self) -> float:
        if self.fps_match.isChecked():
            return float(self.pr.rate)
        return float(self.fps.currentData() or self.pr.rate)

    def _range(self):
        d = self.pr.duration()
        k = self.range.currentData()
        if k == "io":
            a = max(0.0, self.pr.in_point)
            b = self.pr.out_point if self.pr.out_point > a else d
            return a, min(b, d) if d > a else b
        if k == "custom":
            return self.custom_range
        return 0.0, d

    def loud_value(self):
        if not self.loud.isChecked():
            return False
        target = self.loud_std.currentData()
        return float(self.loud_target.value() if target is None else target)

    def effects(self) -> dict:
        fx = {}
        fx["lut"] = {"on": self.fx["lut"].on(), "path": self.lut_path.text().strip(),
                     "intensity": self.lut_intensity.value()}
        fx["image"] = {"on": self.fx["image"].on() and bool(self.img_path.text().strip()),
                       "path": self.img_path.text().strip(), "position": self.img_pos.currentText(),
                       "offset": (self.img_dx.value(), self.img_dy.value()), "size": self.img_size.value(),
                       "opacity": self.img_opacity.value()}
        fx["name"] = {"track": self.reference.currentData(), "on": self.fx["name"].on(), "prefix": self.name_prefix.text(), "suffix": self.name_suffix.text(),
                      "format": self.name_format.currentData(), "position": self.name_pos.currentText(),
                      "offset": (self.name_dx.value(), self.name_dy.value()), "size": self.name_size.value(),
                      "opacity": self.name_opacity.value()}
        fx["timecode"] = {"track": self.reference.currentData(), "on": self.fx["timecode"].on(), "source": self.tc_source.currentData(),
                          "prefix": self.tc_prefix.text(), "position": self.tc_pos.currentText(),
                          "offset": (self.tc_dx.value(), self.tc_dy.value()), "size": self.tc_size.value(),
                          "opacity": self.tc_opacity.value()}
        fx["limiter"] = {"on": self.fx["limiter"].on(), "min": self.lim_min.value(), "max": self.lim_max.value(),
                         "method": self.lim_method.currentText()}
        return fx

    def collect(self) -> dict:
        """The settings the export job reads."""
        fmt = self.fmt.currentData()
        video = fmt in es.VIDEO_FORMATS and self.video.isChecked()
        sound = fmt in es.AUDIO_ONLY or (fmt != "gif" and self.audio.isChecked())
        hw = self.hw.currentData() if fmt in es.BITRATE_FORMATS else ""
        auto = self.hw.currentText() == "Auto" and fmt in es.BITRATE_FORMATS
        hw = (hw or "").removeprefix("exact:")
        if hw and fmt == "mp4_hevc":
            hw = hw.replace("h264", "hevc")
            if auto and hw not in fu.available_encoders():
                hw = ""
        mode = self.rate_mode.currentData()
        if hw and mode == "vbr2":
            mode = "vbr1"
        review = video and self.use_proxies.isChecked()
        mode_gpu = self.gpu_export.currentData()
        st = {"gpu_export": mode_gpu == "on" and bool(hw) and video, "gpu_mode": mode_gpu,
              "use_proxies": review, "encoder_mode": "auto" if auto else "explicit",
              "preview_file": self.preview_file if not review and self.use_previews.isChecked() and self.use_previews.isEnabled() else "",
              "out": self.out_path, "format": fmt, "size": self._size(), "fps": self._fps(), "range": self._range(),
              "crf": 19, "preset": "medium", "hw": hw or "", "video": video, "audio": sound,
              "abitrate": self.abitrate.currentData(), "arate": self.arate.currentData(),
              "channels": self.channels.currentData(), "captions": self.captions.currentData(),
              "loudnorm": self.loud_value(), "qc": self.qc.isChecked(), "scaling": self.scaling.currentData(),
              "crop": tuple(self.crop), "mrq": self.mrq.isChecked(), "alpha_only": self.alpha_only.isChecked(),
              "interp": self.interp.currentData(), "import": self.import_into.isChecked(),
              "metadata": dict(self.metadata), "comments": self.comments.text().strip(),
              "effects": self.effects(), "seq_name": self.pr.seq_name}
        caption_mode = st["captions"]
        key = self.caption_track.currentData()
        st["caption_track"] = key if caption_mode == "burn" else None
        st["caption_files"] = []
        if caption_mode != "none" and self.split_srt.isChecked():
            st["caption_files"] = [[k, suffix.text().strip()] for k, (check, suffix) in self.caption_rows.items()
                                   if check.isChecked()]
        elif caption_mode == "sidecar":
            st["caption_files"] = [[key, ""]]
        st["srt"] = bool(st["caption_files"])
        if fmt in es.BITRATE_FORMATS:
            st["rate"] = (mode, float(self.target_val.value()), float(self.maxrate_val.value()))
            if not self.profile_match.isChecked():
                st["profile"] = self.profile.currentText()
            if fmt == "mp4_h264" and not self.level_match.isChecked():
                st["level"] = self.level.currentText()
            if self.key_on.isChecked():
                st["keyint"] = int(self.key_dist.value())
        if fmt == "mp4_hevc" and video and self.gpu_depth.currentData() != 8:
            transfer = self.gpu_depth.currentData()
            st.update(bit_depth=10, profile="main10", pix_fmt="p010le", hdr=transfer if transfer > 10 else 0)
        if fmt == "mov_prores":
            st["prores"] = self.codec.currentData()
        if fmt in ("wav", "mov_prores"):
            st["bits"] = self.bits.currentData()
        if self.set_tc.isChecked() and fmt in ("mp4_h264", "mp4_hevc", "mov_prores"):
            try:
                self.pr.clock.parse_label(self.start_tc.text())
                st["start_tc"] = self.start_tc.text().strip()
            except ValueError:
                pass
        return st

    # ------------------------------------------------------------------ presets
    def preset_values(self, with_effects: bool = True) -> dict:
        st = self.collect()
        keys = ("rate", "profile", "level", "keyint", "abitrate", "arate", "channels", "bits", "prores", "hw", "encoder_mode",
                "captions", "scaling", "mrq", "interp", "gpu_export", "gpu_mode", "bit_depth", "hdr")
        vals = {k: st[k] for k in keys if k in st}
        vals["size"] = None if self.size_match.isChecked() else list(st["size"])
        vals["fps"] = None if self.fps_match.isChecked() else st["fps"]
        vals["video"], vals["audio"] = self.video.isChecked(), self.audio.isChecked()
        vals["loudnorm"] = st["loudnorm"]
        if with_effects:
            vals["effects"] = st["effects"]
        return vals

    def _fill_presets(self, select: str = ""):
        fmt = self.fmt.currentData()
        self.preset.blockSignals(True)
        self.preset.clear()
        if self.custom:
            self.preset.addItem("Custom", ("custom", None))
        for n, vals in es.builtin_presets(fmt):
            self.preset.addItem(n, ("builtin", vals))
        for i, p in enumerate(self.user_presets):
            if p["format"] == fmt:
                self.preset.addItem(p["name"], ("user", i))
        if select:
            i = self.preset.findText(select)
            self.preset.setCurrentIndex(max(0, i))
        self.preset.blockSignals(False)
        self.delete_btn.setEnabled((self.preset.currentData() or ("",))[0] == "user")

    def _preset_chosen(self, i: int):
        kind, data = self.preset.itemData(i) or ("custom", None)
        if kind == "builtin":
            self.apply_values(data)
        elif kind == "user":
            self.apply_values(self.user_presets[data]["values"])
        else:
            return
        name = self.preset.itemText(i)
        self.custom = False
        self._fill_presets(name)
        self._update()

    def apply_values(self, vals: dict):
        """Set the controls from a preset. Missing keys keep their current value."""
        self._loading = True
        try:
            fmt = self.fmt.currentData()
            if "size" in vals:
                size = vals["size"]
                self.size_match.setChecked(size is None)
                if size:
                    self.chain.setChecked(False)
                    self._custom_size = tuple(size)
                    self.width_.setValue(size[0])
                    self.height_.setValue(size[1])
                    self.chain.setChecked(True)
            if "fps" in vals:
                self.fps_match.setChecked(vals["fps"] is None)
                if vals["fps"]:
                    self._custom_fps = float(vals["fps"])
                    self._show_rate(self._custom_fps)
            rate = vals.get("rate")
            if rate and fmt in es.BITRATE_FORMATS:
                mode, t, m = rate
                if t == "adaptive":
                    W, H = self._size()
                    t, m = es.adaptive_rate(W, H, self._fps())
                self.rate_mode.setCurrentIndex(max(0, self.rate_mode.findData(mode)))
                self.target_val.setValue(float(t))
                self.maxrate_val.setValue(float(m))
            if "profile" in vals:
                self.profile_match.setChecked(not vals["profile"])
                if vals["profile"]:
                    self.profile.setCurrentText(str(vals["profile"]))
            if "level" in vals:
                self.level_match.setChecked(not vals["level"])
                if vals["level"]:
                    self.level.setCurrentText(str(vals["level"]))
            if "keyint" in vals:
                self.key_on.setChecked(bool(vals["keyint"]))
                if vals["keyint"]:
                    self.key_dist.setValue(int(vals["keyint"]))
            for key, combo in (("abitrate", self.abitrate), ("arate", self.arate), ("channels", self.channels),
                               ("bits", self.bits), ("prores", self.codec), ("captions", self.captions),
                               ("scaling", self.scaling), ("interp", self.interp), ("hw", self.hw)):
                if key in vals:
                    i = combo.findData(vals[key])
                    if key == "hw":
                        if vals.get("encoder_mode") == "auto":
                            i = 0
                        elif vals[key]:
                            name = str(vals[key])
                            i = combo.findData("exact:" + (name if fu.LINUX else name.replace("hevc_", "h264_")))
                            if i < 0:
                                combo.addItem("Hardware Encoding (Unavailable)", "exact:"+str(vals[key]))
                                i = combo.count()-1
                        else:
                            i = combo.findText("Software Encoding")
                    if i >= 0:
                        combo.setCurrentIndex(i)
            if "gpu_export" in vals or "gpu_mode" in vals:
                key = vals.get("gpu_mode", "on" if vals.get("gpu_export") else "off")
                self.gpu_export.setCurrentIndex(max(0, self.gpu_export.findData(key)))
            depth = vals.get("hdr") or vals.get("bit_depth", 8)
            self.gpu_depth.setCurrentIndex(max(0, self.gpu_depth.findData(depth)))
            if "mrq" in vals:
                self.mrq.setChecked(bool(vals["mrq"]))
            if "video" in vals:
                self.video.setChecked(bool(vals["video"]))
            if "audio" in vals:
                self.audio.setChecked(bool(vals["audio"]))
            if "loudnorm" in vals:
                self.loud.setChecked(vals["loudnorm"] is not False and vals["loudnorm"] is not None)
                if self.loud.isChecked():
                    self.loud_std.setCurrentIndex(0)
                    self.loud_target.setValue(float(vals["loudnorm"]))
            if "effects" in vals:
                self._set_effects(vals["effects"])
        finally:
            self._loading = False
        self._enable()

    def _set_effects(self, fx: dict):
        track = es.reference_track(fx)
        if track is not None:
            self.reference.setCurrentIndex(self.reference.findData(track))
        def put(sec, d, setters):
            self.fx[sec].check.setChecked(bool(d.get("on")))
            for key, fn in setters:
                if key in d:
                    fn(d[key])
        put("lut", fx.get("lut") or {}, [("path", self.lut_path.setText), ("intensity", self.lut_intensity.setValue)])
        put("image", fx.get("image") or {}, [("path", self.img_path.setText), ("position", self.img_pos.setCurrentText),
                                              ("offset", lambda o: (self.img_dx.setValue(o[0]), self.img_dy.setValue(o[1]))),
                                              ("size", self.img_size.setValue), ("opacity", self.img_opacity.setValue)])
        put("name", fx.get("name") or {}, [("prefix", self.name_prefix.setText), ("suffix", self.name_suffix.setText),
                                            ("format", lambda k: self.name_format.setCurrentIndex(
                                                max(0, self.name_format.findData(k)))),
                                            ("position", self.name_pos.setCurrentText),
                                            ("offset", lambda o: (self.name_dx.setValue(o[0]), self.name_dy.setValue(o[1]))),
                                            ("size", self.name_size.setValue), ("opacity", self.name_opacity.setValue)])
        put("timecode", fx.get("timecode") or {}, [("source", lambda k: self.tc_source.setCurrentIndex(
                                                       max(0, self.tc_source.findData(k)))),
                                                   ("prefix", self.tc_prefix.setText), ("position", self.tc_pos.setCurrentText),
                                                   ("offset", lambda o: (self.tc_dx.setValue(o[0]), self.tc_dy.setValue(o[1]))),
                                                   ("size", self.tc_size.setValue), ("opacity", self.tc_opacity.setValue)])
        put("limiter", fx.get("limiter") or {}, [("min", self.lim_min.setValue), ("max", self.lim_max.setValue),
                                                 ("method", self.lim_method.setCurrentText)])

    def save_preset(self, name: str, with_effects: bool = True) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("Enter a preset name")
        fmt = self.fmt.currentData()
        entry = {"name": name, "format": fmt, "values": self.preset_values(with_effects)}
        self.user_presets = [p for p in self.user_presets if not (p["name"] == name and p["format"] == fmt)]
        self.user_presets.append(entry)
        es.save_user_presets(self.store, self.user_presets)
        self.custom = False
        self._fill_presets(name)
        return entry

    def import_preset(self, path: str) -> dict:
        data = es.read_preset_file(path)
        self.user_presets = [p for p in self.user_presets
                             if not (p["name"] == data["name"] and p["format"] == data["format"])]
        self.user_presets.append({"name": data["name"], "format": data["format"], "values": data["values"]})
        es.save_user_presets(self.store, self.user_presets)
        if data["format"] != self.fmt.currentData():
            self.fmt.setCurrentIndex(self.fmt.findData(data["format"]))
        self.apply_values(data["values"])
        self.custom = False
        self._fill_presets(data["name"])
        self._update()
        return data

    def delete_preset(self, confirm: bool = True) -> bool:
        kind, i = self.preset.currentData() or ("", None)
        if kind != "user":
            return False
        name = self.user_presets[i]["name"]
        if confirm and QMessageBox.question(self, "Delete Preset", f"Delete the preset “{name}”?") \
                != QMessageBox.StandardButton.Yes:
            return False
        del self.user_presets[i]
        es.save_user_presets(self.store, self.user_presets)
        self.custom = False
        self._fill_presets()
        self._preset_chosen(self.preset.currentIndex())
        return True

    def _save_preset_clicked(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Choose Name")
        f = QFormLayout(dlg)
        name = QLineEdit(self.preset.currentText() if self.preset.currentText() != "Custom" else "")
        f.addRow("Preset Name:", name)
        fxb = QCheckBox("Save Effect Settings")
        fxb.setChecked(True)
        f.addRow(fxb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted and name.text().strip():
            self.save_preset(name.text(), fxb.isChecked())
        dlg.deleteLater()

    def _import_preset_clicked(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import Preset", "", "Export Preset (*.json)")
        if p:
            try:
                self.import_preset(p)
            except (OSError, ValueError) as ex:
                QMessageBox.warning(self, "Import Preset", f"This file is not an export preset.\n{ex}")

    def _delete_preset_clicked(self):
        self.delete_preset(True)

    # ------------------------------------------------------------------ reactions
    def _changed(self, *_):
        if self._loading:
            return
        if not self.custom:
            self.custom = True
            self._fill_presets("Custom")
        self._enable()
        self._update()

    def _fill_encoders(self, codec):
        current = self.hw.currentText()
        encs = [e for e in fu.available_encoders() if e.startswith(codec + "_")]
        blocked = self.hw.blockSignals(True)
        try:
            self.hw.clear()
            self.hw.addItem("Auto", encs[0] if encs else "")
            for encoder in encs:
                self.hw.addItem("Hardware Encoding (" + encoder.split("_")[-1].upper() + ")", "exact:"+encoder)
            self.hw.addItem("Software Encoding", "")
            if current:
                self.hw.setCurrentText(current)
        finally:
            self.hw.blockSignals(blocked)

    def _format_changed(self, *_):
        fmt = self.fmt.currentData()
        ext = fu.FORMATS[fmt][1]
        self.out_path = os.path.splitext(self.out_path)[0] + ext
        self._loading = True
        try:
            if fu.LINUX:
                self._fill_encoders("hevc" if fmt == "mp4_hevc" else "h264")
            self.profile.clear()
            for n in (["Main"] if fmt == "mp4_hevc" else es.H264_PROFILES):
                self.profile.addItem(n)
            self.profile.setCurrentText("Main" if fmt == "mp4_hevc" else "High")
            self.audio_format.clear()
            self.audio_codec.clear()
            if fmt in es.BITRATE_FORMATS:
                self.audio_format.addItem("AAC")
                self.audio_codec.addItem("AAC")
            elif fmt == "mp3":
                self.audio_format.addItem("MPEG")
                self.audio_codec.addItem("MPEG-1, Layer 3")
            else:
                self.audio_format.addItem("Uncompressed")
                self.audio_codec.addItem("Uncompressed")
            if fmt == "mp3":
                self.arate.setCurrentIndex(max(0, self.arate.findData(44100 if self.arate.currentData() == 32000
                                                                       else self.arate.currentData())))
        finally:
            self._loading = False
        self.custom = False
        presets = es.builtin_presets(fmt)
        self._fill_presets(presets[0][0] if presets else "")
        if presets:
            self.apply_values(presets[0][1])
        self._enable()
        self._update()

    def _enable(self):
        self.reference.setEnabled(self.name_format.currentData() in ("file", "camera")
                                  or self.tc_source.currentData() == "source")
        mode = self.captions.currentData()
        split = self.split_srt.isChecked() and mode != "none"
        self.split_srt.setEnabled(mode != "none")
        self.caption_track.setEnabled(mode == "burn" or (mode == "sidecar" and not split))
        for check, suffix in self.caption_rows.values():
            check.setVisible(split)
            suffix.setVisible(split)
            suffix.setEnabled(check.isChecked())
        fmt = self.fmt.currentData()
        vid = fmt in es.VIDEO_FORMATS
        br = fmt in es.BITRATE_FORMATS
        matched = self.match_seq.isChecked()
        for w in (self.fmt, self.preset, self.pages, self.tabs):
            w.setEnabled(not matched)
        self.video.setEnabled(vid and fmt != "gif" and not matched)
        self.audio.setEnabled(fmt in ("mp4_h264", "mp4_hevc", "mov_prores") and not matched)
        if fmt == "gif":
            self.video.setChecked(True)
        for sec in (self.basic_video,):
            sec.setVisible(vid)
        self.no_video.setVisible(not vid)
        for sec in (self.enc_section, self.bitrate_section, self.adv_section):
            sec.setVisible(br)
        f = self.basic_video.form
        f.setRowVisible(self.codec, fmt == "mov_prores")
        f.setRowVisible(6, br)                       # Profile
        f.setRowVisible(7, fmt == "mp4_h264")       # Level
        self._sync_match()
        self.width_.setEnabled(not self.size_match.isChecked())
        self.height_.setEnabled(not self.size_match.isChecked())
        self.chain.setEnabled(not self.size_match.isChecked())
        self.fps.setEnabled(not self.fps_match.isChecked() and fmt != "gif")
        self.profile.setEnabled(not self.profile_match.isChecked())
        self.level.setEnabled(not self.level_match.isChecked())
        hwsel = bool(self.hw.currentData())
        self.gpu_export.setEnabled(br and hwsel and self.video.isChecked())
        if fu.LINUX:
            self.gpu_export.setEnabled(vid and self.video.isChecked())
        self.enc_section.form.setRowVisible(self.gpu_depth, fmt == "mp4_hevc" and not fu.LINUX)
        self.gpu_depth.setEnabled(self.video.isChecked() and hwsel and self.gpu_export.currentData() != "off")
        if fmt == "mp4_hevc" and self.gpu_depth.currentData() != 8:
            self.profile.setEnabled(False)
        i2 = self.rate_mode.findData("vbr2")
        item = self.rate_mode.model().item(i2)
        if item is not None:
            item.setEnabled(not hwsel)
        if hwsel and self.rate_mode.currentData() == "vbr2":
            self.rate_mode.setCurrentIndex(self.rate_mode.findData("vbr1"))
        cbr = self.rate_mode.currentData() == "cbr"
        self.bitrate_section.form.setRowVisible(2, not cbr)
        sound = fmt in es.AUDIO_ONLY or (fmt != "gif" and self.audio.isChecked())
        for sec in (self.afmt_section, self.basic_audio):
            sec.setVisible(fmt != "gif")
            sec.setEnabled(sound)
        self.basic_audio.form.setRowVisible(self.bits, fmt in ("wav", "mov_prores"))
        self.abit_section.setVisible(fmt in es.BITRATE_FORMATS or fmt == "mp3")
        self.abit_section.setEnabled(sound)
        self.no_audio.setVisible(fmt == "gif")
        self.mux_section.setVisible(br)
        self.no_mux.setVisible(not br)
        self.fx["loudness"].setEnabled(sound)
        for k in ("lut", "image", "name", "timecode", "limiter"):
            self.fx[k].setEnabled(vid and self.video.isChecked())
        self.alpha_only.setEnabled(vid and self.video.isChecked())
        self.set_tc.setEnabled(fmt in ("mp4_h264", "mp4_hevc", "mov_prores") and self.video.isChecked())
        self.qc.setEnabled(True)

    def _target_changed(self, v):
        self.target.blockSignals(True)
        self.target.setValue(int(round(v)))
        self.target.blockSignals(False)
        if self.maxrate_val.value() < v:
            self.maxrate_val.setValue(v)
        self._changed()

    def _max_changed(self, v):
        self.maxrate.blockSignals(True)
        self.maxrate.setValue(int(round(v)))
        self.maxrate.blockSignals(False)
        if self.target_val.value() > v:
            self.target_val.setValue(v)
        self._changed()

    def _show_rate(self, rate):
        for i in range(self.fps.count()):
            if exact_rate(self.fps.itemData(i)) == exact_rate(rate):
                self.fps.setCurrentIndex(i)
                return
        self.fps.addItem(_rate_text(rate), rate)
        self.fps.setCurrentIndex(self.fps.count() - 1)

    def _sync_match(self):
        # Leave the last matched values in place on first unlock. Only a
        # deliberate edit or an explicit preset can override them later.
        loading = self._loading
        self._loading = True
        try:
            size = self._size() if self.size_match.isChecked() else self._custom_size
            if size:
                self.width_.setValue(size[0])
                self.height_.setValue(size[1])
            rate = self._fps() if self.fps_match.isChecked() else self._custom_fps
            if rate:
                self._show_rate(rate)
        finally:
            self._loading = loading

    def _fps_edited(self, *_):
        if not self._loading and not self.fps_match.isChecked():
            self._custom_fps = self.fps.currentData()
            self._changed()

    def _size_edited(self, which: str):
        if self._loading:
            return
        if self.chain.isChecked():
            ar = self.pr.width / max(1, self.pr.height)
            self._loading = True
            try:
                if which == "w":
                    self.height_.setValue(round(self.width_.value() / ar))
                else:
                    self.width_.setValue(round(self.height_.value() * ar))
            finally:
                self._loading = False
        if not self.size_match.isChecked():
            self._custom_size = self.width_.value(), self.height_.value()
        self._changed()

    def _match_source(self):
        self._loading = True
        try:
            self.size_match.setChecked(True)
            self.fps_match.setChecked(True)
            self.profile_match.setChecked(True)
            self.level_match.setChecked(True)
        finally:
            self._loading = False
        self._changed()

    def _match_sequence(self, on: bool):
        if on:
            self.fmt.setCurrentIndex(self.fmt.findData("mp4_h264"))
            self._preset_chosen(max(0, self.preset.findText("Match Source - High bitrate")))
            self._loading = True
            try:
                self.size_match.setChecked(True)
                self.fps_match.setChecked(True)
                self.video.setChecked(True)
                self.audio.setChecked(True)
            finally:
                self._loading = False
        self._enable()
        self._update()

    def _loud_std_changed(self, *_):
        target = self.loud_std.currentData()
        self.loud_target.setEnabled(target is None)
        if target is not None:
            self.loud_target.setValue(target)
        self._changed()

    def _scaling_changed(self, *_):
        self._changed()

    def _pick_file(self, edit: QLineEdit, filt: str):
        p, _ = QFileDialog.getOpenFileName(self, "Choose File", edit.text(), filt)
        if p:
            edit.setText(p)

    def _metadata_clicked(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Metadata Export")
        f = QFormLayout(dlg)
        fields = {}
        for key, label in (("title", "Title"), ("artist", "Creator"), ("description", "Description"),
                           ("copyright", "Copyright")):
            e = QLineEdit(self.metadata.get(key, ""))
            f.addRow(label + ":", e)
            fields[key] = e
        note = QLabel("Written into the file's metadata (MP4, QuickTime, MP3, WAV).")
        note.setStyleSheet("color: #9a9a9a;")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.metadata = {k: e.text().strip() for k, e in fields.items() if e.text().strip()}
            self._update()
        dlg.deleteLater()

    # ---- crop
    def _set_crop(self, crop):
        self.crop = tuple(int(x) for x in crop)
        for s, x in zip(self.crop_spins, self.crop):
            s.blockSignals(True)
            s.setValue(x)
            s.blockSignals(False)
        self._changed()
        self._refresh()

    def _crop_from_spins(self, *_):
        l, t, r, b = (s.value() for s in self.crop_spins)
        W, H = self.pr.width, self.pr.height
        l, r = min(l, W - 16), min(r, max(0, W - 16 - l))
        t, b = min(t, H - 16), min(b, max(0, H - 16 - t))
        self._set_crop((l, t, r, b))

    def _apply_proportions(self, *_):
        ratio = self.proportions.currentData()
        if not ratio:
            return
        W, H = self.pr.width, self.pr.height
        if W / H > ratio:
            cw = int(round(H * ratio))
            m = (W - cw) // 2
            self._set_crop((m, 0, W - cw - m, 0))
        else:
            ch = int(round(W / ratio))
            m = (H - ch) // 2
            self._set_crop((0, m, 0, H - ch - m))

    # ---- time
    def _seek(self, t: float):
        self.t = max(0.0, min(t, max(0.0, self.pr.duration() - 1e-3)))
        self._refresh()

    def _ruler_range(self, a: float, b: float):
        self.custom_range = (a, b)
        if self.range.currentData() != "custom":
            self.range.blockSignals(True)
            self.range.setCurrentIndex(self.range.findData("custom"))
            self.range.blockSignals(False)
        self._update()

    def _set_in(self):
        self._ruler_range(min(self.t, self._range()[1] - 1e-3), self._range()[1])

    def _set_out(self):
        a = self._range()[0]
        self._ruler_range(a, max(self.t, a + 1e-3))

    def _range_changed(self, *_):
        if self.range.currentData() != "custom":
            self.custom_range = self._range()
        self._update()

    def _view_changed(self, i: int):
        self.tools.setCurrentIndex(i)
        self._refresh()

    def _zoom_changed(self, *_):
        self.preview.zoom = self.zoom.currentData()
        self.preview.update()

    def _browse(self):
        fmt = self.fmt.currentData()
        ext = fu.FORMATS[fmt][1]
        p, _ = QFileDialog.getSaveFileName(self, "Save As", self.out_path, f"*{ext}")
        if p:
            self.set_output(p)

    def set_output(self, path: str):
        ext = fu.FORMATS[self.fmt.currentData()][1]
        if not path.lower().endswith(ext):
            path = os.path.splitext(path)[0] + ext
        self.out_path = path
        self._update()

    def output(self) -> str:
        return self.out_path

    # ------------------------------------------------------------------ summary + preview
    def summary_text(self) -> str:
        return self._summary_lines[0] + "\n" + self._summary_lines[1]

    def _update(self, *_):
        if not hasattr(self, "est_label"):
            return
        st = self.collect()
        fmt = st["format"]
        a, b = st["range"]
        dur = max(0.0, b - a)
        W, H = st["size"]
        fps = exact_rate(st["fps"])
        clk = self.pr.clock
        from ..export_previews import reason
        self.use_proxies.setEnabled(st["video"])
        why = reason(self.pr, st, (W,H))
        self.use_previews.setEnabled(bool(self.preview_file and st.get("video") and not why))
        self.use_previews.setToolTip(why or "Use matching full-size frames from Sequence > Render Export Previews.")
        self.out_link.setText(f'<a href="out" style="color:{BLUE}; text-decoration:none;">'
                              f'{os.path.basename(self.out_path)}</a>')
        self.out_link.setToolTip(self.out_path)
        from ..video_format import enabled, par
        ratio = str(par(self.pr)) if enabled(self.pr) else "1.0"
        fields = self.pr.settings.get("fields","Progressive") if enabled(self.pr) else "Progressive"
        out = [self.out_path]
        video, sound = st["video"], st["audio"]
        if video:
            enc = ""
            if fmt in es.BITRATE_FORMATS:
                enc = ", Hardware Encoding" if st["hw"] else ", Software Encoding"
                if st.get("encoder_mode") == "auto":
                    enc += " (Auto)"
                if (fu.LINUX or st.get("hw")) and st.get("gpu_mode") != "off":
                    enc += ", GPU Rendering " + self.gpu_export.currentText()
                if st.get("bit_depth") == 10:
                    enc += ", " + self.gpu_depth.currentText()
            shown = (min(W, 640), int(H * min(W, 640) / max(1, W))) if fmt == "gif" else (W, H)
            out.append(f"{shown[0]}x{shown[1]} ({ratio}), {_rate_text(15 if fmt == 'gif' else fps)} fps, {fields}{enc}, "
                       f"{clk.show(dur, duration=True)}")
            if fmt in es.BITRATE_FORMATS:
                mode, t, m = st["rate"]
                name = dict(es.BITRATE_MODES)[mode]
                out.append(f"{name}, Target {t:.2f} Mbps" + ("" if mode == "cbr" else f", Max {m:.2f} Mbps"))
            elif fmt == "mov_prores":
                out.append(es.PRORES[st["prores"]])
        else:
            out.append("No video")
        if sound:
            ch = {1: "Mono", 6: "5.1"}.get(st["channels"], "Stereo")
            khz = f"{st['arate'] / 1000:g} kHz"
            if fmt in es.BITRATE_FORMATS:
                out.append(f"AAC, {st['abitrate']} kbps, {khz}, {ch}")
            elif fmt == "mp3":
                out.append(f"MP3, {st['abitrate']} kbps, {khz}, {ch}")
            else:
                out.append(f"Uncompressed, {st.get('bits', 16)} bit, {khz}, {ch}")
        else:
            out.append("No audio")
        src = [f"Sequence, {self.pr.seq_name}",
               f"{self.pr.width}x{self.pr.height} ({ratio}), {_rate_text(self.pr.rate)} fps, {fields}, "
               f"{clk.show(self.pr.duration(), duration=True)}",
               f"{int(self.pr.settings.get('sample_rate', 48000))} Hz, Stereo"]
        if st["use_proxies"]:
            out.append("Proxy Review · Original audio" if st["audio"] else "Proxy Review · No audio")
        self._summary_lines = ("Output: " + "\n".join(out), "Source: " + "\n".join(src))
        def esc(s):
            # Break long Windows paths in the view only. Copy/queue uses the original.
            return (s.replace("&", "&amp;").replace("<", "&lt;")
                    .replace(chr(92), chr(92)+chr(8203)).replace("/", "/"+chr(8203)))

        def block(title, lines):
            return (f"<table cellspacing=0 cellpadding=0><tr><td valign=top style='padding-right:6px'>"
                    f"<b style='color:#d8d8d8'>{title}</b></td><td>{'<br>'.join(esc(x) for x in lines)}</td></tr></table>")
        self.summary.setText(block("Output:", out) + block("Source:", src))
        if fmt in es.BITRATE_FORMATS and video:
            size = es.estimate_bytes(st, dur)
        elif fmt in es.BITRATE_FORMATS:
            size = int(st["abitrate"] * 1000 / 8 * dur)
        else:
            size = fu.estimate_size(fmt, W, H, fps, dur, 19, st["abitrate"] if sound else 0)
            if fmt in ("wav", "mov_prores") and sound and st.get("bits") == 24:
                size += int(st["arate"] * (st["channels"] or 2) * dur)
        self.estimated = size
        self.est_label.setText(f"Estimated File Size: {es.size_text(size)}")
        self.dur_label.setText(clk.show(dur, duration=True))
        self.ruler.set_state(a, b, self.t)
        self._refresh()

    def _refresh(self):
        self.tc.setText(self.pr.clock.show(self.t))
        self.ruler.set_state(*self._range(), self.t)
        if self._quick:
            return
        self._fit_settings()
        self._timer.start()

    def _render_preview(self):
        """Render the frame at the playhead: the sequence (Source) or the encoded picture (Output)."""
        from .export import FramePlan
        if self.pr.duration() <= 0:
            return
        source = self.view_tabs.currentIndex() == 0
        st = self.collect()
        pr = self.view_pr
        proxy = bool(not source and st["use_proxies"])
        if self.rend.use_proxy != proxy:
            self.rend.clear()
            self.rend.use_proxy = proxy
        try:
            if source:
                k = min(1.0, 960 / max(1, pr.width))
                img, _ = self.rend.render(pr, self.t, max(2, int(pr.width * k)), max(2, int(pr.height * k)))
                self.preview.img = img.copy()
                self.preview.src_size = (pr.width, pr.height)
                self.preview.crop = self.crop if self.crop_tool.isChecked() else None
            else:
                W, H = st["size"]
                k = 1.0 if es.reference_track(st["effects"]) is not None else min(1.0, 960 / max(W, H))
                w, h = max(2, int(W * k)), max(2, int(H * k))
                if es.reference_track(st["effects"]) == "":
                    self.preview.img = QImage()
                    self.preview.update()
                    return
                plan = FramePlan(pr, st if k == 1 else dict(st, mrq=False), w, h)
                arr = plan.picture(self.rend, self.t)
                from .export import _qimage
                self.preview.img = _qimage(arr).copy()
                self.preview.crop = None
        except Exception:
            return
        self.preview.update()

    # ------------------------------------------------------------------ actions
    def report(self):
        from .delivery import PreflightDialog
        report = PreflightDialog(self)
        report.exec()
        report.deleteLater()

    def _ask_conflict(self, paths: list[str], suggestion: str) -> str:
        """rename / choose / replace / cancel. Tests replace this method."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("File Already Exists")
        box.setText(f"Sequence “{self.pr.seq_name}” would replace:\n\n" + "\n".join(paths))
        box.setInformativeText(f"Save as {os.path.basename(suggestion)} instead?")
        use = box.addButton(f"Use {os.path.basename(suggestion)}", QMessageBox.ButtonRole.AcceptRole)
        choose = box.addButton("Choose Another…", QMessageBox.ButtonRole.ActionRole)
        rep = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(use)
        box.exec()
        hit = box.clickedButton()
        if hit is use:
            return "rename"
        if hit is choose:
            return "choose"
        if hit is rep:
            ok = QMessageBox.question(self, "Replace", f"Replace {len(paths)} existing file(s)? "
                                      "The old file stays until the new one is complete.")
            return "replace" if ok == QMessageBox.StandardButton.Yes else "cancel"
        return "cancel"

    def _resolve(self, st: dict) -> dict | None:
        """P-33A: never write over a source file; ask before replacing an existing output (video or .srt)."""
        for _ in range(5):
            out = st["out"]
            if os.path.abspath(out).casefold() in es.source_paths(self.pr):
                QMessageBox.warning(self, "Export", "This file is used by the project as source media.\n"
                                    "Choose another name.")
                return None
            try:
                planned = es.caption_plan(self.pr, st)
                sidecar = es.caption_suffixes(st) if planned else False
            except ValueError as exc:
                QMessageBox.warning(self, "Captions", str(exc))
                return None
            hits = es.conflicts(out, sidecar, self.reserved)
            if not hits:
                return st
            free = es.next_free(out, sidecar, self.reserved)
            choice = self._ask_conflict(hits, free)
            if choice == "rename":
                st["out"] = free
                self.set_output(free)
                return st
            if choice == "replace":
                if any(os.path.abspath(h).casefold() in {os.path.abspath(r).casefold() for r in self.reserved}
                       for h in hits):
                    QMessageBox.warning(self, "Export", "Another export in the queue writes this file.")
                    return None
                st["replace"] = True
                return st
            if choice == "choose":
                ext = fu.FORMATS[st["format"]][1]
                p, _ = QFileDialog.getSaveFileName(self, "Save As", free, f"*{ext}")
                if not p:
                    return None
                self.set_output(p)
                st["out"] = self.out_path
                continue
            return None
        return None

    def _final_settings(self) -> dict | None:
        issues = [x for x in self.warnings if not x.startswith("Media Offline")]
        if issues and QMessageBox.question(self, "Preflight", "\n".join(issues[:10]) + "\n\nExport anyway?") \
                != QMessageBox.StandardButton.Yes:
            return None
        st = self.collect()
        if st.get("bit_depth") == 10 and (not st.get("hw") or st.get("gpu_mode") == "off"):
            QMessageBox.warning(self, "HEVC", "Choose hardware encoding and GPU Rendering for Main10.")
            return None
        if es.reference_track(st["effects"]) is not None and not self.reference.currentData():
            QMessageBox.warning(self, "Source Overlay", "Select a reference video track.")
            return None
        if st["use_proxies"]:
            from .media_links import review_sources
            try:
                _,lines = review_sources(self.pr)
            except Exception as exc:
                QMessageBox.warning(self,"Proxy Review",str(exc))
                return None
            note = "Original audio only." if st["audio"] else "Audio disabled."
            box = QMessageBox(QMessageBox.Icon.Information,"Proxy Review",
                              note+" Check Details for picture sources. Continue?",
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,self)
            box.setDetailedText("\n".join(lines))
            if box.exec()!=QMessageBox.StandardButton.Yes:
                return None
        if st.get("channels") == 6 and st["format"] == "mp3":
            QMessageBox.warning(self, "Export", "MP3 supports mono or stereo only.")
            return None
        if not st["out"].strip():
            return None
        a, b = st["range"]
        if b - a <= 0:
            return None
        os.makedirs(os.path.dirname(os.path.abspath(st["out"])) or ".", exist_ok=True)
        resolved = self._resolve(st)
        if resolved and self.split_srt.isChecked() and resolved["caption_files"]:
            paths = es.sidecars(resolved["out"], es.caption_suffixes(resolved))
            if QMessageBox.question(self, "Review Caption Files", "Export these files?\n" +
                                    "\n".join([resolved["out"], *paths])) != QMessageBox.StandardButton.Yes:
                return None
        return resolved

    def _go(self):
        """Queue."""
        st = self._final_settings()
        if st is None:
            return
        self.queued.emit(st)
        self.accept()

    def _export(self):
        """Export now."""
        st = self._final_settings()
        if st is None:
            return
        self.export_now.emit(st)
        self.accept()

    def done(self, r):
        self._timer.stop()
        self.rend.clear()
        super().done(r)


class EncodingDialog(QDialog):
    """Premiere's "Encoding <sequence>" progress window for the Export button (modal, with Cancel)."""

    def __init__(self, job, title: str, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QProgressBar
        self.setWindowTitle(f"Encoding {title}")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.job = job
        self.result = (False, "")
        v = QVBoxLayout(self)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        v.addWidget(self.bar)
        self.info = QLabel("Starting…")
        self.info.setObjectName("Dim")
        v.addWidget(self.info)
        h = QHBoxLayout()
        h.addStretch(1)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self._cancel)
        h.addWidget(self.cancel_btn)
        v.addLayout(h)
        job.progress.connect(lambda f, t: (self.bar.setValue(int(f * 1000)), self.info.setText(t)))
        job.done.connect(self._done)

    def _cancel(self):
        self.cancel_btn.setEnabled(False)
        self.info.setText("Cancelling…")
        self.job.cancel()

    def _done(self, ok, msg):
        self.result = (ok, msg)
        self.job.wait(5000)
        self.accept()

    def run(self):
        self.job.start()
        self.exec()
        return self.result

    def reject(self):
        self._cancel()           # Esc / close = Cancel; the window closes when the job stops
