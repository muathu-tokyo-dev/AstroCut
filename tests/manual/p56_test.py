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



from editor import packaging as pkg, ffmpeg_utils as fu
from editor.panels.project_manager import ProjectManager
from PyQt6.QtWidgets import QFileDialog
from unittest.mock import patch
import shutil, json
lut = out/"demo.cube"
lut.write_text("LUT_3D_SIZE 2\n"+"0 0 0\n"*8)
proxy = out/"proxy.mp4"
shutil.copyfile(src,proxy)
p.media[src]=fu.probe(src)
p.media[src].proxy=str(proxy)
track=p.tracks_of("video")[0].id
p.clips.extend([Clip("video",track,0.,1.,path=src,lumetri={"lut":str(lut)}),
                Clip("text",track,1.,1.,font_family="Absent Family 56")])
data,files=pkg.plan(p.to_dict(),[p.seq_id],proxies=True)
dest=pkg.collect(data,files,str(out),"Delivery",lambda:False,lambda *args:None)
root=dest.parent.rename(out/"Moved")
f=root/dest.name
manifest=root/"manifest.json"
original=manifest.read_bytes()
report=json.loads(original)
assert report["version"]==2 and report["project"]["path"]==f.name
assert not pkg.verify(f)
other=root/"Second.hcproj"
shutil.copyfile(f,other)
assert "Wrong project" in pkg.verify(other)[0]
project=Project.load(str(f))
project.clips[0].duration=2.
project.save(str(f))
assert Project.load(str(f)).clips[0].duration==2 and pkg.verify(f)==["Project modified"]
assert manifest.read_bytes()==original
(root/"Media"/proxy.name).unlink()
(root/"Media"/lut.name).write_text("edited")
issues=pkg.verify(f,set())
assert {x.split(":")[0] for x in issues}=={"Missing font","Changed media","Missing media","Project modified"}, issues
d=ProjectManager(p,src,w)
d.start(True,str(f))
for i in range(500):
    QTest.qWait(10)
    if not d.worker:
        break
assert d.report.isEnabled()
file=out/"Verification.txt"
with patch.object(QFileDialog,"getSaveFileName",return_value=(str(file),"")):
    d.report.click()
assert all(x in file.read_text(encoding="utf8") for x in issues)
d.reject()
checks=[]
try:
    pkg.verify(f,cancelled=lambda:checks.append(1) or len(checks)>=2)
    assert False
except InterruptedError:
    pass
assert manifest.read_bytes()==original and proxy.is_file() and lut.read_text().startswith("LUT")
report["version"]=1
del report["project"]
manifest.write_text(json.dumps(report))
old=pkg.verify(f)
assert "Legacy manifest" in old[0] and len(old)==3
manifest.write_text("{")
assert pkg.verify(f)==["Invalid manifest"]
manifest.unlink()
assert pkg.verify(f)==["Missing manifest"]

s.dirty=False
w.close()
print("FAILS: 0")
