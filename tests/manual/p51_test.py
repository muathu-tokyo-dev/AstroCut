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


from editor import ffmpeg_utils as fu, video_format as vf
from editor.panels.export import ExportJob
from editor.panels.new_sequence import NewSequenceDialog
from editor.render import Renderer
import cv2
import numpy as np

legacy=Project.from_dict(dict(version=2,clips=[]))
assert not vf.enabled(legacy)
dlg=NewSequenceDialog(w,"SDR",240,180,25,dict(par="HD Anamorphic 1080 (1.333)"),settings_only=True)
dlg.sdr.setChecked(True)
p.settings=dlg.values()["settings"]
assert vf.enabled(p) and vf.par(p)==vf.Fraction(4,3)
dlg.grab().save(str(out/"settings51.png"))
p.width,p.height,p.fps=240,180,25
dlg.reject()
path=str(out/"anamorphic.mp4")
def make(filters, path, order=None):
    cmd=[fu.FFMPEG,"-v","error","-y","-f","lavfi","-i",filters,"-pix_fmt","yuv420p",
         "-c:v","libx264","-crf","10","-color_range","tv","-colorspace","bt709",
         "-color_primaries","bt709","-color_trc","bt709"]
    if order:
        cmd += ["-flags","+ilme+ildct","-x264-params",order+"=1"]
    fu.run(cmd+[path],check=True)
    p.media[path]=fu.probe(path)
    p.clips=[Clip("video",p.tracks_of("video")[-1].id,0.,1.,path=path)]
    return p.media[path]
m=make("color=black:s=240x180:r=25:d=1,geq=lum='if(lt(pow((X-120)*4/3,2)+pow(Y-90,2),3600),235,16)':cb=128:cr=128,setsar=4/3",path)
assert vf.source_par(m)==4/3,m
def frame(pr,exp=False,t=0.):
    r=Renderer(export=exp)
    try:
        img,arr=r.render(pr,t,pr.width,pr.height)
        return arr.copy()
    finally:
        r.clear()
def export(name):
    st=dict(out=str(out/name),format="mp4_h264",size=(p.width,p.height),range=(0.,1.),
            fps=25,preset="veryfast",crf=12,hw="",audio=False,loudnorm=False)
    job=ExportJob(p.to_dict(),st)
    done=[]
    job.done.connect(lambda ok,msg:done.append((ok,msg)))
    job.run()
    assert done and done[0][0],done
    return fu.probe(st["out"])
w.source.load(m)
assert abs(w.source.view.aspect-16/9)<.001 and w.source.managed
a=frame(p)
assert np.array_equal(a,frame(Project.from_dict(p.to_dict()),True))
def circle(arr):
    screen=cv2.resize(arr,(320,180))
    y,x=np.where(screen[:,:,0]>127)
    assert abs(int(np.ptp(x))-int(np.ptp(y)))<=2
    assert screen[90,160,0]>248 and screen[0,0,0]<5
circle(a)
m=export("result51.mp4")
assert vf.source_par(m)==4/3 and all(m.video_format[k]=="bt709" for k in ("color_space","color_primaries","color_transfer")),m
assert m.video_format["color_range"]=="tv"
r=vf.reader(m)
circle(r.frame_at(0))
r.close()
p.width=320
p.settings["par"]="Square Pixels (1.0)"
m=make("smptehdbars=size=320x180:rate=25:duration=1",str(out/"bars51.mp4"))
bars=frame(p)
assert np.array_equal(bars,frame(p,True))
w.show_panel("scopes")
w.scopes.set_frame(bars[:,:,:3])
w.scopes._redraw()
assert not w.scopes.view.pixmap().isNull()
res=export("bars51out.mp4")
reader=vf.reader(res)
decoded=reader.frame_at(0)
assert np.abs(decoded.astype(float)-bars[:,:,:3]).mean()<4
reader.close()
for mode,order in [("Upper Field First","tff"),("Lower Field First","bff")]:
    p.settings["fields"]=mode
    m=make("nullsrc=s=320x180:r=50:d=1,geq=lum='if(lt(abs(X-30-4*N),12),225,16)':cb=128:cr=128,tinterlace=mode=interleave_"+("top" if order=="tff" else "bottom"),
           str(out/(order+".mp4")),order)
    assert vf.fields(m)==order,m.video_format
    result=export("out"+order+".mp4")
    assert vf.fields(result)==order,result.video_format
    reader=vf.reader(result)
    xs=[np.where(reader.frame_at(i/50.)[90,:,0]>128)[0].mean() for i in range(10)]
    reader.close()
    print(order,result.video_format,xs)
    assert np.allclose(xs,30+4*np.arange(10),atol=1.5)

s.dirty=False
w.close()
print("FAILS: 0")
