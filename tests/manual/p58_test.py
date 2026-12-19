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



from editor import ffmpeg_utils as fu, preview
from editor.panels.export import FramePlan, ExportJob
from editor.render import Renderer
from editor.panels.export_dialog import ExportDialog
import numpy as np
import sqlite3, shutil
p.width,p.height=1920,1080
p.media[src]=fu.probe(src)
p.media[src].proxy=str(out/"fake.mp4")
shutil.copyfile(src,p.media[src].proxy)
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,.2,path=src))
s.structure()
w._toggle_proxy(True)
path=out/"frames.sqlite"
st=dict(size=(1920,1080),format="mp4_h264",captions="burn",preview_file=str(path),
        out=str(out/"master.mp4"),range=(0.,.2),fps=30.,audio=False,video=True)
def render(full):
    job=preview.PreviewJob(p,path,[(0,6,"monitor")],full=full)
    job.run()
    assert job.count==6 and not job.error,job.error
def plan(**args):
    return FramePlan(p,{**st,**args},1920,1080)
render(False)
assert plan().cache.read(0.) is None
render(True)
original=plan(preview_file="")
reuse=plan()
a,b=Renderer(export=True),Renderer(export=True)
for n in range(6):
    t=n/30
    np.testing.assert_array_equal(original.picture(a,t),reuse.picture(b,t))
assert reuse.cache.used==6,reuse.cache.summary()
a.clear()
b.clear()
for item in (plan(crop=(1,0,0,0)),plan(alpha_only=True),plan(interp="blend"),
             plan(range=(.01,.2)),plan(effects={"name":{"on":True}})):
    assert item.cache.read(0) is None
assert reuse.cache.read(.33/30) is None
p.clips[0].opacity=.3
assert plan().cache.read(0.) is None
p.clips[0].opacity=1.
def encode(args):
    job=ExportJob(p.to_dict(),args)
    status=[]
    job.done.connect(lambda ok,msg:status.append((ok,msg)))
    job.run()
    assert status[0][0],status
    return job.preview_report
assert "Reused 6" in encode(st)
with sqlite3.connect(path) as db:
    db.execute("DELETE FROM export_frames WHERE n=1")
    db.execute("UPDATE export_frames SET image=x'ff' WHERE n=2")
db.close()
assert reuse.cache.read(1/30) is None and reuse.cache.read(2/30) is None
assert reuse.cache.read(3/30) is not None
path.unlink()
assert reuse.cache.read(4/30) is None
path.write_bytes(b"bad")
assert plan().cache.read(0.) is None
from editor.model import Track
p.tracks.append(Track("caption","Captions"))
p.clips.append(Clip("text",p.tracks[-1].id,0.,.2,text="Hi"))
assert plan(captions="sidecar").cache.reason
path.unlink()
p.clips.append(Clip("audio",p.tracks_of("audio")[0].id,0.,.2,path=src))
render(True)
burn=dict(st,audio=True,out=str(out/"burn.mp4"))
assert "Reused 6" in encode(burn)
assert not encode(dict(burn,preview_file="",out=str(out/"live.mp4")))
assert "Caption visibility" in encode(dict(burn,captions="sidecar",out=str(out/"sub.mp4")))
assert (out/"sub.srt").is_file()
def decode(file,stream,fmt):
    return fu.run([fu.FFMPEG,"-v","error","-i",str(out/file),"-map",stream,"-f",fmt,"-"],check=True).stdout
for stream,fmt in (("0:a","s16le"),("0:v","rawvideo")):
    data=decode("burn.mp4",stream,fmt)
    assert data and data==decode("live.mp4",stream,fmt)
    if fmt=="rawvideo":
        assert len(data)==1920*1080*6*3//2
d=ExportDialog(p,str(out),"Clip",parent=w)
assert not d.use_previews.isChecked() and not d.collect()["preview_file"]
d.reject()

s.dirty=False
w.close()
print("FAILS: 0")
