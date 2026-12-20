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



from editor import cfr,ffmpeg_utils as fu,packaging,replacement,cadence
from unittest.mock import patch
from types import SimpleNamespace
import cv2,numpy as np
movie=str(out/"vfr.mov")
fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i","nullsrc=s=64x48:r=30:d=600,geq=lum='24+6*mod(N,30)':cb=128:cr=128",
        "-f","lavfi","-i","aevalsrc='if(lt(mod(t,1),0.02),0.5,0)':s=8000:d=600",
        "-vf","select='not(eq(mod(n,4),3))'","-fps_mode","vfr","-c:v","libx264","-crf","10","-c:a","pcm_s16le",movie],check=True)
m=s.ensure_media(movie)
items=s.place_media(movie,0.,vtrack=p.tracks_of("video")[0].id)
s.structure()
dest=out/"copy.mov"
with patch.object(cfr.shutil,"disk_usage",return_value=SimpleNamespace(free=0)):
    try:cfr.convert(s,items,dest,"15")
    except OSError:pass
    else:assert False
try:cfr.convert(s,items,dest,"15",lambda:True)
except InterruptedError:pass
else:assert False
assert not dest.exists()
cfr.convert(s,items,dest,"15")
assert all(c.path==str(dest) for c in items)
scan=cadence.Scan(str(dest))
scan.run()
assert scan.result.startswith("Constant"),scan.result
cap=cv2.VideoCapture(str(dest))
count=0
while True:
    ok,img=cap.read()
    if not ok:break
    level=round((img[:,:,0].mean()/1.164+16-24)/6)
    assert abs(level-count%15*2)<=2,(level,count)
    count+=1
cap.release()
assert count==9000,count
buf=fu.run([fu.FFMPEG,"-v","error","-i",str(dest),"-vn","-f","s16le","pipe:1"],check=True).stdout
samples=np.frombuffer(buf,"<i2")
assert len(samples)==4800000
assert np.all(samples.reshape(600,8000)[:,:150]>14000)
print("frames",count,"pulses",600,scan.result)
s.undo()
assert all(c.path==movie for c in s.project.clips)
s.redo()
p=s.project
data,files=packaging.plan(p.to_dict(),[p.seq_id])
assert movie in files and str(dest) in files
bundle=packaging.collect(data,files,out,"CFR",lambda:False,lambda *_:None)
s.reset(Project.load(str(bundle)),str(bundle))
s.select([c.id for c in s.project.clips])
replacement.command(w,None,True)
assert all(Path(c.path).name=="vfr.mov" and not c.unrendered for c in s.project.clips)

s.dirty=False
w.close()
print("FAILS: 0")
