"""Project panel: kho media có Bin (thư mục), xem dạng danh sách hoặc lưới, tìm kiếm, proxy."""
from __future__ import annotations

import os
import subprocess
import tempfile
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QMimeData, QObject, QPoint, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox, QSlider, QStackedWidget, QStyledItemDelegate, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import ffmpeg_utils as fu
from .. import recent, theme
from ..model import MediaInfo, media_kind_from_ext
from ..session import Session
from ..timeline import MEDIA_MIME, WAVE_RATE, fmt_tc, wave_key

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_BIN = Qt.ItemDataRole.UserRole + 1
ROLE_TIP = Qt.ItemDataRole.UserRole + 2

# List View columns; the editable ones map to MediaInfo / subclip fields (Name -> label / name)
COLUMNS = ["Name", "Type", "Duration", "Frame Size", "FPS", "Scene", "Shot", "Description", "Log Note"]
META_COLS = {0: "label", 5: "scene", 6: "shot", 7: "description", 8: "log_note"}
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

    def __init__(self):
        super().__init__()
        self.thumbs: dict[str, QPixmap] = {}
        self.waves: dict = {}
        self.show_thumbs = True
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.tmp = tempfile.mkdtemp(prefix="astrocut_assets_")
        self._started: set[str] = set()
        self._thumb.connect(self._on_thumb)
        self.scrub: dict[str, QPixmap] = {}       # path -> SCRUB_FRAMES frames side by side
        self._scrub_started: set[str] = set()
        self._sprite.connect(self._on_sprite)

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


class _Tree(_FileDrop, QTreeWidget):
    project = None      # callable returning the Project (set by ProjectPanel)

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
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(6, 4, 6, 4)
        self.count = QLabel("")
        self.count.setObjectName("Dim")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.addAction(theme.icon("search", 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(self.rebuild)
        tl.addWidget(self.search, 1)
        tl.addStretch(1)
        tl.addWidget(self.count)
        v.addWidget(top)

        self._building = False
        self._scrubbing = None
        self._in_item_change = False
        self.tree = _Tree()
        self.tree.project = lambda: self.s.project
        self.tree.setHeaderLabels(COLUMNS)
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

        self.free = _Free()
        self.free.project = lambda: self.s.project
        self.free.setViewMode(QListWidget.ViewMode.IconMode)
        self.free.setIconSize(QSize(176, 99))
        self.free.setMovement(QListView.Movement.Free)
        self.free.setResizeMode(QListView.ResizeMode.Fixed)
        self.free.setWordWrap(True)
        self.free.setSpacing(6)
        self.free.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.free.setDragEnabled(True)
        self.free.setAcceptDrops(True)
        self.free.viewport().setAcceptDrops(True)
        self.free.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.free.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.free.on_files = self.import_dropped
        self.free.moved_cb = self.save_freeform
        self.free.itemDoubleClicked.connect(lambda it: self.openInSource.emit(it.data(ROLE_PATH)))
        self.free.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.free.customContextMenuRequested.connect(self._menu)
        self.free.setMouseTracking(True)
        self.free.scrub_cb = self._scrub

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
        tb("list", "List View", lambda: self.stack.setCurrentIndex(1))
        tb("grid", "Icon View (hover over a clip to scrub it)", lambda: self.stack.setCurrentIndex(VIEW_ICON))
        tb("freeform", "Freeform View (arrange clips anywhere)", lambda: self.stack.setCurrentIndex(VIEW_FREE))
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
        nm = QMenu(b)
        for key, name in (("color", "Color Matte"), ("adjust", "Adjustment Layer"),
                          ("text", "Text"), ("rect", "Rectangle"), ("ellipse", "Ellipse")):
            nm.addAction(name, lambda k=key: self.newItem.emit(k))
        b.setMenu(nm)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tb("trash", "Clear selected unused media", self.remove_selected)
        v.addWidget(bottom)

        sc = QShortcut(QKeySequence("Shift+P"), self)
        sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc.activated.connect(lambda: self.set_poster_frame())
        self.set_thumb_size(self.thumb_size.value(), save=False)
        session.mediaAdded.connect(lambda m: (self.assets.request(m), self.rebuild()))
        session.projectReset.connect(self._on_reset)
        session.sequencesChanged.connect(self._on_sequences)
        assets.updated.connect(self._refresh_icon)
        assets.scrubReady.connect(self._on_scrub_ready)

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
    def _icon(self, m: MediaInfo) -> QIcon:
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
        for meta in pr.seqs or [pr.seq_meta(pr.seq_id)]:
            d = pr.seq_data(meta["id"]) or {}
            key = "seq:" + meta["id"]
            dur = pr.seq_duration(meta["id"])
            m = SimpleNamespace(kind="sequence", path=key, name=meta["name"], width=d.get("width", pr.width),
                                height=d.get("height", pr.height), fps=float(d.get("fps", pr.fps)), duration=dur)
            tip = f"Sequence {meta['name']}" + (" (open)" if meta["id"] == pr.seq_id else "") + \
                " — double-click to open, drag into the timeline to nest it"
            out.append((key, m, meta["name"], "Sequence", fmt_tc(dur, pr.fps), tip, dict(blank), meta.get("bin", "")))
        for m in sorted(pr.media.values(), key=lambda m: m.display.lower()):
            dur = "" if m.kind == "image" else fmt_tc(m.duration, pr.fps)
            kind = {"video": "Video", "audio": "Audio", "image": "Image"}[m.kind] + (" (proxy)" if m.proxy else "")
            fields = {k: getattr(m, k) for k in ("scene", "shot", "description", "log_note")}
            out.append((m.path, m, m.display, kind, dur, m.path, fields, m.bin))
        for sc in sorted(pr.subclips, key=lambda x: x["name"].lower()):
            m = pr.media.get(sc["path"])
            if m is None:
                continue
            tip = f"Subclip of {m.name}: {fmt_tc(sc['in'], pr.fps)} – {fmt_tc(sc['out'], pr.fps)}"
            fields = {k: sc.get(k, "") for k in ("scene", "shot", "description", "log_note")}
            out.append(("sub:" + sc["id"], m, sc["name"], "Subclip", fmt_tc(sc["out"] - sc["in"], pr.fps), tip,
                        fields, sc.get("bin", "")))
        return out

    def rebuild(self):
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
            fps = f"{m.fps:.2f}" if m.kind in ("video", "sequence") else ""
            it = QTreeWidgetItem([name, kind, dur, res, fps, fields["scene"], fields["shot"],
                                  fields["description"], fields["log_note"]])
            it.setData(0, ROLE_PATH, key)
            it.setIcon(0, self._icon(m))
            it.setToolTip(0, tip)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            parent = bins.get(bin_)
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            for view in (self.grid, self.free):
                g = QListWidgetItem(self._icon(m), f"{name}\n{dur}")
                g.setData(ROLE_PATH, key)
                g.setData(ROLE_TIP, tip)
                g.setToolTip(tip)
                view.addItem(g)
                if view is self.free:
                    placed.append((g, key))
        self.tree.setSortingEnabled(sorting)
        self._layout_free(placed)
        self._building = False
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
        pr = self.s.project
        if pos != {k: v for k, v in pr.freeform.items() if k in pos}:
            pr.freeform.update(pos)
            self.s.commit()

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
        if m is None or m.kind != "video":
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
        while stack:
            node = stack.pop()
            for k in range(node.childCount()):
                ch = node.child(k)
                if ch.data(0, ROLE_PATH) in keys:
                    ch.setIcon(0, ic)
                stack.append(ch)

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
        paths = self.selected_paths()
        m = QMenu(self)
        if paths:
            m.addAction("Open Sequence" if paths[0].startswith("seq:") else "Open in Source Monitor",
                        lambda: self.openInSource.emit(paths[0]))
            m.addAction("Overwrite at Playhead", lambda: self.window().insert_paths(paths, "overwrite"))
            if paths[0].startswith("seq:"):
                m.addAction("Sequence Settings…", lambda: self.window().sequence_settings(paths[0][4:]))
            mv = m.addMenu("Move to Bin")
            for b in [""] + self.s.project.bins:
                mv.addAction(b or "(Root)", lambda b=b: self._move_to_bin(paths, b))
            m.addAction("Create Proxies", lambda: self._proxy(paths))
            pm_, _, _ = self._real_media(paths[0])
            if pm_ is not None and pm_.kind == "video" and not paths[0].startswith("sub:"):
                st = self.scrub_time() if self._scrubbing is not None and self._scrubbing[2] == paths[0] else None
                m.addAction("Set Poster Frame (Shift+P)", lambda: self.set_poster_frame(paths[0], st))
                if pm_.poster >= 0:
                    m.addAction("Clear Poster Frame", lambda: self.clear_poster_frame(paths[0]))
            real = self._real(paths[0])
            m.addAction("Reveal in Explorer", lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(os.path.dirname(real))))
            m.addSeparator()
            m.addAction("Remove from Project", self.remove_selected)
        else:
            m.addAction("Import Media…", self.importRequested.emit)
            m.addAction("New Bin", self.new_bin)
        if self.stack.currentIndex() == VIEW_FREE:
            m.addSeparator()
            m.addAction("Reset Freeform Layout", self.reset_freeform)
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

    def remove_selected(self):
        paths = self.selected_paths()
        for p in [p for p in paths if p.startswith("seq:")]:
            self.s.delete_sequence(p[4:])
        paths = [p for p in paths if not p.startswith("seq:")]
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
        for p in paths:
            if p not in used:
                self.s.project.media.pop(p, None)
        self.s.dirty = True
        self.rebuild()
