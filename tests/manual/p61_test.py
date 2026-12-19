"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")



from editor.panels.scene_review import Scan
from editor import ffmpeg_utils as fu
import cv2,numpy as np
movie=str(out/"scenes.avi")
writer=cv2.VideoWriter(movie,cv2.VideoWriter_fourcc(*"MJPG"),30,(160,90))
for n in range(360):
    v=230 if n//30%2 else 15
    if n==12:
        v=240
    if n>=330:
        v=15+7*(n-330)
    writer.write(np.full((90,160,3),v,np.uint8))
writer.release()
p.media[movie]=fu.probe(movie)
v=p.tracks_of("video")[0].id
a=p.tracks_of("audio")[0].id
one=Clip("video",v,0.,12.,path=movie,link_id="l")
two=Clip("video",v,12.,2.,path=movie)
rev=Clip("video",v,14.,1.,path=movie,reverse=True)
p.clips.extend([one,two,rev,Clip("audio",a,0.,12.,path=src,link_id="l")])
s.structure()
s.select([one.id,two.id,rev.id])
base=s.history.index
from editor.panels.scene_review import review
from PyQt6.QtWidgets import QTableWidget
observed=[]
def cancel_review():
    d=app.activeModalWidget()
    if d:
        table=d.findChild(QTableWidget)
        if table and table.rowCount():
            observed.append((table.rowCount(),bool(table.cellWidget(0,2).pixmap()),table.item(0,1).text()))
            d.reject()
            return
        if len(attempts)>300:
            d.reject()
            return
    attempts.append(1)
    QTimer.singleShot(20,cancel_review)
attempts=[]
QTimer.singleShot(10,cancel_review)
review(w,True,True,.3)
assert observed and observed[0][0:2]==(11,True) and observed[0][2],observed
assert s.history.index==base
cancel=Scan(s,.3)
cancel.start()
cancel.requestInterruption()
assert cancel.wait(10000) and s.history.index==base
job=Scan(s,.3)
job.start()
assert job.wait(30000) and job.complete,job.error
assert job.skip and "reverse" in job.skip[0]
times=[x[1] for x in job.rows if x[0]==one.id]
correct=sum(any(abs(t-i)<=1/30 for t in times) for i in range(1,11))
print("Correct",correct,"missed",10-correct,"false positives",len(times)-correct)
assert correct==len(times)==10 and len(job.rows)==11
assert job.rows[0][3].shape==(72,128,3)
def stale():
    try:
        job.apply(s,[0],True,True,True)
        assert False
    except ValueError:
        assert not p.media[movie].markers and s.history.index==base
one.duration-=.2
stale()
one.duration=12.
stat=os.stat(movie)
os.utime(movie,ns=(stat.st_atime_ns,stat.st_mtime_ns+1000000000))
stale()
os.utime(movie,ns=(stat.st_atime_ns,stat.st_mtime_ns))
chosen=[i for i,row in enumerate(job.rows) if row[1]!=5]
assert job.apply(s,chosen,True,True,True)==10 and s.history.index==base+1
assert len(p.subclips)==12 and len(p.media[movie].markers)==9
assert len([x for x in p.clips if x.kind=="audio"])==10
assert not any(x.start==5 for x in p.clips)
s.undo()
assert len(s.project.clips)==4 and not s.project.subclips and not s.project.media[movie].markers
s.redo()
assert len(s.project.subclips)==12

s.dirty=False
w.close()
print("FAILS: 0")
