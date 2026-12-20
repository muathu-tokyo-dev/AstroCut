"""Read-only scene scan. Commit only reviewed cuts against the same timeline."""
from copy import deepcopy
import cv2
from PyQt6.QtCore import Qt,QThread,pyqtSignal
from PyQt6.QtGui import QImage,QPixmap
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QCheckBox,QTableWidget,QTableWidgetItem,
                             QLabel,QProgressBar,QDialogButtonBox,QMessageBox)

from ..model import MIN_CLIP
from ..preview import stamp
from ..render import cv_path


class Scan(QThread):
    progress=pyqtSignal(int)

    def __init__(self,s,threshold):
        super().__init__()
        self.project=s.project
        self.sid=s.project.seq_id
        self.clips=[]
        self.skip=[]
        self.rows=[]
        self.complete=False
        self.error=""
        self.threshold=threshold
        for c in s.selected_clips():
            if c.kind!="video":
                continue
            m=s.project.media.get(c.path)
            if c.reverse or c.hold>=0 or c.remap!=1 or c.keyframes.get("remap") or c.speed<=0:
                self.skip.append(c.name+" (reverse, hold or remap)")
            elif not m or m.offline or not stamp(c.path) or m.native_fps or s.track_locked(c.track_id):
                self.skip.append(c.name+" (offline, interpreted or locked)")
            else:
                self.clips.append((deepcopy(c),stamp(c.path),m.fps))

    def run(self):
        try:
            for i,(c,_,fps) in enumerate(self.clips):
                cap=cv2.VideoCapture(cv_path(c.path))
                try:
                    if not cap.isOpened():
                        raise ValueError("Cannot decode "+c.name)
                    start=round(c.in_point*fps)
                    count=round(c.source_duration*fps)
                    cap.set(cv2.CAP_PROP_POS_FRAMES,start)
                    older=prev=mid=None
                    for n in range(count):
                        if self.isInterruptionRequested():
                            return
                        ok,frame=cap.read()
                        if not ok:
                            raise ValueError("Unexpected end of "+c.name)
                        frame=cv2.resize(frame,(128,72),interpolation=cv2.INTER_AREA)
                        if n%8==0:
                            self.progress.emit(int(100*(i+n/count)/len(self.clips)))
                        if prev is not None:
                            # Require two frames of change to suppress a single flash.
                            diff=lambda a,b: cv2.norm(a,b,cv2.NORM_L1)/(255*a.size)
                            if diff(prev,mid)>self.threshold and diff(prev,frame)>self.threshold and (n==2 or diff(older,prev)<self.threshold):
                                source=(start+n-1)/fps
                                t=c.start+(source-c.in_point)/c.speed
                                if c.start+MIN_CLIP<t<c.end-MIN_CLIP:
                                    self.rows.append((c.id,round(t,6),source,prev,mid))
                        older,prev,mid=prev,mid,frame
                finally:
                    cap.release()
            self.complete=not self.isInterruptionRequested()
        except Exception as exc:
            self.error=str(exc)

    def apply(self,s,indices,cuts,markers,subclips):
        p=s.project
        if (not self.complete or p is not self.project or p.seq_id!=self.sid or
                any(p.clip(c.id)!=c or stamp(c.path)!=sig or s.track_locked(c.track_id)
                    or c.path not in p.media or p.media[c.path].fps!=fps or p.media[c.path].offline
                    or any(s.track_locked(x.track_id) for x in p.linked(c))
                    for c,sig,fps in self.clips)):
            raise ValueError("Source, range or sequence changed. Analyze again.")
        found=[(p.clip(cid),t,source) for cid,t,source,_,_ in (self.rows[i] for i in indices)]
        return s.apply_scenes(found,cuts,markers,subclips)


def review(win,cuts,markers,threshold):
    win.stop()
    job=Scan(win.s,threshold)
    d=QDialog(win)
    d.setWindowTitle("Review Scene Edits")
    d.resize(740,520)
    layout=QVBoxLayout(d)
    bar=QProgressBar()
    job.progress.connect(bar.setValue)
    layout.addWidget(bar)
    label=QLabel("Analyzing…")
    label.setWordWrap(True)
    layout.addWidget(label)
    table=QTableWidget(0,4)
    table.setHorizontalHeaderLabels(["Clip","Timecode","Before","After"])
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setColumnWidth(0,200)
    for col in range(1,4):
        table.setColumnWidth(col,145)
    layout.addWidget(table)
    subs=QCheckBox("Create bin of subclips")
    layout.addWidget(subs)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel)
    apply=buttons.button(QDialogButtonBox.StandardButton.Apply)
    apply.setEnabled(False)
    apply.clicked.connect(d.accept)
    buttons.rejected.connect(d.reject)
    layout.addWidget(buttons)
    checked=Qt.CheckState.Checked
    def show():
        if not d.isVisible():
            return
        bar.hide()
        label.setText(job.error or f"{len(job.rows)} candidates · Uncheck unwanted edits."+
                      (" Skipped: "+", ".join(job.skip) if job.skip else ""))
        if not job.complete:
            return
        table.setRowCount(len(job.rows))
        for i,(cid,t,_,left,right) in enumerate(job.rows):
            table.setRowHeight(i,78)
            item=QTableWidgetItem(next(c.name for c,_,_ in job.clips if c.id==cid))
            item.setCheckState(checked)
            table.setItem(i,0,item)
            table.setItem(i,1,QTableWidgetItem(job.project.clock.show(t)))
            for col,pixels in enumerate((left,right),2):
                pic=QLabel()
                pic.setPixmap(QPixmap.fromImage(QImage(pixels.data,128,72,384,QImage.Format.Format_BGR888)))
                table.setCellWidget(i,col,pic)
        apply.setEnabled(bool(job.rows) and (cuts or markers or subs.isChecked()))
    subs.toggled.connect(lambda on:apply.setEnabled(job.complete and bool(job.rows) and (cuts or markers or on)))
    job.finished.connect(show)
    job.start()
    try:
        if d.exec():
            indices=[i for i in range(table.rowCount()) if table.item(i,0).checkState()==checked]
            n=job.apply(win.s,indices,cuts,markers,subs.isChecked())
            win.statusBar().showMessage(f"Scene Edit Detection: {n} cut point(s)",4000)
    except ValueError as exc:
        QMessageBox.warning(win,"Scene Edit Detection",str(exc))
    finally:
        job.requestInterruption()
        job.wait()
        d.deleteLater()
