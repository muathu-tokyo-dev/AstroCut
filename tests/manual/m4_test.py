"""Medium #4: video effects stack (Clip.effects) — Gaussian Blur, Sharpen, Crop, Mirror, Lens Distortion,
Black & White, Tint: processing, rendering, keyframes, Effect Controls, apply / undo / save.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m4_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import effects as fx
from editor.model import Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
P = lambda kind, **kw: {**{p["key"]: p["default"] for p in fx.EFFECT_DEFS[kind]["params"]}, **kw}

# ---------- 1. processing on synthetic images (premultiplied BGRA)
img = np.zeros((100, 200, 4), np.uint8)
img[..., 3] = 255
img[:, 100:, :3] = 255                              # left black, right white
b = fx.gaussian_blur(img, P("gaussian_blur", blurriness=20), 1.0)
check(0 < b[50, 100, 0] < 255 and b[50, 10, 0] == 0 and b[50, 150, 0] == 255, "blur softens the edge only near it")
check(b[0, 150, 3] < 255, "blur without Repeat Edge Pixels fades the border")
br = fx.gaussian_blur(img, P("gaussian_blur", blurriness=20, repeat_edges=True), 1.0)
check(br[0, 150, 3] == 255, "Repeat Edge Pixels keeps the border solid")
bh = fx.gaussian_blur(img.transpose(1, 0, 2).copy(), P("gaussian_blur", blurriness=20, dimensions="h",
                                                                   repeat_edges=True), 1.0)
check(np.array_equal(bh, img.transpose(1, 0, 2)), "horizontal-only blur leaves a horizontal edge alone")
big = fx.gaussian_blur(img, P("gaussian_blur", blurriness=400, repeat_edges=True), 1.0)
check(big.shape == img.shape and 60 < big[50, 100, 0] < 200, "very large blur works (downscaled path)")
grey = img.copy()
grey[..., :3] = np.where(img[..., :3] > 0, 180, 70).astype(np.uint8)
sh = fx.sharpen(grey, P("sharpen", amount=200), 1.0)
check(sh[50, 98, 0] < 70 and sh[50, 101, 0] > 180, "sharpen boosts contrast at the edge")
cr = fx.crop(img, P("crop", left=25, bottom=50), 1.0)
check(cr[10, 20, 3] == 0 and cr[10, 120, 3] == 255 and cr[80, 120, 3] == 0, "crop clears left 25 % and bottom half")
crf = fx.crop(img, P("crop", left=25, feather=20), 1.0)
check(0 < crf[10, 60, 3] < 255, "crop edge feather")
grad = np.zeros((100, 200, 4), np.uint8)
grad[..., 3] = 255
grad[..., 2] = np.linspace(0, 255, 200).astype(np.uint8)[None, :]
mi = fx.mirror(grad, P("mirror"), 1.0)
check(abs(int(mi[50, 150, 2]) - int(grad[50, 49, 2])) <= 3 and mi[50, 20, 2] == grad[50, 20, 2],
      "mirror reflects the left half onto the right")
mi90 = fx.mirror(grad, P("mirror", angle=90), 1.0)
check(np.array_equal(mi90[10], grad[10]), "mirror at 90° (horizontal line) keeps the top half")
ld = fx.lens_distortion(grad, P("lens_distortion", curvature=80), 1.0)
check(abs(int(ld[50, 100, 2]) - int(grad[50, 100, 2])) <= 2 and int(ld[50, 130, 2]) < int(grad[50, 130, 2]),
      "positive curvature bulges (magnifies) the centre")
ldn = fx.lens_distortion(grad, P("lens_distortion", curvature=-80), 1.0)
check(int(ldn[50, 130, 2]) > int(grad[50, 130, 2]), "negative curvature pinches")
col = np.zeros((10, 10, 4), np.uint8)
col[..., 3] = 255
col[..., 2] = 200                                    # red
bw = fx.black_white(col, {}, 1.0)
check(bw[0, 0, 0] == bw[0, 0, 1] == bw[0, 0, 2] and 30 < bw[0, 0, 0] < 60, "Black & White uses Rec.709 luma")
tb = fx.tint(img, P("tint", map_black="#ff0000", map_white="#0000ff"), 1.0)
check(list(tb[50, 10, :3]) == [0, 0, 255] and list(tb[50, 150, :3]) == [255, 0, 0], "Tint maps black/white to colors")
th = fx.tint(img, P("tint", map_black="#ff0000", amount=50), 1.0)
check(abs(int(th[50, 10, 2]) - 128) <= 1, "Amount to Tint blends")
semi = np.zeros((4, 4, 4), np.uint8)
semi[..., 3] = 100
tt = fx.tint(semi, P("tint", map_black="#ffffff"), 1.0)
check(int(tt[0, 0, 0]) <= 100, "tint keeps premultiplied colors ≤ alpha")

# ---------- 2. app: apply, render, keyframes, Effect Controls
src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
A = s.place_media(src, 0.0, None, 0.0, 4.0)
s.structure()
vA = next(c for c in A if c.kind == "video")
aA = next(c for c in A if c.kind == "audio")

eff_items = []
tree = w.effects.tree if hasattr(w, "effects") else None
if tree is None:
    from editor.panels.color_fx import EffectsPanel
    tree = w.findChild(EffectsPanel).tree
def walk(node):
    for j in range(node.childCount()):
        k = node.child(j).data(0, Qt.ItemDataRole.UserRole)
        if k and k.startswith("vfx:"):
            eff_items.append(k[4:])
        walk(node.child(j))
for i in range(tree.topLevelItemCount()):
    walk(tree.topLevelItem(i))
check(set(eff_items) == set(fx.EFFECT_DEFS), f"Effects panel lists the 7 video effects ({len(eff_items)})")

w.apply_effect_to(s.project.clip(aA.id), "vfx:black_white")
pr = s.project
check(len(pr.clip(vA.id).effects) == 1 and not pr.clip(aA.id).effects, "dropping on the audio half puts it on the video")
s.undo()
check(not s.project.clip(vA.id).effects, "undo removes the effect")
s.select([vA.id])
w.apply_effect("vfx:black_white")
check(len(s.project.clip(vA.id).effects) == 1, "double-click apply with linked selection adds it once")

R = w.renderer
W, H = 480, 270
def frame(t=1.0):
    cv, arr = R.render(s.project, t, W, H)
    return np.array(arr[:, :, :3]).astype(int)
f = frame()
check(np.abs(f[..., 0] - f[..., 1]).max() <= 2 and np.abs(f[..., 1] - f[..., 2]).max() <= 2,
      "rendered frame is greyscale with Black & White")
vid = s.project.clip(vA.id)
vid.effects[0]["on"] = False
f0 = frame()
check(np.abs(f0[..., 0] - f0[..., 2]).max() > 50, "turning the effect off restores color")
vid.effects.clear()
s.commit()

# crop on the video: right 50 % must render black
w.apply_effect_to(s.project.clip(vA.id), "vfx:crop")
vid = s.project.clip(vA.id)
e = vid.effects[0]
e["params"]["right"] = 50.0
f = frame()
check(f[:, W - 40:].max() < 5 and f[:, :W // 2 - 10].max() > 100, "Crop Right 50 % renders black on the right")

# keyframe a fx parameter: 0 % at 0 s, 100 % at 2 s
attr = fx.fx_attr(e, "right")
vid.toggle_animation(attr, 0.0)
vid.set_value(attr, 0.0, 0.0)
vid.set_value(attr, 2.0, 100.0)
check(abs(vid.value(attr, 1.0) - 50.0) < 10 and vid.value(attr, 2.0) == 100.0, "fx parameter keyframes interpolate")
f_a, f_b = frame(0.0), frame(1.9)
check(f_a[:, W - 40:].max() > 100 and f_b[:, W // 5:].max() < 5, "animated crop changes over time")
s.commit()

# Effect Controls: section, rows, toggle, reorder, remove, reset
w.apply_effect_to(s.project.clip(vA.id), "vfx:gaussian_blur")
w.apply_effect_to(s.project.clip(vA.id), "vfx:tint")
s.select([vA.id])
w.docks["effect_controls"].show()
ec = w.effect_controls
ec.rebuild()
pump()
body = ec.widget()
labels = [l.text() for l in body.findChildren(QLabel)]
for name in ("Crop", "Gaussian Blur", "Tint"):
    check(any(name == t or t.startswith(name) for t in labels), f"Effect Controls shows a '{name}' section")
vid = s.project.clip(vA.id)
ids = [x["id"] for x in vid.effects]
check(all(fx.fx_attr(x, "blurriness") in ec.rows for x in vid.effects if x["type"] == "gaussian_blur"),
      "Blurriness has a keyframe row (stopwatch, lanes)")
check(any(isinstance(cb, QCheckBox) and cb.text() == "Repeat Edge Pixels" for cb in body.findChildren(QCheckBox)),
      "Repeat Edge Pixels checkbox")
check(any(cb.findData("h") >= 0 for cb in body.findChildren(QComboBox)), "Blur Dimensions list")
sp = ec.rows[fx.fx_attr(vid.effects[1], "blurriness")][0]
sp.setValue(55)
pump()
check(abs(s.project.clip(vA.id).effects[1]["params"]["blurriness"] - 55) < 1e-6, "editing the spin box sets Blurriness")
ec.fx_set(ids[2], "map_black", "#00ff00")
check(s.project.clip(vA.id).effects[2]["params"]["map_black"] == "#00ff00", "color setting")
ec.fx_move(ids[2], -1)
check([x["id"] for x in s.project.clip(vA.id).effects] == [ids[0], ids[2], ids[1]], "move effect up")
toggles = [b for b in ec.widget().findChildren(QToolButton) if b.objectName() == "FxToggle"]
check(len(toggles) == 3, "each effect has an fx on/off toggle")
toggles[0].setChecked(False)
check(s.project.clip(vA.id).effects[0]["on"] is False, "fx toggle turns the effect off")
ec.fx_reset(ids[0])
c0 = s.project.clip(vA.id).effects[0]
check(c0["params"]["right"] == 0.0 and fx.fx_attr(c0, "right") not in s.project.clip(vA.id).keyframes,
      "reset restores defaults and clears keyframes")
s.project.clip(vA.id).toggle_animation(fx.fx_attr(s.project.clip(vA.id).effects[2], "blurriness"), 1.0)
s.commit()
ec.fx_remove(ids[1])
vid = s.project.clip(vA.id)
check(len(vid.effects) == 2 and not any(a.startswith(f"fx:{ids[1]}:") for a in vid.keyframes),
      "remove deletes the effect and its keyframes")
s.undo()
check(len(s.project.clip(vA.id).effects) == 3, "remove is undoable")
pump(30)
s.select([vA.id])
ec.rebuild()
pump(30)
sb = ec.scroll.verticalScrollBar()
sb.setValue(sb.maximum())
pump()
w.docks["effect_controls"].grab().save(os.path.join(out, "m4_effect_controls.png"))

# save / load
d = s.project.to_dict()
p2 = Project.from_dict(d)
check(p2.clip(vA.id).effects == s.project.clip(vA.id).effects and
      any(a.startswith("fx:") for a in p2.clip(vA.id).keyframes), "effects and fx keyframes survive save / load")

# ---------- 3. text layer: blur spreads past the tight bounds, transform box unchanged
for c in list(s.project.clips):
    s.project.clips.remove(c)
s.structure()
s.set_playhead(0.5)
txt = w.new_item("rect", (0.5, 0.5))
R.render(s.project, 0.5, W, H)
box0 = R.boxes[txt.id].boundingRect()
s.project.clip(txt.id).effects.append(fx.new_effect("gaussian_blur", "b1"))
s.project.clip(txt.id).effects[0]["params"]["blurriness"] = 60
cv, arr = R.render(s.project, 0.5, W, H)
box1 = R.boxes[txt.id].boundingRect()
check(abs(box0.width() - box1.width()) < 1 and abs(box0.left() - box1.left()) < 1, "blur keeps the shape's transform box")
a = np.array(arr[:, :, :3]).astype(int)
ys = int(box1.top()) - 4
check(ys > 0 and a[max(0, ys - 6):ys, int(box1.left()):int(box1.right())].max() > 3, "shape blur spreads outside its box")
cv.save(os.path.join(out, "m4_text_blur.png"))

# ---------- 4. adjustment layer with Black & White greys what is below
for c in list(s.project.clips):
    s.project.clips.remove(c)
A = s.place_media(src, 0.0, None, 0.0, 4.0)
s.structure()
adj = w.new_item("adjust")
adj.lumetri = {}
adj.start = 0.0
adj.effects.append(fx.new_effect("black_white", "bw"))
s.commit()
f = frame(1.0)
check(np.abs(f[..., 0] - f[..., 2]).max() <= 2, "adjustment layer Black & White affects the layers below")
adj = s.project.clip(adj.id)
adj.opacity = 0.5
f = frame(1.0)
check(np.abs(f[..., 0] - f[..., 2]).max() > 20, "adjustment layer opacity blends the effect")

print(f"FAILS: {len(fails)}")
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
