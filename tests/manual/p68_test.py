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



import ctypes,json,platform,time,wave
from unittest.mock import patch
import cv2,numpy as np
from PyQt6.QtWidgets import QTreeWidget
from editor import (clip_tools,multicam,packaging,ffmpeg_utils as fu,recovery,graphics,
                    replacement,preview)
from editor.panels.export import ExportJob,ExportQueue
from editor.panels.graphic_layers import append_layer
from editor.export_qc import QualityCheck
from editor.model import Track,parse_srt
from editor.render import Renderer
from editor.panels.delivery import preflight


base=out/"p68"
base.mkdir()
report=dict(platform=platform.platform(),cpu=os.getenv("PROCESSOR_IDENTIFIER"),cores=os.cpu_count(),
            python=sys.version.split()[0],qt=app.platformName(),results={})
def working_set():
    """Current Python process only, sampled after QC."""
    if os.name!="nt":
        return None
    class Counters(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("faults",ctypes.c_uint32),
                  ("peak",ctypes.c_size_t),("working",ctypes.c_size_t),("other",ctypes.c_size_t*6)]
    row=Counters()
    handle=ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentProcess())
    assert ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(row),ctypes.sizeof(row))
    return round(row.working/1048576,1)

def record():
    (base/"acceptance.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")

def setup(name,fps=30,vertical=False):
    global root,p,media
    root=base/name
    media=root/"Originals"
    media.mkdir(parents=True)
    p=Project()
    p.width,p.height=(180,320) if vertical else (320,180)
    p.fps=float(fps)
    s.reset(p,None)
    pump()

def source(name,cam,seconds=4):
    # Independent camera colour and 7 binary frame bits in the top strip.
    # Camera-specific motion and tone, a 20 ms burst 250 ms into each second.
    path=media/(name+".mov")
    wav=media/(name+".wav")
    t=np.arange(seconds*48000)/48000.
    samples=(np.sin(2*np.pi*(440+220*cam)*t)*np.where((t%1>=.25)&(t%1<.27),18000,1400))
    with wave.open(str(wav),"wb") as stream:
        stream.setparams((1,2,48000,0,"NONE",""))
        stream.writeframes(samples.astype("<i2").tobytes())
    raw=media/(name+".avi")
    enc=cv2.VideoWriter(str(raw),cv2.VideoWriter_fourcc(*"MJPG"),p.fps,(p.width,p.height))
    assert enc.isOpened()
    for n in range(round(seconds*p.fps)):
        frame=np.full((p.height,p.width,3),32,np.uint8)
        frame[:,:,cam]=170
        for bit in range(7):
            frame[4:20,6+bit*20:22+bit*20]=245 if n>>bit&1 else 8
        x=16+(n*(cam+1)*2)%(p.width-32)
        cv2.circle(frame,(x,p.height//2),10,(240,240,240),-1)
        enc.write(frame)
    enc.release()
    fu.run([fu.FFMPEG,"-v","error","-y","-i",str(raw),"-i",str(wav),"-c:v","libx264",
            "-pix_fmt","yuv420p","-crf","12","-c:a","pcm_s16le",str(path)],check=True)
    s.ensure_media(str(path))
    return str(path)

def expected(frame,n,cam,period):
    idx=sum((int(frame[12,14+20*i,:3].mean()>110)<<i) for i in range(7))
    assert idx==n%period,(n,idx,period)
    sample=frame[31,30,:3]
    assert int(sample.argmax())==cam and int(sample.max())>115,(n,sample,cam)

def raster(pr,n,proxy=False):
    r=Renderer(export=not proxy)
    r.use_proxy=proxy
    try:
        im,px=r.render(pr,n/pr.fps,pr.width,pr.height)
        return px.copy()
    finally:
        r.clear()

def measure(path,start,duration,cam):
    pcm=fu.run([fu.FFMPEG,"-v","error","-i",str(path),"-vn","-ar","48000","-ac","1",
                "-f","f32le","pipe:1"],check=True).stdout
    y=np.frombuffer(pcm,"<f4")
    assert abs(len(y)-duration*48000)<=1024,(len(y),duration)
    window=480
    levels=np.abs(y[:len(y)//window*window].reshape(-1,window)).max(axis=1)
    hot=np.where(levels>.18)[0]
    starts=hot[np.r_[True,np.diff(hot)>3]] if len(hot) else []
    targets=np.arange(.25,start+duration,1.)
    targets=targets[targets>=start]-start
    assert len(starts)==len(targets)>0,(starts,targets)
    drift=abs(starts/100-targets)
    assert drift.max()<=.011,drift.max()
    tone=np.argmax(abs(np.fft.rfft(y[:48000])))
    assert abs(tone-(440+220*cam))<=1,tone
    return dict(samples=len(y),peak=float(abs(y).max()),pulses=len(starts),
                drift_ms=round(float(drift.max()*1000),3),tone=int(tone))

def encode(pr,tag,points,ref,angle,period,mode="none",limits=None):
    path=root/(tag+".mp4")
    start,end=limits or (0.,pr.duration())
    st=dict(out=str(path),format="mp4_h264",size=(pr.width,pr.height),range=(start,end),
            fps=pr.fps,preset="veryfast",crf=15,hw="",audio=True,arate=48000,abitrate=192,captions=mode)
    start_time=time.perf_counter()
    job=ExportJob(pr.to_dict(),st)
    done=[]
    job.done.connect(lambda ok,msg:done.append((ok,msg)))
    job.run()
    assert done and done[0][0],done
    elapsed=round(time.perf_counter()-start_time,3)
    rows=[]
    qc=QualityCheck(st)
    qc.completed.connect(rows.extend)
    qc.run()
    assert rows and all(row[-1]=="Pass" for row in rows),rows
    memory=working_set()
    metrics=measure(path,start,end-start,angle(0))
    for label in ("Integrated loudness","True peak"):
        metrics[label]=float(next(r[2] for r in rows if r[0]==label).split()[0])
    cap=cv2.VideoCapture(str(path))
    count=0
    errors=[]
    first=round(start*pr.fps)
    while True:
        ok,frame=cap.read()
        if not ok:break
        n=first+count
        expected(frame,n,angle(n),period)
        if n in ref:
            error=float(np.abs(frame.astype(float)-ref[n][:,:,:3]).mean())
            assert error<8,(n,error)
            errors.append(round(error,4))
            assert cv2.imwrite(str(root/f"{tag}-{n}-decoded.png"),frame)
        count+=1
    cap.release()
    assert count==round((end-start)*pr.fps) and len(errors)==len(points),(count,errors)
    if mode=="sidecar":
        cues=parse_srt(path.with_suffix(".srt").read_text(encoding="utf-8-sig"))
        assert cues==[(0.,1.5,"Xin chào"),(1.5,3.,"Hẹn gặp lại")],cues
    elif mode=="burn":
        assert not path.with_suffix(".srt").exists()
    print(root.name,tag,count,metrics,elapsed,max(errors))
    return dict(working_mib=memory,frames=count,qc=rows,metrics=metrics,render_s=elapsed,mae=errors)

def exercise(points,angle,period,check=lambda pr:None,portrait=False):
    s.structure()
    file=root/"original.hcproj"
    p.save(str(file))
    loaded=Project.load(str(file))
    ref={}
    result=report["results"][root.name]=dict(points=points)
    for stage,pr in [("before",loaded),("after",None)]:
        if stage=="after":
            data,files=packaging.plan(loaded.to_dict(),[loaded.seq_id],proxies=True)
            dest=packaging.collect(data,files,root,root.name,lambda:False,lambda *_:None)
            s.reset(Project(),None)
            pump()
            w.renderer.clear()
            w.program.cameras.invalidate()
            media.rename(root/"Disconnected")
            moved=dest.parent.rename(root/"Transferred")/dest.name
            assert not packaging.verify(moved)
            pr=Project.load(str(moved))
            assert all(Path(f).is_file() for f in packaging.sources(pr.to_dict()))
        check(pr)
        for n in points:
            pixels=raster(pr,n)
            expected(pixels,n,angle(n),period)
            if stage=="before":
                ref[n]=pixels
            else:
                np.testing.assert_array_equal(pixels,ref[n])
            assert cv2.imwrite(str(root/f"{stage}-{n}.png"),pixels)
        if portrait:
            limits=(.5,3.5)
            burn=encode(pr,stage+"-burn",points,ref,angle,period,"burn",limits)
            clean=Project.from_dict(pr.to_dict())
            for tr in clean.tracks_of("caption"):tr.hidden=True
            plain={n:raster(clean,n) for n in points}
            assert any(not np.array_equal(ref[n],plain[n]) for n in points)
            side=encode(pr,stage+"-sidecar",points,plain,angle,period,"sidecar",limits)
            assert side["metrics"]==burn["metrics"]
            # A global frame mean could hide missing glyphs. Check caption pixels directly.
            for n in points:
                def read(mode):
                    image=cv2.imread(str(root/f"{stage}-{mode}-{n}-decoded.png"))
                    return image.astype(float)
                def rgb(data):
                    return data[n][:,:,:3].astype(float)
                glyphs=np.abs(rgb(ref)-rgb(plain)).max(axis=2)>80
                assert glyphs.sum()>10
                for mode,target,other in (("burn",ref,plain),("sidecar",plain,ref)):
                    decoded=read(mode)[glyphs]
                    assert abs(decoded-rgb(target)[glyphs]).mean()<abs(decoded-rgb(other)[glyphs]).mean()
            result[stage+"-sidecar"]=side
            result[stage]=burn
        else:
            result[stage]=encode(pr,stage,points,ref,angle,period)
        record()
    assert result["before"]["metrics"]==result["after"]["metrics"]
    return moved

setup("Interview")
angles=[Clip("video","",0.,4.,path=source("cam"+str(i),i)) for i in range(3)]
proxy=media/"proxy.mp4"
fu.run([fu.FFMPEG,"-v","error","-i",angles[0].path,"-vf","scale=160:90","-an","-c:v","libx264",str(proxy)],check=True)
p.media[angles[0].path].proxy=str(proxy)
sid=clip_tools.merge(s,angles,"In Points",angles[0],0,"Interview","",multicam=True,master=angles[0])
s.place_sequence(sid,0.)
s.structure()
for t,angle in ((1.,2),(2.,3),(3.,1)):
    s.set_playhead(t)
    assert multicam.switch(s,multicam.current(s),angle,True)
w.renderer.clear()
w.program.cameras.invalidate()
old=angles[1].path
new=Path(old).rename(media/"reconnected.mov")
s.check_offline()
assert old in s.offline
assert s.relink(old,str(new)) and not preflight(p)
def interview(pr):
    assert any(info.proxy and Path(info.proxy).exists() for info in pr.media.values())
    expected(raster(pr,10,True),10,0,120)
exercise([0,29,30,31,59,60,61,89,90,91,119],lambda n:(n//30)%3,120,interview)

setup("Portrait",vertical=True)
path=source("vertical",1)
v=s.place_media(path,0.,vtrack=p.tracks_of("video")[-1].id)
main=next(c for c in v if c.kind=="video")
lut=media/"external.cube"
def cube(mult):
    lut.write_text("LUT_3D_SIZE 2\n"+"".join(f"{r*mult:.1f} {g*mult:.1f} {b*mult:.1f}\n"
                  for b in range(2) for g in range(2) for r in range(2)))
cube(.5)
main.lumetri={"lut":str(lut)}
tr=Track("video","Text matte")
p.tracks.insert(0,tr)
mask=Clip("text",tr.id,0.,4.,text="ABC",font_size=120)
mask.keyframes["pos_x"]=[[0.,.35],[4.,.65]]
art=Clip("shape",p.tracks_of("video")[1].id,0.,4.,shape_w=.8,shape_h=.4,fill="#ffffff")
append_layer(art,"ellipse")
logo=art.graphic_layers[-1]
logo.update(group="outer",parents=["inner","middle"],pin="Left",aspect=180/320)
art.graphic_groups={g:{"name":g} for g in ("outer","middle","inner")}
art.keyframes["layer:"+logo["id"]+":x"]=[[0.,0.],[3.,.15]]
art.track_matte=dict(track=tr.id,luma=False,reverse=False)
p.clips.extend([mask,art])
w._add_captions([(.25,2.,"Xin chào"),(2.,3.75,"Hẹn gặp lại")])
w.text_panel.from_captions()
p.transcript[0]["words"][0][2]="Chữ"
p.in_point,p.out_point=.5,3.5
s.structure()
cache=w.previews
runs,_,_=cache.plan()
task=preview.PreviewJob(p,cache.location(),runs)
task.run()
cache.refresh(True)
assert not task.error and 15 in cache.valid
original=raster(p,15)
stamp=lut.stat()
cube(.9)
os.utime(lut,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
w.refresh_media()
cache.refresh(True)
assert 15 not in cache.valid and not np.array_equal(original,raster(p,15))
def portrait(pr):
    item=pr.clip(art.id)
    layer=item.graphic_layers[-1]
    assert graphics.ancestors(layer)==["outer","middle","inner"] and layer["pin"]=="Left"
    assert item.keyframes==art.keyframes and item.track_matte["track"]==mask.track_id
    assert pr.clip(mask.id).keyframes==mask.keyframes
    assert pr.transcript[0]["words"][0][2]=="Chữ"
    assert (pr.in_point,pr.out_point)==(.5,3.5)
    baseline=Project.from_dict(pr.to_dict())
    baseline.clip(art.id).enabled=False
    baseline.clip(mask.id).enabled=False
    assert np.any(raster(pr,30)!=raster(baseline,30))
moved=exercise([15,30,59,60,61,104],lambda n:1,120,portrait,True)
project=Project.load(str(moved))
project.width+=2
project.save(str(moved))
assert packaging.verify(moved)==["Project modified"]
deps=sorted(set(packaging.sources(project.to_dict())))
assert len(deps)>=2
for file in deps:
    Path(file).rename(file+".offline")
issues=packaging.verify(moved)
assert "Project modified" in issues
assert all(any("Missing media" in issue and Path(file).name in issue for issue in issues) for file in deps),issues
report["issues"]=issues

setup("LongMix",15)
path=source("loop",2,6)
items=s.place_media(path,0.,vtrack=p.tracks_of("video")[-1].id)
clip=next(c for c in items if c.kind=="video")
s.structure()
before=raster(p,10)
replacement.replace(s,clip,media/"replace.mov",0)
assert clip.unrendered and clip.path!=path
replacement.restore(s,clip)
assert clip.path==path and np.array_equal(before,raster(p,10))
s.select([c.id for c in p.clips])
nest=s.nest_selected("Loop")
for i in range(1,20):
    s.place_sequence(nest.seq_ref,6.*i)
p.tracks_of("audio")[0].output_bus="2"
p.submixes={"2":{"fx":"Swap Channels","output":"3"},"3":{"fx":"Invert Polarity"}}
s.structure()
assert abs(p.duration()-120)<.0001
queue_path=root/"interrupted.json"
q=ExportQueue(queue_path)
with patch.object(ExportJob,"start",lambda self:None):
    q.add(p,dict(format="mp4_h264",range=(0.,120.),size=(320,180),fps=15.,out=str(root/"before.mp4")))
reopened=ExportQueue(queue_path)
assert not reopened.busy() and reopened.jobs[0].state=="Interrupted"
def buses(pr):
    assert pr.submixes==p.submixes and pr.tracks_of("audio")[0].output_bus=="2"
    assert len([c for c in pr.clips if c.kind=="nest"])==20
exercise([0,89,90,91,899,900,901,1799],lambda n:2,90,buses)
assert len(list(root.glob("*.mp4")))==2 and not reopened.busy()

setup("Recovery")
file=root/"safe.hcproj"
p.save(str(file))
original=file.read_bytes()
s.reset(p,str(file))
p.width=322
with patch("editor.model.os.replace",side_effect=OSError("Disk full")):
    try:p.save(str(file))
    except OSError:pass
    else:raise AssertionError("Expected write failure")
assert file.read_bytes()==original
for value in (324,326):
    p.width=value
    s.dirty=True
    w._autosave()
    assert not w._writer.error
folder=recovery.root()/recovery.key(str(file),"")
previous,newest=sorted(folder.glob("0*.hcproj"))
newest.write_text("{")
s.dirty=False
def choose(d):
    tree=d.findChild(QTreeWidget)
    rows={tree.topLevelItem(i).text(3):tree.topLevelItem(i) for i in range(tree.topLevelItemCount())}
    assert rows[str(newest)].isDisabled()
    tree.setCurrentItem(rows[str(previous)])
    return True
w._run_dialog=choose
recovery.recover(w)
assert s.project.width==324 and file.read_bytes()==original
report["recovery"]="Passed"
record()

s.dirty=False
w.close()
print("FAILS: 0")
