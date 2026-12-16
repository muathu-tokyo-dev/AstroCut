"""High-priority round 1: rotate handle + Comparison View. argv: app_dir scratch_dir"""
import os, sys, math
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "h1_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def mouse(w, kind, p, mods=Qt.KeyboardModifier.NoModifier):
    btn = Qt.MouseButton.LeftButton
    QApplication.sendEvent(w, QMouseEvent(kind, QPointF(p), w.mapToGlobal(QPointF(p)),
                                          btn if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                                          btn if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton, mods))

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1700, 1000)
w.show()
w.set_workspace("Editing")
s = w.s
pr = s.project
s.import_files([src])
a = s.place_media(src, 0.0)
v1 = pr.tracks_of("video")[-1]
pr.clips.append(Clip("color", v1.id, 8.0, 4.0, fill="#3060c0"))
vid = next(c for c in a if c.kind == "video")
vid.scale = 0.6
s.select([vid.id], linked=False)
s.structure()
s.set_playhead(2.0)
w.render_program()
pump(30)
view = w.program.view
check(view.pivot is not None, "anchor pivot computed for the selected clip")
r = view.target_rect()
pts = [view._to_view(view.box[i], r) for i in range(4)]
mid, hnd = view._rot_handle(pts)
check(view._hit_mode(hnd, pts) == "rotate", "rotate handle above the top edge")
check(view._hit_mode(QPointF(pts[0].x() - 14, pts[0].y() - 14), pts) == "rotate", "just outside a corner rotates")
check(view._hit_mode(pts[2], pts) == "scale", "corner still scales")
# drag the handle a quarter turn clockwise around the pivot
pv = view._pivot_view(pts, r)
rad = math.hypot(hnd.x() - pv.x(), hnd.y() - pv.y())
mouse(view, QEvent.Type.MouseButtonPress, hnd)
for ang in (-80, -60, -30, 0):
    mouse(view, QEvent.Type.MouseMove, QPointF(pv.x() + rad * math.cos(math.radians(ang)),
                                               pv.y() + rad * math.sin(math.radians(ang))))
mouse(view, QEvent.Type.MouseButtonRelease, QPointF(pv.x() + rad, pv.y()))
check(abs(vid.rotation - 90) < 1.5, f"dragging the handle rotates ~90° ({vid.rotation})")
# Shift snaps to 15°
w.render_program(); pump()
pts = [view._to_view(view.box[i], r) for i in range(4)]
_, hnd = view._rot_handle(pts)
mouse(view, QEvent.Type.MouseButtonPress, hnd)
ang0 = math.atan2(hnd.y() - pv.y(), hnd.x() - pv.x())
mouse(view, QEvent.Type.MouseMove, QPointF(pv.x() + rad * math.cos(ang0 + math.radians(22)),
                                           pv.y() + rad * math.sin(ang0 + math.radians(22))),
      Qt.KeyboardModifier.ShiftModifier)
mouse(view, QEvent.Type.MouseButtonRelease, hnd)
check(abs(vid.rotation % 15) < 1e-6 or abs(vid.rotation % 15 - 15) < 1e-6, f"Shift snaps to 15° ({vid.rotation})")
s.undo()
check(abs(s.project.clip(vid.id).rotation - 90) < 1.5, "rotation drag is one undo step")
vid = s.project.clip(vid.id)
pr = s.project

# comparison view
s.set_playhead(9.0)
w.program.toggle_compare()
pump()
w.render_program()
pump()
check(view.compare == "side" and w.program.compare_bar.isVisible(), "comparison view on, side by side")
check(abs(w.program.ref_t - 4.0) < 1e-6, f"reference defaults to the previous shot ({w.program.ref_t})")
check(view.ref_image is not None, "reference frame rendered")
check(view.ref_rect().right() < view.target_rect().left(), "reference left, current right")
w.program._ref_step(1)
check(abs(w.program.ref_t - 10.0) < 1e-6, f"next shot as reference ({w.program.ref_t})")
w.program.set_ref(2.0)
w.render_program()
w.grab().save(os.path.join(out, "h1_window.png"))
w.docks["program"].grab().save(os.path.join(out, "h1_compare_side.png"))
w.program.compare_mode.setCurrentIndex(1)
w.render_program(); pump()
check(view.compare == "split", "vertical split mode")
w.docks["program"].grab().save(os.path.join(out, "h1_compare_split.png"))
w.program.toggle_compare()
check(view.compare == "" and not w.program.compare_bar.isVisible(), "comparison view off")
s.set_playhead(2.0)
s.select([vid.id], linked=False)
w.render_program(); pump()
w.docks["program"].grab().save(os.path.join(out, "h1_rotate.png"))
s.dirty = False
print("FAILS:", len(fails))
