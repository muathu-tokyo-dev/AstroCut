"""High-priority round 2: HSL Secondary + Color Match. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "h2_settings.ini")
sys.path.insert(0, app_dir)
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.widgets import Section
from PyQt6.QtWidgets import QLabel

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1700, 1000)
w.show()
w.set_workspace("Color")
s = w.s
s.import_files([src])
a = s.place_media(src, 0.0)
v1 = s.project.tracks_of("video")[-1]
warm = Clip("color", v1.id, 8.0, 4.0, fill="#c08040")
s.project.clips.append(warm)
vid = next(c for c in a if c.kind == "video")
s.select([vid.id], linked=False)
s.structure()
s.set_playhead(2.0)
w.render_program(); pump(30)
lp = w.lumetri
base = w.last_frame.copy()

# HSL Secondary through the sliders
lp.sliders["hsl_hue"][0].setValue(0)          # reds
lp.sliders["hsl_width"][0].setValue(50)
lp.sliders["hsl_saturation"][0].setValue(0)
w.render_program()
check(vid.lumetri.get("hsl_width") == 50 and vid.lumetri.get("hsl_saturation") == 0, "HSL sliders stored")
check(vid.has_lumetri(), "clip shows as graded")
diff = np.abs(w.last_frame.astype(int) - base.astype(int)).sum(axis=2)
check(diff.mean() > 1, "preview changed")
f = base[:, :, :3].astype(int)
reds = (f[:, :, 2] > 180) & (f[:, :, 1] < 70) & (f[:, :, 0] < 70)
blues = (f[:, :, 0] > 180) & (f[:, :, 1] < 70) & (f[:, :, 2] < 70)
check(reds.any() and diff[reds].mean() > 40, "red bar desaturated")
check(blues.any() and diff[blues].mean() < 5, "blue bar untouched")
lp.hsl_mask.setChecked(True)
w.render_program()
m = w.last_frame[:, :, :3]
check(m[reds].mean() > 200 and m[blues].mean() < 30, "Show Mask: reds white, blues black")
lp.hsl_mask.setChecked(False)
lp.sliders["hsl_width"][0].setValue(0)
w.render_program()
check(np.abs(w.last_frame.astype(int) - base.astype(int)).mean() < 0.5, "Hue Range 0 disables the key")
lp.reset()

# Color Match
lp.color_match()
check("Comparison View" in lp.match_info.text(), "match without reference explains what to do")
s.set_playhead(2.0)
lp.btn_compare.click()
w.program.set_ref(10.0)        # warm colour matte as reference
w.render_program(); pump()
check(w.ref_frame is not None and w.program.view.compare, "reference frame available")
before = w.last_frame[:, :, :3].reshape(-1, 3).mean(0)
ref = w.ref_frame[:, :, :3].reshape(-1, 3).mean(0)
lp.color_match()
w.render_program()
after = w.last_frame[:, :, :3].reshape(-1, 3).mean(0)
check(np.abs(after - ref).sum() < np.abs(before - ref).sum() * 0.5, f"means move toward the reference {before.round()} -> {after.round()} (ref {ref.round()})")
check(all(k in vid.lumetri for k in ("curve_red", "curve_blue")), "match stored in R/G/B curves")
s.undo()
check("curve_red" not in s.project.clip(vid.id).lumetri, "match is undoable")
s.redo()
for sec in lp.findChildren(Section):
    t = [l.text() for l in sec.findChildren(QLabel)]
    if any(x in t for x in ("Basic Correction", "Creative", "Curves", "Color Wheels")):
        sec.set_open(False)
pump(20)
w.grab().save(os.path.join(out, "h2_window.png"))
w.docks["lumetri"].grab().save(os.path.join(out, "h2_color.png"))
s.dirty = False
print("FAILS:", len(fails))
