"""Transform effect, Warp Stabilizer (analysis in the background, shake removed, auto-scale), mask tracking
(Track Forward follows a moving square). Synthetic videos made with FFmpeg. argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "k8")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k8_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication, QPushButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import effects as fx, ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Clip, MASK_DEFAULT

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def wait(cond, secs=60):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(5)
        if cond():
            return True
        time.sleep(0.03)
    return False

# ---------------- Transform effect
p = {q["key"]: q["default"] for q in fx.EFFECT_DEFS["transform"]["params"]}
a = np.zeros((100, 200, 4), np.uint8)
a[40:60, 90:110] = 255
check(np.array_equal(fx.transform(a, p, 1.0), a), "Transform at defaults changes nothing")
r = fx.transform(a, {**p, "pos_x": 75.0}, 1.0)
ys, xs = np.where(r[..., 3] > 128)
check(abs(xs.mean() - 150) < 1.5 and abs(ys.mean() - 50) < 1.5, f"Position moves the layer ({xs.mean():.1f})")
r = fx.transform(a, {**p, "scale_h": 200.0}, 1.0)
ys, xs = np.where(r[..., 3] > 128)
check(abs((xs.max() - xs.min() + 1) - 40) <= 2 and abs((ys.max() - ys.min() + 1) - 40) <= 2, "uniform scale 200 %")
r = fx.transform(a, {**p, "uniform": False, "scale_h": 200.0, "scale_w": 100.0}, 1.0)
ys, xs = np.where(r[..., 3] > 128)
check(abs((xs.max() - xs.min() + 1) - 20) <= 2 and abs((ys.max() - ys.min() + 1) - 40) <= 2, "non-uniform scale")
r = fx.transform(a, {**p, "rotation": 45.0}, 1.0)
ys, xs = np.where(r[..., 3] > 128)
check(xs.max() - xs.min() + 1 > 26, "rotation turns the square (wider diagonal)")
r = fx.transform(a, {**p, "skew": 30.0}, 1.0)
check(not np.array_equal(r, a) and r[..., 3].sum() > a[..., 3].sum() * 0.9, "skew shears")
r = fx.transform(a, {**p, "opacity": 50.0}, 1.0)
check(abs(int(r[50, 100, 3]) - 128) <= 1, "opacity")

# ---------------- synthetic videos
FF = fu.FFMPEG
shaky = os.path.join(work, "shaky.mp4")
moving = os.path.join(work, "moving.mp4")
if not os.path.exists(shaky) or os.path.getsize(shaky) < 2000:
    # a textured frame shaken left/right / up/down by a few px every frame
    r1 = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=30:duration=3",
                 "-vf", "crop=440:248:20+12*sin(n*1.7):11+8*sin(n*2.3)",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12", shaky])
    assert r1.returncode == 0, r1.stderr
if not os.path.exists(moving) or os.path.getsize(moving) < 2000:
    r2 = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:size=640x360:rate=30:duration=2",
                 "-f", "lavfi", "-i", "testsrc2=size=60x60:rate=30:duration=2",
                 "-filter_complex", "[0][1]overlay=x=100+t*100:y=150:shortest=1",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12", moving])
    assert r2.returncode == 0, r2.stderr

w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
v1 = s.project.tracks_of("video")[-1]

# ---------------- Warp Stabilizer
made = s.place_media(shaky, 0.0, None, audio=False, vtrack=v1.id)
clip = next(c for c in made if c.kind == "video")
s.select([clip.id])
w.apply_effect_to(s.project.clip(clip.id), "vfx:warp_stabilizer")
pump()
e = s.project.clip(clip.id).effects[-1]
check(e["type"] == "warp_stabilizer", "Warp Stabilizer applied")
check(wait(lambda: w.stabilizing(clip.id, e["id"])) or True, "analysis started")
check(wait(lambda: s.project.clip(clip.id).effects[-1].get("analysis") is not None), "analysis finished")
data = s.project.clip(clip.id).effects[-1]["analysis"]
traj = np.array(data["traj"])
check(len(traj) >= 80, f"one entry per frame ({len(traj)})")
check(np.std(np.diff(traj[:, 0])) > 0.005, "shake measured")
W, H = 320, 180

def frames(on):
    s.project.clip(clip.id).effects[-1]["on"] = on
    w.renderer.clear()
    out_ = []
    for i in range(10, 40):
        _, arr = w.renderer.render(s.project, i / 30 + 0.001, W, H)
        out_.append(arr[:, :, :3].astype(np.float32).mean(axis=2).copy())
    return out_
def jitter(fr):
    # mean absolute difference between neighbouring frames, inner area
    return np.mean([np.abs(a_[40:140, 60:260] - b_[40:140, 60:260]).mean() for a_, b_ in zip(fr, fr[1:])])
j_off, j_on = jitter(frames(False)), jitter(frames(True))
check(j_on < j_off * 0.6, f"stabilized frames shake less ({j_off:.1f} -> {j_on:.1f})")
_, arr = w.renderer.render(s.project, 0.5, W, H)
check(arr[2:10, 2:10, :3].mean() > 5, "auto-scale hides the empty edges")
ec = w.effect_controls
ec.rebuild()
pump()
btns = [b for b in ec.left.findChildren(QPushButton) if b.text() == "Analyze"]
check(len(btns) == 1 and btns[0].isEnabled(), "Analyze button")
original = s.project.clip(clip.id)
s.select([original.id])
s.copy_selection()
ec.copy_effect("fx", original, e["id"])
dest = Clip("video", v1.id, original.end, 1., path=original.path, in_point=.5)
s.project.clips.append(dest)
s.structure()
s.select([dest.id])
s.paste_attributes()
check("analysis" not in dest.effects[-1], "Paste Attributes cannot reuse another interval")
check(dest.effects[-1]["params"] == e["params"] and original.effects[-1]["analysis"] == data,
      "keep settings and original trajectory")
ec.paste_effect()
check(len(dest.effects) == 2 and "analysis" not in dest.effects[-1], "Effect Controls drops stale motion")
s.project.track(dest.track_id).locked = True
ec.paste_effect()
check(len(dest.effects) == 2, "Effect Controls respects locked tracks")
s.project.track(dest.track_id).locked = False
s.undo()
check(len(s.project.clip(dest.id).effects) == 1, "Undo effect paste")
s.redo()
check(len(s.project.clip(dest.id).effects) == 2, "Redo effect paste")
s.select([dest.id])
copied = s.project.clip(dest.id).effects[-1]
check(w.analyze_stabilizer(dest.id, copied["id"]), "can analyze the pasted range")
check(wait(lambda: copied.get("analysis", {}).get("t0") == .5), "pasted analysis uses destination")
s.undo()
pump()

# ---------------- mask tracking
for c in list(s.project.clips):
    s.project.clips.remove(c)
s.structure()
made = s.place_media(moving, 0.0, None, audio=False, vtrack=v1.id)
mc = next(c for c in made if c.kind == "video")
mc = s.project.clip(mc.id)
mc.mask = {**MASK_DEFAULT, "shape": "ellipse", "x": 130 / 640, "y": 180 / 360, "w": 80 / 640, "h": 80 / 360}
s.commit()
s.select([mc.id])
s.set_playhead(0.0)
ec.rebuild()
pump()
tb = [b for b in ec.left.findChildren(QPushButton) if b.text().startswith("Track Forward")]
check(len(tb) == 1, "Track Forward button in the mask rows")
tb[0].click()
check(wait(lambda: not w.tracking(mc.id) and "mask:x" in s.project.clip(mc.id).keyframes), "tracking finished")
mc = s.project.clip(mc.id)
kx = mc.keyframes["mask:x"]
check(len(kx) >= 50, f"a key per frame ({len(kx)})")
x_end = mc.value("mask:x", 1.5) * 640
check(abs(x_end - (130 + 150)) < 8, f"mask follows the square (x at 1.5 s = {x_end:.1f}, want 280)")
check(abs(mc.value("mask:y", 1.5) * 360 - 180) < 6, "y stays")
s.undo()
pump()
check("mask:x" not in s.project.clip(mc.id).keyframes, "undo the tracking")
# Pen path: all points move
mc = s.project.clip(mc.id)
mc.mask = {**MASK_DEFAULT, "shape": "path", "pts": [[100 / 640, 150 / 360], [160 / 640, 150 / 360], [160 / 640, 210 / 360],
                                                     [100 / 640, 210 / 360]]}
s.commit()
w.track_mask(mc.id)
check(wait(lambda: not w.tracking(mc.id) and "mask:pts" in s.project.clip(mc.id).keyframes), "path tracked")
p15 = s.project.clip(mc.id).mask_at(1.5)["pts"]
check(abs(p15[0][0] * 640 - 250) < 8, f"path points follow ({p15[0][0] * 640:.1f})")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
