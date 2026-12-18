"""Project panel: kho media có Bin (thư mục), xem dạng danh sách hoặc lưới, tìm kiếm, proxy."""
from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox, QSlider, QStackedWidget, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import ffmpeg_utils as fu
from .. import recent, seekproxy, tempfiles, theme
from .. import synthetic as sy
from ..model import MediaInfo, media_kind_from_ext
from ..session import Session
from ..timeline import MEDIA_MIME, WAVE_RATE, fmt_tc, wave_key

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_BIN = Qt.ItemDataRole.UserRole + 1
ROLE_TIP = Qt.ItemDataRole.UserRole + 2
ROLE_BADGE = Qt.ItemDataRole.UserRole + 5     # Icon / Freeform View: what the item is (small icon on the thumbnail)

# List View columns; the editable ones map to MediaInfo / subclip fields (Name -> label / name)
# stored in this order; shown like Premiere: Name, Frame Rate, Media Start, Media End, then the rest (SHOWN)
COLUMNS = ["Name", "Type", "Duration", "Frame Size", "Frame Rate", "Scene", "Shot", "Description", "Log Note",
           "Media Start", "Media End"]
SHOWN = [0, 4, 9, 10, 1, 2, 3, 5, 6, 7, 8]
META_COLS = {0: "label", 5: "scene", 6: "shot", 7: "description", 8: "log_note"}
# badge on an Icon View thumbnail: (icon names drawn side by side, tooltip type word)
BADGES = {"av": ("camera", "audio"), "video": ("camera",), "audio": ("audio",), "image": ("grid",),
          "sequence": ("filmstrip",), "item": ("new",), "subclip": ("camera",)}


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


class _BadgeDelegate(QStyledItemDelegate):
    """Icon / Freeform View: a small type icon at the bottom right of each thumbnail (audio only, video with
    sound, sequence, item…)."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        kind = index.data(ROLE_BADGE)
        if not kind or kind not in BADGES:
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        w = opt.widget
        if w is None:
            return
        r = w.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemDecoration, opt, w)
        if opt.icon.isNull() or r.isEmpty():
            return
        sz = opt.icon.actualSize(opt.decorationSize)
        ix = r.x() + (r.width() - sz.width()) // 2
        iy = r.y() + (r.height() - sz.height()) // 2
        names = BADGES[kind]
        g = 14
        bw, bh = len(names) * g + 4, g + 4
        bx, by = ix + sz.width() - bw - 3, iy + sz.height() - bh - 3
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 170))
        painter.drawRoundedRect(bx, by, bw, bh, 3, 3)
        for k, name in enumerate(names):
            painter.drawPixmap(bx + 2 + k * g, by + 2, theme.icon(name, g, "#e8e8e8").pixmap(g, g))
        painter.restore()
SCRUB_FRAMES = 20
THUMB_MIN, THUMB_MAX = 80, 300      # Icon View thumbnail width range (slider)
VIEW_ICON, VIEW_LIST, VIEW_FREE = 0, 1, 2


class Assets(QObject):
    """Ảnh thu nhỏ, dạng sóng âm, proxy — tạo ở luồng nền."""
    updated = pyqtSignal(str)
    _thumb = pyqtSignal(str, str)
    _sprite = pyqtSignal(str, str)
    scrubReady = pyqtSignal(str)
    proxyDone = pyqtSignal(str, str, bool)
    seekProxyReady = pyqtSignal(str, str)
    _seek_done = pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self.thumbs: dict[str, QPixmap] = {}
        self.waves: dict = {}
        self.show_thumbs = True
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.tmp = tempfiles.make("assets")
        self._started: set[str] = set()
        self._thumb.connect(self._on_thumb)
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
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.proxy_pool.shutdown(wait=False, cancel_futures=True)
        seekproxy.stop_all()
        tempfiles.remove(self.tmp)

    def request_seek_proxy(self, m: MediaInfo):
        """Make (or find) the seek proxy of a video whose far seeks are slow (long GOP, > 1080p, HEVC…)."""
        if m.kind != "video" or m.path in self._seek_started or not seekproxy.enabled():
            return
        self._seek_started.add(m.path)

        def job():
            have = seekproxy.existing(m.path)
            if have is None and seekproxy.needed(m):
                have = seekproxy.make(m.path)
            if have:
                self._seek_done.emit(m.path, have)
        self.proxy_pool.submit(job)

    def _on_seek_proxy(self, path, out):
        self.seek_proxies[path] = out
        self.seekProxyReady.emit(path, out)

    def request_scrub(self, m: MediaInfo):
        if m.kind != "video" or m.path in self._scrub_started:
            return
        self._scrub_started.add(m.path)

        def job():
            out = os.path.join(self.tmp, f"{abs(hash(m.path))}_scrub.jpg")
            if fu.scrub_sprite(m.path, out, m.duration, SCRUB_FRAMES):
                self._sprite.emit(m.path, out)
        self.pool.submit(job)

    def _on_sprite(self, path, jpg):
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

    def request_generated(self, path: str):
        """Waveform of a generated sound ("syn:…": a Bars and Tone tone, Counting Leader blips)."""
        if path in self._started:
            return
        self._started.add(path)
        self.pool.submit(self._wave_job, path, 0)

    def request(self, m: MediaInfo):
        if m.path in self._started:
            return
        self._started.add(m.path)
        if m.kind == "image":
            pm = QPixmap(m.path)
            if not pm.isNull():
                self.thumbs[m.path] = pm.scaledToHeight(108, Qt.TransformationMode.SmoothTransformation)
                self.updated.emit(m.path)
        elif m.kind == "video":
            self.pool.submit(self._thumb_job, m.path, self.poster_time(m))
        for k in range(m.n_audio):
            self.pool.submit(self._wave_job, m.path, k)

    @staticmethod
    def poster_time(m: MediaInfo) -> float:
        return m.poster if m.poster >= 0 else min(1.0, m.duration / 3)

    def refresh_poster(self, m: MediaInfo):
        """Make the thumbnail again from the media's (new) poster frame."""
        if m.kind == "video":
            self._started.add(m.path)
            self.pool.submit(self._thumb_job, m.path, self.poster_time(m))

    def _thumb_job(self, path, at):
        out = os.path.join(self.tmp, f"{abs(hash(path))}_{int(at * 1000)}.jpg")
        if fu.thumbnail(path, out, at, width=320):
            self._thumb.emit(path, out)

    def _wave_job(self, path, stream=0):
        try:
            self.waves[wave_key(path, stream)] = fu.waveform(path, WAVE_RATE, stream)
            self.updated.emit(path)
        except Exception:
            pass

    def _on_thumb(self, path, jpg):
        pm = QPixmap(jpg)
        if not pm.isNull():
            self.thumbs[path] = pm
            self.updated.emit(path)

    def make_proxy(self, m: MediaInfo, folder: str):
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, os.path.splitext(m.name)[0] + "_proxy.mp4")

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
    """Accept files dragged in from File Explorer (calls self.on_files(paths))."""
    on_files = None

    def _ext(self, e):
        md = e.mimeData()
        return md.hasUrls() and not md.hasFormat(MEDIA_MIME)

    def dragEnterEvent(self, e):
        if self._ext(e):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if not self._ext(e):
            e.ignore()
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        if self.on_files:
            self.on_files(dropped_files(e.mimeData()))


def _drag_line(project, key: str) -> str:
    """MEDIA_MIME line for a Project item: a file path, or "path|in|out" for a subclip ("sub:<id>")."""
    sc = project.subclip(key) if project is not None and key.startswith("sub:") else None
    return f"{sc['path']}|{sc['in']}|{sc['out']}" if sc else key


OFFLINE_TEXT = "#ff6b5e"     # Project item names of Media Offline files

# label colors by type: a thin stripe at the start of each List View row (like Premiere)
LABEL_COLORS = {"Video": "#5b7be8", "Audio": "#2fb5a0", "Image": "#b07ad8", "Sequence": "#3fbf4a",
                "Subclip": "#e0a040", "Bin": "#c8a040", **{n: "#a68be0" for n, _ in sy.TYPES.values()}}


def synthetic_thumb(it: dict, w: int = 96, h: int = 54) -> QPixmap:
    """Project panel thumbnail of a synthetic item."""
    t = it["type"]
    if t == "bars":
        return QPixmap.fromImage(sy.bars_image(w, h))
    if t == "leader":
        return QPixmap.fromImage(sy.leader_image(w, h, sy.LEADER_COUNT_START + 1.35, it["fps"], it["leader"]))
    pm = QPixmap(w, h)
    if t == "adjust":
        pm.fill(QColor("#2a2a2a"))
        p = QPainter(pm)
        p.setPen(QPen(QColor("#a68be0"), 2))
        p.drawRect(3, 3, w - 7, h - 7)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "fx")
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

    def drawRow(self, painter, option, index):
        super().drawRow(painter, option, index)
        col = label_color(index.siblingAtColumn(1).data())
        if col:
            r = option.rect
            painter.fillRect(r.x(), r.y() + 2, 4, r.height() - 4, QColor(col))

    def mimeData(self, items):
        md = QMimeData()
        pr = self.project() if self.project else None
        paths = [_drag_line(pr, i.data(0, ROLE_PATH)) for i in items if i.data(0, ROLE_PATH)]
        md.setData(MEDIA_MIME, "\n".join(paths).encode("utf-8"))
        return md

    def mimeTypes(self):
        return [MEDIA_MIME]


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
        r = self.visualItemRect(it)
        self.scrub_cb(self, it, (e.position().x() - r.x()) / max(1, r.width()))

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if self.scrub_cb is not None:
            self.scrub_cb(self, None, 0.0)

    def mimeData(self, items):
        md = QMimeData()
        pr = self.project() if self.project else None
        md.setData(MEDIA_MIME, "\n".join(_drag_line(pr, i.data(ROLE_PATH)) for i in items).encode("utf-8"))
        return md

    def mimeTypes(self):
        return [MEDIA_MIME]


class _Free(_Grid):
    """Freeform View: cards placed anywhere; moving one inside the view keeps it where it is dropped."""
    moved_cb = None

    def dragEnterEvent(self, e):
        if e.source() is self:
            QListWidget.dragEnterEvent(self, e)
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.source() is self:
            QListWidget.dragMoveEvent(self, e)
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.source() is self:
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


class _MetaDelegate(QStyledItemDelegate):
    """Only the metadata columns of the List View can be edited."""

    def createEditor(self, parent, option, index):
        if index.column() not in META_COLS:
            return None
        return super().createEditor(parent, option, index)


class ProjectPanel(QWidget):
    openInSource = pyqtSignal(str)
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
        pic = QLabel()
        pic.setPixmap(theme.icon("filmstrip", 14, "#9a9a9a").pixmap(14, 14))
        pl.addWidget(pic)
        self.proj_name = QLabel("Untitled")
        self.proj_name.setObjectName("Dim")
        pl.addWidget(self.proj_name, 1)
        v.addWidget(prow)
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(6, 3, 6, 4)
        self.count = QLabel("")
        self.count.setObjectName("Dim")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.addAction(theme.icon("search", 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(self.rebuild)
        tl.addWidget(self.search, 1)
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
        tl.addStretch(1)
        tl.addWidget(self.count)
        v.addWidget(top)

        self._building = False
        self._scrubbing = None
        self._in_item_change = False
        self.tree = _Tree()
        self.tree.project = lambda: self.s.project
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
        self.tree.setIconSize(QSize(40, 24))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.tree.setAcceptDrops(True)
        self.tree.on_files = self.import_dropped
        self.tree.itemDoubleClicked.connect(self._dbl_tree)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)

        self.grid = _Grid()
        self.grid.project = lambda: self.s.project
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
        self.grid.itemDoubleClicked.connect(lambda it: self.openInSource.emit(it.data(ROLE_PATH)))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.grid.setMouseTracking(True)
        self.grid.scrub_cb = self._scrub
        self.grid.setItemDelegate(_BadgeDelegate(self.grid))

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
        for view in (self.tree, self.grid, self.free):
            view.installEventFilter(self)       # Delete / Shift+Delete (eventFilter)
        self.free.setDragEnabled(True)
        self.free.setAcceptDrops(True)
        self.free.viewport().setAcceptDrops(True)
        self.free.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.free.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.free.on_files = self.import_dropped
        self.free.moved_cb = self.save_freeform
        self.free.panel = self
        self.free.itemDoubleClicked.connect(lambda it: self.openInSource.emit(it.data(ROLE_PATH)))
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
        bl.setContentsMargins(4, 2, 4, 2)
        bl.setSpacing(2)

        def tb(ic, tip, fn):
            b = QToolButton()
            b.setIcon(theme.icon(ic, 18))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bl.addWidget(b)
            return b
        tb("list", "List View", lambda: self.set_view(VIEW_LIST))
        tb("grid", "Icon View (hover over a clip to scrub it)", lambda: self.set_view(VIEW_ICON))
        tb("freeform", "Freeform View (arrange clips anywhere)", lambda: self.set_view(VIEW_FREE))
        self.thumb_size = QSlider(Qt.Orientation.Horizontal)
        self.thumb_size.setRange(THUMB_MIN, THUMB_MAX)
        self.thumb_size.setFixedWidth(90)
        self.thumb_size.setToolTip("Thumbnail size (Icon and Freeform View)")
        try:
            w0 = int(recent.settings().value("project_thumb", 150))
        except (TypeError, ValueError):
            w0 = 150
        self.thumb_size.setValue(max(THUMB_MIN, min(THUMB_MAX, w0)))
        self.thumb_size.valueChanged.connect(self.set_thumb_size)
        bl.addSpacing(6)
        bl.addWidget(self.thumb_size)
        bl.addStretch(1)
        tb("export", "Import Media (Ctrl+I)", self.importRequested.emit)
        tb("folder", "New Bin", self.new_bin)
        b = tb("new", "New Item", lambda: None)
        b.setMenu(self.new_item_menu(b))
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tb("trash", "Clear: remove the selected items (Delete; Shift+Delete = permanently)",
           lambda: self.remove_selected())
        v.addWidget(bottom)

        sc = QShortcut(QKeySequence("Shift+P"), self)
        sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc.activated.connect(lambda: self.set_poster_frame())
        self.set_thumb_size(self.thumb_size.value(), save=False)
        try:          # List View unless the user picked another view last time
            view = int(recent.settings().value("project_view", VIEW_LIST))
        except (TypeError, ValueError):
            view = VIEW_LIST
        self.stack.setCurrentIndex(view if view in (VIEW_ICON, VIEW_LIST, VIEW_FREE) else VIEW_LIST)
        self.tree.setIndentation(14)
        session.mediaAdded.connect(lambda m: (self.assets.request(m), self.rebuild()))
        session.batchDone.connect(self._on_batch_done)
        session.projectReset.connect(self._on_reset)
        session.sequencesChanged.connect(self._on_sequences)
        session.offlineChanged.connect(self.rebuild)
        session.itemsChanged.connect(self.rebuild)
        assets.updated.connect(self._refresh_icon)
        assets.scrubReady.connect(self._on_scrub_ready)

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
        self.stack.setCurrentIndex(view)
        recent.settings().setValue("project_view", view)
        self.update_count()

    def rename_item(self, key: str):
        """Rename a sequence, subclip, bin or clip name (List View edits in place, like F2)."""
        if self.stack.currentIndex() == VIEW_LIST:
            for it in self._all_tree_items():
                if it.data(0, ROLE_PATH) == key:
                    self.tree.setCurrentItem(it)
                    self.tree.editItem(it, 0)
                    return
        pr = self.s.project
        if key.startswith("seq:"):
            m = pr.seq_meta(key[4:])
            if m is not None:
                name, ok = QInputDialog.getText(self, "Rename", "Name:", text=m["name"])
                if ok:
                    self.s.rename_sequence(key[4:], name)

    def _all_tree_items(self):
        out, stack = [], [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            out.append(it)
            stack += [it.child(i) for i in range(it.childCount())]
        return out

    def new_item_menu(self, parent) -> QMenu:
        """Like Premiere's New Item: each one asks for its settings, then lands in the Project panel."""
        nm = QMenu("New Item", parent)
        nm.addAction("Sequence…", lambda: self.window().new_sequence_dialog())
        nm.addSeparator()
        for t in sy.ORDER:
            a = nm.addAction(sy.type_name(t) + "…", lambda t=t: self.window().new_synthetic(t))
            a.setToolTip(sy.TIPS[t])
        nm.setToolTipsVisible(True)
        return nm

    def select_key(self, key: str):
        """Select (and scroll to) a Project item in the current view."""
        if self.stack.currentIndex() == VIEW_LIST:
            self.tree.clearSelection()
            for it in self._all_tree_items():
                if it.data(0, ROLE_PATH) == key:
                    it.setSelected(True)
                    self.tree.setCurrentItem(it)
                    self.tree.scrollToItem(it)
            return
        view = self.free if self.stack.currentIndex() == VIEW_FREE else self.grid
        view.clearSelection()
        for i in range(view.count()):
            if view.item(i).data(ROLE_PATH) == key:
                view.item(i).setSelected(True)
                view.scrollToItem(view.item(i))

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
            src = getattr(self.window(), "source", None)
            sm = getattr(src, "media", None)
            t = src.t if sm is not None and sm.path == m.path else a
        m.poster = round(max(0.0, min(m.duration, t)), 3)
        self.s.commit()
        self.assets.refresh_poster(m)
        self.s.message.emit(f"Poster frame of {m.display}: {fmt_tc(m.poster, self.s.project.fps)}", 3000)
        return True

    def clear_poster_frame(self, key: str) -> bool:
        m, _, _ = self._real_media(key)
        if m is None or m.poster < 0:
            return False
        m.poster = -1.0
        self.s.commit()
        self.assets.refresh_poster(m)
        return True

    def import_dropped(self, paths):
        n = self.s.import_files(paths)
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
            m = SimpleNamespace(kind="sequence", path=key, name=meta["name"], width=d.get("width", pr.width),
                                height=d.get("height", pr.height), fps=float(d.get("fps", pr.fps)), duration=dur)
            tip = f"Sequence {meta['name']}" + (" (open)" if meta["id"] == pr.seq_id else "") + \
                " — double-click to open, drag into the timeline to nest it"
            tip = self._tip(meta["name"], "Sequence", m, dur, audio=f"{fu.SR} Hz - Stereo") + "\n" + tip
            out.append((key, m, meta["name"], "Sequence", fmt_tc(dur, pr.fps), tip, dict(blank), meta.get("bin", "")))
        for m in sorted(pr.media.values(), key=lambda m: m.display.lower()):
            dur = "" if m.kind == "image" else fmt_tc(m.duration, pr.fps)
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
            lines.append(fmt_tc(dur, pr.fps) + (f", {fps_text(m.fps)}" if m.kind != "audio" else ""))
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

    def rebuild(self):
        """Fill the List / Icon / Freeform views again (once at the end of a Session.batch)."""
        if self.s.batching:
            self._rebuild_pending = True
            return
        self._rebuild_pending = False
        self._rebuild_now()

    def _on_batch_done(self):
        if getattr(self, "_rebuild_pending", False):
            self.rebuild()

    def _rebuild_now(self):
        q = self.search.text().strip().lower()
        pr = self.s.project
        self._building = True
        self._scrubbing = None
        sorting = self.tree.isSortingEnabled()
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        self.grid.clear()
        self.free.clear()
        bins = {"": None}
        for name in pr.bins:
            it = QTreeWidgetItem([name, "Bin"] + [""] * (len(COLUMNS) - 2))
            it.setIcon(0, theme.icon("folder", 18, "#e0b050"))
            it.setData(0, ROLE_BIN, name)
            self.tree.addTopLevelItem(it)
            it.setExpanded(True)
            bins[name] = it
        n = 0
        placed = []
        for key, m, name, kind, dur, tip, fields, bin_ in self._entries():
            if q and not any(q in str(x).lower() for x in (name, m.name, *fields.values())):
                continue
            n += 1
            res = f"{m.width}×{m.height}" if m.width else ""
            fps = fps_text(m.fps) if m.kind in ("video", "sequence", "synthetic") else ""
            off = self.is_offline_key(key)
            if off:       # Media Offline: red, with what happened and how to fix it
                kind = kind.split(" (")[0] + " (offline)"
                tip = self.s.offline_text(m.path)
            frame = 1.0 / max(1, pr.fps)
            if key.startswith("sub:"):
                sc = next((x for x in pr.subclips if "sub:" + x["id"] == key), None)
                mstart = fmt_tc(sc["in"], pr.fps) if sc else ""
                mend = fmt_tc(max(sc["in"], sc["out"] - frame), pr.fps) if sc else ""
            elif m.kind == "image":
                mstart = mend = ""
            else:
                mstart = fmt_tc(0, pr.fps)
                mend = fmt_tc(max(0.0, m.duration - frame), pr.fps)
            it = QTreeWidgetItem([name, kind, dur, res, fps, fields["scene"], fields["shot"],
                                  fields["description"], fields["log_note"], mstart, mend])
            it.setData(0, ROLE_PATH, key)
            it.setIcon(0, self._icon(m))
            it.setToolTip(0, tip)
            if off:
                for col in range(len(COLUMNS)):
                    it.setForeground(col, QColor(OFFLINE_TEXT))
                it.setToolTip(1, tip)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            parent = bins.get(bin_)
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            for view in (self.grid, self.free):
                g = QListWidgetItem(self._icon(m), f"{name}\n{'MEDIA OFFLINE' if off else dur}")
                if off:
                    g.setForeground(QColor(OFFLINE_TEXT))
                g.setData(ROLE_PATH, key)
                g.setData(ROLE_BADGE, self._badge(key, m))
                g.setData(ROLE_TIP, tip)
                g.setToolTip(tip)
                view.addItem(g)
                if view is self.free:
                    placed.append((g, key))
        self.tree.setSortingEnabled(sorting)
        self._layout_free(placed)
        self._building = False
        self._shown = n
        path = getattr(self.s, "path", None)
        self.proj_name.setText(os.path.basename(path) if path else "Untitled.hcproj")
        self.proj_name.setToolTip(path or "Not saved yet")
        self.update_count()

    def update_count(self):
        """ "7 items", or "1 of 7 items selected" while something is selected (like Premiere)."""
        n = getattr(self, "_shown", 0)
        view = self.stack.currentWidget()
        if view is self.tree:
            k = sum(1 for it in self.tree.selectedItems() if it.data(0, ROLE_PATH))
        else:
            k = len(view.selectedItems())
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
        text = it.text(col).strip()
        pr = self.s.project
        if key.startswith("seq:"):
            if col != 0 or not self.s.rename_sequence(key[4:], text):
                QTimer.singleShot(0, self.rebuild)     # sequences keep no metadata; undo a bad edit
            return
        if key.startswith("syn:"):
            it_ = pr.synthetic(key)
            if it_ is None:
                return
            if col == 0:
                if not text:
                    QTimer.singleShot(0, self.rebuild)
                    return
                self.s.update_synthetic(it_["id"], name=text, commit=False)     # its clips are renamed too
            else:
                it_[META_COLS[col]] = text
            self.s.commit()
            QTimer.singleShot(0, self._refresh_names)
            return
        sc = pr.subclip(key) if key.startswith("sub:") else None
        if sc is not None:
            if col == 0:
                if not text:
                    QTimer.singleShot(0, self.rebuild)
                    return
                sc["name"] = text
            else:
                sc[META_COLS[col]] = text
        else:
            m = pr.media.get(key)
            if m is None:
                return
            if col == 0:
                m.label = "" if text in ("", m.name) else text
            else:
                setattr(m, META_COLS[col], text)
        self.s.commit()
        QTimer.singleShot(0, self._refresh_names)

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
        g.setToolTip(f"{fmt_tc(t, self.s.project.fps)} — {m.name}")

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

    def _refresh_icon(self, path):
        m = self.s.project.media.get(path)
        if m is None:
            return
        ic = self._icon(m)
        keys = {path} | {"sub:" + x["id"] for x in self.s.project.subclips if x["path"] == path}
        for view in (self.grid, self.free):
            for i in range(view.count()):
                if view.item(i).data(ROLE_PATH) in keys:
                    view.item(i).setIcon(ic)
        it = self.tree.invisibleRootItem()
        stack = [it]
        # setIcon fires itemChanged: without the guard a thumbnail arriving looked like a rename (an empty
        # History step, the project marked edited, and playback stopped)
        was, self._building = self._building, True
        try:
            while stack:
                node = stack.pop()
                for k in range(node.childCount()):
                    ch = node.child(k)
                    if ch.data(0, ROLE_PATH) in keys:
                        ch.setIcon(0, ic)
                    stack.append(ch)
        finally:
            self._building = was

    def _dbl_tree(self, it, col):
        p = it.data(0, ROLE_PATH)
        if p and col in META_COLS and col != 0:
            self.tree.editItem(it, col)          # metadata cells: double-click edits
        elif p:
            self.openInSource.emit(p)

    def selected_paths(self) -> list[str]:
        mode = self.stack.currentIndex()
        if mode == VIEW_LIST:
            return [i.data(0, ROLE_PATH) for i in self.tree.selectedItems() if i.data(0, ROLE_PATH)]
        view = self.free if mode == VIEW_FREE else self.grid
        return [i.data(ROLE_PATH) for i in view.selectedItems()]

    # ------------------------------------------------ bin / menu
    def new_bin(self):
        name, ok = QInputDialog.getText(self, "New Bin", "Bin name:", text=f"Bin {len(self.s.project.bins) + 1}")
        if ok and name.strip() and name.strip() not in self.s.project.bins:
            self.s.project.bins.append(name.strip())
            self.s.dirty = True
            self.rebuild()

    def _menu(self, pos):
        """Right-click menu, in a fixed order: View on top, then what to do with the item (open, edit, put into
        the sequence), organise it, new items, file actions, Remove, and Properties always last."""
        paths = self.selected_paths()
        pr = self.s.project
        m = QMenu(self)
        vm = m.addMenu("View")
        for view, name in ((VIEW_LIST, "List"), (VIEW_ICON, "Icon"), (VIEW_FREE, "Freeform")):
            a = vm.addAction(name, lambda v=view: self.set_view(v))
            a.setCheckable(True)
            a.setChecked(self.stack.currentIndex() == view)
        m.addSeparator()
        offline = [self._real(p) for p in paths if self.is_offline_key(p)]
        if offline:       # Media Offline: the fixes come first among the item's actions
            m.addAction("Link Media…", lambda: self.window().link_media(offline))
            m.addAction("Remove Missing Media…", lambda: self.window().remove_missing(offline))
            m.addSeparator()
        syn = pr.synthetic(paths[0]) if paths and paths[0].startswith("syn:") else None
        if paths:
            # open / edit
            if syn is not None:
                if syn["type"] == "color":
                    m.addAction("Edit Color…", lambda: self.window().edit_synthetic(syn["id"]))
                elif syn["type"] == "leader":
                    m.addAction("Counting Leader Setup…", lambda: self.window().edit_synthetic(syn["id"]))
            else:
                m.addAction("Open Sequence" if paths[0].startswith("seq:") else "Open in Source Monitor",
                            lambda: self.openInSource.emit(paths[0]))
            if paths[0].startswith("seq:"):
                m.addAction("Sequence Settings…", lambda: self.window().sequence_settings(paths[0][4:]))
            # into the sequence
            m.addSeparator()
            m.addAction("Insert at Playhead", lambda: self.window().insert_paths(paths, "insert"))
            m.addAction("Overwrite at Playhead", lambda: self.window().insert_paths(paths, "overwrite"))
            pm0 = pr.media.get(paths[0])
            if pm0 is not None and pm0.kind == "video":
                m.addAction("New Sequence From Clip", lambda: self.s.sequence_from_media(paths[0]))
            # organise
            m.addSeparator()
            if len(paths) == 1 and (paths[0].startswith(("seq:", "sub:", "syn:")) or self.stack.currentIndex() == VIEW_LIST):
                m.addAction("Rename (F2)", lambda: self.rename_item(paths[0]))
            mv = m.addMenu("Move to Bin")
            for b_ in [""] + pr.bins:
                mv.addAction(b_ or "(Root)", lambda b_=b_: self._move_to_bin(paths, b_))
            pm_, _, _ = self._real_media(paths[0])
            if pm_ is not None and pm_.kind == "video" and not paths[0].startswith("sub:"):
                st = self.scrub_time() if self._scrubbing is not None and self._scrubbing[2] == paths[0] else None
                m.addAction("Set Poster Frame (Shift+P)", lambda: self.set_poster_frame(paths[0], st))
                if pm_.poster >= 0:
                    m.addAction("Clear Poster Frame", lambda: self.clear_poster_frame(paths[0]))
            if not paths[0].startswith(("seq:", "syn:")):
                m.addAction("Create Proxies", lambda: self._proxy(paths))
            if len(paths) == 1 and self._real(paths[0]) in pr.media:
                m.addAction("Replace Footage…", lambda: self.window().replace_footage(paths[0]))
        # new
        m.addSeparator()
        m.addMenu(self.new_item_menu(m))
        m.addAction("New Bin", self.new_bin)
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
                m.addAction("Properties…", lambda: self.window().show_properties(paths[0]))
        self._last_menu = m           # tests read the entries
        if getattr(self, "_no_exec_menu", False):
            return
        m.exec(self.sender().viewport().mapToGlobal(pos))

    def _real(self, key: str) -> str:
        sc = self.s.project.subclip(key) if key.startswith("sub:") else None
        return sc["path"] if sc else key

    def _move_to_bin(self, paths, b):
        for p in paths:
            sc = self.s.project.subclip(p) if p.startswith("sub:") else None
            if p.startswith("seq:") and self.s.project.seq_meta(p[4:]):
                self.s.project.seq_meta(p[4:])["bin"] = b
            elif sc is not None:
                sc["bin"] = b
            elif p.startswith("syn:") and self.s.project.synthetic(p) is not None:
                self.s.project.synthetic(p)["bin"] = b
            elif p in self.s.project.media:
                self.s.project.media[p].bin = b
        self.s.dirty = True
        self.rebuild()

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

    def _confirm(self, title: str, text: str) -> bool:
        hook = getattr(self, "_confirm_hook", None)     # tests answer here instead of a modal box
        if hook is not None:
            return bool(hook(title, text))
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def eventFilter(self, obj, e):
        """Delete / Backspace in the Project panel removes the selected items (undoable); Shift+Delete removes
        them for good. The keys stay here instead of clearing clips in the Timeline."""
        t = e.type()
        if t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and \
                e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and \
                not (e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            e.accept()
            if t == QEvent.Type.KeyPress and self.selected_paths():
                self.remove_selected(permanent=bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return True
        return super().eventFilter(obj, e)

    def remove_selected(self, permanent: bool = False):
        """Clear / Remove from Project. Sequences always ask first (everything in them goes; the last one
        too: the Timeline then shows "(no sequences)"). Undo brings items back, except after Shift+Delete."""
        paths = self.selected_paths()
        if not paths:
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
