"""Home / start screen: recent projects, New Project dialog and autosave recovery."""
from __future__ import annotations

import os
import re
import subprocess

from PyQt6.QtCore import QEvent, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
                         QShortcut, QStandardItem, QStandardItemModel)
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
                             QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu, QMessageBox,
                             QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
                             QWidget)

from . import __version__, recent, theme
from .model import media_kind_from_ext

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
MEDIA_FILTER = ("Media (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mp3 *.wav *.m4a *.aac *.flac *.ogg "
                "*.png *.jpg *.jpeg *.bmp *.gif *.webp);;All files (*.*)")
FRAME_PRESETS = [("1080p HD (1920×1080)", 1920, 1080), ("720p HD (1280×720)", 1280, 720),
                 ("4K UHD (3840×2160)", 3840, 2160), ("Vertical – Shorts/TikTok (1080×1920)", 1080, 1920),
                 ("Square (1080×1080)", 1080, 1080)]
FRAME_RATES = (24, 25, 30, 50, 60)
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

ENTRY = Qt.ItemDataRole.UserRole + 1
GRID_CARD = QSize(232, 196)
LIST_ROW = 60


def planet_pixmap(size: int) -> QPixmap:
    pm = QPixmap(os.path.join(ASSETS, "icon.png"))
    if pm.isNull():
        return pm
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def projects_root() -> str:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "AstroCut Projects")


def validate_name(name: str) -> str:
    """Return an error message, or '' when the project name is usable as a Windows folder/file name."""
    if not name.strip():
        return "Enter a project name."
    if FORBIDDEN.search(name):
        return 'A name can\'t contain any of these characters: < > : " / \\ | ? *'
    if name != name.rstrip(" ."):
        return "A name can't end with a space or a period."
    if name.split(".")[0].strip().upper() in RESERVED:
        return "That name is reserved by Windows."
    if len(name) > 120:
        return "The name is too long."
    return ""


def reveal_in_explorer(path: str):
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


# ====================================================================== cards
class CardDelegate(QStyledItemDelegate):
    """Paints a recent project as a grid card or a list row."""

    def __init__(self, view: "RecentView"):
        super().__init__(view)
        self.view = view
        self._thumbs: dict[str, QPixmap] = {}
        self._pin = {k: theme.icon(k, 16, "#e8e8e8").pixmap(16, 16) for k in ("pin", "pin_on")}
        self._pin_dim = theme.icon("pin", 16, "#8b8b8b").pixmap(16, 16)
        self._film = theme.icon("filmstrip", 28, "#5a5a5a").pixmap(28, 28)

    def drop_cache(self):
        self._thumbs.clear()

    def _thumb(self, e: dict) -> QPixmap | None:
        p = e.get("thumb") or ""
        if not p or not os.path.exists(p):
            return None
        key = f"{p}|{os.path.getmtime(p)}"
        if key not in self._thumbs:
            self._thumbs[key] = QPixmap(p)
        pm = self._thumbs[key]
        return None if pm.isNull() else pm

    def sizeHint(self, option, index):
        if self.view.grid_mode:
            return GRID_CARD
        return QSize(max(200, self.view.viewport().width() - 4), LIST_ROW)

    # geometry ------------------------------------------------------------
    def thumb_rect(self, r: QRect) -> QRectF:
        if self.view.grid_mode:
            return QRectF(r.x() + 8, r.y() + 8, r.width() - 16, (r.width() - 16) * 9 / 16)
        return QRectF(r.x() + 10, r.y() + 7, 82, 46)

    def pin_rect(self, r: QRect) -> QRectF:
        if self.view.grid_mode:
            t = self.thumb_rect(r)
            return QRectF(t.right() - 28, t.top() + 6, 22, 22)
        return QRectF(r.right() - 34, r.center().y() - 11, 22, 22)

    # painting ------------------------------------------------------------
    def paint(self, p: QPainter, option, index):
        e = index.data(ENTRY)
        if not e:
            return
        r = option.rect
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        missing = not os.path.exists(e["path"])
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        card = QRectF(r).adjusted(2, 2, -2, -2)
        bg = QColor("#323232" if sel else "#2c2c2c" if hover else "#262626" if self.view.grid_mode else "#232323")
        p.setPen(QPen(QColor(theme.ACCENT), 1.5) if sel else Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(card, 6, 6)
        if missing:
            p.setOpacity(0.45)

        # thumbnail
        tr = self.thumb_rect(r)
        path = QPainterPath()
        path.addRoundedRect(tr, 4, 4)
        p.setClipPath(path)
        p.fillRect(tr, QColor("#141414"))
        pm = self._thumb(e)
        if pm is not None:
            s = pm.size().scaled(tr.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            p.drawPixmap(QRectF(tr.center().x() - s.width() / 2, tr.center().y() - s.height() / 2,
                                s.width(), s.height()), pm, QRectF(pm.rect()))
        else:
            f = self._film if self.view.grid_mode else self._film.scaled(18, 18)
            p.drawPixmap(QPointF(tr.center().x() - f.width() / 2, tr.center().y() - f.height() / 2), f)
        p.setClipping(False)

        name_f = QFont(theme.UI_FONT)
        name_f.setPixelSize(13)
        name_f.setWeight(QFont.Weight.DemiBold)
        meta_f = QFont(theme.UI_FONT)
        meta_f.setPixelSize(11)
        name = e.get("name") or os.path.basename(e["path"])
        res = f"{e['width']}×{e['height']} · {e['fps']} fps" if e.get("width") else ""
        dur = recent.fmt_duration(e["duration"]) if e.get("duration") else ""
        when = recent.ago(e.get("last_opened", 0))

        if self.view.grid_mode:
            if dur:   # duration badge on the thumbnail
                p.setFont(meta_f)
                w = QFontMetrics(meta_f).horizontalAdvance(dur) + 10
                b = QRectF(tr.right() - w - 6, tr.bottom() - 22, w, 16)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 170))
                p.drawRoundedRect(b, 3, 3)
                p.setPen(QColor("#e8e8e8"))
                p.drawText(b, Qt.AlignmentFlag.AlignCenter, dur)
            x, w = card.x() + 10, card.width() - 20
            y = tr.bottom() + 8
            p.setFont(name_f)
            p.setPen(QColor(theme.TEXT_BRIGHT))
            p.drawText(QRectF(x, y, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(name_f).elidedText(name, Qt.TextElideMode.ElideRight, int(w)))
            p.setFont(meta_f)
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(x, y + 19, w, 15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       res or " ")
            p.drawText(QRectF(x, y + 34, w, 15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, when)
        else:
            x = tr.right() + 14
            right = card.right() - 44
            p.setFont(name_f)
            p.setPen(QColor(theme.TEXT_BRIGHT))
            nw = right - x - 300
            shown = QFontMetrics(name_f).elidedText(name, Qt.TextElideMode.ElideRight, int(nw - 80))
            name_end = x + QFontMetrics(name_f).horizontalAdvance(shown)
            p.drawText(QRectF(x, card.y() + 9, nw, 20), Qt.AlignmentFlag.AlignVCenter, shown)
            p.setFont(meta_f)
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(x, card.y() + 29, nw, 18), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(meta_f).elidedText(os.path.normpath(e["path"]),
                                                       Qt.TextElideMode.ElideMiddle, int(nw)))
            cols = [(dur, 60), (res, 130), (when, 110)]
            cx = right - sum(w for _, w in cols)
            for txt, w in cols:
                p.drawText(QRectF(cx, card.y(), w, card.height()), Qt.AlignmentFlag.AlignVCenter, txt)
                cx += w

        p.setOpacity(1.0)
        if missing:
            p.setFont(meta_f)
            txt = "Not found"
            w = QFontMetrics(meta_f).horizontalAdvance(txt) + 14
            b = QRectF(tr.x() + 6, tr.y() + 6, w, 18) if self.view.grid_mode else \
                QRectF(name_end + 10, card.y() + 10, w, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#a33a33"))
            p.drawRoundedRect(b, 3, 3)
            p.setPen(QColor("white"))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, txt)

        # pin: always shown when pinned, otherwise on hover
        pinned = bool(e.get("pinned"))
        if pinned or hover:
            pr = self.pin_rect(r)
            if self.view.grid_mode:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 150))
                p.drawEllipse(pr)
            icon = self._pin["pin_on"] if pinned else (self._pin["pin"] if self.view.grid_mode else self._pin_dim)
            p.drawPixmap(QPointF(pr.center().x() - 8, pr.center().y() - 8), icon)
        p.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self.pin_rect(option.rect).contains(event.position()):
                self.view.pinToggled.emit(index)
                return True
        return super().editorEvent(event, model, option, index)


class RecentView(QListView):
    pinToggled = pyqtSignal(QModelIndex)

    def __init__(self):
        super().__init__()
        self.setObjectName("Recent")
        self.grid_mode = True
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.delegate = CardDelegate(self)
        self.setItemDelegate(self.delegate)
        self.set_grid(True)

    def set_grid(self, on: bool):
        self.grid_mode = on
        if on:
            self.setViewMode(QListView.ViewMode.IconMode)
            self.setFlow(QListView.Flow.LeftToRight)
            self.setWrapping(True)
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setSpacing(8)
            self.setGridSize(QSize(GRID_CARD.width() + 12, GRID_CARD.height() + 12))
        else:
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
            self.setGridSize(QSize())
            self.setSpacing(2)
        self.setMovement(QListView.Movement.Static)
        self.doItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.grid_mode:
            self.doItemsLayout()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.activated.emit(self.currentIndex())
            return
        super().keyPressEvent(e)


# ====================================================================== empty state
class EmptyState(QWidget):
    newClicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch(2)
        self.art = QLabel()
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art.setPixmap(self._art())
        lay.addWidget(self.art)
        self.title = QLabel("No projects yet")
        self.title.setObjectName("HomeTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.title)
        self.sub = QLabel("Create a project to start editing — it will show up here next time.")
        self.sub.setObjectName("Dim")
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.sub)
        row = QHBoxLayout()
        row.addStretch()
        self.btn = QPushButton("New Project")
        self.btn.setObjectName("Primary")
        self.btn.setMinimumWidth(140)
        self.btn.clicked.connect(self.newClicked)
        row.addWidget(self.btn)
        row.addStretch()
        lay.addSpacing(8)
        lay.addLayout(row)
        lay.addStretch(3)

    def _art(self) -> QPixmap:
        pm = QPixmap(220, 130)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for i, (x, y, a) in enumerate(((34, 30, 60), (62, 18, 90), (92, 8, 255))):
            c = QColor("#3a3a3a")
            c.setAlpha(a)
            p.setPen(QPen(QColor(70, 70, 70, a), 1.5))
            p.setBrush(QColor(38, 38, 38, a))
            p.drawRoundedRect(QRectF(x, y, 96, 60), 6, 6)
        p.setPen(QPen(QColor("#4a4a4a"), 1.5))
        p.drawLine(QPointF(104, 54), QPointF(176, 54))
        planet = planet_pixmap(56)
        if not planet.isNull():
            p.drawPixmap(QPointF(112, 12), planet)
        for x, y in ((30, 100), (196, 24), (180, 104), (16, 60)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#5a5a5a"))
            p.drawEllipse(QPointF(x, y), 1.8, 1.8)
        p.end()
        return pm

    def set_search(self, text: str):
        if text:
            self.title.setText("No matching projects")
            self.sub.setText(f"Nothing in your recent projects matches “{text}”.")
            self.btn.hide()
        else:
            self.title.setText("No projects yet")
            self.sub.setText("Create a project to start editing — it will show up here next time.")
            self.btn.show()


# ====================================================================== new project dialog
class DropZone(QFrame):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(86)
        self.paths: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setStyleSheet("background: transparent;")
        lay.addWidget(self.label)
        row = QHBoxLayout()
        row.addStretch()
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear)
        row.addWidget(self.clear_btn)
        lay.addLayout(row)
        self._refresh()

    def add(self, paths):
        for p in paths:
            if os.path.isfile(p) and media_kind_from_ext(p) and p not in self.paths:
                self.paths.append(p)
        self._refresh()

    def clear(self):
        self.paths = []
        self._refresh()

    def _refresh(self):
        if not self.paths:
            self.label.setText("<span style='color:#c4c4c4'>Drop video, audio or images here</span><br>"
                               "<span style='color:#8b8b8b'>or click to browse — optional</span>")
        else:
            names = [os.path.basename(p) for p in self.paths]
            shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
            n = len(names)
            self.label.setText(f"<b>{n} file{'s' if n != 1 else ''}</b><br>"
                               f"<span style='color:#8b8b8b'>{shown}</span>")
        self.clear_btn.setVisible(bool(self.paths))
        self.changed.emit()

    def _hover(self, on):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add Media", "", MEDIA_FILTER)
            self.add(paths)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        self.add([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()


class NewProjectDialog(QDialog):
    def __init__(self, parent=None, media=None):
        super().__init__(parent)
        self.setWindowTitle("New Project")
        self.setMinimumWidth(560)
        self.result_data: dict | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        title = QLabel("New Project")
        title.setObjectName("HomeTitle")
        lay.addWidget(title)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        self.root = projects_root()
        self.name = QLineEdit(self._default_name())
        self.name.selectAll()
        form.addRow("Name", self.name)
        loc_row = QHBoxLayout()
        self.location = QLineEdit(self.root)
        choose = QPushButton("Choose…")
        choose.clicked.connect(self._choose)
        loc_row.addWidget(self.location, 1)
        loc_row.addWidget(choose)
        form.addRow("Location", loc_row)
        self.dest = QLabel()
        self.dest.setObjectName("Dim")
        self.dest.setWordWrap(True)
        form.addRow("", self.dest)
        self.size = QComboBox()
        for n, w, h in FRAME_PRESETS:
            self.size.addItem(n, (w, h))
        form.addRow("Frame Size", self.size)
        self.fps = QComboBox()
        for v in FRAME_RATES:
            self.fps.addItem(f"{v} fps", v)
        self.fps.setCurrentIndex(FRAME_RATES.index(30))
        form.addRow("Frame Rate", self.fps)
        lay.addLayout(form)

        lay.addSpacing(4)
        lab = QLabel("Media")
        lab.setStyleSheet("font-weight: 600;")
        lay.addWidget(lab)
        self.drop = DropZone()
        self.drop.add(media or [])
        lay.addWidget(self.drop)
        self.place = QCheckBox("Place on the timeline in order")
        self.place.setChecked(True)
        self.copy = QCheckBox("Copy media into the project folder")
        lay.addWidget(self.place)
        lay.addWidget(self.copy)

        self.error = QLabel()
        self.error.setObjectName("ErrorText")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.create = QPushButton("Create")
        self.create.setObjectName("Primary")
        self.create.setDefault(True)
        self.create.clicked.connect(self._accept)
        btns.addWidget(cancel)
        btns.addWidget(self.create)
        lay.addLayout(btns)

        self.name.textChanged.connect(self._validate)
        self.location.textChanged.connect(self._validate)
        self.drop.changed.connect(self._validate)
        self._validate()

    def _default_name(self) -> str:
        i = 1
        while os.path.exists(os.path.join(self.root, f"Untitled Project {i}")):
            i += 1
        return f"Untitled Project {i}"

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "Choose Location", self.location.text() or self.root)
        if d:
            self.location.setText(os.path.normpath(d))

    def target(self) -> tuple[str, str]:
        name = self.name.text().strip()
        folder = os.path.join(self.location.text().strip(), name)
        return folder, os.path.join(folder, name + ".hcproj")

    def _validate(self) -> bool:
        err = validate_name(self.name.text())
        if not err and not self.location.text().strip():
            err = "Choose a location."
        folder, path = self.target()
        if not err and os.path.exists(path):
            err = "A project with this name already exists in that location."
        self.dest.setText("" if err else f"Saved as {os.path.normpath(path)}")
        self.error.setText(err)
        self.create.setEnabled(not err)
        self.place.setEnabled(bool(self.drop.paths))
        self.copy.setEnabled(bool(self.drop.paths))
        return not err

    def _accept(self):
        if not self._validate():
            return
        folder, path = self.target()
        w, h = self.size.currentData()
        self.result_data = {"name": self.name.text().strip(), "folder": folder, "path": path, "width": w,
                            "height": h, "fps": self.fps.currentData(), "media": list(self.drop.paths),
                            "place": self.place.isChecked(), "copy": self.copy.isChecked()}
        self.accept()


# ====================================================================== start screen
class StartScreen(QWidget):
    openRequested = pyqtSignal(str, str)        # project path, load-from (autosave) or ""
    createRequested = pyqtSignal(dict)          # NewProjectDialog.result_data
    quickStartRequested = pyqtSignal(list)      # media paths
    shortcutsRequested = pyqtSignal()

    SORTS = [("Last opened", "last_opened"), ("Name", "name"), ("Date created", "created")]

    def __init__(self):
        super().__init__()
        self.settings = recent.settings()
        self.setWindowTitle("AstroCut")
        self.resize(1100, 680)
        self.setMinimumSize(820, 520)
        self.entries: list[dict] = []
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_side())
        root.addWidget(self._build_main(), 1)

        QShortcut(QKeySequence("Ctrl+N"), self, self.new_project)
        QShortcut(QKeySequence("Ctrl+O"), self, self.browse_open)
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: (self.search.setFocus(), self.search.selectAll()))
        self.refresh()

    # layout --------------------------------------------------------------
    def _build_side(self) -> QWidget:
        side = QFrame()
        side.setObjectName("HomeSide")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(18, 22, 18, 16)
        lay.setSpacing(6)
        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(planet_pixmap(40))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        t = QLabel("Astro<span style='color:#4da1ff'>Cut</span>")
        t.setObjectName("HomeBrand")
        v = QLabel(f"Version {__version__}")
        v.setObjectName("Dim")
        names.addWidget(t)
        names.addWidget(v)
        brand.addLayout(names, 1)
        lay.addLayout(brand)
        lay.addSpacing(22)

        def action(text, icon, tip, slot, primary=False):
            b = QPushButton(" " + text)
            b.setObjectName("Primary" if primary else "HomeAction")
            b.setIcon(theme.icon(icon, 16, "#ffffff" if primary else "#c8c8c8"))
            b.setToolTip(tip)
            b.setMinimumHeight(34)
            b.clicked.connect(slot)
            lay.addWidget(b)
            return b

        self.btn_new = action("New Project", "new", "New Project (Ctrl+N)", self.new_project, primary=True)
        self.btn_new.setStyleSheet("text-align: left; padding: 7px 12px;")
        self.btn_open = action("Open Project…", "folder", "Open Project (Ctrl+O)", self.browse_open)
        self.btn_quick = action("Quick Start with Media…", "import",
                                "Pick media files and start editing right away in an unsaved project",
                                self.quick_start)
        lay.addStretch(1)
        self.show_check = QCheckBox("Show this screen at startup")
        self.show_check.setChecked(str(self.settings.value("show_home", "true")).lower() != "false")
        self.show_check.toggled.connect(lambda v: self.settings.setValue("show_home", "true" if v else "false"))
        lay.addWidget(self.show_check)
        kb = QPushButton("Keyboard Shortcuts")
        kb.setObjectName("HomeLink")
        kb.setCursor(Qt.CursorShape.PointingHandCursor)
        kb.clicked.connect(self.shortcutsRequested)
        lay.addWidget(kb)
        return side

    def _build_main(self) -> QWidget:
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(24, 20, 24, 12)
        lay.setSpacing(12)
        top = QHBoxLayout()
        title = QLabel("Recent Projects")
        title.setObjectName("HomeTitle")
        top.addWidget(title)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search projects")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(theme.icon("search", 14, "#8b8b8b"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(self._populate)
        top.addWidget(self.search)
        self.sort = QComboBox()
        for label, key in self.SORTS:
            self.sort.addItem(label, key)
        self.sort.setCurrentIndex(max(0, self.sort.findData(self.settings.value("home_sort", "last_opened"))))
        self.sort.currentIndexChanged.connect(self._sort_changed)
        top.addWidget(self.sort)
        self.view_group = QButtonGroup(self)
        self.btn_grid = QToolButton()
        self.btn_list = QToolButton()
        for b, name, tip in ((self.btn_grid, "grid", "Grid view"), (self.btn_list, "list", "List view")):
            b.setIcon(theme.icon(name, 16, "#8b8b8b", on_color=theme.ACCENT_2))
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            self.view_group.addButton(b)
            top.addWidget(b)
        lay.addLayout(top)

        self.recovery = QFrame()
        self.recovery.setObjectName("RecoveryBar")
        rl = QHBoxLayout(self.recovery)
        rl.setContentsMargins(12, 6, 8, 6)
        self.recovery_text = QLabel()
        self.recovery_text.setWordWrap(True)
        rl.addWidget(self.recovery_text, 1)
        self.btn_recover = QPushButton("Open Autosave")
        self.btn_recover.setObjectName("Primary")
        self.btn_recover.clicked.connect(self._open_autosave)
        self.btn_ignore = QPushButton("Ignore")
        self.btn_ignore.clicked.connect(self._ignore_autosave)
        rl.addWidget(self.btn_recover)
        rl.addWidget(self.btn_ignore)
        self.recovery.hide()
        lay.addWidget(self.recovery)

        self.stack = QStackedWidget()
        self.view = RecentView()
        self.model = QStandardItemModel(self)
        self.view.setModel(self.model)
        self.view.activated.connect(self._activated)
        self.view.clicked.connect(self._clicked)
        self.view.pinToggled.connect(lambda i: self._toggle_pin(i.data(ENTRY)))
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.empty = EmptyState()
        self.empty.newClicked.connect(self.new_project)
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)

        grid = str(self.settings.value("home_view", "grid")) != "list"
        (self.btn_grid if grid else self.btn_list).setChecked(True)
        self.view.set_grid(grid)
        self.btn_grid.toggled.connect(self._view_changed)
        return main

    # data ------------------------------------------------------------------
    def refresh(self):
        """Reload the recent list from settings (called every time the screen is shown)."""
        self.entries = recent.load()
        dirty = False
        for e in self.entries:
            if "duration" not in e and os.path.exists(e["path"]):
                try:
                    e.update(recent.project_meta(e["path"]))
                    dirty = True
                except Exception:
                    pass
        if dirty:
            recent.store(self.entries)
        self.view.delegate.drop_cache()
        self._populate()
        self._update_recovery()

    def _populate(self):
        q = self.search.text().strip().lower()
        key = self.sort.currentData()
        rows = recent.order(self.entries, key)
        if q:
            rows = [e for e in rows if q in e.get("name", "").lower() or q in e["path"].lower()]
        self.model.clear()
        for e in rows:
            it = QStandardItem(e.get("name", ""))
            it.setData(e, ENTRY)
            it.setToolTip(os.path.normpath(e["path"]))
            self.model.appendRow(it)
        self.empty.set_search(q if self.entries else "")
        self.stack.setCurrentWidget(self.view if rows else self.empty)
        if rows:
            self.view.setCurrentIndex(self.model.index(0, 0))

    def _sort_changed(self):
        self.settings.setValue("home_sort", self.sort.currentData())
        self._populate()

    def _view_changed(self):
        grid = self.btn_grid.isChecked()
        self.settings.setValue("home_view", "grid" if grid else "list")
        self.view.set_grid(grid)

    # recovery ----------------------------------------------------------------
    def _update_recovery(self):
        pend = recent.pending_recovery(self.entries)
        self._recover_entry = pend[0] if pend else None
        if not pend:
            self.recovery.hide()
            return
        e = pend[0]
        more = f" (and {len(pend) - 1} more)" if len(pend) > 1 else ""
        self.recovery_text.setText(f"<b>{e.get('name')}</b> has an autosave newer than the last saved version"
                                   f"{more}. AstroCut may have closed before you saved.")
        self.recovery.show()

    def _open_autosave(self):
        e = self._recover_entry
        if e:
            self.openRequested.emit(e["path"], recent.autosave_path(e["path"]))

    def _ignore_autosave(self):
        e = self._recover_entry
        if e:
            try:
                recent.update(e["path"], ignore_autosave=os.path.getmtime(recent.autosave_path(e["path"])))
            except OSError:
                pass
            self.refresh()

    # actions -----------------------------------------------------------------
    def new_project(self, media=None):
        d = NewProjectDialog(self, media=media if isinstance(media, list) else None)
        if d.exec() and d.result_data:
            self.createRequested.emit(d.result_data)

    def browse_open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", self.settings.value("last_dir", ""),
                                              "AstroCut Project (*.hcproj)")
        if path:
            self.openRequested.emit(path, "")

    def quick_start(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Quick Start — Choose Media",
                                                self.settings.value("media_dir", ""), MEDIA_FILTER)
        if paths:
            self.settings.setValue("media_dir", os.path.dirname(paths[0]))
            self.quickStartRequested.emit(paths)

    def _activated(self, index):
        e = index.data(ENTRY)
        if not e:
            return
        if os.path.exists(e["path"]):
            self.openRequested.emit(e["path"], "")
        else:
            self._missing(e)

    def _clicked(self, index):
        e = index.data(ENTRY)
        if e and not os.path.exists(e["path"]):
            self._missing(e)

    def _missing(self, e):
        box = QMessageBox(self)
        box.setWindowTitle("Project Not Found")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"“{e.get('name')}” is no longer at:\n{e['path']}")
        box.setInformativeText("It may have been moved, renamed or deleted.")
        locate = box.addButton("Locate…", QMessageBox.ButtonRole.AcceptRole)
        drop = box.addButton("Remove from List", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is locate:
            start = os.path.dirname(e["path"])
            path, _ = QFileDialog.getOpenFileName(self, f"Locate {e.get('name')}",
                                                  start if os.path.isdir(start) else "",
                                                  "AstroCut Project (*.hcproj)")
            if path:
                recent.relocate(e["path"], path)
                self.refresh()
        elif box.clickedButton() is drop:
            recent.remove(e["path"])
            self.refresh()

    def _toggle_pin(self, e):
        if e:
            recent.set_pinned(e["path"], not e.get("pinned"))
            self.refresh()

    def _context_menu(self, pos):
        index = self.view.indexAt(pos)
        e = index.data(ENTRY) if index.isValid() else None
        if not e:
            return
        exists = os.path.exists(e["path"])
        m = QMenu(self)
        a = m.addAction("Open", lambda: self._activated(index))
        a.setEnabled(exists)
        a = m.addAction("Reveal in Explorer", lambda: reveal_in_explorer(e["path"]))
        a.setEnabled(exists)
        if not exists:
            m.addAction("Locate…", lambda: self._missing(e))
        m.addSeparator()
        m.addAction("Unpin" if e.get("pinned") else "Pin to Top", lambda: self._toggle_pin(e))
        m.addAction("Remove from List", lambda: (recent.remove(e["path"]), self.refresh()))
        m.exec(self.view.viewport().mapToGlobal(pos))

    def showEvent(self, ev):
        super().showEvent(ev)
        self.view.setFocus()
