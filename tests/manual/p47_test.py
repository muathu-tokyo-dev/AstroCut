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


from editor import tracking, effects, fx_presets, sound
from editor.model import MASK_DEFAULT
from PyQt6.QtWidgets import QComboBox
import numpy as np
import cv2
import copy

movie = str(out / "occlusion.avi")
enc = cv2.VideoWriter(movie, cv2.VideoWriter_fourcc(*"MJPG"), 20, (320,180))
rng = np.random.default_rng(47)
patch = rng.integers(0,255,(40,40,3),dtype=np.uint8)
for i in range(50):
    frame = np.zeros((180,320,3),np.uint8)
    if not 16 <= i <= 23:
        frame[70:110,40+i*2:80+i*2] = patch
    enc.write(frame)
enc.release()
loss = []
box = (60/320,.5,48/320,48/180)
rows = tracking.track(movie,0,2,box,lost=lambda *row: loss.append(row))
assert len(rows)==16 and abs(loss[0][0]-.8)<.01, (len(rows),loss)
assert not tracking.track(movie,0,2,box,cancelled=lambda:True)
s.import_files([movie,src])
vid = p.tracks_of("video")[0].id
c = s.place_media(movie,0,None,audio=False,vtrack=vid)[0]
c.mask = dict(MASK_DEFAULT,x=box[0],y=.5,w=box[2],h=box[3])
c.keyframes["mask:x"] = [[0,box[0]],[2.3,.6]]
s.select([c.id])
s.commit()
s.set_playhead(0)
def wait_track():
    for i in range(400):
        QTest.qWait(10)
        if not w.tracking(c.id):
            return
    assert False
old = copy.deepcopy(c.keyframes)
assert w.track_mask(c.id)
w._track_jobs[c.id][0].cancel()
wait_track()
assert old==c.keyframes
assert w.track_mask(c.id)
wait_track()
assert c.keyframes["mask:x"][-1]==[2.3,.6] and len(c.keyframes["mask:x"])==17
assert abs(s.playhead-.8)<.02
s.set_playhead(1.5)
c.keyframes["mask:x"].insert(-1,[1.5,120/320])
s.commit()
assert w.track_mask(c.id, True)
wait_track()
assert any(abs(t-1.2)<.01 for t,*_ in c.keyframes["mask:x"])
s.set_playhead(1.5)
assert w.track_mask(c.id)
wait_track()
assert len(c.keyframes["mask:x"])>=40
lut = out / "look.cube"
lut.write_text("LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n")
e = effects.new_effect("curve_lut","grade")
e["params"].update(curve_master=[[0,0],[.5,.8],[1,1]],lut=str(lut))
c.effects.append(e)
key = "fx:grade:lut_intensity"
c.keyframes[key] = [[0,42],[1,80]]
ec = w.effect_controls
s.commit()
ec.rebuild()
assert key in ec.rows
ec.fx_set("grade","lut","")
assert key not in ec.rows and c.keyframes[key][0][1]==42
ec.grab().save(str(out/"hidden.png"))
ec.fx_set("grade","lut",str(lut))
assert key in ec.rows
ec.grab().save(str(out/"visible.png"))
assert fx_presets.save("Curves 47",c,["grade"])
other = Clip("video",vid,0,2)
assert fx_presets.apply(other,"Curves 47")
a = np.full((180,320,4),127,np.uint8)
a[:,:,3]=255
b = effects.apply_stack(a,c,.5,1)
assert not np.array_equal(a,b) and np.array_equal(b,effects.apply_stack(a,other,.5,1))
assert np.array_equal(b,effects.apply_stack(a,Project.from_dict(p.to_dict()).clip(c.id),.5,1))
aud = next(q for q in s.place_media(src,3,None,vtrack=vid) if q.kind=="audio")
aud.role="dialogue"
s.select([aud.id])
ec.rebuild()
eq = ec.left.findChild(QComboBox,"ClipEQ")
eq.setCurrentIndex(eq.findData("podcast"))
assert aud.eq=="podcast" and any("equalizer" in x for x in sound.clip_filters(aud))
s.dirty=False
w.close()
print("FAILS: 0")
