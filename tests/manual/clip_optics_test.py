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
from editor import ffmpeg_utils as fu, fx_registry, effects as fx
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, TRANSITION_PARAMS, transition_params
from editor.panels.export import ExportJob
from editor.panels.monitors import ProgramView
from editor.render import Renderer, image_view
from editor.timeline import EFFECT_MIME

kind = os.environ.get("ASTROCUT_CASE", "directional_blur")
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
a.duration = 2.
a.in_point = 0.
p.clips = [a]
s.structure()
w.program.quality.setCurrentIndex(0)
w.program.paused_quality.setCurrentIndex(0)
app.processEvents()
cv.pps,cv.offset = 200,0.
def mae(x,y):
    return float(cv2.absdiff(x,y).mean())

def array(renderer, state, n, size=(640,360)):
    im,pix = renderer.render(state,n/60,*size)
    return pix[:,:,:3].copy()

export = Renderer(export=True)
frames = [35,36,48,60,72,83,84]
before = array(w.renderer,p,60)
assert fx_registry.get("vfx:"+kind).desc
assert w.apply_effect_to(a,"vfx:"+kind)
e = a.effects[-1]
assert e["params"] == fx.new_effect(kind,e["id"])["params"]
chart = np.random.default_rng(7).integers(0,256,(128,192,4),dtype=np.uint8)
chart[:,:,3] = 255
def run():
    return fx.apply_stack(chart.copy(),a,1.,1.)
assert run().shape == chart.shape
for spec in fx.EFFECT_DEFS[kind]["params"]:
    if spec["kind"]=="num":
        for lim in ("lo","hi"):
            e["params"][spec["key"]] = spec[lim]
            assert run().shape==chart.shape
        e["params"][spec["key"]] = spec["default"]
if kind == "directional_blur":
    key, low, high = "length", 5, 31
    e["params"].update(direction=90,edge="mirror")
    dot = np.zeros_like(chart)
    dot[64,96] = 255
    def spread(angle,length):
        out_img = fx.directional_blur(dot,dict(e["params"],direction=angle,length=length),1.)
        return cv2.boundingRect(out_img[:,:,3])[2:]
    assert spread(90,19)==(19,1) and spread(0,9)==(1,9)
    assert fx.directional_blur(chart,e["params"],1.)[:,:,3].min()==255
    assert fx.directional_blur(chart,dict(e["params"],edge="transparent"),1.)[:,:,3].min()<255

if kind == "asc_cdl":
    from editor.color import apply_lumetri
    key, low, high = "slope_red", .5, 1.
    assert np.array_equal(run(),chart)
    ramp = np.tile(np.arange(256,dtype=np.uint8)[None,:,None],(4,1,3))
    high_contrast = apply_lumetri(ramp, {"contrast":40})
    assert high_contrast.std()>ramp.std() and np.ptp(high_contrast,axis=2).max()<=1
    assert np.ptp(apply_lumetri(chart, {"saturation":0})[:,:,:3],axis=2).max()<=1
    for zone in ("shadows","midtones","highlights"):
        curve = apply_lumetri(ramp, {"wheel_"+zone:[0,0,.3]})
        assert mae(curve,ramp)>1
    e["params"]["saturation"] = 0
    assert np.ptp(run()[:,:,:3],axis=2).max()==0
    e["params"]["saturation"] = 1

if kind == "asc_cdl":
    e["params"]["slope_red"] = .75
    fast = run()
    chart[0,0] = 0
    assert np.array_equal(run()[1:],fast[1:])
    chart[0,0,3] = 255
    e["params"]["slope_red"] = 1.
if kind == "camera_shake":
    key, low, high = "amount", 20, 100
    params = e["params"]
    assert np.array_equal(run(),run()) and run()[:,:,3].min()==255
    assert mae(run(),fx.camera_shake(chart,dict(params,seed=40),1.,1.))>1
    assert mae(run(),fx.camera_shake(chart,params,1.,1.2))>1
    assert np.array_equal(chart,fx.camera_shake(chart,dict(params,amount=0),1.,1.))

if kind == "glow":
    key, low, high = "intensity", 80, 190
    glyph = np.zeros_like(chart)
    glyph[40:80,80:105] = 255
    def halo(**opts):
        return fx.glow(glyph,dict(e["params"],**opts),1.)
    assert halo()[60,75,3]>0 and halo(radius=0)[60,75,3]==0
    assert halo(intensity=150)[60,75,3]>halo(intensity=50)[60,75,3]
    assert np.array_equal(halo(threshold=100),glyph)
    assert fx.blur_pad(a,1.,1.)>=54

if kind == "video_glitch":
    key, low, high = "amount", 20, 100
    params = e["params"]
    assert np.array_equal(run(),run())
    assert np.array_equal(fx.video_glitch(chart,params,1.,.4),chart)
    assert mae(run(),fx.video_glitch(chart,params,1.,1.15))>1
    assert mae(run(),fx.video_glitch(chart,dict(params,seed=77),1.,1.))>1
    assert mae(run(),fx.video_glitch(chart,dict(params,split=0),1.,1.))>1

attr = fx.fx_attr(e,key)
a.keyframes[attr] = [[0.,low],[2.,high]]
assert abs(fx.resolved_params(a,e,1.)[key]-(low+high)/2)<1e-5
original = run()
assert mae(original,chart)>1
e["on"] = False
assert np.array_equal(run(),chart)
e["on"] = True
e["mask"] = {"opacity":0.}
assert np.array_equal(run(),chart)
del e["mask"]
other = fx.new_effect("threshold","test")
a.effects = [other,e]
one = run()
a.effects.reverse()
assert mae(one,run())>.01
a.effects = [e]
chart[:,:60] = 0
alpha = run()
assert (alpha[:,:,:3]<=alpha[:,:,3:]).all()
s.commit(label="Animate")
s.undo()
assert attr not in s.project.clip(a.id).keyframes
s.redo()
p = s.project
a = p.clip(a.id)
e = a.effects[-1]
assert attr in a.keyframes
project = str(out/"cut.hcproj")
p.save(project)
restored = Project.load(project)
assert restored.clip(a.id).effects == a.effects
samples = {kind:[array(w.renderer,p,n) for n in frames]}
assert mae(samples[kind][3],before)>1
cv2.imwrite(str(out/(kind+".png")),np.hstack([cv2.resize(x,(288,162)) for x in samples[kind]]))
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
for mode in ("none",kind):
    e["on"] = mode==kind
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
