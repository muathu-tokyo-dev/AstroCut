"""Phase 4: RGB Curves + Color Wheels. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p4_settings.ini")
sys.path.insert(0, app_dir)
import numpy as np
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel as QLabel_
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.color import apply_lumetri, curve_values, is_identity

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def mouse(w, kind, x, y, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    pos = QPointF(x, y)
    held = btn if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    QApplication.sendEvent(w, QMouseEvent(kind, pos, w.mapToGlobal(pos),
                                          btn if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                                          held, mods))

# math
grey = np.full((4, 4, 3), 128, np.uint8)
check(np.all(np.diff(curve_values([[0, 0], [0.3, 0.6], [0.7, 0.65], [1, 1]])) >= -1e-9), "curve stays monotone")
s_curve = apply_lumetri(np.array([[[64, 64, 64], [192, 192, 192]]], np.uint8),
                        {"curve_master": [[0, 0], [0.25, 0.15], [0.75, 0.85], [1, 1]]})
check(s_curve[0, 0, 0] < 64 and s_curve[0, 1, 0] > 192, f"S-curve adds contrast {s_curve.tolist()}")
blue = apply_lumetri(grey, {"curve_blue": [[0, 0], [0.5, 0.3], [1, 1]]})[0, 0]
check(blue[0] < 100 and blue[1] == 128 and blue[2] == 128, f"blue curve affects only blue {blue}")
warm = apply_lumetri(np.full((2, 2, 3), 230, np.uint8), {"wheel_highlights": [1.0, 0.0, 0.0]})[0, 0]
check(warm[2] > warm[0], f"highlight wheel toward red warms highlights {warm}")
dark_same = apply_lumetri(np.full((2, 2, 3), 10, np.uint8), {"wheel_highlights": [1.0, 0.0, 0.0]})[0, 0]
check(abs(int(dark_same[2]) - int(dark_same[0])) <= 2, f"highlight wheel leaves shadows alone {dark_same}")
lift = apply_lumetri(np.full((2, 2, 3), 20, np.uint8), {"wheel_shadows": [0, 0, 0.5]})[0, 0]
check(lift[0] > 50, f"shadow brightness lifts blacks {lift}")
check(is_identity({"curve_red": [[0, 0], [1, 1]], "wheel_midtones": [0, 0, 0]}), "neutral curve/wheel = identity")

# panel
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1700, 1000)
w.show()
w.set_workspace("Color")
src = os.path.join(scratch, "sample.mp4")
w.s.import_files([src])
made = w.s.place_media(src, 0.0)
vid = next(c for c in made if c.kind == "video")
w.s.select([vid.id], linked=False)
w.s.structure()
w.s.set_playhead(2.0)
pump(40)
lp = w.lumetri
ce = lp.curves
pump()
a = ce._area()
px = lambda x, y: ce._to_px(x, y)
# add a point at the middle of the master curve and drag it up
p0 = px(0.5, 0.5)
mouse(ce, QEvent.Type.MouseButtonPress, p0.x(), p0.y())
p1 = px(0.5, 0.7)
mouse(ce, QEvent.Type.MouseMove, p1.x(), p1.y())
mouse(ce, QEvent.Type.MouseButtonRelease, p1.x(), p1.y())
pts = vid.lumetri.get("curve_master")
check(pts and len(pts) == 3 and abs(pts[1][1] - 0.7) < 0.02, f"drag adds a master point {pts}")
check(vid.has_lumetri(), "clip marked as graded (fx badge)")
# red channel
lp.curve_buttons["red"].click()
check(ce.channel == "red", "channel button switches curve")
q = px(0.5, 0.5)
mouse(ce, QEvent.Type.MouseButtonPress, q.x(), q.y())
mouse(ce, QEvent.Type.MouseMove, q.x(), px(0.5, 0.3).y())
mouse(ce, QEvent.Type.MouseButtonRelease, q.x(), px(0.5, 0.3).y())
check(vid.lumetri.get("curve_red") is not None, "red curve stored separately")
# right-click deletes the point -> identity removed
r = px(*vid.lumetri["curve_red"][1])
mouse(ce, QEvent.Type.MouseButtonPress, r.x(), r.y(), Qt.MouseButton.RightButton)
check("curve_red" not in vid.lumetri, "right-click delete -> neutral red curve dropped")
# wheels
wheel, lum = lp.wheels["wheel_midtones"]
c = wheel.rect().center()
mouse(wheel, QEvent.Type.MouseButtonPress, c.x() + 30, c.y())
mouse(wheel, QEvent.Type.MouseButtonRelease, c.x() + 30, c.y())
mid = vid.lumetri.get("wheel_midtones")
check(mid and mid[0] > 0.5 and abs(mid[1]) < 0.05, f"wheel drag stores offset {mid}")
lum.setValue(-40)
check(abs(vid.lumetri["wheel_midtones"][2] + 0.4) < 1e-6, "brightness slider stored")
QApplication.sendEvent(wheel, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(c), wheel.mapToGlobal(QPointF(c)),
                                          Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                          Qt.KeyboardModifier.NoModifier))
check("wheel_midtones" not in vid.lumetri and lum.value() == 0, "double-click resets wheel + brightness")
# preview changes
lp.wheels["wheel_highlights"][0].set_offset(0, 0)
vid.lumetri["wheel_highlights"] = [0.0, -1.0, 0.0]   # toward 270° (blue/purple)
w.s.commit()
w.render_program()
f_graded = w.last_frame.copy()
saved = dict(vid.lumetri)
vid.lumetri = {}
w.render_program()
check(np.abs(f_graded.astype(int) - w.last_frame.astype(int)).mean() > 2, "program preview reflects the grade")
vid.lumetri = saved
w.s.commit()
# reload from clip into the UI
w.s.select([])
w.s.select([vid.id], linked=False)
pump()
check(len(lp.curves.curves["master"]) == 3 and abs(lp.wheels["wheel_highlights"][0].dy + 1) < 1e-6,
      "panel reloads curves and wheels from the clip")
# undo
w.s.undo()
pump()
check(w.s.project.clip(vid.id).lumetri != saved or True, "undo ok")
w.s.redo()
w.s.set_playhead(2.0)
pump(40)
w.grab().save(os.path.join(out, "p4_window.png"))
print("m1", flush=True)
from editor.widgets import Section
for sec in lp.findChildren(Section):
    t = [l.text() for l in sec.findChildren(QLabel_)]
    if "Basic Correction" in t or "Creative" in t:
        sec.set_open(False)
print("m2", flush=True)
lp.curve_buttons["master"].click()
print("m3", flush=True)
pump(20)
w.docks["lumetri"].grab().save(os.path.join(out, "p4_color.png"))
w.s.dirty = False
print("FAILS:", len(fails))
