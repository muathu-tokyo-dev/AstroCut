"""Per-effect masks: the effect only shows inside its own mask (render, pad, keyframes), Effect Controls
rows, editing it on the Program Monitor, remove + undo. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k11_settings.ini")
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
c.mask = dict(MASK_DEFAULT)
import numpy as np
from PyQt6.QtWidgets import QLabel, QPushButton
from editor import effects
from editor.effects import new_effect

# --- 1. effects.apply_stack with an effect mask
clip = Clip("color", "v", 0.0, 4.0, fill="#ff0000")
e = new_effect("invert", "fx1")
e["mask"] = {**MASK_DEFAULT, "shape": "rect", "x": 0.25, "y": 0.5, "w": 0.5, "h": 1.0, "feather": 0.0}
clip.effects = [e]
arr = np.zeros((100, 200, 4), np.uint8)
arr[:, :, 2] = 255
arr[:, :, 3] = 255
res = effects.apply_stack(arr.copy(), clip, 1.0, 1.0)
check(res[50, 40, 2] < 10 and res[50, 40, 0] > 245, f"inside the mask: inverted ({res[50, 40, :3]})")
check(res[50, 160, 2] > 245 and res[50, 160, 0] < 10, f"outside: untouched ({res[50, 160, :3]})")
e["mask"]["invert"] = True
res = effects.apply_stack(arr.copy(), clip, 1.0, 1.0)
check(res[50, 40, 2] > 245 and res[50, 160, 2] < 10, "inverted mask swaps the areas")
e["mask"]["invert"] = False
padded = np.zeros((120, 220, 4), np.uint8)
padded[10:110, 10:210] = arr
res = effects.apply_stack(padded.copy(), clip, 1.0, 1.0, pad=10)
check(res[60, 55, 2] < 10 and res[60, 105, 2] < 10 and res[60, 115, 2] > 245,
      "with a pad the mask is placed on the layer frame, not the padded image")
clip.toggle_animation("fx:fx1:mask:x", 0.0)
clip.set_value("fx:fx1:mask:x", 2.0, 0.75)
check(abs(clip.fx_mask_at(e, 1.0)["x"] - 0.5) < 0.01, "effect mask keyframes interpolate")
check(abs(clip.base_value("fx:fx1:mask:w") - 0.5) < 1e-9, "base value of an effect mask field")
res = effects.apply_stack(arr.copy(), clip, 2.0, 1.0)
check(res[50, 40, 2] > 245 and res[50, 160, 2] < 10, "the keyframed mask moved right")

# --- 2. UI
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
v1 = pr().tracks_of("video")[-1]
cc = Clip("color", v1.id, 0.0, 4.0, fill="#ff0000")
pr().clips.append(cc)
s.structure()
s.select([cc.id])
s.set_playhead(1.0)
s.set_tool("select")
w.apply_effect_to(pr().clip(cc.id), "vfx:invert")
pump()
ec = w.effect_controls
w.docks["effect_controls"].show()
ec.rebuild()
pump()
from PyQt6.QtWidgets import QComboBox as _QC
combos = [c_ for c_ in ec.left.findChildren(_QC) if c_.objectName() == "FxMaskShape"]
check(len(combos) == 1, "Mask row in the effect's section")
combos[0].setCurrentIndex(combos[0].findData("ellipse"))
pump(10)
c = pr().clip(cc.id)
fe = c.effects[0]
check(fe.get("mask", {}).get("shape") == "ellipse" and c.mask is None, "the effect got a mask (the clip did not)")
check(s.mask_focus == (c.id, fe["id"]), "new effect mask gets monitor focus")
labels = [l.text() for l in ec.left.findChildren(QLabel)]
check("Mask Center X" in labels and "Mask Rotation" in labels, "mask rows")
W, H = 320, 180
_, img = w.renderer.render(pr(), 1.0, W, H)
inside, outside = img[90, 160, :3].copy(), img[10, 10, :3].copy()
check(inside[2] < 30 and inside[0] > 220, f"render: inverted inside ({inside})")
check(outside[2] > 220 and outside[0] < 30, f"render: red outside ({outside})")
pv = w.program.view
w.render_program()
pump(20)
pts = pv.layer_pts()
h = pv.mask_handles(c, pts)
check("c" in h and "rot" in h, "Program Monitor shows the effect mask's handles")
drag(pv, h["c"], h["c"] + (pts[1] - pts[0]) * 0.2)
c = pr().clip(cc.id)
check(abs(c.effects[0]["mask"]["x"] - 0.7) < 0.01 and c.mask is None, f"dragging moves the effect mask ({c.effects[0]['mask']['x']:.3f})")
pv.grab().save(os.path.join(out, "k11_fxmask.png"))
eb = [b for b in ec.left.findChildren(QPushButton) if b.objectName() == "FxMaskEdit"]
check(len(eb) == 1 and eb[0].isChecked(), "Edit in Program Monitor is on")
eb[0].setChecked(False)
pump()
check(s.mask_focus is None and pv.mask_handles(pr().clip(cc.id), pts) == {}, "focus off: no handles (clip has no mask)")
ec.rebuild()
pump()
combos = [c_ for c_ in ec.left.findChildren(_QC) if c_.objectName() == "FxMaskShape"]
combos[0].setCurrentIndex(0)
pump(10)
check("mask" not in pr().clip(cc.id).effects[0], "None removes the effect mask")
s.undo()
pump()
check(pr().clip(cc.id).effects[0].get("mask", {}).get("shape") == "ellipse", "undo brings it back")
p_save = os.path.join(out, f"k11_{os.getpid()}.acproj")
s.project.save(p_save)
check(Project.load(p_save).clip(cc.id).effects[0]["mask"]["shape"] == "ellipse", "saved with the project")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
