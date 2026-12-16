"""Project panel: kho media có Bin (thư mục), xem dạng danh sách hoặc lưới, tìm kiếm, proxy."""
from __future__ import annotations

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QMimeData, QObject, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox, QStackedWidget, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import ffmpeg_utils as fu
from .. import theme
from ..model import MediaInfo, media_kind_from_ext
from ..session import Session
from ..timeline import MEDIA_MIME, WAVE_RATE, fmt_tc, wave_key

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_BIN = Qt.ItemDataRole.UserRole + 1


class Assets(QObject):
    """Ảnh thu nhỏ, dạng sóng âm, proxy — tạo ở luồng nền."""
    updated = pyqtSignal(str)
    _thumb = pyqtSignal(str, str)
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
            self.pool.submit(self._thumb_job, m.path, min(1.0, m.duration / 3))
        for k in range(m.n_audio):
            self.pool.submit(self._wave_job, m.path, k)

    def _thumb_job(self, path, at):
        out = os.path.join(self.tmp, f"{abs(hash(path))}.jpg")
        if fu.thumbnail(path, out, at):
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

    def mimeData(self, items):
        md = QMimeData()
        pr = self.project() if self.project else None
        md.setData(MEDIA_MIME, "\n".join(_drag_line(pr, i.data(ROLE_PATH)) for i in items).encode("utf-8"))
        return md

    def mimeTypes(self):
        return [MEDIA_MIME]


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

        self.tree = _Tree()
        self.tree.project = lambda: self.s.project
        self.tree.setHeaderLabels(["Name", "Type", "Duration", "Frame Size", "FPS"])
        self.tree.setColumnWidth(0, 200)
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

        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.tree)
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
        tb("grid", "Icon View", lambda: self.stack.setCurrentIndex(0))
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

        session.mediaAdded.connect(lambda m: (self.assets.request(m), self.rebuild()))
        session.projectReset.connect(self._on_reset)
        assets.updated.connect(self._refresh_icon)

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
        return theme.icon({"video": "camera", "audio": "audio", "image": "grid"}.get(m.kind, "new"), 32)

    def rebuild(self):
        q = self.search.text().strip().lower()
        pr = self.s.project
        self.tree.clear()
        self.grid.clear()
        bins = {"": None}
        for name in pr.bins:
            it = QTreeWidgetItem([name, "Bin", "", "", ""])
            it.setIcon(0, theme.icon("folder", 18, "#e0b050"))
            it.setData(0, ROLE_BIN, name)
            self.tree.addTopLevelItem(it)
            it.setExpanded(True)
            bins[name] = it
        n = 0
        for m in sorted(pr.media.values(), key=lambda m: m.name.lower()):
            if q and q not in m.name.lower():
                continue
            n += 1
            dur = "" if m.kind == "image" else fmt_tc(m.duration, pr.fps)
            res = f"{m.width}×{m.height}" if m.width else ""
            kind = {"video": "Video", "audio": "Audio", "image": "Image"}[m.kind] + (" (proxy)" if m.proxy else "")
            it = QTreeWidgetItem([m.name, kind, dur, res, f"{m.fps:.2f}" if m.kind == "video" else ""])
            it.setData(0, ROLE_PATH, m.path)
            it.setIcon(0, self._icon(m))
            it.setToolTip(0, m.path)
            parent = bins.get(m.bin)
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            g = QListWidgetItem(self._icon(m), f"{m.name}\n{dur}")
            g.setData(ROLE_PATH, m.path)
            g.setToolTip(m.path)
            self.grid.addItem(g)
        for sc in sorted(pr.subclips, key=lambda x: x["name"].lower()):
            m = pr.media.get(sc["path"])
            if m is None or (q and q not in sc["name"].lower()):
                continue
            n += 1
            key = "sub:" + sc["id"]
            dur = fmt_tc(sc["out"] - sc["in"], pr.fps)
            tip = f"Subclip of {m.name}: {fmt_tc(sc['in'], pr.fps)} – {fmt_tc(sc['out'], pr.fps)}"
            res = f"{m.width}×{m.height}" if m.width else ""
            it = QTreeWidgetItem([sc["name"], "Subclip", dur, res, f"{m.fps:.2f}" if m.kind == "video" else ""])
            it.setData(0, ROLE_PATH, key)
            it.setIcon(0, self._icon(m))
            it.setToolTip(0, tip)
            parent = bins.get(sc.get("bin", ""))
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            g = QListWidgetItem(self._icon(m), f"{sc['name']}\n{dur}")
            g.setData(ROLE_PATH, key)
            g.setToolTip(tip)
            self.grid.addItem(g)
        self.count.setText(f"{n} item" if n == 1 else f"{n} items")

    def _refresh_icon(self, path):
        m = self.s.project.media.get(path)
        if m is None:
            return
        ic = self._icon(m)
        keys = {path} | {"sub:" + x["id"] for x in self.s.project.subclips if x["path"] == path}
        for i in range(self.grid.count()):
            if self.grid.item(i).data(ROLE_PATH) in keys:
                self.grid.item(i).setIcon(ic)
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
        if p:
            self.openInSource.emit(p)

    def selected_paths(self) -> list[str]:
        if self.stack.currentIndex() == 1:
            return [i.data(0, ROLE_PATH) for i in self.tree.selectedItems() if i.data(0, ROLE_PATH)]
        return [i.data(ROLE_PATH) for i in self.grid.selectedItems()]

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
            m.addAction("Open in Source Monitor", lambda: self.openInSource.emit(paths[0]))
            m.addAction("Overwrite at Playhead", lambda: self.window().insert_paths(paths, "overwrite"))
            mv = m.addMenu("Move to Bin")
            for b in [""] + self.s.project.bins:
                mv.addAction(b or "(Root)", lambda b=b: self._move_to_bin(paths, b))
            m.addAction("Create Proxies", lambda: self._proxy(paths))
            real = self._real(paths[0])
            m.addAction("Reveal in Explorer", lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(os.path.dirname(real))))
            m.addSeparator()
            m.addAction("Remove from Project", self.remove_selected)
        else:
            m.addAction("Import Media…", self.importRequested.emit)
            m.addAction("New Bin", self.new_bin)
        m.exec(self.sender().viewport().mapToGlobal(pos))

    def _real(self, key: str) -> str:
        sc = self.s.project.subclip(key) if key.startswith("sub:") else None
        return sc["path"] if sc else key

    def _move_to_bin(self, paths, b):
        for p in paths:
            sc = self.s.project.subclip(p) if p.startswith("sub:") else None
            if sc is not None:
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
        subs = {p[4:] for p in paths if p.startswith("sub:")}
        if subs:    # a subclip is only a saved range: removing it never touches the timeline
            self.s.project.subclips = [x for x in self.s.project.subclips if x["id"] not in subs]
            self.s.commit()
            paths = [p for p in paths if not p.startswith("sub:")]
        used = {c.path for c in self.s.project.clips} | {x["path"] for x in self.s.project.subclips}
        busy = [p for p in paths if p in used]
        if busy:
            QMessageBox.information(self, "Project", "Cannot remove media that is used in the timeline:\n" +
                                    "\n".join(os.path.basename(b) for b in busy[:10]))
        for p in paths:
            if p not in used:
                self.s.project.media.pop(p, None)
        self.s.dirty = True
        self.rebuild()
