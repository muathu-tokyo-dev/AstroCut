"""Medium #3: new tools — Track Select Forward (A), Zoom (Z), Rectangle / Ellipse, Pen (P) masks.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QKeySequence, QMouseEvent
from PyQt6.QtWidgets import QApplication, QComboBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import timeline as tl
from editor.render import mask_alpha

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
def click(widget, x, y, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x, y, mods=mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x, y, mods=mods)
def drag(widget, x0, y0, x1, y1, steps=8, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0, mods=mods)
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, mods=mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y1, mods=mods)
def key(widget, k):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, NM))

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s, pr = w.s, w.s.project
cv = w.timeline
panel = w.timeline_panel

# --- tool column + shortcuts
for k in ("track_fwd", "pen", "rect", "ellipse", "zoom"):
    check(k in panel.tool_buttons, f"tool button '{k}' in the Tools column")
acts = {a.shortcut().toString(): a for a in w.actions() if not a.shortcut().isEmpty()}
for sc, k in (("A", "track_fwd"), ("P", "pen"), ("Z", "zoom"), ("V", "select")):
    a = acts.get(sc)
    if a is not None:
        a.trigger()
    check(a is not None and s.tool == k and panel.tool_buttons[k].isChecked(), f"shortcut {sc} picks {k}")

# --- layout: A 0-4, B 4-8, C 10-14 (video + linked audio)
A = s.place_media(src, 0.0, None, 0.0, 4.0)
B = s.place_media(src, 4.0, None, 4.0, 8.0)
C = s.place_media(src, 10.0, None, 0.0, 4.0)
s.structure()
cv.set_zoom(80, anchor_x=tl.HEADER_W)
pump()
vA, vB, vC = (next(c for c in g if c.kind == "video") for g in (A, B, C))
def row_y(track_id):
    for tr, ty, h in cv.rows():
        if tr.id == track_id:
            return ty + h / 2

# --- Track Select Forward
s.set_tool("track_fwd")
yv = row_y(vB.track_id)
click(cv, cv.x_of(5.0), yv)
pump()
want = {c.id for c in B + C}
check(set(s.selected) == want, f"A-click on B selects B, C on every track ({len(s.selected)} clips)")
click(cv, cv.x_of(5.0), yv, mods=Qt.KeyboardModifier.ShiftModifier)
check(set(s.selected) == {vB.id, vC.id}, "Shift+click selects only that track")
click(cv, cv.x_of(9.0), row_y(next(c for c in A if c.kind == "audio").track_id))
check(set(s.selected) == {c.id for c in C}, "click on empty space at 9 s selects only what follows")
# drag the whole selection right by 2 s, wiggling vertically — tracks must stay put
tracks0 = {c.id: c.track_id for c in pr.clips}
x0 = cv.x_of(5.0)
drag(cv, x0, yv, x0 + 2.0 * cv.pps, yv - 60)
pump()
vB2, vC2 = pr.clip(vB.id), pr.clip(vC.id)
check(abs(vB2.start - 6.0) < 0.05 and abs(vC2.start - 12.0) < 0.05,
      f"dragging moves everything forward ({vB2.start:.2f}, {vC2.start:.2f})")
check(all(c.track_id == tracks0[c.id] for c in pr.clips), "track select forward drag keeps clips on their tracks")
check(abs(pr.clip(vA.id).start) < 1e-6, "clip before the click point stays")
s.undo()
pump()
pr = s.project
check(abs(pr.clip(vB.id).start - 4.0) < 1e-6, "undo restores")

# --- Zoom tool
s.set_tool("zoom")
s.set_playhead(4.)
cv.set_zoom(40, anchor_x=tl.HEADER_W)
pump()
x = cv.x_of(6.0)
click(cv, x, row_y(vB.track_id))
pump()
check(abs(cv.pps - 80) < 1e-6 and abs(cv.offset-max(0.,4.-cv.visible_seconds()/3))<.01,
      f"zoom click doubles pps and follows playhead ({cv.pps:.0f})")
click(cv, x, row_y(vB.track_id), mods=Qt.KeyboardModifier.AltModifier)
pump()
check(abs(cv.pps - 40) < 1e-6 and abs(cv.offset-max(0.,4.-cv.visible_seconds()/3))<.01, f"Alt+click zooms out ({cv.pps:.0f})")
drag(cv, cv.x_of(2.0), row_y(vB.track_id), cv.x_of(6.0), row_y(vB.track_id))
pump()
check(abs(cv.offset - 2.0) < 0.05 and abs(cv.offset + cv.visible_seconds() - 6.0) < 0.05,
      f"zoom drag shows 2–6 s ({cv.offset:.2f}–{cv.offset + cv.visible_seconds():.2f})")
mouse(cv, QEvent.Type.MouseMove, cv.x_of(3.0), row_y(vB.track_id), btn=Qt.MouseButton.NoButton)
check(cv.cursor().shape() == Qt.CursorShape.BitmapCursor, "zoom tool shows its own cursor")
cv.zoom_fit()

# --- Rectangle / Ellipse tools in the Program Monitor
pv = w.program.view
s.set_playhead(1.0)
s.select([])
pump()
r = pv.target_rect()
n0 = len(pr.clips)
s.set_tool("rect")
drag(pv, r.x() + r.width() * 0.2, r.y() + r.height() * 0.3, r.x() + r.width() * 0.6, r.y() + r.height() * 0.5)
pump()
pr = s.project
new = [c for c in pr.clips if c.kind == "shape"]
check(len(pr.clips) == n0 + 1 and len(new) == 1, "dragging with the Rectangle tool adds a shape layer")
if new:
    sh = new[0]
    check(sh.shape == "rect" and abs(sh.shape_w - 0.4) < 0.01 and abs(sh.shape_h - 0.2) < 0.01
          and abs(sh.pos_x - 0.4) < 0.01 and abs(sh.pos_y - 0.4) < 0.01,
          f"rectangle matches the drag (w {sh.shape_w:.3f} h {sh.shape_h:.3f} at {sh.pos_x:.3f},{sh.pos_y:.3f})")
    check(abs(sh.start - 1.0) < 1e-6 and s.tool == "rect", "starts at the playhead, tool stays active")
s.set_tool("ellipse")
click(pv, r.center().x(), r.center().y())
pump()
pr = s.project
ell = [c for c in pr.clips if c.kind == "shape" and c.shape == "ellipse"]
check(len(ell) == 1, "clicking with the Ellipse tool adds a default ellipse")
s.set_tool("ellipse")
drag(pv, r.x() + 100, r.y() + 100, r.x() + 200, r.y() + 140, mods=Qt.KeyboardModifier.ShiftModifier)
pump()
pr = s.project
ell = [c for c in pr.clips if c.kind == "shape" and c.shape == "ellipse"]
if len(ell) == 2:
    e2 = ell[-1]
    check(abs(e2.shape_w * r.width() - e2.shape_h * r.height()) < 2, "Shift+drag draws a circle")
else:
    check(False, "Shift+drag draws a circle")
pv.grab().save(os.path.join(out, "m3_shapes.png"))

# --- Pen tool: mask on clip A
for c in list(pr.clips):
    if c.kind == "shape":
        pr.clips.remove(c)
s.structure()
s.set_playhead(1.0)
s.select([vA.id])
w.render_program()
pump(30)
s.set_tool("pen")
pump()
pts = pv.layer_pts()
check(pts is not None, "selected clip has a box in the Program Monitor")
corners = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)]
for u, v in corners:
    q = pv.from_layer(u, v, pts)
    click(pv, q.x(), q.y())
pump()
check(len(pv._pen) == 4 and not pr.clip(vA.id).mask, "pen points are placed, mask not set until closed")
pv.grab().save(os.path.join(out, "m3_pen_open.png"))
q = pv.from_layer(0.2, 0.2, pts)
click(pv, q.x() + 2, q.y() + 1)
pump()
pr = s.project
m = pr.clip(vA.id).mask
check(m is not None and m["shape"] == "path" and len(m["pts"]) == 4, "clicking the first point closes the path → mask")
if m:
    check(all(abs(a - b) < 0.01 for p_, c_ in zip(m["pts"], corners) for a, b in zip(p_, c_)),
          f"mask points match the clicks ({m['pts']})")
    a = mask_alpha(200, 100, {**m, "feather": 0.0})
    check(a[50, 100] == 255 and a[5, 5] == 0 and a[95, 195] == 0, "path mask alpha: inside opaque, outside clear")
    ai = mask_alpha(200, 100, {**m, "feather": 0.0, "invert": True})
    check(ai[50, 100] == 0 and ai[5, 5] == 255, "inverted path mask")
    ae = mask_alpha(200, 100, {**m, "feather": 0.0, "expansion": 0.05})
    check(ae[50, 32] == 255 and a[50, 32] == 0, "expansion grows the path mask")
    af = mask_alpha(200, 100, {**m, "feather": 0.2})
    check(0 < af[50, 40] < 255, "feather softens the edge")
w.render_program()
pump(30)
pv.grab().save(os.path.join(out, "m3_pen_mask.png"))
img = pv.image
if img is not None:
    import numpy as np
    W, H = img.width(), img.height()
    corner = img.pixelColor(int(W * 0.05), int(H * 0.05))
    centre = img.pixelColor(W // 2, H // 2)
    check(corner.lightness() < 10 and centre.lightness() > 20, "Program render hides the clip outside the mask")

# drag a vertex with the pen
pts = pv.layer_pts()
q = pv.from_layer(0.8, 0.8, pts)
q2 = pv.from_layer(0.9, 0.95, pts)
drag(pv, q.x(), q.y(), q2.x(), q2.y())
pump()
pr = s.project
mp = pr.clip(vA.id).mask["pts"]
check(abs(mp[2][0] - 0.9) < 0.01 and abs(mp[2][1] - 0.95) < 0.01 and len(mp) == 4, f"dragging a point moves it ({mp[2]})")
s.undo()
pump()
check(abs(s.project.clip(vA.id).mask["pts"][2][0] - 0.8) < 1e-6, "vertex drag is undoable")

# Enter closes, Esc cancels, Backspace removes the last point
s.project.clip(vA.id).mask = None
s.commit()
w.render_program()
pump(30)
pts = pv.layer_pts()
for u, v in ((0.1, 0.1), (0.5, 0.9), (0.9, 0.1), (0.95, 0.95)):
    q = pv.from_layer(u, v, pts)
    click(pv, q.x(), q.y())
key(pv, Qt.Key.Key_Backspace)
check(len(pv._pen) == 3, "Backspace removes the last pen point")
key(pv, Qt.Key.Key_Return)
pump()
m = s.project.clip(vA.id).mask
check(m is not None and len(m["pts"]) == 3, "Enter closes a 3-point path")
for u, v in ((0.1, 0.1), (0.5, 0.9)):
    q = pv.from_layer(u, v, pts)
    click(pv, q.x(), q.y())
key(pv, Qt.Key.Key_Escape)
check(pv._pen == [] and len(s.project.clip(vA.id).mask["pts"]) == 3, "Esc cancels the path being drawn")
q = pv.from_layer(0.3, 0.3, pts)
click(pv, q.x(), q.y())
s.set_tool("select")
check(pv._pen == [], "switching tools drops an unfinished path")

# pen with nothing selected: message, no crash
msgs = []
s.message.connect(lambda t, ms=0: msgs.append(t))
s.select([])
s.set_tool("pen")
w.render_program()
pump(20)
click(pv, r.center().x(), r.center().y())
check(pv._pen == [] and msgs and "Pen" in msgs[-1], "pen with no clip selected explains what to do")

# --- Effect Controls: Free Draw entry, hides position fields
s.set_tool("select")
s.select([vA.id])
w.docks["effect_controls"].show()
ec = w.effect_controls
ec.rebuild()
pump()
combos = [cb for cb in ec.widget().findChildren(QComboBox) if cb.findData("path") >= 0]
check(len(combos) == 1 and combos[0].currentData() == "path", "Effect Controls mask list shows Free Draw (Pen)")
labels = [l.text() for l in ec.widget().findChildren(type(ec.head)) if l.isVisibleTo(ec.widget())]
check("Mask Feather" in labels and "Mask Center X" not in labels, "path mask hides center/size fields")
s.project.clip(vA.id).mask = None
s.commit()
ec.rebuild()
pump()
cb = [cb for cb in ec.widget().findChildren(QComboBox) if cb.findData("path") >= 0][0]
cb.setCurrentIndex(cb.findData("path"))
pump()
m = s.project.clip(vA.id).mask
check(m is not None and m["shape"] == "path" and len(m["pts"]) == 4 and s.tool == "pen",
      "choosing Free Draw makes a starter path and picks the Pen")

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
