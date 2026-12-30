"""Source Monitor và Program Monitor."""
from __future__ import annotations

import math
import os
import time

from PyQt6.QtCore import QEvent, QElapsedTimer, QMimeData, QPointF, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QImage, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
                             QStyle, QStyledItemDelegate, QStyleOptionComboBox, QStylePainter)

from .. import theme, avc_seek
from .monitor_controls import AdaptivePlayback, DroppedFrames, Scrubber, Timecode, Transport, range_duration
from .guides import AddGuideDialog, Guides
from ..recent import settings
from ..model import MediaInfo
from ..render import CvReader, PipeReader, np_to_qimage
from ..monitor_seek import LatestSeek, Target

SCRUB_SETTLE_MS = 200       # Source monitor: no new frame asked for this long = scrubbing stopped (see seekproxy.py)
SEEK_PROXY_DELAY_MS = 3000  # a clip open this long gets its seek proxy (not at once: making it locks the file)
from ..timecode import source_clock
from ..timeline import MEDIA_MIME, WAVE_RATE, peak_columns, wave_display


def _safe_margins(p, r):
    p.save()
    p.setPen(QPen(QColor(232, 232, 232, 165), 1))
    for k in (0.05, 0.1):
        box = r.adjusted(r.width()*k, r.height()*k, -r.width()*k, -r.height()*k)
        p.drawRect(box)
        for y in (box.top(), box.bottom()):
            p.drawLine(QPointF(r.center().x(), y-3), QPointF(r.center().x(), y+3))
        for x in (box.left(), box.right()):
            p.drawLine(QPointF(x-3, r.center().y()), QPointF(x+3, r.center().y()))
    c = r.center()
    p.drawLine(c - QPointF(8, 0), c + QPointF(8, 0))
    p.drawLine(c - QPointF(0, 8), c + QPointF(0, 8))
    p.restore()


def _tbtn(icon=None, tip="", parent=None):
    b = QToolButton(parent)
    big = icon == "play"
    b.setIcon(theme.icon(icon, 22 if big else 18, "#d0d0d0" if big else "#b4b4b4"))
    b.setIconSize(QSize(22, 22) if big else QSize(18, 18))
    b.setToolTip(tip)
    b.setFixedSize(34 if big else 30, 30)
    return b


def _info_row(timecode, *controls):
    """Timecode row under a monitor: widgets / None = stretch."""
    timecode.setStyleSheet("QLabel#Timecode { font-size: 14px; }")
    row = QHBoxLayout()
    row.setContentsMargins(10, 4, 10, 0)
    row.setSpacing(4)
    row.addWidget(timecode)
    for w in controls:
        if w is None:
            row.addStretch(1)
        else:
            row.addWidget(w)
    return row


def _add_scrubber(layout, scrub):
    # Keep the ruler and zoom track on the same horizontal scale.
    for control in (scrub, scrub.bar):
        row = QHBoxLayout()
        row.setContentsMargins(12, 0, 12, 0)
        row.addWidget(control)
        layout.addLayout(row)


def _transport(key, buttons):
    out, groups = {}, {}
    group = 0
    for item in buttons:
        if item is None:
            group += 1
            continue
        ic, tip, fn = item
        b = _tbtn(ic, tip)
        b.clicked.connect(fn)
        out[ic] = b
        groups[ic] = group
    return Transport(key, out, groups), out


def _settings(monitor):
    monitor.wrench = QToolButton()
    monitor.wrench.setObjectName("MonitorSettings")
    monitor.wrench.setIcon(theme.icon("wrench", 16, "#b4b4b4"))
    monitor.wrench.setToolTip("Settings")
    monitor.wrench.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    monitor.settings_menu = QMenu(monitor.wrench)
    monitor.settings_menu.aboutToShow.connect(monitor._fill_settings)
    monitor.wrench.setMenu(monitor.settings_menu)


RESOLUTIONS = ["Full", "1/2", "1/4", "1/8"]

ZOOM_LEVELS = [("Fit", 0.0), ("10%", 0.1), ("25%", 0.25), ("50%", 0.5), ("75%", 0.75),
               ("100%", 1.0), ("150%", 1.5), ("200%", 2.0), ("400%", 4.0),
               ("800%", 8.0), ("1600%", 16.0)]


class _ZoomDivider(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(1, 7)

    def paint(self, painter, option, index):
        r = option.rect
        painter.fillRect(r.left()+6, r.center().y(), r.width()-12, 1, option.palette.text())


class _MonitorCombo(QComboBox):
    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        arrow = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                            QStyle.SubControl.SC_ComboBoxArrow, self)
        area = self.rect().adjusted(2, 0, -arrow.width(), 0)
        painter.setPen(option.palette.buttonText().color())
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, option.currentText)

    def center_items(self):
        # Qt's default combo delegate ignores TextAlignmentRole.
        self.setItemDelegate(QStyledItemDelegate(self))
        for row in range(self.count()):
            self.setItemData(row, Qt.AlignmentFlag.AlignCenter, Qt.ItemDataRole.TextAlignmentRole)

    def showPopup(self):
        # Qt normally aligns the selected percentage with the button. Keep Fit
        # at the top and let the list scroll when space below is limited.
        super().showPopup()
        view = self.view()
        popup = view.window()
        screen = self.screen().availableGeometry()
        anchor = self.mapToGlobal(self.rect().bottomLeft())
        top = anchor.y() + 4
        room = screen.bottom() - top + 1
        if room >= view.sizeHintForRow(0) * 2 + 8:
            width = min(screen.width(), max(popup.width(), self.width() + 12))
            left = max(screen.left(), min(anchor.x(), screen.right() - width + 1))
            popup.setGeometry(left, top, width, min(room, popup.height()))
            view.scrollToTop()


def _zoom_combo(view) -> QComboBox:
    """Select Zoom Level combo shared by Source and Program."""
    cb = _MonitorCombo()
    for name, z in ZOOM_LEVELS:
        cb.addItem(name, z)
    cb.setToolTip("Select Zoom Level — when zoomed in, drag with the middle mouse button to pan")
    cb.insertSeparator(1)
    cb.setMaxVisibleItems(cb.count())
    cb.center_items()
    cb.view().setItemDelegateForRow(1, _ZoomDivider(cb))
    cb.setFixedWidth(76)
    cb.currentIndexChanged.connect(lambda _: view.set_zoom(cb.currentData()))
    return cb


def _compact_zoom(monitor, menu):
    if monitor.zoom.isHidden():
        zoom = menu.addMenu("Zoom Level")
        for i in range(monitor.zoom.count()):
            if monitor.zoom.itemData(i) is None:
                zoom.addSeparator()
                continue
            a = zoom.addAction(monitor.zoom.itemText(i), lambda checked=False, i=i: monitor.zoom.setCurrentIndex(i))
            a.setCheckable(True)
            a.setChecked(i == monitor.zoom.currentIndex())


class FrameView(QWidget):
    """Khung hiển thị hình, giữ đúng tỉ lệ khung. zoom 0 = Fit, otherwise a factor of the frame size."""

    def __init__(self):
        super().__init__()
        # paint_base fills the entire surface, including the letterbox.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.image: QImage | None = None
        self.aspect = 16 / 9
        self.native: tuple[int, int] | None = None   # frame size in pixels (sequence / media)
        self.zoom = 0.0
        self.pan = QPointF(0, 0)
        self._pan0 = None
        self.setMinimumSize(200, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def fit_rect(self) -> QRectF:
        w, h = self.width() - 8, self.height() - 8
        if w / max(1, h) > self.aspect:
            th, tw = h, h * self.aspect
        else:
            tw, th = w, w / self.aspect
        return QRectF((self.width() - tw) / 2, (self.height() - th) / 2, tw, th)

    def native_size(self):
        if self.native and self.native[0] > 1:
            return self.native
        if self.image is not None and not self.image.isNull():
            return self.image.width(), self.image.height()
        return None

    def target_rect(self) -> QRectF:
        ns = self.native_size()
        if not self.zoom or not ns:
            return self.fit_rect()
        tw = ns[0] * self.zoom
        th = tw / self.aspect
        self._clamp_pan(tw, th)
        return QRectF((self.width() - tw) / 2 + self.pan.x(), (self.height() - th) / 2 + self.pan.y(), tw, th)

    def _clamp_pan(self, tw, th):
        mx = max(0.0, (tw - self.width()) / 2 + 20)
        my = max(0.0, (th - self.height()) / 2 + 20)
        self.pan = QPointF(max(-mx, min(mx, self.pan.x())), max(-my, min(my, self.pan.y())))

    def set_zoom(self, z: float):
        self.zoom = float(z or 0.0)
        self.pan = QPointF(0, 0)
        self.update()

    def wheelEvent(self, e):
        delta = e.angleDelta().y()
        if not delta:
            return super().wheelEvent(e)
        direction = 1 if delta > 0 else -1
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            size = self.native_size()
            if not size:
                return
            old = self.target_rect()
            factor = old.width() / size[0]
            levels = [z for _, z in ZOOM_LEVELS if z and (z-factor)*direction > .0001]
            if levels:
                zoom = min(levels) if direction > 0 else max(levels)
                combo = self.monitor.zoom
                combo.setCurrentIndex(combo.findData(zoom))
                pos = e.position()
                self.pan = pos - QRectF(self.rect()).center() - (pos - old.center()) * (zoom / factor)
                self.update()
        else:
            frames = 5 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.monitor.step(direction * frames)
        e.accept()

    def start_pan(self, pos: QPointF):
        self._pan0 = (QPointF(pos), QPointF(self.pan))
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def event(self, e):
        t = e.type()
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.MiddleButton and self.zoom:
            self.start_pan(e.position())
            return True
        if self._pan0 is not None:
            if t == QEvent.Type.MouseMove:
                p0, pan0 = self._pan0
                self.pan = pan0 + (e.position() - p0)
                self.update()
                return True
            if t == QEvent.Type.MouseButtonRelease:
                self._pan0 = None
                self.unsetCursor()
                return True
        return super().event(e)

    def paint_base(self, p: QPainter, *, bounded=False):
        p.fillRect(self.rect(), QColor(theme.PANEL))
        r = self.target_rect()
        if self.image is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            if bounded:
                # A full blit can wait for Qt raster workers longer than a
                # frame. Use short device-space bands, keeping the original
                # transform (and therefore the same sampling across seams).
                rows = max(1, int(48 / p.device().devicePixelRatioF()))
                p.save()
                try:
                    for y in range(0, self.height(), rows):
                        p.setClipRect(0, y, self.width(), min(rows, self.height()-y))
                        p.drawImage(r, self.image)
                finally:
                    p.restore()
            else:
                p.drawImage(r, self.image)
        else:
            p.fillRect(r, QColor(0, 0, 0))
        return r

    def paintEvent(self, e):
        p = QPainter(self)
        self.paint_base(p)
        p.end()


# ====================================================================== SOURCE
class SourceView(FrameView):
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.wave = None
        self._press = None

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.paint_base(p)
        m = self.monitor.media
        if m is not None and m.kind == "audio":
            p.fillRect(r, QColor(20, 32, 26))
            wave = self.monitor.assets.waves.get(m.path) if self.monitor.assets else None
            if wave is not None and len(wave):
                p.setPen(QColor(120, 220, 150))
                n = max(1, int(r.width()))
                amps = wave_display(peak_columns(wave, [i * len(wave) / n for i in range(n + 1)]))
                for i, a in enumerate(amps):
                    a = a * r.height() / 2 * 0.9
                    p.drawLine(QPointF(r.x() + i, r.center().y() - a), QPointF(r.x() + i, r.center().y() + a))
                x = r.x() + r.width() * (self.monitor.t / max(1e-6, m.duration))
                p.setPen(QPen(QColor(theme.ACCENT), 1.5))
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if m and m.kind != "audio" and self.monitor.btn_safe.isChecked():
            _safe_margins(p, r)
        if m is None:
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "Double-click a clip in the Project panel to view it here\nMark In (I) / Out (O), then drag it to the timeline")
        p.end()

    def mousePressEvent(self, e):
        self._press = e.position()

    def mouseMoveEvent(self, e):
        if self._press is None or self.monitor.media is None:
            return
        if (e.position() - self._press).manhattanLength() < 8:
            return
        self._press = None
        self.monitor.start_drag(self, "")


class DragHandle(QToolButton):
    """Nút kéo dưới Source Monitor: kéo riêng hình ("v") hoặc riêng tiếng ("a") xuống timeline."""

    def __init__(self, monitor, part: str):
        super().__init__()
        self.monitor = monitor
        self.part = part
        self.setObjectName("DragOnly")
        name, tip = ("filmstrip", "Drag Video Only") if part == "v" else ("audio", "Drag Audio Only")
        self.setIcon(theme.icon(name, 16, "#b4b4b4"))
        self.setIconSize(QSize(16, 16))
        self.setFixedSize(24, 22)
        self.setToolTip(tip + " — drag to the timeline")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._press = None

    def mousePressEvent(self, e):
        self._press = e.position()

    def mouseReleaseEvent(self, e):
        self._press = None

    def mouseMoveEvent(self, e):
        if self._press is None or not self.isEnabled() or self.monitor.media is None:
            return
        if (e.position() - self._press).manhattanLength() < 6:
            return
        self._press = None
        self.monitor.start_drag(self, self.part)


class SourceMonitor(QWidget):
    starting = pyqtSignal()
    insertRequested = pyqtSignal(str, float, float, str)   # path, in, out, mode
    loaded = pyqtSignal(str)                                # the clip's name (panel title "Source: <name>")
    openRequested = pyqtSignal(str)        # a Project item dropped on the monitor (its key): open it here

    # drag a clip from the Project panel onto the Source Monitor: it opens there (like Premiere)
    PROJECT_MIME = "application/x-astrocut-project-items"

    def _project_key(self, e) -> str | None:
        md = e.mimeData()
        if not md.hasFormat(self.PROJECT_MIME):
            return None
        keys = [k for k in bytes(md.data(self.PROJECT_MIME)).decode("utf-8").split("\n")
                if k and not k.startswith(("bin:", "seq:"))]
        return keys[0] if keys else None

    def dragEnterEvent(self, e):
        if self._project_key(e):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        k = self._project_key(e)
        if not k:
            e.ignore()
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        QTimer.singleShot(0, lambda: self.openRequested.emit(k))

    def __init__(self, assets=None):
        super().__init__()
        self.setAcceptDrops(True)
        self.assets = assets
        self.seeks = LatestSeek(self)
        self.media: MediaInfo | None = None
        self.reader = None
        self.scrub_reader = None        # the seek proxy's reader (seekproxy.py): used while scrubbing
        self.scrubbing = False
        self._shown_at, self._shown_t = 0.0, -1.0
        self._settle = QTimer(self)     # scrubbing stopped: the frame again from the original
        self._settle.setSingleShot(True)
        self._settle.setInterval(SCRUB_SETTLE_MS)
        self._settle.timeout.connect(self._show)
        self._proxy_timer = QTimer(self)
        self._proxy_timer.setSingleShot(True)
        self._proxy_timer.setInterval(SEEK_PROXY_DELAY_MS)
        self._proxy_timer.timeout.connect(self._want_proxy)
        self.still = None
        self.t = 0.0
        self.in_pt = -1.0
        self.out_pt = -1.0
        self.playing = False
        self.clock = QElapsedTimer()
        self.t0 = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._tick)
        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.audio_stream = 0               # which audio stream of the file plays (multi-track recordings)
        self.player.mediaStatusChanged.connect(self._apply_stream)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.view = SourceView(self)
        v.addWidget(self.view, 1)
        self.scrub = Scrubber()
        self.tc = Timecode(self.scrub)
        self.dur = QLabel("")
        self.dur.setObjectName("Duration")
        self.drag_v = DragHandle(self, "v")
        self.drag_a = DragHandle(self, "a")
        for b in (self.drag_v, self.drag_a):
            b.setEnabled(False)
        self.zoom = _zoom_combo(self.view)
        self.stream = QComboBox()
        self.stream.setToolTip("Audio stream to listen to (files with several audio tracks)")
        self.stream.setFixedWidth(96)
        self.stream.hide()
        self.stream.currentIndexChanged.connect(self.set_stream)
        _settings(self)
        self.dropped = DroppedFrames("source")
        v.addLayout(_info_row(self.tc, self.dropped, self.zoom, self.stream, None, self.drag_v, self.drag_a, None,
                              self.wrench, self.dur))
        self.source_mode = None
        self.tc.formatChanged.connect(self._source_format)
        self.scrub.seek.connect(self.cue)
        self.scrub.released.connect(lambda: self._show(released=True))
        _add_scrubber(v, self.scrub)
        self.scrub.marks.connect(self.set_marks)
        self.transport, btns = _transport("source", [
            ("in", "Mark In (I)", self.mark_in),
            ("out", "Mark Out (O)", self.mark_out),
            None,
            ("to_in", "Go to In (Shift+I)", lambda: self.cue(max(0, self.in_pt))),
            ("step_back", "Step Back 1 Frame", lambda: self.step(-1)),
            ("play", "Play / Stop", self.toggle),
            ("step_fwd", "Step Forward 1 Frame", lambda: self.step(1)),
            ("to_out", "Go to Out (Shift+O)", lambda: self.cue(self.out_pt if self.out_pt >= 0 else self._dur())),
            None,
            ("insert", "Insert (,)", lambda: self.send("insert")),
            ("overwrite", "Overwrite (.)", lambda: self.send("overwrite")),
            ("safe", "Safe Margins", lambda: self.view.update()),
        ])
        self.btn_safe = btns["safe"]
        self.btn_safe.setCheckable(True)
        self.btn_safe.setIcon(theme.icon("safe", 18, "#b4b4b4", theme.ACCENT_2))
        self.btn_play = btns["play"]
        v.addWidget(self.transport)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.dur.setVisible(self.width() >= 352 + (0 if self.stream.isHidden() else 102))
        self.zoom.setVisible(self.width() >= 338 + (0 if self.stream.isHidden() else 102))

    def _fill_settings(self):
        m = self.settings_menu
        m.clear()
        _compact_zoom(self, m)
        a = m.addAction("Safe Margins", self.btn_safe.click)
        a.setCheckable(True)
        a.setChecked(self.btn_safe.isChecked())
        a = m.addAction("Show Dropped Frame Indicator", lambda: self.dropped.set_enabled(not self.dropped.enabled()))
        a.setCheckable(True)
        a.setChecked(self.dropped.enabled())
        m.addAction("Zoom to Fit", lambda: self.zoom.setCurrentIndex(0))
        m.addAction("Clear In and Out", lambda: self.set_marks(-1., -1.))
        m.addAction("Button Editor…", self.transport.edit)

    def cue(self, t):
        rate = 1 if t>=self.t else -1
        self.stop()
        self.seek(t)
        if getattr(self,"audition",None):
            self.audition.start(rate,self,scrub=True)

    def set_marks(self, start, end):
        if self.media:
            self.in_pt, self.out_pt = start, end
            self._show()

    def _dur(self):
        return self.media.duration if self.media and self.media.kind != "image" else 0.0

    def drag_mime(self, part: str = "") -> QMimeData:
        """MIME cho kéo thả: path|in|out|part — part "v" chỉ hình, "a" chỉ tiếng, "" cả hai."""
        md = QMimeData()
        md.setData(MEDIA_MIME, f"{self.media.path}|{max(0.0, self.in_pt)}|{self.out_pt}|{part}".encode("utf-8"))
        return md

    def start_drag(self, src: QWidget, part: str = ""):
        if self.media is None:
            return
        drag = QDrag(src)
        drag.setMimeData(self.drag_mime(part))
        if part == "a" or self.view.image is None:
            drag.setPixmap(theme.icon("audio" if part == "a" else "filmstrip", 32, "#d0d0d0").pixmap(32, 32))
        else:
            drag.setPixmap(QPixmap.fromImage(self.view.image).scaledToWidth(140))
        drag.exec(Qt.DropAction.CopyAction)

    def load(self, m: MediaInfo, in_pt: float = -1.0, out_pt: float = -1.0, at: float | None = None):
        self.stop()
        if self.reader:
            self.reader.close()
        if self.scrub_reader:
            self.scrub_reader.close()
        self.reader, self.scrub_reader, self.still = None, None, None
        self._settle.stop()
        self.media = m
        self.source_mode = None
        self.in_pt, self.out_pt = in_pt, out_pt
        self.loaded.emit(m.name)
        self.view.native = (m.width, m.height) if m.width and m.height else None
        self.view.pan = QPointF(0, 0)
        self.drag_v.setEnabled(m.kind in ("video", "image"))
        self.drag_a.setEnabled(bool(m.has_audio))
        from .. import video_format as vf
        self.managed = hasattr(self,"project_provider") and vf.enabled(self.project_provider())
        self.view.aspect = (m.width / m.height) if m.width and m.height else 16 / 9
        if self.managed:
            self.view.aspect *= vf.source_par(m)
        if m.kind == "video":
            try:
                self.reader = vf.reader(m) if self.managed else CvReader(
                    m.path, m.fps, 1280, avc=avc_seek.eligible(m, m.path))
            except Exception:
                self.reader = PipeReader(m.path, m.width, m.height, m.fps, 1280)
            self._proxy_timer.start()
        elif m.kind == "image":
            img = QImage(m.path)
            self.view.image = img if not img.isNull() else None
        else:
            self.view.image = None
        self.audio_stream = 0
        self.stream.blockSignals(True)
        self.stream.clear()
        for i in range(m.n_audio):
            self.stream.addItem(f"Audio {i + 1}", i)
        self.stream.blockSignals(False)
        self.stream.setVisible(m.n_audio > 1)
        self.player.setSource(QUrl.fromLocalFile(m.path) if m.has_audio else QUrl())
        self.scrub.drag = None
        self.scrub.fit()
        self.seek(at if at is not None else max(0.0, in_pt))

    def set_stream(self, i: int):
        if self.media is None or i < 0:
            return
        self.audio_stream = int(i)
        self._apply_stream()

    def _apply_stream(self, *_):
        tracks = self.player.audioTracks()
        if self.audio_stream < len(tracks) and self.player.activeAudioTrack() != self.audio_stream:
            self.player.setActiveAudioTrack(self.audio_stream)

    def seek(self, t):
        if self.media is None:
            return
        self.t = max(0.0, min(t, self._dur()))
        if self.playing:
            self.t0 = self.t
            self.clock.restart()
            self.player.setPosition(int(self.t * self.player.playbackRate() * 1000))
        self._show()

    def _want_proxy(self):
        if self.assets is not None and self.media is not None and self.media.kind == "video":
            self.assets.request_seek_proxy(self.media)

    def _proxy_reader(self):
        if self.scrub_reader is None and self.assets is not None and self.media is not None:
            p = self.assets.seek_proxies.get(self.media.path)
            if p and os.path.exists(p):
                try:
                    self.scrub_reader = CvReader(p, self.media.fps, 1280)
                except Exception:
                    return None
        return self.scrub_reader

    def _source_format(self, mode):
        self.source_mode = mode
        self._show()

    def _target(self, dragging):
        m = self.media
        path = self.assets.seek_proxies.get(m.path) if dragging and self.assets else None
        if not path or not os.path.isfile(path):
            path = m.path
        return Target.make("source", path, m.fps, self.t * (m.fps / m.native_fps if m.native_fps else 1.),
                           1280, avc=avc_seek.eligible(m, path))

    def _show(self, *, released=False):
        self.seeks.cancel()
        dragging = self.scrub.drag == "seek"
        if self.reader is not None and not self.playing and not self.managed and (dragging or released):
            self._settle.stop()
            m, t = self.media, self.t
            target = self._target(dragging)
            if target:
                self.scrub.set_state(self._dur(), t, self.in_pt, self.out_pt, m.markers, m.fps)

                def ready(frames):
                    if self.media is not m or self.t != t or self.playing:
                        return
                    if target != self._target(dragging):
                        self._show(released=released)
                        return
                    self.scrubbing = target.path != m.path
                    self._shown_at, self._shown_t = time.monotonic(), t
                    frame = frames["source"] if frames else self.reader.frame_at(target.seconds)
                    if frame is not None:
                        self.view.image = np_to_qimage(frame).copy()
                        self._show_time()

                self.seeks.submit([target], ready)
                return
        if self.reader is not None:
            # frames asked in quick succession while paused (dragging the playhead) = scrubbing: from the seek
            # proxy when there is one; once it stops (_settle) the frame comes from the original again
            now = time.monotonic()
            fps = self.media.fps if self.media and self.media.fps else 30.0
            scrub = (not self.playing and now - self._shown_at < SCRUB_SETTLE_MS / 1000 + 0.05
                     and abs(self.t - self._shown_t) * fps > 1.5)
            self._shown_at, self._shown_t = now, self.t
            r = self.reader
            if scrub and not self.managed:
                r = self._proxy_reader() or self.reader
                self._settle.start()
            self.scrubbing = r is not self.reader
            at = self.t * (self.media.fps / self.media.native_fps if self.media.native_fps else 1.)
            if self.playing and self.rate < 0 and isinstance(r, CvReader):
                f = r.backward(at, max(1, int(abs(self.rate))))
            else:
                f = r.frame_at(at)
            if f is not None:
                self.view.image = np_to_qimage(f.copy())
        self._show_time()

    def _show_time(self):
        clock = source_clock(self.media, self.source_mode, use_xmp=True)
        fps = clock.fps
        self.tc.display(clock, self.t)
        self.dur.setText(clock.show(range_duration(self._dur(), self.in_pt, self.out_pt), duration=True))
        self.scrub.set_state(self._dur(), self.t, self.in_pt, self.out_pt, self.media.markers if self.media else (), fps)
        self.view.update()

    def step(self, n):
        self.cue(self.t + n / self.scrub.fps)

    def mark_in(self):
        if self.media:
            self.in_pt = self.t
            if self.out_pt >= 0 and self.out_pt <= self.in_pt:
                self.out_pt = -1
            self._show()

    def mark_out(self):
        if self.media:
            self.out_pt = self.t
            if self.in_pt >= self.out_pt:
                self.in_pt = -1
            self._show()

    def send(self, mode):
        if self.media:
            self.insertRequested.emit(self.media.path, max(0.0, self.in_pt), self.out_pt, mode)

    def toggle_play(self):
        self.toggle()

    def toggle(self):
        if self.playing:
            self.stop()
        else:
            self.shuttle_key(1)

    def shuttle_key(self, direction):
        if not self.media or not self._dur():
            return
        from ..shuttle import next_rate
        rate = next_rate(self.rate if self.playing else 0, direction)
        self._run(rate)

    def slow_play(self, rate):
        """Play at a fraction of the speed (K + L / K + J held), with optional stereo audition."""
        if self.media and self._dur():
            self._run(rate)

    def _run(self, rate):
        self.seeks.cancel()
        direction = 1 if rate > 0 else -1
        self.starting.emit()
        if rate > 0 and isinstance(self.reader, CvReader):
            self.reader.stop_backfill()
        self.rate = rate
        self.dropped.reset()
        if direction > 0 and self.t >= self._dur() - .001:
            self.t = max(0., self.in_pt)
        elif direction < 0 and self.t <= 0:
            self.t = self.out_pt if self.out_pt > 0 else self._dur()
        self.playing = True
        self.t0 = self.t
        if rate < 0:
            self._show()
        self.clock.start()
        if self.media.has_audio and self.rate == 1:
            factor = self.media.fps / self.media.native_fps if self.media.native_fps else 1.
            self.player.setPlaybackRate(factor)
            self.player.setPosition(int(self.t * factor * 1000))
            self.player.play()
        else:
            self.player.pause()
        if getattr(self, "audition", None):
            if self.rate != 1:
                self.audition.start(self.rate, self)
            else:
                self.audition.stop()
        self.btn_play.setIcon(theme.icon("pause", 22, "#d0d0d0"))
        self.timer.start()

    def stop(self):
        if isinstance(self.reader, CvReader):
            self.reader.stop_backfill()
        self.seeks.cancel()
        if getattr(self,"audition",None):
            self.audition.stop()
        if self.playing:
            self.playing = False
            self.timer.stop()
            self.player.pause()
            self.btn_play.setIcon(theme.icon("play", 22, "#d0d0d0"))

    def _tick(self):
        t = self.t0 + self.rate * self.clock.elapsed() / 1000
        start = self.in_pt if 0 <= self.in_pt < self.t0 else 0.
        end = self.out_pt if self.out_pt > self.t0 else self._dur()
        if (self.rate > 0 and t >= end) or (self.rate < 0 and t <= start):
            self.t = end if self.rate > 0 else start
            self.stop()
        else:
            self.t = t
            if abs(self.rate) == 1:          # real time: frames skipped between ticks were dropped
                self.dropped.frame(int(self.t * self.scrub.fps + 1e-6), 1 if self.rate > 0 else -1)
        self._show()


# ====================================================================== PROGRAM
class FullScreenView(QWidget):
    """Program Monitor full screen (Ctrl+`): the current frame on black. Esc / Ctrl+` / double-click closes;
    Space plays, ← / → step."""
    closed = pyqtSignal()

    def __init__(self, ctl):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.ctl = ctl
        self.setWindowTitle("AstroCut — Full Screen")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.BlankCursor)

    def frame_rect(self) -> QRectF:
        view = self.ctl.program.view
        a = getattr(view, "aspect", 16 / 9) or 16 / 9
        W, H = self.width(), self.height()
        w = min(W, H * a)
        h = w / a
        return QRectF((W - w) / 2, (H - h) / 2, w, h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0))
        img = self.ctl.program.view.image
        if img is not None and not img.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(self.frame_rect(), img)
        p.end()

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        if k == Qt.Key.Key_Escape or (k in (Qt.Key.Key_QuoteLeft, Qt.Key.Key_F) and
                                      (k == Qt.Key.Key_F or mods & Qt.KeyboardModifier.ControlModifier)):
            self.close()
        elif k == Qt.Key.Key_Space:
            self.ctl.toggle_play()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.ctl.step(-1 if k == Qt.Key.Key_Left else 1)
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.close()

    def closeEvent(self, e):
        super().closeEvent(e)
        self.closed.emit()


class ProgramView(FrameView):
    """Hình chương trình + khung biến đổi của clip đang chọn (kéo để di chuyển, kéo góc để đổi cỡ)."""
    transformEdited = pyqtSignal()
    transformDone = pyqtSignal()
    typeClick = pyqtSignal(float, float)
    shapeDrawn = pyqtSignal(str, float, float, float, float)   # key, centre x/y, w, h (frame fractions; w=0: default)
    maskDrawn = pyqtSignal(str, list)                          # clip id, [[x, y], ...] layer fractions

    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.guides = Guides(self)          # rulers and guides (drawn over the picture, never rendered)
        self.box: QPolygonF | None = None   # theo toạ độ ảnh dựng
        self.pivot: QPointF | None = None   # anchor point of the selected clip (render coords)
        self.render_size = (1, 1)
        self.safe = False
        self.compare = ""                   # "" | "side" (side by side) | "split" (left half = reference)
        self.ref_image: QImage | None = None
        self._drag = None
        self._pen: list = []                # Pen points being placed (layer fractions)
        self._pen_clip = None
        self._hover: QPointF | None = None
        self._shape_drag = None
        self.pick_cb = None                 # eyedropper: called with (u, v) frame fractions on the next click
        self.overlay_text = ""              # big centred text (voice-over countdown)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        monitor.session.toolChanged.connect(lambda _: self.cancel_pen())
        monitor.session.selectionChanged.connect(self._on_selection)

    def _on_selection(self):
        c = self.monitor.session.primary()
        if self._pen and (c is None or c.id != self._pen_clip):
            self.cancel_pen()

    # ---- layer <-> view mapping (the layer box is a parallelogram: TL, TR, BR, BL)
    def layer_pts(self, r=None):
        if self.box is None or len(self.box) < 4:
            return None
        r = r or self.target_rect()
        pts = [self._to_view(self.box[i], r) for i in range(4)]
        ses = self.monitor.session
        if getattr(ses,"pen_graphic",None) and (c:=ses.primary()) and not c.graphic_layers:
            center = (pts[0]+pts[2])/2
            scale = c.value("scale",ses.playhead)
            a = math.radians(c.value("rotation",ses.playhead))
            dx = QPointF(math.cos(a),math.sin(a))*r.width()*scale/2
            dy = QPointF(-math.sin(a),math.cos(a))*r.height()*scale/2
            return [center-dx-dy,center+dx-dy,center+dx+dy,center-dx+dy]
        return pts

    @staticmethod
    def from_layer(u, v, pts) -> QPointF:
        return pts[0] + (pts[1] - pts[0]) * u + (pts[3] - pts[0]) * v

    @staticmethod
    def to_layer(pos, pts):
        ax, ay = pts[1].x() - pts[0].x(), pts[1].y() - pts[0].y()
        bx, by = pts[3].x() - pts[0].x(), pts[3].y() - pts[0].y()
        det = ax * by - ay * bx
        if abs(det) < 1e-9:
            return 0.0, 0.0
        px, py = pos.x() - pts[0].x(), pos.y() - pts[0].y()
        return (round((px * by - py * bx) / det, 4), round((ax * py - ay * px) / det, 4))

    # ---- Pen tool
    def cancel_pen(self):
        if self._pen:
            self._pen = []
            self._pen_clip = None
            self.update()

    def finish_pen(self):
        if len(self._pen) >= 3 and self._pen_clip:
            pts, cid = [list(q) for q in self._pen], self._pen_clip
            self._pen, self._pen_clip = [], None
            self.maskDrawn.emit(cid, pts)
        else:
            self.cancel_pen()
        self.update()

    def path_handles(self, c, pts):
        """[(point index, "o" | "i", handle QPointF, point QPointF)] of the clip's Pen mask (Bezier handles)."""
        from ..model import pt_handles
        target = self.mask_target(c)
        if not target or target[0].get("shape") != "path" or pts is None:
            return []
        out = []
        for i, q in enumerate(target[0].get("pts") or []):
            ox, oy, ix, iy = pt_handles(q)
            if abs(ox) + abs(oy) + abs(ix) + abs(iy) < 1e-9:
                continue
            base = self.from_layer(q[0], q[1], pts)
            out.append((i, "o", self.from_layer(q[0] + ox, q[1] + oy, pts), base))
            out.append((i, "i", self.from_layer(q[0] + ix, q[1] + iy, pts), base))
        return out

    @staticmethod
    def _smooth_default(pl, i):
        """Handles for a corner made smooth: along the neighbours' direction, a quarter of their distance."""
        a, b = pl[i - 1], pl[(i + 1) % len(pl)]
        return [pl[i][0], pl[i][1], (b[0] - a[0]) / 4, (b[1] - a[1]) / 4]

    def _pen_press(self, pos, mods=Qt.KeyboardModifier.NoModifier):
        ses = self.monitor.session
        c = ses.primary()
        pts = self.layer_pts()
        if c is None or c.kind == "audio" or pts is None:
            ses.message.emit("Pen Tool: select a video, image or graphic clip first, then click points on it "
                             "to draw a mask.", 4000)
            return
        target = self.mask_target(c)
        if (not self._pen and not getattr(ses, "pen_graphic", None) and not getattr(ses, "pen_effect", None)
                and target and target[0].get("shape") == "path"):
            prefix = target[1]
            for i, side, hq, _ in self.path_handles(c, pts):
                if abs(hq.x() - pos.x()) < 6 and abs(hq.y() - pos.y()) < 6:
                    self._drag = {"mode": "handle", "prefix": prefix, "clip": c.id, "i": i, "side": side, "pts": pts}
                    return
            cur = target[0].get("pts") or []
            for i, q in enumerate(cur):
                vq = self.from_layer(q[0], q[1], pts)
                if abs(vq.x() - pos.x()) < 8 and abs(vq.y() - pos.y()) < 8:
                    if mods & Qt.KeyboardModifier.ControlModifier:     # Ctrl+click: corner <-> smooth
                        pl = [list(x) for x in cur]
                        pl[i] = pl[i][:2] if len(pl[i]) > 2 else self._smooth_default(pl, i)
                        c.set_value(prefix+"pts", ses.playhead, pl)
                        self.transformEdited.emit()
                        self.transformDone.emit()
                        self.update()
                        return
                    self._drag = {"mode": "vertex", "prefix": prefix, "clip": c.id, "i": i, "pts": pts}
                    return
        if len(self._pen) >= 3:
            q = self.from_layer(self._pen[0][0], self._pen[0][1], pts)
            if abs(q.x() - pos.x()) < 9 and abs(q.y() - pos.y()) < 9:
                self.finish_pen()
                return
        if not self._pen and not getattr(ses, "pen_graphic", None) and target and target[1].startswith("fx:"):
            ses.pen_effect = ses.mask_focus
        self._pen_clip = c.id
        self._pen.append(list(self.to_layer(pos, pts)))
        self._drag = {"mode": "pen_new", "p0": QPointF(pos), "pts": pts}    # dragging pulls out handles
        self.setFocus()
        self.update()

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and self._pen and e.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.cancel_path_drag():
            return
        if self._pen and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish_pen()
        elif getattr(self.monitor.session,"pen_graphic",None) and e.key()==Qt.Key.Key_Escape:
            self.monitor.session.set_tool("select")
        elif (self._pen or getattr(self.monitor.session,"pen_effect",None)) and e.key() == Qt.Key.Key_Escape:
            self.cancel_pen()
            if getattr(self.monitor.session,"pen_effect",None):
                self.monitor.session.set_tool("select")
                self.monitor.session.selectionChanged.emit()
        elif self._pen and e.key() == Qt.Key.Key_Backspace:
            self._pen.pop()
            self.update()
        else:
            super().keyPressEvent(e)

    def _shape_rect(self, d, shift):
        p0, p1 = d["p0"], d["p1"]
        dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
        if shift:
            m = max(abs(dx), abs(dy))
            dx, dy = math.copysign(m, dx or 1), math.copysign(m, dy or 1)
        return QRectF(p0, QPointF(p0.x() + dx, p0.y() + dy)).normalized()

    def _paint_overlay(self, p, r):
        if getattr(self, "recording", False):
            p.save()
            badge = QRectF(12, 12, 118, 30)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(17, 17, 20, 220))
            p.drawRoundedRect(badge, 6, 6)
            p.setBrush(QColor("#ff3848"))
            p.drawEllipse(QRectF(23, 22, 10, 10))
            f = p.font()
            f.setBold(True)
            f.setPixelSize(14)
            p.setFont(f)
            p.setPen(QColor("white"))
            p.drawText(badge.adjusted(21, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, "Recording")
            p.restore()
        if not self.overlay_text:
            return
        p.save()
        p.fillRect(r, QColor(0, 0, 0, 110))
        f = p.font()
        f.setPixelSize(max(24, int(r.height() * 0.4)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.overlay_text)
        p.restore()

    def _paint_tools(self, p, r):
        """Pen points in progress, the shape being dragged out."""
        ses = self.monitor.session
        pts = self.layer_pts(r)
        if self._pen and pts is not None:
            from ..model import path_outline, pt_handles
            vp = [self.from_layer(q[0], q[1], pts) for q in self._pen]
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(240, 200, 60), 1.4))
            for a, b in zip(self._pen, self._pen[1:]):
                seg = path_outline([a, b], 16)
                k = next((j for j, x in enumerate(seg) if j and x == (b[0], b[1])), len(seg))
                line = [self.from_layer(x, y, pts) for x, y in seg[:k]] + [self.from_layer(b[0], b[1], pts)]
                p.drawPolyline(QPolygonF(line))
            p.setPen(QPen(QColor(240, 200, 60, 200), 1))
            for q in self._pen:
                ox, oy, ix, iy = pt_handles(q)
                if abs(ox) + abs(oy) > 1e-9:
                    base = self.from_layer(q[0], q[1], pts)
                    for hx, hy in ((ox, oy), (ix, iy)):
                        hq = self.from_layer(q[0] + hx, q[1] + hy, pts)
                        p.drawLine(base, hq)
                        p.drawEllipse(hq, 3, 3)
            if self._hover is not None:
                p.setPen(QPen(QColor(240, 200, 60, 160), 1, Qt.PenStyle.DashLine))
                p.drawLine(vp[-1], self._hover)
            p.setPen(QPen(QColor(40, 40, 40), 1))
            for i, q in enumerate(vp):
                p.setBrush(QColor(255, 230, 120) if i == 0 else QColor(255, 255, 255))
                k = 5 if i == 0 else 3.5
                p.drawRect(QRectF(q.x() - k, q.y() - k, 2 * k, 2 * k))
        if self._shape_drag is not None:
            rr = self._shape_rect(self._shape_drag, self._shape_drag.get("shift", False))
            p.setBrush(QColor(255, 255, 255, 40))
            p.setPen(QPen(QColor(theme.ACCENT_2), 1.2, Qt.PenStyle.DashLine))
            if self._shape_drag["key"] == "ellipse":
                p.drawEllipse(rr)
            else:
                p.drawRect(rr)

    # ---- comparison view
    def _fit(self, area: QRectF) -> QRectF:
        w, h = area.width(), area.height()
        if w / max(1.0, h) > self.aspect:
            th, tw = h, h * self.aspect
        else:
            tw, th = w, w / self.aspect
        return QRectF(area.x() + (w - tw) / 2, area.y() + (h - th) / 2, tw, th)

    def target_rect(self) -> QRectF:
        if self.compare == "side":
            return self._fit(QRectF(self.width() / 2 + 2, 4, self.width() / 2 - 6, self.height() - 24))
        return super().target_rect()

    def ref_rect(self) -> QRectF:
        if self.compare == "side":
            return self._fit(QRectF(4, 4, self.width() / 2 - 6, self.height() - 24))
        return self.target_rect()

    def paint_base(self, p: QPainter):
        if not self.compare:
            ctl = self.monitor.ctl
            bounded = (not self.zoom and getattr(ctl, "playing", False)
                       and ctl.shuttle == 1. and 50 <= self.monitor.session.project.clock.fps <= 60.1)
            return super().paint_base(p, bounded=bounded)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r, rr = self.target_rect(), self.ref_rect()
        for img, rect in ((self.image, r), (self.ref_image, rr)):
            if self.compare == "split" and img is self.ref_image:
                p.save()
                p.setClipRect(QRectF(rect.x(), rect.y(), rect.width() / 2, rect.height()))
            if img is not None:
                p.drawImage(rect, img)
            else:
                p.fillRect(rect, QColor(0, 0, 0))
            if self.compare == "split" and img is self.ref_image:
                p.restore()
        p.setPen(QColor(theme.TEXT_DIM))
        if self.compare == "side":
            p.drawText(QRectF(rr.x(), rr.bottom() + 2, rr.width(), 16), Qt.AlignmentFlag.AlignCenter, "Reference")
            p.drawText(QRectF(r.x(), r.bottom() + 2, r.width(), 16), Qt.AlignmentFlag.AlignCenter, "Current")
        else:
            x = r.center().x()
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(r.x(), r.bottom() + 2, r.width() / 2, 16), Qt.AlignmentFlag.AlignCenter, "Reference")
            p.drawText(QRectF(x, r.bottom() + 2, r.width() / 2, 16), Qt.AlignmentFlag.AlignCenter, "Current")
        return r

    def _to_view(self, pt: QPointF, r: QRectF) -> QPointF:
        w, h = self.render_size
        return QPointF(r.x() + pt.x() / w * r.width(), r.y() + pt.y() / h * r.height())

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.paint_base(p)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.safe:
            _safe_margins(p, r)
        if self.box is not None and len(self.box) >= 4:
            pts = [self._to_view(self.box[i], r) for i in range(4)]
            p.setPen(QPen(QColor(theme.ACCENT_2), 1))
            p.drawPolygon(QPolygonF(pts))
            p.setBrush(QColor(255, 255, 255))
            for q in pts:
                p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
            c = self.monitor.session.primary()
            s = self.monitor.session
            if c and c.graphic_layers and s.active_graphic[0] == c.id:
                from ..graphics import parts
                W, H = s.project.width, s.project.height
                for item, image, transform, _ in parts(c, W, H, s.playhead):
                    if item["id"] == s.active_graphic[1] or s.active_graphic[1] in (item.get("group"), *item.get("parents",[])):
                        rect = QRectF(image.rect())
                        corners = (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())
                        p.save()
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.setPen(QPen(QColor("#ffc357"), 1.5, Qt.PenStyle.DashLine))
                        p.drawPolygon(QPolygonF([self.from_layer(q.x()/W, q.y()/H, pts)
                                                 for q in map(transform.map, corners)]))
                        p.restore()
            tgt = self.mask_target(c)
            if tgt is not None:
                m = tgt[0]
                u0, v0 = pts[1] - pts[0], pts[3] - pts[0]
                rx, ry = m["w"] / 2 + m["expansion"], m["h"] / 2 + m["expansion"]
                path_pts = (m.get("pts") or []) if m["shape"] == "path" else []
                from ..model import path_outline
                outline = [self.from_layer(u, v, pts) for u, v in path_outline(path_pts)] if path_pts else []
                from ..model import mask_point
                asp = self._aspect(pts)
                for i in range(0 if m["shape"] == "path" else 64):
                    a_ = 2 * math.pi * i / 64
                    ux, vy = math.cos(a_), math.sin(a_)
                    if m["shape"] != "ellipse":
                        k = max(abs(ux), abs(vy))
                        ux, vy = ux / k, vy / k
                    fu, fv = mask_point(m, ux, vy, asp)
                    outline.append(pts[0] + u0 * fu + v0 * fv)
                p.save()
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(240, 200, 60), 1.2, Qt.PenStyle.DashLine))
                p.drawPolygon(QPolygonF(outline))
                if path_pts and self.monitor.session.tool == "pen":
                    p.setPen(QPen(QColor(240, 200, 60, 200), 1))
                    for _, _, hq, base in self.path_handles(c, pts):
                        p.drawLine(base, hq)
                        p.drawEllipse(hq, 3, 3)
                    p.setPen(QPen(QColor(40, 40, 40), 1))
                    p.setBrush(QColor(240, 200, 60))
                    for q in path_pts:
                        vq = self.from_layer(q[0], q[1], pts)
                        p.drawRect(QRectF(vq.x() - 3.5, vq.y() - 3.5, 7, 7))
                handles = self.mask_handles(c, pts)
                if handles:
                    p.setPen(QPen(QColor(40, 40, 40), 1))
                    p.setBrush(QColor(240, 200, 60))
                    if "rot" in handles:
                        p.drawLine(handles["t"], handles["rot"])
                    for name, q in handles.items():
                        if name in ("c", "rot"):
                            p.drawEllipse(q, 4.5, 4.5)
                        else:
                            p.drawRect(QRectF(q.x() - 3.5, q.y() - 3.5, 7, 7))
                p.restore()
            a, b = self._rot_handle(pts)
            p.drawLine(a, b)
            p.drawEllipse(b, 4.5, 4.5)
            pv = self._pivot_view(pts, r)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(pv, 5, 5)
            p.drawLine(QPointF(pv.x() - 8, pv.y()), QPointF(pv.x() + 8, pv.y()))
            p.drawLine(QPointF(pv.x(), pv.y() - 8), QPointF(pv.x(), pv.y() + 8))
            handles = self.fx_handles(c, pts)
            if handles:
                p.setPen(QPen(QColor("#56b5ff"),1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolygon(QPolygonF([q for q,_,_ in handles]))
                p.setBrush(QColor("#182a40"))
                for q,_,_ in handles:
                    p.drawRect(QRectF(q.x()-4,q.y()-4,8,8))
        self._paint_path(p, r)
        self._paint_tools(p, r)
        self._paint_overlay(p, r)
        self.guides.paint(p, r)
        p.end()

    # ---- motion path (Spatial Interpolation of Position)
    def _frame_pt(self, x: float, y: float, r: QRectF) -> QPointF:
        w, h = self.render_size
        return self._to_view(QPointF(x * w, y * h), r)

    def motion_handles(self, c, r: QRectF):
        """[(clip time, side, handle point, key point)] of the Bezier Position keys (view coordinates)."""
        out = []
        if c is None or not c.spatial:
            return out
        ts = c.pos_times()
        for j, t in enumerate(ts):
            if not c.contains_key_time(t) or c.spatial_mode(t) != "bezier":
                continue
            px, py = c.position(t)
            kp = self._frame_pt(px, py, r)
            for side in ("i", "o"):
                if (side == "i" and j == 0) or (side == "o" and j == len(ts) - 1):
                    continue
                dx, dy = c.path_handle(t, side)
                out.append((t, side, self._frame_pt(px + dx, py + dy, r), kp))
        return out

    def _paint_path(self, p: QPainter, r: QRectF):
        c = self.monitor.session.primary()
        if c is None or c.kind == "audio" or not self.path_visible():
            return
        path = c.motion_path()
        if not path:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(255, 255, 255, 170), 1.2, Qt.PenStyle.DotLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolyline(QPolygonF([self._frame_pt(x, y, r) for _, x, y in path]))
        p.setPen(QPen(QColor(30, 30, 30), 1))
        p.setBrush(QColor(255, 255, 255))
        for t in c.pos_times():
            if not c.contains_key_time(t):
                continue
            q = self._frame_pt(*c.position(t), r)
            p.drawEllipse(q, 3.5, 3.5)
        p.setBrush(QColor(theme.ACCENT_2))
        for t, side, hq, kp in self.motion_handles(c, r):
            p.setPen(QPen(QColor(theme.ACCENT_2), 1))
            p.drawLine(kp, hq)
            p.setPen(QPen(QColor(30, 30, 30), 1))
            p.drawRect(QRectF(hq.x() - 3, hq.y() - 3, 6, 6))
        p.restore()

    def path_visible(self) -> bool:
        """The path shows while the clip's Position is animated on X or Y (with at least two keys)."""
        c = self.monitor.session.primary()
        return c is not None and len(c.pos_times()) >= 2

    def _hit_path_handle(self, c, pos, r):
        for t, side, hq, kp in self.motion_handles(c, r):
            if abs(hq.x() - pos.x()) < 6 and abs(hq.y() - pos.y()) < 6:
                return t, side, hq
        return None

    @staticmethod
    def _rot_handle(pts):
        """(top-edge midpoint, rotate handle) — handle sits 24 px outside the top edge."""
        ctr = QPointF(sum(q.x() for q in pts) / 4, sum(q.y() for q in pts) / 4)
        mid = (pts[0] + pts[1]) / 2
        dx, dy = mid.x() - ctr.x(), mid.y() - ctr.y()
        n = math.hypot(dx, dy) or 1.0
        return mid, QPointF(mid.x() + dx / n * 24, mid.y() + dy / n * 24)

    def _pivot_view(self, pts, r):
        if self.pivot is not None:
            return self._to_view(self.pivot, r)
        return QPointF(sum(q.x() for q in pts) / 4, sum(q.y() for q in pts) / 4)

    # ---- ellipse / rectangle mask handles (Selection tool): center moves, edges / corners resize
    MASK_HANDLES = {"c": (0, 0), "l": (-1, 0), "r": (1, 0), "t": (0, -1), "b": (0, 1),
                    "tl": (-1, -1), "tr": (1, -1), "bl": (-1, 1), "br": (1, 1)}

    def mask_handles(self, c, pts) -> dict:
        tgt = self.mask_target(c)
        if tgt is None or tgt[0]["shape"] == "path" or pts is None \
                or self.monitor.session.tool not in ("select", "track_fwd"):
            return {}
        from ..model import mask_point
        m = tgt[0]
        asp = self._aspect(pts)
        out = {k: self.from_layer(*mask_point(m, sx, sy, asp), pts) for k, (sx, sy) in self.MASK_HANDLES.items()}
        # rotate handle: 22 px outside the top edge, on the line from the centre (like the layer's)
        ctr, top = out["c"], out["t"]
        dx, dy = top.x() - ctr.x(), top.y() - ctr.y()
        n = math.hypot(dx, dy) or 1.0
        out["rot"] = QPointF(top.x() + dx / n * 22, top.y() + dy / n * 22)
        return out

    @staticmethod
    def _aspect(pts) -> float:
        """Layer width / height from its corners in the view (the mask rotates in pixels)."""
        u = math.hypot(pts[1].x() - pts[0].x(), pts[1].y() - pts[0].y())
        v = math.hypot(pts[3].x() - pts[0].x(), pts[3].y() - pts[0].y())
        return u / v if v > 1e-6 else 1.0

    def _hit_mask(self, c, pos, pts):
        for name, q in self.mask_handles(c, pts).items():
            if abs(q.x() - pos.x()) < 7 and abs(q.y() - pos.y()) < 7:
                return name
        return None

    def fx_handles(self, c, pts):
        s = self.monitor.session
        focus = getattr(s, "geometry_focus", None)
        if not focus or not c or focus[0] != c.id or not pts or s.tool != "select":
            return []
        fx = c.effect(focus[1])
        if not fx or not fx.get("on",True):
            return []
        pre = f"fx:{focus[1]}:"
        def val(key):
            return c.value(pre+key, s.playhead)/100
        if fx["type"] == "corner_pin":
            return [(self.from_layer(val(k+"_x"),val(k+"_y"),pts), k+"_x", k+"_y")
                    for k in ("ul","ur","lr","ll")]
        x0,x1,y0,y1 = val("left"),1-val("right"),val("top"),1-val("bottom")
        xs = [(x0,"left"),((x0+x1)/2,None),(x1,"right")]
        ys = [(y0,"top"),((y0+y1)/2,None),(y1,"bottom")]
        return [(self.from_layer(xs[i][0],ys[j][0],pts), xs[i][1],ys[j][1])
                for i,j in ((0,0),(1,0),(2,0),(2,1),(2,2),(1,2),(0,2),(0,1))]

    def mask_target(self, c):
        """(mask at the playhead, attribute prefix) the monitor shows / edits: the effect mask that has focus
        in Effect Controls ("fx:<id>:mask:"), else the clip's own mask ("mask:"); None if there is none."""
        if c is None:
            return None
        from ..model import MASK_DEFAULT
        ses = self.monitor.session
        foc = getattr(ses, "mask_focus", None)
        if foc and foc[0] == c.id:
            e = c.effect(foc[1])
            if e is not None and e.get("mask"):
                return c.fx_mask_at(e, ses.playhead), f"fx:{e['id']}:mask:"
        if c.mask:
            return {**MASK_DEFAULT, **c.mask_at(ses.playhead)}, "mask:"
        return None

    def _mask_drag(self, d, pos, mods):
        c = self.monitor.session.primary()
        if self.mask_target(c) is None:
            return
        pre = d.get("pre", "mask:")
        t = self.monitor.session.playhead
        u, v = self.to_layer(pos, d["pts"])
        m0 = d["m0"]
        asp = self._aspect(d["pts"])
        if d["h"] == "rot":
            # angle of the pointer around the mask centre, in pixels; added to the rotation at the press
            ang = lambda uu, vv: math.degrees(math.atan2(vv - m0["y"], (uu - m0["x"]) * asp))
            delta = (ang(u, v) - ang(*d["uv0"]) + 180) % 360 - 180
            rot = m0.get("rotation", 0.0) + delta
            if mods & Qt.KeyboardModifier.ShiftModifier:
                rot = round(rot / 15) * 15
            c.set_value(pre + "rotation", t, round(rot, 2))
            self.transformEdited.emit()
            return
        sx, sy = self.MASK_HANDLES[d["h"]]
        if d["h"] == "c":
            u0, v0 = d["uv0"]
            c.set_value(pre + "x", t, round(m0["x"] + u - u0, 4))
            c.set_value(pre + "y", t, round(m0["y"] + v - v0, 4))
        else:
            from ..model import mask_local
            e = m0["expansion"]
            lu, lv = mask_local(m0, u, v, asp)      # in the mask's own (unrotated) frame
            w = 2 * abs(lu) - 2 * e if sx else m0["w"]
            h = 2 * abs(lv) - 2 * e if sy else m0["h"]
            if sx and sy and mods & Qt.KeyboardModifier.ShiftModifier and m0["w"] > 1e-6:
                k = max(w / m0["w"], h / max(1e-6, m0["h"]))     # Shift on a corner: keep the proportions
                w, h = m0["w"] * k, m0["h"] * k
            if sx:
                c.set_value(pre + "w", t, round(max(0.005, w), 4))
            if sy:
                c.set_value(pre + "h", t, round(max(0.005, h), 4))
        self.transformEdited.emit()

    def _hit_mode(self, pos, pts):
        _, hnd = self._rot_handle(pts)
        if abs(hnd.x() - pos.x()) < 9 and abs(hnd.y() - pos.y()) < 9:
            return "rotate"
        for q in pts:
            d = math.hypot(q.x() - pos.x(), q.y() - pos.y())
            if d < 9:
                return "scale"
            if d < 26 and not QPolygonF(pts).containsPoint(pos, Qt.FillRule.OddEvenFill):
                return "rotate"          # just outside a corner, like Premiere
        if QPolygonF(pts).containsPoint(pos, Qt.FillRule.OddEvenFill):
            return "move"
        return None

    def start_pick(self, cb):
        self.pick_cb = cb
        self.setCursor(Qt.CursorShape.CrossCursor)

    def mouseDoubleClickEvent(self, e):
        ctl = self.monitor.ctl
        if e.button() == Qt.MouseButton.LeftButton and ctl and not ctl.playing:
            pr = self.monitor.session.project
            for tr in pr.tracks_of("video"):
                if tr.hidden or tr.locked:
                    continue
                for c in pr.clips_on(tr.id):
                    box = ctl.renderer.boxes.get(c.id) if c.kind == "text" else None
                    if box is not None:
                        pts = [self._to_view(q, self.target_rect()) for q in box]
                        if QPolygonF(pts).containsPoint(e.position(), Qt.FillRule.OddEvenFill):
                            self._drag = None
                            ctl._edit_graphic_text(c)
                            return
        super().mouseDoubleClickEvent(e)

    def mousePressEvent(self, e):
        mon = self.monitor
        r = self.target_rect()
        pos = e.position()
        if self.pick_cb is None and self.guides.press(e, r):
            return
        if self.pick_cb is not None:
            cb, self.pick_cb = self.pick_cb, None
            self.unsetCursor()
            if e.button() == Qt.MouseButton.LeftButton and r.contains(pos):
                cb((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
            return
        tool = mon.session.tool
        if tool == "type" and e.button() == Qt.MouseButton.LeftButton and r.contains(pos):
            self.typeClick.emit((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
            return
        if e.button() == Qt.MouseButton.LeftButton and tool in ("rect", "ellipse") and r.contains(pos):
            self._shape_drag = {"key": tool, "p0": QPointF(pos), "p1": QPointF(pos), "r": r}
            return
        if e.button() == Qt.MouseButton.LeftButton and tool == "pen":
            self._pen_press(pos, e.modifiers())
            return
        c = mon.session.primary()
        if (tool == "select" and e.button() == Qt.MouseButton.LeftButton and r.contains(pos)
                and mon.ctl and not mon.ctl.playing):
            # A plain title has a tight rendered box. Layer stacks have a full-frame
            # canvas and use the existing per-layer alpha hit test below.
            s = mon.session
            for tr in s.project.tracks_of("video"):
                if tr.hidden or tr.locked:
                    continue
                for title in s.project.clips_on(tr.id):
                    if title.kind != "text" or title.graphic_layers or not title.enabled:
                        continue
                    box = mon.ctl.renderer.boxes.get(title.id)
                    if box is None or len(box) < 4:
                        continue
                    polygon = QPolygonF([self._to_view(q, r) for q in box])
                    if polygon.containsPoint(pos, Qt.FillRule.OddEvenFill):
                        if title is not c:
                            s.select([title.id])
                            self._drag = dict(mode="move", p0=pos, r=r, title_id=title.id,
                                              x0=title.value("pos_x", s.playhead),
                                              y0=title.value("pos_y", s.playhead))
                            return
                        break
                else:
                    continue
                break
        if c is not None and mon.session.track_locked(c.track_id):
            return
        if c is None or self.box is None or c.kind == "audio":
            if self.zoom and e.button() == Qt.MouseButton.LeftButton:
                self.start_pan(pos)
            return
        if e.button() == Qt.MouseButton.LeftButton and not mon.session.track_locked(c.track_id):
            for q, kx, ky in self.fx_handles(c,self.layer_pts(r)):
                if (pos-q).manhattanLength() < 12:
                    self._drag = dict(mode="fx", pts=self.layer_pts(r), keys=(kx,ky), focus=mon.session.geometry_focus)
                    return
        if e.button() == Qt.MouseButton.LeftButton and self.path_visible():
            ph = self._hit_path_handle(c, pos, r)
            if ph is not None:                    # a motion path handle (Bezier Position key)
                self._drag = {"mode": "path", "t": ph[0], "side": ph[1], "off": ph[2] - pos, "r": r,
                              "spatial": {k: dict(v) for k, v in c.spatial.items()},
                              "split": bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier), "moved": False}
                return
        pts = [self._to_view(self.box[i], r) for i in range(4)]
        if e.button() == Qt.MouseButton.LeftButton:
            h = self._hit_mask(c, pos, pts)
            if h is not None:
                m0, pre = self.mask_target(c)
                self._drag = {"mode": "mask", "h": h, "pts": pts, "uv0": self.to_layer(pos, pts),
                              "m0": m0, "pre": pre}
                return
        if c.graphic_layers and e.button() == Qt.MouseButton.LeftButton:
            from ..graphics import parts
            s = mon.session
            if s.track_locked(c.track_id):
                return
            W, H = s.project.width, s.project.height
            u, v = self.to_layer(pos, pts)
            for item, image, transform, _ in reversed(list(parts(c, W, H, s.playhead))):
                inv, ok = transform.inverted()
                q = inv.map(QPointF(u*W, v*H)).toPoint()
                if not ok or not image.rect().contains(q) or not image.pixelColor(q).alpha():
                    continue
                from ..graphics import inherited
                direct = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
                s.select_graphic(c.id,item["id"] if direct else item.get("group") or item["id"])
                self.update()
                group = [x for x in c.graphic_layers if x is item or
                         (not direct and item.get("group") and x.get("group") == item["group"])]
                if any(inherited(c,x,"locked") for x in group):
                    return
                original = {}
                for member in group:
                    for axis in ("x", "y"):
                        attr = f"layer:{member['id']}:{axis}"
                        ratio = member.get("aspect", W/H)
                        pin = member.get("pin")
                        factor = 1.
                        if axis == "x" and pin in ("Left", "Right"):
                            factor = W/H/ratio
                        if axis == "y" and pin in ("Top", "Bottom"):
                            factor = ratio*H/W
                        original[attr] = (c.value(attr, s.playhead), factor)
                self._drag = dict(mode="graphic", pts=pts, uv0=(u,v), clip=c, values=original)
                return
        ctr = self._pivot_view(pts, r)
        mode = self._hit_mode(pos, pts)
        if mode is None:
            if self.zoom and e.button() == Qt.MouseButton.LeftButton:
                self.start_pan(pos)
            return
        t = mon.session.playhead
        self._drag = {"mode": mode, "p0": pos, "ctr": ctr, "x0": c.value("pos_x", t), "y0": c.value("pos_y", t),
                      "s0": c.value("scale", t), "d0": max(1.0, ((pos.x() - ctr.x()) ** 2 + (pos.y() - ctr.y()) ** 2) ** 0.5),
                      "rot0": c.value("rotation", t),
                      "a0": math.degrees(math.atan2(pos.y() - ctr.y(), pos.x() - ctr.x())), "r": r}

    def mouseMoveEvent(self, e):
        if self.guides.move(e, self.target_rect()):
            return
        d = self._drag
        pos = e.position()
        if d and d["mode"] == "graphic":
            s = self.monitor.session
            c = d["clip"]
            if c is s.primary() and not s.track_locked(c.track_id):
                u, v = self.to_layer(pos, d["pts"])
                for attr, (base, factor) in d["values"].items():
                    delta = u - d["uv0"][0] if attr.endswith(":x") else v - d["uv0"][1]
                    c.set_value(attr, s.playhead, base + delta * factor)
                s.changed.emit()
                self.update()
            return
        if d and d["mode"] == "fx":
            s = self.monitor.session
            cid,fid = d["focus"]
            c = s.project.clip(cid)
            if c and c.effect(fid):
                for key, value in zip(d["keys"],self.to_layer(pos,d["pts"])):
                    if key:
                        if key in ("right","bottom"):
                            value = 1-value
                        lo,hi = (-5,6) if "_" in key else (0,1)
                        c.set_value(f"fx:{fid}:{key}",s.playhead,round(100*min(hi,max(lo,value)),2))
                s.live()
                self.update()
            return
        if self._shape_drag is not None:
            self._shape_drag["p1"] = QPointF(pos)
            self._shape_drag["shift"] = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.update()
            return
        if d is not None and d["mode"] == "path":
            c = self.monitor.session.primary()
            if c is not None:
                r = d["r"]
                w, h = self.render_size
                q = pos + d["off"]
                kx, ky = c.position(d["t"])
                c.set_spatial_handle(d["t"], d["side"], (q.x() - r.x()) / r.width() - kx,
                                     (q.y() - r.y()) / r.height() - ky, both=not d["split"])
                d["moved"] = True
                self.transformEdited.emit()
                self.update()
            return
        if d is not None and d["mode"] == "vertex":
            c = self.monitor.session.primary()
            target = self.mask_target(c)
            if (target and target[0].get("shape") == "path" and target[1] == d["prefix"]
                    and c.id == d["clip"] and d["i"] < len(target[0]["pts"])):
                t = self.monitor.session.playhead
                pl = [list(q) for q in target[0]["pts"]]
                pl[d["i"]] = [round(x, 4) for x in self.to_layer(pos, d["pts"])] + pl[d["i"]][2:]
                c.set_value(target[1]+"pts", t, pl)       # a keyframe at the playhead when Mask Path is animated
                self.transformEdited.emit()
            return
        if d is not None and d["mode"] == "handle":
            c = self.monitor.session.primary()
            target = self.mask_target(c)
            if (target and target[0].get("shape") == "path" and target[1] == d["prefix"]
                    and c.id == d["clip"] and d["i"] < len(target[0]["pts"])):
                from ..model import pt_handles
                t = self.monitor.session.playhead
                pl = [list(q) for q in target[0]["pts"]]
                q = pl[d["i"]]
                u, v = self.to_layer(pos, d["pts"])
                hx, hy = round(u - q[0], 4), round(v - q[1], 4)
                ox, oy, ix, iy = pt_handles(q)
                if e.modifiers() & Qt.KeyboardModifier.AltModifier or len(q) >= 6:   # Alt: break the handles
                    ox, oy, ix, iy = (hx, hy, ix, iy) if d["side"] == "o" else (ox, oy, hx, hy)
                    pl[d["i"]] = [q[0], q[1], ox, oy, ix, iy]
                else:
                    pl[d["i"]] = [q[0], q[1], hx, hy] if d["side"] == "o" else [q[0], q[1], -hx, -hy]
                c.set_value(target[1]+"pts", t, pl)
                self.transformEdited.emit()
            return
        if d is not None and d["mode"] == "pen_new":
            if self._pen and math.hypot(pos.x() - d["p0"].x(), pos.y() - d["p0"].y()) > 3:
                q = self._pen[-1]
                u, v = self.to_layer(pos, d["pts"])
                self._pen[-1] = [q[0], q[1], round(u - q[0], 4), round(v - q[1], 4)]
            self._hover = QPointF(pos)
            self.update()
            return
        if d is not None and d["mode"] == "mask":
            self._mask_drag(d, pos, e.modifiers())
            return
        if d is None and (self.pick_cb is not None or self.monitor.session.tool in ("pen", "rect", "ellipse")):
            self.setCursor(Qt.CursorShape.CrossCursor)
            if self._pen:
                self._hover = QPointF(pos)
                self.update()
            return
        if d is None:
            cur = Qt.CursorShape.ArrowCursor
            if self.monitor.session.tool == "type":
                cur = Qt.CursorShape.IBeamCursor
            elif self.box is not None and len(self.box) >= 4 and self.monitor.session.primary() is not None:
                r = self.target_rect()
                bp = [self._to_view(self.box[i], r) for i in range(4)]
                mh = self._hit_mask(self.monitor.session.primary(), pos, bp)
                if mh is not None:
                    cur = {"c": Qt.CursorShape.SizeAllCursor, "l": Qt.CursorShape.SizeHorCursor,
                           "r": Qt.CursorShape.SizeHorCursor, "t": Qt.CursorShape.SizeVerCursor,
                           "b": Qt.CursorShape.SizeVerCursor}.get(mh, Qt.CursorShape.SizeFDiagCursor)
                else:
                    mode = self._hit_mode(pos, bp)
                    cur = {"rotate": Qt.CursorShape.CrossCursor, "scale": Qt.CursorShape.SizeFDiagCursor,
                           "move": Qt.CursorShape.SizeAllCursor}.get(mode, cur)
            self.setCursor(cur)
            return
        c = self.monitor.session.primary()
        if c is None:
            return
        t = self.monitor.session.playhead
        r = d["r"]
        if d["mode"] == "move":
            if d.get("title_id", c.id) != c.id or self.monitor.session.track_locked(c.track_id):
                return
            nx = d["x0"] + (pos.x() - d["p0"].x()) / r.width()
            ny = d["y0"] + (pos.y() - d["p0"].y()) / r.height()
            if abs(nx - 0.5) < 0.01:
                nx = 0.5
            if abs(ny - 0.5) < 0.01:
                ny = 0.5
            c.set_value("pos_x", t, round(nx, 4))
            c.set_value("pos_y", t, round(ny, 4))
        elif d["mode"] == "rotate":
            ang = math.degrees(math.atan2(pos.y() - d["ctr"].y(), pos.x() - d["ctr"].x()))
            d["acc"] = d.get("acc", 0.0) + (ang - d["a0"] + 180) % 360 - 180   # can spin past ±180°
            d["a0"] = ang
            rot = d["rot0"] + d["acc"]
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                rot = round(rot / 15) * 15        # Shift: 15° steps
            c.set_value("rotation", t, round(rot, 2))
        else:
            dist = ((pos.x() - d["ctr"].x()) ** 2 + (pos.y() - d["ctr"].y()) ** 2) ** 0.5
            c.set_value("scale", t, round(max(0.02, d["s0"] * dist / d["d0"]), 4))
        self.transformEdited.emit()

    def mouseReleaseEvent(self, e):
        if self.guides.release(e, self.target_rect()):
            return
        if self._shape_drag is not None:
            d, self._shape_drag = self._shape_drag, None
            r = d["r"]
            rr = self._shape_rect(d, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            c = rr.center()
            cx, cy = (c.x() - r.x()) / r.width(), (c.y() - r.y()) / r.height()
            if rr.width() < 4 and rr.height() < 4:          # a click: default size at that spot
                self.shapeDrawn.emit(d["key"], round(cx, 4), round(cy, 4), 0.0, 0.0)
            else:
                self.shapeDrawn.emit(d["key"], round(cx, 4), round(cy, 4),
                                     round(max(0.005, rr.width() / r.width()), 4),
                                     round(max(0.005, rr.height() / r.height()), 4))
            self.update()
            return
        if self._drag is not None:
            d, self._drag = self._drag, None
            if d["mode"] == "path" and not d["moved"]:
                return
            if d["mode"] != "pen_new":
                self.transformDone.emit()

    def cancel_path_drag(self) -> bool:
        """Esc while dragging a motion path handle: the path goes back, no undo step."""
        d = self._drag
        if d is None or d.get("mode") != "path":
            return False
        self._drag = None
        c = self.monitor.session.primary()
        if c is not None:
            c.spatial = d["spatial"]
            self.monitor.session.commit()
        self.update()
        return True


class ProgramMonitor(QWidget):
    def __init__(self, session, controller):
        super().__init__()
        self.session = session
        self.ctl = controller   # MainWindow: play, step, seek, export_frame...
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        from ..multicam import CameraGrid
        self.view = ProgramView(self)
        row = QHBoxLayout()
        self.cameras = CameraGrid(self)
        row.addWidget(self.cameras,1)
        row.addWidget(self.view,1)
        v.addLayout(row,1)
        self.mc = QToolButton()
        self.mc.setText("MC")
        self.mc.setObjectName("Toggle")
        self.mc.setCheckable(True)
        self.mc.setToolTip("Toggle Multi-Camera View · Click or press 1–9 to switch, play to cut")
        self.mc.toggled.connect(self.cameras.toggle)
        self.scrub = Scrubber()
        self.tc = Timecode(self.scrub)
        self.quality = _MonitorCombo()
        self.quality.addItems(RESOLUTIONS)
        self.quality.center_items()
        self.quality.setToolTip("Select Playback Resolution (lower for smoother playback)")
        self.quality.setFixedWidth(74)
        # Paused Resolution (wrench menu): what a still frame is drawn at, apart from playback (like Premiere)
        self.paused_quality = QComboBox(self)
        self.paused_quality.addItems(RESOLUTIONS)
        self.paused_quality.hide()
        st = settings()
        self.quality.setCurrentIndex(min(len(RESOLUTIONS) - 1, st.value("program/playbackRes", 0, type=int)))
        self.paused_quality.setCurrentIndex(min(len(RESOLUTIONS) - 1, st.value("program/pausedRes", 0, type=int)))
        self.quality.currentIndexChanged.connect(lambda i: settings().setValue("program/playbackRes", i))
        self.paused_quality.currentIndexChanged.connect(lambda i: settings().setValue("program/pausedRes", i))
        self.adaptive = AdaptivePlayback()
        self.adaptive.reset(self.quality.currentIndex())
        self.quality.currentIndexChanged.connect(self.adaptive.reset)
        self.quality.currentIndexChanged.connect(self.update_quality_tip)
        self.update_quality_tip()
        self.dropped = DroppedFrames("program")
        self.proxy = QToolButton()
        self.proxy.setObjectName("Toggle")
        self.proxy.setText("Proxy")
        self.proxy.setCheckable(True)
        self.proxy.setToolTip("Toggle proxies (create them in the Project panel)")
        self.dur = QLabel("00:00:00:00")
        self.dur.setObjectName("Duration")
        self.zoom = _zoom_combo(self.view)
        # Settings (wrench), like Premiere's monitor settings menu
        _settings(self)
        v.addLayout(_info_row(self.tc, self.dropped, self.zoom, None, self.quality, self.wrench, self.mc, self.proxy,
                              self.dur))
        # Comparison View bar (shown while comparing)
        self.ref_t = 0.0
        self.compare_bar = QWidget()
        cb = QHBoxLayout(self.compare_bar)
        cb.setContentsMargins(10, 2, 10, 0)
        cb.setSpacing(4)
        lab = QLabel("Reference")
        lab.setObjectName("Dim")
        self.ref_tc = QLabel("00:00:00:00")
        self.ref_tc.setObjectName("TimecodeSmall")
        cb.addWidget(lab)
        cb.addWidget(self.ref_tc)
        for ic, tip, fn in (("prev_edit", "Previous shot as reference", lambda: self._ref_step(-1)),
                            ("next_edit", "Next shot as reference", lambda: self._ref_step(1))):
            b = _tbtn(ic, tip)
            b.clicked.connect(fn)
            cb.addWidget(b)
        here = QToolButton()
        here.setText("Set to Playhead")
        here.setObjectName("Toggle")
        here.clicked.connect(lambda: self.set_ref(self.session.playhead))
        cb.addWidget(here)
        cb.addStretch(1)
        self.compare_mode = QComboBox()
        self.compare_mode.addItem("Side by Side", "side")
        self.compare_mode.addItem("Vertical Split", "split")
        self.compare_mode.currentIndexChanged.connect(self._compare_mode_changed)
        cb.addWidget(self.compare_mode)
        self.compare_bar.hide()
        v.addWidget(self.compare_bar)
        self.scrub.seek.connect(lambda t: self.ctl.seek(t))
        _add_scrubber(v, self.scrub)
        self.scrub.marks.connect(self.set_marks)
        self.transport, btns = _transport("program", [
            ("marker", "Add Marker (M)", lambda: self.session.add_marker()),
            ("in", "Mark In (I)", lambda: self.ctl.program_mark("in")),
            ("out", "Mark Out (O)", lambda: self.ctl.program_mark("out")),
            None,
            ("prev_edit", "Go to Previous Edit Point (↑)", lambda: self.ctl.jump_edit(-1)),
            ("step_back", "Step Back 1 Frame (←)", lambda: self.ctl.step(-1)),
            ("play", "Play / Stop (Space)", lambda: self.ctl.toggle_play()),
            ("step_fwd", "Step Forward 1 Frame (→)", lambda: self.ctl.step(1)),
            ("next_edit", "Go to Next Edit Point (↓)", lambda: self.ctl.jump_edit(1)),
            None,
            ("lift", "Lift (;) — remove In–Out from targeted tracks, leave a gap", lambda: self.ctl.lift()),
            ("extract", "Extract (') — remove In–Out and close the gap", lambda: self.ctl.extract()),
            ("camera", "Export Frame (Ctrl+Shift+E)", lambda: self.ctl.export_frame()),
            ("safe", "Safe Margins", self._toggle_safe),
            ("compare", "Comparison View — compare with a reference frame (for shot matching)", self.toggle_compare),
        ])
        self.btn_fullscreen = _tbtn("expand_view", "Full Screen (Ctrl+`) — Esc to leave", self)
        self.btn_fullscreen.clicked.connect(lambda: self.ctl.toggle_fullscreen())
        self.btn_fullscreen.setCheckable(True)
        self.btn_compare = btns["compare"]
        self.btn_compare.setCheckable(True)
        self.btn_compare.setIcon(theme.icon("compare", 18, "#b4b4b4", theme.ACCENT_2))
        self.btn_play = btns["play"]
        self.btn_safe = btns["safe"]
        self.btn_safe.setCheckable(True)
        self.btn_safe.setIcon(theme.icon("safe", 18, "#b4b4b4", theme.ACCENT_2))
        v.addWidget(self.transport)

    compareChanged = pyqtSignal()

    def step(self, n):
        self.ctl.step(n)

    def set_marks(self, start, end):
        pr = self.session.project
        if (start, end) != (pr.in_point, pr.out_point):
            pr.in_point, pr.out_point = start, end
            self.session.commit()

    def _toggle_hw(self):
        from .. import playback
        playback.set_hw_enabled(not playback.hw_enabled())
        self.ctl.stop()
        self.ctl._drop_idle_gpu()
        self.ctl.timeline.close_waves()
        self.ctl._configure_gpu()
        self.ctl.renderer.clear()          # reopen the decoders the new way
        self.ctl.request_render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # These options also live in Settings. Keep timecode and wrench visible.
        for control, limit in ((self.dur, 310), (self.proxy, 540), (self.mc, 466),
                               (self.quality, 390), (self.zoom, 268)):
            control.setVisible(self.width() >= limit)

    def _fill_settings(self):
        """The wrench menu: playback resolution and the monitor's view options."""
        m = self.settings_menu
        m.clear()
        for title, combo in (("Playback Resolution", self.quality), ("Paused Resolution", self.paused_quality)):
            res = m.addMenu(title)
            for i in range(combo.count()):
                a = res.addAction(combo.itemText(i), lambda i=i, c=combo: c.setCurrentIndex(i))
                a.setCheckable(True)
                a.setChecked(i == combo.currentIndex())
        _compact_zoom(self, m)
        auto = m.addAction("Adaptive Playback")
        auto.setCheckable(True)
        auto.setChecked(self.adaptive.enabled)
        auto.toggled.connect(self.set_adaptive)
        m.addAction(self.quality_status()).setEnabled(False)
        m.addSeparator()
        a = m.addAction("Show Dropped Frame Indicator", lambda: self.dropped.set_enabled(not self.dropped.enabled()))
        a.setCheckable(True)
        a.setChecked(self.dropped.enabled())
        g = self.view.guides
        for text, key in (("Show Rulers", "show_rulers"), ("Show Guides", "show_guides"), ("Lock Guides", "locked")):
            a = m.addAction(text, lambda k=key: g.set_option(k, not getattr(g, k)))
            a.setCheckable(True)
            a.setChecked(getattr(g, key))
        m.addAction("Add Guide…", self.add_guide)
        m.addAction("Clear Guides", g.clear).setEnabled(bool(g.items()))
        m.addSeparator()
        for text, btn, fn in (("Safe Margins", self.btn_safe, self._toggle_safe),
                              ("Comparison View", self.btn_compare, self.toggle_compare),
                              ("Enable Proxies", self.proxy, self.proxy.toggle)):
            a = m.addAction(text, fn)
            a.setCheckable(True)
            a.setChecked(btn.isChecked())
        from .. import playback
        a = m.addAction("Hardware Decoding (GPU)", self._toggle_hw)
        a.setCheckable(True)
        a.setChecked(playback.hw_enabled())
        a.setToolTip("Allow hardware decoding and GPU Preview. Software decoding remains available.")
        if os.name == "nt" or os.sys.platform.startswith("linux"):
            def prefer_avc(on):
                from ..recent import settings
                settings().setValue("prefer_gpu_avc", on)
                self.ctl.stop()
                self.ctl.renderer.clear()
                self.ctl.request_render()

            a = m.addAction("Prefer GPU for H.264 Playback", prefer_avc)
            a.setCheckable(True)
            a.setChecked(playback.prefer_gpu_avc())
            a.setEnabled(playback.hw_enabled() and os.getenv("ASTROCUT_HW_DECODE") is None)
            a.setToolTip("Request GPU decoding for H.264 as well. Software remains available on failure.")

        if os.sys.platform.startswith("linux"):
            menu = m.addMenu("GPU Preview")
            for mode, label in (("auto", "Auto (recommended)"), ("on", "On"), ("off", "Off")):
                item = menu.addAction(label, lambda checked=False, value=mode: self.ctl.set_gpu_mode(value))
                item.setCheckable(True)
                item.setChecked(self.ctl.gpu_mode == mode)
                item.setEnabled(os.getenv("ASTROCUT_GPU_PREVIEW") not in ("0", "1"))
        if os.name == "nt":
            menu = m.addMenu("GPU Preview")
            menu.setEnabled(playback.hw_enabled() and not os.getenv("ASTROCUT_CPU_RUNNER"))
            forced = os.getenv("ASTROCUT_GPU_PREVIEW") in ("0", "1")
            for mode, label in (("auto", "Auto (recommended)"), ("on", "On"), ("off", "Off")):
                item = menu.addAction(label, lambda checked=False, value=mode: self.ctl.set_gpu_mode(value))
                item.setCheckable(True)
                item.setChecked(self.ctl.gpu_mode == mode)
                item.setEnabled(not forced)
            menu.addSeparator()
            limits = menu.addMenu("Preview Size")
            current = self.ctl.gpu_cap if self.ctl.gpu_native else "fit"
            for value, title in (("fit", "Lightweight (960 px)"),
                                 ("qhd", "2K QHD (2560 × 1440)"),
                                 ("dci", "DCI 2K (2048 × 1080)"),
                                 ("native", "Use Sequence Resolution (up to 4K)")):
                option = limits.addAction(title, lambda checked=False, cap=value: self.ctl.set_gpu_cap(cap))
                option.setCheckable(True)
                option.setChecked(value == current)
                option.setToolTip("Fit inside this size without stretching. Choose Full for maximum detail. "
                                  "Sequence and export sizes stay unchanged.")
            if forced:
                menu.addAction("Set by ASTROCUT_GPU_PREVIEW").setEnabled(False)
            elif self.ctl.gpu_mode == "auto":
                menu.addAction(self.ctl.gpu_device or "Checking video decoder…").setEnabled(False)
            if self.ctl.gpu_preview_enabled:
                gpu = self.ctl.gpu_preview
                status = self.ctl.gpu_preview_status
                if gpu:
                    status = (f"D3D11 · {gpu.display_mode} · {gpu.key[2][0]}×{gpu.key[2][1]}"
                              f" · {len(gpu.streams)} layer(s) · {gpu.frames} frames")
                    if gpu.reused:
                        status += " · reused"
                    elif gpu.primed:
                        status += " · primed"
                    if gpu.prefetched:
                        status += f" · {gpu.prefetched} preloaded"
                if status:
                    m.addAction(status[:100]).setEnabled(False)
        from . import playback_diagnostics
        m.addAction("Playback Diagnostics…", lambda: playback_diagnostics.show(self.ctl))
        from .. import seekproxy
        a = m.addAction("Scrub with Seek Proxies", lambda: seekproxy.set_enabled(not seekproxy.enabled()))
        a.setCheckable(True)
        a.setChecked(seekproxy.enabled())
        a.setToolTip("Hard-to-seek videos (long GOP, 4K, HEVC) get a small copy in the background; dragging the "
                     "playhead shows it, the frame you stop on comes from the original")
        m.addSeparator()
        m.addAction("Export Frame…", lambda: self.ctl.export_frame())
        m.addAction("Full Screen", lambda: self.ctl.toggle_fullscreen())
        m.addAction("Zoom to Fit", lambda: self.zoom.setCurrentIndex(0))
        mc = m.addAction("Multi-Camera View", self.mc.toggle)
        mc.setCheckable(True)
        mc.setChecked(self.mc.isChecked())
        from ..multicam import current, paired_audio, follow_video
        angle = current(self.session)
        audio = paired_audio(self.session.project, angle)
        follow = m.addAction("Audio Follows Video")
        follow.setCheckable(True)
        follow.setEnabled(bool(audio and not self.session.track_locked(audio.track_id)))
        follow.setChecked(bool(audio and audio.follow_track))
        follow.triggered.connect(lambda on: follow_video(self.session, angle, on))
        m.addAction("Edit Cameras…", self.cameras.edit_cameras).setEnabled(bool(angle and angle.seq_ref))
        m.addAction("Button Editor…", self.transport.edit)

    def toggle_compare(self):
        on = not self.view.compare
        self.view.compare = self.compare_mode.currentData() if on else ""
        self.btn_compare.setChecked(on)
        self.compare_bar.setVisible(on)
        if on:
            self._ref_step(-1, from_t=self.session.playhead)   # default: the previous shot
        self.view.ref_image = None if not on else self.view.ref_image
        self.compareChanged.emit()
        self.view.update()

    def _compare_mode_changed(self):
        if self.view.compare:
            self.view.compare = self.compare_mode.currentData()
            self.compareChanged.emit()
            self.view.update()

    def set_ref(self, t: float):
        self.ref_t = max(0.0, t)
        self.ref_tc.setText(self.session.project.clock.show(self.ref_t))
        self.compareChanged.emit()

    def _ref_step(self, direction, from_t=None):
        """Move the reference to the middle of the previous / next shot (clip on the top-most video track)."""
        pr = self.session.project
        t = self.ref_t if from_t is None else from_t
        shots = sorted({(round(c.start, 4), round(c.end, 4)) for c in pr.clips
                        if c.kind in ("video", "image", "color")})
        cur = next((s for s in shots if s[0] <= t < s[1]), None)
        if direction < 0:
            cands = [s for s in shots if s[1] <= (cur[0] if cur else t) + 1e-6]
            pick = cands[-1] if cands else (cur or (shots[0] if shots else None))
        else:
            cands = [s for s in shots if s[0] >= (cur[1] if cur else t) - 1e-6]
            pick = cands[0] if cands else (cur or (shots[-1] if shots else None))
        self.set_ref((pick[0] + pick[1]) / 2 if pick else t)

    def _toggle_safe(self):
        self.view.safe = not self.view.safe
        self.btn_safe.setChecked(self.view.safe)
        self.view.update()

    def set_playing(self, on: bool):
        self.btn_play.setIcon(theme.icon("pause" if on else "play", 22, "#d0d0d0"))

    def scale(self, playing: bool = True) -> float:
        """Playback Resolution while playing, Paused Resolution when stopped."""
        level = self.adaptive.level if playing else self.paused_quality.currentIndex()
        return 1.0 / (2 ** level)

    def set_adaptive(self, enabled):
        self.adaptive.enabled = enabled
        self.adaptive.reset(self.quality.currentIndex())
        self.update_quality_tip()

    def update_quality_tip(self):
        label = "Adaptive Playback" if self.adaptive.enabled else "Playback Resolution"
        tip = f"{label} · {self.quality_status()}"
        self.quality.setToolTip(tip)
        if hasattr(self, "wrench"):
            self.wrench.setToolTip("Settings · " + tip)

    def quality_status(self):
        return f"Effective playback: {RESOLUTIONS[self.adaptive.level]} · {self.adaptive.reason}"

    def add_guide(self, values=None):
        """Add Guide… (``values`` = (orientation, position px) skips the dialog)."""
        pr = self.session.project
        if values is None:
            dlg = AddGuideDialog(pr.width, pr.height, self)
            if not dlg.exec():
                return
            values = dlg.value()
        self.view.guides.add(*values)
