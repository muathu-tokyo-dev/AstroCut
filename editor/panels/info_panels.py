"""Markers, History and Info panels (Window menu)."""
from __future__ import annotations

import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QPlainTextEdit, QLineEdit, QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                             QListWidgetItem, QMenu, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser,
                             QVBoxLayout, QWidget)

from .. import theme
from ..model import MARKER_COLORS
from ..session import Session
from ..timecode import FrameClock, source_clock, FRAMES


class MarkerDialog(QDialog):
    """Edit one marker: name, color, duration, comments (double-click a marker on the ruler)."""
    def __init__(self, marker: dict, fps: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Marker")
        self.m = marker
        self.clock = fps if isinstance(fps, FrameClock) else FrameClock(fps)
        f = QFormLayout(self)
        self.name = QLineEdit(marker.get("name", ""))
        f.addRow("Name:", self.name)
        self.color = QComboBox()
        cur = marker.get("color", MARKER_COLORS["Green"]).lower()
        for n, col in MARKER_COLORS.items():
            self.color.addItem(_swatch(col), n, col)
            if col.lower() == cur:
                self.color.setCurrentIndex(self.color.count() - 1)
        f.addRow("Color:", self.color)
        f.addRow("In:", QLabel(self.clock.show(marker["t"])))
        self.dur = QLineEdit(self.clock.show(marker.get("dur", 0.0), duration=True))
        f.addRow("Duration:", self.dur)
        self.comment = QPlainTextEdit(marker.get("comment", ""))
        self.comment.setFixedHeight(70)
        f.addRow("Comments:", self.comment)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.name.selectAll()

    def apply(self) -> bool:
        """Write the fields into the marker; True when something changed."""
        new = {"name": self.name.text().strip() or self.m.get("name", ""), "color": self.color.currentData(),
               "comment": self.comment.toPlainText()}
        d = marker_time(self.dur.text(), self.clock, True)
        if d is not None:
            new["dur"] = round(max(0.0, d), 3)
        changed = any(self.m.get(k) != v for k, v in new.items())
        self.m.update(new)
        return changed


def marker_time(text, clock, duration):
    # Keep legacy decimal seconds entry for numeric marker fields.
    if clock.mode != FRAMES and not any(ch in text for ch in ":;+"):
        return parse_tc(text, clock.fps)
    try:
        if duration:
            clock = FrameClock(clock.rate, clock.mode)
        return max(0., clock.seek(text))
    except ValueError:
        return None


def parse_tc(text: str, fps: int) -> float | None:
    """'HH:MM:SS:FF', 'MM:SS', or seconds -> seconds."""
    t = (text or "").strip().replace(";", ":")
    try:
        if ":" not in t:
            return max(0.0, float(t))
        parts = [int(p) for p in t.split(":")]
    except ValueError:
        return None
    while len(parts) < 4:
        parts.insert(0, 0)
    h, m, s, f = parts[-4:]
    return max(0.0, h * 3600 + m * 60 + s + f / max(1, fps))


# ====================================================================== MARKERS
class MarkersPanel(QWidget):
    """Sequence markers: filter by color, edit name / duration / comment, click to jump."""
    COLS = ("", "Name", "In", "Duration", "Comment")

    def __init__(self, session: Session, controller=None):
        super().__init__()
        self.s = session
        self.ctl = controller
        self._lock = False
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItem("All colors", "")
        for name, col in MARKER_COLORS.items():
            self.filter.addItem(_swatch(col), name, col)
        self.filter.currentIndexChanged.connect(self.reload)
        top.addWidget(QLabel("Show"))
        top.addWidget(self.filter)
        top.addStretch(1)
        self.add_b = QPushButton("Add Marker (M)")
        self.add_b.clicked.connect(lambda: self.s.add_marker())
        self.del_b = QPushButton("Delete")
        self.del_b.clicked.connect(self.delete_selected)
        top.addWidget(self.add_b)
        top.addWidget(self.del_b)
        v.addLayout(top)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 22)
        self.table.setColumnWidth(1, 140)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self._edited)
        self.table.cellClicked.connect(self._clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.table, 1)
        self.count = QLabel("")
        self.count.setObjectName("Dim")
        v.addWidget(self.count)
        for sig in (session.changed, session.projectReset):
            sig.connect(self.reload)
        self._sig = None
        self.reload()

    def shown(self) -> list:
        col = self.filter.currentData()
        ms = sorted(self.s.project.markers, key=lambda m: m["t"])
        return [m for m in ms if not col or m.get("color", MARKER_COLORS["Green"]).lower() == col.lower()]

    def reload(self, *_):
        ms = self.shown()
        sig = (repr(ms), self.filter.currentIndex(), self.s.project.clock)
        if sig == self._sig:
            return
        self._sig = sig
        clock = self.s.project.clock
        self._lock = True
        self.table.setRowCount(len(ms))
        for r, m in enumerate(ms):
            sw = QTableWidgetItem("")
            sw.setBackground(QBrush(QColor(m.get("color", MARKER_COLORS["Green"]))))
            sw.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            sw.setToolTip("Right-click to change the color")
            self.table.setItem(r, 0, sw)
            for c, val in ((1, m.get("name", "")), (2, clock.show(m["t"])),
                           (3, clock.show(m.get("dur", 0.0), duration=True)), (4, m.get("comment", ""))):
                it = QTableWidgetItem(val)
                it.setData(Qt.ItemDataRole.UserRole, m["t"])
                self.table.setItem(r, c, it)
        self._lock = False
        total = len(self.s.project.markers)
        self.count.setText(f"{len(ms)} of {total} markers" if len(ms) != total else f"{total} markers")
        self.del_b.setEnabled(bool(ms))

    def marker_at_row(self, r: int):
        it = self.table.item(r, 1)
        if it is None:
            return None
        t = it.data(Qt.ItemDataRole.UserRole)
        return next((m for m in self.s.project.markers if abs(m["t"] - t) < 1e-6), None)

    def _clicked(self, r, c):
        m = self.marker_at_row(r)
        if m is not None:
            if self.ctl is not None and hasattr(self.ctl, "seek"):
                self.ctl.seek(m["t"])
            else:
                self.s.set_playhead(m["t"])

    def _edited(self, it):
        if self._lock:
            return
        m = self.marker_at_row(it.row())
        if m is None:
            return
        col = it.column()
        if col == 1:
            m["name"] = it.text().strip()
        elif col == 4:
            m["comment"] = it.text()
        elif col in (2, 3):
            v = marker_time(it.text(), self.s.project.clock, col == 3)
            if v is not None:
                if col == 2 and not any(abs(x["t"] - v) < 1e-3 for x in self.s.project.markers if x is not m):
                    m["t"] = round(v, 3)
                elif col == 3:
                    m["dur"] = round(v, 3)
        self.s.project.markers.sort(key=lambda x: x["t"])
        self._sig = None
        self.s.commit()

    def set_color(self, rows, col):
        for r in rows:
            m = self.marker_at_row(r)
            if m is not None:
                m["color"] = col
        self._sig = None
        self.s.commit()

    def delete_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        ms = [self.marker_at_row(r) for r in rows]
        ms = [m for m in ms if m is not None]
        if not ms:
            return
        for m in ms:
            self.s.project.markers.remove(m)
        self._sig = None
        self.s.commit()

    def _menu(self, pos):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}) or [self.table.rowAt(pos.y())]
        rows = [r for r in rows if r >= 0]
        if not rows:
            return
        m = QMenu(self)
        cm = m.addMenu("Marker Color")
        for name, col in MARKER_COLORS.items():
            cm.addAction(_swatch(col), name, lambda col=col: self.set_color(rows, col))
        m.addAction("Delete", self.delete_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))


def _swatch(col: str):
    from PyQt6.QtGui import QIcon, QPixmap
    pm = QPixmap(12, 12)
    pm.fill(QColor(col))
    return QIcon(pm)


# ====================================================================== HISTORY
class HistoryPanel(QWidget):
    """Every undo step, newest at the bottom; click one to go back to it (later steps stay until a new edit)."""

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._clicked)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.info = QLabel("")
        self.info.setObjectName("Dim")
        row.addWidget(self.info, 1)
        self.undo_b = QPushButton("Step Backward")
        self.undo_b.clicked.connect(self.s.undo)
        self.redo_b = QPushButton("Step Forward")
        self.redo_b.clicked.connect(self.s.redo)
        row.addWidget(self.undo_b)
        row.addWidget(self.redo_b)
        v.addLayout(row)
        self._sig = None
        for sig in (session.changed, session.projectReset):
            sig.connect(self.reload)
        self.reload()

    def reload(self, *_):
        h = self.s.history
        sig = (len(h.labels), h.index, tuple(h.labels[-3:]))
        if sig == self._sig:
            return
        self._sig = sig
        self.list.clear()
        for i, lab in enumerate(h.labels):
            it = QListWidgetItem(lab)
            it.setData(Qt.ItemDataRole.UserRole, i)
            if i > h.index:
                it.setForeground(QColor("#6a6a6a"))          # undone steps (redo-able)
            self.list.addItem(it)
        if 0 <= h.index < self.list.count():
            cur = self.list.item(h.index)
            cur.setSelected(True)
            self.list.setCurrentItem(cur)
            self.list.scrollToItem(cur)
        self.info.setText(f"{h.index + 1} / {len(h.labels)} steps")
        self.undo_b.setEnabled(h.index > 0)
        self.redo_b.setEnabled(h.index < len(h.labels) - 1)

    def _clicked(self, it):
        i = it.data(Qt.ItemDataRole.UserRole)
        if i is not None and i != self.s.history.index:
            self.s.goto_history(int(i))
            self._sig = None
            self.reload()


# ====================================================================== INFO
class InfoPanel(QWidget):
    """Selected item details + the clips under the playhead, track by track."""

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        v.addWidget(self.view, 1)
        self._sig = None
        for sig in (session.changed, session.projectReset, session.selectionChanged):
            sig.connect(self.reload)
        session.playheadChanged.connect(self._position_changed)
        self.reload()

    def _position_changed(self, *_):
        # A tab hidden behind another dock must not rebuild rich text per frame.
        if self.isVisible() and not self.visibleRegion().isEmpty():
            self.reload()

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()

    def html(self) -> str:
        s, pr = self.s, self.s.project
        tc = pr.clock.show
        dim = theme.TEXT_DIM
        rows = []

        def head(t):
            rows.append(f"<tr><td colspan=2 style='padding-top:8px;color:{theme.ACCENT_2};font-weight:700'>{t}</td></tr>")

        def row(k, val):
            rows.append(f"<tr><td style='color:{dim};padding-right:14px'>{k}</td><td>{val}</td></tr>")

        c = s.primary()
        if c is not None:
            head(_esc(c.name))
            tr = pr.track(c.track_id)
            row("Type", {"video": "Movie", "audio": "Audio", "image": "Still Image", "text": "Graphic (Text)",
                         "shape": "Graphic (Shape)", "color": "Color Matte", "adjust": "Adjustment Layer",
                         "nest": "Nested Sequence", "bars": "Bars and Tone", "leader": "Universal Counting Leader"}
                .get(c.kind, c.kind) + (" (disabled)" if not c.enabled else ""))
            if tr is not None:
                row("Track", _esc(tr.name))
            row("Start", tc(c.start))
            row("End", tc(c.end))
            row("Duration", tc(c.duration, duration=True))
            if c.kind in ("video", "audio"):
                src = source_clock(pr.media.get(c.path))
                row("Source In", src.show(c.in_point))
                row("Source Out", src.show(c.in_point + c.source_duration))
                if abs(c.speed - 1) > 1e-6:
                    row("Speed", f"{c.speed * 100:g} %")
            m = pr.media.get(c.path) if c.path else None
            if m is not None:
                if m.width:
                    row("Video", f"{m.width} × {m.height}" + (f", {m.fps:g} fps" if m.fps else ""))
                if getattr(m, "n_audio", 0):
                    row("Audio", f"{m.n_audio} stream{'s' if m.n_audio != 1 else ''}"
                        + (f" (using {c.stream + 1})" if c.kind == "audio" and m.n_audio > 1 else ""))
                row("File", _esc(os.path.basename(c.path)))
            if c.effects:
                row("Effects", ", ".join(_esc(e.get("type", "").replace("_", " ").title()) for e in c.effects))
            if len(s.selected) > 1:
                row("Selected", f"{len(s.selected)} clips")
        head("Sequence")
        row("Name", _esc(pr.seq_name))
        row("Frame", f"{pr.width} × {pr.height}, {pr.rate:g} fps")
        row("Playhead", tc(s.playhead))
        row("Duration", tc(pr.duration(), duration=True))
        if pr.in_point >= 0 or pr.out_point >= 0:
            a = max(0.0, pr.in_point)
            b = pr.out_point if pr.out_point >= 0 else pr.duration()
            row("In / Out", f"{tc(a)} – {tc(b)} ({tc(max(0.0, b - a), duration=True)})")
        head("Under the playhead")
        t = s.playhead
        any_ = False
        for trk in pr.tracks:
            hit = next((x for x in pr.clips_on(trk.id) if x.start <= t + 1e-6 and t < x.end - 1e-6), None)
            if hit is not None:
                any_ = True
                row(_esc(trk.name), _esc(hit.name) + ("" if hit.enabled else " (disabled)"))
        if not any_:
            row("—", f"<span style='color:{dim}'>nothing</span>")
        return "<table cellspacing=0 cellpadding=1>" + "".join(rows) + "</table>"

    def reload(self, *_):
        h = self.html()
        if h != self._sig:
            self._sig = h
            self.view.setHtml(h)

    def text(self) -> str:
        self.reload()
        return self.view.toPlainText()


def _esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
