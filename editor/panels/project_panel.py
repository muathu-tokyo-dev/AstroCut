"""Project panel: kho media có Bin (thư mục), xem dạng danh sách hoặc lưới, tìm kiếm, proxy."""
from __future__ import annotations

import os
import subprocess
from collections import OrderedDict
from functools import lru_cache
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import html
from urllib.parse import quote, unquote

from PyQt6.QtCore import (QEvent, QItemSelectionModel, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl,
                          pyqtSignal)
from PyQt6.QtGui import QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView,
                             QListWidget, QListWidgetItem, QMenu, QMessageBox, QSlider, QStackedWidget, QStyle,
                             QStyledItemDelegate, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from PyQt6.QtWidgets import QApplication
from .project_search import FindDialog, matches, metadata
from .. import ffmpeg_utils as fu
from .. import recent, seekproxy, tempfiles, theme
from .. import synthetic as sy
from ..model import MediaInfo, bin_join, bin_leaf, bin_parent, bin_within, media_kind_from_ext
from ..session import Session
from ..timecode import source_clock
from ..timeline import MEDIA_MIME, WAVE_RATE, fmt_tc, wave_key

ROLE_LABEL = Qt.ItemDataRole.UserRole + 8
ROLE_PROXY = Qt.ItemDataRole.UserRole + 9
ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_BIN = Qt.ItemDataRole.UserRole + 1
ROLE_TIP = Qt.ItemDataRole.UserRole + 2
ROLE_BADGE = Qt.ItemDataRole.UserRole + 5     # Icon / Freeform View: what the item is (small icon on the thumbnail)
ROLE_NAME = Qt.ItemDataRole.UserRole + 6      # Icon / Freeform View: the name under the thumbnail
ROLE_DUR = Qt.ItemDataRole.UserRole + 7       # … and the duration on it
# a drag inside the Project panel carries the item keys ("bin:<path>" for a bin) besides MEDIA_MIME (Timeline)
PROJECT_MIME = "application/x-astrocut-project-items"
BIN_COLOR = "#e8a23c"      # Premiere's Mango: bins

# List View columns; the editable ones map to MediaInfo / subclip fields (Name -> label / name)
# stored in this order; shown like Premiere: Name, Frame Rate, Media Start, Media End, then the rest (SHOWN)
COLUMNS = ["Name", "Type", "Duration", "Frame Size", "Frame Rate", "Scene", "Shot", "Description", "Log Note",
           "Media Start", "Media End", "Status", "Proxy", "Proxy File Path"]
SHOWN = [0, 4, 9, 10, 1, 2, 3, 5, 6, 7, 8, 11, 12, 13]
META_COLS = {0: "label", 5: "scene", 6: "shot", 7: "description", 8: "log_note"}
# badge on an Icon View thumbnail: (icon names drawn side by side, tooltip type word)
BADGES = {"av": ("camera", "audio"), "video": ("camera",), "audio": ("audio",), "image": ("grid",),
          "sequence": ("filmstrip",), "item": ("new",), "subclip": ("camera",)}


@lru_cache(maxsize=1024)
def _catalog_time(clock, seconds, duration=False):
    """Reuse labels only for identical immutable rate, mode, offset and time."""
    return clock.show(seconds, duration=duration)


def fps_text(fps: float) -> str:
    """Frame Rate column: "30 fps", "29.97 fps" (like Premiere, no trailing zeros)."""
    return f"{round(float(fps), 3):g} fps"


def channels_text(n: int) -> str:
    return {1: "Mono", 2: "Stereo", 6: "5.1"}.get(n, f"{n} channels")


def audio_format(m) -> str:
    """'44100 Hz - Stereo' (empty when unknown: media imported before these facts were read)."""
    sr, ch = getattr(m, "sample_rate", 0), getattr(m, "channels", 0)
    if not sr:
        return ""
    return f"{sr} Hz" + (f" - {channels_text(ch)}" if ch else "")


TILE_PAD, NAME_H = 4, 22      # Icon / Freeform card: space above the thumbnail, name row under it


def tile_rects(view, rect: QRect) -> tuple[QRect, QRect]:
    """(thumbnail, name row) of an Icon / Freeform card drawn in `rect`."""
    isz = view.iconSize()
    tw, th = min(isz.width(), max(8, rect.width() - 4)), isz.height()
    x = rect.x() + (rect.width() - tw) // 2
    thumb = QRect(x, rect.y() + TILE_PAD, tw, th)
    return thumb, QRect(x, thumb.bottom() + 4, tw, NAME_H - 4)


class _BadgeDelegate(QStyledItemDelegate):
    """Icon / Freeform View card, like Premiere: the thumbnail (letterboxed on black), type badges at its bottom
    left (audio only, video with sound, sequence, item…), the duration at its bottom right, the name under it;
    a blue frame when selected, a lighter card under the mouse or under a drag. Bins are a big folder. The name
    is renamed in place (F2 / Enter)."""
    panel = None

    def sizeHint(self, option, index):
        w = option.widget
        isz = w.iconSize() if w is not None else QSize(150, 84)
        return QSize(isz.width() + 12, isz.height() + TILE_PAD + NAME_H + 4)

    def paint(self, painter, option, index):
        view = option.widget
        if view is None:
            return super().paint(painter, option, index)
        r = option.rect
        thumb, name_r = tile_rects(view, r)
        st = option.state
        sel = bool(st & QStyle.StateFlag.State_Selected)
        hover = bool(st & QStyle.StateFlag.State_MouseOver)
        hint = index.data(ROLE_PATH) is not None and getattr(view, "_hint_key", None) == index.data(ROLE_PATH)
        is_bin = index.data(ROLE_BIN) is not None
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if hover or hint:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2e2e2e" if not hint else "#33404d"))
            painter.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        offline = fg is not None and QColor(fg.color() if hasattr(fg, "color") else fg).name() == QColor(OFFLINE_TEXT).name()
        if is_bin:
            s = int(min(thumb.width(), thumb.height()) * 0.78)
            pm = theme.icon("folder", s, BIN_COLOR).pixmap(s, s)
            painter.drawPixmap(thumb.x() + (thumb.width() - s) // 2, thumb.y() + (thumb.height() - s) // 2, pm)
        else:
            painter.fillRect(thumb, QColor("#3a1512" if offline else "#101010"))
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QIcon) and not icon.isNull():
                big = max(icon.availableSizes() or [QSize(32, 32)], key=lambda z: z.width())
                if max(big.width(), big.height()) >= 96:     # a picture: fill the thumbnail, keep its shape
                    pm = icon.pixmap(big)
                    pm = pm.scaled(thumb.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                else:                       # a type glyph (no picture yet, generated items): small, centered
                    s = min(48, thumb.height() - 8)
                    pm = icon.pixmap(QSize(s, s))
                    pm = pm.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap(thumb.x() + (thumb.width() - pm.width()) // 2,
                                   thumb.y() + (thumb.height() - pm.height()) // 2, pm)
            g = 14
            names = BADGES.get(index.data(ROLE_BADGE) or "", ())
            if names:
                bw, bh = len(names) * g + 4, g + 4
                bx, by = thumb.x() + 3, thumb.bottom() - bh - 2
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(0, 0, 0, 170))
                painter.drawRoundedRect(bx, by, bw, bh, 3, 3)
                for k, name in enumerate(names):
                    painter.drawPixmap(bx + 2 + k * g, by + 2, theme.icon(name, g, "#e8e8e8").pixmap(g, g))
            proxy = index.data(ROLE_PROXY)
            if proxy and not offline:
                flag = QRect(thumb.right()-41, thumb.top()+6, 39, 16)
                painter.fillRect(flag, QColor("#195783" if proxy == "Attached" else "#833628"))
                painter.setPen(QColor(theme.TEXT_BRIGHT))
                painter.drawText(flag, Qt.AlignmentFlag.AlignCenter, "Proxy" if proxy == "Attached" else "Lost")
            dur = index.data(ROLE_DUR) or ""
            if dur:
                f = painter.font()
                f.setPixelSize(10)
                painter.setFont(f)
                fm = painter.fontMetrics()
                dw = fm.horizontalAdvance(dur) + 8
                dr = QRect(thumb.right() - dw - 2, thumb.bottom() - 17, dw, 15)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(0, 0, 0, 170) if not offline else QColor(OFFLINE_TEXT))
                painter.drawRoundedRect(dr, 3, 3)
                painter.setPen(QColor("#f0f0f0"))
                painter.drawText(dr, Qt.AlignmentFlag.AlignCenter, dur)
                painter.setFont(option.font)
        if index.data(ROLE_LABEL):
            painter.fillRect(thumb.x(), thumb.y(), thumb.width(), 4, QColor(index.data(ROLE_LABEL)))
        if sel:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.PLAYHEAD), 2))
            painter.drawRoundedRect(thumb.adjusted(-1, -1, 1, 1), 3, 3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.SELECTION))
            painter.drawRoundedRect(name_r.adjusted(-2, 0, 2, 0), 3, 3)
        name = index.data(ROLE_NAME) or (index.data(Qt.ItemDataRole.DisplayRole) or "").split("\n")[0]
        painter.setPen(QColor(OFFLINE_TEXT) if offline else QColor(theme.TEXT_BRIGHT if sel else theme.TEXT))
        painter.setFont(option.font)
        painter.drawText(name_r.adjusted(2, 0, -2, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(8, name_r.width() - 4)))
        painter.restore()

    # ---- rename in place
    def createEditor(self, parent, option, index):
        e = QLineEdit(parent)
        e.setObjectName("RenameEditor")
        return e

    def setEditorData(self, editor, index):
        editor.setText(index.data(ROLE_NAME) or "")
        editor.selectAll()

    def updateEditorGeometry(self, editor, option, index):
        view = option.widget
        if view is not None:
            editor.setGeometry(tile_rects(view, option.rect)[1].adjusted(-2, -2, 2, 2))

    def setModelData(self, editor, model, index):
        key, text = index.data(ROLE_PATH), editor.text()
        if self.panel is not None and key and text.strip() != (index.data(ROLE_NAME) or ""):
            QTimer.singleShot(0, lambda: self.panel.apply_rename(key, text))
SCRUB_FRAMES = 20
THUMB_MIN, THUMB_MAX = 80, 300      # Icon View thumbnail width range (slider)
VIEW_ICON, VIEW_LIST, VIEW_FREE = 0, 1, 2


class Assets(QObject):
    """Ảnh thu nhỏ, dạng sóng âm, proxy — tạo ở luồng nền."""
    updated = pyqtSignal(str)
    _thumb = pyqtSignal(str, str, int)
    _thumbFinished = pyqtSignal()
    _wave = pyqtSignal(str, int, object, int)
    _sprite = pyqtSignal(str, str, int)
    scrubReady = pyqtSignal(str)
    proxyDone = pyqtSignal(str, str, bool)
    seekProxyReady = pyqtSignal(str, str)
    _seek_done = pyqtSignal(str, str, int)

    def __init__(self):
        super().__init__()
        self.thumbs: dict[str, QPixmap] = {}
        self.waves: dict = {}
        self.show_thumbs = True
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.tmp = tempfiles.make("assets")
        self._started: set[str] = set()
        self._thumb.connect(self._on_thumb)
        self._thumbFinished.connect(self._next_thumb)
        self._tickets = {}
        self._pending = OrderedDict()
        self._running = 0
        self._closed = False
        self._wave.connect(self._on_wave)
        self._generation = {}
        self._stamps = {}
        self.scrub: dict[str, QPixmap] = {}       # path -> SCRUB_FRAMES frames side by side
        self._scrub_started: set[str] = set()
        self._sprite.connect(self._on_sprite)
        # seek proxies of hard-to-seek videos (seekproxy.py): one at a time, low priority, own worker
        self.seek_proxies: dict[str, str] = {}
        self._seek_started: set[str] = set()
        self.proxy_pool = ThreadPoolExecutor(max_workers=1)
        self._seek_done.connect(self._on_seek_proxy)
        self.proxy_pool.submit(seekproxy.prune)

    def shutdown(self):
        """Stop the background jobs and delete the thumbnails / waveform files (window closing)."""
        self._closed = True
        self._pending.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.proxy_pool.shutdown(wait=False, cancel_futures=True)
        seekproxy.stop_all()
        tempfiles.remove(self.tmp)

    def request_seek_proxy(self, m: MediaInfo):
        """Make (or find) the seek proxy of a video whose far seeks are slow (long GOP, > 1080p, HEVC…)."""
        if m.kind != "video" or m.path in self._seek_started or not seekproxy.enabled():
            return
        self._seek_started.add(m.path)
        path = m.path
        generation = self._generation.get(path, 0)

        def job():
            have = seekproxy.existing(m.path)
            if have is None and seekproxy.needed(m):
                have = seekproxy.make(m.path)
            if have:
                self._seek_done.emit(path, have, generation)
        self.proxy_pool.submit(job)

    def _on_seek_proxy(self, path, out, generation):
        if generation != self._generation.get(path, 0):
            return
        self.seek_proxies[path] = out
        self.seekProxyReady.emit(path, out)

    def request_scrub(self, m: MediaInfo):
        if m.kind != "video" or m.path in self._scrub_started:
            return
        self._scrub_started.add(m.path)
        path = m.path
        generation = self._generation.get(path, 0)

        def job():
            out = os.path.join(self.tmp, f"{abs(hash(path))}_{generation}_scrub.jpg")
            if fu.scrub_sprite(m.path, out, m.duration, SCRUB_FRAMES):
                self._sprite.emit(path, out, generation)
        self.pool.submit(job)

    def _on_sprite(self, path, jpg, generation):
        if generation != self._generation.get(path, 0):
            return
        pm = QPixmap(jpg)
        if not pm.isNull():
            self.scrub[path] = pm
            self.scrubReady.emit(path)

    def scrub_frame(self, path: str, frac: float) -> QPixmap | None:
        """The frame at `frac` (0..1) of the file, with a thin position bar (hover scrub)."""
        pm = self.scrub.get(path)
        if pm is None:
            return None
        w = pm.width() // SCRUB_FRAMES
        i = max(0, min(SCRUB_FRAMES - 1, int(frac * SCRUB_FRAMES)))
        fr = pm.copy(i * w, 0, w, pm.height())
        p = QPainter(fr)
        p.fillRect(0, fr.height() - 4, fr.width(), 4, QColor(0, 0, 0, 160))
        p.fillRect(0, fr.height() - 4, int(fr.width() * max(0.0, min(1.0, frac))), 4, QColor(theme.ACCENT))
        p.end()
        return fr

    def nest_wave(self, project, c):
        from ..model import Project
        from ..preview import digest
        key = digest((c.seq_ref, project.packed, [(m.path, m.offline, m.channels_mode, m.fps)
                                                  for m in project.media.values()]))
        if key not in self._started:
            self._started.add(key)
            sub = project.nest_project(c)
            if sub:
                self.pool.submit(self._nested_job, key, Project.from_dict(project.to_dict()).nest_project(c))
        return self.waves.get(key)

    def _nested_job(self, key, sub):
        import tempfile
        with tempfile.TemporaryDirectory(dir=self.tmp) as folder:
            wav = os.path.join(folder, "child.wav")
            if fu.run(fu.build_audio_mix_command(sub, wav, folder)).returncode == 0:
                self.waves[key] = fu.waveform(wav, WAVE_RATE, duration=sub.duration())
                self.updated.emit(key)

    def request_generated(self, path: str):
        """Waveform of a generated sound ("syn:…": a Bars and Tone tone, Counting Leader blips)."""
        if path in self._started:
            return
        self._started.add(path)
        self.pool.submit(self._wave_job, path, 0, self._generation.get(path, 0))

    def changed_sources(self, media):
        from ..preview import stamp
        changed = False
        for path, m in media.items():
            sig = stamp(path)
            if self._stamps.setdefault(path, sig) == sig:
                continue
            self._stamps[path] = sig
            self._tickets[path] = self._tickets.get(path, 0)+1
            self._pending.pop(path, None)
            changed = True
            self._generation[path] = self._generation.get(path, 0) + 1
            for cache in (self.thumbs, self.scrub, self.seek_proxies):
                cache.pop(path, None)
            for pending in (self._started, self._scrub_started, self._seek_started):
                pending.discard(path)
            for key in list(self.waves):
                if key == path or key.startswith(path + "#a"):
                    self.waves.pop(key, None)
            if sig and not m.offline:
                self.request(m)
        return changed

    def request(self, m: MediaInfo):
        if self._closed:
            return
        if m.path not in self._stamps:
            from ..preview import stamp
            self._stamps[m.path] = stamp(m.path)
        if m.path in self._started:
            return
        self._started.add(m.path)
        if m.kind == "image":
            pm = QPixmap(m.path)
            if not pm.isNull():
                self.thumbs[m.path] = pm.scaledToHeight(108, Qt.TransformationMode.SmoothTransformation)
                self.updated.emit(m.path)
        elif m.kind == "video":
            self._queue_thumb(m)
        for k in range(m.n_audio):
            self.pool.submit(self._wave_job, m.path, k, self._generation.get(m.path, 0))

    @staticmethod
    def poster_time(m: MediaInfo) -> float:
        return m.poster if m.poster >= 0 else min(1.0, m.duration / 3)

    def refresh_poster(self, m: MediaInfo):
        """Make the thumbnail again from the media's (new) poster frame."""
        if m.kind == "video":
            self._started.add(m.path)
            self._queue_thumb(m)

    def _queue_thumb(self, m):
        if self._closed:
            return
        ticket = self._tickets.get(m.path, 0)+1
        self._tickets[m.path] = ticket
        self._pending[m.path] = self.poster_time(m), ticket
        self._dispatch()

    def prioritize(self, keys):
        for path in reversed(keys):
            if path in self._pending:
                self._pending.move_to_end(path, last=False)

    def _dispatch(self):
        while not self._closed and self._running < 2 and self._pending:
            path, (at, ticket) = self._pending.popitem(last=False)
            self._running += 1
            self.pool.submit(self._thumb_job, path, at, ticket)

    def _next_thumb(self):
        self._running -= 1
        self._dispatch()

    def _thumb_job(self, path, at, ticket):
        out = os.path.join(self.tmp, f"{abs(hash(path))}_{int(at * 1000)}_{ticket}.jpg")
        try:
            if fu.thumbnail(path, out, at, width=320) and not self._closed:
                self._thumb.emit(path, out, ticket)
        finally:
            if not self._closed:
                self._thumbFinished.emit()

    def _on_wave(self, path, stream, data, generation):
        if generation == self._generation.get(path, 0):
            self.waves[wave_key(path, stream)] = data
            self.updated.emit(path)

    def _wave_job(self, path, stream, generation):
        try:
            self._wave.emit(path, stream, fu.waveform(path, WAVE_RATE, stream), generation)
        except Exception:
            pass

    def _on_thumb(self, path, jpg, ticket):
        if self._closed or ticket != self._tickets.get(path):
            return
        pm = QPixmap(jpg)
        if not pm.isNull():
            self.thumbs[path] = pm
            self.updated.emit(path)

    def make_proxy(self, m: MediaInfo, folder: str):
        os.makedirs(folder, exist_ok=True)
        from uuid import uuid4
        out = os.path.join(folder, os.path.splitext(m.name)[0] + "_"+uuid4().hex[:10]+"_proxy.mp4")

        def job():
            r = fu.run(fu.proxy_command(m.path, out))
            self.proxyDone.emit(m.path, out, r.returncode == 0)
        self.pool.submit(job)


def dropped_files(md) -> list[str]:
    """Local files in a drop from File Explorer; folders are searched for media files."""
    out = []
    for u in md.urls():
        if not u.isLocalFile():
            continue
        p = u.toLocalFile()
        if os.path.isdir(p):
            for base, _, names in os.walk(p):
                out += [os.path.join(base, n) for n in sorted(names) if media_kind_from_ext(n)]
        elif os.path.isfile(p):
            out.append(p)
    return out


class _FileDrop:
    """Drops on a Project view: files from File Explorer are imported (into the bin under the mouse, else the
    open bin: self.on_files(paths, bin)); Project items and bins dragged inside the panel move into the bin
    under the mouse (List View: also into the bin of the row under it, or the open bin on empty space).
    The bin under a drag is highlighted (`_hint_key`)."""
    on_files = None
    panel = None
    _hint_key = None

    def _ext(self, e):
        md = e.mimeData()
        return md.hasUrls() and not md.hasFormat(MEDIA_MIME) and not md.hasFormat(PROJECT_MIME)

    def _internal(self, e):
        return self.panel is not None and e.mimeData().hasFormat(PROJECT_MIME)

    def mouseDoubleClickEvent(self, e):
        if (self.panel is not None and e.button() == Qt.MouseButton.LeftButton
                and self.itemAt(e.pos()) is None):
            e.accept()
            self.panel.importRequested.emit()
            return
        super().mouseDoubleClickEvent(e)

    def _key_at(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return None
        return it.data(0, ROLE_PATH) if isinstance(it, QTreeWidgetItem) else it.data(ROLE_PATH)

    def drop_bin_at(self, pos) -> str | None:
        """The bin a drop at `pos` goes into; None = not a bin drop (Icon / Freeform View: only on a bin)."""
        k = self._key_at(pos)
        return k[4:] if k and k.startswith("bin:") else None

    def _set_hint(self, key):
        if key != self._hint_key:
            self._hint_key = key
            self.viewport().update()

    def _drag_keys(self, e) -> list[str]:
        return [k for k in bytes(e.mimeData().data(PROJECT_MIME)).decode("utf-8").split("\n") if k]

    def dragEnterEvent(self, e):
        if self._ext(e) or self._internal(e):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self.dragMoveEvent(e)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._ext(e):
            b = self.drop_bin_at(pos)
            self._set_hint("bin:" + b if b else None)
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            return
        if not self._internal(e):
            e.ignore()
            return
        b = self.drop_bin_at(pos)
        keys = self._drag_keys(e)
        ok = b is not None and not any(k.startswith("bin:") and bin_within(b, k[4:]) for k in keys) and \
            ("bin:" + b) not in keys
        self._set_hint("bin:" + b if ok and b else None)
        if ok:
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._set_hint(None)

    def dropEvent(self, e):
        self._set_hint(None)
        pos = e.position().toPoint()
        if self._ext(e):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            if self.on_files:
                self.on_files(dropped_files(e.mimeData()), self.drop_bin_at(pos))
            return
        if not self._internal(e):
            e.ignore()
            return
        b = self.drop_bin_at(pos)
        if b is None:
            e.ignore()
            return
        # never a MoveAction: the view would delete the dragged rows itself after the drag
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        keys = self._drag_keys(e)
        QTimer.singleShot(0, lambda: self.panel.drop_into_bin(keys, b))


def _drag_line(project, key: str) -> str:
    """MEDIA_MIME line for a Project item: a file path, or "path|in|out" for a subclip ("sub:<id>")."""
    sc = project.subclip(key) if project is not None and key.startswith("sub:") else None
    return f"{sc['path']}|{sc['in']}|{sc['out']}" if sc else key


OFFLINE_TEXT = "#ff6b5e"     # Project item names of Media Offline files

# label colors by type: a thin stripe at the start of each List View row (like Premiere)
# (Premiere's defaults: Video Violet, Audio Caribbean, Still Lavender, Sequence Forest, Bin Mango)
LABEL_COLORS = {"Video": theme.LABELS["Violet"], "Audio": theme.LABELS["Caribbean"], "Image": theme.LABELS["Lavender"],
                "Sequence": theme.LABELS["Forest"], "Subclip": theme.LABELS["Iris"], "Bin": BIN_COLOR, **{n: "#a68be0" for n, _ in sy.TYPES.values()}}


def synthetic_thumb(it: dict, w: int = 96, h: int = 54) -> QPixmap:
    """Project panel thumbnail of a synthetic item."""
    t = it["type"]
    if t == "bars":
        return QPixmap.fromImage(sy.bars_image(w, h))
    if t == "leader":
        return QPixmap.fromImage(sy.leader_image(w, h, sy.LEADER_COUNT_START + 1.35, it["fps"], it["leader"]))
    pm = QPixmap(w, h)
    if t in ("adjust", "text"):
        pm.fill(QColor("#2a2a2a"))
        p = QPainter(pm)
        p.setPen(QPen(QColor("#a68be0"), 2))
        p.drawRect(3, 3, w - 7, h - 7)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "T" if t == "text" else "fx")
        p.end()
        return pm
    if it.get("color") == sy.TRANSPARENT:     # checkerboard
        pm.fill(QColor("#9a9a9a"))
        p = QPainter(pm)
        for y in range(0, h, 8):
            for x in range(0, w, 8):
                if (x // 8 + y // 8) % 2:
                    p.fillRect(x, y, 8, 8, QColor("#d0d0d0"))
        p.end()
        return pm
    pm.fill(QColor(it.get("color", "#000000")))
    return pm


def label_color(kind: str) -> str | None:
    return LABEL_COLORS.get((kind or "").split(" (")[0])


class _Tree(_FileDrop, QTreeWidget):
    project = None      # callable returning the Project (set by ProjectPanel)

    def drop_bin_at(self, pos) -> str | None:
        """List View: onto a bin row = into it; onto an item = into its bin; empty space = the open bin."""
        if self.panel is None:
            return None
        k = self._key_at(pos)
        if k is None:
            return self.panel.cur_bin
        if k.startswith("bin:"):
            return k[4:]
        b = self.panel.s.item_bin(k)
        return b if b is not None else self.panel.cur_bin

    def drawRow(self, painter, option, index):
        super().drawRow(painter, option, index)
        col = index.siblingAtColumn(0).data(ROLE_LABEL) or label_color(index.siblingAtColumn(1).data())
        if col:
            r = option.rect
            painter.fillRect(r.x(), r.y() + 2, 4, r.height() - 4, QColor(col))
        if self._hint_key is not None and index.siblingAtColumn(0).data(ROLE_PATH) == self._hint_key:
            painter.save()
            painter.setPen(QPen(QColor(theme.PLAYHEAD), 1))
            painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
            painter.restore()

    def mimeData(self, items):
        keys = [i.data(0, ROLE_PATH) for i in items if i.data(0, ROLE_PATH)]
        return self.panel.mime_for(keys) if self.panel is not None else QMimeData()

    def mimeTypes(self):
        return [MEDIA_MIME, PROJECT_MIME]


class _Grid(_FileDrop, QListWidget):
    project = None
    scrub_cb = None     # (view, item | None, fraction across the item) — hover scrub

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if self.scrub_cb is None or e.buttons() != Qt.MouseButton.NoButton:
            return
        it = self.itemAt(e.position().toPoint())
        if it is None:
            self.scrub_cb(self, None, 0.0)
            return
        r = tile_rects(self, self.visualItemRect(it))[0]       # across the thumbnail, like Premiere
        self.scrub_cb(self, it, (e.position().x() - r.x()) / max(1, r.width()))

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if self.scrub_cb is not None:
            self.scrub_cb(self, None, 0.0)

    def mimeData(self, items):
        keys = [i.data(ROLE_PATH) for i in items if i.data(ROLE_PATH)]
        return self.panel.mime_for(keys) if self.panel is not None else QMimeData()

    def mimeTypes(self):
        return [MEDIA_MIME, PROJECT_MIME]


class _Free(_Grid):
    """Freeform View: cards placed anywhere; moving one inside the view keeps it where it is dropped."""
    moved_cb = None

    def _onto_bin(self, e) -> bool:
        """A card of this view dragged onto a bin card (not one of the dragged ones): goes into that bin."""
        if not self._internal(e):
            return False
        b = self.drop_bin_at(e.position().toPoint())
        return b is not None and ("bin:" + b) not in self._drag_keys(e)

    def dragEnterEvent(self, e):
        if e.source() is self:
            QListWidget.dragEnterEvent(self, e)
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.source() is self and not self._onto_bin(e):
            self._set_hint(None)
            QListWidget.dragMoveEvent(self, e)
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.source() is self and not self._onto_bin(e):
            self._set_hint(None)
            QListWidget.dropEvent(self, e)
            if self.moved_cb:
                self.moved_cb()
        else:
            super().dropEvent(e)

    def item_pos(self, it) -> QPoint:
        return self.rectForIndex(self.indexFromItem(it)).topLeft()

    def place(self, it, x, y):
        self.setPositionForIndex(QPoint(int(x), int(y)), self.indexFromItem(it))

    # ---- groups: a frame with a title bar behind the cards; drag the title to move them all
    panel = None
    GROUP_PAD, GROUP_TITLE = 8, 20
    _gdrag = None

    def items_by_key(self) -> dict:
        return {self.item(i).data(ROLE_PATH): self.item(i) for i in range(self.count())}

    def group_rects(self) -> list[tuple[dict, QRect, QRect]]:
        """[(group, frame, title bar)] in viewport coordinates."""
        out = []
        if self.panel is None:
            return out
        items = self.items_by_key()
        for g in self.panel.groups():
            rs = [self.visualItemRect(items[k]) for k in g["keys"] if k in items]
            if not rs:
                continue
            r = rs[0]
            for q in rs[1:]:
                r = r.united(q)
            p = self.GROUP_PAD
            frame = r.adjusted(-p, -p - self.GROUP_TITLE, p, p)
            out.append((g, frame, QRect(frame.x(), frame.y(), frame.width(), self.GROUP_TITLE)))
        return out

    def group_at(self, pt: QPoint):
        for g, _, title in reversed(self.group_rects()):
            if title.contains(pt):
                return g
        return None

    def paintEvent(self, e):
        groups = self.group_rects()
        if groups:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for g, frame, title in groups:
                col = QColor(g.get("color") or theme.ACCENT_2)
                fill = QColor(col)
                fill.setAlpha(34)
                p.setPen(QPen(col, 1))
                p.setBrush(fill)
                p.drawRoundedRect(frame, 6, 6)
                head = QColor(col)
                head.setAlpha(110)
                p.setBrush(head)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(title, 6, 6)
                p.setPen(QColor(235, 235, 235))
                label = g.get("name", "Group") + ("  (stack)" if g.get("stacked") else "") + f"  · {len(g['keys'])}"
                p.drawText(title.adjusted(8, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, max(10, title.width() - 14)))
            p.end()
        super().paintEvent(e)

    def mousePressEvent(self, e):
        g = self.group_at(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else None
        if g is not None:
            items = self.items_by_key()
            self._gdrag = {"g": g, "p0": e.position().toPoint(),
                           "pos": {k: self.item_pos(items[k]) for k in g["keys"] if k in items}}
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        d = self._gdrag
        if d is not None:
            dp = e.position().toPoint() - d["p0"]
            items = self.items_by_key()
            for k, p0 in d["pos"].items():
                if k in items:
                    self.place(items[k], max(0, p0.x() + dp.x()), max(0, p0.y() + dp.y()))
            self.viewport().update()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._gdrag is not None:
            self._gdrag = None
            if self.moved_cb:
                self.moved_cb()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        g = self.group_at(e.position().toPoint())
        if g is not None and self.panel is not None:
            self.panel.rename_group(g["id"])
            return
        super().mouseDoubleClickEvent(e)


class _NewBinButton(QToolButton):
    """New Bin button: Project items dropped on it go into a new bin (like Premiere)."""
    panel = None

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(PROJECT_MIME):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dropEvent(self, e):
        if not e.mimeData().hasFormat(PROJECT_MIME) or self.panel is None:
            e.ignore()
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        keys = [k for k in bytes(e.mimeData().data(PROJECT_MIME)).decode("utf-8").split("\n") if k]
        QTimer.singleShot(0, lambda: self.panel.new_bin(keys))


FILTERS = [("all", "All Items"), ("video", "Video"), ("audio", "Audio"), ("image", "Still Images"),
           ("sequence", "Sequences"), ("subclip", "Subclips"), ("item", "Generated Items"), ("offline", "Offline Media")]
SORTS = [("user", "User Order"), ("name", "Name"), ("type", "Media Type"), ("duration", "Duration"),
         ("rate", "Frame Rate")]
NAV_KEYS = {Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
            Qt.Key.Key_PageUp, Qt.Key.Key_PageDown}


class _MetaDelegate(QStyledItemDelegate):
    """Only the metadata columns of the List View can be edited."""

    def createEditor(self, parent, option, index):
        if index.column() not in META_COLS:
            return None
        return super().createEditor(parent, option, index)


class ProjectPanel(QWidget):
    openInSource = pyqtSignal(str)
    duplicateRequested = pyqtSignal(list)
    importRequested = pyqtSignal()
    newItem = pyqtSignal(str)

    def __init__(self, session: Session, assets: Assets):
        super().__init__()
        self.s = session
        self.assets = assets
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # the project file, like Premiere's first row ("Lesson.prproj")
        prow = QWidget()
        prow.setObjectName("ProjectFileRow")
        pl = QHBoxLayout(prow)
        pl.setContentsMargins(8, 5, 8, 1)
        pl.setSpacing(6)
        # Navigate Up (shown inside a bin), like Premiere's folder-up arrow before the path
        self.up_btn = QToolButton()
        self.up_btn.setObjectName("BrowseButton")
        self.up_btn.setIcon(theme.icon("folder_up", 16, "#c8c8c8"))
        self.up_btn.setToolTip("Navigate Up: back to the bin this one is in")
        self.up_btn.clicked.connect(self.go_up)
        self.up_btn.hide()
        pl.addWidget(self.up_btn)
        pic = QLabel()
        pic.setPixmap(theme.icon("filmstrip", 14, "#9a9a9a").pixmap(14, 14))
        pl.addWidget(pic)
        self.proj_name = QLabel("Untitled")
        self.proj_name.setObjectName("Dim")
        pl.addWidget(self.proj_name)
        # the open bin's path: "› Footage › B-Roll" (each part a link back to that bin)
        self.bin_path = QLabel("")
        self.bin_path.setObjectName("BinPath")
        self.bin_path.setTextFormat(Qt.TextFormat.RichText)
        self.bin_path.linkActivated.connect(lambda h: self.open_bin(unquote(h[4:]) if h.startswith("bin:") else ""))
        pl.addWidget(self.bin_path, 1)
        v.addWidget(prow)
        self.query_id = ""
        self.pick_order = []
        self.last_query = None
        session.binMoved.connect(self._moved)
        self.cur_bin = ""             # the bin open in the panel ("" = the project's root)
        self._expanded: set[str] = set()    # List View: bins opened with their arrow
        st = recent.settings()
        self.type_filter = str(st.value("project_filter", "all") or "all")
        self.icon_sort = str(st.value("project_icon_sort", "user") or "user")
        self.hover_scrub = str(st.value("project_hover_scrub", "true")).lower() not in ("false", "0")
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(8, 3, 8, 4)
        self.count = QLabel("")
        self.count.setObjectName("Dim")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        # the magnifier opens the filter menu (which kinds of item to show), like Premiere's search field
        self._search_act = self.search.addAction(theme.icon("search", 16), QLineEdit.ActionPosition.LeadingPosition)
        self._search_act.setToolTip("Filter: show only one kind of item")
        self._search_act.triggered.connect(self._show_filter_menu)
        self.search.setMaximumWidth(260)
        self.search.setMinimumHeight(theme.PANEL_ROW)
        self._items_by_key = {}
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.timeout.connect(self.rebuild)
        self.search.textChanged.connect(self._filter_changed)
        tl.addWidget(self.search, 1)
        self.search_bin_btn = QToolButton()
        self.search_bin_btn.setIcon(theme.icon("folder_search", 18))
        self.search_bin_btn.setToolTip("Create Search Bin from current search")
        self.search_bin_btn.clicked.connect(lambda: self.search_bin())
        tl.addWidget(self.search_bin_btn)
        # Browse: File Explorer's file picker at the folder media was last imported from (menu: open that
        # folder in File Explorer itself, to drag files in from there)
        self.browse = QToolButton()
        self.browse.setIcon(theme.icon("folder", 18, "#e0b050"))
        self.browse.setObjectName("BrowseButton")
        self.browse.setToolTip("Import from a folder — opens at the folder you imported from last\n"
                               "Right-click: open that folder in File Explorer")
        self.browse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse.clicked.connect(self.importRequested.emit)
        # one plain button (no menu arrow squeezed next to the icon); its other command is on right-click
        self.browse.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.browse.customContextMenuRequested.connect(
            lambda pos: self.browse_menu().exec(self.browse.mapToGlobal(pos)))
        tl.addWidget(self.browse)
        tl.addStretch()
        tl.addWidget(self.count)
        v.addWidget(top)

        self._building = False
        self._scrubbing = None
        self._in_item_change = False
        self.tree = _Tree()
        self.tree.setUniformRowHeights(True)
        self.tree.project = lambda: self.s.project
        self.tree.panel = self
        self.tree.setExpandsOnDoubleClick(False)       # double-click opens the bin, the arrow expands it
        self.tree.itemExpanded.connect(lambda it: self._bin_expanded(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._bin_expanded(it, False))
        self.tree.setHeaderLabels(COLUMNS)
        for vis, logical in enumerate(SHOWN):        # Name, Frame Rate, Media Start, Media End, …
            self.tree.header().moveSection(self.tree.header().visualIndex(logical), vis)
        self.tree.setColumnWidth(4, 70)
        self.tree.setColumnWidth(0, 200)
        for c in (5, 6):
            self.tree.setColumnWidth(c, 60)
        self.tree.setItemDelegate(_MetaDelegate(self.tree))
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed |
                                  QAbstractItemView.EditTrigger.SelectedClicked)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        hdr = self.tree.header()
        hdr.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hdr.customContextMenuRequested.connect(self._header_menu)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIconSize(QSize(40, theme.PANEL_ROW))
        self.tree.setStyleSheet("QTreeView::item { padding: 0 2px; }")
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.tree.setAcceptDrops(True)
        self.tree.on_files = self.import_dropped
        self.tree.setMouseTracking(True)
        self.tree.itemDoubleClicked.connect(self._dbl_tree)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)

        self.grid = _Grid()
        self.grid.project = lambda: self.s.project
        self.grid.panel = self
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setIconSize(QSize(150, 84))
        self.grid.setGridSize(QSize(166, 124))
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setDragEnabled(True)
        self.grid.setAcceptDrops(True)
        self.grid.viewport().setAcceptDrops(True)   # setMovement(Static) switches viewport drops off
        self.grid.on_files = self.import_dropped
        self.grid.itemDoubleClicked.connect(lambda it: self.open_key(it.data(ROLE_PATH)))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.grid.setMouseTracking(True)
        self.grid.scrub_cb = self._scrub
        self.grid.setItemDelegate(_BadgeDelegate(self.grid))
        self.grid.setSpacing(0)

        self.free = _Free()
        self.free.project = lambda: self.s.project
        self.free.setViewMode(QListWidget.ViewMode.IconMode)
        self.free.setIconSize(QSize(176, 99))
        self.free.setMovement(QListView.Movement.Free)
        self.free.setResizeMode(QListView.ResizeMode.Fixed)
        self.free.setWordWrap(True)
        self.free.setSpacing(6)
        self.free.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.free.setItemDelegate(_BadgeDelegate(self.free))
        for view in (self.grid, self.free):
            view.itemDelegate().panel = self
            view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)    # F2 / Enter (eventFilter)
            view.setUniformItemSizes(False)
        for view in (self.tree, self.grid, self.free):
            view.installEventFilter(self)       # the panel's keys (eventFilter)
        self.free.setDragEnabled(True)
        self.free.setAcceptDrops(True)
        self.free.viewport().setAcceptDrops(True)
        self.free.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.free.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.free.on_files = self.import_dropped
        self.free.moved_cb = self.save_freeform
        self.free.panel = self
        self.free.itemDoubleClicked.connect(lambda it: self.open_key(it.data(ROLE_PATH)))
        self.free.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.free.customContextMenuRequested.connect(self._menu)
        self.free.setMouseTracking(True)
        self.free.scrub_cb = self._scrub

        for view in (self.tree, self.grid, self.free):
            view.itemSelectionChanged.connect(self.update_count)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.free)
        v.addWidget(self.stack, 1)

        bottom = QWidget()
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(6, 2, 6, 2)
        bl.setSpacing(2)

        def tb(ic, tip, fn, cls=QToolButton):
            b = cls()
            b.setIcon(theme.icon(ic, 18))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bl.addWidget(b)
            return b
        # List / Icon / Freeform: one is lit (the current view), like Premiere's bottom bar
        self.view_buttons = QButtonGroup(self)
        for view, ic, tip in ((VIEW_LIST, "list", "List View (Ctrl+Page Up)"),
                              (VIEW_ICON, "grid", "Icon View (Ctrl+Page Down) — hover over a clip to scrub it"),
                              (VIEW_FREE, "freeform", "Freeform View — arrange clips anywhere")):
            b = tb(ic, tip, lambda _=False, v=view: self.set_view(v))
            b.setCheckable(True)
            b.setObjectName("ViewButton")
            self.view_buttons.addButton(b, view)
        self.thumb_size = QSlider(Qt.Orientation.Horizontal)
        self.thumb_size.setRange(THUMB_MIN, THUMB_MAX)
        self.thumb_size.setFixedWidth(90)
        self.thumb_size.setToolTip("Thumbnail size (Icon and Freeform View) — Shift+[ / Shift+]")
        try:
            w0 = int(recent.settings().value("project_thumb", 150))
        except (TypeError, ValueError):
            w0 = 150
        self.thumb_size.setValue(max(THUMB_MIN, min(THUMB_MAX, w0)))
        self.thumb_size.valueChanged.connect(self.set_thumb_size)
        bl.addSpacing(6)
        bl.addWidget(self.thumb_size)
        bl.addStretch(1)
        # Sort Icons (Icon View): User Order, Name, Media Type, Duration, Frame Rate
        self.sort_btn = tb("sort", "Sort Icons", lambda: None)
        self.sort_btn.setMenu(self._sort_menu())
        self.sort_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.find_btn = tb("search", "Find… (Ctrl+F)", lambda: self.find())
        tb("import", "Import Media (Ctrl+I)", self.importRequested.emit)
        # New Bin (Ctrl+/); drop Project items on it: a new bin holding them
        self.new_bin_btn = tb("folder_new", "New Bin (Ctrl+/)\nDrop items here to put them in a new bin",
                              lambda: self.new_bin(), cls=_NewBinButton)
        self.new_bin_btn.panel = self
        b = tb("new", "New Item", lambda: None)
        b.setMenu(self.new_item_menu(b))
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tb("trash", "Clear: remove the selected items (Delete; Shift+Delete = permanently)",
           lambda: self.remove_selected())
        v.addWidget(bottom)

        for keys, fn in (("Shift+P", lambda: self.set_poster_frame()), ("Ctrl+/", lambda: self.new_bin()),
                         ("Ctrl+F", self.find), ("F3", lambda: self.find(True))):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.set_thumb_size(self.thumb_size.value(), save=False)
        try:          # List View unless the user picked another view last time
            view = int(recent.settings().value("project_view", VIEW_LIST))
        except (TypeError, ValueError):
            view = VIEW_LIST
        self.stack.setCurrentIndex(view if view in (VIEW_ICON, VIEW_LIST, VIEW_FREE) else VIEW_LIST)
        self.view_buttons.button(self.stack.currentIndex()).setChecked(True)
        self.sort_btn.setEnabled(self.stack.currentIndex() == VIEW_ICON)
        self._update_filter_look()
        self.tree.setIndentation(14)
        session.mediaAdded.connect(self._media_added)
        session.batchDone.connect(self._on_batch_done)
        session.projectReset.connect(self._on_reset)
        session.sequencesChanged.connect(self._on_sequences)
        session.offlineChanged.connect(self._on_reset)
        session.mediaRemoved.connect(self.rebuild)
        session.itemsChanged.connect(self._on_sequences)       # (bins too; a rename typed in place: later)
        session.mediaRenamed.connect(self._renamed)
        assets.updated.connect(self._refresh_icon)
        self._priority = QTimer(self)
        self._priority.setSingleShot(True)
        self._priority.timeout.connect(self._prioritize_visible)
        for view in (self.tree, self.grid, self.free):
            view.verticalScrollBar().valueChanged.connect(lambda _: self._priority.start(15))
        self.stack.currentChanged.connect(lambda _: self._priority.start(15))
        assets.scrubReady.connect(self._on_scrub_ready)

    def _media_added(self, media):
        self.assets.request(media)
        self.rebuild()

    def browse_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("Import Media… (Ctrl+I)", self.importRequested.emit)
        m.addAction("Open Last Folder in File Explorer", self.open_last_folder)
        self._browse_menu = m
        return m

    def last_folder(self) -> str:
        """Folder media was last imported from (else the project's folder, else Videos)."""
        d = str(recent.settings().value("media_dir", "") or "")
        if d and os.path.isdir(d):
            return d
        if self.s.path and os.path.isdir(os.path.dirname(self.s.path)):
            return os.path.dirname(self.s.path)
        v = os.path.join(os.path.expanduser("~"), "Videos")
        return v if os.path.isdir(v) else os.path.expanduser("~")

    def open_last_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_folder()))

    def set_view(self, view: int):
        """List / Icon / Freeform View; the selection stays (by item)."""
        keys = self.selected_keys()
        self.stack.setCurrentIndex(view)
        if view != VIEW_LIST and getattr(self, "_deferred_tiles", False):
            self.rebuild()
        recent.settings().setValue("project_view", view)
        b = self.view_buttons.button(view)
        if b is not None:
            b.setChecked(True)
        self.sort_btn.setEnabled(view == VIEW_ICON)
        self._select_keys(keys)
        self.update_count()

    def toggle_view(self):
        """Shift+\\: List View <-> Icon View."""
        self.set_view(VIEW_ICON if self.stack.currentIndex() == VIEW_LIST else VIEW_LIST)

    def step_thumb(self, d: int):
        """Shift+[ / Shift+]: smaller / larger thumbnails."""
        self.thumb_size.setValue(self.thumb_size.value() + d * 30)

    def toggle_hover_scrub(self, on: bool | None = None):
        """Shift+H: hover scrub on / off (Icon and Freeform View)."""
        self.hover_scrub = (not self.hover_scrub) if on is None else bool(on)
        recent.settings().setValue("project_hover_scrub", "true" if self.hover_scrub else "false")
        if not self.hover_scrub:
            self._end_scrub()
        self.s.message.emit(f"Hover Scrub {'on' if self.hover_scrub else 'off'}", 2500)

    def focus_search(self):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    # ---- filter (magnifier menu) and icon order
    def _filter_menu(self) -> QMenu:
        m = QMenu(self)
        grp = QActionGroup(m)
        for k, label in FILTERS:
            a = m.addAction(label, lambda k=k: self.set_filter(k))
            a.setCheckable(True)
            a.setChecked(self.type_filter == k)
            grp.addAction(a)
        self._last_filter_menu = m
        return m

    def _show_filter_menu(self):
        self._filter_menu().exec(self.search.mapToGlobal(QPoint(0, self.search.height())))

    def set_filter(self, f: str):
        self.type_filter = f if f in dict(FILTERS) else "all"
        if not hasattr(self, "bin_dock"):
            recent.settings().setValue("project_filter", self.type_filter)
        self._update_filter_look()
        self.rebuild()

    def _update_filter_look(self):
        on = self.type_filter != "all"
        self._search_act.setIcon(theme.icon("search", 16, theme.PLAYHEAD if on else theme.TEXT))
        self.search.setPlaceholderText(f"Search in {dict(FILTERS)[self.type_filter]}…" if on else "Search…")

    def _sort_menu(self) -> QMenu:
        m = QMenu(self)
        grp = QActionGroup(m)
        self._sort_actions = {}
        for k, label in SORTS:
            a = m.addAction(label, lambda k=k: self.set_icon_sort(k))
            a.setCheckable(True)
            a.setChecked(self.icon_sort == k)
            grp.addAction(a)
            self._sort_actions[k] = a
        return m

    def set_icon_sort(self, k: str):
        self.icon_sort = k if k in dict(SORTS) else "user"
        recent.settings().setValue("project_icon_sort", self.icon_sort)
        for key, a in self._sort_actions.items():
            a.setChecked(key == self.icon_sort)
        self.rebuild()

    def _type_ok(self, key: str, m) -> bool:
        f = self.type_filter
        if f == "all":
            return True
        if f == "offline":
            return self.is_offline_key(key)
        kind = ("sequence" if key.startswith("seq:") else "item" if key.startswith("syn:") else
                "subclip" if key.startswith("sub:") else m.kind)
        return kind == f

    # ---- bins: open in place, navigate up, move, new
    def automate(self):
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QComboBox, QCheckBox
        paths = self.selected_paths()
        if not paths:
            self.s.message.emit("Select project items first.", 3000)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Automate To Sequence")
        layout = QFormLayout(dlg)
        order, placement, method = QComboBox(), QComboBox(), QComboBox()
        order.addItems(["Selection Order", "Sort Order"])
        placement.addItems(["Sequentially", "At Unnumbered Markers"])
        method.addItems(["Insert Edit", "Overwrite Edit"])
        layout.addRow("Ordering:", order)
        layout.addRow("Placement:", placement)
        layout.addRow("Method:", method)
        def set_markers(index):
            if index:
                method.setCurrentIndex(1)
            method.setEnabled(not index)
        placement.currentIndexChanged.connect(set_markers)
        video, audio = QCheckBox("Ignore Video"), QCheckBox("Ignore Audio")
        for box in (video, audio):
            layout.addRow(box)
        layout.addRow(QLabel(f"{len(paths)} selected items"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addRow(buttons)
        if dlg.exec() and not (video.isChecked() and audio.isChecked()):
            if order.currentIndex():
                paths = [key for key, _ in self._view_items(self.stack.currentWidget()) if key in paths]
            else:
                paths = [k for k in self.pick_order if k in paths] + [k for k in paths if k not in self.pick_order]
            points = None
            if placement.currentIndex():
                points = sorted(m["t"] for m in self.s.project.markers if m["t"] >= self.s.playhead)
                if not points:
                    self.s.message.emit("No sequence markers at or after the playhead.", 3500)
                    return
            self.controller().insert_paths(paths, "overwrite" if method.currentIndex() else "insert",
                                           points, not video.isChecked(), not audio.isChecked())

    def unused_media(self):
        pr = self.s.project
        used = {sc["path"] for sc in pr.subclips}
        for clip in pr.all_clips():
            data = clip if isinstance(clip, dict) else vars(clip)
            used.add(data.get("path"))
            used.update(data.get("takes", []))
            used.add(data.get("unrendered", {}).get("path"))
        return [path for path in pr.media if path not in used]

    def remove_unused(self):
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox
        paths = self.unused_media()
        if not paths:
            self.s.message.emit("No unused media.", 3000)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Remove Unused")
        dlg.resize(520, 330)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("Remove checked items from this project. Source files stay on disk."))
        items = QListWidget()
        for path in paths:
            item = QListWidgetItem(path)
            item.setCheckState(Qt.CheckState.Checked)
            items.addItem(item)
        layout.addWidget(items)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if dlg.exec():
            unused = set(self.unused_media())
            chosen = [path for i, path in enumerate(paths) if path in unused and
                      items.item(i).checkState() == Qt.CheckState.Checked]
            if chosen:
                self.s.remove_media(chosen)
                self.s.itemsChanged.emit()

    def controller(self):
        return getattr(self, "host", None) or self.window()

    def _moved(self, old, new):
        if self.cur_bin and bin_within(self.cur_bin, old):
            self.cur_bin = new + self.cur_bin[len(old):]
            self.sync_title()

    def sync_title(self):
        dock = getattr(self, "bin_dock", None)
        if dock:
            saved = self.s.project.search_bins.get(self.query_id)
            title = "Search Bin: " + saved["name"] if saved else "Bin: " + (bin_leaf(self.cur_bin) or "Project")
            dock._base_title = title
            dock._label.setText(title)
            dock.setWindowTitle(title)

    def activate_bin(self, path, query_id="", mods=None):
        mods = QApplication.keyboardModifiers() if mods is None else mods
        win = self.controller()
        if mods & Qt.KeyboardModifier.ControlModifier or not hasattr(win, "open_bin_panel"):
            self.open_bin(path, query_id)
        else:
            win.open_bin_panel(path, query_id, bool(mods & Qt.KeyboardModifier.AltModifier))

    def find(self, repeat=False):
        if not repeat or not self.last_query:
            query = self.last_query or dict(scope=self.cur_bin, rules=[["All Metadata", "Contains", self.search.text()]])
            dlg = FindDialog(self, query)
            if not dlg.exec():
                return
            self.last_query = dlg.values()
        query = self.last_query
        found = [e[0] for e in self._entries() if bin_within(e[-1], query["scope"])
                 and matches(metadata(self, e), query)]
        if not found:
            self.s.message.emit("No matching items found.", 3500)
            return
        current = next(iter(self.selected_keys()), None)
        index = (found.index(current) + 1) % len(found) if current in found else 0
        self.search.clear()
        self.set_filter("all")
        if self.query_id:
            self.open_bin("")
        self.select_key(found[index])
        self.stack.currentWidget().setFocus()
        self.s.message.emit(f"Found {index + 1} of {len(found)} matching items.", 3500)

    def search_bin(self, key=""):
        from ..model import new_id
        saved = self.s.project.search_bins
        query = saved.get(key) or dict(scope=self.cur_bin, rules=[["All Metadata", "Contains", self.search.text()]])
        dlg = FindDialog(self, query, True)
        if dlg.exec():
            ident = key or "find:" + new_id()
            saved[ident] = dict(dlg.values(), id=ident)
            self.s.commit(label="Edit Search Bin" if key else "Create Search Bin")
            self.s.itemsChanged.emit()
            if not key:
                self.controller().open_bin_panel("", ident)

    def label_items(self, name):
        labels = self.s.project.item_labels
        for key in self.selected_paths():
            if name:
                labels[key] = name
            else:
                labels.pop(key, None)
        self.s.commit(label="Label Project Items")
        self.s.itemsChanged.emit()

    def copy_items(self):
        self.s.project_clipboard = self.selected_paths()

    def paste_items(self):
        keys = self.s.paste_items(self.cur_bin)
        if keys:
            self.search.clear()
            self.set_filter("all")
            self.open_bin(self.cur_bin)
            self._select_keys(keys)

    def add_search_rows(self, q):
        if self.cur_bin or self.query_id or self.type_filter != "all":
            return 0
        count = 0
        for key, data in self.s.project.search_bins.items():
            name = data["name"]
            if q and q not in name.lower():
                continue
            count += 1
            icon = theme.icon("folder_search", 48, "#e8b257")
            tip = "Search Bin • " + data["scope"] + "\n" + "\n".join(" ".join(r) for r in data["rules"])
            it = QTreeWidgetItem([name, "Search Bin"])
            it.setIcon(0, icon)
            it.setData(0, ROLE_PATH, key)
            it.setToolTip(0, tip)
            it.setFlags((it.flags() | Qt.ItemFlag.ItemIsEditable) & ~Qt.ItemFlag.ItemIsDragEnabled)
            self.tree.addTopLevelItem(it)
            for view in (self.grid, self.free):
                card = QListWidgetItem(icon, name)
                card.setData(ROLE_PATH, key)
                card.setData(ROLE_NAME, name)
                card.setData(ROLE_DUR, "Search Bin")
                card.setToolTip(tip)
                card.setFlags((card.flags() | Qt.ItemFlag.ItemIsEditable) & ~Qt.ItemFlag.ItemIsDragEnabled)
                view.addItem(card)
        return count

    def open_bin(self, path: str, query_id="") -> bool:
        """Show a bin's contents in the panel (in place); "" = the project's root."""
        if path and path not in self.s.project.bins:
            return False
        if path != self.cur_bin or query_id != self.query_id:
            self.query_id = query_id
            self.cur_bin = path
            self.sync_title()
            self.rebuild()
        return True

    def go_up(self):
        """Navigate Up: the bin this one is in; the bin we came out of is selected."""
        if self.query_id:
            self.open_bin("")
            return
        if not self.cur_bin:
            return
        was = self.cur_bin
        self.open_bin(bin_parent(was))
        self._select_keys(["bin:" + was])

    def open_key(self, key: str | None):
        """Double-click: a bin opens in place, a sequence in the Timeline, a clip in the Source Monitor."""
        if not key:
            return
        if key.startswith("bin:"):
            self.activate_bin(key[4:])
        elif key.startswith("find:"):
            self.activate_bin("", key)
        else:
            self.openInSource.emit(key)

    def _bin_expanded(self, it, on: bool):
        if self._building:
            return
        k = it.data(0, ROLE_PATH) or ""
        if k.startswith("bin:"):
            (self._expanded.add if on else self._expanded.discard)(k[4:])

    def _bin_items(self, b: str) -> list[str]:
        """Items in a bin (any depth), by name: what dragging the bin to the Timeline puts there."""
        names = {k: (n or "").lower() for k, _, n, *_ in self._entries()}
        return sorted((k for k in self.s.item_keys() if self.s.item_bin(k) and bin_within(self.s.item_bin(k), b)),
                      key=lambda k: names.get(k, k))

    def mime_for(self, keys) -> QMimeData:
        """Drag data: MEDIA_MIME (the Timeline; a bin brings what is in it) + the keys (moves inside the panel)."""
        md = QMimeData()
        pr = self.s.project
        lines = []
        keys = [k for k in keys if not k.startswith("find:")]
        for k in keys:
            lines += [_drag_line(pr, x) for x in (self._bin_items(k[4:]) if k.startswith("bin:") else [k])]
        lines = list(dict.fromkeys(x for x in lines if x))
        if lines:
            md.setData(MEDIA_MIME, "\n".join(lines).encode("utf-8"))
        md.setData(PROJECT_MIME, "\n".join(keys).encode("utf-8"))
        return md

    def drop_into_bin(self, keys, b: str) -> int:
        """Move Project items / bins (keys) into bin `b` ("" = root): one undo step. Returns how many moved."""
        items = [k for k in keys if not k.startswith("bin:")]
        bins = [k[4:] for k in keys if k.startswith("bin:")]
        n = self.s.move_to_bin(items, bins, b)
        if n:
            if b and self.stack.currentWidget() is self.tree and bin_within(b, self.cur_bin):
                self._expanded.add(b)
                self.rebuild()
            self.s.message.emit(f"Moved {n} item{'s' if n != 1 else ''} to {bin_leaf(b) if b else 'the project root'}",
                                3000)
        return n

    def new_bin(self, keys=None, edit: bool = True, name: str | None = None) -> str | None:
        """New Bin in the open bin ("Bin 1"…), named in place right away; with `keys`, those items go into it
        (New Bin from Selection, or items dropped on the New Bin button). One undo step."""
        keys = [k for k in (keys or []) if k]
        path = self.s.new_bin(self.cur_bin, name=name, commit=False)
        if path is None:
            return None
        items = [k for k in keys if not k.startswith("bin:")]
        bins = [k[4:] for k in keys if k.startswith("bin:")]
        if not (keys and self.s.move_to_bin(items, bins, path)):
            self.s.commit()
            self.s.itemsChanged.emit()
        if keys:
            self._expanded.add(path)
            self.rebuild()
        if edit:
            QTimer.singleShot(0, lambda: self.rename_item("bin:" + path))
        else:
            self.select_key("bin:" + path)
        return path

    def _rename_selected(self):
        keys = self.selected_keys()
        view = self.stack.currentWidget()
        ci = view.currentItem()
        cur = (ci.data(0, ROLE_PATH) if view is self.tree else ci.data(ROLE_PATH)) if ci is not None else None
        key = cur if cur in keys else (keys[0] if keys else None)
        if key:
            self.rename_item(key)

    def rename_item(self, key: str):
        """Rename a bin, sequence, subclip, generated item or clip name in place (F2 / Enter), in any view."""
        if not key:
            return
        view = self.stack.currentWidget()
        it = dict(self._view_items(view)).get(key)
        if it is None:
            self.select_key(key)
            it = dict(self._view_items(view)).get(key)
        if it is None:
            return
        view.clearSelection()
        if view is self.tree:
            it.setSelected(True)
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)
            self.tree.editItem(it, 0)
        else:
            it.setSelected(True)
            view.setCurrentItem(it)
            view.scrollToItem(it)
            view.editItem(it)

    def apply_rename(self, key: str, text: str, from_tree: bool = False) -> bool:
        """A name typed in place. Empty / taken / "/" bin names and empty names are refused (the old name
        comes back); a clip with no name shows its file name again."""
        text = (text or "").strip()
        pr = self.s.project
        if key.startswith("find:"):
            if text:
                pr.search_bins[key]["name"] = text
                self.s.commit(label="Rename Search Bin")
            QTimer.singleShot(0, self.s.itemsChanged.emit)
            return bool(text)
        if key.startswith("bin:"):
            new = self.s.rename_bin(key[4:], text)
            if new is None:
                QTimer.singleShot(0, self.rebuild)
                return False
            if new != key[4:]:
                self._expanded = {new + x[len(key) - 4:] if bin_within(x, key[4:]) else x for x in self._expanded}
                QTimer.singleShot(0, lambda: (self.rebuild(), self._select_keys(["bin:" + new])))
            return True
        m = pr.media.get(key)
        if m is not None:           # a clip: its name; empty = the file name again
            m.label = "" if text in ("", m.name) else text
        elif not text:
            QTimer.singleShot(0, self.rebuild)
            return False
        elif key.startswith("seq:"):
            ok = self.s.rename_sequence(key[4:], text)
            if not ok:
                QTimer.singleShot(0, self.rebuild)
            return ok
        elif key.startswith("syn:"):
            it_ = pr.synthetic(key)
            if it_ is None:
                return False
            self.s.update_synthetic(it_["id"], name=text, commit=False)     # its clips are renamed too
        elif key.startswith("sub:"):
            sc = pr.subclip(key)
            if sc is None:
                return False
            sc["name"] = text
        else:
            return False
        self.s.commit()
        if m is not None:
            QTimer.singleShot(0, lambda: self.s.mediaRenamed.emit(key))
        else:
            QTimer.singleShot(0, self.s.itemsChanged.emit)
        return True

    def _all_tree_items(self):
        out, stack = [], [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            out.append(it)
            stack += [it.child(i) for i in range(it.childCount())]
        return out

    def new_item_menu(self, parent) -> QMenu:
        """Like Premiere's New Item: each one asks for its settings, then lands in the Project panel."""
        from .media_links import offline_file
        nm = QMenu("New Item", parent)
        nm.addAction("Offline File…", lambda: offline_file(self))
        nm.addAction("Sequence…", lambda: self.controller().new_sequence_dialog(panel=self))
        nm.addSeparator()
        for t in sy.ORDER:
            a = nm.addAction(sy.type_name(t) + "…", lambda t=t: self.controller().new_synthetic(t, panel=self))
            a.setToolTip(sy.TIPS[t])
        nm.setToolTipsVisible(True)
        return nm

    def select_sequences(self, ids):
        keys = ["seq:" + sid for sid in ids]
        view = self.stack.currentWidget()
        visible = {k for k, _ in self._view_items(view)}
        if not set(keys).issubset(visible):
            if self.type_filter != "all" and self.type_filter != "sequence":
                self.set_filter("all")
            if self.search.text():
                self.search.clear()
        if len(keys) == 1:
            self.select_key(keys[0])
        else:
            self._select_keys(keys)
        view.setFocus()

    def select_key(self, key: str):
        """Select (and scroll to) a Project item in the current view; its bin is opened (Icon / Freeform
        View) or expanded (List View) first when it is not shown."""
        b = self.s.item_bin(key)
        if b is not None:
            need = False
            if self.stack.currentIndex() == VIEW_LIST:
                if not bin_within(b, self.cur_bin):
                    self.cur_bin, need = "", True
                while b and b != self.cur_bin:
                    if b not in self._expanded:
                        self._expanded.add(b)
                        need = True
                    b = bin_parent(b)
            elif b != self.cur_bin:
                self.cur_bin, need = b, True
            if need:
                self.rebuild()
        self._select_keys([key])

    def _view_items(self, view) -> list:
        """[(key, item)] of a view (bins: "bin:<path>")."""
        if view is self.tree:
            return [(it.data(0, ROLE_PATH), it) for it in self._all_tree_items()]
        return [(view.item(i).data(ROLE_PATH), view.item(i)) for i in range(view.count())]

    def _select_keys(self, keys, scroll: bool = True):
        view = self.stack.currentWidget()
        want = list(dict.fromkeys(k for k in keys if k))
        view.clearSelection()
        first = None
        for k, it in self._view_items(view):
            if k in want:
                it.setSelected(True)
                if first is None or k == want[0]:
                    first = it
        if first is not None:
            auto = view.hasAutoScroll()
            view.setAutoScroll(scroll)
            if view is self.tree:
                self.tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
                if scroll:
                    self.tree.scrollToItem(first)
            else:
                view.setCurrentItem(first, QItemSelectionModel.SelectionFlag.NoUpdate)
                if scroll:
                    view.scrollToItem(first)
            view.setAutoScroll(auto)

    def set_thumb_size(self, w: int, save: bool = True):
        w = max(THUMB_MIN, min(THUMB_MAX, int(w)))
        h = w * 9 // 16
        self.grid.setIconSize(QSize(w, h))
        self.grid.setGridSize(QSize(w + 16, h + 40))
        self.free.setIconSize(QSize(w + 26, (w + 26) * 9 // 16))
        if save:
            st = recent.settings()
            st.setValue("project_thumb", w)

    def set_poster_frame(self, key: str | None = None, t: float | None = None) -> bool:
        """Shift+P / context menu: the frame being hover-scrubbed (or `t`) becomes the item's thumbnail."""
        if key is None:
            if self._scrubbing is not None:
                key = self._scrubbing[2]
            else:
                sel = self.selected_paths()
                key = sel[0] if sel else None
        if t is None:
            t = self.scrub_time() if self._scrubbing is not None and self._scrubbing[2] == key else None
        m, a, _ = self._real_media(key) if key else (None, 0.0, 0.0)
        if m is None or m.kind != "video":
            return False
        if t is None:
            src = getattr(self.controller(), "source", None)
            sm = getattr(src, "media", None)
            t = src.t if sm is not None and sm.path == m.path else a
        m.poster = round(max(0.0, min(m.duration, t)), 3)
        self.s.commit()
        self.assets.refresh_poster(m)
        self.s.message.emit(f"Poster frame of {m.display}: {source_clock(m).show(m.poster)}", 3000)
        return True

    def clear_poster_frame(self, key: str) -> bool:
        m, _, _ = self._real_media(key)
        if m is None or m.poster < 0:
            return False
        m.poster = -1.0
        self.s.commit()
        self.assets.refresh_poster(m)
        return True

    def import_dropped(self, paths, b: str | None = None):
        """Files dropped from File Explorer: into the bin under the mouse, else the open bin."""
        n = self.s.import_files(paths, bin_name=self.cur_bin if b is None else b)
        if not n:
            self.s.message.emit("No supported media files in the drop.", 4000)

    def _on_reset(self):
        for m in self.s.project.media.values():
            self.assets.request(m)
        self.rebuild()

    # ------------------------------------------------ dựng danh sách
    def is_offline_key(self, key: str) -> bool:
        """A Project item (media file or subclip) whose file is missing."""
        if key.startswith("seq:"):
            return False
        return self.s.is_offline(self._real(key))

    def _icon(self, m: MediaInfo) -> QIcon:
        if m.kind == "synthetic":
            return QIcon(synthetic_thumb(m.item))
        if m.kind in ("video", "audio", "image") and self.s.is_offline(m.path):
            return theme.icon({"video": "camera", "audio": "audio", "image": "grid"}[m.kind], 32, theme.OFFLINE_RED)
        pm = self.assets.thumbs.get(m.path)
        if pm is not None:
            return QIcon(pm)
        return theme.icon({"video": "camera", "audio": "audio", "image": "grid",
                           "sequence": "filmstrip"}.get(m.kind, "new"), 32)

    def _entries(self):
        """Everything the panel lists: (key, MediaInfo, name, type, duration text, tooltip, fields, bin)."""
        pr = self.s.project
        out = []
        blank = {k: "" for k in ("scene", "shot", "description", "log_note")}
        for meta in pr.visible_seqs():
            d = pr.seq_head(meta["id"])
            key = "seq:" + meta["id"]
            dur = pr.seq_duration(meta["id"])
            clock = pr.seq_clock(meta["id"])
            m = SimpleNamespace(kind="sequence", path=key, name=meta["name"], width=d.get("width", pr.width),
                                height=d.get("height", pr.height), fps=clock.rate, clock=clock, duration=dur)
            tip = f"Sequence {meta['name']}" + (" (open)" if meta["id"] == pr.seq_id else "") + \
                " — double-click to open, drag into the timeline to nest it"
            tip = self._tip(meta["name"], "Sequence", m, dur, audio=f"{fu.SR} Hz - Stereo") + "\n" + tip
            if meta.get("multicam"):
                tip = "Multi-Camera Source Sequence\n" + tip
            out.append((key, m, meta["name"], "Sequence", clock.show(dur, duration=True), tip, dict(blank), meta.get("bin", "")))
        for m in sorted(pr.media.values(), key=lambda m: m.display.lower()):
            dur = "" if m.kind == "image" else _catalog_time(source_clock(m), m.duration, True)
            kind = {"video": "Video", "audio": "Audio", "image": "Image"}[m.kind] + (" (proxy)" if m.proxy else "")
            fields = {k: getattr(m, k) for k in ("scene", "shot", "description", "log_note")}
            tip = self._tip(m.display, {"video": "Movie", "audio": "Audio", "image": "Still Image"}[m.kind], m,
                            m.duration, audio=audio_format(m)) + f"\n{m.path}"
            out.append((m.path, m, m.display, kind, dur, tip, fields, m.bin))
        for it in pr.synthetics:
            key = "syn:" + it["id"]
            m = SimpleNamespace(kind="synthetic", path=key, name=it["name"], width=it["width"], height=it["height"],
                                fps=float(it["fps"]), duration=it["duration"], item=it)
            tip = f"{sy.type_name(it['type'])}: {sy.TIPS[it['type']]}\nDrag it into a sequence" + \
                ("; double-click to change its color" if it["type"] == "color" else
                 "; double-click to change its setup" if it["type"] == "leader" else "")
            tip = self._tip(it["name"], sy.type_name(it["type"]), m, it["duration"]) + "\n" + tip
            fields = {k: it.get(k, "") for k in ("scene", "shot", "description", "log_note")}
            out.append((key, m, it["name"], sy.type_name(it["type"]), fmt_tc(it["duration"], pr.fps), tip, fields,
                        it.get("bin", "")))
        for sc in sorted(pr.subclips, key=lambda x: x["name"].lower()):
            m = pr.media.get(sc["path"])
            if m is None:
                continue
            tip = self._tip(sc["name"], "Subclip", m, sc["out"] - sc["in"], audio=audio_format(m)) + \
                f"\nSubclip of {m.name}: {fmt_tc(sc['in'], pr.fps)} – {fmt_tc(sc['out'], pr.fps)}"
            fields = {k: sc.get(k, "") for k in ("scene", "shot", "description", "log_note")}
            out.append(("sub:" + sc["id"], m, sc["name"], "Subclip", fmt_tc(sc["out"] - sc["in"], pr.fps), tip,
                        fields, sc.get("bin", "")))
        return out

    def _tip(self, name: str, kind: str, m, dur: float, audio: str = "") -> str:
        """Icon View tooltip, like Premiere: name; type, frame size; duration, frame rate; audio format."""
        pr = self.s.project
        lines = [name, kind + (f", {m.width} x {m.height} (1.0)" if getattr(m, "width", 0) else "")]
        if m.kind != "image":
            clock = m.clock if m.kind == "sequence" else source_clock(m)
            lines.append(_catalog_time(clock, dur, True) + (f", {fps_text(m.fps)}" if m.kind != "audio" else ""))
        if audio:
            lines.append(audio)
        return "\n".join(lines)

    @staticmethod
    def _badge(key: str, m) -> str:
        if key.startswith("seq:"):
            return "sequence"
        if key.startswith("syn:"):
            return "item"
        if key.startswith("sub:"):
            return "subclip"
        if m.kind == "video":
            return "av" if m.has_audio else "video"
        return m.kind

    def _filter_changed(self):
        if len(self.s.project.media) >= 250:
            self._filter_timer.start(90)
        else:
            self.rebuild()

    def _prioritize_visible(self):
        if not self.assets._pending or not self.isVisible():
            return
        view = self.stack.currentWidget()
        viewport = view.viewport()
        keys = []
        for y in range(5, viewport.height(), 20):
            for x in range(8, viewport.width(), 60):
                item = view.itemAt(x,y)
                if item is not None:
                    key = item.data(0, ROLE_PATH) if view is self.tree else item.data(ROLE_PATH)
                    m = self._real_media(key)[0] if key else None
                    if m and m.path not in keys:
                        keys.append(m.path)
                if view is self.tree:
                    break
        self.assets.prioritize(keys)

    def rebuild(self):
        """Fill the List / Icon / Freeform views again (once at the end of a Session.batch)."""
        self._filter_timer.stop()
        if self.s.batching:
            self._rebuild_pending = True
            return
        self._rebuild_pending = False
        self._rebuild_now()

    def _on_batch_done(self):
        if getattr(self, "_rebuild_pending", False):
            self.rebuild()

    def _capture(self) -> dict:
        """Selection, current item and scroll positions, to put back after a rebuild."""
        view = self.stack.currentWidget()
        ci = view.currentItem()
        cur = (ci.data(0, ROLE_PATH) if view is self.tree else ci.data(ROLE_PATH)) if ci is not None else None
        first = view.itemAt(8, 2) if view is self.tree else None
        anchor = first.data(0, ROLE_PATH) if first else None
        return {"sel": self.selected_keys(), "cur": cur, "anchor": anchor,
                "scroll": {id(v): (v.verticalScrollBar().value(), v.horizontalScrollBar().value())
                           for v in (self.tree, self.grid, self.free)}}

    def _restore(self, keep: dict):
        view = self.stack.currentWidget()
        sel = set(keep["sel"])
        auto = view.hasAutoScroll()
        view.setAutoScroll(False)       # setting the current item would scroll to it
        if sel or keep["cur"]:
            for k, it in self._view_items(view):
                if k in sel:
                    it.setSelected(True)
                if k == keep["cur"]:
                    if view is self.tree:
                        self.tree.setCurrentItem(it, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
                    else:
                        view.setCurrentItem(it, QItemSelectionModel.SelectionFlag.NoUpdate)
        if view is not self.free:
            view.doItemsLayout()        # the scroll range now, not at the next paint (no jump to the top)
        vs, hs = keep["scroll"].get(id(view), (0, 0))
        view.verticalScrollBar().setValue(vs)
        row = self._items_by_key.get(keep.get("anchor"))
        if row and view is self.tree:
            view.scrollToItem(row[0], QAbstractItemView.ScrollHint.PositionAtTop)
        view.horizontalScrollBar().setValue(hs)
        view.setAutoScroll(auto)

    def _sorted_tiles(self, rows):
        """Icon View order (Sort Icons). User Order = the panel's own order."""
        k = self.icon_sort
        if k == "name":
            return sorted(rows, key=lambda r: r["name"].lower())
        if k == "type":
            return sorted(rows, key=lambda r: (r["kind"].split(" (")[0], r["name"].lower()))
        if k == "duration":
            return sorted(rows, key=lambda r: (getattr(r["m"], "duration", 0.0) if r["m"].kind != "image" else 0.0,
                                               r["name"].lower()))
        if k == "rate":
            return sorted(rows, key=lambda r: (float(getattr(r["m"], "fps", 0.0) or 0.0), r["name"].lower()))
        return rows

    def _rebuild_now(self):
        """List View: the open bin's bins (expandable, nested) and items; Icon / Freeform View: the bins and items
        directly in the open bin. A search or filter looks into every bin below the open one. The selection,
        the current item and the scroll position stay."""
        q = self.search.text().strip().lower()
        pr = self.s.project
        binset = set(pr.bins)
        if self.cur_bin and self.cur_bin not in binset:
            self.cur_bin = ""
        cur = self.cur_bin
        keep = self._capture()
        self._building = True
        self._scrubbing = None
        sorting = self.tree.isSortingEnabled()
        self.tree.setSortingEnabled(False)
        self._items_by_key.clear()
        self.tree.clear()
        self.grid.clear()
        self.free.clear()
        filtering = bool(q) or self.type_filter != "all"
        entries = self._entries()
        query = pr.search_bins.get(self.query_id)
        if self.query_id and not query:
            self.query_id = ""
            if getattr(self, "bin_dock", None):
                self.bin_dock.hide()
        self.sync_title()
        if query:
            entries = [e for e in entries if bin_within(e[-1], query["scope"])
                       and matches(metadata(self, e), query)]
        direct: dict[str, int] = {}         # items + bins directly in each bin
        rows = []
        for key, m, name, kind, dur, tip, fields, bin_ in entries:
            b = bin_ if bin_ in binset else ""
            direct[b] = direct.get(b, 0) + 1
            if not bin_within(b, cur):
                continue
            if filtering and not (self._type_ok(key, m) and
                                  (not q or matches(metadata(self, (key, m, name, kind, dur, tip, fields, bin_)),
                                                    {"rules": [["All Metadata", "Contains", q]]}))):
                continue
            rows.append({"key": key, "m": m, "name": name, "kind": kind, "dur": dur, "tip": tip, "fields": fields,
                         "bin": b})
        for x in pr.bins:
            direct[bin_parent(x)] = direct.get(bin_parent(x), 0) + 1
        inner = [x for x in pr.bins if x != cur and bin_within(x, cur)]
        if filtering:
            named = [x for x in inner if q and self.type_filter == "all" and q in bin_leaf(x).lower()]
            need = set()
            for x in [r["bin"] for r in rows] + named:
                while x and x != cur:
                    need.add(x)
                    x = bin_parent(x)
            tree_bins, tile_bins, tile_rows = [x for x in inner if x in need], named, rows
        else:
            tree_bins = inner
            tile_bins = [x for x in inner if bin_parent(x) == cur]
            tile_rows = [r for r in rows if r["bin"] == cur]

        if query:
            tree_bins, tile_bins, tile_rows = [], [], rows

        def n_text(x):
            n = direct.get(x, 0)
            return f"{n} item" if n == 1 else f"{n} items"

        def bin_tip(x):
            return (f"{bin_leaf(x)}\nBin, {n_text(x)}\nDouble-click to open it; drag items onto it to move them in")
        # List View: bins (parents first), then the items under their bins
        tree_bin_items = {}
        extra = self.add_search_rows(q)
        for x in sorted(tree_bins, key=lambda x: x.count("/")):
            it = QTreeWidgetItem([bin_leaf(x), "Bin"] + [""] * (len(COLUMNS) - 2))
            it.setIcon(0, theme.icon("folder", 18, BIN_COLOR))
            it.setData(0, ROLE_PATH, "bin:" + x)
            it.setData(0, ROLE_BIN, x)
            it.setToolTip(0, bin_tip(x))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            par = tree_bin_items.get(bin_parent(x))
            if par is not None:
                par.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            tree_bin_items[x] = it
        tiles = {}
        offline_color = QColor(OFFLINE_TEXT)
        deferred = len(tile_bins) + len(tile_rows) >= 250 and self.stack.currentWidget() is self.tree
        tile_keys = set() if deferred else {r["key"] for r in tile_rows}
        for r in rows:
            key, m, name, kind, dur, tip, fields = (r[k] for k in ("key", "m", "name", "kind", "dur", "tip", "fields"))
            clock = m.clock if m.kind == "sequence" else source_clock(m)
            frame = 1 / clock.fps
            res = f"{m.width}×{m.height}" if m.width else ""
            fps = fps_text(m.fps) if m.kind in ("video", "sequence", "synthetic") else ""
            off = self.is_offline_key(key)
            if off:       # Media Offline: red, with what happened and how to fix it
                kind = kind.split(" (")[0] + " (offline)"
                tip = self.s.offline_text(m.path)
            if key.startswith("sub:"):
                sc = pr.subclip(key)
                mstart = clock.show(sc["in"]) if sc else ""
                mend = clock.show(max(sc["in"], sc["out"] - frame)) if sc else ""
            elif m.kind == "image":
                mstart = mend = ""
            else:
                mstart = _catalog_time(clock, 0)
                mend = _catalog_time(clock, max(0.0, m.duration - frame))
            it = QTreeWidgetItem([name, kind, dur, res, fps, fields["scene"], fields["shot"],
                                  fields["description"], fields["log_note"], mstart, mend,
                                  "Offline" if off else "Online",
                                  ("Attached" if os.path.isfile(m.proxy) else "Missing")
                                  if getattr(m, "proxy", "") else "", getattr(m, "proxy", "")])
            it.setData(0, ROLE_PATH, key)
            self._items_by_key[key] = [it]
            it.setData(0, ROLE_LABEL, theme.LABELS.get(pr.item_labels.get(key)))
            icon = self._icon(m)
            it.setIcon(0, icon)
            it.setToolTip(0, tip)
            if off:
                for col in range(len(COLUMNS)):
                    it.setForeground(col, offline_color)
                it.setToolTip(1, tip)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            parent = tree_bin_items.get(r["bin"])
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            if key in tile_keys:
                tiles[key] = dict(r, kind=kind, tip=tip, off=off, icon=icon)
        for x, it in tree_bin_items.items():
            it.setExpanded(filtering or x in self._expanded)
        # Icon / Freeform View cards: bins first, then the items (Sort Icons)
        order = [("bin", x) for x in sorted(tile_bins, key=lambda x: bin_leaf(x).lower())] + \
            [("item", r["key"]) for r in self._sorted_tiles([r for r in tile_rows])]
        placed = []
        self._deferred_tiles = deferred
        for what, k in (() if self._deferred_tiles else order):
            for view in (self.grid, self.free):
                if what == "bin":
                    g = QListWidgetItem(theme.icon("folder", 48, BIN_COLOR), f"{bin_leaf(k)}\n{n_text(k)}")
                    g.setData(ROLE_PATH, "bin:" + k)
                    g.setData(ROLE_BIN, k)
                    g.setData(ROLE_NAME, bin_leaf(k))
                    g.setData(ROLE_DUR, "")
                    g.setData(ROLE_TIP, bin_tip(k))
                    g.setToolTip(bin_tip(k))
                    key = "bin:" + k
                else:
                    t = tiles[k]
                    key = k
                    g = QListWidgetItem(t["icon"], f"{t['name']}\n{'MEDIA OFFLINE' if t['off'] else t['dur']}")
                    if t["off"]:
                        g.setForeground(QColor(OFFLINE_TEXT))
                    self._items_by_key[k].append(g)
                    g.setData(ROLE_PATH, k)
                    g.setData(ROLE_NAME, t["name"])
                    g.setData(ROLE_DUR, "MEDIA OFFLINE" if t["off"] else t["dur"])
                    g.setData(ROLE_LABEL, theme.LABELS.get(pr.item_labels.get(k)))
                    g.setData(ROLE_BADGE, self._badge(k, t["m"]))
                    g.setData(ROLE_PROXY, self._items_by_key[k][0].text(12))
                    g.setData(ROLE_TIP, t["tip"])
                    g.setToolTip(t["tip"])
                g.setFlags(g.flags() | Qt.ItemFlag.ItemIsEditable)
                view.addItem(g)
                if view is self.free:
                    placed.append((g, key))
        self.tree.setSortingEnabled(sorting)
        self._layout_free(placed)
        self._building = False
        self._shown = len(order) + extra
        self._update_path()
        self._restore(keep)
        self.update_count()
        self._priority.start(0)

    def _update_path(self):
        """Project file name, then the open bin's path ("› Footage › B-Roll", links back) and Navigate Up."""
        path = getattr(self.s, "path", None)
        self.proj_name.setText(os.path.basename(path) if path else "Untitled.hcproj")
        self.proj_name.setToolTip(path or "Not saved yet")
        cur = self.cur_bin
        self.up_btn.setVisible(bool(cur or self.query_id))
        if self.query_id:
            self.bin_path.setText("› " + html.escape(self.s.project.search_bins[self.query_id]["name"]))
            return
        if not cur:
            self.bin_path.setText("")
            self.bin_path.setToolTip("")
            return
        parts = cur.split("/")
        out = []
        for i, p in enumerate(parts):
            if i == len(parts) - 1:
                out.append(f"<span style='color:{theme.TEXT_BRIGHT}'>{html.escape(p)}</span>")
            else:
                href = "bin:" + quote("/".join(parts[: i + 1]))
                out.append(f"<a href='{href}' style='color:{theme.TEXT_DIM}; text-decoration:none'>{html.escape(p)}</a>")
        sep = f" <span style='color:{theme.TEXT_DIM}'>›</span> "
        self.bin_path.setText(sep.lstrip() + sep.join(out))
        self.bin_path.setToolTip("Open bin: " + cur.replace("/", " › "))

    def update_count(self):
        """ "7 items", or "1 of 7 items selected" while something is selected (like Premiere)."""
        n = getattr(self, "_shown", 0)
        keys = self.selected_keys()
        picked = set(keys)
        previous = set(self.pick_order)
        self.pick_order = [key for key in self.pick_order if key in picked]
        self.pick_order.extend(key for key in keys if key not in previous)
        k = len(keys)
        if k:
            self.count.setText(f"{k} of {n} item selected" if n == 1 else f"{k} of {n} items selected")
        else:
            self.count.setText(f"{n} item" if n == 1 else f"{n} items")

    def _layout_free(self, placed):
        """Saved Freeform positions; new items go in rows below everything placed so far."""
        pos = self.s.project.freeform
        isz = self.free.iconSize()
        cell_w, cell_h, cols = isz.width() + 24, isz.height() + 51, 4
        used = [pos[k] for _, k in placed if k in pos]
        y0 = (max(p[1] for p in used) + cell_h) if used else 8
        i = 0
        for g, key in placed:
            if key in pos:
                self.free.place(g, *pos[key])
            else:
                self.free.place(g, 8 + (i % cols) * cell_w, y0 + (i // cols) * cell_h)
                i += 1

    def save_freeform(self):
        """Remember where every card sits (after one was moved)."""
        pos = {}
        for i in range(self.free.count()):
            g = self.free.item(i)
            pt = self.free.item_pos(g)
            pos[g.data(ROLE_PATH)] = [pt.x(), pt.y()]
        self.free.viewport().update()       # group frames follow their cards
        pr = self.s.project
        if pos != {k: v for k, v in pr.freeform.items() if k in pos}:
            pr.freeform.update(pos)
            self.s.commit()

    # ------------------------------------------------ Freeform groups / stacks
    # stored with the layout: project.freeform["__groups__"] = [{"id", "name", "keys", "stacked", "color"}]
    STACK_STEP = 14

    def groups(self) -> list[dict]:
        return self.s.project.freeform.get("__groups__", [])

    def _set_groups(self, groups, label_commit=True):
        pr = self.s.project
        if groups:
            pr.freeform["__groups__"] = groups
        else:
            pr.freeform.pop("__groups__", None)
        if label_commit:
            self.s.commit()
        self.free.viewport().update()

    def group_selected(self, keys: list[str] | None = None, name: str | None = None) -> str | None:
        """Freeform: put the selected cards (or ``keys``) in a new group (taken out of any other)."""
        keys = list(keys if keys is not None else self.selected_paths())
        if len(keys) < 2:
            return None
        self.save_freeform_silent()
        gs = [{**g, "keys": [k for k in g["keys"] if k not in keys]} for g in self.groups()]
        gs = [g for g in gs if len(g["keys"]) >= 2]
        import uuid
        gid = uuid.uuid4().hex[:8]
        gs.append({"id": gid, "name": name or f"Group {len(gs) + 1}", "keys": keys, "stacked": False,
                   "color": ""})
        self._set_groups(gs)
        return gid

    def _group(self, gid):
        return next((g for g in self.groups() if g["id"] == gid), None)

    def ungroup(self, gid):
        self._set_groups([g for g in self.groups() if g["id"] != gid])

    def rename_group(self, gid, name: str | None = None):
        g = self._group(gid)
        if g is None:
            return
        if name is None:
            name, ok = QInputDialog.getText(self, "Rename Group", "Group name:", text=g["name"])
            if not ok:
                return
        name = name.strip()
        if name and name != g["name"]:
            self._set_groups([{**x, "name": name} if x["id"] == gid else x for x in self.groups()])

    def stack_group(self, gid, on: bool):
        """Stack: the cards pile up (small cascade, like a deck) on the first one; Unstack lays them out in
        a row again. One undo step with the new positions."""
        g = self._group(gid)
        if g is None:
            return
        items = self.free.items_by_key()
        keys = [k for k in g["keys"] if k in items]
        if not keys:
            return
        x0, y0 = min(self.free.item_pos(items[k]).x() for k in keys), min(self.free.item_pos(items[k]).y() for k in keys)
        isz = self.free.iconSize()
        cell_w = isz.width() + 24
        for i, k in enumerate(keys):
            if on:
                self.free.place(items[k], x0 + i * self.STACK_STEP, y0 + i * self.STACK_STEP)
            else:
                self.free.place(items[k], x0 + i * cell_w, y0)
        self.save_freeform_silent()
        self._set_groups([{**x, "stacked": bool(on)} if x["id"] == gid else x for x in self.groups()])

    def save_freeform_silent(self):
        """Positions into the project without an undo step of their own (part of the next commit)."""
        for i in range(self.free.count()):
            it = self.free.item(i)
            pt = self.free.item_pos(it)
            self.s.project.freeform[it.data(ROLE_PATH)] = [pt.x(), pt.y()]

    def reset_freeform(self):
        if self.s.project.freeform:
            self.s.project.freeform = {}
            self.s.commit()
            self.rebuild()

    # ------------------------------------------------ metadata (List View)
    def _on_sequences(self):
        # a rename typed in the List View arrives inside that item's own itemChanged: rebuilding the
        # tree right then deletes the item under Qt's feet (intermittent segfault) -> rebuild later
        if self._in_item_change:
            QTimer.singleShot(0, self.rebuild)
        else:
            self.rebuild()

    def _on_item_changed(self, it, col):
        if self._building or col not in META_COLS:
            return
        self._in_item_change = True
        try:
            self._item_changed(it, col)
        finally:
            self._in_item_change = False

    def _item_changed(self, it, col):
        key = it.data(0, ROLE_PATH)
        if not key:
            return
        if col == 0:
            self.apply_rename(key, it.text(0), from_tree=True)
            return
        text = it.text(col).strip()
        pr = self.s.project
        if key.startswith(("seq:", "bin:", "find:")):
            QTimer.singleShot(0, self.rebuild)     # sequences and bins keep no metadata; undo the edit
            return
        if key.startswith("syn:"):
            it_ = pr.synthetic(key)
            if it_ is None:
                return
            it_[META_COLS[col]] = text
        elif key.startswith("sub:"):
            sc = pr.subclip(key)
            if sc is None:
                return
            sc[META_COLS[col]] = text
        else:
            m = pr.media.get(key)
            if m is None:
                return
            setattr(m, META_COLS[col], text)
        self.s.commit()
        QTimer.singleShot(0, self.s.itemsChanged.emit)

    def _refresh_names(self):
        """Icon / Freeform labels after a rename in the List View (keeps the tree as it is)."""
        names = {key: (name, dur) for key, _, name, _, dur, *_ in self._entries()}
        for view in (self.grid, self.free):
            for i in range(view.count()):
                g = view.item(i)
                nd = names.get(g.data(ROLE_PATH))
                if nd:
                    g.setText(f"{nd[0]}\n{nd[1]}")

    def _header_menu(self, pos):
        m = QMenu(self)
        for c in range(1, len(COLUMNS)):
            a = m.addAction(COLUMNS[c])
            a.setCheckable(True)
            a.setChecked(not self.tree.isColumnHidden(c))
            a.toggled.connect(lambda on, c=c: self.tree.setColumnHidden(c, not on))
        m.exec(self.tree.header().mapToGlobal(pos))

    # ------------------------------------------------ hover scrub (Icon / Freeform View)
    def _real_media(self, key):
        """(MediaInfo, in, out) of a Project item key."""
        pr = self.s.project
        sc = pr.subclip(key) if key and key.startswith("sub:") else None
        if sc is not None:
            m = pr.media.get(sc["path"])
            return (m, sc["in"], sc["out"]) if m else (None, 0, 0)
        m = pr.media.get(key)
        return (m, 0.0, m.duration) if m else (None, 0, 0)

    def _end_scrub(self):
        if self._scrubbing is None:
            return
        view, g, key = self._scrubbing[:3]
        self._scrubbing = None
        m, _, _ = self._real_media(key)
        try:
            if m is not None:
                g.setIcon(self._icon(m))
            g.setToolTip(g.data(ROLE_TIP) or "")
        except RuntimeError:
            pass        # the item went away (rebuild)

    def _scrub(self, view, g, frac):
        if not self.hover_scrub:
            self._end_scrub()
            return
        key = g.data(ROLE_PATH) if g is not None else None
        m, a, b = self._real_media(key)
        if m is None or m.kind != "video" or self.s.is_offline(m.path):
            self._end_scrub()
            return
        if self._scrubbing is not None and self._scrubbing[1] is not g:
            self._end_scrub()
        frac = max(0.0, min(1.0, frac))
        self._scrubbing = (view, g, key, frac)
        t = a + frac * (b - a)
        pm = self.assets.scrub_frame(m.path, t / max(1e-6, m.duration))
        if pm is None:
            self.assets.request_scrub(m)
            return
        g.setIcon(QIcon(pm))
        g.setToolTip(f"{source_clock(m).show(t)} — {m.name}")

    def scrub_time(self) -> float | None:
        """Source time under the mouse while scrubbing (None when not scrubbing)."""
        if self._scrubbing is None:
            return None
        _, _, key, frac = self._scrubbing
        m, a, b = self._real_media(key)
        return a + frac * (b - a) if m else None

    def _on_scrub_ready(self, path):
        if self._scrubbing is not None:
            view, g, key, frac = self._scrubbing
            try:
                self._scrub(view, g, frac)
            except RuntimeError:
                self._scrubbing = None

    def _renamed(self, key):
        if self.query_id or self.search.text() or self.stack.currentWidget() is not self.tree:
            self.rebuild()
            return
        m = self.s.project.media.get(key)
        row = self._items_by_key.get(key)
        if not m or not row:
            return
        self._building = True
        try:
            it = row[0]
            it.setText(0, m.display)
            if not self.is_offline_key(key):
                tip = m.display + "\n" + it.toolTip(0).partition("\n")[2]
                it.setToolTip(0, tip)
            self._deferred_tiles = True
        finally:
            self._building = False

    def _refresh_icon(self, path):
        m = self.s.project.media.get(path)
        if m is None:
            return
        ic = self._icon(m)
        keys = {path} | {"sub:" + x["id"] for x in self.s.project.subclips if x["path"] == path}
        was, self._building = self._building, True
        try:
            for key in keys:
                row = self._items_by_key.get(key)
                if row:
                    row[0].setIcon(0, ic)
                    for tile in row[1:]:
                        tile.setIcon(ic)
        finally:
            self._building = was

    def _dbl_tree(self, it, col):
        p = it.data(0, ROLE_PATH)
        if p and p.startswith(("bin:", "find:")):
            self.open_key(p)
        elif p and col in META_COLS and col != 0:
            self.tree.editItem(it, col)          # metadata cells: double-click edits
        elif p:
            self.openInSource.emit(p)

    def selected_keys(self) -> list[str]:
        """Selected items and bins ("bin:<path>") of the current view."""
        view = self.stack.currentWidget()
        if view is self.tree:
            return [i.data(0, ROLE_PATH) for i in self.tree.selectedItems() if i.data(0, ROLE_PATH)]
        return [i.data(ROLE_PATH) for i in view.selectedItems() if i.data(ROLE_PATH)]

    def selected_paths(self) -> list[str]:
        """Selected Project items (no bins)."""
        return [k for k in self.selected_keys() if not k.startswith(("bin:", "find:"))]

    def selected_bins(self) -> list[str]:
        return [k[4:] for k in self.selected_keys() if k.startswith("bin:")]

    # ------------------------------------------------ bin / menu
    def _bin_targets(self, moving_bins) -> list[str]:
        """Bins items can be moved to (not a moving bin or one inside it), root first."""
        return [""] + [b for b in self.s.project.bins if not any(bin_within(b, x) for x in moving_bins)]

    def _menu(self, pos):
        """Right-click menu, in a fixed order: View on top, then what to do with the item (open, edit, put into
        the sequence), organise it, new items, file actions, Remove, and Properties always last."""
        paths = self.selected_paths()
        bins = self.selected_bins()
        pr = self.s.project
        m = QMenu(self)
        vm = m.addMenu("View")
        for view, name in ((VIEW_LIST, "List"), (VIEW_ICON, "Icon"), (VIEW_FREE, "Freeform")):
            a = vm.addAction(name, lambda v=view: self.set_view(v))
            a.setCheckable(True)
            a.setChecked(self.stack.currentIndex() == view)
        vm.addSeparator()
        a = vm.addAction("Hover Scrub (Shift+H)", lambda: self.toggle_hover_scrub())
        a.setCheckable(True)
        a.setChecked(self.hover_scrub)
        if self.cur_bin:
            m.addAction("Navigate Up", self.go_up)
        m.addSeparator()
        offline = [self._real(p) for p in paths if self.is_offline_key(p)]
        if offline:       # Media Offline: the fixes come first among the item's actions
            m.addAction("Link Media…", lambda: self.controller().link_media(offline))
            m.addAction("Remove Missing Media…", lambda: self.controller().remove_missing(offline))
            m.addSeparator()
        searches = [k for k in self.selected_keys() if k.startswith("find:")]
        m.addAction("Find…", lambda: self.find())
        m.addAction("New Search Bin…", lambda: self.search_bin())
        m.addAction("Remove Unused…", self.remove_unused)
        if searches or self.query_id:
            key = searches[0] if searches else self.query_id
            m.addAction("Edit Search Bin…", lambda: self.search_bin(key))
            if searches:
                m.addAction("Open Search Bin", lambda: self.activate_bin("", key))
                m.addAction("Rename (F2)", lambda: self.rename_item(key))
                m.addAction("Delete Search Bin", lambda: self.remove_selected())
                self._last_menu = m
                if not getattr(self, "_no_exec_menu", False):
                    m.exec(self.sender().viewport().mapToGlobal(pos))
                return
        if paths:
            labels = m.addMenu("Label")
            labels.addAction("Default", lambda: self.label_items(""))
            for name, color in theme.LABELS.items():
                swatch = QPixmap(12, 12)
                swatch.fill(QColor(color))
                labels.addAction(QIcon(swatch), name, lambda checked=False, n=name: self.label_items(n))
            m.addAction("Copy", self.copy_items)
            from .. import clip_tools
            m.addAction("Automate To Sequence…", self.automate)
            m.addAction("Merge Clips…", lambda: clip_tools.sync_dialog(self.controller(), self))
            m.addAction("Create Multi-Camera Source Sequence…",lambda:clip_tools.sync_dialog(self.controller(),self,True))
            sub = m.addMenu("Modify")
            for option in ("Audio Channels", "Interpret Footage", "Field Options", "Make Offline"):
                sub.addAction(option + "…", lambda checked=False, opt=option: clip_tools.modify(self.controller(), opt, self))
        m.addAction("Paste", self.paste_items).setEnabled(bool(getattr(self.s, "project_clipboard", [])))
        m.addSeparator()
        if bins and not paths:          # a bin: open, rename, organise, clear
            if len(bins) == 1:
                m.addAction("Open Bin", lambda: self.open_bin(bins[0]))
                m.addAction("Open Bin in New Tab", lambda: self.activate_bin(bins[0], mods=Qt.KeyboardModifier.NoModifier))
                m.addAction("Open Bin in New Window", lambda: self.activate_bin(bins[0], mods=Qt.KeyboardModifier.AltModifier))
                m.addAction("Rename (F2)", lambda: self.rename_item("bin:" + bins[0]))
            self._move_menu(m, [], bins)
            m.addSeparator()
            m.addAction("New Bin", lambda: self.new_bin())
            m.addAction("Import Media… (Ctrl+I)", self.importRequested.emit)
            m.addSeparator()
            m.addAction("Clear (Delete)", lambda: self.remove_selected())
            self._last_menu = m
            if getattr(self, "_no_exec_menu", False):
                return
            m.exec(self.sender().viewport().mapToGlobal(pos))
            return
        syn = pr.synthetic(paths[0]) if paths and paths[0].startswith("syn:") else None
        if paths:
            # open / edit
            if syn is not None:
                if syn["type"] == "color":
                    m.addAction("Edit Color…", lambda: self.controller().edit_synthetic(syn["id"]))
                elif syn["type"] == "leader":
                    m.addAction("Counting Leader Setup…", lambda: self.controller().edit_synthetic(syn["id"]))
            else:
                m.addAction("Open Sequence" if paths[0].startswith("seq:") else "Open in Source Monitor",
                            lambda: self.openInSource.emit(paths[0]))
            if not bins and all(k.startswith("seq:") for k in paths):
                ids = [k[4:] for k in paths]
                m.addAction("Duplicate", lambda: self.duplicateRequested.emit(ids))
            if paths[0].startswith("seq:"):
                m.addAction("Sequence Settings…", lambda: self.controller().sequence_settings(paths[0][4:]))
            # into the sequence
            m.addSeparator()
            m.addAction("Insert at Playhead", lambda: self.controller().insert_paths(paths, "insert"))
            m.addAction("Overwrite at Playhead", lambda: self.controller().insert_paths(paths, "overwrite"))
            pm0 = pr.media.get(paths[0])
            if pm0 is not None and pm0.kind == "video":
                m.addAction("New Sequence From Clip", lambda: self.s.sequence_from_media(paths[0]))
            # organise
            m.addSeparator()
            if len(paths) == 1 and (paths[0].startswith(("seq:", "sub:", "syn:")) or self.stack.currentIndex() == VIEW_LIST):
                m.addAction("Rename (F2)", lambda: self.rename_item(paths[0]))
            self._move_menu(m, paths, bins)
            m.addAction("New Bin from Selection", lambda: self.new_bin(paths + ["bin:" + b for b in bins]))
            pm_, _, _ = self._real_media(paths[0])
            if pm_ is not None and pm_.kind == "video" and not paths[0].startswith("sub:"):
                st = self.scrub_time() if self._scrubbing is not None and self._scrubbing[2] == paths[0] else None
                m.addAction("Set Poster Frame (Shift+P)", lambda: self.set_poster_frame(paths[0], st))
                if pm_.poster >= 0:
                    m.addAction("Clear Poster Frame", lambda: self.clear_poster_frame(paths[0]))
            if not paths[0].startswith(("seq:", "syn:")):
                m.addAction("Create Proxies", lambda: self._proxy(paths))
                if all(k in pr.media and pr.media[k].kind == "video" for k in paths):
                    from .media_links import choose
                    from .folder_links import locate
                    m.addAction("Locate Folder — Reconnect…", lambda: locate(self.controller(), paths, False, self))
                    m.addAction("Locate Folder — Proxies…", lambda: locate(self.controller(), paths, True, self))
                    m.addAction("Attach Proxies…", lambda: choose(self, paths, True))
                    m.addAction("Reconnect Full Resolution Media…", lambda: choose(self, paths, False))
            if len(paths) == 1 and self._real(paths[0]) in pr.media:
                m.addAction("Replace Footage…", lambda: self.controller().replace_footage(paths[0]))
        # new
        m.addSeparator()
        m.addMenu(self.new_item_menu(m))
        m.addAction("New Bin", lambda: self.new_bin())
        m.addAction("Import Media… (Ctrl+I)", self.importRequested.emit)
        if self.stack.currentIndex() == VIEW_FREE:
            m.addSeparator()
            g = self.free.group_at(pos)
            if g is not None:
                gid = g["id"]
                m.addAction("Rename Group…", lambda: self.rename_group(gid))
                if g.get("stacked"):
                    m.addAction("Unstack", lambda: self.stack_group(gid, False))
                else:
                    m.addAction("Stack", lambda: self.stack_group(gid, True))
                m.addAction("Ungroup", lambda: self.ungroup(gid))
            elif len(paths) >= 2:
                m.addAction("Group", lambda: self.group_selected())
            m.addAction("Reset Freeform Layout", self.reset_freeform)
        if paths:
            m.addSeparator()
            real = self._real(paths[0])
            if not real.startswith(("seq:", "syn:")):
                m.addAction("Reveal in Explorer", lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(os.path.dirname(real))))
            m.addAction("Clear (Delete)", lambda: self.remove_selected())
            if len(paths) == 1:
                m.addSeparator()
                m.addAction("Properties…", lambda: self.controller().show_properties(paths[0]))
        self._last_menu = m           # tests read the entries
        if getattr(self, "_no_exec_menu", False):
            return
        m.exec(self.sender().viewport().mapToGlobal(pos))

    def _move_menu(self, m: QMenu, paths, bins):
        """Move to Bin ▸ (Root), Footage, Footage › B-Roll… (not into a bin being moved)."""
        mv = m.addMenu("Move to Bin")
        keys = list(paths) + ["bin:" + b for b in bins]
        for b_ in self._bin_targets(bins):
            a = mv.addAction(b_.replace("/", " › ") if b_ else "(Root)", lambda b_=b_: self._move_to_bin(keys, b_))
            a.setIcon(theme.icon("folder", 14, BIN_COLOR))
        return mv

    def _real(self, key: str) -> str:
        sc = self.s.project.subclip(key) if key.startswith("sub:") else None
        return sc["path"] if sc else key

    def _move_to_bin(self, paths, b):
        """Move to Bin (menu): items and "bin:<path>" keys into bin `b`, one undo step."""
        return self.drop_into_bin(list(paths), b)

    def _proxy(self, paths):
        folder = os.path.join(os.path.dirname(self.s.path) if self.s.path else os.path.expanduser("~"),
                              "AstroCut Proxies")
        n = 0
        for p in paths:
            m = self.s.project.media.get(p)
            if m and m.kind == "video":
                self.assets.make_proxy(m, folder)
                n += 1
        self.s.message.emit(f"Creating {n} proxies in the background… (saved to {folder})", 6000)

    def _clear_bins(self, bins, permanent: bool = False) -> bool:
        """Clear bins (asks first when one is not empty). Returns False when the user said no."""
        info = self.s.bin_contents(bins)
        n_items, n_sub = len(info["items"]), len(info["bins"]) - len(bins)
        if n_items or n_sub or permanent:
            names = ", ".join(f'"{bin_leaf(b)}"' for b in bins[:5]) + ("…" if len(bins) > 5 else "")
            what = []
            if n_items:
                what.append(f"{n_items} item{'s' if n_items != 1 else ''}")
            if n_sub:
                what.append(f"{n_sub} bin{'s' if n_sub != 1 else ''}")
            text = (f"Clear bin{'s' if len(bins) > 1 else ''} {names}" +
                    (f" with {' and '.join(what)} in it" if what else "") + "?\n"
                    "Items nothing uses are removed from the project. Sequences and media used in a sequence "
                    "are kept and moved up out of the bin.\nFiles on disk are not deleted.\n" +
                    ("This cannot be undone." if permanent else "Edit > Undo brings it back."))
            if not self._confirm("Clear Bin" + (" Permanently" if permanent else ""), text):
                return False
        res = self.s.remove_bins(bins)
        msg = f"Cleared {res['bins']} bin{'s' if res['bins'] != 1 else ''}"
        if res["removed"]:
            msg += f", removed {res['removed']} unused item{'s' if res['removed'] != 1 else ''}"
        if res["kept"]:
            msg += f"; kept {len(res['kept'])} in use (moved up)"
        self.s.message.emit(msg + ". Files on disk are not touched.", 6000)
        return True

    def _confirm(self, title: str, text: str) -> bool:
        hook = getattr(self, "_confirm_hook", None)     # tests answer here instead of a modal box
        if hook is not None:
            return bool(hook(title, text))
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def eventFilter(self, obj, e):
        """The Project panel's keys while one of its views has the focus (they win over the window's Timeline
        keys): Delete / Backspace clears the selection (undoable), Shift+Delete for good; F2 / Enter renames in
        place; arrows, Home / End, Page Up / Down move the selection (Shift extends it); Ctrl+A selects all;
        Ctrl+Page Up / Down = List / Icon View; Shift+\\ toggles them; Shift+[ / ] thumbnail size;
        Shift+H hover scrub."""
        t = e.type()
        if t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return super().eventFilter(obj, e)
        k, mods = e.key(), e.modifiers()
        M = Qt.KeyboardModifier
        ctrl, shift, alt = bool(mods & M.ControlModifier), bool(mods & M.ShiftModifier), bool(mods & M.AltModifier)
        act = None
        if ctrl and not (shift or alt) and k in (Qt.Key.Key_C, Qt.Key.Key_V) and self.window() is not self.controller():
            act = self.copy_items if k == Qt.Key.Key_C else self.paste_items
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not (ctrl or alt):
            act = lambda: self.selected_keys() and self.remove_selected(permanent=shift)
        elif (k == Qt.Key.Key_F2 or k in (Qt.Key.Key_Return, Qt.Key.Key_Enter)) and not (ctrl or alt or shift):
            act = self._rename_selected
        elif k == Qt.Key.Key_A and ctrl and not (shift or alt):
            act = obj.selectAll
        elif k == Qt.Key.Key_PageUp and ctrl and not alt:
            act = lambda: self.set_view(VIEW_LIST)
        elif k == Qt.Key.Key_PageDown and ctrl and not alt:
            act = lambda: self.set_view(VIEW_ICON)
        elif shift and not (ctrl or alt) and k in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BraceLeft):
            act = lambda: self.step_thumb(-1)
        elif shift and not (ctrl or alt) and k in (Qt.Key.Key_BracketRight, Qt.Key.Key_BraceRight):
            act = lambda: self.step_thumb(1)
        elif shift and not (ctrl or alt) and k in (Qt.Key.Key_Backslash, Qt.Key.Key_Bar):
            act = self.toggle_view
        elif shift and not (ctrl or alt) and k == Qt.Key.Key_H:
            act = self.toggle_hover_scrub
        elif k in NAV_KEYS and not alt:
            if t == QEvent.Type.ShortcutOverride:
                e.accept()          # the view moves its selection, not the playhead
                return True
            return False
        if act is None:
            return super().eventFilter(obj, e)
        e.accept()
        if t == QEvent.Type.KeyPress:
            act()
        return True

    def remove_selected(self, permanent: bool = False):
        """Clear / Remove from Project. Sequences always ask first (everything in them goes; the last one
        too: the Timeline then shows "(no sequences)"). A bin with something in it asks too: what nothing uses
        goes with it; sequences and media used in a sequence move up to where the bin was. Files on disk are
        never touched. Undo brings items back, except after Shift+Delete."""
        searches = [k for k in self.selected_keys() if k.startswith("find:")]
        if searches:
            for key in searches:
                self.s.project.search_bins.pop(key, None)
            self.s.commit(label="Delete Search Bin")
            self.s.itemsChanged.emit()
            return
        bins = self.selected_bins()
        paths = self.selected_paths()
        if not paths and not bins:
            return
        if bins and not self._clear_bins(bins, permanent):
            return
        paths = [p for p in paths if p in set(self.s.item_keys())]
        if not paths:
            if permanent:
                self.s.history.reset(self.s.project)
                self.s.history.labels[0] = "Delete Permanently"
                self.s.changed.emit()
            self.rebuild()
            return
        seqs = [p for p in paths if p.startswith("seq:")]
        pr = self.s.project
        if seqs or permanent:
            names = [(pr.seq_meta(p[4:]) or {}).get("name", "?") if p.startswith("seq:") else
                     (pr.synthetic(p) or {}).get("name", p) if p.startswith("syn:") else
                     next((x["name"] for x in pr.subclips if "sub:" + x["id"] == p), p) if p.startswith("sub:")
                     else os.path.basename(p) for p in paths]
            text = ("Delete " + (f"{len(paths)} items" if len(paths) > 1 else f'"{names[0]}"') + "?\n" +
                    ("\n".join(names[:10]) + "\n" if len(paths) > 1 else "") +
                    ("Everything in a deleted sequence is removed with it.\n" if seqs else "") +
                    ("This cannot be undone." if permanent else "Edit > Undo brings it back."))
            if not self._confirm("Delete" + (" Permanently" if permanent else ""), text):
                return
        for p in seqs:
            self.s.delete_sequence(p[4:])
        paths = [p for p in paths if not p.startswith("seq:")]
        syns = [p for p in paths if p.startswith("syn:")]
        if syns:     # synthetic items: only when no clip uses them (like media)
            pr = self.s.project
            busy = [pr.synthetic(p)["name"] for p in syns if pr.synthetic(p) and pr.synthetic_clips(p[4:])]
            if busy:
                QMessageBox.information(self, "Project", "Cannot remove items that are used in a sequence:\n" +
                                        "\n".join(busy[:10]))
            gone = {p[4:] for p in syns if pr.synthetic(p) and not pr.synthetic_clips(p[4:])}
            if gone:
                pr.synthetics = [x for x in pr.synthetics if x["id"] not in gone]
                for k in gone:
                    pr.freeform.pop("syn:" + k, None)
                self.s.commit()
            paths = [p for p in paths if not p.startswith("syn:")]
        subs = {p[4:] for p in paths if p.startswith("sub:")}
        if subs:    # a subclip is only a saved range: removing it never touches the timeline
            self.s.project.subclips = [x for x in self.s.project.subclips if x["id"] not in subs]
            self.s.commit()
            paths = [p for p in paths if not p.startswith("sub:")]
        pr = self.s.project
        used = {c.get("path") for sid in pr.sequence_ids() for c in (pr.seq_data(sid) or {}).get("clips", [])}
        used |= {x["path"] for x in pr.subclips}
        used.update((c if isinstance(c,dict) else vars(c)).get("unrendered",{}).get("path")
                    for c in pr.all_clips())
        busy = [p for p in paths if p in used]
        if busy:
            QMessageBox.information(self, "Project", "Cannot remove media that is used in the timeline:\n" +
                                    "\n".join(os.path.basename(b) for b in busy[:10]))
        free = [p for p in paths if p not in used and p in pr.media]
        if free:
            self.s.commit()     # imports are no undo step: record them first, so Undo can bring the files back
            self.s.remove_media(free)
        if permanent:       # Shift+Delete: no way back (the History starts again here)
            self.s.history.reset(self.s.project)
            self.s.history.labels[0] = "Delete Permanently"
            self.s.changed.emit()
        self.rebuild()
