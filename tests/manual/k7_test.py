"""Pen Bezier masks: drag while placing pulls out handles, curved render, handle drag (symmetric / Alt
breaks), Ctrl+click corner <-> smooth, vertex drag keeps handles, handle keyframes interpolate, undo.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k7_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, MASK_DEFAULT, lerp_path, path_outline, pt_handles
from editor.render import mask_alpha

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, p, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(p), QPointF(p), btn, held, mods))
def drag(widget, a, b, mods=NM, steps=6):
    mouse(widget, QEvent.Type.MouseButtonPress, a, mods)
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, a + (b - a) * (i / steps), mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, b, mods)
    pump()
def click(widget, a, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, a, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, a, mods)
    pump()

# ---------------- model
check(pt_handles([0.1, 0.2]) == (0, 0, 0, 0) and pt_handles([0, 0, 0.1, 0.2]) == (0.1, 0.2, -0.1, -0.2)
      and pt_handles([0, 0, 1, 2, 3, 4]) == (1, 2, 3, 4), "handle forms")
sq = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
check(path_outline(sq) == [tuple(p) for p in sq], "corner path = its points")
k = 0.5523 * 0.3
circ = [[0.5, 0.2, k, 0], [0.8, 0.5, 0, k], [0.5, 0.8, -k, 0], [0.2, 0.5, 0, -k]]
check(len(path_outline(circ)) == 4 * 16, "Bezier segments sampled")
W = H = 200
a_sq = (mask_alpha(W, H, {**MASK_DEFAULT, "shape": "path", "pts": sq, "feather": 0}) > 127).mean()
a_ci = (mask_alpha(W, H, {**MASK_DEFAULT, "shape": "path", "pts": circ, "feather": 0}) > 127).mean()
check(abs(a_ci - 3.14159 * 0.09) < 0.01, f"curved path renders a circle (area {a_ci:.4f} vs {3.14159 * 0.09:.4f})")
diamond = [[0.5, 0.2], [0.8, 0.5], [0.5, 0.8], [0.2, 0.5]]
mid = lerp_path(diamond, circ, 0.5)
check(len(mid[0]) == 6 and abs(mid[0][2] - k / 2) < 1e-9, "corner -> smooth interpolates the handles")

# ---------------- Pen drawing with drags
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
v1 = s.project.tracks_of("video")[-1]
clip = Clip("color", v1.id, 0.0, 4.0, fill="#ff2020")
s.project.clips.append(clip)
s.structure()
s.select([clip.id])
s.set_playhead(1.0)
w.render_program()
pump(30)
pv = w.program.view
s.set_tool("pen")
pump()
pts = pv.layer_pts()
L = lambda u, v: pv.from_layer(u, v, pts)
for (u, v), (hu, hv) in zip([(0.5, 0.2), (0.8, 0.5), (0.5, 0.8), (0.2, 0.5)],
                            [(k, 0), (0, k), (-k, 0), (0, -k)]):
    drag(pv, L(u, v), L(u + hu, v + hv))
check(len(pv._pen) == 4 and all(len(q) == 4 for q in pv._pen), "dragging while placing makes smooth points")
pv.grab().save(os.path.join(out, "k7_drawing.png"))
click(pv, L(0.5, 0.2))          # close on the first point
m = s.project.clip(clip.id).mask
check(m is not None and m["shape"] == "path" and len(m["pts"]) == 4 and len(m["pts"][1]) == 4,
      "closed path keeps the handles")
_, arr = w.renderer.render(s.project, 1.0, 320, 320 * 9 // 16)
a = arr[:, :, :3].copy()
red = (a[:, :, 2] > 128).mean()
check(abs(red - 3.14159 * 0.09) < 0.02, f"Program render is round ({red:.3f})")
pv.grab().save(os.path.join(out, "k7_path.png"))

# handle drag: symmetric
c = s.project.clip(clip.id)
hs = pv.path_handles(c, pts)
check(len(hs) == 8, "two handles per smooth point")
i0, side, hq, base = next(h for h in hs if h[0] == 1 and h[1] == "o")
n = len(s.history.labels)
drag(pv, hq, L(0.8, 0.5 + 2 * k))
q = s.project.clip(clip.id).mask["pts"][1]
check(len(q) == 4 and abs(q[3] - 2 * k) < 0.01, f"out handle dragged ({q})")
check(pt_handles(q)[3] == -q[3], "in handle mirrors")
check(len(s.history.labels) == n + 1, "one undo step")
# Alt breaks the handles
hs = pv.path_handles(s.project.clip(clip.id), pts)
_, _, hq, _ = next(h for h in hs if h[0] == 1 and h[1] == "i")
drag(pv, hq, L(0.9, 0.4), Qt.KeyboardModifier.AltModifier)
q = s.project.clip(clip.id).mask["pts"][1]
check(len(q) == 6 and abs(q[3] - 2 * k) < 0.01 and abs(q[4] - 0.1) < 0.01, f"Alt-drag moves one handle ({q})")
# vertex drag keeps its handles
drag(pv, L(0.8, 0.5), L(0.85, 0.5))
q = s.project.clip(clip.id).mask["pts"][1]
check(abs(q[0] - 0.85) < 0.01 and len(q) == 6, "vertex drag keeps handles")
# Ctrl+click: smooth -> corner -> smooth
click(pv, L(0.85, 0.5), Qt.KeyboardModifier.ControlModifier)
check(len(s.project.clip(clip.id).mask["pts"][1]) == 2, "Ctrl+click makes a corner")
click(pv, L(0.85, 0.5), Qt.KeyboardModifier.ControlModifier)
q = s.project.clip(clip.id).mask["pts"][1]
check(len(q) == 4 and abs(q[2]) < 1e-6 and q[3] > 0.1, f"Ctrl+click again makes it smooth ({q})")
for _ in range(5):
    s.undo()
pump()
q = s.project.clip(clip.id).mask["pts"][1]
check(len(q) == 4 and abs(q[3] - k) < 0.01 and abs(q[0] - 0.8) < 1e-6, "undo back to the drawn path")

# keyframed handles
c = s.project.clip(clip.id)
c.toggle_animation("mask:pts", 0.0)
s.set_playhead(2.0)
pump()
hs = pv.path_handles(c, pts)
_, _, hq, _ = next(h for h in hs if h[0] == 0 and h[1] == "o")
drag(pv, hq, L(0.5 + 3 * k, 0.2))
c = s.project.clip(clip.id)
keys = c.keyframes["mask:pts"]
check(len(keys) == 2 and abs(keys[1][1][0][2] - 3 * k) < 0.01, "handle drag at another time adds a path key")
check(abs(c.mask_at(1.0)["pts"][0][2] - 2 * k) < 0.02, "handles interpolate between keys")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
