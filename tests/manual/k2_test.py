"""Effects: Ultra Key (matte, spill, outputs), Brightness & Contrast, Invert, Mosaic, Posterize, Find Edges,
Noise, Drop Shadow; effect presets (save, Effects panel, apply with keyframes, delete); eyedropper;
drag-reorder in Effect Controls. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "k2_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent, QDragEnterEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import effects as fx, fx_presets
from editor.mainwindow import MainWindow
from editor.model import Clip

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

def run(kind, a, **over):
    p = {q["key"]: q["default"] for q in fx.EFFECT_DEFS[kind]["params"]}
    p.update(over)
    fn = fx.PROCESS[kind]
    return fn(a, p, 1.0, 0.5) if kind in fx.TIME_AWARE else fn(a, p, 1.0)

def solid(bgr, h=40, w=60, alpha=255):
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = (np.array(bgr, np.float32) * alpha / 255 + 0.5).astype(np.uint8)
    a[..., 3] = alpha
    return a

# ---------------- processing
img = solid((0, 255, 0))                       # green screen ...
img[10:30, 20:40, :3] = (60, 90, 200)          # ... with a skin-ish subject (BGR)
k = run("ultra_key", img)
check(k[0, 0, 3] == 0 and k[20, 30, 3] == 255, "Ultra Key: green keyed out, subject kept")
check(k[0, 0, :3].max() == 0, "keyed pixels stay premultiplied (black)")
al = run("ultra_key", img, output="alpha")
check(al[0, 0, 0] == 0 and al[20, 30, 0] == 255 and al[0, 0, 3] == 255, "Alpha Channel output shows the matte")
spill = solid((80, 200, 120))                  # greenish fringe
s0 = run("ultra_key", spill, spill=0.0, tolerance=0.0, softness=1.0)
s1 = run("ultra_key", spill, spill=100.0, tolerance=0.0, softness=1.0)
g_ratio = lambda a: a[..., 1].astype(float).mean() / max(1.0, a[..., 2].astype(float).mean())
check(s1[0, 0, 3] > 0 and g_ratio(s1) < g_ratio(s0) - 0.05 or s1[0, 0, 3] == 0,
      "spill suppression lowers green dominance")
blue = solid((255, 0, 0))
check(run("ultra_key", blue, key_color="#0000ff")[0, 0, 3] == 0 and run("ultra_key", blue)[0, 0, 3] == 255,
      "key colour setting (blue screen)")
grey = solid((128, 128, 128))
check(run("ultra_key", grey)[0, 0, 3] == 255, "grey is not keyed")
check(np.array_equal(run("ultra_key", grey, key_color="#808080"), grey), "grey key colour does nothing")
b = run("brightness_contrast", grey, brightness=50)
check(b[0, 0, 0] > 180, f"brightness +50 ({b[0, 0, 0]})")
c_ = run("brightness_contrast", solid((100, 100, 100)), contrast=50)
check(c_[0, 0, 0] < 90, f"contrast pushes darks down ({c_[0, 0, 0]})")
inv = run("invert", solid((10, 20, 30)))
check(tuple(inv[0, 0, :3]) == (245, 235, 225), "Invert")
half = run("invert", solid((10, 20, 30), alpha=128))
check(half[0, 0, 3] == 128 and abs(int(half[0, 0, 0]) - 123) <= 2, "Invert respects alpha (premultiplied)")
grad = np.zeros((40, 60, 4), np.uint8)
grad[..., 0] = np.arange(60, dtype=np.uint8)[None, :] * 4
grad[..., 3] = 255
mo = run("mosaic", grad, h_blocks=6, v_blocks=4)
check(len(np.unique(mo[0, :, 0])) == 6, "Mosaic: 6 horizontal blocks")
po = run("posterize", grad, levels=2)
check(set(np.unique(po[..., 0])) <= {0, 255}, "Posterize 2 levels")
edge = solid((0, 0, 0))
edge[:, 30:, :3] = 255
fe = run("find_edges", edge)
check(fe[20, 29, 0] < 100 and fe[20, 5, 0] > 240, "Find Edges: dark line at the edge, white elsewhere")
n1, n2 = run("noise", grey), run("noise", grey)
check(np.array_equal(n1, n2) and n1[..., 0].std() > 3, "Noise: grain, same frame same grain")
lay = np.zeros((60, 60, 4), np.uint8)
lay[20:40, 20:40] = 255
ds = run("drop_shadow", lay, distance=10.0, softness=0.0, opacity=100.0)
check(ds[45, 45, 3] > 200 and tuple(ds[45, 45, :3]) == (0, 0, 0), "Drop Shadow down-right, black")
check(tuple(ds[30, 30]) == (255, 255, 255, 255), "layer stays on top of its shadow")
so = run("drop_shadow", lay, distance=10.0, softness=0.0, opacity=100.0, shadow_only=True)
check(so[25, 25, 3] == 0, "Shadow Only hides the layer")
check(fx.EFFECT_DEFS["ultra_key"]["cat"] in fx.EFFECT_CATEGORIES and
      all(d["cat"] in fx.EFFECT_CATEGORIES for d in fx.EFFECT_DEFS.values()), "every category listed")

# ---------------- app
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
v1 = pr().tracks_of("video")[-1]
v2 = pr().tracks_of("video")[-2]
bg = Clip("color", v1.id, 0.0, 4.0, fill="#3050c0")
gs = Clip("color", v2.id, 0.0, 4.0, fill="#00ff00")
gs.mask = {"shape": "rect", "x": 0.5, "y": 0.5, "w": 2.0, "h": 2.0, "feather": 0.0}    # forces the layer path
pr().clips += [bg, gs]
s.structure()
s.select([gs.id])
s.set_playhead(1.0)
for k_ in ("ultra_key", "drop_shadow", "invert"):
    w.apply_effect_to(pr().clip(gs.id), "vfx:" + k_)
pump()
cg = pr().clip(gs.id)
check([e["type"] for e in cg.effects] == ["ultra_key", "drop_shadow", "invert"], "three effects applied")
W, H = 320, 180
_, arr = w.renderer.render(pr(), 1.0, W, H)
px = arr[90, 160, :3].copy()
check(abs(int(px[0]) - 0xc0) < 12 and abs(int(px[2]) - 0x30) < 12, f"green screen keyed: background shows ({px})")

# Effects panel lists the new categories
cats = [w.effects.tree.topLevelItem(i).text(0) for i in range(w.effects.tree.topLevelItemCount())]
ve = next(w.effects.tree.topLevelItem(i) for i in range(w.effects.tree.topLevelItemCount())
          if w.effects.tree.topLevelItem(i).text(0) == "Video Effects")
subs = [ve.child(i).text(0) for i in range(ve.childCount())]
check("Keying" in subs and "Stylize" in subs and not any("›" in c for c in cats),
      f"Effects panel: Video Effects folder holds the category folders ({subs})")
check(all(ve.child(i).child(0).data(0, Qt.ItemDataRole.UserRole).startswith("vfx:") for i in range(ve.childCount())),
      "category folders hold the effects")
w.effects.search.setText("key")
ve2 = next(w.effects.tree.topLevelItem(i) for i in range(w.effects.tree.topLevelItemCount())
           if w.effects.tree.topLevelItem(i).text(0) == "Video Effects")
check(ve2.isExpanded() and ve2.childCount() >= 1 and ve2.child(0).isExpanded(), "search opens the matching sub-folders")
w.effects.search.setText("")
check("Presets" not in cats, "no Presets folder while there are none")

# ---------------- Effect Controls: drag reorder via the header drop
w.docks["effect_controls"].show()
ec = w.effect_controls
ec.rebuild()
pump()
fids = [e["id"] for e in cg.effects]
from editor.widgets import Section
secs = {sec.key: sec for sec in ec.left.findChildren(Section)}
check(all(("ec.fx." + f) in secs for f in fids), "one section per effect")
hdr = secs["ec.fx." + fids[2]].header          # drop Invert on Ultra Key's upper half -> first
md = QMimeData()
md.setData("application/x-astrocut-fx", fids[2].encode())
target = secs["ec.fx." + fids[0]].header
ev = QDragEnterEvent(QPointF(10, 2).toPoint(), Qt.DropAction.MoveAction, md, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
QApplication.sendEvent(target, ev)
check(ev.isAccepted(), "effect header accepts an effect drag")
n = len(s.history.labels)
QApplication.sendEvent(target, QDropEvent(QPointF(10, 2), Qt.DropAction.MoveAction, md, Qt.MouseButton.LeftButton,
                                          Qt.KeyboardModifier.NoModifier))
pump()
check([e["id"] for e in pr().clip(gs.id).effects] == [fids[2], fids[0], fids[1]], "dropped above -> moved first")
check(len(s.history.labels) == n + 1, "one undo step")
check(ec.fx_drop(fids[2], fids[1], below=True) and
      [e["id"] for e in pr().clip(gs.id).effects] == [fids[0], fids[1], fids[2]], "drop below -> after it")
pump()
s.undo(); s.undo()
pump()
check([e["id"] for e in pr().clip(gs.id).effects] == fids, "undo restores the order")

# ---------------- presets
cg = pr().clip(gs.id)
e_ds = cg.effects[1]
e_ds["params"]["distance"] = 25.0
cg.toggle_animation(f"fx:{e_ds['id']}:opacity", 0.5)
cg.set_value(f"fx:{e_ds['id']}:opacity", 2.0, 90.0)
s.commit()
ec.rebuild()
pump()
p = ec.save_preset([e_ds["id"], cg.effects[0]["id"]], name="Green + Shadow")
check(p is not None and [e["type"] for e in p["effects"]] == ["ultra_key", "drop_shadow"],
      "preset keeps stack order")
check(fx_presets.get("Green + Shadow") is not None, "preset stored in the (test) settings")
cats = [w.effects.tree.topLevelItem(i).text(0) for i in range(w.effects.tree.topLevelItemCount())]
check(cats[:2] == ["Recently Used", "Presets"], "Effects panel shows a Presets folder (after Recently Used)")
item = w.effects.folder_item("Presets").child(0)
check(item.data(0, Qt.ItemDataRole.UserRole) == "preset:Green + Shadow", "preset item key")
other = Clip("color", v1.id, 4.0, 3.0, fill="#808080")
pr().clips.append(other)
s.structure()
s.select([other.id])
w.effects._dbl(item, 0)
pump()
co = pr().clip(other.id)
check([e["type"] for e in co.effects] == ["ultra_key", "drop_shadow"], "double-click applies the preset")
nd = co.effects[1]
check(nd["id"] != e_ds["id"] and nd["params"]["distance"] == 25.0, "new ids, settings kept")
keys = co.keyframes.get(f"fx:{nd['id']}:opacity", [])
check(len(keys) == 2 and keys[1][1] == 90.0, "preset keyframes come along")
s.undo()
pump()
check(not pr().clip(other.id).effects, "undo applying a preset")
check(fx_presets.save("Green + Shadow", co, []) is None, "empty preset refused")
fx_presets.save("Green + Shadow", cg, [cg.effects[2]["id"]])
check(len(fx_presets.load()) == 1 and fx_presets.get("Green + Shadow")["effects"][0]["type"] == "invert",
      "same name replaces")
check(fx_presets.remove("Green + Shadow") and not fx_presets.load(), "delete preset")

# ---------------- eyedropper: samples the composite without this effect
s.select([gs.id])
ec.rebuild()
pump()
cg = pr().clip(gs.id)
uk = cg.effects[0]
uk["params"]["key_color"] = "#ff00ff"
s.commit()
ec.fx_eyedropper(uk["id"], "key_color")
pv = w.program.view
check(pv.pick_cb is not None, "eyedropper arms the Program Monitor")
w.render_program()
pump()
r = pv.target_rect()
c0 = r.center()
QApplication.sendEvent(pv, QMouseEvent(QEvent.Type.MouseButtonPress, c0, c0, Qt.MouseButton.LeftButton,
                                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
QApplication.sendEvent(pv, QMouseEvent(QEvent.Type.MouseButtonRelease, c0, c0, Qt.MouseButton.LeftButton,
                                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
pump()
kc = pr().clip(gs.id).effects[0]["params"]["key_color"]
check(kc.lower() == "#00ff00", f"picked the green screen ({kc})")
check(pr().clip(gs.id).effects[0]["on"] and pv.pick_cb is None, "effect back on, pick mode off")
ec.fx_eyedropper(uk["id"], "key_color")
QApplication.sendEvent(pv, QMouseEvent(QEvent.Type.MouseButtonPress, c0, c0, Qt.MouseButton.RightButton,
                                       Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier))
pump()
check(pv.pick_cb is None and pr().clip(gs.id).effects[0]["params"]["key_color"] == kc, "right-click cancels")
eds = [b for b in ec.left.findChildren(QToolButton) if "Eyedropper" in b.toolTip()]
check(len(eds) >= 1, "eyedropper button next to color settings")
ec.grab().save(os.path.join(out, "k2_ec.png"))

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
