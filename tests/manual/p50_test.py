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


import ctypes
from dataclasses import asdict
import json
import platform
import tempfile
import time
import numpy as np
import cv2
from editor import clip_tools, multicam, packaging, ffmpeg_utils as fu
from editor.panels.graphic_layers import append_layer
from editor.panels.export import ExportJob
from editor.export_qc import QualityCheck
from editor.model import Track
from editor.render import Renderer

base = Path(tempfile.mkdtemp(prefix="acceptance-", dir=out))
report = dict(platform=platform.platform(), cpu=os.getenv("PROCESSOR_IDENTIFIER"),
              cores=os.cpu_count(), python=sys.version.split()[0], results={})


def ram():
    """Current process working set, excluding FFmpeg children."""
    if os.name != "nt":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                    ("peak", ctypes.c_size_t), ("working", ctypes.c_size_t),
                    ("other", ctypes.c_size_t * 6)]
    c = Counters()
    handle = ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentProcess())
    assert ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(c), ctypes.sizeof(c))
    return round(c.working / 1048576, 1)


def source(root, name, color, freq, duration=4):
    path = str(root / name)
    fu.run([fu.FFMPEG,"-v","error","-y","-f","lavfi","-i",f"color={color}:s=320x180:r=30:d={duration}",
            "-f","lavfi","-i",f"sine={freq}:d={duration}:r=48000",
            "-c:v","libx264","-c:a","aac",path],check=True)
    s.ensure_media(path)
    return path


def frames(project, points, folder, stage):
    rend = Renderer(export=True)
    snapshots = []
    try:
        for i,t in enumerate(points):
            image, pixels = rend.render(project,t,project.width,project.height)
            snapshots.append(pixels.copy())
            assert image.save(str(folder/f"{stage}-{i}.png"))
    finally:
        rend.clear()
    return snapshots


def output(pr, path, points, reference):
    st = dict(out=str(path), format="mp4_h264", size=(pr.width,pr.height), range=(0.,pr.duration()),
              fps=pr.fps, preset="veryfast", crf=17, hw="", loudnorm=False, audio=True, arate=48000,
              abitrate=160, srt=pr.width < pr.height)
    job = ExportJob(pr.to_dict(),st)
    done = []
    job.done.connect(lambda ok,msg:done.append((ok,msg)))
    t0 = time.perf_counter()
    job.run()
    dt = round(time.perf_counter()-t0,3)
    assert done and done[0][0],done
    rows = []
    qc = QualityCheck(st)
    qc.completed.connect(rows.extend)
    qc.run()
    assert rows and all(row[-1]=="Pass" for row in rows),rows
    if st["srt"]:
        assert "Xin chào" in path.with_suffix(".srt").read_text(encoding="utf-8-sig")
    levels = fu.waveform(str(path),100)
    assert len(levels)>=int(pr.duration()*100)-1
    assert all(group.max()>.01 for group in np.array_split(levels,int(pr.duration()*10)))
    cap = cv2.VideoCapture(str(path))
    errors = []
    for t,expected in zip(points,reference):
        cap.set(cv2.CAP_PROP_POS_FRAMES,round(t*pr.fps))
        ok, bgr = cap.read()
        assert ok
        errors.append(round(float(np.abs(bgr.astype(float)-expected[:,:,:3]).mean()),3))
    cap.release()
    assert max(errors)<8,errors
    return dict(render_s=dt,working_mib=ram(),qc=rows,encoded_frame_mae=errors),levels


def exercise(name, root, points):
    pr = s.project
    s.structure()
    # A marker edit must be a single reversible operation across the whole project.
    count = len(pr.markers)
    pr.markers.append(dict(t=.25,name="Review",color="Green"))
    s.commit()
    s.undo()
    assert len(s.project.markers)==count
    s.redo()
    pr = s.project
    assert len(pr.markers)==count+1
    original = root.parent/(name+".hcproj")
    pr.save(str(original))
    before = frames(pr,points,root.parent,"before")
    loaded = Project.load(str(original))
    assert loaded.to_dict()==pr.to_dict()
    first, audio = output(loaded,root.parent/"original.mp4",points,before)
    data, files = packaging.plan(loaded.to_dict(),[loaded.seq_id],proxies=True)
    dest = packaging.collect(data,files,root.parent,name,lambda:False,lambda *_:None)
    s.reset(Project(),None)
    pump()
    w.renderer.clear()
    w.program.cameras.invalidate()
    root.rename(root.parent/"Disconnected")
    moved = dest.parent.rename(root.parent/"Transferred")/dest.name
    assert not packaging.verify(moved)
    recovered = Project.load(str(moved))
    assert all(Path(p).is_file() for p in packaging.sources(recovered.to_dict()))
    after = frames(recovered,points,root.parent,"after")
    assert all(np.array_equal(x,y) for x,y in zip(before,after))
    second, sound = output(recovered,root.parent/"moved.mp4",points,after)
    assert np.allclose(audio,sound,atol=.0001)
    report["results"][name] = dict(duration=pr.duration(), points=points, original=first, moved=second)
    print(name,first["render_s"],second["render_s"],first["working_mib"],second["working_mib"],second["encoded_frame_mae"])
    (out/"acceptance.json").write_text(json.dumps(report,indent=2),encoding="utf8")


def setup(name):
    folder=base/name/"Media"
    folder.mkdir(parents=True)
    legacy=folder.parent/"legacy.hcproj"
    legacy.write_text(json.dumps(dict(version=2,width=320,height=180,fps=30.,tracks=[
        asdict(Track("video","V2")),asdict(Track("video","V1")),asdict(Track("audio","A1"))],clips=[])))
    data=json.loads(legacy.read_text())
    data["clips"]=[dict(kind="color",track_id=data["tracks"][0]["id"],start=0.,duration=1.,fill="#205080")]
    legacy.write_text(json.dumps(data))
    project=Project.load(str(legacy))
    assert len(project.clips)==1 and project.clips[0].fill=="#205080"
    project.clips.clear()
    s.reset(project,None)
    return folder,project


root,p=setup("Interview")
angles=[Clip("video","",0.,4.,path=source(root,f"camera{i}.mp4",color,440+i*220))
        for i,color in enumerate(("red","blue","green"))]
sid=clip_tools.merge(s,angles,"In Points",angles[0],0,"Interview","",multicam=True)
video=s.place_sequence(sid,0.)
s.structure()
for t,angle in ((1.,2),(2.,3),(3.,1)):
    s.set_playhead(t)
    assert multicam.switch(s,multicam.current(s),angle,True)
exercise("Interview",root,[0.,29/30,1.,59/30,2.,89/30,3.,119/30])

root,p=setup("Portrait")
p.width,p.height=180,320
path=source(root,"vertical.mp4","#303050",510)
s.place_media(path,0.,vtrack=p.tracks_of("video")[-1].id)
shape=Clip("shape",p.tracks_of("video")[0].id,0.,4.,shape_w=.8,shape_h=.23)
append_layer(shape,"text")
shape.graphic_layers[-1]["style"].update(text="Studio",font_size=64)
p.clips.append(shape)
w._add_captions([(.5,2.,"Xin chào"),(2.,3.5,"Hẹn gặp lại")])
exercise("Portrait",root,[0.,.5,59/30,2.,3.5])

root,p=setup("LongMix")
p.fps=15.
path=source(root,"mix.mp4","#117755",330,6)
v,a=Track("video","Video"),Track("audio","Sound")
items=[Clip("video",v.id,0.,6.,path=path),Clip("audio",a.id,0.,6.,path=path)]
sid=p.add_sequence("Nested",dict(width=320,height=180,fps=15.,tracks=[asdict(v),asdict(a)],
                                clips=list(map(asdict,items))))
for i in range(20):
    s.place_sequence(sid,6.*i)
p.tracks_of("audio")[0].output_bus="2"
p.submixes={"2":{"fx":"Swap Channels","output":"3"},"3":{"fx":"Invert Polarity"}}
exercise("LongMix",root,[0.,89/15,6.,60.,119.,1799/15])
s.dirty=False
w.close()
print("FAILS: 0")
