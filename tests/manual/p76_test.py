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


out=out/"p76"
out.mkdir()
from editor import avsync as sync,ffmpeg_utils as fu,clip_tools
from editor.render import Renderer
from editor.timecode import DF
import numpy as np
def refuse(c,mode):
    before=p.to_dict()
    try:sync.apply(s,c,mode)
    except ValueError:pass
    else:assert False
    assert before==p.to_dict()
from editor.timeline import _sync_label, _clip_tooltip
from editor.timecode import FrameClock
clock = FrameClock(60, start=3600)
assert _sync_label(236, clock) == "+3:56"
assert _sync_label(-236, clock) == "-3:56"
assert _sync_label(1267, clock) == "+21:07"
assert _sync_label(3601, clock) == "+1:00:01"
assert _sync_label(-1, FrameClock(25)) == "-0:01"
assert _sync_label(1800, FrameClock(29.97, DF)) == "+1:00:02"
move,slip="Move Into Sync","Slip Into Sync"
for base,num,den in [(25,25,1),(30,30000,1001)]:
    rate=num/den
    t=base/rate
    path=str(out/f"sync{base}.mov")
    fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i",
            f"nullsrc=s=160x90:r={num}/{den}:d=6,geq=lum='if(eq(N,{2*base}),235,16)':cb=128:cr=128",
            "-f","lavfi","-i",f"aevalsrc='if(between(t,{2*t},{2*t+.01}),0.8,0)':s=48000:d=6",
            "-c:v","libx264","-c:a","pcm_s16le",path],check=True)
    p=s.project
    p.fps=base
    p.settings["rate"]=rate
    if base==30:
        p.settings["display_format"]=DF
        assert p.clock.drop==2
    s.ensure_media(path)
    p.clips=[]
    v,a=s.place_media(path,t,in_point=t,out_point=3*t,vtrack=p.tracks_of("video")[0].id)
    s.structure()
    assert a.sync_origin==v.sync_origin==0.
    s.select([v.id,a.id])
    s.unlink_selected()
    a.start += 12/rate
    s.structure()
    assert w.timeline.sync_badges == {a.id:12, v.id:-12}
    assert "seconds:frames" in _clip_tooltip(a,p.clock,12)
    unlinked = str(out/f"unlinked-{base}.hcproj")
    p.save(unlinked)
    restored = Project.load(unlinked)
    rv, ra = restored.clip(v.id), restored.clip(a.id)
    assert rv.sync_pair_id and rv.sync_pair_id == ra.sync_pair_id
    assert restored.linked(rv) == [rv] and restored.linked(ra) == [ra]
    from editor.session import Session
    from editor.timeline import TimelineCanvas
    other = Session()
    other.reset(restored, unlinked)
    canvas = TimelineCanvas(other, w.assets)
    canvas.refresh_intervals()
    assert canvas.sync_badges == {a.id:12, v.id:-12}
    ra.start = rv.start
    other.structure()
    assert not canvas.sync_badges
    other.undo()
    assert canvas.sync_badges == {a.id:12, v.id:-12}
    other.redo()
    assert not canvas.sync_badges
    canvas.deleteLater()
    a.start = t
    s.link_selected()
    assert not a.sync_pair_id and not v.sync_pair_id
    assert not w.timeline.sync_badges
    for shift in (-12,-1,1,12):
        for mode in (move,slip):
            a.start=t+shift/rate
            a.in_point=t
            s.structure()
            assert w.timeline.sync_badges[a.id]==shift
            assert w.timeline.sync_badges[v.id]==-shift
            sync.apply(s,a,mode)
            assert not sync.badges(p)
            assert abs(a.start-(t if mode==move else t+shift/rate))<1e-8
            assert abs(a.start-a.in_point)<1e-8
            wav=str(out/f"pulse{base}_{mode}{shift}.wav")
            fu.run(fu.build_audio_mix_command(p,wav,str(out)),check=True)
            audio=fu.run([fu.FFMPEG,"-v","error","-i",wav,"-ac","1","-ar","48000","-f","s16le","-"],check=True)
            impulse=np.flatnonzero(np.frombuffer(audio.stdout,"<i2")>10000)[0]
            assert p.clock.frame(impulse/48000)==2*base,(shift,mode,impulse)
    r=Renderer(export=True)
    for n in (-1,0,1):
        image,pixels=r.render(p,(base*2+n)/rate,160,90)
        assert bool(pixels[45,80,0]>200)==(n==0)
    r.clear()
    a.start=a.in_point=t
    s._trim_start(a,t+1/rate)
    assert not sync.badges(p)
    a.start+=1/rate
    for attr,val in (("reverse",True),("remap",1.5)):
        old=getattr(a,attr)
        setattr(a,attr,val)
        refuse(a,move)
        setattr(a,attr,old)
    p.track(a.track_id).locked=True
    refuse(a,move)
    p.track(a.track_id).locked=False
    hit=Clip("audio",a.track_id,t,1/rate,path=path)
    hit.start=t+1/rate
    p.clips.append(hit)
    refuse(a,move)
    p.clips.remove(hit)
    a.start=0.
    v.start+=.5
    refuse(a,slip)
    v.start-=.5
    a.start=a.in_point+1/rate
    a.sync_origin=None
    refuse(a,move)
    sync.apply(s,a,"Set Sync Point")
    assert not sync.badges(p)
    clip_tools.synchronize(s,[a,v],"In Points",v,delta=[0.,0.])
    assert not sync.badges(p)
    a.start+=1/rate
    s.structure()
    sync.apply(s,a,move)
    s.undo()
    assert sync.badges(s.project)[a.id]==1
    s.redo()
    p=s.project
    assert not sync.badges(p)
    p.clip(a.id).start-=1/rate
    s.structure()
    original=p.seq_id
    copy=s.duplicate_sequences([original])[0]
    assert s.switch_sequence(copy) and sorted(sync.badges(p).values())==[-1,1]
    dest=str(out/f"sync{base}.hcproj")
    p.save(dest)
    assert sync.badges(Project.load(dest))==sync.badges(p)
    assert s.switch_sequence(original)
    print(base,"fps",p.clock.drop,"drop frames, alignment and round trip OK")
s.dirty=False
w.close()
print("FAILS: 0")
