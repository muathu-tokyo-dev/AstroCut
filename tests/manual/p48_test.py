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


from editor import ffmpeg_utils as fu, packaging as pkg, effects
from editor.panels.project_manager import ProjectManager
from editor.render import Renderer
import json, shutil, tempfile, copy
import numpy as np

work = Path(tempfile.mkdtemp(dir=out))
root = work/"source"
root.mkdir()
a = root/"shot.mp4"
b = root/"B"/a.name
b.parent.mkdir()
fu.run([fu.FFMPEG,"-v","error","-y","-f","lavfi","-i","testsrc2=size=320x180:rate=30:duration=8",
        "-f","lavfi","-i","sine=frequency=450:sample_rate=48000:duration=8",
        "-c:v","libx264","-c:a","aac",str(a)],check=True)
shutil.copyfile(a,b)
p.width,p.height,p.fps = 320,180,30.
for path in (a,b):
    p.media[str(path)] = fu.probe(str(path))
vid = p.tracks_of("video")[0].id
aud = p.tracks_of("audio")[0].id
for start,off in [(0.,.5),(1.,6.)]:
    for kind,track in (("video",vid),("audio",aud)):
        p.clips.append(Clip(kind,track,start,1.,path=str(a),in_point=off))
lut = root/"curve.cube"
lut.write_text("LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n")
fx = effects.new_effect("curve_lut","fx")
fx["params"]["lut"]=str(lut)
p.clips.append(Clip("video",vid,2.,.5,path=str(b),speed=2.,effects=[fx],trans_in={"type":"cross","dur":.1}))
p.clips.append(Clip("text",vid,2.5,.5,text="Title",font_family="Missing P48 Font"))
snap=p.to_dict()
data,files=pkg.plan(snap,[p.seq_id])
rows=pkg.source_plan(data,files,3)
assert len(rows[0]["ranges"])==2 and len(rows)==3 and "Retime" in rows[1]["action"]
nested=copy.deepcopy(data)
nested["sequences"][0]["multicam"]=True
assert "multicamera" in pkg.source_plan(nested,files,3)[0]["action"]
def frames(pr):
    r = Renderer(export=True)
    try:
        result = []
        for t in (0.,29/30,1.,59/30):
            image, pixels = r.render(pr,t,320,180)
            result.append(pixels.copy())
        return result
    finally:
        r.clear()
def audio(pr):
    dest = str(work/"mix.wav")
    fu.run(fu.build_audio_mix_command(pr,dest,str(work)),check=True)
    return fu.waveform(dest,200)
old=frames(p)
sound=audio(p)
dlg=ProjectManager(p,str(work/"Review.hcproj"),w)
dlg.show()
dlg.transcode.click()
dlg.handles.setValue(3)
dlg.grab().save(str(out/"before48.png"))
def wait():
    for _ in range(500):
        QTest.qWait(20)
        if not dlg.worker:
            return
    assert False
dlg.start(True)
wait()
assert dlg.details.topLevelItemCount()>=4,dlg.note.text()
dlg.grab().save(str(out/"sources48.png"))
dest=pkg.collect(data,files,work,"Review",lambda:False,lambda *_:None,handles=3)
assert p.to_dict()==snap
original=dest.read_bytes()
stop=[]
try:
    pkg.collect(data,files,work,"Review",lambda:bool(stop),lambda *_:stop.append(1),handles=3)
    assert False
except InterruptedError:
    assert dest.read_bytes()==original and not list(work.glob(".astrocut-*"))
assert len(list(dest.parent.glob("Media/*.mov")))==2
root.rename(work/"unplugged")
folder=dest.parent.rename(work/"Relocated")
dest=folder/dest.name
assert not pkg.verify(dest)
dlg.start(True,str(dest))
wait()
assert "Missing font" in dlg.details.topLevelItem(0).text(0)
dlg.reject()
moved=Project.load(str(dest))
assert len(moved.media)==3 and all(Path(x).is_file() for x in pkg.sources(moved.to_dict()))
assert moved.clips[0].path!=moved.clips[2].path
assert Path(moved.clips[4].path).name=="shot_2.mp4"
errors=[np.abs(x.astype(float)-y).mean() for x,y in zip(old,frames(moved))]
print("Mean errors at edits",errors)
assert max(errors)<5
new=audio(moved)
print("Audio",len(sound),len(new),sound.mean(),new.mean())
assert abs(len(sound)-len(new))<=1 and abs(sound.mean()-new.mean())<.005
assert np.mean(abs(sound[:399]-new[:399]))<.01
(folder/"Media"/"curve.cube").write_text("changed")
(folder/"Media"/"shot_2.mp4").rename(folder/"missing.mp4")
issues=pkg.verify(dest,set())
assert len(issues)==3,issues
s.dirty=False
w.close()
print("FAILS: 0")
