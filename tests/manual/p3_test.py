"""Phase 3: keyframe interpolation, anchor point, blend modes, scrubby fields. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p3_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.model import Clip, Project, key_interp
from editor.render import Renderer
from editor import ffmpeg_utils as fu
from editor.widgets import ScrubSpin

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def near(a, b, eps=1e-3):
    return abs(a - b) < eps
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# ---------------- interpolation
c = Clip("image", "x", 10.0, 4.0)
c.keyframes["opacity"] = [[0.0, 0.0], [2.0, 1.0]]
check(near(c.value("opacity", 11.0), 0.5) and near(c.value("opacity", 10.5), 0.15625), "missing interp = old bezier curve")
c.set_interp("opacity", 0.0, "linear"); c.set_interp("opacity", 2.0, "linear")
check(near(c.value("opacity", 10.5), 0.25), "linear")
c.set_interp("opacity", 0.0, "hold")
check(near(c.value("opacity", 11.99), 0.0) and near(c.value("opacity", 12.0), 1.0), "hold keeps value until next key")
c.set_interp("opacity", 0.0, "ease_out")
check(near(c.value("opacity", 10.5), 0.0625), "ease out leaves slowly")
c.set_interp("opacity", 0.0, "linear"); c.set_interp("opacity", 2.0, "ease_in")
check(near(c.value("opacity", 10.5), 0.4375), "ease in arrives slowly")
c.set_interp("opacity", 2.0, "bezier")
check(len(c.keyframes["opacity"][1]) == 2, "bezier stored compactly (2 items)")
check(not c.set_interp("opacity", 1.0, "linear"), "set_interp on missing key refused")

# split / shift keep interpolation
from editor.session import Session
s = Session()
pr = s.project
v1 = pr.tracks_of("video")[-1]
cl = Clip("color", v1.id, 0.0, 4.0)
cl.keyframes["opacity"] = [[0.0, 0.0, "hold"], [1.0, 1.0, "linear"], [3.0, 0.5, "ease_in"]]
pr.clips.append(cl)
right = s._split_clip(cl, 2.0)
check(right.keyframes["opacity"][-1] == [1.0, 0.5, "ease_in"], "split keeps interpolation on the right part")
check(cl.keyframes["opacity"][0] == [0.0, 0.0, "hold"], "split keeps interpolation on the left part")
s._shift_keys(right, -0.5)
check(right.keyframes["opacity"][-1][2] == "ease_in", "shift keeps interpolation")

# save / load
path = os.path.join(out, "p3_roundtrip.hcproj")
cl.blend, cl.anchor_x = "screen", 0.25
pr.save(path)
p2 = Project.load(path)
c2 = p2.clips[0]
check(c2.blend == "screen" and near(c2.anchor_x, 0.25) and c2.keyframes["opacity"][0][2] == "hold", "blend/anchor/interp saved")
po = Project.from_dict({"version": 2, "clips": [{"kind": "image", "track_id": "t", "start": 0, "duration": 1}]})
check(po.clips[0].blend == "normal" and po.clips[0].anchor_x == 0.5, "old clips default to normal / centre anchor")

# volume ffmpeg expression with hold + 3-item keys
expr = fu._keyframe_expr([[0.0, 1.0, "hold"], [1.0, 0.5, "linear"], [2.0, 1.0]], 1.0)
check("if(lt(t,1)" in expr and expr.count("(t-") == 1, "volume expression handles hold + 3-item keys: " + expr)

# ---------------- render: anchor + blend
img_path = os.path.join(out, "p3_red.png")
im = QImage(400, 200, QImage.Format.Format_RGB32)
im.fill(QColor(200, 40, 40))
im.save(img_path)
W, H = 640, 360
pr = Project(width=W, height=H)
v1, v2 = pr.tracks_of("video")[-1], pr.tracks_of("video")[-2]
from editor.model import MediaInfo
pr.media[img_path] = MediaInfo(path=img_path, kind="image", width=400, height=200, duration=0) \
    if "kind" in MediaInfo.__dataclass_fields__ else None
bg = Clip("color", v1.id, 0.0, 5.0, fill="#808080")
red = Clip("image", v2.id, 0.0, 5.0, path=img_path, scale=0.25)   # fit 640x320 -> 160x80 at scale .25
pr.clips += [bg, red]
r = Renderer()
def px(img, x, y):
    return QColor(img.pixel(x, y)).getRgb()[:3]
img, _ = r.render(pr, 1.0, W, H)
check(px(img, 320, 180)[0] > 180 and px(img, 410, 180)[0] < 140, "centre anchor: layer centred on position")
red.anchor_x = red.anchor_y = 0.0
img, _ = r.render(pr, 1.0, W, H)
check(px(img, 330, 190)[0] > 180 and px(img, 310, 170)[0] < 140, "anchor 0,0: top-left of layer at position")
red.rotation = 90
img, _ = r.render(pr, 1.0, W, H)
check(px(img, 310, 190)[0] > 180 and px(img, 330, 190)[0] < 140, "rotation pivots around the anchor")
red.rotation = 0
red.anchor_x = red.anchor_y = 0.5
red.blend = "multiply"
img, _ = r.render(pr, 1.0, W, H)
got = px(img, 320, 180)
check(abs(got[0] - 100) <= 3 and abs(got[1] - 20) <= 3, f"multiply blend over grey: {got}")
red.blend = "screen"
img, _ = r.render(pr, 1.0, W, H)
got = px(img, 320, 180)
check(got[0] > 220 and abs(got[1] - 148) <= 4, f"screen blend: {got}")
red.blend = "normal"
img, _ = r.render(pr, 1.0, W, H)
check(px(img, 320, 180) == (200, 40, 40), "normal blend unchanged")
check(px(img, 10, 10) == (128, 128, 128), "blend leaves the rest of the frame alone")

# ---------------- scrubby field
sp = ScrubSpin()
sp.setRange(-1000, 1000)
sp.setSingleStep(1)
sp.setValue(10)
sp.resize(100, 24)
sp.show(); pump()
le = sp.lineEdit()
started, finished = [], []
sp.scrubStarted.connect(lambda: started.append(1))
sp.scrubFinished.connect(lambda: finished.append(1))
def send(kind, x, mods=Qt.KeyboardModifier.NoModifier):
    pos = QPointF(x, 10)
    btn = Qt.MouseButton.LeftButton
    e = QMouseEvent(kind, pos, le.mapToGlobal(pos), btn if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                    btn if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton, mods)
    QApplication.sendEvent(le, e)
send(QEvent.Type.MouseButtonPress, 50)
send(QEvent.Type.MouseMove, 70)
check(near(sp.value(), 30) and started, f"drag right 20 px -> +20 ({sp.value()})")
send(QEvent.Type.MouseMove, 52, Qt.KeyboardModifier.ShiftModifier)
check(near(sp.value(), 30), f"Shift = x10 ({sp.value()})")
send(QEvent.Type.MouseMove, 40, Qt.KeyboardModifier.ControlModifier)
check(near(sp.value(), 9), f"Ctrl = x0.1 ({sp.value()})")
send(QEvent.Type.MouseButtonRelease, 40)
check(finished and not sp.editing, "release after drag ends scrub without editing")
send(QEvent.Type.MouseButtonPress, 50)
send(QEvent.Type.MouseButtonRelease, 50)
pump()
check(sp.editing and sp.hasFocus(), "plain click starts typing")
sp.close()

# ---------------- Effect Controls panel
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1600, 950)
w.show()
w.set_workspace("Effects")
pump()
src = os.path.join(scratch, "sample.mp4")
w.s.import_files([src])
made = w.s.place_media(src, 0.0)
vid = next(c for c in made if c.kind == "video")
vid.keyframes["scale"] = [[0.0, 1.0, "linear"], [2.0, 1.2], [4.0, 0.8, "hold"], [6.0, 1.0, "ease_in"]]
vid.keyframes["opacity"] = [[1.0, 1.0, "ease_out"], [5.0, 0.4]]
w.s.select([vid.id], linked=False)
w.s.structure()
w.s.set_playhead(3.0)
pump(30)
ec = w.effect_controls if hasattr(w, "effect_controls") else None
if ec is None:
    from editor.panels.effect_controls import EffectControls
    ec = next(x for x in w.findChildren(EffectControls))
check("anchor_x" in ec.rows and "anchor_y" in ec.rows, "anchor point rows present")
check(isinstance(ec.rows["scale"][0], ScrubSpin), "values are scrubby fields")
ec.blend.setCurrentIndex(ec.blend.findData("overlay"))
check(vid.blend == "overlay", "blend combo sets clip blend")
strip = ec.rows["scale"][2]
strip._set_interp(2.0, "hold")
check(key_interp(vid.key_at("scale", 2.0)) == "hold", "strip menu action sets interpolation")
strip._set_interp(None, "linear")
check(all(key_interp(k) == "linear" for k in vid.keyframes["scale"]), "apply to all keyframes")
vid.keyframes["scale"][1].append("bezier") if len(vid.keyframes["scale"][1]) == 2 else None
vid.set_interp("scale", 2.0, "bezier"); vid.set_interp("scale", 4.0, "hold"); vid.set_interp("scale", 6.0, "ease_in")
w.s.commit()
ec.rebuild()
pump(30)
w.docks["effect_controls"].grab().save(os.path.join(out, "p3_effect_controls.png")) if "effect_controls" in w.docks else None
w.grab().save(os.path.join(out, "p3_window.png"))
w.s.dirty = False
print("docks:", list(w.docks))
print("FAILS:", len(fails))
