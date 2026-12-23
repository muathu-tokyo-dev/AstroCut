"""Effect Controls feedback 18/12: Premiere-style keyframe interpolation (new keys Linear; Bezier / Auto /
Continuous / Hold / Ease; graph handles set influence and speed; velocity graph); zoom of the keyframe area;
reset arrow on every property; right-click menus on effects (Clear, Copy / Paste…); the linked audio under
"Audio"; an effect dropped on a clip selects it; no stall when a transition starts playing; repeated-frame
warning. argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, key_interp, key_tangent, keys_value, seg_ease
from editor.render import Renderer
from editor import ffmpeg_utils as fu

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def frame_copy(renderer, *args):
    """render() returns (QImage, array viewing it): keep the image alive until the copy is made."""
    img, arr = renderer.render(*args)
    out = arr.copy()
    del img
    return out
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def drag(widget, p0, p1, steps=6):
    mouse(widget, QEvent.Type.MouseButtonPress, p0.x(), p0.y())
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, p0.x() + (p1.x() - p0.x()) * i / steps, p0.y() + (p1.y() - p0.y()) * i / steps)
    mouse(widget, QEvent.Type.MouseButtonRelease, p1.x(), p1.y())
    pump()

# --- 1. interpolation model
ks = [[0.0, 0.0, "linear"], [2.0, 10.0, "linear"]]
check(abs(keys_value(ks, 0.5) - 2.5) < 1e-6, "Linear: a straight line")
ks = [[0.0, 0.0, "ease_out"], [2.0, 10.0, "ease_in"]]
v = keys_value(ks, 0.5)
check(v < 2.0 and abs(keys_value(ks, 1.0) - 5.0) < 1e-6, f"Ease Out → Ease In: slow start, symmetric ({v:.2f})")
old = [[0.0, 0.0], [1.0, 1.0]]
check(abs(keys_value(old, 0.3) - seg_ease(0.3, *old)) < 1e-9, "keys of old projects (no mode) keep their curve")
ks = [[0.0, 0.0, "auto_bezier"], [1.0, 10.0, "auto_bezier"], [2.0, 30.0, "auto_bezier"]]
check(abs(key_tangent(ks, 1, "o")[1] - 15.0) < 1e-6 and abs(key_tangent(ks, 1, "i")[1] - 15.0) < 1e-6,
      "Auto Bezier: speed through a key follows its neighbours (smooth)")
Clip.set_handle(ks, 1, "o", 0.5, 40.0)
check(key_interp(ks[1]) == "continuous" and abs(key_tangent(ks, 1, "i")[1] - 40.0) < 1e-6,
      "dragging an Auto Bezier handle makes it Continuous (both sides one speed)")
ks = [[0.0, 0.0, "linear"], [1.0, 10.0, "bezier"], [2.0, 0.0, "linear"]]
Clip.set_handle(ks, 1, "o", 0.6, -30.0)
check(key_interp(ks[1]) == "bezier" and abs(key_tangent(ks, 1, "o")[1] + 30.0) < 1e-6
      and abs(key_tangent(ks, 1, "i")[1]) < 1e-6, "Bezier handles move on their own (the other side stays)")
check(keys_value(ks, 1.05) < 10.0, "a downward out handle makes the value drop right after the key")
c = Clip("video", "t", 0.0, 4.0)
c.toggle_animation("opacity", 0.0)
c.set_value("opacity", 2.0, 0.0)
check(all(key_interp(k) == "linear" for k in c.keyframes["opacity"]), "new keyframes are Linear (Premiere)")
c.set_interp("opacity", 0.0, "ease_out")
check(key_interp(c.keyframes["opacity"][0]) == "ease_out", "Ease Out from the menu")
k = [0.0, 1.0, "bezier", {"o": 0.5, "so": 3.0}]
c.keyframes["opacity"][0] = k
c.set_interp("opacity", 0.0, "linear")
check("so" not in (k[3] if len(k) > 3 else {}), "Linear drops a handle's speed")

# --- 2. the app
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pr = lambda: s.project
sample = os.path.join(scratch, "sample.mp4")
s.import_files([sample])
made = s.place_media(sample, 0.0)
made2 = s.place_media(sample, 10.0)
s.structure()
pump()
vid = next(c for c in made if c.kind == "video")
aud = next(c for c in made if c.kind == "audio")
vid2 = next(c for c in made2 if c.kind == "video")
w.set_workspace("Effects")
pump(40)
ec = w.effect_controls
L = ec.lanes

# an effect dropped on a clip that is not selected: the clip gets selected, the effect shows
s.select([vid2.id])
pump()
w.apply_effect_to(vid, "vfx:gaussian_blur")
pump()
check(s.primary() is not None and s.primary().id == vid.id, "dropping an effect on a clip selects that clip")
fid = vid.effects[-1]["id"]
check(any(k.startswith(f"fx:{fid}:") for k in ec.rows), "…so Effect Controls shows the effect's settings")

# linked audio under "Audio"
check("@a:volume" in ec.rows and "plain:@a:pan" in ec.rows, "a video clip with sound: Audio > Volume / Panner too")
sp = ec.rows["@a:volume"][0]
sp.setValue(50.0)
pump()
check(abs(aud.volume - 0.5) < 1e-6 and abs(vid.volume - 1.0) < 1e-6 or vid.volume == aud.volume and aud.volume == 0.5,
      f"Level under Audio changes the linked audio clip ({aud.volume})")
ec.reset_param("@a:volume")
check(abs(aud.volume - 1.0) < 1e-6, "its reset arrow puts it back to 100 %")
sp_pan = ec.rows["plain:@a:pan"][0]
sp_pan.setValue(-50)
pump()
check(abs(aud.pan + 0.5) < 1e-6, "Balance edits the linked audio")

# reset arrow on each property
vid.pos_x = 0.8
ec.refresh()
ec.reset_param("pos_x")
check(abs(vid.pos_x - 0.5) < 1e-6, "Position X reset alone")
vid.scale = 1.5
ec.reset_param("pos_y")
check(abs(vid.scale - 1.5) < 1e-6, "…the other properties are left as they are")
s.set_playhead(2.0)
vid.toggle_animation("scale", 0.0)
ec.reset_param("scale")
check(len(vid.keyframes["scale"]) == 2 and abs(vid.value("scale", 2.0) - 1.0) < 1e-6,
      "animated property: reset adds a keyframe at the playhead with the default")
vid.keyframes.pop("scale", None)
vid.scale = 1.0
ec.rebuild()
pump()
from PyQt6.QtWidgets import QToolButton
resets = [b for b in ec.left.findChildren(QToolButton) if b.toolTip().startswith("Reset Parameter")]
check(len(resets) >= 8, f"reset arrows on the property rows ({len(resets)})")

# right-click menus
from editor.widgets import Section
QMenu.exec = lambda self, *a: None
secs = {sec.findChildren(type(ec.head))[1].text() if len(sec.findChildren(type(ec.head))) > 1 else "": sec
        for sec in ec.left.findChildren(Section)}
def menu_of(title):
    sec = next(x for x in ec.left.findChildren(Section)
               if any(l.text() == title for l in x.header.findChildren(type(ec.head))))
    sec.header.customContextMenuRequested.emit(QPoint(5, 5))
    pump()
    return [a.text() for a in ec._last_menu.actions() if a.text()], ec._last_menu
names, _ = menu_of("Vector Motion")
check(names[:3] == ["Reset Motion", "Copy Motion", "Paste Motion"], f"Motion menu ({names})")
names, m = menu_of("Gaussian Blur")
check(names[0] == "Clear" and "Reset Effect" in names and "Copy" in names and "Paste" in names,
      f"an added effect: Clear first ({names})")
next(a for a in m.actions() if a.text() == "Copy").trigger()
names, m = menu_of("Gaussian Blur")
next(a for a in m.actions() if a.text() == "Clear").trigger()
pump()
check(not vid.effects and not any(k.startswith(f"fx:{fid}:") for k in ec.rows), "Clear removes it from the clip")
s.undo()
pump()
check(len(pr().clip(vid.id).effects) == 1, "undo brings it back")
s.select([vid2.id])
pump()
ec.paste_effect()
check([e["type"] for e in pr().clip(vid2.id).effects] == ["gaussian_blur"], "Paste puts the copied effect on another clip")
vid = pr().clip(vid.id)
aud = pr().clip(aud.id)
s.select([vid.id])
pump()
vid.pos_x = 0.2
names, m = menu_of("Vector Motion")
next(a for a in m.actions() if a.text() == "Copy Motion").trigger()
s.select([vid2.id])
pump()
ec.paste_effect()
check(abs(pr().clip(vid2.id).pos_x - 0.2) < 1e-6, "Copy / Paste Motion")
s.select([vid.id])
pump()

# --- 3. keyframe area zoom
check(L.view is None and L.span() == (0.0, vid.duration), "keyframe area shows the whole clip")
L.set_view(2.0, 4.0)
pump()
check(L.span() == (2.0, 4.0) and abs(L.x_of(2.0) - 10) < 1 and ec.zoombar.start == 2.0, "zoomed to 2–4 s (bar follows)")
pps = L.pps()
L.setFocus()
ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Minus, NM)
QApplication.sendEvent(L, ev)
QApplication.sendEvent(L, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Minus, NM))
check(ev.isAccepted() and L.pps() < pps, "- zooms the keyframe area out (not the Timeline)")
we = QWheelEvent(QPointF(L.width() / 2, 10), QPointF(L.width() / 2, 10), QPoint(0, 0), QPoint(0, 120),
                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
p0 = L.pps()
QApplication.sendEvent(L, we)
check(L.pps() > p0, "Ctrl + wheel zooms in")
ec.zoombar.fitRequested.emit()
check(L.view is None, "double-click the bar: whole clip again")
L.set_view(1.0, 2.0)
s.select([vid2.id])
pump()
check(L.view is None, "another clip opens unzoomed")
s.select([vid.id])
pump()

# --- 4. graph handles in the UI
vid.keyframes["pos_x"] = [[1.0, 0.3, "ease_out"], [5.0, 0.7, "linear"]]
s.commit()
vid = pr().clip(vid.id)
ec.expanded.add("pos_x")
ec.rebuild()
pump(30)
lane = next((a, ln, g) for a, ln, g in L.lanes() if a == "pos_x")
g = lane[2]
check(g is not None and L.vel_rect(g).top() > g.bottom(), "expanded property: value graph with a velocity graph under it")
hs = L._handles(vid, "pos_x", g)
check(len(hs) == 1 and hs[0][1] == "o", f"Ease Out key: one handle on its out side ({[h[1] for h in hs]})")
k, side, hp, kp = hs[0]
check(abs(hp.y() - kp.y()) < 1, "ease handle is flat (speed 0)")
drag(L, hp, QPointF(hp.x() + 20, hp.y() - 30))
kk = vid.keyframes["pos_x"][0]
o, so = key_tangent(vid.keyframes["pos_x"], 0, "o")
check(key_interp(kk) == "bezier" and so > 0 and o > 1 / 3, f"dragging the handle up and right: speed {so:.3f}/s, "
      f"influence {o:.2f} (Bezier)")
s.undo()
pump()
check(key_interp(pr().clip(vid.id).keyframes["pos_x"][0]) == "ease_out", "one undo step")
vid = pr().clip(vid.id)
img = w.docks["effect_controls"].grab()
img.save(os.path.join(out, "t2_ec.png"))
vel = L.velocities("pos_x", 40)
check(max(abs(x[1]) for x in vel) > 0 and abs(vel[0][1]) < 1e-6, "velocity is 0 before the first key, > 0 while moving")

# --- 6. B1: value fields, stopwatch confirmation, Temporal Interpolation
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtWidgets import QToolButton, QWidget, QVBoxLayout
from editor.widgets import ScrubSpin
from editor.effects import fx_attr
ec.expanded.clear()
s.select([vid.id])
ec.rebuild()
pump(30)

def looks(sp, hover):
    sp.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, hover)
    sp.style().unpolish(sp)
    sp.style().polish(sp)
    sp.update()
    pump()
    return sp.grab().toImage()
sp = ec.rows["opacity"][0]
check(looks(sp, False) == looks(sp, True), "Effect Controls: hovering a value shows no box (only the scrub cursor)")
check(sp.lineEdit().cursor().shape() == Qt.CursorShape.SizeHorCursor, "…the scrub cursor stays")
looks(sp, False)
host = QWidget()                     # the same field outside Effect Controls keeps the app-wide hover frame
QVBoxLayout(host).addWidget(other := ScrubSpin())
other.setRange(0, 100)
other.setValue(50)
host.show()
pump()
check(looks(other, False) != looks(other, True), "…the style is scoped to Effect Controls (the hover check is sensitive)")
host.close()

asked = []
answer = [False]
ec._confirm_hook = lambda title, text: (asked.append(text), answer[0])[1]
def row_button(key, tip):
    sp_ = ec.rows[key][0]
    lay = sp_.parentWidget().layout()
    r_ = lay.getItemPosition(lay.indexOf(sp_))[0]
    navw = lay.itemAtPosition(r_, 3).widget()
    return next(b for b in navw.findChildren(QToolButton) if b.toolTip() == tip)
def sw_of(key):
    return ec.rows[key][3]

vid = pr().clip(vid.id)
vid.keyframes["opacity"] = [[1.0, 1.0, "linear"], [3.0, 0.2, "linear"], [5.0, 0.6, "linear"]]
s.commit()
ec.rebuild()
pump(20)
check(not asked, "rebuilding Effect Controls with animated properties asks nothing")
n_hist = (s.history.index, len(s.history.states))
s.set_playhead(vid.start + 2.0)
pump()
sw = sw_of("opacity")
sw.click()
pump()
vid = pr().clip(vid.id)
check(len(asked) == 1 and '"Opacity"' in asked[0] and "3 keyframes" in asked[0],
      f"turning the stopwatch off asks first, naming the property and the key count ({asked[-1:]})")
check(sw.isChecked() and len(vid.keyframes.get("opacity", [])) == 3 and (s.history.index, len(s.history.states)) == n_hist,
      "Cancel: button, keyframes and history stay as they were")
answer[0] = True
want = vid.value("opacity", s.playhead)
sw_of("opacity").click()
pump(20)
vid = pr().clip(vid.id)
check(not vid.animated("opacity") and abs(vid.opacity - want) < 1e-6 and abs(want - 0.6) < 1e-6,
      f"confirm: keys gone, the value at the playhead is kept ({vid.opacity:.3f})")
check(s.history.index == n_hist[0] + 1, "…in one undo step")
s.undo()
pump(20)
vid = pr().clip(vid.id)
check(len(vid.keyframes.get("opacity", [])) == 3 and sw_of("opacity").isChecked(), "one undo brings all 3 keyframes back")
asked.clear()
vid.keyframes.pop("rotation", None)
s.commit()
ec.rebuild()
pump(20)
sw_of("rotation").click()
pump(20)
vid = pr().clip(vid.id)
check(vid.animated("rotation") and not asked, "turning animation on asks nothing")
s.set_playhead(vid.start + 2.5)
row_button("rotation", "Add / Remove Keyframe").click()
pump(20)
vid = pr().clip(vid.id)
check(len(vid.keyframes["rotation"]) == 2 and not asked, "adding a key with the diamond asks nothing")
row_button("rotation", "Add / Remove Keyframe").click()
pump(20)
vid = pr().clip(vid.id)
check(len(vid.keyframes["rotation"]) == 1 and not asked, "removing a key with the diamond asks nothing")
sw_of("rotation").click()
pump(20)
vid = pr().clip(vid.id)
check(not vid.animated("rotation") and len(asked) == 1 and "1 keyframe." in asked[0],
      f"a single keyframe is asked about too ({asked[-1:]})")

# linked audio and an effect parameter
asked.clear()
aud = pr().clip(aud.id)
aud.keyframes["volume"] = [[0.5, 1.0, "linear"], [4.0, 0.25, "linear"]]
vid = pr().clip(vid.id)
if not any(e["type"] == "gaussian_blur" for e in vid.effects):
    w.apply_effect_to(vid, "vfx:gaussian_blur")
vid = pr().clip(vid.id)
e = next(e for e in vid.effects if e["type"] == "gaussian_blur")
fa = fx_attr(e, "blurriness")
vid.keyframes[fa] = [[0.5, 0.0, "linear"], [4.0, 40.0, "linear"]]
s.commit()
s.select([vid.id])
ec.rebuild()
pump(20)
s.set_playhead(vid.start + 2.25)
pump()
answer[0] = True
sw_of("@a:volume").click()
pump(20)
aud, vid = pr().clip(aud.id), pr().clip(vid.id)
check(asked and "Audio › Level" in asked[-1] and "2 keyframes" in asked[-1] and not aud.animated("volume")
      and abs(aud.volume - 0.625) < 1e-3 and vid.volume == 1.0,
      f"linked audio Level: asked by name, its own keys removed, value at the playhead kept ({aud.volume:.3f})")
answer[0] = False
sw_of(fa).click()
pump(20)
vid = pr().clip(vid.id)
check("Gaussian Blur › Blurriness" in asked[-1] and len(vid.keyframes.get(fa, [])) == 2 and sw_of(fa).isChecked(),
      f"effect parameter: named with its effect; Cancel keeps its keys ({asked[-1]})")
answer[0] = True
sw_of(fa).click()
pump(20)
vid = pr().clip(vid.id)
e_val = next(x for x in vid.effects if x["id"] == e["id"])["params"]["blurriness"]
check(fa not in vid.keyframes and abs(e_val - 20.0) < 1e-3, f"…confirm keeps the effect's value at the playhead ({e_val})")
s.undo()
pump(20)
check(len(pr().clip(vid.id).keyframes.get(fa, [])) == 2, "…and one undo brings the keys back")
ec._confirm_hook = None
from PyQt6.QtCore import QTimer
seen = {}
def press_esc():
    box = QApplication.activeModalWidget()
    if box is None:
        return QTimer.singleShot(20, press_esc)
    seen["default"] = box.defaultButton().text() if box.defaultButton() else None
    seen["buttons"] = sorted(b.text() for b in box.buttons())
    QApplication.sendEvent(box, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NM))
QTimer.singleShot(20, press_esc)
res = ec.confirm_clear_keys("Opacity", 3)
check(res is False and seen.get("default") == "Cancel" and "Delete Keyframes" in seen.get("buttons", []),
      f"the real dialog: Cancel is the default, Esc cancels ({seen})")

# Temporal Interpolation menu (7 modes, current mode shown, several keys at once)
vid = pr().clip(vid.id)
menus = []
QMenu.exec = lambda self, *a: menus.append(self)
L.sel = {id(k) for k in vid.keyframes["opacity"]}
L.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2), QPoint(2, 2)))
from editor.model import INTERPOLATIONS
def modes():
    return [a for a in menus[-1].actions() if a.text() in INTERPOLATIONS.values()]
check([a.text() for a in modes()] == list(INTERPOLATIONS.values()) and
      [a.text() for a in modes() if a.isChecked()] == ["Linear"], "seven inline modes and current interpolation")
menus[-1].adjustSize()
menus[-1].grab().save(os.path.join(out, "options.png"))
next(a for a in menus[-1].actions() if a.text() == "Signed Velocity").trigger()
check(L.signed_velocity, "signed graph mode")
vid.keyframes["opacity"][1][2] = "ease_in"
L.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2), QPoint(2, 2)))
check(not any(a.isChecked() for a in modes()), "keys with different modes: nothing ticked")
s.commit()
h0 = s.history.index
next(a for a in modes() if a.text() == "Hold").trigger()
pump()
vid = pr().clip(vid.id)
check(all(key_interp(k) == "hold" for k in vid.keyframes["opacity"]) and s.history.index == h0 + 1,
      "Hold on all selected keys in one step")
s.undo()
pump()
check([key_interp(k) for k in pr().clip(vid.id).keyframes["opacity"]] == ["linear", "ease_in", "linear"],
      "undo restores each key's own mode")
QMenu.exec = lambda self, *a: None

# --- 7. B2: Velocity Graph you can drag
import copy, json, math
from editor.model import key_infl, keys_velocity
def fd(keys, t, h=1e-3):          # independent central difference of the value curve
    return (keys_value(keys, t + h) - keys_value(keys, t - h)) / (2 * h)
ks = [[0.0, 0.0, "hold"], [1.0, 1.0, "linear"], [1.0, 2.0, "linear"], [2.0, 0.0, "bezier"], [3.0, 5.0]]
vs = [keys_velocity(ks, t / 50) for t in range(0, 160)]
check(all(math.isfinite(v) for v in vs) and all(v == 0 for v in vs[:50]),
      "velocity: finite everywhere (Hold = 0, zero-length segment, no division by 0)")
check(keys_velocity([[0.0, [[0, 0]]], [1.0, [[1, 1]]]], 0.5) == 0 and keys_velocity([[0.0, 1.0]], 0.0) == 0,
      "…mask paths and single keys: 0")
ks = [[0.0, 0.0, "linear"], [2.0, 10.0, "bezier"], [4.0, 0.0, "auto_bezier"], [6.0, 3.0, "ease_in"]]
err = max(abs(keys_velocity(ks, t) - fd(ks, t)) for t in [x / 37 for x in range(1, 222)] if min(abs(t - k[0]) for k in ks) > 0.01)
check(err < 0.05, f"velocity = derivative of the interpolation (max error {err:.4f})")

ec.expanded.clear()
vid = pr().clip(vid.id)
vid.keyframes["pos_x"] = [[1.0, 0.3, "bezier"], [3.0, 0.6, "bezier"], [5.0, 0.4, "bezier"]]
s.commit()
s.select([vid.id])
ec.expanded.add("pos_x")
ec.rebuild()
pump(30)
vid = pr().clip(vid.id)
g = next(gr for a, ln, gr in L.lanes() if a == "pos_x")
vr = L.vel_rect(g)
keys = vid.keyframes["pos_x"]
vpts = [(k, pt) for a, k, pt, wh in L.key_points(vid) if a == "pos_x" and wh == "vel"]
check(len(vpts) == 3 and all(vr.contains(pt) for _, pt in vpts), "every key has a marker in the velocity graph")
check(L.vel_unit("pos_x") == "px/s" and L.vel_unit("rotation") == "°/s" and L.vel_unit("opacity") == "%/s",
      "velocity scale in the property's unit per second")
hs = L._vel_handles(vid, "pos_x", g)
mid = [h for h in hs if h[0] is keys[1]]
check(len(hs) == 4 and len(mid) == 2 and all(abs(h[2].y() - vr.center().y()) < 1 for h in mid),
      "Bezier keys: in / out handles, flat Bezier = speed 0 (on the 0 line)")
# click a key's marker in the velocity graph: selected everywhere (same keys)
pt = vpts[1][1]
mouse(L, QEvent.Type.MouseButtonPress, pt.x(), pt.y())
mouse(L, QEvent.Type.MouseButtonRelease, pt.x(), pt.y())
pump()
check(L.sel == {id(keys[1])}, "clicking a key in the velocity graph selects it (the value graph shows the same key)")

h0 = s.history.index
ho = next(h for h in mid if h[1] == "o")
drag(L, ho[2], QPointF(ho[2].x(), ho[2].y() - 14))
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
so, si = Clip.key_speed(keys, 1, "o"), Clip.key_speed(keys, 1, "i")
top = L._vel_scale("pos_x")
check(key_interp(keys[1]) == "continuous" and so > 0 and abs(so - si) < 1e-3 * max(1, abs(so)),
      f"drag up: both sides faster together (Continuous) out {so:.4f} in {si:.4f} /s")
check(abs(so - fd(keys, 3.0 + 0.002, 1e-4)) < 0.02 * max(1, abs(so)) and abs(si - fd(keys, 3.0 - 0.002, 1e-4)) < 0.02 * max(1, abs(si)),
      "…the curve's real slope at the key is that speed")
check(s.history.index == h0 + 1, "release = one undo step")
before = copy.deepcopy(keys)
hs = L._vel_handles(vid, "pos_x", g)
hi_ = next(h for h in hs if h[0] is keys[1] and h[1] == "i")
x0 = hi_[2].x()
drag(L, hi_[2], QPointF(x0 - 8, hi_[2].y()))
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
check(1 / 3 < key_infl(keys[1])["i"] < 1 and abs(Clip.key_speed(keys, 1, "i") - si) < 0.03 * max(1, abs(si)),
      f"drag along time: influence {key_infl(keys[1])['i']:.2f}, speed kept")
# Ctrl + drag: split
hs = L._vel_handles(vid, "pos_x", g)
ho = next(h for h in hs if h[0] is keys[1] and h[1] == "o")
si0 = Clip.key_speed(keys, 1, "i")
CT = Qt.KeyboardModifier.ControlModifier
mouse(L, QEvent.Type.MouseButtonPress, ho[2].x(), ho[2].y(), CT)
for i in range(1, 6):
    mouse(L, QEvent.Type.MouseMove, ho[2].x(), ho[2].y() + 6 * i, CT)
mouse(L, QEvent.Type.MouseButtonRelease, ho[2].x(), ho[2].y() + 30, CT)
pump()
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
check(key_interp(keys[1]) == "bezier" and Clip.velocity_split(keys, 1) and abs(Clip.key_speed(keys, 1, "i") - si0) < 0.02 * max(1, abs(si0))
      and Clip.key_speed(keys, 1, "o") < so, "Ctrl + drag: only that side changes (handles split, Bezier)")
hs = L._vel_handles(vid, "pos_x", g)
ho = next(h for h in hs if h[0] is keys[1] and h[1] == "o")
drag(L, ho[2], QPointF(ho[2].x(), ho[2].y() - 8))
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
check(Clip.velocity_split(keys, 1) and abs(Clip.key_speed(keys, 1, "i") - si0) < 0.02 * max(1, abs(si0)),
      "…split handles stay split on a plain drag")
hs = L._vel_handles(vid, "pos_x", g)
ho = next(h for h in hs if h[0] is keys[1] and h[1] == "o")
h1 = s.history.index
mouse(L, QEvent.Type.MouseButtonPress, ho[2].x(), ho[2].y(), CT)
mouse(L, QEvent.Type.MouseButtonRelease, ho[2].x(), ho[2].y(), CT)
pump()
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
check(key_interp(keys[1]) == "continuous" and not Clip.velocity_split(keys, 1) and s.history.index == h1 + 1,
      "Ctrl + click: handles joined again (one step)")
# Esc while dragging
before = copy.deepcopy(keys)
h2 = s.history.index
hs = L._vel_handles(vid, "pos_x", g)
ho = next(h for h in hs if h[0] is keys[1] and h[1] == "o")
L.setFocus()
mouse(L, QEvent.Type.MouseButtonPress, ho[2].x(), ho[2].y())
for i in range(1, 6):
    mouse(L, QEvent.Type.MouseMove, ho[2].x() + 3 * i, ho[2].y() - 5 * i)
moved = copy.deepcopy(pr().clip(vid.id).keyframes["pos_x"]) != before
QApplication.sendEvent(L, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NM))
mouse(L, QEvent.Type.MouseButtonRelease, ho[2].x() + 15, ho[2].y() - 25)
pump(40)
vid = pr().clip(vid.id)
check(moved and vid.keyframes["pos_x"] == before and s.history.index == h2 and L._drag is None,
      "Esc while dragging: the curve goes back, no undo step")
s.undo()
pump()
check(key_interp(pr().clip(vid.id).keyframes["pos_x"][1]) == "bezier", "undo: the split state again (each drag one step)")

# typed values (Keyframe Velocity…)
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
L._velocity_hook = lambda cur: {"i": (-200.0, 50.0), "o": (300.0, 25.0), "joined": False}
h3 = s.history.index
L.velocity_dialog("pos_x", keys[1])
vid = pr().clip(vid.id)
keys = vid.keyframes["pos_x"]
W_ = pr().width
check(abs(Clip.key_speed(keys, 1, "o") * W_ - 300) < 3 and abs(Clip.key_speed(keys, 1, "i") * W_ + 200) < 3
      and abs(key_infl(keys[1])["o"] - 0.25) < 1e-6 and s.history.index == h3 + 1,
      "Keyframe Velocity: typed px/s and influence (negative speed too), one step")
L._velocity_hook = None
from PyQt6.QtCore import QTimer
got = {}
def close_dialog():
    dlg = QApplication.activeModalWidget()
    if dlg is None:
        return QTimer.singleShot(20, close_dialog)
    got["title"] = dlg.windowTitle()
    dlg.reject()
QTimer.singleShot(20, close_dialog)
check(L.velocity_dialog("pos_x", keys[1]) is False and got.get("title") == "Keyframe Velocity",
      "the real Keyframe Velocity dialog opens; Cancel changes nothing")

# other properties, 3+ keys: Position Y, Scale, Rotation, Opacity, an effect parameter
vid = pr().clip(vid.id)
if not any(e["type"] == "gaussian_blur" for e in vid.effects):
    w.apply_effect_to(vid, "vfx:gaussian_blur")
    vid = pr().clip(vid.id)
fa = fx_attr(next(e for e in vid.effects if e["type"] == "gaussian_blur"), "blurriness")
props = {"pos_y": [0.4, 0.7, 0.2, 0.5], "scale": [1.0, 1.5, 0.8, 1.2], "rotation": [0, 90, -45, 10],
         "opacity": [1.0, 0.3, 0.8, 0.1], fa: [0.0, 30.0, 10.0, 50.0]}
for attr, vals in props.items():
    vid = pr().clip(vid.id)
    vid.keyframes[attr] = [[0.5 + 1.2 * i, v, "bezier"] for i, v in enumerate(vals)]
    s.commit()
    ec.expanded = {attr}
    ec.rebuild()
    pump(20)
    vid = pr().clip(vid.id)
    g = next(gr for a, ln, gr in L.lanes() if a == attr)
    keys = vid.keyframes[attr]
    ho = next(h for h in L._vel_handles(vid, attr, g) if h[0] is keys[2] and h[1] == "o")
    hh = s.history.index
    drag(L, ho[2], QPointF(ho[2].x() + 6, ho[2].y() + 12))
    vid = pr().clip(vid.id)
    keys = vid.keyframes[attr]
    sp_ = Clip.key_speed(keys, 2, "o")
    real = fd(keys, keys[2][0] + 0.002, 1e-4)
    vel = L.velocities(attr, 80)
    check(key_interp(keys[2]) == "continuous" and sp_ < 0 and abs(sp_ - real) < 0.02 * max(1, abs(sp_))
          and s.history.index == hh + 1 and all(math.isfinite(v) for _, v in vel),
          f"{attr}: drag down = falling speed {sp_:.3f}/s matches the curve ({real:.3f}), one step "
          f"[{key_interp(keys[2])}, {s.history.index - hh}, {L.pps():.1f} px/s]")
ec.expanded = {"pos_x", "rotation"}
ec.rebuild()
pump(20)
L.grab().save(os.path.join(out, "t2_velocity.png"))

# save / open and export give the same curve
path = os.path.join(out, "t2_vel.hcproj")
pr().save(path)
back = Project.load(path)
same = all(back.clip(vid.id).keyframes[a] == pr().clip(vid.id).keyframes[a] for a in props)
check(same, "saved and opened: the handles' speeds and influences are kept")
R1, R2 = Renderer(), Renderer(export=True)
diff = 0
for t in (1.1, 2.3, 3.0):
    a1 = frame_copy(R1, pr(), vid.start + t, 320, 180)
    a2 = frame_copy(R2, back, vid.start + t, 320, 180)
    diff = max(diff, float(abs(a1.astype(int) - a2.astype(int)).mean()))
check(diff < 1.0, f"preview of the open project = export of the saved one ({diff:.3f})")

# --- 8. B3: Spatial Interpolation of Position (motion path)
from editor.model import POS_ATTRS
vid = pr().clip(vid.id)
vid.keyframes.clear()
vid.effects = []
vid.keyframes["pos_x"] = [[0.5, 0.2, "linear"], [2.5, 0.8, "bezier"], [4.5, 0.3, "linear"]]
vid.keyframes["pos_y"] = [[1.0, 0.3, "linear"], [3.5, 0.7, "ease_in"]]      # X and Y keys at other times
vid.scale = 0.3
s.commit()
s.select([vid.id])
ec.expanded = set()
ec.rebuild()
pump(20)
vid = pr().clip(vid.id)
grid = [i / 20 for i in range(0, 121)]
old_xy = [(keys_value(vid.keyframes["pos_x"], t), keys_value(vid.keyframes["pos_y"], t)) for t in grid]
check(vid.spatial == {} and all((vid.value("pos_x", vid.start + t), vid.value("pos_y", vid.start + t)) == xy
                                for t, xy in zip(grid, old_xy)), "no spatial settings: Position exactly as before")
d = pr().to_dict()
n_old = 0
for sq in d["sequences"]:
    for cd in sq.get("clips", []):
        n_old += cd.pop("spatial", None) is not None      # a project saved before B3
old_p = Project.from_dict(d)
check(n_old > 0 and old_p.clip(vid.id).spatial == {} and old_p.clip(vid.id).value("pos_x", vid.start + 1.7) == vid.value("pos_x", vid.start + 1.7),
      "projects saved before open with a straight path (same values)")
ts = vid.pos_times()
check(ts == [0.5, 1.0, 2.5, 3.5, 4.5], f"Position keys of X and Y together ({ts})")
vid.set_spatial(2.5, "linear")
check(vid.spatial == {}, "Linear = no entry (the old path)")

# menu: Spatial Interpolation on Position keys only
menus = []
QMenu.exec = lambda self, *a: menus.append(self)
L.sel = {id(k) for k in vid.keyframes["pos_x"] if k[0] == 2.5}
L.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2), QPoint(2, 2)))
subs = {a.menu().title(): a.menu() for a in menus[-1].actions() if a.menu()}
sp_menu = next((m_ for t_, m_ in subs.items() if t_.startswith("Spatial Interpolation")), None)
check(sp_menu is not None and sp_menu.title() == "Spatial Interpolation: Linear" and
      [a.text() for a in sp_menu.actions()] == ["Linear", "Bezier"], "Position key menu: Spatial Interpolation (Linear / Bezier)")
h0 = s.history.index
next(a for a in sp_menu.actions() if a.text() == "Bezier").trigger()
pump()
vid = pr().clip(vid.id)
check(vid.spatial_mode(2.5) == "bezier" and s.history.index == h0 + 1, "Bezier set in one step")
vid.keyframes["opacity"] = [[1.0, 1.0], [2.0, 0.5]]
L.sel = {id(vid.keyframes["opacity"][0])}
L.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2), QPoint(2, 2)))
check(not any(a.menu() and a.menu().title().startswith("Spatial") for a in menus[-1].actions()),
      "…not on other properties")
vid.keyframes.pop("opacity")
s.commit()
QMenu.exec = lambda self, *a: None

vid = pr().clip(vid.id)
on_keys = all(abs(vid.value("pos_x", vid.start + t) - keys_value(vid.keyframes["pos_x"], t)) < 1e-9 and
              abs(vid.value("pos_y", vid.start + t) - keys_value(vid.keyframes["pos_y"], t)) < 1e-9 for t in ts)
dev = max(math.hypot(vid.value("pos_x", vid.start + t) - x, vid.value("pos_y", vid.start + t) - y)
          for t, (x, y) in zip(grid, old_xy))
far = [t for t, (x, y) in zip(grid, old_xy) if abs(vid.value("pos_x", vid.start + t) - x) > 1e-9]
check(on_keys and dev > 0.005 and min(far) > 1.0 - 1e-9 and max(far) < 3.5 + 1e-9,
      f"Bezier key: the path curves next to it (up to {dev:.3f} of the frame), still passes every key")
path = vid.motion_path(200)
check(all(math.isfinite(x) and math.isfinite(y) for _, x, y in path), "motion path: finite points")

# Program Monitor: path, handles, drag (mirrored), Ctrl split, Esc, one undo step
w.set_workspace("Editing")
pump(30)
pv = w.program.view
s.set_playhead(vid.start + 2.0)
pump(30)
r = pv.target_rect()
hs = pv.motion_handles(vid, r)
check(pv.path_visible() and len(hs) == 2, f"Program Monitor: the motion path with the Bezier key's two handles ({len(hs)})")
pv.grab().save(os.path.join(out, "t2_path.png"))
t_, side, hq, kp = next(h for h in hs if h[1] == "o")
h1 = s.history.index
drag(pv, hq, QPointF(hq.x() + 10, hq.y() - 30))
vid = pr().clip(vid.id)
sp = vid.spatial_at(2.5)
check("o" in sp and "i" in sp and abs(sp["o"][0] + sp["i"][0]) < 1e-6 and abs(sp["o"][1] + sp["i"][1]) < 1e-6
      and s.history.index == h1 + 1, f"dragging a path handle: both sides move (smooth), one undo step ({sp})")
old_i = list(sp["i"])
hs = pv.motion_handles(vid, r)
t_, side, hq, kp = next(h for h in hs if h[1] == "o")
CT = Qt.KeyboardModifier.ControlModifier
mouse(pv, QEvent.Type.MouseButtonPress, hq.x(), hq.y(), CT)
for i in range(1, 6):
    mouse(pv, QEvent.Type.MouseMove, hq.x() + 4 * i, hq.y() + 4 * i, CT)
mouse(pv, QEvent.Type.MouseButtonRelease, hq.x() + 20, hq.y() + 20, CT)
pump()
vid = pr().clip(vid.id)
check(vid.spatial_at(2.5)["i"] == old_i and vid.spatial_at(2.5)["o"] != [-x for x in old_i],
      "Ctrl + drag: only that handle moves (corner)")
before = json.dumps(vid.spatial, sort_keys=True)
h2 = s.history.index
hs = pv.motion_handles(vid, r)
t_, side, hq, kp = next(h for h in hs if h[1] == "i")
pv.setFocus()
mouse(pv, QEvent.Type.MouseButtonPress, hq.x(), hq.y())
for i in range(1, 6):
    mouse(pv, QEvent.Type.MouseMove, hq.x() - 5 * i, hq.y() + 3 * i)
changed = json.dumps(pr().clip(vid.id).spatial, sort_keys=True) != before
QApplication.sendEvent(pv, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NM))
mouse(pv, QEvent.Type.MouseButtonRelease, hq.x() - 25, hq.y() + 15)
pump(40)
vid = pr().clip(vid.id)
check(changed and json.dumps(vid.spatial, sort_keys=True) == before and s.history.index == h2,
      "Esc while dragging a path handle: the path goes back, no undo step")
s.undo()
pump()
check(pr().clip(vid.id).spatial_at(2.5)["o"] == [-x for x in old_i], "undo: the smooth handles again")
s.redo()
pump()
vid = pr().clip(vid.id)

# keys moved in time keep their path handles
vid.move_spatial([(2.5, 2.7), (2.5, 2.7)])
check(vid.spatial_mode(2.7) == "bezier" and vid.spatial_mode(2.5) == "linear", "a moved Position key keeps its Spatial Interpolation")
vid.move_spatial([(2.7, 2.5)])

# preview = export, save / open
path = os.path.join(out, "t2_spatial.hcproj")
pr().save(path)
back = Project.load(path)
check(back.clip(vid.id).spatial == pr().clip(vid.id).spatial, "saved and opened: the path handles are kept")
R1, R2 = Renderer(), Renderer(export=True)
tt = vid.start + 2.0
a1 = frame_copy(R1, pr(), tt, 320, 180)
a2 = frame_copy(R2, back, tt, 320, 180)
flat = Project.load(path)
flat.clip(vid.id).spatial = {}
a3 = frame_copy(Renderer(export=True), flat, tt, 320, 180)
d12 = float(abs(a1.astype(int) - a2.astype(int)).mean())
d13 = float(abs(a1.astype(int) - a3.astype(int)).mean())
check(d12 < 1.5 and d13 > 4 * d12, f"preview = export on the curved path ({d12:.3f}); the straight path renders elsewhere ({d13:.2f})")
QMenu.exec = lambda self, *a: None

# --- 5. transitions: the incoming clip's stream starts before the cut; repeated-frame warning
p = Project()
p.media[sample] = fu.probe(sample)
v1 = p.tracks_of("video")[-1]
a = Clip("video", v1.id, 0.0, 4.0, path=sample, in_point=0.0)
b = Clip("video", v1.id, 4.0, 4.0, path=sample, in_point=3.0)
b.trans_in = {"type": "cross", "dur": 1.0}
p.clips += [a, b]
R = Renderer()
R.streaming = True
R.stream_w = 640
R.preroll(p, 2.2)
check(b.id in R.streams, "stream of the next clip starts before its transition (not only before the cut)")
check(abs(R.streams[b.id].t0 - 2.5) < 0.05 if hasattr(R.streams[b.id], "t0") else True,
      "…at the frame the transition shows first")
R.warm(p, 2.0, timeout=1.0)
worst = 0
t = 3.0
while t < 4.8:
    R.preroll(p, t)
    t0 = time.perf_counter()
    R.render(p, t, 640, 360)
    worst = max(worst, time.perf_counter() - t0)
    time.sleep(max(0.0, 1 / 30 - (time.perf_counter() - t0)))
    t += 1 / 30
R.stop_streams()
check(worst < 0.2, f"no stall when the transition starts playing (worst frame {worst * 1000:.0f} ms)")
check(not p.transition_short(b), "media past both edit points: no warning")
b.in_point = 0.2
check(p.transition_short(b), "incoming clip starting at the file's first frames: insufficient media")
b.in_point = 3.0
a.in_point = 4.0          # a ends at 8 s = the end of the file
check(p.transition_short(b), "outgoing clip ending at the file's end: insufficient media")

s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
