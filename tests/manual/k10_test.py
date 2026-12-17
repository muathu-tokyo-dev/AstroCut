"""Mask rotation (render in pixels, Effect Controls row, rotate handle on the Program Monitor, resize
in the rotated frame) and Track Backward. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k10_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, MASK_DEFAULT, Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, btn=Qt.MouseButton.LeftButton, mods=NM):
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def drag(widget, p0, p1, steps=8, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, p0.x(), p0.y(), mods=mods)
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, p0.x() + (p1.x() - p0.x()) * i / steps,
              p0.y() + (p1.y() - p0.y()) * i / steps, mods=mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, p1.x(), p1.y(), mods=mods)
    pump()

# ---------------- model
c = Clip("color", "v", 0.0, 4.0, fill="#ff0000")
check(c.mask_at(1.0) is None, "no mask -> mask_at None")
c.mask = dict(MASK_DEFAULT)
check(c.base_value("mask:w") == 0.5 and c.base_value("mask:pts") == [], "mask:<key> base values")
import math, time
from PyQt6.QtWidgets import QPushButton
from editor import ffmpeg_utils as fu
from editor.model import mask_point, mask_local
from editor.render import mask_alpha

def wait(cond, secs=60):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(5)
        if cond():
            return True
        time.sleep(0.03)
    return False

# --- 1. geometry + render
m = {**MASK_DEFAULT, "shape": "rect", "w": 0.6, "h": 0.2, "feather": 0.0, "rotation": 0.0}
a0 = mask_alpha(200, 200, m)
check(a0[100, 40] > 200 and a0[40, 100] < 50, "unrotated: wide bar")
a90 = mask_alpha(200, 200, {**m, "rotation": 90.0})
check(a90[40, 100] > 200 and a90[100, 40] < 50, "rotation 90: tall bar")
wide = mask_alpha(320, 180, {**m, "shape": "ellipse", "w": 0.3, "h": 0.3 * 320 / 180, "rotation": 45.0})
ref = mask_alpha(320, 180, {**m, "shape": "ellipse", "w": 0.3, "h": 0.3 * 320 / 180})
check(abs(int(wide.astype(int).sum()) - int(ref.astype(int).sum())) < 0.02 * ref.sum(),
      "a circle stays a circle when rotated on a non-square layer (rotation in pixels)")
for rot in (0.0, 30.0, -120.0):
    mm = {**m, "x": 0.4, "y": 0.6, "rotation": rot}
    u, v = mask_point(mm, 0.7, -0.4, 16 / 9)
    lu, lv = mask_local(mm, u, v, 16 / 9)
    rx, ry = mm["w"] / 2, mm["h"] / 2
    check(abs(lu - 0.7 * rx) < 1e-9 and abs(lv + 0.4 * ry) < 1e-9, f"mask_local inverts mask_point ({rot}°)")

# --- 2. UI
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
v1 = pr().tracks_of("video")[-1]
clip = Clip("color", v1.id, 0.0, 4.0, fill="#ff2020")
clip.mask = {**MASK_DEFAULT, "shape": "rect", "w": 0.4, "h": 0.2, "feather": 0.0}
pr().clips.append(clip)
s.structure()
s.select([clip.id])
s.set_playhead(1.0)
s.set_tool("select")
w.render_program()
pump(30)
ec = w.effect_controls
ec.rebuild()
pump()
labels = [l.text() for l in ec.left.findChildren(QLabel)]
check("Mask Rotation" in labels, "Effect Controls has Mask Rotation")
pv = w.program.view
pts = pv.layer_pts()
h = pv.mask_handles(pr().clip(clip.id), pts)
check("rot" in h, "rotate handle")
ctr = h["c"]
# drag the rotate handle a quarter turn clockwise: from above the centre to its right
r_ = math.hypot(h["rot"].x() - ctr.x(), h["rot"].y() - ctr.y())
n = len(s.history.labels)
drag(pv, h["rot"], QPointF(ctr.x() + r_, ctr.y()))
rot = pr().clip(clip.id).mask.get("rotation", 0)
check(abs(rot - 90) < 3, f"rotate handle turns the mask ({rot:.1f}°)")
check(len(s.history.labels) == n + 1, "one undo step")
w.render_program()
pump(10)
pv.grab().save(os.path.join(out, "k10_rot.png"))
h = pv.mask_handles(pr().clip(clip.id), pts)
check(h["r"].y() > ctr.y() + 5 and abs(h["r"].x() - ctr.x()) < 5, "handles turn with the mask (right edge now below)")
# drag the (now lower) right-edge handle further down: the width grows
w0 = pr().clip(clip.id).mask["w"]
drag(pv, h["r"], QPointF(h["r"].x(), h["r"].y() + 40))
w1 = pr().clip(clip.id).mask["w"]
check(w1 > w0 + 0.02 and abs(pr().clip(clip.id).mask["h"] - 0.2) < 1e-6, f"resize in the rotated frame ({w0:.3f} → {w1:.3f})")
drag(pv, h["rot"] if "rot" in h else h["c"], h["rot"], mods=Qt.KeyboardModifier.ShiftModifier)
h = pv.mask_handles(pr().clip(clip.id), pts)
drag(pv, h["rot"], QPointF(h["rot"].x() - 10, h["rot"].y() + 3), mods=Qt.KeyboardModifier.ShiftModifier)
rot = pr().clip(clip.id).mask["rotation"]
check(abs(rot / 15 - round(rot / 15)) < 1e-6, f"Shift snaps to 15° ({rot})")
# keyframed rotation interpolates
c = pr().clip(clip.id)
c.toggle_animation("mask:rotation", c.start)
c.set_value("mask:rotation", 0.0, 0.0)
c.set_value("mask:rotation", 2.0, 60.0)
check(abs(c.mask_at(c.start + 1.0)["rotation"] - 30) < 8, f"rotation keyframes interpolate ({c.mask_at(c.start + 1.0)['rotation']:.1f})")
s.undo()

# --- 3. Track Backward
FF = fu.FFMPEG
work = os.path.join(out, f"k10_{os.getpid()}")
os.makedirs(work, exist_ok=True)
moving = os.path.join(work, "moving.mp4")
r = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=30:duration=2",
            "-f", "lavfi", "-i", "testsrc2=size=60x60:rate=30:duration=2",
            "-filter_complex", "[0][1]overlay=x=100+t*100:y=150:shortest=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12", moving])
check(r.returncode == 0, "moving test video")
for c in list(pr().clips):
    pr().clips.remove(c)
s.structure()
made = s.place_media(moving, 0.0, None, audio=False, vtrack=v1.id)
mc = pr().clip(next(c for c in made if c.kind == "video").id)
# at 1.5 s the square's centre is at x = 100 + 150 + 30 = 280
mc.mask = {**MASK_DEFAULT, "shape": "ellipse", "x": 280 / 640, "y": 180 / 360, "w": 80 / 640, "h": 80 / 360}
mc.keyframes["mask:x"] = [[1.5, 280 / 640], [1.8, 0.7]]     # the key after the playhead must survive
s.commit()
s.select([mc.id])
s.set_playhead(1.5)
ec.rebuild()
pump()
tb = [b for b in ec.left.findChildren(QPushButton) if b.text().startswith("◀ Track Backward")]
check(len(tb) == 1, "Track Backward button")
tb[0].click()
check(wait(lambda: not w.tracking(mc.id) and len(pr().clip(mc.id).keyframes.get("mask:x", [])) > 10), "backward tracking finished")
mc = pr().clip(mc.id)
kx = mc.keyframes["mask:x"]
check(all(a[0] <= b[0] for a, b in zip(kx, kx[1:])), "keys stay sorted")
check(kx[-1] == [1.8, 0.7], "keys after the playhead are kept")
x05 = mc.value("mask:x", 0.5) * 640
check(abs(x05 - 180) < 8, f"mask follows the square backwards (x at 0.5 s = {x05:.1f}, want 180)")
check(min(k[0] for k in kx) < 0.05, "tracked back to the clip start")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
