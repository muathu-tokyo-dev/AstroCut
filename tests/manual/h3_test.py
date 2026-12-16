"""High-priority round 3: opacity mask + time remapping. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "h3_settings.ini")
sys.path.insert(0, app_dir)
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, MASK_DEFAULT
from editor.render import Renderer, mask_alpha

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# mask alpha
a = mask_alpha(200, 100, dict(MASK_DEFAULT))
check(a[50, 100] == 255 and a[2, 2] == 0, "ellipse: centre opaque, corner clear")
ai = mask_alpha(200, 100, {**MASK_DEFAULT, "invert": True})
check(ai[50, 100] == 0 and ai[2, 2] == 255, "invert flips")
ar = mask_alpha(200, 100, {**MASK_DEFAULT, "shape": "rect", "feather": 0.0})
check(ar[30, 60] == 255 and ar[10, 10] == 0, "rectangle mask")
soft = mask_alpha(200, 100, {**MASK_DEFAULT, "feather": 0.3})
check(0 < soft[50, 150] < 255, "feather gives a soft edge")

# render: masked layer over grey
W, H = 320, 180
pr = Project(width=W, height=H)
v1, v2 = pr.tracks_of("video")[-1], pr.tracks_of("video")[-2]
bg = Clip("color", v1.id, 0.0, 5.0, fill="#808080")
from editor import graphics
top = Clip("shape", v2.id, 0.0, 5.0, shape="rect", shape_w=1.0, shape_h=1.0, fill="#ff0000")
top.mask = {**MASK_DEFAULT, "feather": 0.0}
pr.clips += [bg, top]
img, arr = Renderer().render(pr, 1.0, W, H)
from PyQt6.QtGui import QColor
c_mid = QColor(img.pixel(160, 90)).getRgb()[:3]
c_corner = QColor(img.pixel(5, 5)).getRgb()[:3]
check(c_mid[0] > 200 and c_mid[1] < 60, f"inside the mask shows the layer {c_mid}")
check(c_corner == (128, 128, 128), f"outside the mask shows the track below {c_corner}")

# time remapping math
c = Clip("video", "t", 10.0, 4.0)
check(abs(c.remap_offset(2.0) - 2.0) < 1e-9, "no remap = real time")
c.remap = 0.5
check(abs(c.remap_offset(2.0) - 1.0) < 1e-9, "constant 50 %")
c.remap = 1.0
c.keyframes["remap"] = [[0.0, 1.0, "hold"], [2.0, 0.0, "hold"], [3.0, 2.0]]
check(abs(c.remap_offset(1.0) - 1.0) < 0.01 and abs(c.remap_offset(2.5) - 2.0) < 0.01, "speed 0 % freezes the frame")
check(abs(c.remap_offset(4.0) - 4.0) < 0.02, "200 % after the freeze catches up")

# split keeps source continuity under remap
from editor.session import Session
s = Session()
vt = s.project.tracks_of("video")[-1]
cl = Clip("video", vt.id, 0.0, 4.0, path="x.mp4", in_point=1.0)
cl.keyframes["remap"] = [[0.0, 0.5, "linear"], [4.0, 1.5, "linear"]]
s.project.clips.append(cl)
r = Renderer()
src_before = r.source_time(s.project, cl, 3.0)
right = s._split_clip(cl, 2.0)
check(abs(r.source_time(s.project, right, 3.0) - src_before) < 0.01,
      f"split keeps the same source frame ({src_before:.3f})")

# UI
src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1700, 1000)
w.show()
w.set_workspace("Effects")
w.s.import_files([src])
made = w.s.place_media(src, 0.0)
vid = next(x for x in made if x.kind == "video")
w.s.select([vid.id], linked=False)
w.s.structure()
w.s.set_playhead(2.0)
pump(30)
from editor.panels.effect_controls import EffectControls
ec = next(x for x in w.findChildren(EffectControls))
from PyQt6.QtWidgets import QComboBox
combos = [cb for cb in ec.widget().findChildren(QComboBox) if cb.findText("Ellipse") >= 0]
check(len(combos) == 1, "mask selector present")
combos[0].setCurrentIndex(combos[0].findData("ellipse"))
pump()
check(vid.mask and vid.mask["shape"] == "ellipse", "choosing Ellipse adds a mask")
check("remap" in ec.rows, "Time Remapping speed row present")
ec.rows["remap"][0].setValue(50)
check(abs(vid.remap - 0.5) < 1e-6, "remap speed set from the panel")
w.render_program(); pump(20)
w.docks["program"].grab().save(os.path.join(out, "h3_program.png"))
w.docks["effect_controls"].grab().save(os.path.join(out, "h3_ec.png"))
p2 = os.path.join(out, "h3_roundtrip.hcproj")
w.s.project.save(p2)
q = Project.load(p2).clip(vid.id)
check(q.mask["shape"] == "ellipse" and abs(q.remap - 0.5) < 1e-6, "mask + remap saved")
w.s.dirty = False
print("FAILS:", len(fails))
