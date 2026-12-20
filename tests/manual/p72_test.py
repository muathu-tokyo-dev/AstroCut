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



from editor import cadence,ffmpeg_utils as fu
from editor.panels.delivery import PreflightScan
from fractions import Fraction
import time
from unittest.mock import patch
for fps in ("24","25","30000/1001","60000/1001"):
    times=[round(i*1000/Fraction(fps))+100 for i in range(300)]
    packets=[dict(pts=t) for t in reversed(times)]
    assert cadence.classify(packets,"1/1000").startswith("Constant")
    packets[0]["pts"]+=5
    assert cadence.classify(packets,"1/1000").startswith("Variable")
    del packets[1]["pts"]
    assert cadence.classify(packets,"1/1000").startswith("Unknown")
path=str(out/"variable.mp4")
fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i","testsrc2=size=160x90:r=30:d=2",
        "-vf","select='lt(n,45)+not(mod(n,2))'","-fps_mode","vfr","-c:v","libx264","-bf","2",path],check=True)
for file,mode in ((src,"Constant"),(path,"Variable")):
    worker=cadence.Scan(file)
    t=time.perf_counter()
    worker.run()
    print(mode,worker.result,time.perf_counter()-t)
    assert worker.result.startswith(mode)
    with patch.object(worker,"_read",side_effect=AssertionError):
        assert cadence.scan(file,worker)==worker.result
    worker.cancel()
    try:cadence.scan(file,worker)
    except InterruptedError:pass
    else:raise AssertionError
p.media[path]=fu.probe(path)
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,1.,path=path))
w._dialog_hook=lambda d:d.accept()
assert hasattr(w.show_properties(path),"cadence")
rows=[]
worker=PreflightScan(p,dict(format="mp4_h264",range=(0.,.2),size=(160,90),fps=30.))
worker.completed.connect(rows.extend)
worker.run()
assert any("Variable" in row for row in rows),rows

s.dirty=False
w.close()
print("FAILS: 0")
