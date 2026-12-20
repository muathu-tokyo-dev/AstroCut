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



from editor import queue_store as store
from editor.panels.export import ExportQueue
from PyQt6.QtWidgets import QMessageBox
from unittest.mock import patch
import json
lut=out/"input.cube"
def write(val):
    lut.write_text("LUT_3D_SIZE 2\n"+f"{val} {val} {val}\n"*8)
write("0.2")
c=Clip("color",p.tracks_of("video")[0].id,0.,1.,lumetri={"lut":str(lut)})
p.clips.append(c)
s.select([c.id])
nest=s.nest_selected()
assert nest
setting=dict(out=str(out/"qc.mp4"),format="mp4_h264",size=(320,180),range=(0.,1.),audio=False,qc=False)
path=out/"queue.json"
q=ExportQueue(path)
q.pause.click()
q.add(p,setting)
job=q.jobs[0]
assert str(lut) in job.sources
assert store.dependencies(p,dict(setting,effects={"image":{"on":True,"path":src}}))==sorted([src,str(lut)])
try:store.fingerprints([src],lambda:True)
except InterruptedError:pass
else:raise AssertionError
data=json.loads(path.read_text(encoding="utf8"))
assert data["version"]==2
stamp=lut.stat()
write("0.8")
os.utime(lut,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
q.pause.click()
for _ in range(400):
    if not q.busy():break
    QTest.qWait(10)
assert job.state=="Interrupted" and "Changed" in job.info.text() and not Path(setting["out"]).exists()
q=ExportQueue(path)
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
    q.review(q.jobs[0])
assert len(q.jobs)==1
q.pause.click()
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
    q.review(q.jobs[0])
assert len(q.jobs)==2 and q.jobs[-1].sources!=job.sources
data.update(version=1,jobs=data["jobs"]*100+[{}])
path.write_text(json.dumps(data))
q=ExportQueue(path)
assert len(q.jobs)==100 and not q.busy() and q.jobs[0].sources is None
assert next(out.glob("queue.json.*.bak")).read_bytes()==path.read_bytes()
lut.unlink()
assert store.changes(job.sources,store.fingerprints([str(lut)]))[0].startswith("Missing")

s.dirty=False
w.close()
print("FAILS: 0")
