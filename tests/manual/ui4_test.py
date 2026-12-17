"""UI round 4: bold timecodes, sticky ruler, click pauses playback, transition placement,
Effect Controls redesign (shared keyframe area, selection, marquee, drag, graph curves). argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "ui4_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QDragMoveEvent, QDropEvent, QFont, QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, key_interp, key_infl, seg_ease
from editor import timeline as tl
from editor import ffmpeg_utils as fu

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def mouse(widget, typ, x, y, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    held = btn if typ != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    ev = QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held if typ != QEvent.Type.MouseMove else btn, mods)
    QApplication.sendEvent(widget, ev)
def click(widget, x, y, mods=Qt.KeyboardModifier.NoModifier):
    mouse(widget, QEvent.Type.MouseButtonPress, x, y, mods=mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x, y, mods=mods)
def drag(widget, x0, y0, x1, y1, steps=6):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0)
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y1)

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s, pr = w.s, w.s.project
V = {t.name: t for t in pr.tracks}
cv = w.timeline

# --- 1. bold timecodes
tc = w.program.tc
check(tc.font().weight() >= QFont.Weight.Bold or tc.fontInfo().bold(), "program timecode is bold")

# --- layout: A 0-4, B 4-8 touching on V1; C 10-14 alone on V1
A = s.place_media(src, 0.0, None, 0.0, 4.0)
B = s.place_media(src, 4.0, None, 4.0, 8.0)
C = s.place_media(src, 10.0, None, 0.0, 4.0)
s.structure()
cv.set_zoom(80)
pump()
vA, vB, vC = (next(c for c in g if c.kind == "video") for g in (A, B, C))

# --- 2. sticky ruler: make tracks tall so the timeline scrolls, scroll down, click the ruler
for t in pr.tracks:
    t.height = 140
cv.update_height()
pump()
sa = w.timeline_panel.findChild(type(w.timeline_panel.findChildren(type(cv.parentWidget().parentWidget()))[0])) \
    if False else cv.parentWidget().parentWidget()
bar = sa.verticalScrollBar()
bar.setValue(bar.maximum())
pump()
ry = cv.ruler_y()
check(ry > 100, f"timeline scrolled ({ry:.0f}px), ruler drawn at the top of the view")
click(cv, cv.x_of(3.0), ry + 10)
pump()
check(abs(s.playhead - 3.0) < 0.05, f"clicking the sticky ruler seeks ({s.playhead:.2f})")
cv.grab().save(os.path.join(out, "ui4_sticky_ruler.png"))
for t in pr.tracks:
    t.height = 0
cv.update_height()
bar.setValue(0)
pump()

# --- 3. click while playing pauses and jumps there
y_v1 = cv.ruler_y() + 10                  # on the time ruler (a click on a track only pauses)
w.playing = True
click(cv, cv.x_of(6.0), y_v1)
pump()
check(not w.playing, "click in the timeline while playing pauses")
check(abs(s.playhead - 6.0) < 0.05, f"...and moves the playhead to the click ({s.playhead:.2f})")
w.playing = True
click(cv, cv.x_of(6.0), next(ty + h / 2 for t, ty, h in cv.rows() if t.name == "V1"))
pump()
check(not w.playing and vB.id in s.selected, "click on a clip while playing pauses and selects it")

# --- 4. Effect Controls comes to the front when working in the timeline
w.open_in_source(src)
pump()
s.select([])
s.select([vB.id])
pump()
check(w.docks["effect_controls"].isVisible(), "selecting a clip shows Effect Controls (not Source)")
w.open_in_source(src)
pump()
click(cv, cv.x_of(2.0), y_v1)
pump()
check(w.docks["effect_controls"].isVisible(), "clicking in the timeline shows Effect Controls")

# --- 5. transition placement
def spot(c, frac):
    for t, ty, h in cv.rows():
        if t.id == c.track_id:
            r = cv.clip_rect(c, ty, h)
            return cv.transition_spot(c, r, r.left() + r.width() * frac, "trans:cross")
tgt, at_start, label, t0, dur = spot(vB, 0.2)
check(tgt is vB and at_start and label == "Between clips" and abs(t0 - 3.5) < 1e-6, f"left of B: {label} at {t0}")
tgt, at_start, label, t0, dur = spot(vA, 0.8)
check(tgt is vB and label == "Between clips", f"right of A -> the cut A|B: {label}")
tgt, at_start, label, t0, _ = spot(vA, 0.2)
check(tgt is vA and at_start and label == "Clip start" and t0 == 0.0, f"left of A: {label}")
tgt, at_start, label, t0, _ = spot(vC, 0.9)
check(tgt is vC and not at_start and label == "Clip end" and abs(t0 - 13.0) < 1e-6, f"right of C: {label}")
md = QMimeData()
md.setData(tl.EFFECT_MIME, b"trans:cross")
for t, ty, h in cv.rows():
    if t.id == vA.track_id:
        r = cv.clip_rect(vA, ty, h)
        pos = QPointF(r.left() + r.width() * 0.85, r.center().y())
mv = QDragMoveEvent(pos.toPoint(), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
cv.dragMoveEvent(mv)
check(cv._drop_hint is not None and cv._drop_hint[3] == "Between clips", "drag hint says Between clips")
cv.grab().save(os.path.join(out, "ui4_transition_hint.png"))
cv.dropEvent(QDropEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
pump()
vB = s.project.clip(vB.id)
check(vB.trans_in and vB.trans_in["type"] == "cross" and not s.project.clip(vA.id).trans_out,
      "dropping near the cut puts a centred dissolve on B")

# --- 6. Effect Controls: shared keyframe area
ec = w.effect_controls
s.select([vC.id])
pump(20)
c = s.primary()
c.keyframes["pos_x"] = [[0.5, 0.3], [2.5, 0.7]]
c.keyframes["scale"] = [[1.0, 1.0], [3.0, 1.5]]
s.commit()
ec.rebuild()
w.docks["effect_controls"].show()
w.docks["effect_controls"].raise_()
w.resizeDocks([w.docks["effect_controls"]], [1100], Qt.Orientation.Horizontal)
pump(30)
L = ec.lanes
lanes = {a: (lane, g) for a, lane, g in L.lanes()}
check("pos_x" in lanes and "scale" in lanes and "opacity" in lanes, f"one lane per property: {sorted(lanes)}")
yx = lanes["pos_x"][0].center().y()
ys = lanes["scale"][0].center().y()
click(L, L.x_of(0.5), yx)
pump()
kx0 = c.keyframes["pos_x"][0]
check(L.sel == {id(kx0)}, "clicking a keyframe selects it")
click(L, L.x_of(2.5), yx, Qt.KeyboardModifier.ShiftModifier)
check(len(L.sel) == 2, "Shift-click adds to the selection")
click(L, L.x_of(1.7), (yx + ys) / 2)
check(not L.sel, "click on empty space clears the selection")
check(abs(s.playhead - (c.start + 1.7)) < 0.05, "...and moves the playhead")
drag(L, L.x_of(0.2), yx - 12, L.x_of(3.6), ys + 12)
check(len(L.sel) == 4, f"drag a box to select several keyframes ({len(L.sel)})")
# move all selected keys by +0.5 s
drag(L, L.x_of(1.0), ys, L.x_of(1.5), ys)
check([k[0] for k in c.keyframes["pos_x"]] == [1.0, 3.0] and [k[0] for k in c.keyframes["scale"]] == [1.5, 3.5],
      f"dragging moves every selected key: {c.keyframes['pos_x']} {c.keyframes['scale']}")
s.undo()
pump()
c = s.primary()
check([k[0] for k in c.keyframes["pos_x"]] == [0.5, 2.5], "undo restores key times")
# interpolation for the selection
L.select_all()
L.set_interp_selected("linear")
check(all(key_interp(k) == "linear" for a in ("pos_x", "scale") for k in s.primary().keyframes[a]),
      "interpolation applied to all selected keys")
L.sel = set()
L.delete_selected()
# keyboard delete
c = s.primary()
L.sel = {id(c.keyframes["scale"][0])}
L.setFocus()
from PyQt6.QtGui import QKeyEvent
QApplication.sendEvent(L, QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
QApplication.sendEvent(L, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
check(s.primary() is not None and len(s.primary().keyframes["scale"]) == 1,
      "Delete removes the selected keyframe (not the clip)")

# --- 7. value graph with custom curve handles
c = s.primary()
c.keyframes["pos_x"] = [[0.5, 0.3], [2.5, 0.7]]
s.commit()
ec.toggle_graph("pos_x")
pump(20)
c = s.primary()
lanes = {a: (lane, g) for a, lane, g in L.lanes()}
g = lanes["pos_x"][1]
check(g is not None and g.height() > 80, "▸ opens a value graph under Position X")
mid_before = c.value("pos_x", c.start + 1.5)
hs = L._handles(c, "pos_x", g)
check(len(hs) == 2, f"bezier keys show curve handles ({len(hs)})")
k0, side, hp, kp = next(h for h in hs if h[1] == "o")
drag(L, hp.x(), hp.y(), L.x_of(2.3), hp.y())
c = s.primary()
o = key_infl(c.keyframes["pos_x"][0]).get("o")
check(o is not None and o > 0.8, f"dragging the handle sets the curve influence ({o})")
mid_after = c.value("pos_x", c.start + 1.5)
check(abs(mid_after - mid_before) > 0.02, f"custom curve changes the motion ({mid_before:.3f} -> {mid_after:.3f})")
check(abs(c.value("pos_x", c.start + 0.5) - 0.3) < 1e-6 and abs(c.value("pos_x", c.start + 2.5) - 0.7) < 1e-6,
      "keys keep their values")
# drag a key point up in the graph: value increases
lo, hi = L._range(c, "pos_x")
kpt = QPointF(L.x_of(2.5), L._gy(g, 0.7, lo, hi))
drag(L, kpt.x(), kpt.y(), kpt.x(), kpt.y() - 30)
c = s.primary()
check(c.keyframes["pos_x"][1][1] > 0.72, f"dragging a graph point up raises the value ({c.keyframes['pos_x'][1][1]:.3f})")
check(abs(seg_ease(0.5, [0, 0], [1, 1])) - 0.5 < 1e-6, "seg_ease default unchanged")
check(abs(seg_ease(0.25, [0, 0, "bezier", {"o": 0.9}], [1, 1, "bezier", {"i": 0.1}])) < 0.1, "strong ease-out curve")

# --- 8. ruler scrubbing is continuous
R = ec.ruler
dx = L.mapToGlobal(QPointF(0, 0).toPoint()).x() - R.mapToGlobal(QPointF(0, 0).toPoint()).x()
seen = []
s.playheadChanged.connect(lambda t: seen.append(t))
drag(R, L.x_of(0.2) + dx, 12, L.x_of(3.8) + dx, 12, steps=10)
check(len(seen) >= 10 and abs(seen[-1] - (c.start + 3.8)) < 0.05, f"ruler drag scrubs smoothly ({len(seen)} updates)")
pump(30)
w.docks["effect_controls"].grab().save(os.path.join(out, "ui4_effect_controls.png"))

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
