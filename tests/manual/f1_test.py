"""Video transitions (roadmap batch F): Film Dissolve, Iris Round, Iris Box, Slide, Split, Band Wipe and the
transition parameters (direction, edge softness, border width / color, center, reverse, bands, orientation)
— pixels at 0 / 50 / 100 %, old transitions unchanged at their defaults, a transition at a clip end,
Effect Controls rows (type, parameters, one undo each), adapter params, save / open, preview = export, speed.
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "f1_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QCheckBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import fx_registry as reg, transitions as trs
from editor.model import TRANSITIONS, Clip, Project, transition_params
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
    img, arr = renderer.render(*args)
    o = arr.copy()
    del img
    return o

W, H = 160, 90
RED, GREEN, BLUE = (0, 0, 255), (0, 255, 0), (255, 0, 0)      # BGR
img_path = os.path.join(out, "f1_a.png")
a_img = np.zeros((H, W, 3), np.uint8)
a_img[:, :W // 2] = RED
a_img[:, W // 2:] = GREEN
cv2.imwrite(img_path, a_img)

def project(kind, params=None, before=0.5):
    """A (image: red | green) 0–2 s, B (blue matte) 2–4 s on V1, transition 1 s on B."""
    p = Project()
    p.width, p.height = W, H
    v1 = p.tracks_of("video")[-1]
    a = Clip("image", v1.id, 0.0, 2.0, path=img_path, id="A")
    b = Clip("color", v1.id, 2.0, 2.0, fill="#0000ff", id="B")
    b.trans_in = {"type": kind, "dur": 1.0, "before": before}
    if params:
        b.trans_in["params"] = dict(params)
    p.clips += [a, b]
    return p

R = Renderer(export=True)
def at(p, t):
    return frame_copy(R, p, t, W, H)[..., :3].astype(int)
def col(f, x, y):
    return tuple(int(v) for v in f[y, x])
def near(c, want, tol=12):
    return all(abs(a - b) <= tol for a, b in zip(c, want))
T0, T50, T100 = 1.5005, 2.0, 2.4995

# ---------------- definitions
for k in ("film_dissolve", "iris_round", "iris_box", "slide", "split", "band_wipe"):
    e = reg.get("trans:" + k)
    check(k in TRANSITIONS and e is not None and e.desc, f"{k}: defined + registry")
check(transition_params({"type": "push"}) == {"direction": "right"}
      and transition_params({"type": "wipe", "params": {"softness": 500, "direction": "x"}})["softness"] == 100
      and transition_params({"type": "wipe", "params": {"direction": "x"}})["direction"] == "left",
      "parameters: defaults, clamping, unknown choice -> default")

# ---------------- every transition: all A at 0 %, all B at 100 %
for k in TRANSITIONS:
    p = project(k)
    f0, f1 = at(p, T0), at(p, T100)
    a_ok = near(col(f0, 20, 45), RED, 25) and near(col(f0, 140, 45), GREEN, 25)
    b_ok = near(col(f1, 20, 45), BLUE, 25) and near(col(f1, 140, 45), BLUE, 25)
    if k in ("dip_black", "dip_white"):
        a_ok, b_ok = True, b_ok
    check(a_ok and b_ok, f"{k}: A at 0 %, B at 100 %")

# ---------------- old transitions at their defaults: same pixels as before parameters existed
f = at(project("wipe"), T50)
check(near(col(f, 70, 45), BLUE) and near(col(f, 90, 45), GREEN), "Wipe (default): left half B at 50 %")
f = at(project("push"), T50)
check(near(col(f, 20, 45), GREEN) and near(col(f, 140, 45), BLUE), "Push (default From Right): A pushed left")
f = at(project("cross"), T50)
check(near(col(f, 20, 45), (128, 0, 128), 3), "Cross Dissolve 50 %: half / half (gamma-space)")

# ---------------- Film Dissolve: linear-light blend
f = at(project("film_dissolve"), T50)
lin = round(255 * 0.5 ** (1 / 2.2))
check(near(col(f, 20, 45), (lin, 0, lin), 3), f"Film Dissolve 50 %: red + blue in linear light ({col(f, 20, 45)} ≈ {lin})")
f = at(project("film_dissolve"), 1.75)
w_ = 0.25
check(near(col(f, 20, 45), (round(255 * w_ ** (1 / 2.2)), 0, round(255 * (1 - w_) ** (1 / 2.2))), 3), "Film Dissolve 25 %")

# ---------------- Iris Round / Box (+ center, reverse)
f = at(project("iris_round"), T50)
check(near(col(f, 80, 45), BLUE) and near(col(f, 120, 45), BLUE) and near(col(f, 80, 75), BLUE)
      and near(col(f, 2, 2), RED) and near(col(f, 157, 87), GREEN), "Iris Round 50 %: B in a circle, A in the corners")
fb = at(project("iris_box"), T50)
box_in = near(col(fb, 115, 30), BLUE) and near(col(fb, 45, 60), BLUE)
corner_out = near(col(fb, 5, 3), RED) and near(col(fb, 155, 87), GREEN)
round_low = near(col(f, 80, 85), BLUE)          # 40 px below the center: inside the circle (r ≈ 46)
box_low = near(col(fb, 80, 85), BLUE)           # but below the box (half height ≈ 23)
check(box_in and corner_out and round_low and not box_low and near(col(fb, 119, 45), BLUE),
      "Iris Box 50 %: a frame-shaped rectangle, not a circle")
f = at(project("iris_round", {"reverse": True}), T50)
check(near(col(f, 80, 45), GREEN) or near(col(f, 78, 45), RED), "Iris Round Reverse: A stays in the middle")
check(near(col(f, 2, 2), BLUE) and near(col(f, 157, 87), BLUE), "Iris Round Reverse: B from the edges")
f = at(project("iris_round", {"center_x": 0, "center_y": 0}), 1.65)
check(near(col(f, 3, 3), BLUE) and near(col(f, 150, 85), GREEN), "Iris Center top-left: grows from the corner")

# ---------------- Band Wipe
f = at(project("band_wipe"), T50)
check(near(col(f, 40, 5), BLUE) and near(col(f, 120, 5), GREEN), "Band Wipe: band 1 from the left")
check(near(col(f, 120, 18), BLUE) and near(col(f, 40, 18), RED), "Band Wipe: band 2 from the right")
f = at(project("band_wipe", {"direction": "top", "bands": 4}), T50)
check(near(col(f, 10, 20), BLUE) and near(col(f, 10, 70), RED) and near(col(f, 60, 70), BLUE)
      and near(col(f, 60, 20), RED), "Band Wipe vertical, 4 bands: down / up alternately")

# ---------------- Slide vs Push, directions
f = at(project("slide"), T50)
check(near(col(f, 20, 45), RED) and near(col(f, 140, 45), BLUE), "Slide 50 %: B covers the right half, A does not move")
f = at(project("slide", {"direction": "top"}), T50)
check(near(col(f, 20, 20), BLUE) and near(col(f, 20, 70), RED), "Slide From Top")
f = at(project("push", {"direction": "bottom"}), T50)
check(near(col(f, 20, 70), BLUE) and near(col(f, 20, 20), RED), "Push From Bottom: B below, A pushed up")
f = at(project("push", {"direction": "left"}), T50)
check(near(col(f, 20, 45), BLUE) and near(col(f, 140, 45), RED), "Push From Left: A's left half pushed right")

# ---------------- Split
f = at(project("split"), T50)
check(near(col(f, 80, 45), BLUE) and near(col(f, 50, 45), BLUE) and near(col(f, 20, 45), RED)
      and near(col(f, 140, 45), GREEN), "Split 50 %: halves of A slid apart, B in the gap")
f = at(project("split", {"orientation": "horizontal"}), T50)
check(near(col(f, 20, 45), BLUE) and near(col(f, 20, 10), RED) and near(col(f, 140, 80), GREEN),
      "Split horizontal: top / bottom halves")

# ---------------- edges: softness, border
f = at(project("wipe", {"direction": "right"}), T50)
check(near(col(f, 90, 45), BLUE) and near(col(f, 70, 45), RED), "Wipe From Right")
hard = at(project("wipe", {"direction": "right"}), T50)
soft = at(project("wipe", {"direction": "right", "softness": 100}), T50)
mid = col(soft, 80, 45)
check(30 < mid[0] < 220 and near(col(soft, 60, 45), RED) and near(col(soft, 100, 45), BLUE),
      f"Edge Softness feathers the edge ({mid})")
bord = at(project("wipe", {"direction": "right", "border_width": 6, "border_color": "#ffff00"}), T50)
check(near(col(bord, 80, 45), (0, 255, 255), 30) and near(col(bord, 70, 45), RED), "Border: yellow band on the edge")
ib = at(project("iris_round", {"border_width": 4, "border_color": "#ffffff"}), T50)
ring = [col(ib, 80 + int(r), 45) for r in range(30, 60)]
check(any(near(c_, (255, 255, 255), 30) for c_ in ring), "Iris border ring")

# ---------------- transition at a clip end (no next clip): the clip leaves through the shape
p = project("cross")
p.clips[1].trans_in = None
p.clips[1].trans_out = {"type": "iris_round", "dur": 1.0}
f = at(p, 3.5)
check(near(col(f, 80, 45), (0, 0, 0)) and near(col(f, 2, 2), BLUE), "Iris at a clip end: B closes to the center")

# ---------------- adapter, save / open, preview = export
p = project("iris_box", {"center_x": 30})
tr = trs.get(p, "v:B:in")
check(tr.params == {"center_x": 30} and tr.settings["center_y"] == 50.0 and tr.name == "Iris Box", "adapter: params")
check(trs.update(p, "v:B:in", params={"reverse": True}) and p.clip("B").trans_in["params"] == {"center_x": 30, "reverse": True},
      "adapter: params written back")
check(not trs.update(p, "v:B:in", params={"nope": 1}), "adapter: unknown parameter refused")
path = os.path.join(out, "f1.hcproj")
p.save(path)
back = Project.load(path)
check(back.clip("B").trans_in == p.clip("B").trans_in, "saved and opened")
d = float(np.abs(frame_copy(Renderer(), p, 2.1, W, H).astype(int) - frame_copy(Renderer(export=True), back, 2.1, W, H).astype(int)).mean())
check(d < 0.5, f"preview = export of the saved project ({d:.3f})")
old = Project.from_dict({"width": W, "height": H, "tracks": [{"id": "v", "kind": "video", "name": "V1"}],
                         "clips": [{"id": "x", "kind": "color", "track_id": "v", "start": 0, "duration": 2,
                                    "trans_in": {"type": "wipe", "dur": 1}}]})
check("params" not in old.clip("x").trans_in, "old project: no params added")

# Strips, including a partial last row, must match full-frame premultiplied arithmetic.
from editor.render import composite_offscreen
from types import SimpleNamespace
rng = np.random.default_rng(16)
canvas, layer = rng.integers(0, 256, (2, 77, 117, 4), dtype=np.uint8)
alpha, border = rng.random((2, 77, 117), dtype=np.float32)
alpha[:32] = border[:32] = 0
alpha[32:64] = 0
la = layer.astype(np.float32) / 255.
base = canvas.astype(np.float32) / 255.
a, b = alpha[..., None], border[..., None]
expected = la * a + base * (1 - la[..., 3:4] * a)
expected = np.array([0., 1., 0., 1.], np.float32) * b + expected * (1 - b)
mods = SimpleNamespace(film=None, matte=lambda w, h, k: (alpha, border, (0, 255, 0)))
composite_offscreen(canvas, layer, mods, 117, 77, 1.)
check(np.array_equal(canvas, np.clip(expected * 255 + .5, 0, 255).astype(np.uint8)), "strip matte matches every pixel")

# Check the sparse opaque path against the full float expression.
rng = np.random.default_rng(60)
dst = rng.integers(0,256,(540,960,4),dtype=np.uint8)
src = rng.integers(0,256,dst.shape,dtype=np.uint8)
src[...,3] = 255
mask = np.zeros(dst.shape[:2],np.float32)
mask[:,:400] = 1.
mask[:,400:470] = rng.random((540,70))
line = np.zeros_like(mask)
line[:,390:395] = .65
a,b = mask[...,None],line[...,None]
ref = src.astype(np.float32)/255*a + dst.astype(np.float32)/255*(1-a)
ref = np.array([0.,1.,0.,1.],np.float32)*b + ref*(1-b)
mods = SimpleNamespace(film=None, matte=lambda w,h,k:(mask,line,(0,255,0)))
composite_offscreen(dst,src,mods,960,540,1.)
check(np.array_equal(dst,np.clip(ref*255+.5,0,255).astype(np.uint8)), "opaque matte matches every pixel")

# speed at 1080p
p = project("iris_round", {"softness": 30, "border_width": 4})
p.width, p.height = 1920, 1080
R2 = Renderer(export=True)
frame_copy(R2, p, 2.0, 1920, 1080)
t_ = time.perf_counter()
for i in range(3):
    frame_copy(R2, p, 1.9 + i * 0.05, 1920, 1080)
ms = (time.perf_counter() - t_) / 3 * 1000
print(f"Iris Round (soft + border) 1080p: {ms:.0f} ms / frame")
check(ms < 400, f"matte transition at 1080p under 0.4 s / frame ({ms:.0f} ms)")

# ---------------- Effect Controls
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
v1 = s.project.tracks_of("video")[-1]
A = Clip("color", v1.id, 0.0, 2.0, fill="#ff0000")
B = Clip("color", v1.id, 2.0, 2.0, fill="#0000ff", trans_in={"type": "iris_round", "dur": 1.0, "before": 0.5})
s.project.clips += [A, B]
s.structure()
ed = w.timeline.transitions
ed.select((B.id, "in"))
pump()
w.effect_controls.rebuild()
pump()
ec = w.effect_controls
typ = ec.findChild(QComboBox, "TransitionType")
check(typ is not None and typ.currentData() == "iris_round", "Effect Controls: transition type menu")
check(ec.findChild(QCheckBox, "TransitionParam_reverse") is not None
      and ec.findChild(QDoubleSpinBox, "TransitionParam_center_x") is not None, "Effect Controls: parameter rows")
check(ed.set_param("center_x", 25.0) and s.project.clip(B.id).trans_in["params"] == {"center_x": 25.0}, "set a parameter")
check(ed.set_param("softness", 999) and s.project.clip(B.id).trans_in["params"]["softness"] == 100.0, "clamped")
s.undo()
pump()
check(s.project.clip(B.id).trans_in["params"] == {"center_x": 25.0}, "one undo per change")
ed.select((B.id, "in"))
check(ed.set_type("band_wipe") and s.project.clip(B.id).trans_in["type"] == "band_wipe"
      and s.project.clip(B.id).trans_in["dur"] == 1.0, "change the type, duration kept")
pump()
w.effect_controls.rebuild()
pump()
check(ec.findChild(QDoubleSpinBox, "TransitionParam_bands") is not None, "rows follow the new type")
ec.grab().save(os.path.join(out, "f1_ec.png"))
s.dirty = False
print("FAILS:", len(fails))
w.close()
sys.exit(1 if fails else 0)
