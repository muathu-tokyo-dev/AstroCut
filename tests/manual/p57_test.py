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



import json, platform, time, random, ctypes
import numpy as np
from editor import ffmpeg_utils as fu
from editor.render import CvReader

long_run = os.getenv("ASTROCUT_MOTION_BENCH")=="1"
seconds = 60 if long_run else 1
width,height = (1920,1080) if long_run else (640,360)
seed=57
source=str(out/"clock.mp4")
proxy=str(out/"clock-proxy.mp4")
unit=width//16
# A fixed 12-bit clock and a proxy flag stay visible during the pan.
vf=[f"crop={width}:{height}:x='mod(8*n,320)':y=0","drawbox=0:0:iw:ih/6:black:t=fill"]
for bit in range(12):
    vf.append(f"drawbox={bit*unit}:0:{unit}:ih/6:white:t=fill:enable='bitand(n,{1<<bit})'")
fu.run([fu.FFMPEG,"-v","error","-y","-f","lavfi","-i",
        f"testsrc2=size={width+320}x{height}:rate=30:duration={seconds+2}",
        "-vf",",".join(vf),"-c:v","libx264","-g","240","-sc_threshold","0","-preset","veryfast",source],check=True)
fu.run([fu.FFMPEG,"-v","error","-y","-i",source,"-vf",
        "scale=iw/2:ih/2,drawbox=iw*0.875:0:iw/16:ih/6:white:t=fill",
        "-c:v","libx264","-preset","veryfast","-g","30",proxy],check=True)
p.width,p.height=width,height
p.media[source]=fu.probe(source)
p.media[source].proxy=proxy
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,seconds+1.,path=source))
s.structure()
pump()
def clock():
    frame=w.last_frame
    h,b=frame.shape[:2]
    def bit(i):
        return int(frame[h//12,int((i+.5)*b/16),:3].mean()>127)
    return sum(bit(i)<<i for i in range(12)), bool(bit(14))

def working_set():
    if sys.platform=="win32":
        values=(ctypes.c_size_t*10)()
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(values),ctypes.sizeof(values)):
            return int(values[2])
    return None

rng=random.Random(seed)
frames=rng.sample(range(1,seconds*30),30 if long_run else 4)
frames.extend([12,11,10,9,8,9,10,11])
result=dict(source=[width,height],fps=30,gop=240,seed=seed,targets=frames,
            platform=platform.platform(),cpu=platform.processor(),python=sys.version,
            child_rss_bytes=None,cache="decoder reset vs immediate repeat, OS cache uncontrolled",
            timing="ms, offscreen synchronous repaint, decode includes seek/resize",
            wrong_frames=0,groups=[])
original=CvReader.frame_at
def decode(reader,t):
    global elapsed
    t0=time.perf_counter()
    frame=original(reader,t)
    elapsed+=time.perf_counter()-t0
    return frame

def summarize(rows):
    return {name:dict(zip(("p50","p95"),np.percentile(values,[50,95]).round(3).tolist()))
            for name,values in zip(("decode","other_render","present","total"),zip(*rows))}
CvReader.frame_at=decode
elapsed=0.
try:
    for use in (False,True):
        w._toggle_proxy(use)
        for quality in (0,1):
            w.program.paused_quality.setCurrentIndex(quality)
            pump()
            timings={"cold":[],"warm":[]}
            for n in frames:
                w.renderer.clear()
                s.set_playhead(n/30)
                for mode in timings:
                    elapsed=0.
                    start=time.perf_counter()
                    w.render_program()
                    rendered=time.perf_counter()
                    w.program.view.repaint()
                    end=time.perf_counter()
                    timings[mode].append([v*1000 for v in (elapsed,rendered-start-elapsed,end-rendered,end-start)])
                    if clock()!=(n,use):
                        result["wrong_frames"]+=1
                        print("Wrong",n,use,mode,clock())
                pump()
            result["groups"].append(dict(proxy=use,paused=["Full","1/2"][quality],
                         raster=w.program.view.render_size,rss_bytes=working_set(),
                         **{k:summarize(v) for k,v in timings.items()}))
finally:
    CvReader.frame_at=original

w._toggle_proxy(False)
w.program.paused_quality.setCurrentIndex(0)
s.set_playhead(0.)
w.program.dropped.set_enabled(True)
w.shuttle=1.
w.play()
QTest.qWait(seconds*1000)
played=s.playhead
w.stop()
pump()
result.update(dropped_frames=w.program.dropped.count,played_seconds=played,frames=int(played*30))
assert played>0 and clock()==(int(s.playhead*30+1e-4),False), (played,s.playhead,clock())
sid=p.seq_id
s.new_sequence("Offset")
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,.5,path=source,in_point=.5))
s.structure()
s.set_playhead(0.)
pump()
assert clock()==(15,False),clock()
s.switch_sequence(sid)
s.set_playhead(0.)
pump()
assert clock()==(0,False),clock()
(out/"motion.json").write_text(json.dumps(result,indent=2),encoding="utf8")
print(json.dumps(result))
assert result["wrong_frames"]==0

s.dirty=False
w.close()
print("FAILS: 0")
