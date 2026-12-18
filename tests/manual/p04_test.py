"""P-04: copy and paste keys in Effect Controls. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p04_settings.ini")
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
def shortcut(k):
    L.setFocus()
    QTest.keyClick(L, k, Qt.KeyboardModifier.ControlModifier)
    pump()

L.sel = {id(k) for owner in (vid, aud) for keys in owner.keyframes.values() for k in keys}
s.clipboard = [{"sentinel": True}]
shortcut(Qt.Key.Key_C)
check(s.clipboard == [{"sentinel": True}] and L._copied_keys, "Ctrl+C leaves Timeline clipboard alone")
s.clipboard = []
s.select([b])
s.set_playhead(12.)
pump()
shortcut(Qt.Key.Key_V)
check(vid2.keyframes.get("pos_x") == [[2., .3, "bezier", {"so": .25, "o": .3}], [3., .8, "hold"]],
      "paste at playhead, keep interpolation")
check(vid2.keyframes["scale"] == [[0., 1.1], [2.5, 1.2, "linear"], [5., 1.7]], "replace only collision")
check(aud2.keyframes.get("volume") == [[2.25, .6, "linear"]], "linked audio offset")
check(vid2.keyframes.get(target) == [[2.75, 20., "linear"]] and prop not in vid2.keyframes,
      "matching effect occurrence with new ID")
check(vid2.spatial_at(2.) == vid.spatial_at(1.) and vid2.spatial_at(2.) is not vid.spatial_at(1.),
      "independent motion path")
check(len(L.sel) == 5 and ec.rows["pos_x"][3].isChecked(), "selected pasted keys and enabled stopwatch")
check(vid2.keyframes["pos_x"][0][3] is not vid.keyframes["pos_x"][0][3], "deep copy")
s.undo()
pump()
check("pos_x" not in pr().clip(b).keyframes and not pr().clip(sound).keyframes
      and pr().clip(b).keyframes["scale"][1][1] == 1.6, "single undo for all rows")
s.redo()
s.select([b])
pump()
dest = pr().clip(b)
check(dest.keyframes[target][0][0] == 2.75, "redo")
s.set_playhead(dest.end - .5)
shortcut(Qt.Key.Key_V)
check(dest.keyframes["pos_x"][-1][0] == dest.duration + .5, "retain keys past Out")
L.pin_to_clip(False)
pump()
check(L.span()[1] == dest.duration + .5, "unpin shows hidden key")
L.pin_to_clip(True)
check(L.span()[1] == dest.duration, "pin restores clip extent")
snapshot = copy.deepcopy(dest.keyframes)
s.set_playhead(dest.end + 1)
shortcut(Qt.Key.Key_V)
check(dest.keyframes == snapshot, "outside clip is safe")
s.set_playhead(dest.start + 4)
track = pr().track(dest.track_id)
track.locked = True
shortcut(Qt.Key.Key_V)
check(dest.keyframes == snapshot and pr().clip(sound).key_at("volume", 4.25), "skip locked video, paste compatible audio")
track.locked = False
s.select([sound])
pump()
s.set_playhead(dest.start + 5)
shortcut(Qt.Key.Key_V)
check(pr().clip(sound).key_at("volume", 5.25) and set(pr().clip(sound).keyframes) == {"volume"},
      "audio-only target skips incompatible properties")
s.select([a])
s.set_playhead(3.)
pump()
shortcut(Qt.Key.Key_V)
check(pr().clip(a).key_at(prop, 3.75), "same clip keeps effect identity")
w.timeline.setFocus()
QTest.keyClick(w.timeline, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
check(bool(s.clipboard), "Timeline still copies clips")
# Use the mouse for both selection and cueing after focus was on the Timeline.
pt = next(pt for name, k, pt, where in L.key_points(pr().clip(a))
          if name == "pos_x" and k[0] == 1 and where == "lane")
QTest.mouseClick(L, Qt.MouseButton.LeftButton, pos=pt.toPoint())
QTest.keyClick(L, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
s.select([b])
w.timeline.setFocus()
pump()
ruler = ec.ruler
x = round(L.x_of(1.2) + ruler._dx())
QTest.mouseClick(ruler, Qt.MouseButton.LeftButton, pos=QPoint(x, 10))
cue = s.playhead - dest.start
count = len(pr().clips)
QTest.keyClick(app.focusWidget(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
pump()
check(L.hasFocus() and len(pr().clips) == count and dest.key_at("pos_x", cue) and len(L.sel) == 1,
      "click key / copy / new clip / click ruler / paste without inserting a Timeline clip")
restored = Project.from_dict(pr().to_dict()).clip(b)
check(restored.keyframes == dest.keyframes and restored.spatial == dest.spatial,
      "save and reopen retains keys and handles including beyond Out")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
