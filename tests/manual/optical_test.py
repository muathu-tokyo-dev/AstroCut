"""Exercise a selected catalog item in the real editor and encoded output (CPU runner)."""
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PyQt6.QtCore import QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

assert os.environ.get("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2]) / "out"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out / "optical.ini")
from editor import ffmpeg_utils as fu, fx_registry, optical
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, TRANSITION_PARAMS, transition_params
from editor.panels.export import ExportJob
from editor.panels.monitors import ProgramView
from editor.render import Renderer, image_view
from editor.timeline import EFFECT_MIME

kind = os.environ.get("ASTROCUT_CASE", "crash_zoom")
app = QApplication(sys.argv)
w = MainWindow()
w.resize(1420, 870)
w.show()
s, cv = w.s, w.timeline
p = s.project
p.fps = 60
p.settings["rate"] = 60
p.width, p.height = 640, 360
paths = []
for i in range(2):
    path = str(out / f"motion{i}.mp4")
    paths.append(path)
    # Moving chart, contrasting margins, a fiducial and a frame counter.
    src = (f"testsrc2=size=640x360:rate=60:duration=3,hue=h={i*160},"
           f"drawbox=x={30+i*410}:y=50:w=160:h=190:c={'cyan' if i else 'red'}:t=fill,"
           "drawgrid=w=80:h=60:t=1:c=white@0.4,drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':"
           "text='%{n}':fontcolor=white:fontsize=32:x=300:y=150:box=1:boxcolor=black,"
           "scale=1920:1080")
    fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i",src,"-c:v","libx264","-preset","ultrafast",
            "-crf","12","-pix_fmt","yuv420p",path],check=True)
    p.media[path] = fu.probe(path)
track = p.tracks_of("video")[0]
a,b = [Clip("video",track.id,i,1.,path=path,in_point=.8) for i,path in enumerate(paths)]
p.clips = [a,b]
s.structure()
w.program.quality.setCurrentIndex(0)
w.program.paused_quality.setCurrentIndex(0)
app.processEvents()
cv.pps,cv.offset = 200,0.
mime = QMimeData()
mime.setData(EFFECT_MIME, ("trans:"+kind).encode())
assert fx_registry.get("trans:"+kind).desc
_,y,h = next(row for row in cv.rows() if row[0].id == track.id)
cv.dropEvent(QDropEvent(QPointF(cv.x_of(1.)+3,y+h/2),Qt.DropAction.CopyAction,mime,
                        Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier))
assert b.trans_in and b.trans_in["type"] == kind
ed = cv.transitions
ed.select((b.id,"in"))
for ratio in (0.,1.,.5):
    ed.change(b,48,ratio)
    assert abs(b.trans_in["dur"]-.8)<1e-6 and b.trans_in.get("before",.5)==ratio
app.processEvents()
w.grab().save(str(out/"controls.png"))
for q in TRANSITION_PARAMS[kind]:
    assert w.findChild(QWidget,"TransitionParam_"+q["key"]),q
assert ed.set_progress_keys([[.25,.1],[.65,.8]])
assert abs(optical.phase(b.trans_in,.25)-.1)<1e-6
assert not ed.set_progress_keys([[.4,.2],[.4,.3]])
s.undo()
assert not s.project.clip(b.id).trans_in.get("progress_keys")
s.redo()
p = s.project
a,b = p.clip(a.id),p.clip(b.id)
assert b.trans_in["progress_keys"][1][1]==.8
ed.select((b.id,"in"))
assert ed.set_progress_keys([])
assert ed.set_param("blend",70)
project = str(out/"cut.hcproj")
p.save(project)
restored = Project.load(project)
assert restored.clip(b.id).trans_in==b.trans_in
print("PASS drop, controls, alignment, progress keys, undo/redo and project")

def mae(x,y):
    return float(cv2.absdiff(x,y).mean())

def array(renderer, state, n, size=(640,360)):
    im,pix = renderer.render(state,n/60,*size)
    return pix[:,:,:3].copy()

export = Renderer(export=True)
frames = [35,36,48,60,72,83,84]
saved = b.trans_in
samples = {}
for mode in ("cut","cross","cross_zoom",kind):
    b.trans_in = None if mode=="cut" else dict(saved,type=mode)
    images = [array(w.renderer,p,n) for n in frames]
    samples[mode] = images
    cv2.imwrite(str(out/(mode+".png")),np.hstack([cv2.resize(x,(288,162)) for x in images]))
b.trans_in = saved
for i in (0,1,6):
    assert mae(samples[kind][i],samples["cut"][i]) < 1, (i,mae(samples[kind][i],samples["cut"][i]))
for mode in ("cross","cut","cross_zoom"):
    assert mae(samples[kind][3],samples[mode][3]) > 2, mode
assert mae(samples[kind][5],samples["cut"][5]) < 9
base = transition_params(saved)
x0 = np.full((180,320,4),255,np.uint8)
x0[::10,:,:3] = 100
x0[:,::14,:3] = 30
x0[70:130,95:150,:3] = 47
x1 = np.flipud(x0).copy()
def apply(opts, position=.42):
    return optical.process(x0,x1,kind,position,opts)
assert np.array_equal(apply(base,0.),x0) and np.array_equal(apply(base,1.),x1)
for spec in TRANSITION_PARAMS[kind]:
    k = spec["key"]
    val = spec.get("hi",True)
    if spec["kind"]=="choice":
        val = next(x for x,_ in spec["choices"] if x != base[k])
    assert mae(apply(base),apply(dict(base,**{k:val}))) > .01,k
assert apply(base).min() >= 25
if kind=="crash_zoom":
    mono = apply(dict(base,prism=0,center_x=1,center_y=90))
    assert np.array_equal(mono[:,:,0],mono[:,:,2]) and mono.min()>=25
if kind=="swish_pan":
    assert apply(base,.5)[:,:,0].std()<apply(dict(base,blur=0),.5)[:,:,0].std()
    assert mae(apply(base,.35),apply(dict(base,reverse=True),.35))>1
if kind == "blur_dissolve":
    assert apply(base,.5)[:,:,0].std() < apply(dict(base,blur=0),.5)[:,:,0].std()
if kind == "light_leaks":
    assert np.array_equal(apply(base),apply(base))
    gain = cv2.subtract(apply(base),apply(dict(base,opacity=0)))
    assert gain.max()>15 and gain.std()>1
    assert not np.array_equal(gain, cv2.subtract(apply(base,.6),apply(dict(base,opacity=0),.6)))
for src in (x0,x1):
    src[:,:100] = 0
alpha = apply(base)
assert (alpha[:,:,:3]<=alpha[:,:,3:]).all() and alpha[:,:,3].min()<255
for role in ("in","out"):
    c = Clip("video",track.id,0.,1.,path=paths[0])
    setattr(c,"trans_"+role,dict(saved,dur=.4))
    p.clips=[c]
    value = array(w.renderer,p,12 if role=="in" else 48)
    assert value.max()>5
p.clips=[a,b]
b.path=a.path
b.in_point=a.in_point+a.duration
assert array(w.renderer,p,60).max()>5
b.path=paths[1]
b.in_point=0.
b.duration=.1
assert w.apply_effect_to(b,"trans:"+kind) and b.trans_in["dur"]<=.20001
assert p.transition_short(b)
b.duration,b.in_point,b.trans_in=1.,.8,saved
print("PASS visual deltas, controls, edges, alpha, same source and short handles")

# Compare the real monitor and a fresh export renderer before encoding.
for n, expected in zip(frames,samples[kind]):
    w.program.scrub.seek.emit(n/60)
    QTest.qWait(60)
    w.render_program()
    paused = image_view(w.program.view.image)[:,:,:3].copy()
    raw = array(export,restored,n)
    print("frame",n,mae(paused,expected),mae(raw,expected))
    assert mae(paused,expected)<=2 and mae(raw,expected)<=2
export.clear()
target = str(out/"check.mp4")
job = ExportJob(restored.to_dict(),dict(out=target,format="mp4_h264",size=[640,360],fps=60,
                 range=[0.,2.],audio=False,preset="veryfast",crf=12,hw="",encoder_mode="auto",qc=False))
result = []
job.done.connect(lambda ok,msg:result.append((ok,msg)))
job.run()
assert result and result[0][0],result
cap = cv2.VideoCapture(target)
decoded = {}
for i in range(120):
    ok,frame = cap.read()
    assert ok,i
    decoded[i] = frame
cap.release()
for n,ref in zip(frames,samples[kind]):
    err = mae(decoded[n],ref)
    print("H264",n,err)
    assert err<=9
print("PASS Program, scrub, encoded file")
report = {}
for mode in ("cross",kind):
    b.trans_in = dict(saved,type=mode)
    p.width,p.height = 1920,1080
    s.structure()
    bench = Renderer(export=True)
    timings = []
    for n in range(32,84):
        start = time.perf_counter()
        im,px = bench.render(p,n/60,1920,1080)
        if n>=36:
            timings.append((time.perf_counter()-start)*1000)
    bench.clear()
    # Program uses its ordinary playback budget; count delivered paints, not requests.
    w.program.view.update()
    s.set_playhead(.2)
    w.render_program()
    QTest.qWait(100)
    seen, moments = [], []
    original = ProgramView.paintEvent
    def capture(view,event):
        original(view,event)
        if w.playing and view is w.program.view and .6 <= s.playhead < 1.4:
            seen.append(round(60*s.playhead))
            moments.append(time.perf_counter())
    with patch.object(ProgramView,"paintEvent",capture):
        w.play()
        end = time.monotonic()+8
        while w.playing and s.playhead<1.55:
            QTest.qWait(4)
            assert time.monotonic()<end
        w.stop()
    assert len(set(seen))>=3,seen
    report[mode]=dict(render_count=len(timings),render_ms=np.percentile(timings,[50,95]).tolist(),
                      paint_ms=np.percentile(np.diff(moments)*1000,[50,95]).tolist(),
                      painted=len(seen),repeats=len(seen)-len(set(seen)),
                      skipped=len(set(range(36,84))-set(seen)),frames=seen)
    print("PERF",mode,report[mode])
p.width,p.height=640,360
s.structure()
s.set_playhead(.3)
w.render_program()
QTest.qWait(120)
live=[]
def compare(view,event):
    original(view,event)
    if w.playing and view is w.program.view and .65<s.playhead<1.35:
        live.append((s.playhead,image_view(view.image)[:,:,:3].copy()))
with patch.object(ProgramView,"paintEvent",compare):
    w.play()
    end=time.monotonic()+8
    while w.playing and s.playhead<1.45:
        QTest.qWait(5)
        assert time.monotonic()<end
    w.stop()
assert len(live)>=3
errors=[min(mae(img,decoded[i]) for i in range(int(t*60)-1,int(t*60)+2)) for t,img in live]
report["live"] = dict(samples=len(errors),median=float(np.median(errors)),max=max(errors))
print("PLAY vs encoded",report["live"])
(out/"timing.json").write_text(json.dumps(report,indent=2))
assert np.median(errors)<=9
w.s.dirty=False
w.close()
print("FAILS: 0")
