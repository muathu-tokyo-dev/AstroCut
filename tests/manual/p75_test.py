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


out=out/"p75"
out.mkdir()
from editor import through,cadence,ffmpeg_utils as fu
from editor.render import Renderer
from time import perf_counter
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
m=s.ensure_media(src)
track=p.tracks_of("video")[0]
a,b=Clip("video",track.id,0.,1.,path=src),Clip("video",track.id,1.,1.,path=src,in_point=1.)
temp=SimpleNamespace(media=p.media,clips=[a,b])
bars,edges=through.index(temp)
assert not bars and edges[b.id]==a.id
b.in_point=29/30
bars,edges=through.index(temp)
assert not edges and bars[b.id][0][2:]==(29,30) and bars[a.id][0][2:]==(29,30)
assert through.other(temp,a,29/30)==(b,1.)
b.path=str(out/"sample.mp4")
temp.media[b.path]=m
assert not through.index(temp)[0]
del temp.media[b.path]
temp.clips=[Clip("video",track.id,float(i),1.,path=src) for i in range(1500)]
start=perf_counter()
assert len(through.index(temp)[0])==1500
print("1500 clips ms",round((perf_counter()-start)*1000,2))
items=s.place_media(src,0.,vtrack=track.id)
for c in items:c.duration=2.
v=next(x for x in items if x.kind=="video")
v.keyframes={"opacity":[[0.,1.],[1.5,.7]]}
s.structure()
def frame():
    r=Renderer(export=True)
    try:
        frames=[]
        for t in (.1,.999,1.,1.5):
            img,view=r.render(p,t,320,180)
            frames.append(view.copy())
        return frames
    finally:r.clear()
def mix(name):
    path=str(out/name)
    fu.run(fu.build_audio_mix_command(p,path,str(out)),check=True)
    return fu.run([fu.FFMPEG,"-v","error","-i",path,"-f","s16le","-"],check=True).stdout
before=frame()
pcm=mix("original.wav")
assert pcm
can=w.timeline
can.show_duplicates=can.show_through=True
assert s.razor(1.,items)==2
rhs=next(c for c in p.clips if c.kind=="video" and c.start==1.)
assert can.through_edges[rhs.id]==v.id
with patch.object(through,"index",side_effect=AssertionError):
    can.grab()
assert not through.plan(s,v,rhs)
scan=cadence.Scan(src)
scan.run()
assert cadence.constant(src)
assert len(through.plan(s,v,rhs))==2
rhs.effects=[{"type":"test"}]
assert not through.plan(s,v,rhs)
rhs.effects=[]
rhs.trans_in={"type":"fade"}
assert not through.plan(s,v,rhs)
rhs.trans_in=None
snd=next(c for c in p.linked(rhs) if c.kind=="audio")
snd.start+=.1
assert not through.plan(s,v,rhs)
snd.start-=.1
assert through.join(s,v.id,rhs.id)
assert len(p.clips)==2 and len(p.linked(v))==2
np.testing.assert_array_equal(frame(),before)
assert pcm==mix("joined.wav")
s.undo()
assert len(s.project.clips)==4
s.redo()
assert len(s.project.clips)==2
s.dirty=False
w.close()
print("FAILS: 0")
