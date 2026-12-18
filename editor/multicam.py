"""Multi-camera view. The angle grid is a monitor overlay and never enters export."""
from concurrent.futures import ThreadPoolExecutor
import math
from PyQt6.QtCore import QRect, Qt, QTimer, QEvent
from PyQt6.QtGui import QColor, QPen, QPainter
from PyQt6.QtWidgets import QApplication, QWidget, QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox
from .model import Project, MIN_CLIP
from .render import Renderer


def cameras(project, c):
    if not c or c.kind != "nest" or not c.camera:
        return []
    return [tr["id"] for tr in reversed((project.nest_source(c) or {}).get("tracks", []))
            if tr["kind"] == "video"]


def current(session):
    p,t = session.project,session.playhead
    return next((c for tr in reversed(p.visual_tracks_bottom_up()) if not tr.hidden
                 for c in p.clips_on(tr.id) if c.enabled and c.camera and c.start<=t<c.end), None)


def switch(s, c, angle, cut=False):
    if (not c or s.track_locked(c.track_id) or angle==c.camera
            or not 1<=angle<=len(cameras(s.project,c))):
        return False
    if cut:
        t = round(s.playhead*s.project.rate)/s.project.rate
        if not c.start + MIN_CLIP <= t <= c.end - MIN_CLIP:
            return False
        c = s._split_clip(c,t)
        c.link_id = ""   # the audio master remains continuous
    c.camera = angle
    s.select([c.id], linked=False, grouped=False)
    s.commit(label="Cut to Camera" if cut else "Switch Camera", audio=False)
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
        switch(self.s,current(self.s),n,self.mon.ctl.playing)
        self.update()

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
        ids=cameras(self.s.project,c)
        if self.pending:
            if not self.pending.done():
                return
            task,self.pending=self.pending,None
            if self.key and not task.exception():
                self.frames=task.result()
                self.update()
        if not ids:
            self.invalidate()
            self.update()
            return
        source=self.s.project.nest_source(c)
        key=(id(source),tuple(ids))
        if key!=self.key:
            self.frames=[]
            self.key=key
            self.sub=Project.from_dict(self.s.project.to_dict()).nest_project(c)
            self.time=None
            self.source=source
        stamp=(round(c.src_time(self.s.playhead),4),self.mon.proxy.isChecked())
        if stamp!=self.time:
            self.time=stamp
            self.pending=self.pool.submit(self.decode,self.sub,ids,*stamp)
        self.update()

    def tiles(self,n):
        cols=max(1,math.ceil(math.sqrt(n)))
        rows=max(1,math.ceil(n/cols))
        w,h=self.width()//cols,self.height()//rows
        return [QRect(i%cols*w,i//cols*h,w,h) for i in range(n)]

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.fillRect(self.rect(),QColor("#101010"))
        c=current(self.s)
        if not self.frames:
            painter.setPen(QColor("#aaaaaa"))
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,
                             "Loading angles…" if c else "No multi-camera clip")
        for i,(tile,img) in enumerate(zip(self.tiles(len(self.frames)),self.frames),1):
            size=img.size().scaled(tile.size(),Qt.AspectRatioMode.KeepAspectRatio)
            r=QRect(tile)
            r.setSize(size)
            r.moveCenter(tile.center())
            painter.drawImage(r,img)
            if c and c.camera==i:
                painter.setPen(QPen(QColor("#ea4133" if self.mon.ctl.playing else "#ffd451"),3))
                painter.drawRect(tile.adjusted(2,2,-2,-2))
            painter.fillRect(tile.left()+5,tile.top()+5,24,20,QColor("#151515"))
            painter.setPen(Qt.GlobalColor.white)
            painter.drawText(tile.left()+12,tile.top()+20,str(i))
        painter.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for i,tile in enumerate(self.tiles(len(self.frames)),1):
                if tile.contains(event.pos()):
                    self.choose(i)
                    break
