"""P-38: original curves and rendered frames across trims and Add Edit."""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p38_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, Clip, keys_velocity
from editor.render import Renderer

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

import copy
import numpy as np

pr = s.project
pr.width, pr.height = 320, 180
c = Clip("color", pr.tracks_of("video")[-1].id, 0., 5.)
c.keyframes = {
    "scale": [[0., .4, "bezier"], [3., .8, "bezier"], [5., .5, "bezier"]],
    "opacity": [[0., .2, "ease_out"], [5., .9, "ease_in"]],
    "pos_x": [[0., .25, "linear"], [5., .75, "linear"]],
    "pos_y": [[0., .3, "linear"], [5., .7, "linear"]],
}
Clip.set_handle(c.keyframes["scale"], 0, "o", .65, .04)
c.set_spatial_handle(0., "o", .2, -.2, False)
c.set_spatial_handle(5., "i", -.1, .2, False)
pr.clips.append(c)
s.select([c.id])
s.structure()
s.commit()
ref = copy.deepcopy(c)
r = Renderer()

def frame(project, t):
    image, pixels = r.render(project, t, project.width, project.height)
    return pixels.copy()

def compare(clip, label):
    ts = [t for i in range(125) if clip.start <= (t := i / 25) < clip.end]
    for attr in ref.keyframes:
        error = max(abs(ref.value(attr, t) - clip.value(attr, t)) for t in ts)
        check(error < 1e-7, f"{label} {attr} max error {error:.3g}")
    check(all(abs(keys_velocity(clip.keyframes["scale"], t - clip.start)
                  - keys_velocity(ref.keyframes["scale"], t)) < 1e-6 for t in ts),
          label + " velocity")

samples = [.6, 1.72, 1.76, 2.4, 4.6]
before = [frame(pr, t) for t in samples]
cut = 1.76
h = s.history.index
s.razor(cut, [c])
right = max(pr.clips, key=lambda x: x.start)
compare(c, "left")
compare(right, "right")
check(s.history.index == h + 1, "one Add Edit")
check(all(np.array_equal(frame(pr, t), p) for t, p in zip(samples, before)), "same pixels")
path = os.path.join(out, "curves.hcproj")
pr.save(path)
saved = Project.load(path)
compare(saved.clip(right.id), "reopened")
check(all(np.array_equal(frame(saved, t), p) for t, p in zip(samples, before)), "saved pixels")
trim = copy.deepcopy(ref)
s._trim_start(trim, 40 * 1001 / 30000)
compare(trim, "fractional trim")
s._trim_start(trim, 0.)
compare(trim, "extended")
s.undo()
check(len(s.project.clips) == 1 and s.project.clip(c.id).keyframes == ref.keyframes, "undo")
s.redo()
s.select([right.id])
s.set_playhead(2.)
pump()
right = s.project.clip(right.id)
compare(right, "redo")
ec = w.effect_controls
ec.setParent(None)
ec.show()
ec.toggle_graph("scale")
lanes = ec.lanes
pump()
strip = ec.rows["scale"][2]
check(not strip.prev.isEnabled() and strip.nxt.isEnabled(), "navigation skips hidden keys")
check(all(0 <= k[0] <= right.duration for _, k in lanes.all_keys(right)), "select only visible keys")
lanes.sel = {id(right.keyframes["scale"][-2])}
for width in (560, 820, 1150):
    ec.resize(width, 720)
    ec.split.setSizes([325, width - 325])
    pump()
    check(ec.ruler._dx() >= 0, f"ruler starts before first key at {width}")
    check(ec.grab().save(os.path.join(out, f"panel_{width}.png")), f"panel {width}")
lanes.zoom(1.5)
check(lanes.sel == {id(right.keyframes["scale"][-2])}, "zoom keeps selection")
s.select([c.id])
s.set_playhead(.5)
pump()
left = s.project.clip(c.id)
strip = ec.rows["scale"][2]
check(strip.prev.isEnabled() and not strip.nxt.isEnabled(), "pinned navigation stops at Out")
lanes.pin_to_clip(False)
pump()
check(strip.nxt.isEnabled(), "unpin allows navigation past Out")
lanes.sel = {id(left.keyframes["scale"][-1])}
lanes.pin_to_clip(True)
lanes.delete_selected()
check(left.keyframes == ref.keyframes, "Delete cannot remove a hidden key")
check(all(0 <= t <= left.duration for t, x, y in left.motion_path()), "motion path clipped")
ec.close()
s.dirty = False
w.close()
print("FAILS:", len(fails))
sys.exit(bool(fails))
