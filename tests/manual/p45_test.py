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

from editor.color import apply_lumetri, is_identity
import cv2
import numpy as np
hsv = np.zeros((8, 360, 3), np.float32)
hsv[:,:,0] = np.arange(360)
hsv[:,:,1:] = (.6, .6)
bars = np.rint(255*cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)).astype(np.uint8)
data = {"curve_hue_sat":[[0.,0.],[.1,.5],[.9,.5],[1.,0.]]}
red = apply_lumetri(bars, data)
assert np.ptp(red[0,0]) == 0 and np.array_equal(red[0,180], bars[0,180])
from editor.color import SELECTIVE
from editor.render import Renderer
import time

gray = np.repeat(np.arange(256,dtype=np.uint8)[None,:,None],3,axis=2)
assert np.max(np.abs(red[0,-1].astype(float) - red[0,1])) <= 2
for key in SELECTIVE:
    d = {key: [[0., .75],[1.,.75]]}
    assert not is_identity(d)
    assert not np.array_equal(apply_lumetri(bars,d),bars), key
    assert np.array_equal(apply_lumetri(gray,d),gray), key
    assert np.array_equal(apply_lumetri(bars,dict(d,bypass_selective=True)),bars)
    assert is_identity({key:[[0.,.5],[1.,.5]]})
print("PASS five curves, gray, red seam, bypass and neutral")
sample = str(out / "spectrum45.png")
cv2.imencode(".png",cv2.resize(bars,(640,360)))[1].tofile(sample)
s.ensure_media(sample)
p.width,p.height=640,360
c=Clip("image",p.tracks_of("video")[0].id,0.,3.,path=sample)
p.clips.append(c)
s.structure()
s.select([c.id])
s.set_playhead(.5)
w.set_workspace("Color")
pump()
w.render_program()
panel = w.lumetri
panel.load()
assert w.scopes.frame is w.last_frame
panel.sampleRequested.emit()
assert w.program.view.pick_cb is not None
w.program.view.pick_cb(.5,.5)
w.program.view.pick_cb = None
key = panel.curve_type.currentData()
assert len(c.lumetri[key]) == 5, c.lumetri
assert abs(c.lumetri[key][2][0]-.5)<.02
panel.selective._pts()[2][1]=.1
panel.selective._emit()
panel.selective.finished.emit()
def rendered(export):
    img, arr = Renderer(export=export).render(p,.5,640,360)
    return arr.copy()
graded=rendered(False)
assert np.array_equal(graded,rendered(True))
panel.bypass_selective.click()
base=rendered(False)
assert not np.array_equal(graded,base)
panel.bypass_selective.click()
assert np.array_equal(graded,rendered(False))
panel.selective.grab().save(str(out/"curve45.png"))
panel.selective.reset()
assert key not in c.lumetri and np.array_equal(base,rendered(False))
print("PASS sampled three controls, bypass, reset, preview/export")
w.show_panel("scopes")
pump()
w.scopes.mode.setCurrentIndex(4)
w.scopes.set_frame(graded)
start=time.perf_counter()
for _ in range(10):
    w.scopes._redraw()
print("All Scopes ms per redraw:", round((time.perf_counter()-start)*100,2))
assert not w.scopes.view.pixmap().isNull()
w.scopes.grab().save(str(out / "scope45.png"))
assert np.array_equal(base,rendered(True))
s.dirty = False
w.close()
print("FAILS: 0")
