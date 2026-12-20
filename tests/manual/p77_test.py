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


out=out/"p77"
out.mkdir()
import numpy as np
from editor import multicam as mc,clip_tools,flatten,ffmpeg_utils as fu
from editor.render import Renderer
from angle_media import source
p.width,p.height=320,180
angles=[Clip("video","",0.,4.,path=source(s,out,"cam"+str(i),i)) for i in range(3)]
sid=clip_tools.merge(s,angles,"In Points",angles[0],0,"Interview","",multicam=True,master=angles[0])
c=s.place_sequence(sid,0.)
s.structure()
ids=mc.cameras(p,c)
p.seq_meta(sid)["camera_layout"]=dict(order=ids[::-1],names={tid:f"C{i}" for i,tid in enumerate(ids)})
audio=mc.paired_audio(p,c)
p.track(audio.track_id).output_bus="2"
p.submixes={"2":{"fx":"Swap Channels"}}
for n,k in [(30,2),(32,3),(90,1)]:
    s.set_playhead(n/30)
    assert mc.switch(s,mc.current(s),k,True)
original=p.seq_id
def pictures(pr):
    r=Renderer(export=True)
    frames=[]
    try:
        for n in range(120):
            img,px=r.render(pr,n/30,320,180)
            cam=0 if n<30 or n>=90 else 1 if n<32 else 2
            assert np.argmax(px[150,160,:3])==cam,(n,px[150,160,:3])
            assert sum((1<<i) for i in range(7) if px[10,12+20*i,0]>128)==n,n
            frames.append(px.copy())
    finally:r.clear()
    return frames
def mix(pr,name):
    tracks=[a for a in pr.clips if a.kind=="audio"]
    assert len(tracks)==1 and pr.track(tracks[0].track_id).output_bus=="2"
    path=str(out/(name+".wav"))
    fu.run(fu.build_audio_mix_command(pr,path,str(out)),check=True)
    pcm=fu.run([fu.FFMPEG,"-v","error","-i",path,"-ac","1","-f","s16le","-"],check=True).stdout
    buf=np.frombuffer(pcm,"<i2")
    assert all(np.max(np.abs(buf[i*48000+12000:i*48000+12960]))>5000 for i in range(4))
    return pcm
p.media[angles[1].path].offline=True
assert "offline" in str(flatten.plan(p)[1])
p.media[angles[1].path].offline=False
x=next(x for x in p.packed[sid]["clips"] if x["track_id"]==ids[1])
x["start"]=1.03
assert "Gap" in str(flatten.plan(p)[1])
x["start"]=0.
c.opacity=.5
assert len(flatten.plan(p)[0])==3
c.opacity=1.
s.structure()
before=pictures(p)
for follow in (False,True):
    p=s.project
    c=next(x for x in p.clips if x.camera)
    assert mc.follow_video(s,c,follow)
    pcm=mix(p,"original"+str(follow))
    copy=flatten.duplicate(s)
    assert p.seq_id==copy and copy!=original
    assert sorted(x.angle_name for x in p.clips if x.kind=="video")==["C0","C0","C1","C2"]
    assert not any(x.camera for x in p.clips)
    np.testing.assert_array_equal(pictures(p),before)
    assert mix(p,"flat"+str(follow))==pcm
    path=str(out/f"flat{follow}.hcproj")
    p.save(path)
    q=Project.load(path)
    assert q.seq_id==copy and mix(q,"open"+str(follow))==pcm
    assert q.switch(original)
    assert all(x.camera_id in ids for x in q.clips if x.camera)
    s.undo()
    assert s.project.seq_id==original and not s.project.seq_meta(copy)
    s.redo()
    assert s.project.seq_meta(copy)
    if s.project.seq_id!=original:s.switch_sequence(original)
assert mc.switch(s,next(x for x in s.project.clips if x.camera),2)
print("120 frames, cuts 30/32/90, master and follow PCM matched")
s.dirty=False
w.close()
print("FAILS: 0")
