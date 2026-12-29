"""Timeline kiểu Premiere: track header, công cụ (V, B, N, C, Y, U, R, H), clip liên kết, marker, In/Out."""
from __future__ import annotations

import os
import copy
from html import escape
import math
import time
from bisect import bisect_left, bisect_right

import numpy as np
from PyQt6.QtCore import QEvent, QPointF, QRect, QTimer, QRectF, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QBrush, QColor, QCursor, QDesktopServices, QFont, QKeySequence, QPainter, QPainterPath, QPixmap, QPen, QPolygonF, QShortcut
from PyQt6.QtWidgets import (QToolTip, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QScrollArea,
                             QSizePolicy, QSlider, QTabBar, QToolButton, QVBoxLayout, QWidget)

from . import theme
from .model import MIN_CLIP, TIMED_KINDS, TRANSITIONS, Clip, Track, clone
from .session import Session
from .preview import clip_cost, render_segments
from .transition_editor import TransitionEditor

HEADER_W = 244
RULER_H = 52        # time ruler band (sticky): numbers + ticks on top, markers / In-Out / render bar under them;
RULER_ROW = 26      # its left end holds the timecode and the timeline buttons (like Premiere)
MIX_H = 30          # the "Mix" (master) row under the audio tracks
MIX_ID = "__mix__"  # _auto_sel / drag "tr" of the Mix row's volume keyframes
TRACK_H = {"video": 26, "audio": 26, "caption": 30}
EDGE_PX = 7
SNAP_PX = 10
MEDIA_MIME = "application/x-astrocut-media"
EFFECT_MIME = "application/x-astrocut-effect"
WAVE_RATE = 200
TRACK_H_MIN, TRACK_H_MAX = 26, 240
PAD_MIN = 44        # empty space above the video tracks / under the audio tracks (drop there = a new track)
FADE_HANDLE = 7     # the small square at each top corner of a clip: drag it to fade in / out
WAVE_FLOOR_DB = 54.0


def track_h(tr) -> int:
    return int(tr.height) if getattr(tr, "height", 0) else TRACK_H[tr.kind]


def wave_key(path: str, stream: int = 0) -> str:
    return path if not stream else f"{path}#a{stream}"


def wave_display(peaks):
    """Logarithmic (dB) scale like an editor's waveform: quiet parts stay visible, loud parts don't clip."""
    x = np.maximum(np.asarray(peaks, dtype=np.float64), 1e-6)
    return np.clip((20 * np.log10(x) + WAVE_FLOOR_DB) / WAVE_FLOOR_DB, 0.0, 1.0)


def peak_columns(wave, edges):
    """Max of wave over each [edges[i], edges[i+1]) range (edges: non-decreasing sample indexes)."""
    n = len(wave)
    edges = np.clip(np.asarray(edges, dtype=np.int64), 0, n)
    lo = np.minimum(edges[:-1], n - 1)
    if not len(lo) or n == 0:
        return np.zeros(len(lo))
    hi = int(min(n, max(edges[-1], lo[-1] + 1)))
    return np.maximum.reduceat(np.asarray(wave)[:hi], lo)

TOOLS = [
    ("select", "Selection Tool (V)", "V"),
    ("track_fwd", "Track Select Forward Tool (A)\nClick: select every clip from here to the end"
                  " (all tracks)\nShift+click: only that track", "A"),
    ("ripple", "Ripple Edit Tool (B)", "B"),
    ("rolling", "Rolling Edit Tool (N)", "N"), ("rate", "Rate Stretch Tool (R)", "R"),
    ("razor", "Razor Tool (C)", "C"), ("slip", "Slip Tool (Y)", "Y"),
    ("slide", "Slide Tool (U)", "U"),
    ("pen", "Pen Tool (P)\nProgram Monitor: click points on the selected clip to draw a mask;"
            " click the first point (or press Enter) to close\nDrag a point of an existing mask to move it", "P"),
    ("rect", "Rectangle Tool\nDrag in the Program Monitor to draw a rectangle (Shift: square)", ""),
    ("ellipse", "Ellipse Tool\nDrag in the Program Monitor to draw an ellipse (Shift: circle)", ""),
    ("hand", "Hand Tool (H)", "H"),
    ("zoom", "Zoom Tool (Z)\nClick: zoom in • Alt+click: zoom out • drag: zoom to that range", "Z"),
    ("type", "Type Tool (T)", "T"),
]
# Tools column groups (like Premiere): one button per group shows the group's last used tool; a small
# triangle marks groups with more tools, shown in a row when the mouse rests on the button
TOOL_GROUPS = [["select"], ["track_fwd"], ["ripple", "rolling", "rate"], ["razor"], ["slip", "slide"],
               ["pen"], ["rect", "ellipse"], ["hand", "zoom"], ["type"]]
TOOLS_W = (38, 240)     # Tools column width range (dragged by its right edge)


TOOL_CHECKED = "QToolButton:checked { background:#086bdc; border:none; border-radius:5px; }"


class _ToolPopup(QFrame):
    """A row with every tool of a group, next to its button; closes when the mouse leaves both."""
    def __init__(self, panel, grp, anchor):
        super().__init__(anchor, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("ToolPopup")
        self.setStyleSheet(f"#ToolPopup {{ background:{theme.PANEL}; border:1px solid #555; }}"
                           + TOOL_CHECKED)
        self.anchor = anchor
        h = QHBoxLayout(self)
        h.setContentsMargins(3, 3, 3, 3)
        h.setSpacing(2)
        for key in grp:
            h.addWidget(panel.tool_buttons[key])
            panel.tool_buttons[key].show()
        self.adjustSize()
        self._t = QTimer(self)
        self._t.timeout.connect(self._check)

    def open(self):
        a = self.anchor
        self.move(a.mapToGlobal(a.rect().topRight()) + QPointF(2, -3).toPoint())
        self.show()
        self._t.start(150)

    def hideEvent(self, e):
        self._t.stop()
        super().hideEvent(e)

    def _check(self):
        pos = QCursor.pos()
        inside = self.frameGeometry().adjusted(-6, -6, 6, 6).contains(pos)
        a = self.anchor
        if not inside and not a.rect().contains(a.mapFromGlobal(pos)):
            self.close()


class ToolGroupButton(QToolButton):
    def __init__(self, panel, grp):
        super().__init__()
        self.panel, self.grp, self.current = panel, grp, grp[0]
        self.setCheckable(True)
        self.setFixedSize(30, 30)
        self.setIconSize(QSize(20, 20))
        self.clicked.connect(lambda: panel.s.set_tool(self.current))
        self._hover = QTimer(self)
        self._hover.setSingleShot(True)
        self._hover.timeout.connect(self.show_group)
        self.popup = None
        self.set_current(grp[0])

    def set_current(self, key):
        self.current = key
        tip = next(t for k, t, _ in TOOLS if k == key)
        self.setIcon(theme.icon(key, 20, "#bdbdbd", "#ffffff"))
        self.setToolTip(tip + ("\n(rest the mouse here for the other tools of this group)" if len(self.grp) > 1 else ""))

    def show_group(self):
        if len(self.grp) < 2 or not self.isVisible():
            return
        if self.popup is None:
            self.popup = _ToolPopup(self.panel, self.grp, self)
        if not self.popup.isVisible():
            self.popup.open()

    def enterEvent(self, e):
        if len(self.grp) > 1:
            self._hover.start(350)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover.stop()
        super().leaveEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if len(self.grp) > 1:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#bdbdbd"))
            w, h = self.width(), self.height()
            p.drawPolygon(QPolygonF([QPointF(w - 2, h - 8), QPointF(w - 2, h - 2), QPointF(w - 8, h - 2)]))
            p.end()


class _ToolsGrip(QWidget):
    """Right edge of the Tools column: drag to widen it toward the timeline. Dragged left past the
    narrowest column (one icon), it keeps going: the panel left of the Timeline (Project…) narrows."""
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setFixedWidth(5)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Drag to resize the Tools column")
        self._x0 = None

    def paintEvent(self, e):
        QPainter(self).fillRect(self.rect(), QColor(theme.PANEL))

    def mousePressEvent(self, e):
        self._x0 = (e.globalPosition().x(), self.panel.tools_width)
        self._over = None       # (mouse x, left dock, its width, timeline dock width) once past the minimum

    def _docks(self):
        """(left neighbour dock, timeline dock) side by side in the main window, or None."""
        from PyQt6.QtWidgets import QDockWidget, QMainWindow
        tools = self.panel.tools_panel.parentWidget()
        win = tools.parentWidget()
        if not isinstance(win, QMainWindow) or tools.isFloating():
            return None
        tl = win.docks["timeline"]
        g = tools.geometry()
        if not tl.isVisible() or tl.isFloating() or abs(tl.x() - g.right()) > 12:
            return None
        best = None
        for d in win.findChildren(QDockWidget):
            if d is tl or not d.isVisible() or d.isFloating():
                continue
            dg = d.geometry()
            if abs(dg.right() - g.left()) < 12 and dg.top() < g.bottom() and dg.bottom() > g.top():
                if best is None or dg.height() > best.geometry().height():
                    best = d
        return (best, tl, win) if best is not None else None

    def mouseMoveEvent(self, e):
        if self._x0 is None:
            return
        gx = e.globalPosition().x()
        want = int(self._x0[1] + gx - self._x0[0])
        if want >= TOOLS_W[0] or self.panel.tools_width > TOOLS_W[0]:
            self.panel.set_tools_width(want)
            if want >= TOOLS_W[0]:
                self._over = None
                return
        if self._over is None:
            pair = self._docks()
            if pair is None:
                return
            left, tl, win = pair
            self._over = (gx, left, left.width(), tl.width(), tl, win)
        x0, left, lw, tw, tl, win = self._over
        dx = int(gx - x0)                   # < 0: the Timeline grows to the left over its neighbour
        if dx > 0:
            self._over = None
            return
        win.resizeDocks([left, tl], [max(1, lw + dx), tw - dx], Qt.Orientation.Horizontal)

    def mouseReleaseEvent(self, e):
        self._over = None
        if self._x0 is not None:
            self._x0 = None
            from .recent import settings
            settings().setValue("tools_width", self.panel.tools_width)

    def mouseDoubleClickEvent(self, e):
        self.panel.set_tools_width(TOOLS_W[0])


# tools that act like the Selection Tool inside the timeline (they draw in the Program Monitor)
SELECT_LIKE = ("select", "type", "pen", "rect", "ellipse")


_CURSORS = {}


def tool_cursor(tool):
    """Cursor drawn from the tool's icon (hot spot: zoom = lens centre, track select = arrow tip)."""
    if tool not in _CURSORS:
        if tool in ("razor", "razor_blocked"):
            blocked = tool == "razor_blocked"
            pm = theme.icon("razor", 24, "#555555" if blocked else "#ffffff").pixmap(24, 24)
            if blocked:
                painter = QPainter(pm)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor("#ff4040"), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(4, 20, 20, 4)
                painter.end()
            _CURSORS[tool] = QCursor(pm, 4, 4)
            return _CURSORS[tool]
        pm = theme.icon(tool, 22, "#ffffff").pixmap(22, 22)
        _CURSORS[tool] = QCursor(pm, 9, 9) if tool == "zoom" else QCursor(pm, 4, 3)
    return _CURSORS[tool]


def fmt_tc(t: float, fps: float = 30) -> str:
    from .timecode import FrameClock
    return FrameClock(fps).show(t)


VISUAL_KINDS = ("video", "image", "color", "adjust", "text", "shape", "nest", "bars", "leader")
RENDER_COLORS = {0: QColor("#47ca56"), 1: QColor("#f6d84a"), 2: QColor("#ef4545")}


class _TimelineCorner(QWidget):
    """Isolate the 60 Hz timecode from the tracks underneath the sticky ruler."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(theme.PANEL))
        painter.end()


def _sync_label(frames, clock):
    """Signed duration, independent of sequence start and the ruler's display units."""
    sign = "+" if frames > 0 else "-"
    label = clock.label(abs(frames)).replace(";", ":")
    duration, remainder = label.rsplit(":", 1)
    return sign + (duration.lstrip("0:") or "0") + ":" + remainder


def _clip_tooltip(clip, clock, offset=0):
    """Display the inclusive last frame, while edits use an exclusive end."""
    first = clock.frame(clip.start)
    count = max(1, clock.frame(clip.end) - first)
    last = (first + count - 1) / clock.fps
    note = ""
    if offset:
        label = _sync_label(offset, clock)
        units = ("seconds:frames", "minutes:seconds:frames", "hours:minutes:seconds:frames")[label.count(":")-1]
        note = f"<br>Sync offset: {label} ({units}, {offset:+d} frames)"
    return (f"<b>{escape(clip.name)}</b>{note}<br>Start: {clock.show(clip.start)}"
            f"<br>End: {clock.show(last)}<br>Duration: {clock.show(count / clock.fps, duration=True)}")


class TimelineCanvas(QWidget):
    trim_monitor = None
    previews = None
    scrubbed = pyqtSignal(int)
    scrubFinished = pyqtSignal()
    clipDoubleClicked = pyqtSignal(str)
    requestSpeedDialog = pyqtSignal()
    viewChanged = pyqtSignal()
    pressed = pyqtSignal()          # any left click in the timeline (MainWindow shows Effect Controls)

    def __init__(self, session: Session, assets, parent=None):
        super().__init__(parent)
        self.s = session
        self.assets = assets
        self.wave_cache = None
        # paintEvent covers the full dirty region with an opaque background.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.pps = 60.0
        self.offset = 0.0
        self._drag = None
        self._auto_sel = None      # (track id, {key indices}) of the selected automation points
        self._drop_hint = None
        self._hover_edge = None
        self._razor_guide = None
        self._hover_pos = None
        self._razor_active = False
        self.transitions = TransitionEditor(self)
        self._hover_button = None
        self._mix_edit = None       # QLineEdit while the Mix value is typed in
        self.view_h = 0             # height of the scroll area's viewport (TimelinePanel sets it)
        self._temp_track = None     # track shown while a clip is dragged past the last one (kept on drop)
        self.gap_sel = None         # (track id, start, end) of the clicked gap: Delete closes it
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.sync_badges = {}
        self.show_duplicates = self.show_through = False
        self.duplicate_bars,self.through_edges = {},{}
        self._paint_index = {}
        session.changed.connect(self.refresh_intervals)
        session.projectReset.connect(self.refresh_intervals)
        session.projectReset.connect(self.update_height)
        session.structureChanged.connect(self.update_height)
        for sig in (session.changed, session.toolChanged):
            sig.connect(lambda: self.update())
        for sig in (session.toolChanged, session.changed, session.linkedSelectionChanged,
                    session.projectReset, self.viewChanged):
            sig.connect(self._refresh_razor)
        session.selectionChanged.connect(self._on_selection)
        session.selectionChanged.connect(lambda: self.s.selected and self.set_gap(None))
        session.projectReset.connect(lambda: self.set_gap(None))
        self._sel_drawn = None      # the selection the clips were last painted with
        session.playheadChanged.connect(self._on_playhead)
        self._index_rows()
        self._strip_cache = None
        self._strip_pending = False
        self.pending_strips = None
        self.paint_ns = 0
        self._ph_t = None           # where the playhead was last drawn (time)

    @property
    def pr(self):
        return self.s.project

    # ------------------------------------------------ hình học
    show_captions = False
    nest_sequences = True

    def displayed_tracks(self):
        return [tr for tr in self.pr.tracks if tr.kind != "caption" or self.show_captions]

    def pads(self) -> tuple[float, float]:
        """Empty space above the video tracks and under the audio tracks. With few tracks it grows so
        the line between Video 1 and Audio 1 can sit mid-way down the panel (like Premiere); dropping or
        dragging a clip into it adds a track."""
        tmp = self._temp_track
        vid = sum(track_h(t) for t in self.displayed_tracks() if t.kind != "audio" and t.id != tmp)
        aud = sum(track_h(t) for t in self.pr.tracks if t.kind == "audio" and t.id != tmp)
        half = max(0.0, (self.view_h - RULER_H) / 2)
        top, bot = max(PAD_MIN, half - vid), max(PAD_MIN, half - aud - MIX_H)
        t = self.pr.track(tmp) if tmp else None
        if t is not None:       # the track shown while dragging takes the empty space: the others stay put
            if t.kind == "audio":
                bot = max(0.0, bot - track_h(t))
            else:
                top = max(0.0, top - track_h(t))
        return top, bot

    def update_height(self):
        h = int(self.mix_y() + MIX_H + self.pads()[1])
        if h != self.height():
            self.setFixedHeight(h)
        self.update()

    def pad_at(self, y) -> str | None:
        """'video' in the empty space above the video tracks, 'audio' in the one under the audio tracks."""
        rows = list(self.rows())
        if not rows:
            return None
        top = rows[0][1]
        bottom = rows[-1][1] + rows[-1][2]
        if self.ruler_y() + RULER_H <= y < top:
            return "video"
        tmp = self.pr.track(self._temp_track) if self._temp_track else None
        if tmp is not None and tmp.kind == "audio":     # the new audio track and everything under it
            return "audio" if y >= next(ty for t, ty, h in rows if t is tmp) else None
        if y >= self.mix_y() + MIX_H:                   # under the Mix row
            return "audio"
        return None

    def take_temp_track(self, kind: str):
        """The track a clip dragged past the last track goes to (created once per drag)."""
        tr = self.pr.track(self._temp_track) if self._temp_track else None
        if tr is None or tr.kind != kind:
            self.drop_temp_track()
            tr = self.s.add_track(kind)
            self._temp_track = tr.id
            self.update_height()
        return tr

    def drop_temp_track(self, keep=False):
        """End of a drag: the temporary track stays only if a clip was dropped on it."""
        tid, self._temp_track = self._temp_track, None
        if tid and not keep and self.s.remove_empty_track(tid):
            self.update_height()

    def x_of(self, t):
        return HEADER_W + (t - self.offset) * self.pps

    def t_of(self, x):
        return (x - HEADER_W) / self.pps + self.offset

    def rows(self):
        y = RULER_H + self.pads()[0]
        for tr in self.displayed_tracks():
            h = track_h(tr)
            yield tr, y, h
            y += h

    # ------------------------------------------------ the Mix row (sequence master volume, like Premiere)
    def mix_y(self) -> float:
        """Top of the Mix row: right under the last audio track (the empty space is under it)."""
        return RULER_H + self.pads()[0] + sum(track_h(t) for t in self.displayed_tracks())

    def mix_value_rect(self) -> QRectF:
        """The scrubbable "0.0" of the Mix row header."""
        return QRectF(HEADER_W - 74, self.mix_y() + 6, 62, MIX_H - 12)

    def in_mix_row(self, pos) -> bool:
        y = self.mix_y()
        return y <= pos.y() < y + MIX_H

    def start_mix_edit(self):
        """Type the Mix volume (dB) in place; Enter applies, Esc cancels."""
        from .model import fmt_db
        if self._mix_edit is not None:
            return
        ed = QLineEdit(self)
        ed.setObjectName("MixEdit")
        ed.setText(fmt_db(self.pr.master_volume).replace("+", ""))
        ed.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ed.setGeometry(self.mix_value_rect().toRect().adjusted(0, -2, 0, 2))
        ed.selectAll()
        self._mix_edit = ed

        def done(apply=True):
            if self._mix_edit is not ed:
                return
            self._mix_edit = None
            if apply:
                txt = ed.text().strip().replace("dB", "").replace(",", ".").strip()
                try:
                    v = -1000.0 if txt in ("-inf", "-\u221e", "-") else float(txt)
                except ValueError:
                    v = None
                if v is not None:
                    self.s.set_master_volume(v)
            ed.hide()
            ed.deleteLater()
            self.update()
        ed.editingFinished.connect(done)
        esc = QShortcut(QKeySequence("Escape"), ed)
        esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        esc.activated.connect(lambda: done(False))
        ed.show()
        ed.setFocus()

    def _paint_mix_header(self, p: QPainter):
        from .model import fmt_db
        y = self.mix_y()
        p.fillRect(QRectF(0, y, HEADER_W, MIX_H), QColor(theme.TRACK_HEAD))
        p.fillRect(QRectF(0, y, HEADER_W, 1), QColor(18, 18, 18))
        p.fillRect(QRectF(HEADER_W - 1, y, 1, MIX_H), QColor(18, 18, 18))
        f = QFont(theme.UI_FONT)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(200, 200, 200))
        p.drawText(QRectF(40, y, 80, MIX_H), Qt.AlignmentFlag.AlignVCenter, "Mix")
        r = self.mix_value_rect()
        if self._mix_edit is None:
            p.setPen(QColor(theme.ACCENT_2))
            p.drawText(r, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, fmt_db(self.pr.master_volume))
            # dotted underline: a scrubbable value, like the Effect Controls numbers
            p.setPen(QPen(QColor(theme.ACCENT_2), 1, Qt.PenStyle.DotLine))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(fmt_db(self.pr.master_volume))
            p.drawLine(QPointF(r.right() - tw, r.center().y() + 7), QPointF(r.right(), r.center().y() + 7))
        p.setFont(self.font())

    # ------------------------------------------------ Mix row volume keyframes (rubber band, dB)
    def mix_band_y(self, db: float) -> float:
        my = self.mix_y()
        top, bot = my + 4, my + MIX_H - 4
        db = max(self.AUTO_DB_BOT, min(self.AUTO_DB_TOP, db))
        return top + (self.AUTO_DB_TOP - db) / (self.AUTO_DB_TOP - self.AUTO_DB_BOT) * (bot - top)

    def mix_band_db(self, y: float) -> float:
        from .model import MIX_MIN_DB
        my = self.mix_y()
        top, bot = my + 4, my + MIX_H - 4
        u = max(0.0, min(1.0, (y - top) / max(1.0, bot - top)))
        if u >= 0.999:
            return MIX_MIN_DB
        return round(self.AUTO_DB_TOP - u * (self.AUTO_DB_TOP - self.AUTO_DB_BOT), 2)

    def mix_curve_db(self, t: float) -> float:
        from .sound import auto_value
        keys = self.pr.mix_keys
        return auto_value(keys, t) if keys else 0.0

    def _paint_mix_band(self, p: QPainter, W):
        keys = self.pr.mix_keys
        my = self.mix_y()
        p.save()
        p.setClipRect(QRectF(HEADER_W, max(my, self.ruler_y() + RULER_H), W - HEADER_W, MIX_H))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(240, 200, 60)
        p.setPen(QPen(col if keys else QColor(240, 200, 60, 110), 1.5,
                      Qt.PenStyle.SolidLine if keys else Qt.PenStyle.DashLine))
        x0, x1 = float(HEADER_W), float(W)
        if not keys:
            y = self.mix_band_y(0.0)
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
        else:
            pts = [QPointF(x0, self.mix_band_y(keys[0][1]))]
            pts += [QPointF(self.x_of(k[0]), self.mix_band_y(k[1])) for k in keys]
            pts.append(QPointF(x1, self.mix_band_y(keys[-1][1])))
            p.drawPolyline(QPolygonF(pts))
            p.setPen(QPen(QColor(30, 30, 30), 1))
            sel = self._auto_sel[1] if self._auto_sel and self._auto_sel[0] == MIX_ID else set()
            for i, k in enumerate(keys):
                q = QPointF(self.x_of(k[0]), self.mix_band_y(k[1]))
                if x0 - 4 <= q.x() <= x1 + 4:
                    p.setBrush(QColor(255, 255, 255) if i in sel else col)
                    p.drawRect(QRectF(q.x() - 3.5, q.y() - 3.5, 7, 7))
        p.restore()

    def mix_hit(self, pos):
        """Index of the Mix keyframe under pos, -1 on the rubber band, None elsewhere."""
        if pos.x() < HEADER_W or not self.in_mix_row(pos):
            return None
        for i, k in enumerate(self.pr.mix_keys):
            if abs(self.x_of(k[0]) - pos.x()) <= 5 and abs(self.mix_band_y(k[1]) - pos.y()) <= 5:
                return i
        return -1 if abs(self.mix_band_y(self.mix_curve_db(self.t_of(pos.x()))) - pos.y()) <= 4 else None

    def _mix_press(self, pos, mods) -> bool:
        """Click in the Mix row's clip area: Pen / Ctrl+click adds a point, drag moves the selected points,
        Alt+click deletes one, Ctrl+click on a point toggles it in the selection."""
        i = self.mix_hit(pos)
        if i is None:
            if self._auto_sel and self._auto_sel[0] == MIX_ID:
                self._auto_sel = None            # a click elsewhere: Delete is for clips again
                self.update()
            return False
        keys = self.pr.mix_keys
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        cur = set(self._auto_sel[1]) if self._auto_sel and self._auto_sel[0] == MIX_ID else set()
        if i >= 0 and mods & Qt.KeyboardModifier.AltModifier:
            del keys[i]
            self._auto_sel = None
            self.s.commit()
            self.update()
            return True
        if i >= 0 and ctrl:
            cur ^= {i}
            self._auto_sel = (MIX_ID, cur) if cur else None
            self.setFocus()
            self.update()
            return True
        if i < 0 and not ctrl and self.s.tool != "pen":
            self._auto_sel = None
            self.update()
            return False
        if i < 0:
            t = round(max(0.0, self.t_of(pos.x())), 4)
            keys.append([t, round(self.mix_curve_db(t), 2)])
            keys.sort(key=lambda k: k[0])
            i = next(j for j, k in enumerate(keys) if k[0] == t)
            cur = set()
            self.s.commit()
        if i not in cur:
            cur = {i}
        self._auto_sel = (MIX_ID, cur)
        idx = sorted(j for j in cur if j < len(keys))
        self._drag = {"mode": "autopt", "tr": MIX_ID, "param": "mix", "idx": idx, "ty": 0, "h": 0,
                      "x0": pos.x(), "y0": pos.y(), "orig": {j: (keys[j][0], keys[j][1]) for j in idx},
                      "moved": False}
        self.setFocus()
        self.update()
        return True

    # ------------------------------------------------ track automation on the timeline (Show Track Keyframes)
    AUTO_DB_TOP, AUTO_DB_BOT = 6.0, -48.0

    def fx_spec(self, param):
        """(track effect, TRACK_FX spec) for an "fx:<id>" automation lane, or (None, None)."""
        if not param.startswith("fx:"):
            return None, None
        from .sound import TRACK_FX
        fid = param[3:]
        for tr in self.pr.tracks:
            for e in tr.effects or []:
                if e.get("id") == fid and e.get("type") in TRACK_FX:
                    return e, TRACK_FX[e["type"]]
        return None, None

    def _fx_unit(self, param, v=None, u=None):
        """fx lane: value -> 0..1 (top = 1) or back. Frequencies on a log scale."""
        e, d = self.fx_spec(param)
        if d is None:
            return 0.5 if v is not None else 0.0
        from .sound import FX_LOG
        lo, hi = d[3], d[4]
        lg = e["type"] in FX_LOG and lo > 0
        if v is not None:
            v = max(lo, min(hi, v))
            return (math.log(v / lo) / math.log(hi / lo)) if lg else (v - lo) / (hi - lo)
        return lo * (hi / lo) ** u if lg else lo + (hi - lo) * u

    def auto_y(self, param, v, ty, h) -> float:
        top, bot = ty + 5, ty + h - 5
        if param.startswith("fx:"):
            return top + (1 - self._fx_unit(param, v=v)) * (bot - top)
        if param == "pan":
            return top + (1 - (max(-1.0, min(1.0, v)) + 1) / 2) * (bot - top)
        db = 20 * math.log10(v) if v > 1e-6 else self.AUTO_DB_BOT
        db = max(self.AUTO_DB_BOT, min(self.AUTO_DB_TOP, db))
        return top + (self.AUTO_DB_TOP - db) / (self.AUTO_DB_TOP - self.AUTO_DB_BOT) * (bot - top)

    def auto_v(self, param, y, ty, h) -> float:
        top, bot = ty + 5, ty + h - 5
        u = max(0.0, min(1.0, (y - top) / max(1.0, bot - top)))
        if param.startswith("fx:"):
            return round(self._fx_unit(param, u=1 - u), 2)
        if param == "pan":
            return round(1 - 2 * u, 4)
        if u >= 0.999:
            return 0.0
        db = self.AUTO_DB_TOP - u * (self.AUTO_DB_TOP - self.AUTO_DB_BOT)
        return round(min(2.0, 10 ** (db / 20)), 4)

    def auto_keys(self, tr, param) -> list:
        return (tr.automation or {}).get(param) or []

    def auto_line_value(self, tr, param, t) -> float:
        from .sound import auto_value
        keys = self.auto_keys(tr, param)
        if keys:
            return auto_value(keys, t)
        if param.startswith("fx:"):
            e, d = self.fx_spec(param)
            return float(e.get("v", d[2])) if e else 0.0
        return getattr(tr, param)

    def _paint_auto(self, p, tr, ty, h, W):
        param = self.s.auto_view[tr.id]
        if param.startswith("fx:") and self.fx_spec(param)[0] is None:
            return                              # the effect was removed
        keys = self.auto_keys(tr, param)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(240, 200, 60)
        live = keys and tr.auto_mode != "off"
        p.setPen(QPen(col if live else QColor(240, 200, 60, 120), 1.5,
                      Qt.PenStyle.SolidLine if keys else Qt.PenStyle.DashLine))
        x0, x1 = float(HEADER_W), float(W)
        if not keys:
            y = self.auto_y(param, self.auto_line_value(tr, param, 0.0), ty, h)
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
        else:
            pts = [QPointF(x0, self.auto_y(param, keys[0][1], ty, h))]
            pts += [QPointF(self.x_of(k[0]), self.auto_y(param, k[1], ty, h)) for k in keys]
            pts.append(QPointF(x1, self.auto_y(param, keys[-1][1], ty, h)))
            p.drawPolyline(QPolygonF(pts))
            p.setPen(QPen(QColor(30, 30, 30), 1))
            sel = self._auto_sel if self._auto_sel and self._auto_sel[0] == tr.id else None
            for i, k in enumerate(keys):
                q = QPointF(self.x_of(k[0]), self.auto_y(param, k[1], ty, h))
                if q.x() < x0 - 4 or q.x() > x1 + 4:
                    continue
                p.setBrush(QColor(255, 255, 255) if sel and i in sel[1] else col)
                p.drawRect(QRectF(q.x() - 3.5, q.y() - 3.5, 7, 7))
        f = QFont(theme.UI_FONT)
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(QColor(240, 200, 60, 200))
        if param.startswith("fx:"):
            e, d = self.fx_spec(param)
            name = f"{d[0]}: {d[1]}"
        else:
            name = f"Track {'Volume' if param == 'volume' else 'Pan'}"
        tag = name + ("" if live or not keys else " (mode Off)")
        p.drawText(QPointF(HEADER_W + 6, ty + h - 6), tag)
        p.restore()

    def auto_hit(self, pos):
        """(track, param, key index or -1 for the line, ty, h) under pos when that track shows automation."""
        tr, ty, h = self.track_at(pos.y())
        if tr is None or pos.x() < HEADER_W or not self.s.auto_view.get(tr.id):
            return None
        param = self.s.auto_view[tr.id]
        for i, k in enumerate(self.auto_keys(tr, param)):
            q = QPointF(self.x_of(k[0]), self.auto_y(param, k[1], ty, h))
            if abs(q.x() - pos.x()) <= 5 and abs(q.y() - pos.y()) <= 5:
                return tr, param, i, ty, h
        y = self.auto_y(param, self.auto_line_value(tr, param, self.t_of(pos.x())), ty, h)
        if abs(y - pos.y()) <= 4:
            return tr, param, -1, ty, h
        return None

    def _vo_settings(self):
        from .voiceover import SettingsDialog
        SettingsDialog(self).exec()

    def set_auto_view(self, tr, param: str):
        if param:
            self.s.auto_view[tr.id] = param
        else:
            self.s.auto_view.pop(tr.id, None)
        self._auto_sel = None
        self.update()

    def _auto_press(self, pos, mods) -> bool:
        hit = self.auto_hit(pos)
        if hit is None:
            return False
        tr, param, i, ty, h = hit
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        if i >= 0 and alt:                               # Alt+click a point: delete it
            del tr.automation[param][i]
            if not tr.automation[param]:
                del tr.automation[param]
            self._auto_sel = None
            self.s.commit()
            self.update()
            return True
        if i >= 0 and ctrl:                              # Ctrl+click a point: add to / remove from the selection
            cur = set(self._auto_sel[1]) if self._auto_sel and self._auto_sel[0] == tr.id else set()
            cur ^= {i}
            self._auto_sel = (tr.id, cur) if cur else None
            self.setFocus()
            self.update()
            return True
        if i < 0 and not ctrl and self.s.tool != "pen":
            self._auto_sel = None
            return False                                 # a plain click on the line selects clips as usual
        if i < 0:                                        # Ctrl+click (or Pen) on the line: add a point there
            t = round(max(0.0, self.t_of(pos.x())), 4)
            keys = tr.automation.setdefault(param, [])
            v = self.auto_line_value(tr, param, t)
            keys.append([t, round(v, 4)])
            keys.sort(key=lambda k: k[0])
            i = next(j for j, k in enumerate(keys) if k[0] == t)
            if tr.auto_mode == "off":
                tr.auto_mode = "read"                    # drawn points should be heard
            self.s.commit()
        if not (self._auto_sel and self._auto_sel[0] == tr.id and i in self._auto_sel[1]):
            self._auto_sel = (tr.id, {i})                # a point outside the selection: select just it
        keys = tr.automation[param]
        idx = sorted(j for j in self._auto_sel[1] if j < len(keys))
        self._drag = {"mode": "autopt", "tr": tr.id, "param": param, "idx": idx, "ty": ty, "h": h,
                      "x0": pos.x(), "y0": pos.y(), "orig": {j: (keys[j][0], keys[j][1]) for j in idx},
                      "moved": False}
        self.setFocus()
        self.update()
        return True

    def delete_auto_selection(self) -> bool:
        sel = self._auto_sel
        if sel and sel[0] == MIX_ID:
            keys = self.pr.mix_keys
            keep = [k for j, k in enumerate(keys) if j not in sel[1]]
            self._auto_sel = None
            if len(keep) == len(keys):
                return False
            self.pr.mix_keys = keep
            self.s.commit()
            self.update()
            return True
        tr = self.pr.track(sel[0]) if sel else None
        param = self.s.auto_view.get(tr.id) if tr else None
        keys = (tr.automation or {}).get(param) if param else None
        if not keys:
            self._auto_sel = None
            return False
        keep = [k for j, k in enumerate(keys) if j not in sel[1]]
        if len(keep) == len(keys):
            return False
        if keep:
            tr.automation[param] = keep
        else:
            del tr.automation[param]
        self._auto_sel = None
        self.s.commit()
        self.update()
        return True

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Alt:
            self._refresh_razor()
        super().keyReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Alt:
            self._refresh_razor()
        if e.key() == Qt.Key.Key_Escape and (self._drag or {}).get("orig"):
            self._restore(self._drag)
            if self.trim_monitor:
                self.trim_monitor.four.restore()
            self._drag = None
            self.drop_temp_track()
            self.s.changed.emit()
            return
        if e.key() == Qt.Key.Key_Escape and self.transitions.selected:
            if (self._drag or {}).get("mode") == "transition":
                self.transitions.finish(self._drag, cancel=True)
                self._drag = None
            else:
                self.transitions.select(None)
            return
        if self.transitions.current() and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._drag is None:
                self.transitions.remove()
            return
        if self._auto_sel and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.delete_auto_selection():
                return
        if self.gap_sel is not None and not self.s.selected and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.delete_gap():
                return
        super().keyPressEvent(e)

    def _auto_move(self, d, pos, mods):
        """Move the selected points together; they never pass an unselected neighbour (order kept)."""
        if d["tr"] == MIX_ID:
            keys = self.pr.mix_keys
            to_y, to_v = self.mix_band_y, self.mix_band_db
        else:
            tr = self.pr.track(d["tr"])
            keys = self.auto_keys(tr, d["param"]) if tr else []
            to_y = lambda v: self.auto_y(d["param"], v, d["ty"], d["h"])
            to_v = lambda y: self.auto_v(d["param"], y, d["ty"], d["h"])
        idx = [j for j in d["idx"] if j < len(keys)]
        if not idx:
            return
        sel = set(idx)
        dt = 0.0
        if not mods & Qt.KeyboardModifier.ShiftModifier:          # Shift: value only
            dt = (pos.x() - d["x0"]) / self.pps
            for j in idx:
                t0 = d["orig"][j][0]
                prev = next((keys[q][0] for q in range(j - 1, -1, -1) if q not in sel), None)
                nxt = next((keys[q][0] for q in range(j + 1, len(keys)) if q not in sel), None)
                dt = max(dt, (prev + 1e-3 if prev is not None else 0.0) - t0)
                if nxt is not None:
                    dt = min(dt, nxt - 1e-3 - t0)
        dy = pos.y() - d["y0"]
        for j in idx:
            t0, v0 = d["orig"][j]
            keys[j][0] = round(t0 + dt, 4)
            keys[j][1] = to_v(to_y(v0) + dy)
        d["moved"] = True
        self.s.live(audio=True)
        self.update()

    def track_at(self, y):
        for tr, ty, h in self.rows():
            if ty <= y < ty + h:
                return tr, ty, h
        return None, 0, 0

    def clip_rect(self, c: Clip, ty, h) -> QRectF:
        return QRectF(self.x_of(c.start), ty + 1, max(1.0, c.duration * self.pps), h - 2)

    def clip_at(self, pos: QPointF):
        tr, ty, h = self.track_at(pos.y())
        if tr is None or pos.x() < HEADER_W:
            return None, None, tr
        near = None
        for c in self.pr.clips_on(tr.id):
            r = self.clip_rect(c, ty, h)
            if r.contains(pos):           # the clip under the mouse wins at a cut between two clips
                return c, r, tr
            if near is None and r.adjusted(-3, 0, 3, 0).contains(pos):
                near = (c, r, tr)         # a few px outside a clip still grabs its edge
        return near if near is not None else (None, None, tr)

    def visible_seconds(self):
        return max(1, self.width() - HEADER_W) / self.pps

    def zoom_extent(self):
        # The rail and wheel must agree on the widest possible visible range.
        # Retain both the editable tail and the margin used by Zoom to Fit.
        width = max(1, self.width() - HEADER_W)
        duration = self.pr.duration()
        return max(duration + 30., max(5., duration * 1.04) * width / max(1, width - 10))

    def bounded_zoom(self, pps):
        floor = max(1, self.width() - HEADER_W) / self.zoom_extent()
        return min(1200., max(floor, pps))

    def set_zoom(self, pps, anchor_x=None):
        pps = self.bounded_zoom(pps)
        # Keep context on both sides, with more room ahead of playback.
        at = self.s.playhead if anchor_x is None else self.t_of(anchor_x)
        self.pps = pps
        left = self.visible_seconds() / 3 if anchor_x is None else (anchor_x - HEADER_W) / pps
        self.offset = max(0., min(at - left, self.zoom_extent() - self.visible_seconds()))
        self.viewChanged.emit()
        self.update()

    def zoom_fit(self):
        d = max(5.0, self.pr.duration() * 1.04)
        self.pps = self.bounded_zoom(max(1, self.width() - HEADER_W - 10) / d)
        self.offset = 0.0
        self.viewChanged.emit()
        self.update()

    def ensure_visible(self, t):
        vis = self.visible_seconds()
        if t < self.offset or t > self.offset + vis * 0.97:
            self.offset = max(0.0, t - vis * 0.1)
            self.viewChanged.emit()

    def _on_selection(self):
        """Repaint only the clips whose selected look changed (a full repaint of a long timeline is slow)."""
        new = set(self.s.selected)
        old, self._sel_drawn = self._sel_drawn, new
        diff = new if old is None else old ^ new
        if old is None or len(diff) > 40:
            self.update()
            return
        rows = {tr.id: (ty, h) for tr, ty, h in self.rows()}
        for cid in diff:
            c = self.pr.clip(cid)
            if c is None or c.track_id not in rows:
                self.update()
                return
            ty, h = rows[c.track_id]
            ext = int(((c.trans_in or {}).get("dur", 0) + (c.trans_out or {}).get("dur", 0)) * self.pps) + 4
            self.update(self.clip_rect(c, ty, h).toAlignedRect().adjusted(-ext, -2, ext, 2))

    def _on_playhead(self, t):
        """Only the strips under the old and the new playhead are repainted (a full repaint of a long
        timeline costs tens of ms, and the playhead moves every frame while playing)."""
        H = self.height()
        old = math.floor(self.x_of(self._ph_t)) if self._ph_t is not None else None
        x = math.floor(self.x_of(t))
        self._ph_t = t
        if old == x:
            return
        # The head is clipped at the sticky corner. Never damage track
        # controls, even when a long sequence is zoomed all the way out.
        damage = self.update if self.pending_strips is None else self.pending_strips.append
        visible = QRect(HEADER_W, 0, max(0, self.width() - HEADER_W), H)
        if old is not None and abs(old - x) < 19:
            damage(QRect(min(old, x) - 9, 0, 19 + abs(old - x), H) & visible)
        else:
            if old is not None:
                damage(QRect(old - 9, 0, 19, H) & visible)
            damage(QRect(x - 9, 0, 19, H) & visible)

    # ------------------------------------------------ vẽ
    def update(self, *args):
        # Edits, selection, zoom and scroll invalidate the stationary pixels.
        self.clear_strip()
        super().update(*args)

    def clear_strip(self):
        self._strip_cache = None
        self._strip_pending = False

    def update_strip(self, rect):
        self._strip_pending = True
        super().update(rect)

    def paintEvent(self, e):
        started = time.perf_counter_ns()
        p = QPainter(self)
        self._ph_t = self.s.playhead
        er = e.rect()
        pending, self._strip_pending = self._strip_pending, False
        # At Fit, a 160 px patch can span several minutes of clips and
        # cost more than a frame. Paint just the damage at low zoom.
        if (pending and self.pps >= 12 and 0 < er.width() <= 48 and er.left() >= HEADER_W
                and not self._drag and not self.pr.no_seq and self.height() <= 4096
                and not self._drop_hint and not self._temp_track
                and self.devicePixelRatioF() * 16 % 1 == 0):
            self._paint_strip(p, er)
        else:
            self.clear_strip()
            self._paint_content(p, er, e.region())
        if not self.pr.no_seq:
            # The playhead translates the painter to the sticky ruler. Keep the
            # razor in track coordinates even when the timeline scrolls vertically.
            p.save()
            self._paint_head(p)
            p.restore()
            if self._razor_guide:
                x, tracks = self._razor_guide
                top = self.ruler_y() + RULER_H
                if x >= HEADER_W:
                    for tr, y, h in self.rows():
                        if tr.id in tracks and y + h > top:
                            start = max(top, y)
                            p.fillRect(QRectF(x, start, 1, y + h - start), QColor("#268dff"))
        p.end()
        self.paint_ns += time.perf_counter_ns() - started

    def _paint_strip(self, p, er):
        # Only the head moves. Keep a small patch of the timeline beneath it.
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), self.ruler_y(), self.pps, self.offset, ratio)
        cache = self._strip_cache
        if not cache or cache[0] != key or not cache[1].contains(er):
            # Align the patch origin with the same physical pixel grid as the
            # backing store, including fractional Windows display scaling.
            left = max(0, (er.left() - 12) // 16 * 16)
            area = QRect(left, 0, min(160, self.width() - left), self.height())
            image = QPixmap(math.ceil(area.width()*ratio), math.ceil(area.height()*ratio))
            image.setDevicePixelRatio(ratio)
            if image.isNull():
                self._paint_content(p, er)
                return
            painter = QPainter(image)
            painter.translate(-left, 0)
            try:
                self._paint_content(painter, area)
            finally:
                painter.end()
            self._strip_cache = cache = (key, area, image)
        p.drawPixmap(cache[1].topLeft(), cache[2])

    def _paint_content(self, p, er, region=None):
        # A distant hover and a playhead strip can arrive in one Qt paint.
        # The bounding box alone would redraw all clips between them.
        sparse = region is not None and region.rectCount() > 1 and er.width() > 48
        W, H = self.width(), self.height()
        ex0, ex1, ey0, ey1 = er.left() - 4, er.right() + 4, er.top(), er.bottom()
        p.fillRect(self.rect(), QColor(theme.TIMELINE_BG))
        if self.pr.no_seq:      # the last sequence was deleted: nothing to edit until one is made
            p.setPen(QColor(theme.TEXT_DIM))
            vis = self.visibleRegion().boundingRect()
            p.drawText(vis, Qt.AlignmentFlag.AlignCenter,
                       "(no sequences)\nDrop media here to create a sequence")
            return
        sel = set(self.s.selected)
        # vùng In/Out
        pr = self.pr
        # hàng track
        for tr, ty, h in self.rows():
            base = QColor(33, 33, 33) if tr.kind != "caption" else QColor(36, 31, 28)
            p.fillRect(QRectF(HEADER_W, ty, W - HEADER_W, h), base)
            p.fillRect(QRectF(HEADER_W, ty + h - 1, W - HEADER_W, 1), QColor(24, 24, 24))
        my = self.mix_y()
        p.fillRect(QRectF(HEADER_W, my, W - HEADER_W, MIX_H), QColor(27, 27, 27))
        p.fillRect(QRectF(0, my, W, 1), QColor(18, 18, 18))
        p.fillRect(QRectF(HEADER_W, my + MIX_H - 1, W - HEADER_W, 1), QColor(18, 18, 18))
        # đường phân cách video / audio
        for tr, ty, h in self.rows():
            if tr.kind == "audio":
                p.fillRect(QRectF(0, ty - 1, W, 3), QColor(18, 18, 18))
                break
        # clip
        p.save()
        p.setClipRect(QRectF(HEADER_W, RULER_H, W - HEADER_W, H - RULER_H))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        dragged = set(self._drag["ids"]) if self._drag and self._drag.get("mode") == "move" and \
            self._drag.get("moved") else set()
        for tr, ty, h in self.rows():
            if ty > ey1 or ty + h < ey0:
                continue
            cl = self._paint_range(tr, max(HEADER_W-4, ex0), ex1)
            if self.trim_monitor and self.trim_monitor.pending:
                cl = [self.trim_monitor.shown(c) for c in cl]
            if sparse:
                # Transition blocks can extend outside the clip. Their paint
                # pass below still needs the candidates from the full range.
                cl = [c for c in cl if c.trans_in or c.trans_out or c.audio_fade_in or c.audio_fade_out
                      or region.intersects(self.clip_rect(c, ty, h).adjusted(-4, -2, 4, 2).toAlignedRect())]
            ordered = sorted(cl, key=lambda c: c.id in dragged) if dragged else cl
            for c in ordered:
                ext = ((c.trans_in or {}).get("dur", 0) + (c.trans_out or {}).get("dur", 0)) * self.pps
                if self.x_of(c.end) + ext < ex0 or self.x_of(c.start) - ext > ex1:
                    continue
                self._paint_clip(p, c, tr, ty, h, c.id in sel, er)
            for c in cl:
                if c.trans_in or c.trans_out or c.audio_fade_in or c.audio_fade_out:
                    self.transitions.paint(p, c, ty, h)
            if self.trim_monitor:
                self.trim_monitor.paint_edges(p, tr, ty, h)
            if tr.locked:
                band = QRectF(HEADER_W, ty, W - HEADER_W, h)
                p.fillRect(band, QColor(0, 0, 0, 90))
                p.fillRect(band, QBrush(QColor(255, 255, 255, 50), Qt.BrushStyle.BDiagPattern))
            if self.s.auto_view.get(tr.id):
                self._paint_auto(p, tr, ty, h, W)
        if self.gap_sel is not None:            # the clicked gap (Delete closes it)
            gid, ga, gb = self.gap_sel
            for tr, ty, h in self.rows():
                if tr.id == gid:
                    gr = QRectF(self.x_of(ga), ty + 1, max(2.0, (gb - ga) * self.pps), h - 2)
                    p.fillRect(gr, QColor(77, 161, 255, 60))
                    p.setPen(QPen(QColor(120, 185, 255), 1))
                    p.drawRect(gr.adjusted(0, 0, -1, -1))
        if self._temp_track:                     # the track that appears while dragging past the last one
            for tr, ty, h in self.rows():
                if tr.id == self._temp_track:
                    p.setPen(QPen(QColor(120, 185, 255, 160), 1, Qt.PenStyle.DashLine))
                    p.drawRect(QRectF(HEADER_W, ty, W - HEADER_W - 1, h - 1))
        if self._drop_hint:
            tid, t0, dur = self._drop_hint[:3]
            label = self._drop_hint[3] if len(self._drop_hint) > 3 else ""
            for tr, ty, h in self.rows():
                if tr.id == tid:
                    r = QRectF(self.x_of(t0), ty + 1, max(4.0, dur * self.pps), h - 2)
                    p.fillRect(r, QColor(77, 161, 255, 70) if label else QColor(255, 255, 255, 35))
                    p.setPen(QPen(QColor(255, 255, 255, 200), 1.5 if label else 1, Qt.PenStyle.DashLine))
                    p.drawRect(r)
                    if label:
                        f = QFont(theme.UI_FONT)
                        f.setPixelSize(11)
                        f.setBold(True)
                        p.setFont(f)
                        tw = p.fontMetrics().horizontalAdvance(label) + 12
                        tag = QRectF(r.center().x() - tw / 2, ty + 2, tw, 16)
                        p.fillRect(tag, QColor(20, 20, 20, 230))
                        p.setPen(QColor(255, 255, 255))
                        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
        p.restore()
        self._paint_mix_band(p, W)
        if er.left() < HEADER_W:
            self._paint_headers(p)
            self._paint_mix_header(p)
        vy = self.ruler_y()
        p.save()
        p.translate(0, vy)          # the ruler stays at the top while the tracks scroll
        self._paint_ruler(p, er)
        p.restore()
        d = self._drag
        if d and d.get("moved") and "orig" in d and "clip" in d:
            c = self.pr.clip(d["clip"])
            old = d["orig"].get(d["clip"])
            if c and old:
                edge = c.end if d.get("edge") == "r" else c.start
                delta = edge - (old.end if d.get("edge") == "r" else old.start)
                if d["mode"] == "slip":
                    delta = c.in_point - old.in_point
                label = ("-" if delta < 0 else "+") + pr.clock.show(abs(delta), duration=True)
                if d["mode"] != "move":
                    label += "    Duration  " + pr.clock.show(c.duration, duration=True)
                elif d.get("insert"):
                    label += "    Insert"
                elif d.get("overwrite"):
                    label += "    Overwrite"
                p.save()
                x = self.x_of(edge)
                p.setPen(QPen(QColor("#e8e8e8"), 1, Qt.PenStyle.DashLine))
                if HEADER_W <= x <= W:
                    p.drawLine(QPointF(x, vy + RULER_H), QPointF(x, H))
                width = p.fontMetrics().horizontalAdvance(label) + 16
                tag = QRectF(max(HEADER_W, min(W - width, x + 6)), vy + RULER_H + 3, width, 22)
                p.fillRect(tag, QColor("#151515"))
                p.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
                p.restore()
        if d is not None and d.get("mode") == "marquee" and d.get("moved"):
            mr = self.marquee_rect(d)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#3095ff"), 1))
            p.drawRect(mr)
        if d is not None and d.get("mode") == "zoomrect" and "x1" in d:
            a, b = sorted((d["x0"], d["x1"]))
            p.fillRect(QRectF(max(HEADER_W, a), vy + RULER_H, b - max(HEADER_W, a), H), QColor(120, 160, 255, 50))
            p.setPen(QPen(QColor(150, 185, 255), 1))
            p.drawLine(QPointF(a, vy + RULER_H), QPointF(a, H))
            p.drawLine(QPointF(b, vy + RULER_H), QPointF(b, H))

    def _paint_head(self, p):
        W, H, vy = self.width(), self.height(), self.ruler_y()
        x = math.floor(self.x_of(self.s.playhead))
        if x >= HEADER_W:
            p.setClipRect(QRect(HEADER_W, 0, W - HEADER_W, H))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor(theme.PLAYHEAD), 1))
            p.drawLine(QPointF(x + 0.5, vy + RULER_H - 4), QPointF(x + 0.5, H))
            p.translate(0, vy)
            p.setBrush(QColor(theme.PLAYHEAD))
            p.setPen(Qt.PenStyle.NoPen)
            head = QPainterPath()
            head.addRoundedRect(QRectF(x - 5, RULER_H - 16, 11, 8), 2.5, 2.5)
            head.addPolygon(QPolygonF([QPointF(x - 5, RULER_H - 9), QPointF(x + 6, RULER_H - 9), QPointF(x + .5, RULER_H - 2)]))
            p.drawPath(head.simplified())

    def ruler_y(self) -> float:
        """Top of the visible area (the canvas sits in a scroll area): where the sticky ruler is drawn."""
        return float(max(0, -self.y())) if self.parentWidget() is not None else 0.0

    def render_bars(self):
        if self.previews is None:
            return render_segments(self.pr)
        if self.previews.bars is None:
            self.previews.refresh()
        return self.previews.bars

    def _paint_ruler(self, p: QPainter, dirty=None):
        W = self.width()
        pr = self.pr
        p.fillRect(QRectF(0, 0, W, RULER_H), QColor(theme.PANEL))
        p.save()
        p.setClipRect(QRectF(HEADER_W, 0, W - HEADER_W, RULER_H))
        # In/Out
        if pr.in_point >= 0 or pr.out_point >= 0:
            a = pr.in_point if pr.in_point >= 0 else 0
            b = pr.out_point if pr.out_point >= 0 else pr.duration()
            p.fillRect(QRectF(self.x_of(a), 0, (b - a) * self.pps, RULER_H), QColor(45, 140, 235, 45))
            p.fillRect(QRectF(self.x_of(a), RULER_H - 3, (b - a) * self.pps, 3), QColor(77, 161, 255, 200))
        # Green is reserved for complete, current preview frames.
        for a, b, level in self.render_bars():
            p.fillRect(QRectF(self.x_of(a), RULER_H - 3, (b - a) * self.pps, 3), RENDER_COLORS[level])
        clock = pr.clock
        step = next((s for s in (1 / clock.fps, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800)
                     if s * self.pps >= 96), 3600)
        # Keep major ticks on frame boundaries even at NTSC rates.
        frames = max(1, round(step * clock.base))
        step = frames / clock.fps
        divisions = max(1, min(60, int(step*self.pps / 5)))
        minor = step / next(n for n in range(divisions, 0, -1) if frames % n == 0)
        t = math.floor(self.offset / minor) * minor
        end_t = self.t_of(W)
        f = QFont("Consolas")
        f.setPixelSize(11)
        p.setFont(f)
        while t <= end_t:
            x = int(self.x_of(t)) + 0.5
            if dirty is not None and (x > dirty.right()+2 or x+160 < dirty.left()):
                t += minor
                continue
            major = abs(t / step - round(t / step)) < 1e-6
            p.setPen(QColor(120, 120, 120) if major else QColor(72, 72, 72))
            p.drawLine(QPointF(x, RULER_H - (14 if major else 8)), QPointF(x, RULER_H - 4))
            if major:
                label = clock.show(t)
                if HEADER_W <= x + 4 and x + 4 + p.fontMetrics().horizontalAdvance(label) <= W:
                    p.setPen(QColor(150, 150, 150))
                    p.drawText(QPointF(x + 4, RULER_H - 19), label)
            t += minor
        p.setFont(self.font())
        # marker
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for m in pr.markers:
            x = self.x_of(m["t"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(m.get("color", "#5ec75e")))
            if m.get("dur", 0) > 0:                       # duration marker: a bar along the ruler
                col = QColor(m.get("color", "#5ec75e"))
                col.setAlpha(150)
                p.fillRect(QRectF(x, 5, self.x_of(m["t"] + m["dur"]) - x, 7), col)
            p.drawPolygon(QPolygonF([QPointF(x - 5, 5), QPointF(x + 5, 5),
                                     QPointF(x + 5, 14), QPointF(x, 20),
                                     QPointF(x - 5, 14)]))
        p.restore()
        p.fillRect(QRectF(0, RULER_H - 1, W, 1), QColor(20, 20, 20))

    HEADER_TIPS = {
        "patch": "Source patching: click to send Source monitor {kind} to this track (click again to disconnect)",
        "target": "Track targeting: Add Edit, Lift / Extract, Paste and ↑ / ↓ edit points use targeted tracks",
        "sync": "Sync Lock: when on, this track shifts with insert, extract and ripple edits on other tracks",
        "lock": "Lock track", "eye": "Toggle track output", "mute": "Mute track", "solo": "Solo track",
        "vo": "Voice-over record: plays the timeline and records the microphone onto this track (click again to stop)",
    }

    def _header_buttons(self, tr: Track, ty, h):
        """[(key, rect, bật?)]"""
        out = []
        cy = ty + (h - 18) / 2
        if tr.kind in ("video", "audio"):
            out.append(("patch", QRectF(6, ty + (h - 20) / 2, 24, 20), self.pr.patched(tr.kind) is tr))
        out.append(("target", QRectF(59, ty + (h - 20) / 2, 26, 20), tr.targeted))
        out.append(("sync", QRectF(90, cy, 18, 18), tr.sync_lock))
        out.append(("lock", QRectF(36, cy, 18, 18), tr.locked))
        if tr.kind == "audio":
            vo = getattr(self.window(), "voice", None)
            out.append(("vo", QRectF(HEADER_W - 27, cy, 20, 18),
                        bool(vo and (vo.recording or vo.arming) and vo.track_id == tr.id)))
            out.append(("mute", QRectF(HEADER_W - 74, cy, 20, 18), tr.muted))
            out.append(("solo", QRectF(HEADER_W - 50, cy, 20, 18), tr.solo))
        else:
            out.append(("eye", QRectF(HEADER_W - 27, cy, 18, 18), not tr.hidden))
        return out

    @staticmethod
    def _track_label(tr: Track) -> tuple[str, str]:
        """(short code for the target box, long name)"""
        name = tr.name or ""
        if tr.kind == "caption":
            return "C", name or "Captions"
        if len(name) <= 3 and name[:1] in "VA" and name[1:].isdigit():
            return name, ("Video " if tr.kind == "video" else "Audio ") + name[1:]
        return ("V" if tr.kind == "video" else "A"), name

    def _paint_headers(self, p: QPainter):
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        small = QFont(theme.UI_FONT)
        small.setPixelSize(12)
        for tr, ty, h in self.rows():
            p.fillRect(QRectF(0, ty, HEADER_W, h), QColor("#303030" if tr.targeted else theme.TRACK_HEAD))
            p.fillRect(QRectF(0, ty, 33, h-1), QColor("#232323"))
            p.fillRect(QRectF(0, ty + h - 1, HEADER_W, 1), QColor(24, 24, 24))
            p.fillRect(QRectF(HEADER_W - 1, ty, 1, h), QColor(18, 18, 18))
            code, long_name = self._track_label(tr)
            p.fillRect(QRectF(33, ty + 4, 1, h - 8), QColor(52, 52, 52))   # source | target divider
            p.setFont(small)
            btns = self._header_buttons(tr, ty, h)
            left_keys = ("patch", "target", "sync", "lock")
            right = min((b[1].left() for b in btns if b[0] not in left_keys), default=HEADER_W - 8) - 6
            nx = 114
            if right - nx > 2:
                # Clip to the header cell instead of hiding the name: a short track cuts the text
                # off gradually, a narrow one elides it ("Vid…"), with no sudden disappearance.
                cell = QRectF(nx, ty + 1, right - nx, h - 2)
                fm = p.fontMetrics()
                p.save()
                p.setClipRect(cell)
                p.setPen(QColor(theme.TEXT if tr.targeted else theme.TEXT_DIM))
                txt = long_name
                if fm.horizontalAdvance(txt) > cell.width() and cell.width() >= fm.horizontalAdvance("V…"):
                    txt = fm.elidedText(txt, Qt.TextElideMode.ElideRight, int(cell.width()))
                p.drawText(QRectF(nx, ty, max(cell.width(), fm.horizontalAdvance(txt)), h),
                           Qt.AlignmentFlag.AlignVCenter, txt)
                p.restore()
            for key, rect, on in btns:
                if self._hover_button == (tr.id, key):
                    p.fillRect(rect.adjusted(-2, -2, 2, 2), QColor("#555555"))
                if key == "patch":
                    # Source indicator: lit only on the track the Source monitor is patched to
                    if on:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor("#397fc0"))
                        p.drawRoundedRect(rect, 3, 3)
                        p.setPen(QColor(255, 255, 255))
                        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "V1" if tr.kind == "video" else "A1")
                    else:
                        p.setPen(QPen(QColor(58, 58, 58), 1, Qt.PenStyle.DashLine))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                elif key == "target":
                    if tr.kind == "caption":
                        base = QColor(theme.CLIP_COLORS["caption"]).darker(115)
                    else:
                        base = QColor("#397fc0")
                    p.setPen(Qt.PenStyle.NoPen if on else QPen(QColor(70, 70, 70), 1))
                    p.setBrush(base if on else QColor(44, 44, 44))
                    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                    p.setPen(QColor(255, 255, 255) if on else QColor(130, 130, 130))
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, code[:3])
                elif key == "sync":
                    ic = theme.icon("sync" if on else "sync_off", 18, "#b4b4b4" if on else "#5c5c5c")
                    ic.paint(p, rect.toRect())
                elif key == "vo":
                    ic = theme.icon("mic", 16, "#ff4d4d" if on else "#8a8a8a")
                    if on:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(120, 20, 20))
                        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                    ic.paint(p, rect.adjusted(2, 1, -2, -1).toRect())
                elif key == "lock":
                    ic = theme.icon("lock" if on else "unlock", 18, "#e6a23c" if on else "#7a7a7a")
                    ic.paint(p, rect.toRect())
                elif key == "eye":
                    ic = theme.icon("eye" if on else "eye_off", 18, "#b4b4b4" if on else "#5c5c5c")
                    ic.paint(p, rect.toRect())
                else:
                    if on:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(62, 168, 92) if key == "mute" else QColor(222, 186, 52))
                    else:
                        p.setPen(QPen(QColor(78, 78, 78), 1))
                        p.setBrush(QColor(38, 38, 38))
                    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                    p.setPen(QColor(20, 20, 20) if on else QColor(176, 176, 176))
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "M" if key == "mute" else "S")
            p.setFont(self.font())
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _paint_nest(self, p: QPainter, c: Clip, area: QRectF):
        src = self.pr.nest_source(c) or {}
        inner = src.get("clips", [])
        order = [t["id"] for t in src.get("tracks", [])]
        if not inner or not order:
            return
        rows = max(1, len(order))
        rh = max(2.0, min(6.0, (area.height() - rows) / rows))
        ns = max(1e-6, c.speed)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        for d in inner:
            row = order.index(d["track_id"]) if d["track_id"] in order else 0
            x0 = area.x() + (d["start"] - c.in_point) / ns * self.pps
            x1 = area.x() + (d["start"] + d["duration"] - c.in_point) / ns * self.pps
            col = QColor(theme.CLIP_COLORS.get(d["kind"], theme.CLIP_COLORS["video"])).lighter(130)
            col.setAlpha(200)
            p.fillRect(QRectF(x0, area.y() + row * (rh + 1), max(1.0, x1 - x0 - 1), rh), col)
        p.restore()

    def _index_rows(self):
        # Prefix maxima also cover long clips underneath a shorter overlap.
        rows = {}
        for c in self.pr.clips:
            rows.setdefault(c.track_id, []).append(c)
        self._paint_index = {}
        for key, clips in rows.items():
            clips.sort(key=lambda c: c.start)
            starts, ends, lead = [], [], 0.
            for c in clips:
                starts.append(c.start)
                ends.append(max(ends[-1] if ends else c.end, c.end+(c.trans_out or {}).get("dur", 0)))
                lead = max(lead, (c.trans_in or {}).get("dur", 0), c.audio_fade_in)
            self._paint_index[key] = starts, ends, lead, clips

    def _paint_range(self, tr, x0, x1):
        if (self._drag and self._drag.get("mode") not in ("playhead", "pan")) or (
                self.trim_monitor and self.trim_monitor.pending):
            return self.pr.clips_on(tr.id)
        row = self._paint_index.get(tr.id)
        if not row:
            return ()
        starts, ends, lead, clips = row
        return clips[bisect_left(ends, self.t_of(x0)):bisect_right(starts, self.t_of(x1)+lead)]

    def refresh_intervals(self):
        self._index_rows()
        from .avsync import badges
        self.sync_badges = badges(self.pr)
        self._unlinked_offsets()
        if self.show_duplicates or self.show_through:
            from .through import index
            self.duplicate_bars,self.through_edges=index(self.pr)
        else:
            self.duplicate_bars,self.through_edges={},{}

    def _unlinked_offsets(self):
        # Recompute from source positions, including during drags and after reload.
        from .through import linear
        groups = {}
        for c in self.pr.clips:
            if c.sync_pair_id and not c.link_id and linear(c):
                groups.setdefault(c.sync_pair_id, []).append(c)
        clock = self.pr.clock
        for group in groups.values():
            videos = [c for c in group if c.kind == "video"]
            if len(videos) != 1:
                continue
            v = videos[0]
            offsets = set()
            for a in group:
                if a.kind != "audio" or not self._same_razor_source(v, a):
                    continue
                delta = clock.frame((a.start - a.in_point) - (v.start - v.in_point))
                offsets.add(delta)
                if delta:
                    self.sync_badges[a.id] = delta
            if len(offsets) == 1 and 0 not in offsets:
                self.sync_badges[v.id] = -offsets.pop()

    def _paint_clip(self, p: QPainter, c: Clip, tr: Track, ty, h, selected: bool, dirty=None):
        r = self.clip_rect(c, ty, h)
        if r.right() < HEADER_W or r.left() > self.width():
            return
        col = QColor(theme.CLIP_COLORS["caption" if tr.kind == "caption" else c.kind])
        if c.color_label in theme.LABELS:
            col = QColor(theme.LABELS[c.color_label]).darker(125)
        offline = c.kind in ("video", "audio", "image") and self.s.is_offline(c.path)
        if offline:
            col = QColor(theme.OFFLINE_RED)
        d = self._drag
        if d and d.get("invalid") and c.id in d.get("ids", ()):
            col = QColor(190, 60, 60)
        if not offline and not c.color_label and not (d and d.get("invalid") and c.id in d.get("ids", ())):
            if c.kind == "video":
                col = QColor("#899ace")
            elif c.kind == "audio":
                col = QColor("#71b89a")
        if ((tr.hidden or tr.muted) and tr.kind != "caption") or not c.enabled:
            col = col.darker(180)
        if selected:
            col = col.lighter(118)
        is_audio = c.kind == "audio"
        body = col.darker(110 if is_audio else 112)
        name_h = min(16.0, r.height() / 2) if tr.kind != "caption" else r.height()
        shape = QPainterPath()
        shape.addRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setClipPath(shape)
        p.fillRect(r, body)
        p.fillRect(QRectF(r.x(), r.y(), r.width(), name_h), col)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.restore()
        p.save()
        p.setClipRect(r.adjusted(1, 1, -1, -1).intersected(QRectF(HEADER_W, 0, self.width(), self.height())))
        if offline and r.height() - name_h > 10:     # Media Offline: say so in the body
            p.setPen(QColor(255, 230, 225))
            fo = QFont(theme.UI_FONT)
            fo.setPixelSize(10)
            fo.setBold(True)
            p.setFont(fo)
            p.drawText(QRectF(r.x() + 4, r.y() + name_h, r.width() - 6, r.height() - name_h),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "Media Offline — file moved or deleted")
        # ảnh thu nhỏ
        if not offline and c.kind in ("video", "image") and self.assets is not None and self.assets.show_thumbs and r.height() > 30:
            pm = self.assets.thumbs.get(c.path)
            if pm is not None:
                th = r.height() - name_h - 2
                tw = th * pm.width() / max(1, pm.height())
                xs = [r.x() + 1]
                if r.width() > tw * 2.5:
                    xs.append(r.right() - tw - 1)
                p.setOpacity(0.9)
                for x in xs:
                    p.drawPixmap(QRectF(x, r.y() + name_h + 1, tw, th), pm, QRectF(pm.rect()))
                p.setOpacity(1.0)
        # nested sequence: its clips as thin bars (picture above, sound below)
        if c.kind == "nest" and r.height() > 24:
            self._paint_nest(p, c, QRectF(r.x(), r.y() + name_h + 2, r.width(), r.height() - name_h - 4))
        # dạng sóng
        if c.kind == "audio" and self.assets is not None and not offline:
            wave = (self.assets.nest_wave(self.pr, c) if c.seq_ref and hasattr(self.assets, "nest_wave")
                    else self.assets.waves.get(wave_key(c.path, c.stream)))
            if wave is None and c.path.startswith("syn:") and hasattr(self.assets, "request_generated"):
                self.assets.request_generated(c.path)
            if wave is not None and len(wave):
                self._paint_wave(p, c, wave, QRectF(r.x(), r.y() + name_h, r.width(), r.height() - name_h - 1), dirty)
        # chữ trong clip phụ đề / đồ họa
        dark_text = col.lightness() > 135
        text_col = QColor(18, 18, 18) if dark_text else QColor(244, 244, 244)
        p.setPen(text_col)
        label = c.name
        badges = []
        if c.camera:
            from .multicam import angle_number, cameras, display_order
            number = angle_number(self.pr, c)
            if number:
                tid = cameras(self.pr, c)[number - 1]
                badges.append(f"MC {display_order(self.pr, c).index(tid) + 1}")
            else:
                badges.append("MC Offline")
        if len(c.takes) > 1 and c.path in c.takes:
            badges.append(f"take {c.takes.index(c.path) + 1}/{len(c.takes)}")
        if c.hold >= 0:
            badges.append("Frame Hold")
        elif abs(c.speed - 1) > 1e-3 or c.reverse:
            badges.append(f"{'-' if c.reverse else ''}{c.speed * 100:g}%")
        if abs(c.gain) > 1e-3:
            badges.append(f"{c.gain:+g} dB")
        if c.muted:
            badges.append("muted")
        if not c.enabled:
            badges.append("disabled")
        if c.group_id:
            badges.append("group")
        if offline:
            badges.insert(0, "offline")
        txt = (" ".join(f"[{b}]" for b in badges) + " " + label).strip()
        x0 = r.x() + 4
        f = QFont(theme.UI_FONT)
        f.setPixelSize(11)
        handles = self.fade_handles(c, r, name_h)
        x_end = min(r.right(), self.width()) - 2
        if handles:
            x0 = max(x0, handles["in"].right() + 3)
        # Pin to the visible clip edge, never the edge of a partial repaint.
        # Leave a gap for the fade handle only when it occupies that corner.
        if tr.kind in ("video", "audio"):
            if handles and handles["out"].left() < x_end and handles["out"].right() > x_end - 18:
                x_end = handles["out"].left() - 2
            if x_end - max(x0, HEADER_W) >= 16:
                active = self._has_clip_fx(c)
                p.save()
                fb = QFont(f)
                fb.setItalic(True)
                fb.setWeight(QFont.Weight.DemiBold)
                p.setFont(fb)
                p.setPen(QColor(255, 255, 255, 255 if active else 92))
                p.drawText(QRectF(x_end - 16, r.top(), 16, max(12., name_h)),
                           Qt.AlignmentFlag.AlignCenter, "fx")
                p.restore()
                x_end -= 18
        if c.id in self.sync_badges:
            delta = _sync_label(self.sync_badges[c.id], self.pr.clock)
            p.setFont(f)
            width = p.fontMetrics().horizontalAdvance(delta) + 6
            room = x_end - x0
            if room >= width:
                badge = QRectF(x0, r.top() + 1, width, min(14., r.height() - 2))
                p.fillRect(badge, QColor("#fff4f4"))
                p.setPen(QColor("#bd1010"))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, delta)
                p.setPen(text_col)
                x0 += width + 3
            elif room > 0:
                p.fillRect(QRectF(x0, r.top()+2, min(4., room), name_h-3), QColor("#bd1010"))
                x0 += 6
        p.setFont(f)
        p.drawText(QRectF(x0, r.y(), max(0.0, x_end - x0), name_h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        media = self.pr.media.get(c.path)
        if media and media.markers:
            p.save()
            p.setClipRect(r, Qt.ClipOperation.IntersectClip)
            p.setPen(QColor("#202020"))
            for marker in media.markers:
                at = c.marker_time(marker["t"])
                if at is None:
                    continue
                x = r.left() + r.width() * (at - c.start) / c.duration
                p.setBrush(QColor(marker.get("color") or "#5ec75e"))
                p.drawPolygon(QPolygonF([QPointF(x+i, r.top()+j) for i,j in
                                          ((-4,1),(4,1),(4,7),(0,11),(-4,7))]))
            p.restore()
        if handles:
            # An opaque edge keeps clipped repaints independent of the label underneath.
            p.setPen(QPen(QColor(60, 60, 60), 1))
            for side, hr in handles.items():
                p.fillRect(hr, QColor(245, 245, 245, 235) if self.fade_len(c, side) > 0 else QColor(215, 215, 215, 190))
                p.drawRect(hr)
        p.setFont(self.font())
        # keyframe
        if c.keyframes and r.height() > 24:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 200))
            yk = r.bottom() - 5
            for keys in c.keyframes.values():
                for k in keys:
                    if not c.contains_key_time(k[0]):
                        continue
                    x = r.x() + k[0] * self.pps
                    p.drawPolygon(QPolygonF([QPointF(x, yk - 3.5), QPointF(x + 3.5, yk), QPointF(x, yk + 3.5),
                                             QPointF(x - 3.5, yk)]))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.restore()
        # viền
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255), 1.4) if selected else QPen(QColor(0, 0, 0, 150), 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.show_duplicates:
            for lo,hi,_,_ in self.duplicate_bars.get(c.id,()):
                p.fillRect(QRectF(self.x_of(lo),r.bottom()-4,max(1,(hi-lo)*self.pps),3),QColor("#9734d9"))
        if self.show_through and c.id in self.through_edges:
            p.fillRect(QRectF(r.left()-3,r.center().y()-2,7,4),QColor("#52f4e8"))
        he = self._hover_edge
        if he is not None and he[0] == c.id and self._drag is None:     # trim handle under the mouse: a bracket
            col_h = QColor(theme.ACCENT_2)
            left = he[1] == "l"
            x = r.left() if left else r.right() - 3
            p.fillRect(QRectF(x, r.top(), 3, r.height()), col_h)
            stub = min(8.0, max(3.0, r.width() / 3))
            xs = r.left() if left else r.right() - stub
            p.fillRect(QRectF(xs, r.top(), stub, 2), col_h)
            p.fillRect(QRectF(xs, r.bottom() - 2, stub, 2), col_h)

    # ------------------------------------------------ fade handles (top corners of a clip)
    FADE_KINDS = ("video", "audio", "image", "nest", "color", "text", "shape", "bars", "leader")

    def fade_len(self, c: Clip, side: str) -> float:
        """Seconds of fade at a clip end: audio fades for sound, the start / end transition for picture."""
        if c.kind == "audio":
            return c.audio_fade_in if side == "in" else c.audio_fade_out
        t = c.trans_in if side == "in" else c.trans_out
        return float(t["dur"]) if t else 0.0

    def set_fade(self, c: Clip, side: str, v: float):
        v = max(0.0, min(v, c.duration * 0.5 if c.kind != "audio" else c.duration))
        if v < 1.0 / self.pr.clock.fps:
            v = 0.0
        if c.kind == "audio":
            setattr(c, "audio_fade_in" if side == "in" else "audio_fade_out", round(v, 4))
            return
        key = "trans_in" if side == "in" else "trans_out"
        cur = getattr(c, key)
        if v <= 0:
            setattr(c, key, None)
        else:
            setattr(c, key, {**(cur or {"type": "cross"}), "dur": round(v, 4)})

    @staticmethod
    def _has_clip_fx(c):
        if c.effects or c.keyframes or c.has_lumetri():
            return True
        return c.kind == "audio" and bool(
            c.audio_fx or c.role or c.denoise or c.enhance or c.dehum or c.deess or c.reverb
            or c.eq or c.duck or c.rumble or c.dereverb or c.dyn_gate or c.dyn_comp or c.dyn_limit)

    def fade_handles(self, c: Clip, r: QRectF, name_h: float) -> dict:
        """{'in': rect, 'out': rect}: where the fade handles are drawn (none on a short or thin clip)."""
        if c.kind not in self.FADE_KINDS or r.width() < 4 * FADE_HANDLE + 12 or name_h < FADE_HANDLE + 3:
            return {}
        y = r.top() + (name_h - FADE_HANDLE) / 2
        xi = min(r.left() + 2 + self.fade_len(c, "in") * self.pps, r.center().x() - FADE_HANDLE - 1)
        xo = max(r.right() - 2 - FADE_HANDLE - self.fade_len(c, "out") * self.pps, r.center().x() + 1)
        return {"in": QRectF(xi, y, FADE_HANDLE, FADE_HANDLE), "out": QRectF(xo, y, FADE_HANDLE, FADE_HANDLE)}

    def fade_handle_at(self, pos):
        """(clip, 'in' | 'out') when the mouse is on a fade handle."""
        c, r, tr = self.clip_at(pos)
        if c is None:
            return None
        name_h = min(16.0, r.height() / 2) if tr.kind != "caption" else r.height()
        for side, hr in self.fade_handles(c, r, name_h).items():
            # Reserve the centre of even the shortest track for edge trims.
            if pos.y() < r.center().y()-1 and hr.adjusted(-2, -2, 2, 2).contains(pos):
                return c, side
        return None

    # ------------------------------------------------ marquee selection, gaps
    def marquee_rect(self, d) -> QRectF:
        x0, y0 = d["x0"], d["y0"]
        x1, y1 = d.get("x1", x0), d.get("y1", y0)
        return QRectF(QPointF(max(HEADER_W, min(x0, x1)), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))

    def marquee_ids(self, rect: QRectF) -> list[str]:
        out = []
        for tr, ty, h in self.rows():
            if ty + h < rect.top() or ty > rect.bottom() or self.s.track_locked(tr.id):
                continue
            out += [c.id for c in self.pr.clips_on(tr.id) if self.clip_rect(c, ty, h).intersects(rect)]
        return out

    def gap_at(self, tr: Track, t: float):
        """(start, end) of the empty space around t between two clips of a track (None past the last clip)."""
        clips = self.pr.clips_on(tr.id)
        a = max((c.end for c in clips if c.end <= t + 1e-6), default=0.0)
        b = min((c.start for c in clips if c.start >= t - 1e-6), default=None)
        if b is None or b - a < 1e-4:
            return None
        return a, b

    def set_gap(self, g):
        if g != self.gap_sel:
            self.gap_sel = g
            self.update()

    def delete_gap(self) -> bool:
        """Delete on a selected gap: the clips after it move back to the end of the clip before (ripple)."""
        g = self.gap_sel
        if g is None or self.pr.track(g[0]) is None:
            return False
        self.gap_sel = None
        self.s.close_gap_at(g[0], (g[1] + g[2]) / 2)
        self.update()
        return True

    def close_waves(self):
        if self.wave_cache is not None:
            self.wave_cache.close()
            self.wave_cache = None

    def _paint_wave(self, p, c, wave, wr: QRectF, dirty=None):
        x0 = max(wr.left(), HEADER_W)
        x1 = min(wr.right(), self.width())
        if (x1-x0 >= 32 and wr.height() >= 6 and isinstance(wave, np.ndarray)
                and getattr(self.window(), "gpu_preview_enabled", False)):
            from .gpu_preview import requested
            if requested():
                if self.wave_cache is None:
                    from .gpu_waveform import WaveCache
                    self.wave_cache = WaveCache(self)
                volume = 1. if c.animated("volume") else min(4., c.volume)
                offset = (c.in_point+(int(x0)-wr.left())/self.pps*c.speed)*WAVE_RATE
                image = self.wave_cache.image(wave, int(x1)-int(x0), round(wr.height()),
                                              offset, c.speed*WAVE_RATE/self.pps, volume, WAVE_FLOOR_DB)
                if image is not None:
                    p.drawImage(QPointF(int(x0), wr.top()), image)
                    return
        # The playhead damages two narrow strips. Include adjacent samples to
        # preserve line joins, keeping the original source-time origin.
        if dirty is not None:
            if wr.bottom() < dirty.top() or wr.top() > dirty.bottom():
                return
            x0 = max(x0, dirty.left()-3)
            x1 = min(x1, dirty.right()+4)
        if int(x1) <= int(x0) or wr.height() < 6:
            return
        xs = np.arange(int(x0), int(x1), 1, dtype=np.float64)
        edges_x = np.append(xs, xs[-1] + 1)
        src = c.in_point + (edges_x - wr.left()) / self.pps * c.speed
        cols = peak_columns(wave, np.floor(src * WAVE_RATE))
        vol = c.volume if not c.animated("volume") else 1.0
        amp = wave_display(cols * min(4.0, vol)) * (wr.height() / 2 - 1)
        mid = wr.center().y()
        green = QColor("#155638")
        p.setPen(QPen(green, 1))
        p.drawLine(QPointF(x0, mid), QPointF(x1, mid))
        path = QPainterPath()
        path.moveTo(xs[0], mid)
        for x, a in zip(xs, amp):
            path.lineTo(x, mid - a)
        for x, a in zip(xs[::-1], amp[::-1]):
            path.lineTo(x, mid + a)
        path.closeSubpath()
        p.fillPath(path, QBrush(green))

    # ------------------------------------------------ hút cạnh
    def _ruler_time(self, event):
        t = self.t_of(event.position().x())
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            t = self._snap(t)
        # Keep the edit point on the displayed frame, even at fractional zoom.
        clock = self.pr.clock
        return clock.frame(t) / clock.fps

    def _snap(self, t, ignore=()):
        if not self.s.snapping:
            return t
        cands = [0.0, self.s.playhead] + [m["t"] for m in self.pr.markers]
        for c in self.pr.clips:
            if c.id not in ignore:
                cands += [c.start, c.end]
        best, bd = t, SNAP_PX / self.pps
        for x in cands:
            if abs(x - t) < bd:
                best, bd = x, abs(x - t)
        return best

    # ------------------------------------------------ chuột
    def _edge_at(self, c, r, pos):
        """Trim handle under the mouse: "l" (In), "r" (Out) or None (body). A clip too narrow on screen for
        two full handles (zoomed out) still has them: its outer thirds, and the few pixels just outside."""
        x = pos.x()
        if x < r.left():
            return "l"
        if x > r.right():
            return "r"
        zone = EDGE_PX if r.width() >= EDGE_PX * 2.5 else r.width() / 3
        if x - r.left() < zone:
            return "l"
        if r.right() - x < zone:
            return "r"
        return None

    def mousePressEvent(self, e):
        if self.pr.no_seq:
            return
        pos = e.position()
        tool = self.s.tool
        if e.button() == Qt.MouseButton.MiddleButton or tool == "hand":
            self._drag = {"mode": "pan", "x0": pos.x(), "off0": self.offset}
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.trim_monitor and self.trim_monitor.active:
            if pos.x() >= HEADER_W and pos.y() >= self.ruler_y() + RULER_H:
                if self.trim_monitor.timeline_press(pos, e.modifiers()):
                    return
            else:
                self.trim_monitor.leave()
        self.pressed.emit()
        win = self.window()
        on_ruler = pos.y() < self.ruler_y() + RULER_H and pos.x() >= HEADER_W
        if getattr(win, "playing", False) and pos.x() >= HEADER_W:
            win.stop()                       # clicking while playing pauses (on the ruler: and jumps there)
        if self.gap_sel is not None:
            self.set_gap(None)
        if not on_ruler and tool == "select" and (hit := self.transitions.hit(pos)):
            self.transitions.press(hit, pos)
            return
        if not on_ruler:
            self.transitions.select(None)
        if on_ruler:
            self._drag = {"mode": "playhead"}
            self.s.set_playhead(self._ruler_time(e))
            return
        if pos.x() < HEADER_W and self.in_mix_row(pos) and self._track_edge(pos) is None:
            if self.mix_value_rect().adjusted(-6, -4, 6, 4).contains(pos):
                if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                    self.s.set_master_volume(0.0)          # Alt+click: back to 0 dB
                    return
                self._drag = {"mode": "mix_vol", "x0": pos.x(), "y0": pos.y(), "v0": self.pr.master_volume,
                              "moved": False}
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            return
        if pos.x() < HEADER_W:
            edge_tr = self._track_edge(pos)
            if edge_tr is not None:
                self._drag = {"mode": "track_h", "tr": edge_tr.id, "y0": pos.y(), "h0": track_h(edge_tr)}
                return
            self._header_click(pos, e.modifiers())
            return
        if tool in ("select", "pen") and (self._mix_press(pos, e.modifiers()) or self._auto_press(pos, e.modifiers())):
            return
        if tool == "zoom":
            if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.set_zoom(self.pps / 2)
            else:
                self._drag = {"mode": "zoomrect", "x0": pos.x()}
            return
        if tool == "track_fwd":
            self._track_select_forward(pos, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        fh = self.fade_handle_at(pos) if tool in SELECT_LIKE else None
        if fh is not None and not self.s.track_locked(fh[0].track_id):
            fc, side = fh
            self._drag = {"mode": "fade", "clip": fc.id, "side": side, "x0": pos.x(),
                          "v0": self.fade_len(fc, side), "moved": False}
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            return
        if tool == "razor":
            cut = self._razor_cut(pos, e.modifiers())
            if cut:
                self.s.razor(*cut)
            self._update_cursor(pos, e.modifiers())
            return
        c, r, tr = self.clip_at(pos)
        if c is None:
            # Empty space: drag a rectangle to select clips (the playhead moves only on the time ruler);
            # a click selects the gap under it (Delete closes it).
            shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if not shift:
                self.s.select([])
            self._drag = {"mode": "marquee", "x0": pos.x(), "y0": pos.y(), "moved": False,
                          "base": list(self.s.selected) if shift else [], "tr": tr.id if tr else None}
            return
        if self.s.track_locked(c.track_id):
            return
        alt = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        t = self.t_of(pos.x())
        edge = self._edge_at(c, r, pos)
        # Decide on release. Ctrl-drag still inserts the original drag group.
        toggle = (tool == "select" and not shift and not alt
                  and bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
        before = list(self.s.selected) if toggle else None
        was_selected = c.id in self.s.selected and len(self.s.selected) > len(self.pr.linked(c))
        if tool == "select" and shift and c.id in self.s.selected:
            remove = {c.id}
            if not alt:
                if self.s.linked_selection:
                    remove.update(x.id for x in self.pr.linked(c))
                if c.group_id:
                    remove.update(x.id for x in self.pr.clips if x.group_id == c.group_id)
            self.s.select([i for i in self.s.selected if i not in remove], linked=False, grouped=False)
            return
        # Alt on a clip already selected keeps the selection, so Alt+drag duplicates all of it (Premiere);
        # a plain Alt+click still ends up selecting that one side (handled on release)
        keep = alt and not shift and c.id in self.s.selected
        if (c.id not in self.s.selected or shift or alt) and not keep:
            self.s.select([c.id], add=shift, linked=self.s.linked_selection and not alt, grouped=not alt)
        group = [clip for clip in self.s.selected_clips() if not self.s.track_locked(clip.track_id)]
        d = {"x0": pos.x(), "y0": pos.y(), "clip": c.id, "moved": False,
             "ids": [x.id for x in group], "edge": edge}
        if tool in SELECT_LIKE:
            d["mode"] = "trim" if edge else "move"
        elif tool == "ripple":
            d["mode"] = "ripple" if edge else "move"
        elif tool == "rolling":
            d["mode"] = "rolling" if edge else "move"
        elif tool == "rate":
            d["mode"] = "rate" if edge else "move"
        elif tool == "slip":
            d["mode"] = "slip"
        elif tool == "slide":
            d["mode"] = "slide"
        else:
            d["mode"] = "move"
        if d["mode"] == "rolling":
            prev, nxt = self.pr.neighbors(c)
            other = prev if edge == "l" else nxt
            if other is None:
                d["mode"] = "trim"
            else:
                d["pair"] = (other.id, c.id) if edge == "l" else (c.id, other.id)
        # Move changes only start and track. Trim and ripple can edit neighbours.
        d["orig"] = ({x.id: copy.copy(x) for x in group} if d["mode"] == "move"
                     else {x.id: clone(x) for x in self.pr.clips})
        d["was_selected"] = was_selected and not shift
        d["alt_click"] = keep
        d["toggle_from"] = before
        if d["mode"] in ("trim", "ripple", "rate"):
            # các clip liên kết có cùng cạnh sẽ cắt theo
            et = c.start if edge == "l" else c.end
            d["ids"] = [x.id for x in (self.pr.linked(c) if self.s.linked_selection and not alt else [c])
                        if not self.s.track_locked(x.track_id) and abs((x.start if edge == "l" else x.end) - et) < 1e-3]
        self._drag = d

    def track_select_forward_ids(self, t, track_id=None):
        """Clips under or after time t (on one track, or on every track), skipping locked tracks."""
        return [c.id for c in self.pr.clips
                if c.end > t + 1e-6 and not self.s.track_locked(c.track_id)
                and (track_id is None or c.track_id == track_id)]

    def _track_select_forward(self, pos, one_track):
        t = self.t_of(pos.x())
        tr, _, _ = self.track_at(pos.y())
        if one_track and tr is None:
            return
        c, _, _ = self.clip_at(pos)
        # start from the clicked clip's own start, so the clip under the cursor is included whole
        ids = self.track_select_forward_ids(min(t, c.start) if c is not None else t,
                                            tr.id if one_track else None)
        self.s.select(ids, linked=False)
        if not ids:
            return
        grab = c if c is not None and c.id in ids else self.pr.clip(min(ids, key=lambda i: self.pr.clip(i).start))
        self._drag = {"mode": "move", "x0": pos.x(), "y0": pos.y(), "clip": grab.id, "moved": False,
                      "orig": {x.id: copy.copy(x) for x in self.pr.clips_by_ids(ids)}, "ids": ids, "edge": None,
                      "was_selected": False, "same_track": True}

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and (
                self.transitions.current() or self._auto_sel or (self.gap_sel is not None and not self.s.selected)):
            e.accept()               # Delete removes the selected automation points / gap, not the clips
            return True
        if e.type() == QEvent.Type.ToolTip:
            pos = QPointF(e.pos())
            if hit := self.transitions.hit(pos):
                cid, side = hit[0]
                QToolTip.showText(e.globalPos(), self.transitions.describe(self.pr.clip(cid), side), self)
                return True
            if pos.x() < HEADER_W and self.in_mix_row(pos):
                on = self.mix_value_rect().adjusted(-6, -4, 6, 4).contains(pos)
                QToolTip.showText(e.globalPos(), "Mix volume (dB) — drag to change, click to type, Alt+click resets, "
                                  "mouse wheel ±0.5 dB" if on else "Mix — the sequence's master track", self)
                return True
            if pos.x() >= HEADER_W and RULER_H - 5 <= pos.y() < RULER_H:
                t = self.t_of(pos.x())
                for a, b, level in self.render_bars():
                    if a <= t < b:
                        label = ("Rendered", "Unrendered", "Unrendered • May drop frames")[level]
                        clock = self.pr.clock
                        QToolTip.showText(e.globalPos(), f"{label}    {clock.show(a)} – {clock.show(b)}"
                                          f"    Duration {clock.show(b-a, duration=True)}", self)
                        return True
            if self.in_mix_row(pos):
                QToolTip.showText(e.globalPos(), "Mix volume keyframes — Ctrl+click or the Pen tool adds a point, "
                                  "drag moves, Delete / Alt+click removes", self)
                return True
            tr, ty, h = self.track_at(pos.y()) if pos.x() < HEADER_W else (None, 0, 0)
            if tr is not None:
                for key, rect, on in self._header_buttons(tr, ty, h):
                    if rect.contains(pos):
                        tip = self.HEADER_TIPS[key].format(kind=tr.kind)
                        if key not in ("patch", "vo"):
                            tip += f"   •   Shift+click for all {tr.kind} tracks"
                        QToolTip.showText(e.globalPos(), tip, self)
                        return True
            mk = self.marker_at(pos)
            if mk is not None:
                tip = f"<b>{mk.get('name', '')}</b> — {self.pr.clock.show(mk['t'])}"
                if mk.get("comment"):
                    tip += "<br>" + mk["comment"].replace("\n", "<br>")
                QToolTip.showText(e.globalPos(), tip + "<br><i>Double-click to edit • right-click for color</i>", self)
                return True
            c, r, _ = self.clip_at(pos)
            if self.show_duplicates or self.show_through:
                if c and self.show_through and c.id in self.through_edges and pos.x()<r.left()+6:
                    QToolTip.showText(e.globalPos(),"Through Edit · Join requires scanned CFR and matching edits.",self)
                    return True
                if c and self.show_duplicates:
                    for lo,hi,a,b in self.duplicate_bars.get(c.id,()):
                        if lo<=self.t_of(pos.x())<hi:
                            QToolTip.showText(e.globalPos(),f"Duplicate source frames {a}–{b-1} · Right-click to navigate",self)
                            return True
            if c and r.contains(pos) and pos.y() >= self.ruler_y() + RULER_H:
                tip = _clip_tooltip(c, self.pr.clock, self.sync_badges.get(c.id, 0))
                QToolTip.showText(e.globalPos(), tip, self, r.toAlignedRect())
                return True
            QToolTip.hideText()
            e.ignore()
            return True
        return super().event(e)

    def _set_all(self, attr, value, only=None):
        for t in self.pr.tracks:
            setattr(t, attr, value if only is None else (t is only))
        self.s.commit()
        self.update()

    def _header_click(self, pos, mods=Qt.KeyboardModifier.NoModifier):
        tr, ty, h = self.track_at(pos.y())
        if tr is None:
            return
        for key, rect, on in self._header_buttons(tr, ty, h):
            if rect.contains(pos):
                attrs = {"target": "targeted", "sync": "sync_lock", "lock": "locked",
                         "eye": "hidden", "mute": "muted", "solo": "solo"}
                if key in attrs and mods & Qt.KeyboardModifier.ShiftModifier:
                    for row in self.pr.tracks_of(tr.kind):
                        setattr(row, attrs[key], on if key == "eye" else not on)
                    self.s.commit()
                    return
                if key == "vo":
                    vo = getattr(self.window(), "voice", None)
                    if vo is not None:
                        vo.toggle(tr.id)
                    self.update()
                    return
                if key == "patch":
                    attr = "patch_video" if tr.kind == "video" else "patch_audio"
                    setattr(self.pr, attr, "off" if on else tr.id)
                elif key == "target":
                    tr.targeted = not tr.targeted
                elif key == "sync":
                    tr.sync_lock = not tr.sync_lock
                elif key == "lock":
                    tr.locked = not tr.locked
                elif key == "eye":
                    tr.hidden = not tr.hidden
                elif key == "mute":
                    tr.muted = not tr.muted
                elif key == "solo":
                    tr.solo = not tr.solo
                self.s.commit()
                return

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.trim_monitor and self.trim_monitor.drag:
            self.trim_monitor.move_edit(pos.x())
            return
        d = self._drag
        if d is None:
            self._update_cursor(pos, e.modifiers())
            return
        if d["mode"] == "transition":
            self.transitions.move(d, e)
            return
        if d["mode"] == "mix_vol":
            from .model import MIX_MIN_DB
            delta = (pos.x() - d["x0"]) - (pos.y() - d["y0"])     # right / up = louder
            if abs(delta) >= 2 or d["moved"]:
                d["moved"] = True
                step = 0.01 if e.modifiers() & Qt.KeyboardModifier.ControlModifier else 0.1
                v0 = max(d["v0"], MIX_MIN_DB)
                self.s.set_master_volume(v0 + delta * step, commit=False)
                self.update()
            return
        if d["mode"] == "autopt":
            self._auto_move(d, pos, e.modifiers())
            return
        if d["mode"] == "pan":
            self.offset = max(0.0, d["off0"] - (pos.x() - d["x0"]) / self.pps)
            self.viewChanged.emit()
            self.update()
            return
        if d["mode"] == "track_h":
            tr = self.pr.track(d["tr"])
            if tr is not None:
                tr.height = int(max(TRACK_H_MIN, min(TRACK_H_MAX, d["h0"] + pos.y() - d["y0"])))
                if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    for other in self.pr.tracks_of(tr.kind):
                        other.height = tr.height
                d["moved"] = True
                self.update_height()
            return
        if d["mode"] == "zoomrect":
            d["x1"] = pos.x()
            self.update()
            return
        if d["mode"] == "playhead":
            t = self._ruler_time(e)
            rate = 1 if t>=self.s.playhead else -1
            self.s.set_playhead(t)
            self.scrubbed.emit(rate)
            return
        if d["mode"] == "marquee":
            if not d["moved"] and abs(pos.x() - d["x0"]) < 4 and abs(pos.y() - d["y0"]) < 4:
                return
            d["moved"] = True
            d["x1"], d["y1"] = pos.x(), pos.y()
            ids = list(dict.fromkeys(d["base"] + self.marquee_ids(self.marquee_rect(d))))
            if ids != self.s.selected:
                self.s.select(ids, linked=self.s.linked_selection, grouped=True)
            self.update()
            return
        if d["mode"] == "fade":
            c = self.pr.clip(d["clip"])
            if c is not None:
                dx = (pos.x() - d["x0"]) / self.pps
                self.set_fade(c, d["side"], d["v0"] + (dx if d["side"] == "in" else -dx))
                d["moved"] = True
                self.s.live(audio=c.kind == "audio")
                self.update()
            return
        if not d["moved"]:
            dx, dy = abs(pos.x() - d["x0"]), abs(pos.y() - d["y0"])
            if d["mode"] == "move":
                from PyQt6.QtWidgets import QApplication
                if dx + dy < QApplication.startDragDistance():
                    return
            elif dx < 3 and dy < 4:
                return
        d["moved"] = True
        self._restore(d)
        dt = (pos.x() - d["x0"]) / self.pps
        if d["mode"] in ("move", "trim", "rolling", "ripple", "slip", "slide"):
            dt = self.pr.clock.frame(dt) / self.pr.clock.fps
        if d["mode"] == "move":
            d["insert"] = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        getattr(self, "_do_" + d["mode"])(d, dt, pos)
        if self.trim_monitor and d["mode"] in ("slip", "slide"):
            self.trim_monitor.four.preview(d)
        # A long drag is a single history entry on release, even after a pause.
        self.s.changed.emit()

    def _duplicate_moved(self, d):
        """Alt+drag (Premiere): the dragged clips become new copies at the drop place and the originals go
        back where they were; links and groups among the copies are their own."""
        from .model import new_id
        pr = self.pr
        remap, ids = {}, []
        for i in d["ids"]:
            c = pr.clip(i)
            if c is None:
                continue
            dup = clone(c)
            dup.id = new_id()
            if dup.link_id:
                dup.link_id = remap.setdefault("l" + dup.link_id, new_id())
            if dup.sync_pair_id:
                dup.sync_pair_id = remap.setdefault("s" + dup.sync_pair_id, new_id())
            if dup.group_id:
                dup.group_id = remap.setdefault("g" + dup.group_id, new_id())
            c.__dict__.update(clone(d["orig"][i]).__dict__)
            pr.clips.append(dup)
            ids.append(dup.id)
        d["ids"] = ids
        d["overwrite"] = any(not pr.is_free(c.track_id, c.start, c.duration, set(ids))
                             for c in (pr.clip(i) for i in ids))
        self.s.select(ids, linked=False, grouped=False)

    def _restore(self, d):
        """Khôi phục trạng thái gốc trước khi áp dụng độ lệch mới (tránh sai số cộng dồn)."""
        for c in self.pr.clips:
            o = d["orig"].get(c.id)
            if o is not None and d.get("mode") == "move":
                c.start, c.track_id = o.start, o.track_id
            elif o is not None and c.__dict__ != o.__dict__:     # only the clips the last move changed
                c.__dict__.update(clone(o).__dict__)

    def _do_move(self, d, dt, pos):
        pr = self.pr
        grabbed = pr.clip(d["clip"])
        group = pr.clips_by_ids(d["ids"])
        ids = set(d["ids"])
        o = d["orig"][grabbed.id]
        new_start = max(0.0, o.start + dt)
        ss = self._snap(new_start, ids)
        se = self._snap(new_start + o.duration, ids)
        if ss != new_start:
            new_start = ss
        elif se != new_start + o.duration:
            new_start = se - o.duration
        delta = max(new_start - o.start, -min(d["orig"][c.id].start for c in group))
        # đổi track theo chiều dọc
        tr_now, _, _ = self.track_at(pos.y())
        src0 = pr.track(o.track_id)
        pad = self.pad_at(pos.y())
        if (tr_now is None and pad is not None and src0 is not None and src0.kind == pad
                and not d.get("same_track")):
            tr_now = self.take_temp_track(pad)     # dragged past the last track: a new one appears
        kind_tracks = None
        dv = 0
        src_tr = pr.track(o.track_id)
        if (not d.get("same_track") and tr_now is not None and src_tr is not None
                and tr_now.kind == src_tr.kind and not tr_now.locked):
            kind_tracks = [t for t in pr.tracks if t.kind == src_tr.kind]
            dv = kind_tracks.index(tr_now) - kind_tracks.index(src_tr)
        d["invalid"] = bool(tr_now and tr_now.locked and src_tr and tr_now.kind == src_tr.kind)
        for c in group:
            c.start = d["orig"][c.id].start + delta
            if dv and kind_tracks:
                ct = pr.track(c.track_id)
                if ct in kind_tracks:
                    ni = kind_tracks.index(ct) + dv
                    if 0 <= ni < len(kind_tracks) and kind_tracks[ni].accepts(c.kind) and not kind_tracks[ni].locked:
                        c.track_id = kind_tracks[ni].id
                    else:
                        d["invalid"] = True
        # Dropped over other clips: overwrite on release.
        d["overwrite"] = pr.move_overlaps(group, ids)

    def _trim_one(self, c: Clip, o: Clip, edge, dt, ignore):
        pr = self.pr
        if edge == "l":
            new_start = self._snap(max(0.0, o.start + dt), ignore)
            delta = new_start - o.start
            if c.kind in TIMED_KINDS:
                delta = max(delta, -pr.edge_room(o, "l"))
            delta = min(delta, o.duration - MIN_CLIP)
            left = max((x.end for x in pr.clips_on(c.track_id) if x.id not in ignore and x.end <= o.start + 1e-4),
                       default=0.0)
            delta = max(delta, left - o.start)
            c.start = o.start + delta
            c.duration = o.duration - delta
            c.in_point = o.edge_in_point("l", delta)
            if c.keyframes:
                self.s._shift_keys(c, -delta)
            return delta
        new_end = self._snap(o.end + dt, ignore)
        dur = max(MIN_CLIP, new_end - o.start)
        dur = min(dur, o.duration + pr.edge_room(o, "r"))
        right = min((x.start for x in pr.clips_on(c.track_id) if x.id not in ignore and x.start >= o.end - 1e-4),
                    default=float("inf"))
        dur = min(dur, right - o.start)
        c.duration = max(MIN_CLIP, dur)
        c.in_point = o.edge_in_point("r", c.duration - o.duration)
        return c.duration - o.duration

    def _do_trim(self, d, dt, pos):
        ids = set(d["ids"])
        # tính độ lệch chung nhỏ nhất để các clip liên kết cắt bằng nhau
        deltas = []
        for i in d["ids"]:
            c = self.pr.clip(i)
            deltas.append(self._trim_one(c, d["orig"][i], d["edge"], dt, ids))
            self._restore_one(d, i)
        delta = min(deltas, key=abs) if deltas else 0.0
        for i in d["ids"]:
            self._apply_trim_exact(self.pr.clip(i), d["orig"][i], d["edge"], delta)

    def _restore_one(self, d, cid):
        c = self.pr.clip(cid)
        c.__dict__.update(clone(d["orig"][cid]).__dict__)

    def _apply_trim_exact(self, c, o, edge, delta):
        if edge == "l":
            c.start = o.start + delta
            c.duration = o.duration - delta
            c.in_point = o.edge_in_point("l", delta)
            if c.keyframes:
                self.s._shift_keys(c, -delta)
        else:
            c.duration = max(MIN_CLIP, o.duration + delta)
            c.in_point = o.edge_in_point("r", c.duration - o.duration)

    def _do_ripple(self, d, dt, pos):
        pr = self.pr
        ids = set(d["ids"])
        edge = d["edge"]
        c0 = pr.clip(d["clip"])
        o0 = d["orig"][c0.id]
        # ripple: cạnh phải đổi độ dài; cạnh trái giữ vị trí, đổi in_point
        if edge == "r":
            new_dur = max(MIN_CLIP, min(o0.duration + dt, o0.duration + pr.edge_room(o0, "r")))
            delta = new_dur - o0.duration
            for i in ids:
                c, o = pr.clip(i), d["orig"][i]
                c.duration = max(MIN_CLIP, o.duration + delta)
                c.in_point = o.edge_in_point("r", c.duration - o.duration)
            pivot = o0.end
        else:
            delta_in = min(max(dt, -pr.edge_room(o0, "l") if o0.kind in TIMED_KINDS else -1e9),
                           o0.duration - MIN_CLIP)
            for i in ids:
                c, o = pr.clip(i), d["orig"][i]
                c.duration = o.duration - delta_in
                c.in_point = o.edge_in_point("l", delta_in)
                if c.keyframes:
                    self.s._shift_keys(c, -delta_in)
            delta = -delta_in
            pivot = o0.end
        for c in pr.clips:
            if c.id in ids or self.s.track_locked(c.track_id):
                continue
            o = d["orig"].get(c.id)
            if o and o.start >= pivot - 1e-4:
                c.start = max(0.0, o.start + delta)

    def _do_rolling(self, d, dt, pos):
        pr = self.pr
        a_id, b_id = d["pair"]
        a, b = pr.clip(a_id), pr.clip(b_id)
        oa, ob = d["orig"][a_id], d["orig"][b_id]
        cut = self._snap(ob.start + dt, {a_id, b_id})
        delta = cut - ob.start
        delta = max(delta, -(oa.duration - MIN_CLIP))
        delta = min(delta, ob.duration - MIN_CLIP)
        delta = min(delta, pr.max_duration(oa) - oa.duration)
        if ob.kind in TIMED_KINDS:
            delta = max(delta, -ob.in_point / ob.speed)
        a.duration = oa.duration + delta
        b.start = ob.start + delta
        b.duration = ob.duration - delta
        if b.kind in TIMED_KINDS:
            b.in_point = ob.in_point + delta * ob.speed

    def _do_rate(self, d, dt, pos):
        pr = self.pr
        for i in d["ids"]:
            c, o = pr.clip(i), d["orig"][i]
            if c.kind not in TIMED_KINDS:
                if d["edge"] == "r":
                    c.duration = max(MIN_CLIP, o.duration + dt)
                continue
            new_dur = max(MIN_CLIP, o.duration + (dt if d["edge"] == "r" else -dt))
            right = min((x.start for x in pr.clips_on(c.track_id) if x.id not in d["ids"] and x.start >= o.end - 1e-4),
                        default=float("inf"))
            if d["edge"] == "r":
                new_dur = min(new_dur, right - o.start)
            speed = o.source_duration / new_dur
            speed = max(0.1, min(10.0, speed))
            c.speed = round(speed, 4)
            c.duration = o.source_duration / c.speed
            if d["edge"] == "l":
                c.start = o.end - c.duration

    def _do_slip(self, d, dt, pos):
        pr = self.pr
        # One common offset keeps linked streams in sync at a media limit.
        clips = [pr.clip(i) for i in d["ids"] if d["orig"][i].kind in TIMED_KINDS]
        if self.s.linked_selection and any(self.s.track_locked(x.track_id)
                                           for c in clips for x in pr.linked(c)):
            return
        if not clips:
            return
        for c in clips:
            if c.hold >= 0 or c.speed <= 0:
                return
            m = pr.media.get(c.path)
            if c.kind == "nest":
                length = pr.max_duration(c, in_point=0, speed=1)
            else:
                length = m.duration if m and m.duration > 0 else c.in_point + c.source_duration
            dt = max((c.in_point + c.source_duration - length) / c.speed, min(dt, c.in_point / c.speed))
        for c in clips:
            c.in_point = max(0., c.in_point - dt * c.speed)

    def _do_slide(self, d, dt, pos):
        pr = self.pr
        middle = pr.clip(d["clip"])
        if self.s.linked_selection and any(self.s.track_locked(x.track_id) for x in pr.linked(middle)):
            return
        groups = []
        lo, hi = -middle.start, math.inf
        for c in pr.linked(middle):
            if c.id not in d["ids"]:
                continue
            prev, nxt = pr.neighbors(c)
            lo = max(lo, -c.start)
            if prev:
                lo = max(lo, MIN_CLIP - prev.duration)
                hi = min(hi, pr.max_duration(prev) - prev.duration)
            if nxt:
                hi = min(hi, nxt.duration - MIN_CLIP)
                if nxt.kind in TIMED_KINDS:
                    lo = max(lo, -nxt.in_point / nxt.speed)
            # A gap can close, but cannot turn into an overwrite.
            for other in pr.clips_on(c.track_id):
                if other is c or other is prev or other is nxt:
                    continue
                if not prev and other.end <= c.start:
                    lo = max(lo, other.end - c.start)
                if not nxt and other.start >= c.end:
                    hi = min(hi, other.start - c.end)
            groups.append((prev, c, nxt))
        if lo > 1e-6 or hi < -1e-6:
            return
        delta = max(min(lo, 0.), min(max(hi, 0.), dt))
        if not delta:
            return
        for prev, c, nxt in groups:
            c.start += delta
            if prev:
                self.s._trim_end(prev, prev.end + delta)
            if nxt:
                self.s._trim_start(nxt, nxt.start + delta)

    def mouseReleaseEvent(self, e):
        if self.trim_monitor:
            self.trim_monitor.four.restore()
        if self.trim_monitor and self.trim_monitor.drag:
            self.trim_monitor.finish()
            return
        d = self._drag
        self._drag = None
        if self.s.tool == "razor":
            self._update_cursor(e.position(), e.modifiers())
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        if self._temp_track and not (d or {}).get("invalid"):     # (invalid: dropped after the clips go back)
            self.drop_temp_track(keep=any(c.track_id == self._temp_track for c in self.pr.clips))
        if d and d["mode"] == "transition":
            self.transitions.finish(d)
            return
        if d and d["mode"] == "playhead":
            self.scrubFinished.emit()
        if not d or d["mode"] in ("pan", "playhead"):
            return
        if d["mode"] == "marquee":
            if not d["moved"]:                       # a click on empty space: select the gap there
                tr = self.pr.track(d["tr"]) if d["tr"] else None
                g = self.gap_at(tr, self.t_of(d["x0"])) if tr is not None and not tr.locked else None
                self.set_gap((tr.id, g[0], g[1]) if g else None)
            self.update()
            return
        if d["mode"] == "fade":
            if d["moved"]:
                self.s.commit()
            return
        if d["mode"] == "mix_vol":
            if d["moved"]:
                self.s.set_master_volume(self.pr.master_volume, commit=True)
            else:
                self.start_mix_edit()                        # a click types the value
            return
        if d["mode"] == "zoomrect":
            x1 = e.position().x()
            if abs(x1 - d["x0"]) < 5:
                self.set_zoom(self.pps * 2)
            else:
                a, b = sorted((max(HEADER_W, d["x0"]), max(HEADER_W, x1)))
                t0, t1 = self.t_of(a), self.t_of(b)
                self.pps = self.bounded_zoom((self.width() - HEADER_W) / max(1e-3, t1 - t0))
                self.offset = max(0.0, t0)
                self.viewChanged.emit()
            self.update()
            return
        if d["mode"] in ("track_h", "autopt"):
            if d.get("moved"):
                self.s.commit()
            return
        if not d["moved"]:
            if d.get("toggle_from") is not None:
                before = d["toggle_from"]
                group = self.s.selection_ids([d["clip"]])
                if d["clip"] in before:
                    ids = [i for i in before if i not in group]
                else:
                    ids = before + group
                self.s.select(ids, linked=False, grouped=False)
                return
            if d.get("alt_click"):
                self.s.select([d["clip"]], linked=False, grouped=False)
                return
            if d.get("was_selected"):
                alt = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
                self.s.select([d["clip"]], linked=self.s.linked_selection and not alt, grouped=not alt)
            return
        if d.get("invalid"):
            self._restore(d)
            self.drop_temp_track()
            self.s.message.emit("Cannot move clips to locked or unavailable tracks.", 2500)
            self.s.changed.emit()
            return
        if d["mode"] == "move" and e.modifiers() & Qt.KeyboardModifier.AltModifier:
            # A snapped-back Alt drag must not replace the originals with copies.
            if all(c.track_id == d["orig"][c.id].track_id
                   and abs(c.start - d["orig"][c.id].start) < 1e-9
                   for c in (self.pr.clip(i) for i in d["ids"])):
                self._restore(d)
                self.s.changed.emit()
                return
            self._duplicate_moved(d)
        if d["mode"] == "move" and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            ids = set(d["ids"])
            clips = [c for c in self.pr.clips if c.id in ids]
            if clips and any(c.start != d["orig"][c.id].start or c.track_id != d["orig"][c.id].track_id
                             for c in clips):
                start = min(c.start for c in clips)
                self.s.ripple_insert_space(start, max(c.end for c in clips) - start,
                                           {c.track_id for c in clips}, ignore=ids)
                self.s.structure()
                return
        if d.get("mode") == "move" and d.get("overwrite"):
            ids = set(d["ids"])
            for c in [self.pr.clip(i) for i in d["ids"]]:
                if c is not None:
                    self.s.clear_range(c.track_id, c.start, c.end, ignore=ids)
            self.s.message.emit("Overwrote the clips under the moved clip.", 2500)
            self.s.structure()
            return
        self.s.commit()

    def _track_edge(self, pos):
        """Track whose bottom border (in the header) is under the mouse: drag it to resize the track."""
        if pos.x() >= HEADER_W:
            return None
        for tr, ty, h in self.rows():
            if abs(pos.y() - (ty + h)) <= 3:
                return tr
        return None

    def toggle_track_size(self, tr):
        """Expand / collapse a track (double-click its header)."""
        base = TRACK_H[tr.kind]
        tr.height = 0 if track_h(tr) > base else min(TRACK_H_MAX, base * 2)
        self.update_height()
        self.s.commit()

    def mouseDoubleClickEvent(self, e):
        if self.pr.no_seq:
            return
        pos = e.position()
        if pos.x() < HEADER_W and self.in_mix_row(pos):
            return
        if pos.x() < HEADER_W and pos.y() >= self.ruler_y() + RULER_H:
            tr, ty, h = self.track_at(pos.y())
            if tr is not None and e.button() == Qt.MouseButton.LeftButton:
                if any(rect.contains(pos) for _, rect, _ in self._header_buttons(tr, ty, h)):
                    self._header_click(pos, e.modifiers())
                else:
                    self.toggle_track_size(tr)
            return
        mk = self.marker_at(pos)
        if mk is not None:
            self._drag = None
            self.edit_marker(mk)
            return
        if self.s.tool == "select" and (hit := self.transitions.hit(pos)):
            self._drag = None
            self.transitions.select(hit[0])
            self.transitions.duration()
            return
        c, r, tr = self.clip_at(e.position())
        if c is not None:
            if self.trim_monitor and tr.kind == "video" and self.s.tool in ("select", "rolling", "ripple"):
                edge = self._edge_at(c, r, pos)
                prev, nxt = self.pr.neighbors(c)
                pair = (prev, c) if edge == "l" else (c, nxt) if edge == "r" else None
                if pair and all(pair):
                    self._drag = None
                    self.trim_monitor.enter(*pair)
                    return
            self.clipDoubleClicked.emit(c.id)
        elif e.position().y() < self.ruler_y() + RULER_H:
            self.zoom_fit()

    def _damage_hover(self, key):
        """Invalidate one trim bracket or fade block in timeline coordinates."""
        if key is None:
            return
        cid, side = key
        clip = self.pr.clip(cid)
        if clip is not None:
            for track, ty, h in self.rows():
                if track.id != clip.track_id:
                    continue
                if side in ("l", "r"):
                    # The bracket has an eight-pixel stub, even at high zoom.
                    r = self.clip_rect(clip, ty, h)
                    x = r.left() if side == "l" else r.right()
                    area = QRectF(x - 8, ty, 16, h)
                else:
                    area = self.transitions.block(clip, side, ty, h)
                if area is not None:
                    self.update(area.toAlignedRect().adjusted(-2, -2, 2, 2))
                    return
                break
        # The old row or transition may have disappeared during an edit.
        self.update()

    def _set_hover_edge(self, he):
        if he != self._hover_edge:
            old, self._hover_edge = self._hover_edge, he
            self._damage_hover(old)
            self._damage_hover(he)

    def _set_hover_transition(self, key):
        if key != self.transitions.hover:
            old, self.transitions.hover = self.transitions.hover, key
            self._damage_hover(old)
            self._damage_hover(key)

    def _razor_cut(self, pos, modifiers):
        """Resolve the same snapped edit for hover and click, including linked audio."""
        if self.pr.no_seq:
            return None
        clip, rect, _ = self.clip_at(pos)
        if not clip or not rect.contains(pos) or self.s.track_locked(clip.track_id):
            return None
        t = self._snap(self.t_of(pos.x()))
        if not clip.start + MIN_CLIP <= t <= clip.end - MIN_CLIP:
            return None
        linked = self.s.linked_selection and not modifiers & Qt.KeyboardModifier.AltModifier
        if not linked or not clip.link_id:
            return t, [clip]

        # Link can group unrelated media and resets the sync badge. Compare the
        # actual source time at this cut, so trimming a synced clip still works.
        source_time = clip.src_time(t)
        clock = self.pr.clock
        targets = [clip]
        for other in self.pr.linked(clip):
            if other is clip or self.s.track_locked(other.track_id):
                continue
            if not other.start + MIN_CLIP <= t <= other.end - MIN_CLIP:
                continue
            if self._same_razor_source(clip, other) and clock.frame(other.src_time(t) - source_time) == 0:
                targets.append(other)
        return t, targets

    @staticmethod
    def _same_razor_source(a, b):
        if a.seq_ref or b.seq_ref:
            return a.seq_ref == b.seq_ref
        if a.syn_ref or b.syn_ref:
            return a.syn_ref == b.syn_ref
        return bool(a.path and b.path) and (
            a.path == b.path or os.path.normcase(os.path.normpath(a.path)) == os.path.normcase(os.path.normpath(b.path))
        )

    def _set_razor_guide(self, cut):
        guide = (round(self.x_of(cut[0])), {c.track_id for c in cut[1]}) if cut else None
        if guide != self._razor_guide:
            for item in (self._razor_guide, guide):
                if item:
                    self.update(item[0] - 2, 0, 5, self.height())
            self._razor_guide = guide

    def _refresh_razor(self):
        if self._hover_pos is not None and not self._drag and (
                self.s.tool == "razor" or self._razor_active):
            from PyQt6.QtWidgets import QApplication
            self._update_cursor(self._hover_pos, QApplication.keyboardModifiers())

    def leaveEvent(self, e):
        self._hover_pos = None
        if self._razor_active:
            self.unsetCursor()
            self._razor_active = False
        self._set_razor_guide(None)
        if self._hover_button:
            self._hover_button = None
            self.update(0, 0, HEADER_W, self.height())
        self._set_hover_transition(None)
        self._set_hover_edge(None)
        super().leaveEvent(e)

    def _update_cursor(self, pos, modifiers=Qt.KeyboardModifier.NoModifier):
        self._hover_pos = pos
        razor = self.s.tool == "razor" and pos.x() >= HEADER_W and pos.y() >= self.ruler_y() + RULER_H
        self._razor_active = razor
        cut = self._razor_cut(pos, modifiers) if razor else None
        self._set_razor_guide(cut)
        button = None
        if pos.x() < HEADER_W and pos.y() >= self.ruler_y() + RULER_H:
            tr, ty, h = self.track_at(pos.y())
            if tr:
                button = next(((tr.id, k) for k, r, _ in self._header_buttons(tr, ty, h) if r.contains(pos)), None)
        if button != self._hover_button:
            self._hover_button = button
            self.update(0, 0, HEADER_W, self.height())
        hit = self.transitions.hit(pos) if self.s.tool == "select" else None
        self._set_hover_transition(hit and hit[0])
        if razor:
            self._set_hover_edge(None)
            self.setCursor(tool_cursor("razor" if cut else "razor_blocked"))
            return
        if hit or button:
            self._set_hover_edge(None)
            self.setCursor(Qt.CursorShape.PointingHandCursor if button else
                           Qt.CursorShape.SizeAllCursor if hit[1] == "body" else Qt.CursorShape.SizeHorCursor)
            return
        if self._track_edge(pos) is None and self.clip_at(pos)[0] is None:
            self._set_hover_edge(None)
        if self._track_edge(pos) is not None:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            return
        if pos.x() < HEADER_W and self.in_mix_row(pos):
            on = self.mix_value_rect().adjusted(-6, -4, 6, 4).contains(pos)
            self.setCursor(Qt.CursorShape.SizeHorCursor if on else Qt.CursorShape.ArrowCursor)
            return
        tool = self.s.tool
        if tool == "hand":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if tool in ("zoom", "track_fwd") and pos.x() >= HEADER_W:
            self.setCursor(tool_cursor(tool))
            return
        if tool in SELECT_LIKE and self.fade_handle_at(pos) is not None:
            self._set_hover_edge(None)
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            return
        c, r, tr = self.clip_at(pos)
        if c is None:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        edge = self._edge_at(c, r, pos)
        self._set_hover_edge((c.id, edge) if edge and tool not in ("razor", "slip", "slide") else None)
        if tool in ("slip", "slide"):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif edge:
            self.setCursor(Qt.CursorShape.SplitHCursor if tool == "rolling" else Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy and e.position().x() < HEADER_W and e.modifiers() & Qt.KeyboardModifier.AltModifier:
            tr, _, _ = self.track_at(e.position().y())
            if tr:
                rows = self.pr.tracks_of(tr.kind) if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else [tr]
                for row in rows:
                    row.height = max(TRACK_H_MIN, min(TRACK_H_MAX, track_h(row) + (8 if dy > 0 else -8)))
                self.update_height()
                self.s.commit()
                e.accept()
                return
        if e.position().x() < HEADER_W and self.in_mix_row(e.position()):
            from .model import MIX_MIN_DB
            if dy:
                self.s.set_master_volume(max(self.pr.master_volume, MIX_MIN_DB) + (0.5 if dy > 0 else -0.5))
                self.update()
            e.accept()
            return
        if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            self.set_zoom(self.pps * (1.2 if dy > 0 else 1 / 1.2))
        else:
            dx = e.angleDelta().x() or dy
            self.offset = max(0.0, self.offset - dx / 120 * 90 / self.pps)
            self.viewChanged.emit()
            self.update()
        e.accept()

    # ------------------------------------------------ menu chuột phải
    # ------------------------------------------------ markers on the ruler
    def marker_at(self, pos):
        """The marker under a ruler position (within 6 px), else None."""
        if pos.y() >= self.ruler_y() + RULER_H or pos.x() < HEADER_W:
            return None
        best = min(self.pr.markers, key=lambda m: abs(self.x_of(m["t"]) - pos.x()), default=None)
        return best if best is not None and abs(self.x_of(best["t"]) - pos.x()) <= 6 else None

    def edit_marker(self, mk, clock=None) -> bool:
        from .panels.info_panels import MarkerDialog
        dlg = MarkerDialog(mk, clock or self.pr.clock, self)
        hook = getattr(self, "_dialog_hook", None)     # tests fill the dialog instead of exec()
        if hook is not None:
            ok = bool(hook(dlg))
        else:
            ok = dlg.exec() == 1
        if ok and dlg.apply():
            self.s.commit()
            return True
        return False

    def set_marker_color(self, mk, col):
        if mk.get("color") != col:
            mk["color"] = col
            self.s.commit()

    def delete_marker(self, mk):
        if mk in self.pr.markers:
            self.pr.markers.remove(mk)
            self.s.commit()

    def marker_menu(self, mk) -> QMenu:
        from .model import MARKER_COLORS
        from .panels.info_panels import _swatch
        m = QMenu(self)
        m.addAction("Edit Marker…", lambda: self.edit_marker(mk))
        cm = m.addMenu("Marker Color")
        for name, col in MARKER_COLORS.items():
            a = cm.addAction(_swatch(col), name, lambda col=col: self.set_marker_color(mk, col))
            a.setCheckable(True)
            a.setChecked(mk.get("color", "").lower() == col.lower())
        m.addSeparator()
        m.addAction("Go to Marker", lambda: self.s.set_playhead(mk["t"]))
        m.addAction("Clear Marker", lambda: self.delete_marker(mk))
        return m

    def contextMenuEvent(self, e):
        if self.pr.no_seq:
            return
        pos = QPointF(e.pos())
        if hit := self.transitions.hit(pos):
            self.transitions.select(hit[0])
            self._last_menu = self.transitions.menu()
            self._last_menu.exec(e.globalPos())
            return
        mk = self.marker_at(pos)
        if mk is not None:
            self.marker_menu(mk).exec(e.globalPos())
            return
        m = QMenu(self)
        if pos.x() < HEADER_W and self.in_mix_row(pos):
            m.addAction("Set Mix Volume…", self.start_mix_edit)
            m.addAction("Reset Mix Volume (0.0 dB)", lambda: self.s.set_master_volume(0.0))
            m.addSeparator()
            m.addAction("Open Audio Track Mixer", lambda: self.window().show_panel("mixer")
                        if hasattr(self.window(), "show_panel") else None)
            self._last_menu = m
            m.exec(e.globalPos())
            return
        if pos.x() < HEADER_W:
            tr, _, _ = self.track_at(pos.y())
            if tr is None:
                return
            m.addAction("Rename Track…", lambda: self._rename_track(tr))
            if tr.kind == "audio":
                from .vo_cleanup_dialog import open_cleanup
                m.addAction("Voice-over Record Settings…", self._vo_settings)
                m.addAction("Voice Over Cleanup…", lambda: open_cleanup(self, tr.id)).setEnabled(not tr.locked)
                sk = m.addMenu("Show Track Keyframes")
                cur = self.s.auto_view.get(tr.id, "")
                from .sound import FX_COMMANDS, TRACK_FX
                lanes = [("", "None"), ("volume", "Track Volume"), ("pan", "Track Panner")]
                lanes += [(f"fx:{e_['id']}", f"{TRACK_FX[e_['type']][0]}: {TRACK_FX[e_['type']][1]}")
                          for e_ in tr.effects or [] if e_.get("type") in FX_COMMANDS]
                for key, name in lanes:
                    a = sk.addAction(name, lambda k=key: self.set_auto_view(tr, k))
                    a.setCheckable(True)
                    a.setChecked(cur == key)
            m.addSeparator()
            m.addAction("Target This Track Only", lambda: self._set_all("targeted", True, only=tr))
            m.addAction("Target All Tracks", lambda: self._set_all("targeted", True))
            m.addAction("Sync Lock All Tracks", lambda: self._set_all("sync_lock", True))
            m.addAction("Sync Lock Off on All Tracks", lambda: self._set_all("sync_lock", False))
            m.addSeparator()
            m.addAction("Add Video Track", lambda: self.window().add_track("video"))
            m.addAction("Add Audio Track", lambda: self.window().add_track("audio"))
            if not any(c.track_id == tr.id for c in self.pr.clips) and len(self.pr.tracks_of(tr.kind)) > 1:
                m.addAction("Delete Track", lambda: self._delete_track(tr))
            m.exec(e.globalPos())
            return
        c, r, tr = self.clip_at(pos)
        if c is None:
            if tr is not None:
                t = self.t_of(pos.x())
                m.addAction("Ripple Delete Gap", lambda: self.s.close_gap_at(tr.id, t))
                m.addAction("Paste (Ctrl+V)", self.s.paste)
                m.exec(e.globalPos())
            return
        if c.id not in self.s.selected:
            self.s.select([c.id])
        win = self.window()
        it = self.pr.synthetic(c.syn_ref) if c.syn_ref else None
        if it is not None and it["type"] == "color":           # the item's own edits first
            m.addAction("Edit Color…", lambda: win.edit_synthetic(it["id"]))
        elif it is not None and it["type"] == "leader":
            m.addAction("Counting Leader Setup…", lambda: win.edit_synthetic(it["id"]))
        elif c.kind in ("text", "shape"):
            m.addAction("Edit in Graphics Panel", lambda: self.clipDoubleClicked.emit(c.id))
        if c.kind in ("video", "audio", "image") and self.s.is_offline(c.path):
            m.addAction("Link Media…", lambda: win.link_media([c.path]))
        if m.actions():
            m.addSeparator()
        # Premiere's clip menu order: edit, enable / link / nest, label, speed, audio, video options, media, info
        media = c.kind in ("video", "audio", "image") and c.path in self.pr.media
        from . import through,avsync
        if c.link_id and c.kind in ("audio","video"):
            modes=["Set Sync Point"]
            if c.id in self.sync_badges:
                modes.extend(("Move Into Sync","Slip Into Sync"))
            for mode in modes:
                m.addAction(mode,lambda checked=False,k=mode: avsync.command(self,c,k))
        if self.show_duplicates:
            target=through.other(self.pr,c,self.t_of(pos.x()))
            if target:
                m.addAction("Go to Duplicate Frame", lambda: (self.s.select([target[0].id]),self.s.set_playhead(target[1])))
        if c.kind in ("video","audio"):
            pair=next(((a,c) for a in self.pr.clips if through.continuous(a,c)),None)
            if not pair:
                pair=next(((c,b) for b in self.pr.clips if through.continuous(c,b)),None)
            if pair:
                left,right=pair
                action=m.addAction("Join Through Edits",lambda: through.join(self.s,left.id,right.id))
                action.setEnabled(bool(through.plan(self.s,left,right)))
                action.setToolTip("Scan Frame Timing in Properties first. Only matching 1× CFR edits can be joined.")
        m.addAction("Cut (Ctrl+X)", self.s.cut_selection)
        m.addAction("Copy (Ctrl+C)", self.s.copy_selection)
        m.addAction("Paste Attributes (Ctrl+Alt+V)", self.s.paste_attributes)
        m.addAction("Remove Attributes…", lambda: win.remove_attributes_dialog())
        m.addAction("Clear (Delete)", lambda: self.s.delete())
        m.addAction("Ripple Delete (Shift+Delete)", lambda: self.s.delete(ripple=True))
        m.addSeparator()
        if media and not self.s.is_offline(c.path):
            m.addAction("Edit Original", lambda: win.edit_original(c.path))
            m.addSeparator()
        en = m.addAction("Enable")
        en.setCheckable(True)
        en.setChecked(c.enabled)
        en.triggered.connect(lambda: self.s.toggle_enabled())
        if c.link_id:
            m.addAction("Unlink", self.s.unlink_selected)
        elif len(self.s.selected) > 1:
            m.addAction("Link", self.s.link_selected)
        if c.group_id:
            m.addAction("Ungroup (Ctrl+Shift+G)", self.s.ungroup_selected)
        elif len(self.s.selected) > 1:
            m.addAction("Group (Ctrl+G)", self.s.group_selected)
        m.addAction("Nest…", lambda: win.nest())
        if c.kind == "nest":
            if c.camera:
                from .multicam import cameras, switch, display_order, angle_number, camera_name
                angles = m.addMenu("Multi-Camera")
                ids = cameras(self.pr, c)
                for slot, tid in enumerate(display_order(self.pr, c), 1):
                    i = ids.index(tid) + 1
                    name = camera_name(self.pr, c, tid, i)
                    a = angles.addAction(f"{slot}   {name}", lambda checked=False,n=i:switch(self.s,c,n))
                    a.setCheckable(True)
                    a.setChecked(i == angle_number(self.pr, c))
            m.addAction("Un-nest", lambda: self.s.unnest(c))
        m.addAction("Make Subsequence (Shift+U)", lambda: self.s.make_subsequence())
        m.addSeparator()
        lm = m.addMenu("Label")
        for name, col in theme.LABELS.items():
            a = lm.addAction(theme.swatch(col), name, lambda n=name: self.s.set_label(n))
            a.setCheckable(True)
            a.setChecked(c.color_label == name)
        lm.addSeparator()
        lm.addAction("None (color by kind)", lambda: self.s.set_label(""))
        m.addSeparator()
        m.addAction("Speed / Duration… (Ctrl+R)", self.requestSpeedDialog.emit)
        if c.kind == "video":
            from .clip_tools import sync_dialog
            m.addAction("Synchronize…", lambda: sync_dialog(win))
            m.addAction("Scene Edit Detection…", lambda: win.scene_detection_dialog())
        m.addSeparator()
        if c.kind in ("video", "audio"):
            m.addAction("Audio Gain… (G)", lambda: win.audio_gain_dialog())
            a = m.addAction("Mute / Unmute Clip")
            a.triggered.connect(lambda: self._toggle_mute())
        if len(c.takes) > 1:
            tk = m.addMenu("Takes")
            for i, p in enumerate(c.takes):
                a = tk.addAction(f"Take {i + 1} — {os.path.basename(p)}", lambda i=i, cid=c.id: self.s.set_take(cid, i))
                a.setCheckable(True)
                a.setChecked(p == c.path)
        m.addSeparator()
        if c.kind == "video":
            m.addAction("Frame Hold Options…", lambda: win.frame_hold_dialog())
            m.addAction("Add Frame Hold", lambda: self.s.add_frame_hold())
            m.addAction("Insert Frame Hold Segment", lambda: self.s.insert_frame_hold())
            ti = m.addMenu("Time Interpolation")
            for k, name in (("sampling", "Frame Sampling"), ("blend", "Frame Blending"), ("flow", "Optical Flow")):
                a = ti.addAction(name, lambda k=k: self.s.set_clip_flag("interp", k))
                a.setCheckable(True)
                a.setChecked(c.interp == k)
        if c.kind in ("video", "image"):
            a = m.addAction("Scale to Frame Size")
            a.setCheckable(True)
            a.setChecked(c.fit)
            a.triggered.connect(lambda on: self.s.set_clip_flag("fit", bool(on), kinds=("video", "image")))
            m.addAction("Set to Frame Size", lambda: self.s.set_to_frame_size())
        m.addAction("Add Edit (Ctrl+K)", lambda: self.s.razor(self.s.playhead))
        if c.start < self.s.playhead < c.end:     # delete from the playhead to the clip's start / end
            tm = m.addMenu("Trim to Playhead")
            tm.addAction("Ripple Trim Previous Edit to Playhead (Q)", lambda: self.s.ripple_trim("prev"))
            tm.addAction("Ripple Trim Next Edit to Playhead (W)", lambda: self.s.ripple_trim("next"))
            tm.addSeparator()
            tm.addAction("Trim Previous Edit to Playhead (Ctrl+Alt+Q)", lambda: self.s.ripple_trim("prev", ripple=False))
            tm.addAction("Trim Next Edit to Playhead (Ctrl+Alt+W)", lambda: self.s.ripple_trim("next", ripple=False))
        tm = m.addMenu("Transitions")
        for k, name in TRANSITIONS.items():
            tm.addAction(f"Clip start: {name}", lambda k=k: win.apply_transition(k, "in"))
        tm.addSeparator()
        for k, name in TRANSITIONS.items():
            tm.addAction(f"Clip end: {name}", lambda k=k: win.apply_transition(k, "out"))
        tm.addSeparator()
        tm.addAction("Remove All Transitions", lambda: win.apply_transition(None, "both"))
        m.addSeparator()
        if media:
            m.addAction("Match Frame (F)", lambda: win.match_frame(c))
            win.replace_menu(m, c)
            m.addAction("Replace Footage… (Ctrl+H)", lambda: win.replace_footage(c.path))
        m.addAction("Rename…", lambda: self._rename_clip(c))
        if c.kind in ("video", "audio"):
            m.addAction("Make Subclip… (Ctrl+U)", lambda: win.make_subclip())
        if c.kind in ("video", "audio", "image"):
            m.addAction("Open in Source Monitor", lambda: self.clipDoubleClicked.emit(c.id))
        key = ("syn:" + c.syn_ref if it is not None else
               c.path if media else
               "seq:" + c.seq_ref if c.kind == "nest" and c.seq_ref else "")
        if key:
            m.addAction("Reveal in Project", lambda: win.reveal_in_project(key))
        if media and not self.s.is_offline(c.path):
            m.addAction("Reveal in Explorer", lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(os.path.dirname(c.path))))
        m.addAction("Properties…", lambda: win.show_properties(clip_id=c.id))
        # Keep long clip menus reachable on short or scaled screens.
        m.setStyleSheet("QMenu { menu-scrollable: 1; }")
        self._last_menu = m           # tests read the entries
        m.exec(e.globalPos())

    def _toggle_mute(self):
        for c in self.s.selected_clips():
            if c.kind == "audio":
                c.muted = not c.muted
        self.s.commit()

    def _rename_clip(self, c):
        name, ok = QInputDialog.getText(self, "Rename Clip", "Name:", text=c.name)
        if ok:
            c.label = name
            self.s.commit()

    def _rename_track(self, tr):
        name, ok = QInputDialog.getText(self, "Rename Track", "Name:", text=tr.name)
        if ok and name.strip():
            tr.name = name.strip()
            self.s.commit()

    def _delete_track(self, tr):
        if any(c.track_matte.get("track")==tr.id for c in self.pr.clips):
            self.s.message.emit("Track Matte Key uses this track. Remove the key first.",6000)
            return
        self.pr.tracks.remove(tr)
        self.s.structure()

    # ------------------------------------------------ thả
    def _drop_pos(self, e):
        tr, _, _ = self.track_at(e.position().y())
        return tr, self._snap(max(0.0, self.t_of(e.position().x())))

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(MEDIA_MIME) or md.hasFormat(EFFECT_MIME) or md.hasUrls():
            e.acceptProposedAction()

    def _media_lines(self, md) -> list[str]:
        if not md.hasFormat(MEDIA_MIME):
            return []
        return [x.split("|")[0] for x in bytes(md.data(MEDIA_MIME)).decode("utf-8").split("\n") if x]

    def _replace_drop(self, e, dropping):
        """Alt on an existing clip replaces that edit. Never fall through to an overwrite on failure."""
        md = e.mimeData()
        if not md.hasFormat(MEDIA_MIME) or not e.modifiers() & Qt.KeyboardModifier.AltModifier:
            return False
        self.drop_temp_track()
        c, rect, _ = self.clip_at(e.position())
        self._drop_hint = None
        lines = bytes(md.data(MEDIA_MIME)).decode("utf-8").splitlines()
        if not c or not rect.contains(e.position()) or len(lines) != 1:
            self.update()
            if dropping:
                self.s.message.emit("Replace: drop a single source onto a timeline clip.", 2500)
            e.ignore()
            return True
        parts = lines[0].split("|")
        source = len(parts) == 4  # Source Monitor supplies a fourth field (video/audio/both)
        match = source and bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not dropping:
            label = "Replace • Match Frame" if match else "Replace With Clip"
            self._drop_hint = (c.track_id, c.start, c.duration, label)
            e.acceptProposedAction()
        else:
            item = (parts[0], float(parts[1]) if len(parts) > 1 else 0.,
                    float(parts[2]) if len(parts) > 2 else -1., parts[3] if source else "")
            mode = "match" if match else "source" if source else "bin"
            if self.window().replace_edit(mode, c, item):
                e.acceptProposedAction()
            else:
                e.ignore()
        self.update()
        return True

    def dragMoveEvent(self, e):
        if self._replace_drop(e, False):
            return
        md = e.mimeData()
        paths = self._media_lines(md)
        if paths and all(self.s.is_offline(p) for p in paths):    # Media Offline cannot go into a sequence
            if self._drop_hint is not None or not getattr(self, "_offline_warned", False):
                self.s.message.emit(self.s.offline_text(paths[0]), 8000)
                self._offline_warned = True
            self._drop_hint = None
            self.update()
            e.ignore()
            return
        self._offline_warned = False
        if md.hasFormat(EFFECT_MIME):
            c, r, tr = self.clip_at(e.position())
            eff = bytes(md.data(EFFECT_MIME)).decode("utf-8")
            if c is not None and eff.startswith(("trans:", "afade", "atrans:")):
                tgt, at_start, label, t0, dur = self.transition_spot(c, r, e.position().x(), eff)
                self._drop_hint = (tgt.track_id, t0, dur, label) if dur else None
            else:
                self._drop_hint = (c.track_id, c.start, c.duration) if c else None
        else:
            tr, t = self._drop_pos(e)
            if tr is None or tr.id == self._temp_track:
                pad = self.pad_at(e.position().y())
                if pad is not None and self._drop_wants(md, pad):
                    tr = self.take_temp_track(pad)      # past the last track: a new track appears
                elif tr is None and self._temp_track:
                    self.drop_temp_track()
            elif self._temp_track and tr.id != self._temp_track:
                self.drop_temp_track()
                tr, t = self._drop_pos(e)
            dur = 3.0
            if md.hasFormat(MEDIA_MIME):
                first = bytes(md.data(MEDIA_MIME)).decode("utf-8").split("\n")[0].split("|")
                m = self.pr.media.get(first[0])
                if first[0].startswith("seq:"):
                    dur = max(MIN_CLIP, self.pr.seq_duration(first[0][4:]))
                if first[0].startswith("syn:") and self.pr.synthetic(first[0]) is not None:
                    dur = self.pr.synthetic(first[0])["duration"]
                if m:
                    a = float(first[1]) if len(first) > 1 else 0.0
                    b = float(first[2]) if len(first) > 2 and float(first[2]) > a else m.duration
                    dur = (b - a) if m.kind != "image" else 5.0
                part = first[3] if len(first) > 3 else ""
                want = {"v": "video", "a": "audio"}.get(part)
                if tr is not None and want and tr.kind != want:
                    same = self.pr.tracks_of(want)
                    tr = (same[-1] if want == "video" else same[0]) if same else None
            self._drop_hint = (tr.id, t, dur) if tr else None
        self.update()
        e.acceptProposedAction()

    def _drop_wants(self, md, kind: str) -> bool:
        """Does the dragged media have a picture ('video') / sound ('audio') for a new track of that kind?"""
        lines = [x.split("|") for x in bytes(md.data(MEDIA_MIME)).decode("utf-8").split("\n") if x] \
            if md.hasFormat(MEDIA_MIME) else [[u.toLocalFile()] for u in md.urls() if u.isLocalFile()]
        for parts in lines:
            part = parts[3] if len(parts) > 3 else ""
            if part == ("a" if kind == "video" else "v"):
                continue
            key = parts[0]
            if key.startswith(("seq:", "syn:")):
                return kind == "video" or key.startswith("seq:")
            m = self.pr.media.get(key)
            if m is None:
                return True
            if (kind == "video" and m.kind in ("video", "image")) or (kind == "audio" and m.has_audio):
                return True
        return False

    def transition_spot(self, c: Clip, r: QRectF, x: float, eff: str, dur: float = 1.0):
        """Where a dropped transition goes: (clip, at_start, label, hint start, hint length).
        Left half -> start of the clip, right half -> end; at a cut between two touching clips
        it is centred on the cut ("Between clips"), like a Cross Dissolve between two shots."""
        left = (x - r.left()) < r.width() / 2
        if eff.startswith("trans:"):
            from .transitions import video_target
            return video_target(self.pr, c, left, dur) or (c, left, "Unavailable", c.start, 0.)
        if left:
            return c, True, "Clip start", c.start, min(dur, c.duration)
        return c, False, "Clip end", c.end - min(dur, c.duration), min(dur, c.duration)

    def dragLeaveEvent(self, e):
        self._drop_hint = None
        self.drop_temp_track()
        self.update()

    def dropEvent(self, e):
        if self._replace_drop(e, True):
            return
        self._drop_hint = None
        md = e.mimeData()
        win = self.window()
        if md.hasFormat(EFFECT_MIME):
            c, r, tr = self.clip_at(e.position())
            if c is not None:
                eff = bytes(md.data(EFFECT_MIME)).decode("utf-8")
                if eff.startswith(("trans:", "afade", "atrans:")):
                    tgt, at_start, _, _, _ = self.transition_spot(c, r, e.position().x(), eff)
                    win.apply_effect_to(tgt, eff, at_start)
                else:
                    win.apply_effect_to(c, eff, (e.position().x() - r.left()) < r.width() / 2)
            e.acceptProposedAction()
            self.update()
            return
        tr, t = self._drop_pos(e)
        new_kind = None
        tmp = self.pr.track(self._temp_track) if self._temp_track else None
        if tmp is not None and tr is None and self.pad_at(e.position().y()) == tmp.kind:
            tr = tmp                    # under the new audio track (on the Mix row / below): it goes there
        if tr is not None and tr.id == self._temp_track:
            # the new track is made for real after the sequence may have been conformed to the clip
            # (that is a History step of its own, which must not hold the empty track)
            new_kind = tr.kind
            self.drop_temp_track()
            tr = None
        items = []
        conform = True
        if md.hasFormat(MEDIA_MIME):
            for line in bytes(md.data(MEDIA_MIME)).decode("utf-8").split("\n"):
                parts = line.split("|")
                if parts[0]:
                    items.append((parts[0], float(parts[1]) if len(parts) > 1 else 0.0,
                                  float(parts[2]) if len(parts) > 2 else -1.0,
                                  parts[3] if len(parts) > 3 else ""))
        elif md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    items.append((u.toLocalFile(), 0.0, -1.0, ""))
        insert = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        made_ids = []
        for path, a, b, part in items:
            if conform and not path.startswith(("seq:", "syn:")):
                # first clip into an empty sequence: Clip Mismatch Warning / an untouched one takes its format
                self.s.conform_to_media(path, ask=getattr(win, "ask_clip_mismatch", None))
            conform = False
            if new_kind is not None:
                tr = self.s.add_track(new_kind)
                self._temp_track = tr.id
                new_kind = None
            if path.startswith("seq:"):     # a sequence dropped in: nest it
                c = self.s.place_sequence(path[4:], t, tr.id if tr else None, "insert" if insert else "overwrite")
                made = [c] if c else []
                if c and not self.nest_sequences:
                    made = self.s.unnest(c) or made
            elif path.startswith("syn:"):   # Color Matte, Adjustment Layer, Bars and Tone… from the Project panel
                made = self.s.place_synthetic(path[4:], t, tr.id if tr else None,
                                              "insert" if insert else "overwrite", video=part != "a", audio=part != "v")
            else:
                made = self.s.place_media(path, t, tr.id if tr else None, a, b if b > a else None,
                                          mode="insert" if insert else "overwrite",
                                          video=part != "a", audio=part != "v")
            if made:
                t = max(c.end for c in made)
                made_ids += [c.id for c in made]
        tmp = self._temp_track
        self.drop_temp_track(keep=any(c.track_id == tmp for c in self.pr.clips))
        if made_ids:
            self.s.select(made_ids, linked=False)
            self.s.structure()
        e.acceptProposedAction()


class ZoomScrollBar(QWidget):
    """Thanh cuộn ngang có hai tay kéo ở hai đầu (kiểu Premiere).

    Kéo thân thanh = cuộn; kéo một đầu = đổi khoảng nhìn thấy (zoom);
    bấm ngoài thanh = nhảy tới đó; nhấp đúp = vừa khít (zoom fit)."""
    rangeChanged = pyqtSignal(float, float)      # start, end (giây)
    fitRequested = pyqtSignal()
    H, KNOB, MIN_W = 14, 9, 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.H)
        self.setMouseTracking(True)
        self.total, self.start, self.end = 60.0, 0.0, 60.0
        self._drag = None          # (mode, x0, start0, end0, total0)

    def set_view(self, total, start, end):
        self.total = max(1e-6, float(total))
        self.start, self.end = float(start), float(end)
        self.update()

    # ---- hình học
    def _span(self):
        return max(1.0, self.width() - 2.0)

    def thumb_rect(self):
        w = self._span()
        x0 = 1 + self.start / self.total * w
        x1 = 1 + min(self.total, self.end) / self.total * w
        if x1 - x0 < self.MIN_W:                     # giữ thanh đủ to để kéo
            mid = (x0 + x1) / 2
            x0, x1 = mid - self.MIN_W / 2, mid + self.MIN_W / 2
            if x0 < 1:
                x0, x1 = 1, 1 + self.MIN_W
            if x1 > 1 + w:
                x0, x1 = 1 + w - self.MIN_W, 1 + w
        return QRectF(x0, 2, x1 - x0, self.H - 4)

    def hit(self, x):
        r = self.thumb_rect()
        if r.left() - 2 <= x <= r.left() + self.KNOB:
            return "left"
        if r.right() - self.KNOB <= x <= r.right() + 2:
            return "right"
        if r.left() < x < r.right():
            return "move"
        return None

    # ---- vẽ
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(38, 38, 38))
        p.drawRoundedRect(QRectF(1, self.H / 2 - 2, self._span(), 4), 2, 2)
        r = self.thumb_rect()
        hot = self._drag is not None or self.underMouse()
        p.setBrush(QColor(110, 110, 110) if hot else QColor(84, 84, 84))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(QPen(QColor(220, 220, 220) if hot else QColor(180, 180, 180), 2))
        p.setBrush(QColor(theme.PANEL))
        k = self.KNOB
        for cx in (r.left() + k / 2, r.right() - k / 2):
            p.drawEllipse(QPointF(cx, r.center().y()), k / 2, k / 2)
        p.end()

    # ---- chuột
    def _cursor_for(self, mode):
        if mode in ("left", "right"):
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        x = e.position().x()
        mode = self.hit(x)
        if mode is None:                               # nhảy: đặt tâm thanh tại chỗ bấm
            vis = self.end - self.start
            t = (x - 1) / self._span() * self.total
            st = max(0.0, min(self.total - vis, t - vis / 2))
            self.rangeChanged.emit(st, st + vis)
            mode = "move"
        self._drag = (mode, x, self.start, self.end, self.total)
        self.update()

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self._drag is None:
            self.setCursor(self._cursor_for(self.hit(x)))
            return
        mode, x0, s0, e0, tot = self._drag
        dt = (x - x0) / self._span() * tot
        min_vis = 0.02
        if mode == "move":
            vis = e0 - s0
            st = max(0.0, min(max(0.0, tot - vis), s0 + dt))
            self.rangeChanged.emit(st, st + vis)
        elif mode == "left":
            st = 0. if dt <= 0 and x <= 1 + self.KNOB/2 else max(0.0, min(e0 - min_vis, s0 + dt))
            self.rangeChanged.emit(st, e0)
        else:
            en = tot if dt >= 0 and x >= self.width()-1-self.KNOB/2 else min(tot, max(s0 + min_vis, e0 + dt))
            self.rangeChanged.emit(s0, en)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.fitRequested.emit()

    def leaveEvent(self, e):
        self.update()


class TrackZoom(QWidget):
    """Two independent height controls sharing the canvas scroll position."""
    def __init__(self, panel, kind):
        super().__init__()
        self.panel, self.kind = panel, kind
        self.setFixedWidth(15)
        self.setMinimumHeight(0)
        self.setToolTip(f"{kind.title()} tracks · Drag ends to resize, middle to scroll, double-click to reset")
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.drag = None

    def span(self):
        tracks = self.panel.s.project.tracks_of(self.kind)
        size = max((track_h(tr) for tr in tracks), default=TRACK_H_MIN)
        ratio = (size-TRACK_H_MIN)/(TRACK_H_MAX-TRACK_H_MIN)
        margin = 6 + max(0, self.height()-26)*ratio/2
        return margin, self.height()-margin

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#181818"))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, bottom = self.span()
        p.setPen(QPen(QColor("#616161"), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(7.5, top), QPointF(7.5, bottom))
        p.setPen(QPen(QColor("#c7c7c7"), 1.5))
        p.setBrush(QColor("#292929"))
        for y in (top, bottom):
            p.drawEllipse(QPointF(7.5, y), 4., 4.)
        p.end()

    def mousePressEvent(self, e):
        top, bottom = self.span()
        y = e.position().y()
        sign = 1 if y <= top+5 else -1 if y >= bottom-5 else 0
        self.drag = (y, sign, [(tr, track_h(tr)) for tr in self.panel.s.project.tracks_of(self.kind)],
                     self.panel.track_sa.verticalScrollBar().value())

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        y, sign, tracks, start = self.drag
        dy = e.position().y()-y
        if not sign:
            bar = self.panel.track_sa.verticalScrollBar()
            bar.setValue(start + round(dy*bar.maximum()/max(1, self.height())))
            self.panel._remember_view()
            return
        delta = round(2*sign*dy*(TRACK_H_MAX-TRACK_H_MIN)/max(20, self.height()-26))
        for tr, h in tracks:
            tr.height = max(TRACK_H_MIN, min(TRACK_H_MAX, h+delta))
        self.refresh()

    def refresh(self):
        self.panel.canvas.update_height()
        self.panel._apply_view()
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag and self.drag[1] and any(track_h(tr)!=h for tr,h in self.drag[2]):
            self.panel.s.commit(audio=False)
        self.drag = None

    def mouseDoubleClickEvent(self, e):
        self.drag = None
        for tr in self.panel.s.project.tracks_of(self.kind):
            tr.height = 0
        self.refresh()
        self.panel.s.commit(audio=False)


class TimelinePanel(QWidget):
    """Panel Timeline: thanh công cụ dọc (Tools) + timeline + đồng hồ âm thanh."""

    duplicateRequested = pyqtSignal(list)

    def set_tools_width(self, w: int):
        """Width of the Tools column; the group buttons flow into as many columns as fit."""
        w = max(TOOLS_W[0], min(TOOLS_W[1], int(w)))
        if w == self.tools_width:
            return
        self.tools_width = w
        self.tools_sa.setFixedWidth(w)
        self.tools_panel.setFixedWidth(w + self.tools_grip.width())
        cols = max(1, (w - 5) // 33)
        for b in self.group_buttons:
            self.tools_grid.removeWidget(b)
        for i, b in enumerate(self.group_buttons):
            self.tools_grid.addWidget(b, i // cols, i % cols)

    def _pick_tool(self, key):
        self.s.set_tool(key)
        for b in self.group_buttons:
            if b.popup is not None:
                b.popup.close()

    def _tool_changed(self, key):
        self.tool_buttons[key].setChecked(True)
        for b in self.group_buttons:
            if key in b.grp:
                b.set_current(key)
            b.setChecked(key in b.grp)

    def _build_tools(self):
        self.tools_panel = QWidget()
        lay = QHBoxLayout(self.tools_panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        tools = QWidget()
        tools.setObjectName("ToolsColumn")
        tools.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tools.setStyleSheet(f"#ToolsColumn {{ background:{theme.PANEL}; }}"
                            + TOOL_CHECKED)
        self.tools_grid = QGridLayout(tools)
        self.tools_grid.setContentsMargins(3, 8, 3, 6)
        self.tools_grid.setSpacing(3)
        # the buttons stay centred in the column however wide it is dragged (one column or several)
        self.tools_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        # one button per tool (shown in the group rows) + one button per group in the column
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for key, tip, sc in TOOLS:
            b = QToolButton()
            b.setIcon(theme.icon(key, 20, "#bdbdbd", "#ffffff"))
            b.setIconSize(QSize(20, 20))
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setFixedSize(30, 30)
            b.clicked.connect(lambda _, k=key: self._pick_tool(k))
            b.hide()
            self.tool_group.addButton(b)
            self.tool_buttons[key] = b
        self.group_buttons = [ToolGroupButton(self, grp) for grp in TOOL_GROUPS]
        self.tool_buttons["select"].setChecked(True)
        self.group_buttons[0].setChecked(True)
        self.s.toolChanged.connect(self._tool_changed)
        # The tool column scrolls (mouse wheel) instead of forcing a tall minimum height, so the
        # monitors above the timeline can be dragged down as far as the user wants.
        self.tools_sa = tools_sa = QScrollArea()
        tools_sa.setObjectName("ToolsScroll")
        tools_sa.setWidget(tools)
        tools_sa.setWidgetResizable(True)
        tools_sa.setFrameShape(QFrame.Shape.NoFrame)
        tools_sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tools_sa.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tools_sa.setMinimumHeight(0)
        lay.addWidget(tools_sa)
        self.tools_grip = _ToolsGrip(self)
        lay.addWidget(self.tools_grip)
        from .recent import settings
        try:
            w0 = int(settings().value("tools_width", TOOLS_W[0]))
        except (TypeError, ValueError):
            w0 = TOOLS_W[0]
        self.tools_width = 0
        self.set_tools_width(w0)

    def __init__(self, session: Session, assets, ruler=None, *, with_tools=True):
        super().__init__()
        self.s = session
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        if with_tools:
            self._build_tools()
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        from .sequence_panes import SequenceTabs
        self.seq_tabs = SequenceTabs(self)
        self.panes = None
        self.seq_tabs.setObjectName("SequenceTabs")
        self.seq_tabs.setToolTip("Drag to reorder. Drop near an edge to split the timeline.")
        self.seq_tabs.setDocumentMode(True)
        self.seq_tabs.setExpanding(False)
        self.seq_tabs.setUsesScrollButtons(False)
        self.seq_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.seq_tabs.tabCloseRequested.connect(   # later: the close button is rebuilt with the tabs
            lambda i: QTimer.singleShot(0, lambda sid=self.seq_tabs.tabData(i): self.s.close_tab(sid)))
        self.seq_tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.seq_tabs.customContextMenuRequested.connect(self._tab_menu)
        self.seq_tabs.currentChanged.connect(self._tab_changed)
        # the playhead timecode, with the timeline tool buttons in a row under it (like Premiere): over the left
        # end of the time ruler band (above the track headers), so the ruler and the tracks start at the top
        bar = _TimelineCorner()
        bar.setObjectName("TimelineCorner")
        bar.setFixedSize(HEADER_W, RULER_H - 1)
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(10, 1, 8, 1)
        bv.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(2)
        from .panels.monitor_controls import Timecode
        self.tc = Timecode(ruler) if ruler is not None else QLabel(fmt_tc(0))
        self.tc.setObjectName("Timecode")
        self.tc.setFixedWidth(HEADER_W - 18)
        top.addWidget(self.tc)
        top.addStretch(1)
        bv.addLayout(top)
        bl = QHBoxLayout()
        bl.setSpacing(2)
        bv.addLayout(bl)
        if ruler is None:
            session.playheadChanged.connect(lambda t: self.tc.setText(self.s.project.clock.show(t)))

        def tbtn(ic, tip, fn, checkable=False, checked=False):
            b = QToolButton()
            b.setIcon(theme.icon(ic, 18, "#bdbdbd", theme.ACCENT_2 if checkable else None))
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setChecked(checked)
            b.setFixedSize(26, 24)
            b.clicked.connect(fn)
            bl.addWidget(b)
            return b
        self.btn_nest = tbtn("nest_mode", "Insert Sequences as Nests or Individual Clips",
                             lambda on: setattr(self.canvas, "nest_sequences", on), True, True)
        self.btn_snap = tbtn("snap", "Snap in Timeline (S)", lambda v: setattr(self.s, "snapping", v), True, True)
        self.btn_link = tbtn("link", "Linked Selection (on: clicking, cutting or trimming a clip takes its linked "
                             "video / audio too; off: each one alone — Alt does the opposite for one click)",
                             lambda v: self.s.set_linked_selection(v), True, self.s.linked_selection)
        self.s.linkedSelectionChanged.connect(self.btn_link.setChecked)
        tbtn("marker", "Add Marker (M)", lambda: self.s.add_marker())
        tbtn("wrench", "Timeline Display Settings", self._settings_menu)
        self.btn_cc = tbtn("cc_track", "Show Caption Tracks", self._toggle_captions, True)
        bl.addStretch(1)
        # the zoom level (not shown: the scroll bar's handles, + / - and the Zoom tool zoom the timeline)
        self.zoom = QSlider(Qt.Orientation.Horizontal, self)
        self.zoom.setRange(0, 1000)
        self.zoom.hide()

        self.canvas = TimelineCanvas(session, assets)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setWidget(self.canvas)
        sa.setMinimumHeight(0)
        sa.verticalScrollBar().valueChanged.connect(lambda _: self.canvas.update())   # sticky ruler
        tracks = QHBoxLayout()
        tracks.setSpacing(0)
        tracks.addWidget(sa, 1)
        rails = QVBoxLayout()
        rails.setSpacing(2)
        rails.setContentsMargins(0, RULER_H, 0, 0)
        self.track_zooms = {}
        for kind in ("video", "audio"):
            rail = self.track_zooms[kind] = TrackZoom(self, kind)
            rails.addWidget(rail, 1)
            session.changed.connect(rail.update)
            session.projectReset.connect(rail.update)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tracks.addLayout(rails)
        mv.addLayout(tracks, 1)
        self.track_sa = sa
        bar.setParent(sa)           # above the canvas, at the ruler band's left end (it does not scroll)
        bar.move(0, 0)
        bar.raise_()
        self.corner = bar
        # The tracks keep their place in the panel (Video 1 / Audio 1 line where the user left it) when
        # the panel is resized or rebuilt by a workspace switch, and when tracks are added.
        self._anchor = None         # where the Video / Audio line is: 0 = top of the track area, 1 = bottom
        sa.verticalScrollBar().actionTriggered.connect(lambda _: QTimer.singleShot(0, self._remember_view))
        sa.viewport().installEventFilter(self)
        session.structureChanged.connect(lambda: QTimer.singleShot(0, self._apply_view))
        session.projectReset.connect(
            lambda: None if session.restoring or (self.panes and self.panes.other)
            else QTimer.singleShot(0, self.center_tracks))
        self._centred_once = False
        self.hbar = ZoomScrollBar()
        hrow = QHBoxLayout()
        hrow.setContentsMargins(0, 0, 0, 0)
        hrow.setSpacing(0)
        hrow.addWidget(self.hbar)
        mv.addLayout(hrow)
        lay.addWidget(mid, 1)

        self.hbar.rangeChanged.connect(self._on_hbar)
        self.hbar.fitRequested.connect(self.canvas.zoom_fit)
        self.canvas.viewChanged.connect(self.sync_scroll)
        self.zoom.valueChanged.connect(self._on_zoom_slider)
        session.changed.connect(self.sync_scroll)
        session.projectReset.connect(self.sync_scroll)
        session.sequencesChanged.connect(self.refresh_tabs)
        self._zoom_lock = False
        self.refresh_tabs()

    # ------------------------------------------------ sequence tabs
    def refresh_tabs(self):
        pr = self.s.project
        tb = self.seq_tabs
        tb.blockSignals(True)
        while tb.count():
            tb.removeTab(0)
        metas = pr.visible_seqs()
        if self.panes and self.panes.live is self:
            metas = [m for m in self.panes.ordered(metas) if m["id"] != self.panes.other]
        for m in metas:
            if m["id"] in self.s.closed_tabs and m["id"] != pr.seq_id:
                continue
            i = tb.addTab(m["name"])
            tb.setTabData(i, m["id"])
            d = pr.seq_head(m["id"])
            clock = pr.seq_clock(m["id"])
            tb.setTabToolTip(i, f"{m['name']} — {clock.show(pr.seq_duration(m['id']), duration=True)} · "
                                f"{d.get('width')}×{d.get('height')} {clock.rate:g} fps")
        if tb.count() > 1 or (self.panes and self.panes.other):
            for i in range(tb.count()):
                btn = QToolButton(tb)
                btn.setObjectName("SequenceClose")
                btn.setText("×")
                btn.setToolTip("Close Sequence Tab")
                btn.setAccessibleName("Close " + tb.tabText(i))
                btn.setFixedSize(18, 18)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.clicked.connect(lambda checked=False, index=i: tb.tabCloseRequested.emit(index))
                tb.setTabButton(i, QTabBar.ButtonPosition.RightSide, btn)
        ids = [tb.tabData(i) for i in range(tb.count())]
        tb.setCurrentIndex(ids.index(pr.seq_id) if pr.seq_id in ids else 0)
        tb.blockSignals(False)

    def _tab_changed(self, i):
        sid = self.seq_tabs.tabData(i)
        if sid and sid != self.s.project.seq_id:
            self.s.switch_sequence(sid)

    def rename_sequence(self, sid):
        m = self.s.project.seq_meta(sid) if sid else None
        if m is None:
            return
        name, ok = QInputDialog.getText(self, "Rename Sequence", "Sequence name:", text=m["name"])
        if ok:
            self.s.rename_sequence(sid, name)

    def _tab_menu(self, pos):
        i = self.seq_tabs.tabAt(pos)
        sid = self.seq_tabs.tabData(i) if i >= 0 else None
        m = QMenu(self)
        m.addAction("New Sequence", lambda: self.s.new_sequence())
        if sid:
            m.addAction("Duplicate Sequence", lambda: self.duplicateRequested.emit([sid]))
            if self.panes:
                self.panes.add_actions(m, sid)
            m.addAction("Sequence Settings…", lambda: self.window().sequence_settings(sid))
            if sid == self.s.project.seq_id:
                m.addAction("Start Time…", self.start_time)
            m.addAction("Close", lambda: self.s.close_tab(sid))
            m.addAction("Delete Sequence", lambda: self.s.delete_sequence(sid))
        m.exec(self.seq_tabs.mapToGlobal(pos))

    def start_time(self):
        from .panels.new_sequence import StartTimeDialog
        pr = self.s.project
        dialog = StartTimeDialog(pr.clock, self)
        if dialog.exec() and dialog.frame != pr.clock.start:
            pr.settings["start_frame"] = dialog.frame
            self.s.commit(label="Set Start Time")
            self.s.sequencesChanged.emit()

    def _toggle_captions(self, on):
        self.canvas.show_captions = on
        self.canvas.update_height()
        self._apply_view()
        if on and not self.s.project.tracks_of("caption"):
            win = self.window()
            if hasattr(win, "show_panel"):
                win.show_panel("captions")

    def _settings_menu(self):
        m = QMenu(self)
        m.addAction("Start Time…", self.start_time)
        m.addSeparator()
        for name,attr in (("Show Duplicate Frame Markers","show_duplicates"),("Show Through Edits","show_through")):
            item=m.addAction(name)
            item.setCheckable(True)
            item.setChecked(getattr(self.canvas,attr))
            def toggle(value,key=attr):
                setattr(self.canvas,key,value)
                self.canvas.refresh_intervals()
                self.canvas.update()
            item.toggled.connect(toggle)
        a = m.addAction("Show Video Thumbnails")
        a.setCheckable(True)
        a.setChecked(self.canvas.assets.show_thumbs)
        a.toggled.connect(lambda v: (setattr(self.canvas.assets, "show_thumbs", v), self.canvas.update()))
        m.exec(QCursor.pos())

    def _on_zoom_slider(self, v):
        if self._zoom_lock:
            return
        floor = self.canvas.bounded_zoom(0.)
        pps = floor * (1200. / floor) ** (v / 1000)
        self.canvas.set_zoom(pps)

    def center_tracks(self):
        """Scroll so the line between the video and the audio tracks sits mid-way down the track area
        (a project opens on Video 1 / Audio 1 even with many tracks)."""
        self._anchor = 0.5
        self._apply_view()

    def _divider_y(self) -> float:
        c = self.canvas
        return next((ty for tr, ty, h in c.rows() if tr.kind == "audio"), c.mix_y())

    def _remember_view(self):
        vh = max(1, self.track_sa.viewport().height() - RULER_H)
        self._anchor = (self._divider_y() - self.track_sa.verticalScrollBar().value() - RULER_H) / vh

    def _apply_view(self):
        """Put the Video / Audio line back where it was in the viewport."""
        c, bar = self.canvas, self.track_sa.verticalScrollBar()
        # A delayed layout callback can run just after Play. Avoid a second
        # full-track redraw when neither scroll position nor height changed.
        if int(c.mix_y() + MIX_H + c.pads()[1]) != c.height():
            c.update_height()
        if self._anchor is None:
            return
        y = RULER_H + self._anchor * (self.track_sa.viewport().height() - RULER_H)
        bar.setValue(int(max(bar.minimum(), min(bar.maximum(), self._divider_y() - y))))

    def eventFilter(self, obj, e):
        if obj is self.track_sa.viewport() and e.type() == QEvent.Type.Resize:
            vh = e.size().height()
            if e.size().width() != e.oldSize().width() and hasattr(self, "hbar"):
                QTimer.singleShot(0, lambda: self.sync_scroll(repaint=False))
            if vh != self.canvas.view_h:
                self.canvas.view_h = vh
                self.canvas.update_height()
                QTimer.singleShot(0, self._apply_view)
        return super().eventFilter(obj, e)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._centred_once:
            self._centred_once = True
            QTimer.singleShot(0, self.center_tracks)

    def sync_scroll(self, *, repaint=True):
        c = self.canvas
        floor = c.bounded_zoom(0.)
        if c.pps <= floor:
            c.pps, c.offset = floor, 0.
        total = max(c.zoom_extent(), c.offset + c.visible_seconds())
        self.hbar.set_view(total, c.offset, c.offset + c.visible_seconds())
        self._zoom_lock = True
        value = math.log(c.pps / floor) / math.log(1200. / floor) if floor < 1200. else 0.
        self.zoom.setValue(round(1000 * value))
        self._zoom_lock = False
        if repaint:
            c.update()

    def _on_hbar(self, start, end):
        """Khoảng nhìn thấy mới [start, end] từ thanh zoom → pps + offset."""
        c = self.canvas
        w = max(1.0, c.width() - HEADER_W)
        pps = c.bounded_zoom(w / max(1e-6, end - start))
        c.pps = pps
        if self.hbar._drag and self.hbar._drag[0] in ("left", "right") and self.s.playhead > 0:
            start = min(self.s.playhead - .4*c.visible_seconds(), c.zoom_extent()-c.visible_seconds())
        c.offset = max(0.0, start)
        c.viewChanged.emit()
        c.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.sync_scroll()
