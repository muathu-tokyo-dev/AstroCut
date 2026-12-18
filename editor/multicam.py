"""Multi-camera view. The angle grid is a monitor overlay and never enters export."""
from concurrent.futures import ThreadPoolExecutor
import math
from PyQt6.QtCore import QRect, Qt, QTimer, QEvent
from PyQt6.QtGui import QColor, QPen, QPainter
from PyQt6.QtWidgets import QApplication, QWidget, QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout,
                             QHBoxLayout, QPushButton, QCheckBox, QLabel)
from .model import Project, MIN_CLIP
from .render import Renderer


def cameras(project, c):
    if not c or c.kind != "nest" or not c.camera:
        return []
    return [tr["id"] for tr in reversed((project.nest_source(c) or {}).get("tracks", []))
            if tr["kind"] == "video"]


def layout_for(project, c):
    meta = project.seq_meta(c.seq_ref) if c and c.seq_ref else None
    return (meta or {}).get("camera_layout", {})


def display_order(project, c):
    ids = cameras(project, c)
    saved = layout_for(project, c).get("order", [])
    return [k for k in saved if k in ids] + [k for k in ids if k not in saved]


def angle_number(project, c):
    ids = cameras(project, c)
    if not c.camera_id:
        return c.camera if 1 <= c.camera <= len(ids) else 0
    return ids.index(c.camera_id) + 1 if c.camera_id in ids else 0


def camera_name(project, c, tid, number):
    return layout_for(project, c).get("names", {}).get(tid) or f"Camera {number}"


class EditCameras(QDialog):
    def __init__(self, parent, session, clip):
        super().__init__(parent)
        self.s, self.clip = session, clip
        self.setWindowTitle("Edit Cameras")
        self.setMinimumWidth(360)
        form = QVBoxLayout(self)
        form.addWidget(QLabel("Double-click to rename. Numbers follow display order."))
        self.listing = QListWidget()
        form.addWidget(self.listing)
        ids = cameras(session.project, clip)
        for tid in display_order(session.project, clip):
            item = QListWidgetItem(camera_name(session.project, clip, tid, ids.index(tid) + 1))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setData(Qt.ItemDataRole.UserRole, tid)
            self.listing.addItem(item)
        self.listing.setCurrentRow(0)
        row = QHBoxLayout()
        form.addLayout(row)
        for label, step in (("Move Up", -1), ("Move Down", 1)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, d=step: self.move_row(d))
            row.addWidget(button)
        self.overlay = QCheckBox("Show camera numbers and names")
        self.overlay.setChecked(layout_for(session.project, clip).get("overlay", True))
        form.addWidget(self.overlay)
        flags = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(flags.Ok | flags.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addWidget(buttons)

    def move_row(self, delta):
        i = self.listing.currentRow()
        if i >= 0 and 0 <= i + delta < self.listing.count():
            self.listing.insertItem(i + delta, self.listing.takeItem(i))
            self.listing.setCurrentRow(i + delta)

    def accept(self):
        pr = self.s.project
        items = [self.listing.item(i) for i in range(self.listing.count())]
        ids = [it.data(Qt.ItemDataRole.UserRole) for it in items]
        if pr.clip(self.clip.id) is not self.clip or set(ids) != set(cameras(pr, self.clip)):
            self.reject()
            return
        names = {tid: it.text().strip() for tid, it in zip(ids, items)}
        pr.seq_meta(self.clip.seq_ref)["camera_layout"] = {
            "order": ids, "names": names, "overlay": self.overlay.isChecked()}
        self.s.commit(label="Edit Cameras", audio=False)
        super().accept()


def current(session):
    p,t = session.project,session.playhead
    return next((c for tr in reversed(p.visual_tracks_bottom_up()) if not tr.hidden
                 for c in p.clips_on(tr.id) if c.enabled and c.camera and c.start<=t<c.end), None)


def paired_audio(project, c):
    if not c or not c.seq_ref or not c.split_audio:
        return None
    candidates = [a for a in project.clips if a.kind == "audio" and a.seq_ref == c.seq_ref
                  and a.start < c.end and a.end > c.start and a.speed == c.speed == 1
                  and not a.reverse and not c.reverse
                  and abs(a.start - a.in_point - (c.start - c.in_point)) < 1e-4]
    if len(candidates) == 1:
        return candidates[0]
    return next((a for a in candidates if a.link_id and a.link_id == c.link_id), None)


def follow_video(session, clip, enabled):
    audio = paired_audio(session.project, clip)
    if not audio or session.track_locked(audio.track_id):
        return False
    audio.follow_track = clip.track_id if enabled else ""
    session.commit(label="Audio Follows Video")
    return True


def switch(s, c, angle, cut=False):
    if (not c or s.track_locked(c.track_id) or angle==angle_number(s.project, c)
            or not 1<=angle<=len(cameras(s.project,c))):
        return False
    if cut:
        t = round(s.playhead*s.project.rate)/s.project.rate
        if not c.start + MIN_CLIP <= t <= c.end - MIN_CLIP:
            return False
        c = s._split_clip(c,t)
        c.link_id = ""   # the audio master remains continuous
    c.camera_id = cameras(s.project, c)[angle - 1]
    c.camera = angle
    s.select([c.id], linked=False, grouped=False)
    audio = paired_audio(s.project, c)
    s.commit(label="Cut to Camera" if cut else "Switch Camera",
             audio=bool(audio and audio.follow_track and not cut))
    if cut:
        s.structureChanged.emit()
    return True


class CameraGrid(QWidget):
    def __init__(self, monitor):
        super().__init__()
        self.mon=monitor
        self.s=monitor.session
        self.frames=[]
        self.key=None
        self.pending=None
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.renderer=Renderer()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.hide()
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.s.projectReset.connect(self.invalidate)
        self.s.structureChanged.connect(self.invalidate)
        self.s.offlineChanged.connect(self.invalidate)
        QApplication.instance().installEventFilter(self)

    def invalidate(self):
        self.key=None
        self.frames=[]
        self.update()

    def shutdown(self):
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.pool.shutdown(wait=True)
        self.renderer.clear()

    def toggle(self, enabled):
        self.setVisible(enabled)
        if enabled:
            self.timer.start(65)
            self.refresh()
            self.setFocus()
        else:
            self.timer.stop()
            self.invalidate()
            self.pool.submit(self.renderer.clear)

    def eventFilter(self,obj,event):
        if not self.isVisible() or event.type() not in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):
            return False
        fw=QApplication.focusWidget()
        if (not fw or isinstance(fw,(QLineEdit,QPlainTextEdit,QTextEdit,QAbstractSpinBox))
                or not (self.mon.isAncestorOf(fw) or fw is self.mon or fw is self.mon.ctl.timeline)
                or event.modifiers()!=Qt.KeyboardModifier.NoModifier
                or not Qt.Key.Key_1<=event.key()<=Qt.Key.Key_9):
            return False
        event.accept()
        if event.type()==QEvent.Type.KeyPress and not event.isAutoRepeat():
            self.choose(event.key()-Qt.Key.Key_0)
        return True

    def choose(self,n):
        self.setFocus()
        c = current(self.s)
        order = display_order(self.s.project, c)
        if 1 <= n <= len(order):
            angle = cameras(self.s.project, c).index(order[n - 1]) + 1
            switch(self.s, c, angle, self.mon.ctl.playing)
        self.update()

    def edit_cameras(self):
        c = current(self.s)
        if c and c.seq_ref:
            dialog = EditCameras(self, self.s, c)
            if dialog.exec():
                self.invalidate()
                self.refresh()
            dialog.deleteLater()

    def decode(self,sub,ids,t,proxy):
        images=[]
        self.renderer.use_proxy=proxy
        for tid in ids:
            for tr in sub.tracks:
                tr.hidden=tr.id!=tid
            w=240
            h=max(2,round(w*sub.height/sub.width))
            image,_=self.renderer.render(sub,t,w,h)
            images.append(image.copy())
        return images

    def refresh(self):
        if not self.isVisible():
            return
        c=current(self.s)
        ids = display_order(self.s.project, c)
        if not ids:
            self.invalidate()
            self.update()
            return
        source = self.s.project.nest_source(c)
        key = (id(source), tuple(ids))
        if key != self.key:
            self.frames = []
            self.key = key
            self.sub = Project.from_dict(self.s.project.to_dict()).nest_project(c)
            self.time = None
            self.source = source
        stamp = (round(c.src_time(self.s.playhead), 4), self.mon.proxy.isChecked())
        if self.pending:
            if not self.pending.done():
                if not self.mon.ctl.playing and self.time != stamp and self.frames:
                    self.frames = []
                    self.time = None
                    self.update()
                return
            task, self.pending = self.pending, None
            old_sub, old_stamp = self.request
            # A running monitor can trail by one decode. Paused seeks must be exact.
            fresh = old_stamp == stamp or (self.mon.ctl.playing and old_stamp[1] == stamp[1]
                                            and 0 <= stamp[0] - old_stamp[0] < .25)
            if old_sub is self.sub and fresh and not task.exception():
                self.frames = task.result()
                self.time = old_stamp
        if self.time != stamp:
            if not self.mon.ctl.playing:
                self.frames = []
                self.time = None
            self.request = self.sub, stamp
            self.pending = self.pool.submit(self.decode, self.sub, ids, *stamp)
        self.update()

    def tiles(self, n):
        if not n:
            return []
        sub = getattr(self, "sub", None) or self.s.project
        ratio = sub.width / max(1, sub.height)
        def scale(cols):
            return min(self.width() / cols / ratio, self.height() / math.ceil(n / cols))
        cols = max(range(1, n + 1), key=scale)
        rows = math.ceil(n / cols)
        w, h = self.width() // cols, self.height() // rows
        return [QRect(i % cols * w, i // cols * h, w, h) for i in range(n)]

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.fillRect(self.rect(),QColor("#101010"))
        c=current(self.s)
        if not self.frames:
            painter.setPen(QColor("#aaaaaa"))
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,
                             "Loading angles…" if c else "No multi-camera clip")
        pr = self.s.project
        ids = display_order(pr, c)
        source_ids = cameras(pr, c)
        active = angle_number(pr, c) if c else 0
        for i, (tile, img, tid) in enumerate(zip(self.tiles(len(ids)), self.frames, ids), 1):
            number = source_ids.index(tid) + 1
            size=img.size().scaled(tile.size(),Qt.AspectRatioMode.KeepAspectRatio)
            r=QRect(tile)
            r.setSize(size)
            r.moveCenter(tile.center())
            painter.drawImage(r,img)
            if active == number:
                painter.setPen(QPen(QColor("#ea4133" if self.mon.ctl.playing else "#ffd451"),3))
                painter.drawRect(tile.adjusted(2,2,-2,-2))
            if layout_for(pr, c).get("overlay", True):
                text = f"{i}   {camera_name(pr, c, tid, number)}"
                metrics = painter.fontMetrics()
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, tile.width() - 20))
                label = QRect(tile.left()+5, tile.top()+5, metrics.horizontalAdvance(text)+10, 20)
                painter.fillRect(label, QColor(15, 15, 15, 195))
                painter.setPen(Qt.GlobalColor.white)
                painter.drawText(label, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for i,tile in enumerate(self.tiles(len(self.frames)),1):
                if tile.contains(event.pos()):
                    self.choose(i)
                    break
