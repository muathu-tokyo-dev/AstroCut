"""P-100. Synthetic acceptance with exact camera/frame checks, old handoff and interrupted output."""
import ctypes
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
root = Path(sys.argv[2])/"out"/"p100"
root.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(root/"p100.ini")
from editor import ffmpeg_utils as fu, packaging, monitor_seek, queue_store
from editor.mainwindow import MainWindow
from editor.model import Clip, Track, Project, parse_srt
from editor.output_verify import FullCheck
from editor.panels.export import ExportQueue, ExportJob, FramePlan, EncoderFailure
from editor.render import Renderer
from editor.theme import apply_theme
from angle_media import source

app = QApplication(sys.argv)
apply_theme(app)
report = dict(legacy="fixture not supplied", exports={}, workers=[], ui=[], faults=[])
digest = lambda data: hashlib.sha256(data).hexdigest()
legacy = os.getenv("ASTROCUT_P100_P84")
if legacy:
    for name, expected in {
        "manifest.json":"6650e32db14b01eb50b1682f69df411725a0db02727b5ab99d6df454c214443a",
        "Media/vertical.mov":"3f7cdea8d7050cb200b42d109e95f6a0d6352252891d3a7e2fe58370865423df",
        "Portrait.hcproj":"d1e13ec266bfd247bf3d9b8dd513a7cfc1cfa5ef2335d6ba2a79d5d2b9c6f203",
    }.items():
        payload = (Path(legacy)/name).read_bytes()
        assert digest(payload)==expected
        copy = root/"P84"/name
        copy.parent.mkdir(exist_ok=True, parents=True)
        copy.write_bytes(payload)
    assert not packaging.verify(copy)
    prior = Project.load(str(copy))
    assert (prior.width,prior.height)==(180,320)
    prior.save(str(root/"reopened.hcproj"))
    assert len(Project.load(str(root/"reopened.hcproj")).clips)==len(prior.clips)
    assert digest(copy.read_bytes())==expected
    report["legacy"] = expected
    print("PASS P84 package copy",flush=True)


def worker_count():
    return [t.name for t in threading.enumerate() if t.name.startswith(("ThreadPoolExecutor", "monitor-seek"))]


before = worker_count()
w = MainWindow()
w.resize(1366,768)
w.show()
s, pm = w.s, w.program
p = s.project
p.width,p.height,p.fps = 320,180,30.
cam = [source(s, root, f"cam{i}", i) for i in range(3)]
for i,path in enumerate(cam):
    proxy = str(root/f"proxy{i}.mov")
    fu.run([fu.FFMPEG,"-v","error","-i",path,"-vf","drawbox=x=260:y=120:w=50:h=50:c=white:t=fill",
            "-af","volume=0","-c:v","libx264","-crf","12","-c:a","pcm_s16le",proxy],check=True)
    p.media[path].proxy = proxy
v = p.tracks_of("video")[-1].id
a = p.tracks_of("audio")[0].id
for i,(lo,hi,x,y) in enumerate(((0,30,0,27),(30,60,27,63),(60,120,63,120))):
    video = Clip("video",v,lo/30,(hi-lo)/30,path=cam[i],in_point=lo/30)
    video.keyframes["scale"] = [[0.,1.,"linear"],[.5,.99,"linear"]]
    p.clips.extend([video,Clip("audio",a,x/30,(y-x)/30,path=cam[i],in_point=x/30)])
vi, en = Track("caption","VI"), Track("caption","EN")
p.tracks[:0] = [vi,en]
for tr,word in ((vi,"Chào Việt Nam"),(en,"Hello")):
    p.clips.append(Clip("text",tr.id,.5,2.,text=word))
s.structure()
saved = root/"edit.hcproj"
p.save(str(saved))
snapshot = saved.read_bytes()
QTest.qWait(160)
for name in ("Graphics","Editing"):
    w.set_workspace(name,reset=True)
    QTest.qWait(160)
    tl = w.docks["timeline"]
    old = tl.height()
    for dest in (w.height()-2,w.height()-old-3):
        start = QPoint(tl.x()+tl.width()//2,tl.y()-3)
        bar = w.childAt(start)
        assert bar is w.chrome.divider
        QTest.mousePress(bar,Qt.MouseButton.LeftButton,pos=bar.mapFrom(w,start))
        end = QPoint(start.x(), dest)
        QTest.mouseMove(bar,bar.mapFrom(w,end))
        QTest.mouseRelease(bar,Qt.MouseButton.LeftButton,pos=bar.mapFrom(w,end))
        QTest.qWait(75)
        report["ui"].append([name,tl.height(),w.docks["project"].height()])
    assert max(report["ui"][-2][1:])<=36 and abs(old-tl.height())<=2
cache = w.previews
cache.close()
db = cache.location()
db.parent.mkdir(parents=True,exist_ok=True)
db.write_bytes(b"invalid database")
cache.refresh(force=True)
assert cache.read(0.,320,180) is None and list(db.parent.glob("*.corrupt"))
report["faults"].append("bad preview isolated")
pm.scrub.drag = "seek"
for i,n in enumerate([11,29,30,59,60,61]):
    pm.proxy.setChecked(bool(i%2))
    pm.scrub.seek.emit(n/30)
    app.processEvents()
pm.proxy.setChecked(False)
# Finish the last drag and its proxy repaint before injecting failure on
# release. Otherwise an older queued repaint can cancel the pending test job.
for _ in range(250):
    QTest.qWait(10)
    if not w._seeks.active and not w._render_timer.isActive():
        break
assert not w._seeks.active and not w._seeks.pending and not w._render_timer.isActive()
pm.scrub.drag = None
# A warm release no longer submits a decode. Retire the completed worker
# first so this fault test still exercises the failed-decode fallback.
w._seeks.idle.stop()
w._seeks._retire()
w._seeks.tail.result(timeout=5)
assert w._seeks.slot.reader is None
with patch.object(monitor_seek,"decode",side_effect=OSError("decoder unavailable")) as fail:
    pm.scrub.released.emit()
    for _ in range(250):
        QTest.qWait(10)
        if not w._seeks.active and not w._render_timer.isActive():
            break
    assert fail.called and not w._seeks.active and not w._seeks.pending
assert s.playhead==61/30 and not w.renderer.use_proxy
ref = Renderer()
img, data = ref.render(p,61/30,320,180)
assert np.array_equal(w.last_frame,data)
ref.clear()
report["faults"].append("seek decoder recovered")
w.s.dirty = False
w.close()
QTest.qWait(100)
print("PASS J/L, row drags, cache, proxy scrub and paused frame",flush=True)

st = dict(out=str(root/"prior.mp4"),format="mp4_h264",size=[320,180],fps=30,range=[0.,4.],audio=True,
          captions="sidecar",caption_files=[[vi.id,"vi"],[en.id,"en"]],preset="veryfast",crf=14,
          hw="",encoder_mode="auto",qc=False,replace=True)
previous = [root/("prior."+ext) for ext in ("mp4","en.srt","vi.srt")]
for f in previous:
    f.write_bytes(b"keep")
log = root/"queue.json"
queue = ExportQueue(log)
queue.pause.setChecked(True)
stamp = queue_store.fingerprints(queue_store.dependencies(p,st))
queue.add(p,st,verified=stamp)
queue.jobs[0].state = "Encoding"
queue.persist()
restored = ExportQueue(log)
job = restored.jobs[0]
assert job.state=="Interrupted" and not job.st.get("replace") and not restored.busy()


def run(job):
    result = []
    job.done.connect(lambda ok,msg: result.append((ok,msg)))
    job.run()
    assert len(result)==1
    return result[0]


with patch.object(queue_store,"changes",return_value=["Missing media"]):
    ok,msg = run(job)
    assert not ok and "Missing media" in msg
with patch.object(ExportJob,"_encode",side_effect=EncoderFailure("mock fault")):
    ok,msg = run(ExportJob(p.to_dict(),dict(st,encoder_mode="explicit",hw="h264_qsv")))
    assert not ok and "Retry" in msg
assert all(f.read_bytes()==b"keep" for f in previous)
report["faults"].extend(["interrupted queue","missing source blocked","explicit failure kept prior files"])
print("PASS interruption and failed exports",flush=True)
snapshot_project = Project.from_dict(job.pd)
for review in (False,True):
    name = "review" if review else "master"
    dest = root/(name+".mp4")
    config = dict(job.st,out=str(dest),use_proxies=review)
    candidate = ExportJob(snapshot_project.to_dict(),config)
    candidate.sources = queue_store.fingerprints(queue_store.dependencies(snapshot_project,config))
    raster = []
    original = FramePlan.picture

    def capture(plan,rend,t):
        picture = original(plan,rend,t)
        raster.append(digest(picture.tobytes()))
        return picture

    with patch.object(FramePlan,"picture",capture):
        ok,msg = run(candidate)
    assert ok, msg
    assert len(raster)==120
    plan = FramePlan(snapshot_project,config,320,180)
    renderer = Renderer(export=True)
    renderer.review_paths = candidate.review_paths
    for n in range(120):
        assert digest(plan.picture(renderer,n/30).tobytes())==raster[n],(name,n)
    renderer.clear()
    def read(flags):
        return fu.run([fu.FFMPEG,"-v","error","-xerror","-i",str(dest),*flags,"-"],check=True).stdout
    video = np.frombuffer(read(["-an","-pix_fmt","bgr24","-f","rawvideo"]),np.uint8).reshape(-1,180,320,3)
    decoded = []
    for n,frame in enumerate(video):
        code = sum(1<<i for i in range(7) if frame[10,12+20*i,0]>128)
        angle = int(np.argmax(frame[150,160]))
        assert code==n and angle==min(2,n//30), (name,n,code,angle)
        assert bool(frame[140,280].min()>220)==review
        decoded.append([code,angle])
    assert len(decoded)==120
    pcm = np.frombuffer(read(["-vn","-ar","48000","-ac","1","-f","f32le"]),"<f4")
    pulses = []
    for n in range(12000,192000,48000):
        assert np.max(abs(pcm[n-1500:n-500])) < .1
        hit = n-480+int(np.flatnonzero(abs(pcm[n-480:n+960])>.15)[0])
        assert abs(hit-n)<480
        pulses.append(hit)
    for ext,word in (("vi","Chào Việt Nam"),("en","Hello")):
        assert parse_srt(dest.with_suffix("."+ext+".srt").read_text(encoding="utf8"))==[(.5,2.5,word)]
    qc = FullCheck(config,snapshot_project.to_dict(),name)
    qc.run()
    assert qc.report["status"]=="Pass",qc.report
    report["exports"][name] = dict(raw_sha256=raster,decoded=decoded,pulses=pulses,qc=qc.report,
                                   pcm_sha256=digest(pcm.tobytes()),attempts=candidate.attempts)
    print("PASS",name, len(decoded),pulses,flush=True)
assert report["exports"]["master"]["pcm_sha256"]==report["exports"]["review"]["pcm_sha256"]
data, files = packaging.plan(snapshot_project.to_dict(),[snapshot_project.seq_id],proxies=True)
package = packaging.collect(data,files,root,"Deliver",lambda:False,lambda *_:None)
moved = package.parent.rename(root/"Moved")/package.name
assert not packaging.verify(moved)
reopened = Project.load(str(moved))
assert all(Path(f).is_file() and moved.parent in Path(f).parents for f in packaging.sources(reopened.to_dict()))
assert reopened.track(vi.id) and reopened.track(en.id)
assert saved.read_bytes()==snapshot and all(f.read_bytes()==b"keep" for f in previous)
for _ in range(100):
    if worker_count()==before:
        break
    QTest.qWait(20)
report["workers"] = [before,worker_count()]
assert before == worker_count(), report["workers"]
memory = (ctypes.c_size_t*10)()
if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(memory),ctypes.sizeof(memory)):
    report["python_peak_bytes"] = memory[1]
report["package"] = str(moved.relative_to(root))
report["hardware"] = "pending"
(root/"acceptance.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
print("PASS moved package, project and sidecars retained, CPU worker shutdown")
print("FAILS: 0")
