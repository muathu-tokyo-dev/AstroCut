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



from editor import ffmpeg_utils as fu, packaging as pkg, replacement as rr
from editor.render import Renderer
from unittest.mock import patch
import copy, numpy as np
from types import SimpleNamespace
p.media[src]=fu.probe(src)
p.width,p.height=1280,720
c=Clip("video",p.tracks_of("video")[0].id,1.,.4,path=src,in_point=.5,link_id="pair",lumetri={"exposure":.15})
c.keyframes["scale"]=[[0.,1.],[.3,1.05]]
audio=Clip("audio",p.tracks_of("audio")[0].id,1.,.4,path=src,in_point=.5,link_id="pair")
p.clips.extend([c,audio])
s.structure()
old=copy.deepcopy(c)
target=out/"replace.mov"
def frame(pr):
    r=Renderer(export=True)
    img,px=r.render(pr,1.,1280,720)
    result=px.copy()
    r.clear()
    return result
before=frame(p)
def fails(error,*args):
    try:
        rr.replace(s,c,target,3,*args)
    except error:
        assert c==old
        return
    assert False
with patch.object(rr.shutil,"disk_usage",return_value=SimpleNamespace(free=0)):
    fails(OSError)
fails(InterruptedError,lambda i,n:i==1)
assert not target.exists()
rr.replace(s,c,target,3)
assert c.in_point==.1 and c.link_id==audio.link_id and audio.path==src
err=np.abs(before.astype(float)-frame(p)).mean()
print("ProRes mean error",err)
assert err<7
s.undo()
assert s.project.clip(old.id)==old
s.redo()
p=s.project
c=p.clip(old.id)
p.clips.remove(p.clip(audio.id))
assert src not in w.project_panel.unused_media()
assert src in pkg.plan(p.to_dict(),[p.seq_id])[1]
p.clips.append(audio)
s._trim_start(c,c.start-2/30)
s._trim_end(c,c.end+2/30)
s.structure()
data,files=pkg.plan(p.to_dict(),[p.seq_id])
assert src in files and str(target) in files
dest=pkg.collect(data,files,str(out),"Move",lambda:False,lambda *args:None)
moved=dest.parent.rename(out/"Transport")/dest.name
s.reset(Project.load(str(moved)),str(moved))
c=s.project.clip(old.id)
assert Path(c.unrendered["path"]).parent==moved.parent/"Media"
Path(c.path).unlink()
keys=copy.deepcopy(c.keyframes)
cut=(c.start,c.duration)
rr.restore(s,c)
assert (c.start,c.duration)==cut and c.keyframes==keys and c.lumetri==old.lumetri
assert abs(c.in_point-(.5-2/30))<1e-7
assert c.link_id==s.project.clip(audio.id).link_id and c.path==s.project.clip(audio.id).path
p=s.project
old=copy.deepcopy(c)
fails(ValueError)

s.dirty=False
w.close()
print("FAILS: 0")
