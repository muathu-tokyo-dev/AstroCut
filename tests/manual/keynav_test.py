"""Directional keyframe navigation in Effect Controls. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "keynav_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, new_id

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pr = lambda: s.project
sample = os.path.join(scratch, "sample.mp4")
s.import_files([sample])
made = s.place_media(sample, 0.0)
made2 = s.place_media(sample, 10.0)
s.structure()
pump()
vid = next(c for c in made if c.kind == "video")
aud = next(c for c in made if c.kind == "audio")
vid2 = next(c for c in made2 if c.kind == "video")
w.set_workspace("Effects")
pump(40)
ec = w.effect_controls
L = ec.lanes

from PyQt6.QtTest import QTest
from editor.effects import new_effect
import copy

aud2 = next(c for c in made2 if c.kind == "audio")
a, b, sound = vid.id, vid2.id, aud2.id
def blur(c):
    fx = new_effect("gaussian_blur", new_id())
    c.effects.append(fx)
    return "fx:" + fx["id"] + ":"
src = blur(vid)
blur(vid)
dst = blur(vid2)
blur(vid2)
s.select([a])
s.structure()
pump()
prop = next(k for k in ec.rows if k.startswith(src))
target = dst + prop[len(src):]
vid.keyframes = {"pos_x": [[1., .3, "bezier", {"so": .25, "o": .3}], [2., .8, "hold"]],
                 "scale": [[1.5, 1.2, "linear"]], prop: [[1.75, 20., "linear"]]}
vid.set_spatial_handle(1., "o", .1, .2)
aud.keyframes["volume"] = [[1.25, .6, "linear"]]
vid2.keyframes["scale"] = [[0., 1.1], [2.5, 1.6], [5., 1.7]]
s.commit()
pump()

def arrows(key):
    strip = ec.rows[key][2]
    return strip.prev, strip.nxt


def state(key):
    return tuple(btn.isEnabled() for btn in arrows(key))


s.set_playhead(.25)
ec.rebuild()
pump()
check(state("pos_x") == (False, True) and state("rotation") == (False, False), "before first / no keys")
prev, nxt = arrows("pos_x")
prev.click()
check(s.playhead == .25, "disabled arrow ignores click")
nxt.click()
check(s.playhead == 1 and state("pos_x") == (False, True), "first key")
s.set_playhead(1.5)
check(state("pos_x") == (True, True) and state("scale") == (False, False), "between keys / lone key")
check(state(prop) == (False, True) and state("@a:volume") == (True, False), "FX and linked sound independent")
arrows("pos_x")[1].click()
check(s.playhead == 2 and state("pos_x") == (True, False), "last key")
arrows("pos_x")[0].click()
check(s.playhead == 1, "previous click goes to nearest earlier key")
s.set_playhead(1.0005)
check(state("pos_x") == (False, True), "navigation tolerance")
s.set_playhead(3)
check(state("scale") == (True, False), "after last")
del vid.keyframes["scale"]
s.commit()
pump()
check(state("scale") == (False, False), "key removal")
s.undo()
pump()
s.select([a])
pump()
check(state("scale") == (True, False), "undo restores arrow")
s.set_playhead(11)
s.select([b])
pump()
check(state("scale") == (True, True), "clip-relative time")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
