"""New video effects (roadmap batch D1): Horizontal / Vertical Flip, Corner Pin, Directional Blur, Radial Blur,
Unsharp Mask, Levels, Color Key, Luma Key. Pixel checks for each, keyframed parameters, registry and
Effects panel, Effect Controls rows, save / open, preview = export.
argv: app_dir scratch_dir"""
import os, sys, math
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "d1_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import effects as fx, fx_registry as reg
from editor.mainwindow import MainWindow
from editor.model import Clip, Project
from editor.render import Renderer

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()


def frame_copy(renderer, *args):
    """A copy of a rendered frame. render() returns (QImage, array viewing the QImage): keep the image alive
    until the copy is made (indexing [1] first frees it and the copy reads freed memory)."""
    img, arr = renderer.render(*args)
    out = arr.copy()
    del img
    return out

NEW = ("horizontal_flip", "vertical_flip", "corner_pin", "directional_blur", "radial_blur", "unsharp_mask",
       "levels", "color_key", "luma_key")

def run(kind, a, **over):
    p = {q["key"]: q["default"] for q in fx.EFFECT_DEFS[kind]["params"]}
    p.update(over)
    return np.ascontiguousarray(fx.PROCESS[kind](a, p, 1.0))

def solid(h, w, bgr, alpha=255):
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = bgr
    a[..., 3] = alpha
    return a

# a test card: left half red, a green square top-left, a blue bar at the bottom
H, W = 120, 200
card = solid(H, W, (40, 40, 40))
card[:, :W // 2, :3] = (30, 30, 200)
card[10:40, 10:40, :3] = (30, 200, 30)
card[100:, :, :3] = (200, 30, 30)

# ---------------- registry
for k in NEW:
    e = reg.get("vfx:" + k)
    check(e is not None and e.desc and e.kind == "video_effect" and k in fx.PROCESS, f"{k}: in registry + PROCESS")
check(reg.get("vfx:levels").path == ("Video Effects", "Adjust"), "Levels in Video Effects › Adjust")
check(reg.get("vfx:corner_pin").matches("perspective") and reg.get("vfx:directional_blur").matches("motion blur"),
      "keywords find Corner Pin and Directional Blur")
check(all(run(k, card).shape == card.shape for k in NEW), "every new effect keeps the layer size")

# ---------------- flips
hf = run("horizontal_flip", card)
check(np.array_equal(hf, card[:, ::-1]) and tuple(hf[20, W - 20, :3]) == (30, 200, 30), "Horizontal Flip mirrors left-right")
vf = run("vertical_flip", card)
check(np.array_equal(vf, card[::-1]) and tuple(vf[5, 100, :3]) == (200, 30, 30), "Vertical Flip mirrors top-bottom")
check(np.array_equal(run("horizontal_flip", hf), card), "two flips = the original")

# ---------------- Corner Pin
check(np.array_equal(run("corner_pin", card), card), "Corner Pin at defaults leaves the layer unchanged")
cp = run("corner_pin", card, ul_x=25, ul_y=25, ur_x=75, ur_y=25, ll_x=25, ll_y=75, lr_x=75, lr_y=75)
ref = np.zeros_like(card)
ref[30:90, 50:150] = cv2.resize(card, (100, 60), interpolation=cv2.INTER_LINEAR)
inner = np.abs(cp[33:87, 53:147].astype(int) - ref[33:87, 53:147].astype(int)).mean()
check(inner < 6 and cp[5, 5, 3] == 0 and cp[115, 195, 3] == 0, f"corners pinned to a smaller rect: scaled copy inside, clear outside ({inner:.2f})")
tilt = run("corner_pin", card, ur_y=40, lr_y=60)        # right edge squeezed: a perspective
check(tilt[10, W - 2, 3] == 0 and tilt[H // 2, W - 2, 3] == 255 and tilt[10, 2, 3] == 255,
      "moving the right corners makes a perspective (top-right is now clear)")
check(not run("corner_pin", card, ur_x=0, ur_y=0, lr_x=0, lr_y=0, ll_x=0, ll_y=0).any(),
      "collapsed corners give an empty layer")

# ---------------- Directional Blur
line = solid(101, 101, (0, 0, 0))
line[:, 50, :3] = 255                                   # a vertical white line
hb = run("directional_blur", line, direction=90, length=20)
vb = run("directional_blur", line, direction=0, length=20)
check(hb[50, 55, 0] > 5 and hb[50, 50, 0] < 100, "Direction 90°: a vertical line spreads sideways")
check(np.abs(vb[20:80].astype(int) - line[20:80].astype(int)).max() <= 2, "Direction 0°: a vertical line stays sharp")
check(abs(int(hb[50, :, 0].astype(int).sum()) - 255) < 20, "blur keeps the brightness (normalised kernel)")
check(np.array_equal(run("directional_blur", line, length=0), line), "Blur Length 0 = no change")
long_ = run("directional_blur", line, direction=90, length=200)
check(long_[50, 0, 0] > 0 and long_[50, 50, 0] < 10, "a long blur (worked on a smaller copy) still spreads evenly")
pt = solid(101, 101, (0, 0, 0))
pt[50, 50, :3] = 255
d45 = run("directional_blur", pt, direction=45, length=30)
check(d45[44, 56, 0] > 0 and d45[56, 44, 0] > 0 and d45[44, 44, 0] == 0 and d45[56, 56, 0] == 0,
      "45°: the streak goes up-right / down-left")

# ---------------- Radial Blur
dot = solid(101, 101, (0, 0, 0))
dot[48:53, 78:83, :3] = 255                             # a dot right of the center
spin = run("radial_blur", dot, amount=60, method="spin")
r = 30
ang = math.radians(20)
px, py = int(round(50 + r * math.cos(ang))), int(round(50 - r * math.sin(ang)))
check(spin[py, px, 0] > 5 and spin[50, 95, 0] < 3, "Spin: the dot smears along its circle, not outward")
zoom = run("radial_blur", dot, amount=60, method="zoom")
check(zoom[50, 92, 0] > 5 and zoom[py, px, 0] < 3, "Zoom: the dot streaks outward, not around")
disc = solid(101, 101, (0, 0, 0))
cv2.circle(disc, (50, 50), 30, (255, 255, 255, 255), -1)
check(np.abs(run("radial_blur", disc, amount=30, method="spin")[40:60, 40:60].astype(int) - 255).max() <= 2,
      "Spin leaves a centered disc's inside alone")
off = run("radial_blur", dot, amount=60, method="spin", center_x=80, center_y=50)
check(off[50, 80, 0] > 200, "moving Center onto the dot keeps it sharp")
check(np.array_equal(run("radial_blur", dot, amount=0), dot), "Amount 0 = no change")

# ---------------- Unsharp Mask
edge = solid(40, 40, (60, 60, 60))
edge[:, 20:, :3] = 180
um = run("unsharp_mask", edge, amount=100, radius=2)
check(um[20, 21, 0] > 180 and um[20, 18, 0] < 60, "Unsharp Mask overshoots both sides of an edge")
check(np.array_equal(um[:, :10], edge[:, :10]), "flat areas stay as they are")
check(np.abs(run("unsharp_mask", edge, amount=100, radius=2, threshold=200).astype(int) - edge.astype(int)).max() <= 1,
      "a Threshold above the edge contrast leaves it alone")
wide = run("unsharp_mask", edge, amount=100, radius=6)
check(wide[20, 14, 0] < 60 and um[20, 14, 0] >= 59, "a bigger Radius widens the halo")

# ---------------- Levels
ramp = solid(1, 256, (0, 0, 0))
ramp[0, :, :3] = np.arange(256, dtype=np.uint8)[:, None]
lv = run("levels", ramp, in_black=50, in_white=200)
check(lv[0, 50, 0] == 0 and lv[0, 200, 0] == 255 and abs(int(lv[0, 125, 0]) - 128) <= 1 and lv[0, 20, 0] == 0,
      "input black / white stretch the range")
g2 = run("levels", ramp, gamma=2.0)
check(abs(int(g2[0, 128, 0]) - round(255 * (128 / 255) ** 0.5)) <= 1, "gamma 2 lifts the mids (x^(1/γ))")
ob = run("levels", ramp, out_black=20, out_white=220)
check(ob[0, 0, 0] == 20 and ob[0, 255, 0] == 220, "output black / white")
check(np.array_equal(run("levels", ramp), ramp), "defaults = no change")
semi = solid(4, 4, (50, 50, 50), alpha=128)
check(int(run("levels", semi, in_white=100)[0, 0, 3]) == 128, "Levels keeps the alpha")

# ---------------- Color Key
ck_img = solid(40, 40, (255, 0, 0))                     # pure blue (BGR)
ck_img[:, 20:, :3] = (0, 200, 0)
ck = run("color_key", ck_img, key_color="#0000ff", tolerance=30)
check(ck[5, 5, 3] == 0 and ck[5, 30, 3] == 255, "Color Key: the key color goes, other colors stay")
near = solid(4, 4, (230, 20, 10))
check(run("color_key", near, tolerance=30)[0, 0, 3] == 0 and run("color_key", near, tolerance=10)[0, 0, 3] == 255,
      "Color Tolerance decides how close counts")
fe = run("color_key", ck_img, tolerance=30, edge_feather=3)
check(0 < fe[20, 20, 3] < 255, "Edge Feather softens the matte edge")
thin = run("color_key", ck_img, tolerance=30, edge_thin=3)
check(thin[20, 21, 3] == 0 and ck[20, 21, 3] == 255, "Edge Thin pulls the matte in")

# ---------------- Luma Key
lk = run("luma_key", ramp, threshold=25)
check(lk[0, 30, 3] == 0 and lk[0, 100, 3] == 255, "Luma Key: dark areas transparent")
soft = run("luma_key", ramp, threshold=25, cutoff=20)
check(soft[0, 55, 3] == 0 and 0 < soft[0, 90, 3] < 255 and soft[0, 140, 3] == 255, "Cutoff makes a soft ramp")
br = run("luma_key", ramp, threshold=25, key_out="bright")
check(br[0, 250, 3] == 0 and br[0, 100, 3] == 255, "Key Out: Brighter Areas")

# ---------------- opaque fast paths = the general (float) path
rng = np.random.default_rng(3)
noisy = rng.integers(0, 256, (60, 80, 4), dtype=np.uint8)
noisy[..., 3] = 255
almost = noisy.copy()
almost[0, 0, 3] = 254                                   # one pixel not opaque: the general path runs
for k, o in (("unsharp_mask", {"amount": 150}), ("levels", {"gamma": 1.7, "in_black": 20}),
             ("color_key", {"key_color": "#808080", "tolerance": 90}), ("luma_key", {"cutoff": 12}),
             ("luma_key", {"key_out": "bright", "threshold": 60}), ("radial_blur", {"amount": 40})):
    dd = np.abs(run(k, noisy, **o)[1:, 1:].astype(int) - run(k, almost, **o)[1:, 1:].astype(int)).max()
    check(dd <= 1, f"{k} {o}: fast path = general path (max diff {dd})")

# ---------------- keyframes through apply_stack
clip = Clip("color", "t", 0.0, 2.0)
clip.effects.append(fx.new_effect("directional_blur", "e1"))
clip.effects[0]["params"]["direction"] = 90
attr = fx.fx_attr(clip.effects[0], "length")
clip.toggle_animation(attr, 0.0)
clip.set_value(attr, 0.0, 0.0)
clip.set_value(attr, 1.0, 40.0)
a0 = fx.apply_stack(line, clip, 0.0, 1.0)
a1 = fx.apply_stack(line, clip, 1.0, 1.0)
a5 = fx.apply_stack(line, clip, 0.5, 1.0)
check(np.array_equal(a0, line) and a1[50, 65, 0] > 0 and a5[50, 65, 0] == 0 and a5[50, 55, 0] > 0,
      "keyframed Blur Length: 0 → 20 → 40 px over time")
clip2 = Clip("color", "t", 0.0, 2.0)
clip2.effects.append(fx.new_effect("levels", "e2"))
a2 = fx.fx_attr(clip2.effects[0], "out_white")
clip2.toggle_animation(a2, 0.0)
clip2.set_value(a2, 0.0, 255.0)
clip2.set_value(a2, 2.0, 55.0)
check(abs(int(fx.apply_stack(ramp, clip2, 1.0, 1.0)[0, 255, 0]) - 155) <= 1, "keyframed Output White halfway = 155")

# ---------------- app: Effects panel, Effect Controls, save / open, preview = export
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
img_path = os.path.join(out, "d1_card.png")
cv2.imwrite(img_path, cv2.resize(card[..., :3], (640, 384), interpolation=cv2.INTER_NEAREST))
v1 = pr().tracks_of("video")[-1]
im = Clip("image", v1.id, 0.0, 4.0, path=img_path)
pr().clips.append(im)
s.structure()
s.select([im.id])
listed = set()
stack = [w.effects.tree.topLevelItem(i) for i in range(w.effects.tree.topLevelItemCount())]
while stack:
    n = stack.pop()
    key = n.data(0, 256)
    if key:
        listed.add(key)
    stack += [n.child(i) for i in range(n.childCount())]
check(all("vfx:" + k in listed for k in NEW), "Effects panel lists the nine new effects")
ec = w.effect_controls
for k in NEW:
    w.apply_effect_to(pr().clip(im.id), "vfx:" + k)
pump()
c = pr().clip(im.id)
check([e["type"] for e in c.effects] == list(NEW), "all nine applied in order")
ec.rebuild()
pump()
want_rows = {fx.fx_attr(e, q["key"]) for e in c.effects for q in fx.EFFECT_DEFS[e["type"]]["params"] if q["kind"] == "num"}
check(want_rows <= set(ec.rows), f"Effect Controls has a keyframe row for every number ({len(want_rows)})")
for e in c.effects:                       # keep the stack mostly visible: only flips + levels + corner pin on
    e["on"] = e["type"] in ("horizontal_flip", "levels", "corner_pin", "unsharp_mask")
lev = next(e for e in c.effects if e["type"] == "levels")
lev["params"]["gamma"] = 1.6
cpn = next(e for e in c.effects if e["type"] == "corner_pin")
cpn["params"]["ur_y"] = 20.0
s.commit()
path = os.path.join(out, "d1.hcproj")
pr().save(path)
back = Project.load(path)
check([e["type"] for e in back.clip(im.id).effects] == list(NEW)
      and back.clip(im.id).effects[c.effects.index(lev)]["params"]["gamma"] == 1.6, "saved and opened")
a_prev = frame_copy(Renderer(), pr(), 1.0, 320, 192)
a_exp = frame_copy(Renderer(export=True), back, 1.0, 320, 192)
d = float(np.abs(a_prev.astype(int) - a_exp.astype(int)).mean())
check(d < 1.0, f"preview of the open project = export of the saved one ({d:.3f})")
red_right = float(a_prev[100:150, 200:300, 2].mean()) > float(a_prev[100:150, 20:120, 2].mean())
check(red_right, "rendered frame shows the flip (red half now on the right)")
s.undo()
pump()
w.grab().save(os.path.join(out, "d1_window.png"))
s.dirty = False
print("FAILS:", len(fails))
w.close()
sys.exit(1 if fails else 0)
