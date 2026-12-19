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



from editor.panels import export as ex
from editor import queue_store as store, export_settings as es
from PyQt6.QtWidgets import QPushButton,QMessageBox
from unittest.mock import patch
import json
from editor.model import Track
p.width,p.height=320,180
p.clips.append(Clip("color",p.tracks_of("video")[0].id,0.,1.,fill="#dd2200"))
cap=Track("caption","Captions")
p.tracks.append(cap)
p.clips.append(Clip("text",cap.id,0.,.8,text="Chào"))
path=out/"jobs.json"
q=ex.ExportQueue(path)
def settings(i):
    return dict(out=str(out/f"job{i}.mp4"),format="mp4_h264",range=(0.,1.),fps=30,
                size=(320,180),width=320,height=180,video=True,audio=False,captions="sidecar",
                replace=True,qc=True,effects={})
def click(j,title):
    next(b for b in j.tools.findChildren(QPushButton) if b.text()==title).click()
def wait(q):
    for i in range(1500):
        QTest.qWait(20)
        if not q.busy():return
    raise AssertionError("Queue timeout")
with patch.object(ex.ExportJob,"start",lambda self:None):
    for i in range(3):
        st=settings(i)
        q.add(p,st)
    st["effects"]["changed"]=True
    p.clips[0].fill="#ffffff"
    a,b,c=q.jobs
    click(c,"Move Up")
    assert q.pending==[c,b] and q.jobs==[a,c,b]
    click(c,"Move Down")
    click(c,"Duplicate")
    assert len(q.jobs)==4 and q.pending[0]==b
    click(q.jobs[-1],"Skip")
    assert q.pending==[b,c]
    assert not c.st["effects"]
data=json.loads(path.read_text(encoding="utf8"))
assert all("replace" not in entry["settings"] for entry in data["jobs"])
old=Path(a.st["out"])
old.write_bytes(b"ORIGINAL")
old.with_name("job0_2.srt").write_bytes(b"OLD SRT")
part=Path(es.temp_output(str(old)))
part.write_bytes(b"partial")
r=ex.ExportQueue(path)
assert not r.busy() and not r.pending
a,b,c,d=r.jobs
assert [j.state for j in r.jobs]==["Interrupted","Waiting","Waiting","Skipped"]
assert Project.from_dict(a.pd).clips[0].fill=="#dd2200"
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
    r.review(a)
assert not r.busy() and a.state=="Interrupted"
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
    r.review(a)
wait(r)
done=r.jobs[-1]
assert done.state=="Done" and done.report_rows,done.info.text()
assert Path(done.st["out"]).name=="job0_3.mp4"
assert old.read_bytes()==b"ORIGINAL" and old.with_name("job0_2.srt").read_bytes()==b"OLD SRT"
assert part.read_bytes()==b"partial" and Path(es.sidecar_path(done.st["out"])).exists()
again=ex.ExportQueue(path)
assert not again.busy() and again.jobs[-1].report_rows
file=Path(done.st["out"])
file.write_bytes(b"changed")
assert not ex.ExportQueue(path).jobs[-1].report_rows
data=json.loads(path.read_text(encoding="utf8"))
data["jobs"][-1]["state"]="Checking"
path.write_text(json.dumps(data))
resume=ex.ExportQueue(path)
assert resume.jobs[-1].state=="Interrupted" and not resume.busy()
b=resume.jobs[1]
b.st["effects"]={"lut":{"on":True,"path":str(out/"missing.cube")}}
resume.review(b)
assert "LUT" in b.info.text() and not resume.busy()
b.st["effects"]={}
offline=Project.from_dict(b.pd)
offline.clips[0].path=str(out/"offline.mov")
b.pd=offline.to_dict()
resume.review(b)
assert "Offline" in b.info.text()
paused=ex.ExportQueue(out/"paused.json")
paused.pause.click()
paused.add(p,settings(20))
assert not paused.busy() and paused.pending
paused.close()
opened=ex.ExportQueue(out/"paused.json")
assert opened.jobs[0].state=="Waiting" and not opened.busy()
path.write_text("{broken")
broken=ex.ExportQueue(path)
assert not broken.jobs and not broken.busy() and broken.path is None
assert path.read_text()=="{broken"

s.dirty=False
w.close()
print("FAILS: 0")
