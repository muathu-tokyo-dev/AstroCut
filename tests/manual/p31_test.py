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
import numpy as np
from editor import clip_tools as ct, multicam as mc, livemix, ffmpeg_utils as fu
from editor.render import Renderer
second=str(out/"angle2.mp4")
assert fu.run([fu.FFMPEG,"-v","error","-y","-f","lavfi","-i","color=blue:s=320x180:d=3","-c:v","libx264",second]).returncode==0
m,n=s.ensure_media(src),s.ensure_media(second)
clips=[Clip("video","",0.,3.,path=x.path) for x in (m,n)]
sid=ct.merge(s,clips,"In Points",clips[1],0,"Two cameras","",multicam=True,master=clips[0])
c=s.place_sequence(sid,0.)
s.structure()
assert c.camera==1 and len(mc.cameras(p,c))==2
assert p.seq_meta(sid)["multicam"]
s.set_playhead(.5)
w.activateWindow()
w.show_panel("program")
w.program.mc.click()
grid=w.program.cameras
for _ in range(100):
    QTest.qWait(40)
    if len(grid.frames)==2:
        break
assert len(grid.frames)==2
grid.setFocus()
pump()
key=livemix.keys(p)
version=s.audio_version
r=Renderer()
def pixel(renderer,pr,t):
    img,arr=renderer.render(pr,t,320,180)
    return arr[90,160,:3].copy()
a=pixel(r,p,.5)
QTest.keyClick(grid,Qt.Key.Key_2)
assert c.camera==2 and len(p.clips)==2
b=pixel(r,p,.5)
assert b[0]>235 and b[2]<15 and not np.array_equal(a,b)
assert np.array_equal(b,pixel(Renderer(export=True),p,.5))
def master():
    wav=out/"master31.wav"
    result=fu.run(fu.build_audio_mix_command(p,str(wav),str(out)))
    assert result.returncode==0
    return wav.read_bytes()
original=master()
w._begin(False)
QTest.keyClick(grid,Qt.Key.Key_1)
QTest.qWait(120)
assert w.playing and s.playhead>.5
w.stop()
assert original==master()
assert len(p.clips)==3 and mc.current(s).camera==1
assert np.array_equal(pixel(r,p,.5),a)
assert key==livemix.keys(p) and version==s.audio_version
assert len(fu.audible_clips(p))==1
q=Project.from_dict(p.to_dict())
assert q.seq_meta(sid)["multicam"] and [x.camera for x in q.clips if x.camera]==[2,1]
p.track(c.track_id).locked=True
assert not mc.switch(s,c,1)
p.track(c.track_id).locked=False
QTest.qWait(400)
w.program.grab().save(str(out/"camera31.png"))
s.undo()
assert len(s.project.clips)==2
s.redo()
assert len(s.project.clips)==3
w.program.mc.click()
s.dirty = False
w.close()
print("FAILS: 0")
