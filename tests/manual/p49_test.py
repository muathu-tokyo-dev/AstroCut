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


from editor import edl
from editor.panels.edl_dialog import EdlDialog
from editor.model import MediaInfo
from editor.timecode import DF,NDF
import re


def receive(path):
    # Independent simulated CMX reader. Count skipped labels directly.
    lines = path.read_text(encoding="ascii").splitlines()
    drop = lines[1]=="FCM: DROP FRAME"
    def frame(tc):
        h,m,s,f = map(int,tc.split(":"))
        assert f<30 and m<60 and s<60
        assert not (drop and m%10 and s==0 and f<2)
        return ((h*60+m)*60+s)*30+f-(2*(54*h+m-m//10) if drop else 0)
    rows=[]
    for line in lines[2:]:
        if not line or line.startswith("*"):
            continue
        num,reel,track,kind,*parts = line.split()
        assert re.fullmatch("[A-Z0-9]{1,8}",reel) and track=="V"
        duration=int(parts.pop(0)) if kind=="D" else 0
        a,b,c,d = map(frame,parts)
        assert b-a==d-c and d>=c
        rows.append((int(num),reel,duration,a,b,c,d))
    return rows


for mode in (DF,NDF):
    p.settings.update(rate=29.97,display_format=mode,start_frame=1795)
    p.fps=30
    fps=30000/1001
    v=p.tracks_of("video")[-1]
    paths=[str(out/x/"longname.mov") for x in ("A","B")]
    p.media={path:MediaInfo(path,"video",900.,320,180,fps,timecode="01:00:00;00" if mode==DF else "01:00:00:00") for path in paths}
    a,b=paths
    p.clips=[Clip("video",v.id,0.,30/fps,path=a,in_point=12/fps),
             Clip("video",v.id,30/fps,60/fps,path=b,in_point=20/fps,trans_in={"type":"cross","dur":10/fps}),
             Clip("video",v.id,90/fps,17000/fps,path=a,in_point=40/fps),
             Clip("audio",p.tracks_of("audio")[0].id,0.,1.,path=a)]
    before=p.to_dict()
    text,err,notes,reels=edl.build(p,v.id)
    assert not err and len(set(reels.values()))==2 and any("audio" in n for n in notes),err
    path=out/(mode+".edl")
    edl.write(path,text)
    rows=receive(path)
    zero=107892 if mode==DF else 108000
    assert rows==[(1,reels[a],0,zero+12,zero+37,1795,1820),
                  (2,reels[a],0,zero+37,zero+37,1820,1820),
                  (2,reels[b],10,zero+15,zero+80,1820,1885),
                  (3,reels[a],0,zero+40,zero+17040,1885,18885)],rows
    assert p.to_dict()==before
    dlg=EdlDialog(w)
    assert dlg.save.isEnabled()
    dlg.grab().save(str(out/"edl.png"))
    try:
        edl.write(path,"invalid")
        assert False
    except FileExistsError:
        assert receive(path)==rows
    p.clips[0].reverse=True
    p.clips.extend([Clip(k,v.id,700.,1.) for k in ("nest","text","shape")])
    dlg.refresh()
    assert not dlg.save.isEnabled()
    assert all(x in dlg.review.toPlainText() for x in ("nest","text","shape","retime"))
    dlg.reject()

s.dirty=False
w.close()
print("FAILS: 0")
