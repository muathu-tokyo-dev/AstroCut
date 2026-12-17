"""Mask keyframes (ellipse/rect fields and Pen path), Program Monitor mask handles (move, resize, Shift
keeps proportions), Effect Controls rows, render, razor, undo, save / load. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QComboBox, QToolButton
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
c.toggle_animation("mask:w", 0.0)
c.set_value("mask:w", 2.0, 0.9)
check(abs(c.value("mask:w", 1.0) - 0.7) < 0.05 and c.mask_at(2.0)["w"] == 0.9, "mask width keyframes interpolate")
c.set_value("mask:x", 1.0, 0.3)
check(c.mask["x"] == 0.3, "un-animated field sets the base value")
c.mask = {**c.mask, "shape": "path", "pts": [[0, 0], [1, 0], [1, 1]]}
c.toggle_animation("mask:pts", 0.0)
c.set_value("mask:pts", 2.0, [[0, 0], [0.5, 0], [0.5, 0.5]])
mid = c.mask_at(1.0)["pts"]
check(abs(mid[1][0] - 0.75) < 0.1 and abs(mid[2][1] - 0.75) < 0.1, f"path points interpolate ({mid})")
c.set_value("mask:pts", 3.0, [[0, 0], [1, 1]])
check(c.mask_at(2.5)["pts"] == [[0, 0], [0.5, 0], [0.5, 0.5]], "different point counts hold")
c.clear_mask()
check(c.mask is None and not any(a.startswith("mask:") for a in c.keyframes), "clear_mask drops mask keys")

# ---------------- UI
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
v1 = pr().tracks_of("video")[-1]
clip = Clip("color", v1.id, 0.0, 4.0, fill="#ff2020")
clip.mask = {**MASK_DEFAULT, "feather": 0.0}
pr().clips.append(clip)
s.structure()
s.select([clip.id])
s.set_playhead(1.0)
s.set_tool("select")
w.render_program()
pump(30)
pv = w.program.view
pts = pv.layer_pts()
h = pv.mask_handles(pr().clip(clip.id), pts)
check(set(h) == set(pv.MASK_HANDLES) | {"rot"}, "nine mask handles + rotate handle with the Selection tool")
s.set_tool("pen")
check(pv.mask_handles(pr().clip(clip.id), pts) == {}, "no ellipse handles with the Pen tool")
s.set_tool("select")
pv.grab().save(os.path.join(out, "k1_handles.png"))

# move by the center handle
n = len(s.history.labels)
c0 = h["c"]
drag(pv, c0, c0 + (pts[1] - pts[0]) * 0.1)
m = pr().clip(clip.id).mask
check(abs(m["x"] - 0.6) < 0.01 and abs(m["y"] - 0.5) < 0.01 and abs(pr().clip(clip.id).pos_x - 0.5) < 1e-6,
      f"center handle moves the mask, not the clip ({m['x']:.3f})")
check(len(s.history.labels) == n + 1 and s.history.labels[-1] == "Mask", "one undo step 'Mask'")
# resize by the right edge
pts = pv.layer_pts()
h = pv.mask_handles(pr().clip(clip.id), pts)
drag(pv, h["r"], pv.from_layer(0.6 + 0.4, 0.5, pts))
m = pr().clip(clip.id).mask
check(abs(m["w"] - 0.8) < 0.01 and abs(m["h"] - 0.5) < 1e-6, f"edge handle changes width only ({m['w']:.3f})")
# Shift + corner keeps the proportions
h = pv.mask_handles(pr().clip(clip.id), pts)
drag(pv, h["br"], pv.from_layer(0.6 + 0.6, 0.5 + 0.3, pts), mods=Qt.KeyboardModifier.ShiftModifier)
m = pr().clip(clip.id).mask
check(abs(m["w"] / m["h"] - 0.8 / 0.5) < 0.01, f"Shift+corner keeps proportions ({m['w']:.3f}x{m['h']:.3f})")
s.undo(); s.undo(); s.undo()
pump()
check(pr().clip(clip.id).mask["x"] == 0.5 and pr().clip(clip.id).mask["w"] == 0.5, "undo all handle drags")

# ---------------- Effect Controls rows: stopwatch -> keyframes; handle drag sets a key at the playhead
w.docks["effect_controls"].show()
ec = w.effect_controls
s.select([clip.id])
ec.rebuild()
pump()
check("mask:w" in ec.rows and "mask:feather" in ec.rows, "mask fields are keyframeable rows")
sp, _, _, sw = ec.rows["mask:w"]
s.set_playhead(0.0)
sw.setChecked(True)
pump()
check(pr().clip(clip.id).animated("mask:w"), "stopwatch animates Mask Width")
s.set_playhead(2.0)
pump()
pts = pv.layer_pts()
h = pv.mask_handles(pr().clip(clip.id), pts)
drag(pv, h["r"], pv.from_layer(0.5 + 0.45, 0.5, pts))
cc = pr().clip(clip.id)
keys = cc.keyframes.get("mask:w", [])
check(len(keys) == 2 and abs(keys[1][0] - 2.0) < 1e-3 and abs(keys[1][1] - 0.9) < 0.01,
      f"dragging at another time adds a keyframe ({keys})")
check(abs(cc.mask_at(1.0)["w"] - 0.7) < 0.03, "interpolated at 1 s")
ec.rebuild()
pump()
s.set_playhead(1.0)
pump()
check(abs(ec.rows["mask:w"][0].value() - 70) < 3, "EC spin follows the playhead")
# render: mask width grows over time
W, H = 320, 180
def red_cols(t):
    _, arr = w.renderer.render(pr(), t, W, H)
    a = arr[:, :, :3].astype(int).copy()
    return int(((a[:, :, 2] > 128)).any(axis=0).sum())
check(red_cols(2.0) > red_cols(0.1) + 40, f"render follows mask keys ({red_cols(0.1)} -> {red_cols(2.0)})")
# razor keeps the mask keys on both halves
s.select([clip.id])
s.set_playhead(1.0)
s.razor(1.0, [pr().clip(clip.id)])
pump()
halves = sorted([x for x in pr().clips if x.kind == "color"], key=lambda x: x.start)
check(len(halves) == 2 and abs(halves[1].mask_at(halves[1].start)["w"] - 0.7) < 0.03,
      "razor: the right half starts at the interpolated mask")
s.undo()
pump()

# ---------------- Pen path keyframes in the Program Monitor
cc = pr().clip(clip.id)
cc.mask = {**MASK_DEFAULT, "shape": "path", "feather": 0.0,
           "pts": [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]}
cc.keyframes = {}
s.commit()
s.select([clip.id])
ec.rebuild()
pump()
check("mask:pts" in ec.rows and "mask:w" not in ec.rows, "Mask Path row for a Pen mask")
check(ec.rows["mask:pts"][0].value() == 4 and not ec.rows["mask:pts"][0].isEnabled(), "shows the point count")
s.set_playhead(0.0)
ec.rows["mask:pts"][3].setChecked(True)
pump()
s.set_playhead(2.0)
s.set_tool("pen")
w.render_program()
pump()
pts = pv.layer_pts()
drag(pv, pv.from_layer(0.75, 0.75, pts), pv.from_layer(0.95, 0.95, pts))
cc = pr().clip(clip.id)
keys = cc.keyframes.get("mask:pts", [])
check(len(keys) == 2 and abs(keys[1][1][2][0] - 0.95) < 0.01 and keys[0][1][2][0] == 0.75,
      "dragging a Pen point at another time adds a path keyframe")
check(abs(cc.mask_at(1.0)["pts"][2][0] - 0.85) < 0.02, "path halfway at 1 s")
ec.rebuild()
pump()   # lanes paint with list values (no crash)
ec.lanes.grab()
s.set_tool("select")

# shape change drops keys; None clears
s.select([clip.id])
ec.rebuild()
pump()
cb = [x for x in ec.widget().findChildren(QComboBox) if x.findData("path") >= 0][0]
cb.setCurrentIndex(cb.findData("ellipse"))
pump()
cc = pr().clip(clip.id)
check(cc.mask["shape"] == "ellipse" and "mask:pts" not in cc.keyframes, "changing the shape drops path keys")
cc.toggle_animation("mask:x", 0.0)
s.commit()
ec.rebuild()
pump()
cb = [x for x in ec.widget().findChildren(QComboBox) if x.findData("path") >= 0][0]
cb.setCurrentIndex(cb.findData(None))
pump()
cc = pr().clip(clip.id)
check(cc.mask is None and not cc.keyframes, "None removes the mask and its keys")
s.undo()
pump()
check(pr().clip(clip.id).animated("mask:x"), "undo brings them back")

# save / load
path = os.path.join(out, "k1.astrocut")
pr().save(path)
p2 = Project.load(path)
check(p2.clip(clip.id).animated("mask:x"), "save / load keeps mask keys")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
