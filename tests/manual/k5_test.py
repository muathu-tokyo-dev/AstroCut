"""Track automation on the Timeline (Show Track Keyframes): show volume / pan, Ctrl+click adds a point on
the line, drag moves it (Shift = value only), Alt+click deletes, mode Off -> Read, undo, mix follows,
paint. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import sound
from editor.mainwindow import MainWindow
from editor.timeline import HEADER_W

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def click(widget, x, y, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x, y, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x, y, mods)
    pump()
def drag(widget, x0, y0, x1, y1, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0, mods)
    for i in range(1, 7):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y1, mods)
    pump()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
tl = w.timeline
s.place_media(src, 0.0, None, 0.0, 8.0)
s.commit()                  # callers commit after place_media (it does not)
pump()
tl.zoom_fit()
pump()
a1 = s.project.tracks_of("audio")[0]
tr_row = next((tr, ty, h) for tr, ty, h in tl.rows() if tr.id == a1.id)
_, ty, h = tr_row
check(h == 26, f"automation on the compact default audio track ({h} px)")

# geometry
check(abs(tl.auto_v("volume", tl.auto_y("volume", 1.0, ty, h), ty, h) - 1.0) < 0.01, "volume y <-> value (0 dB)")
check(tl.auto_v("volume", ty + h - 5, ty, h) == 0.0, "bottom = silence")
check(abs(tl.auto_v("pan", tl.auto_y("pan", -0.5, ty, h), ty, h) + 0.5) < 0.01, "pan y <-> value")

# show via the header context menu
seen = {}
orig = QMenu.exec
def fake_exec(self, *a, **k):
    for act in self.actions():
        if act.menu() is not None:
            seen[act.text()] = [x.text() for x in act.menu().actions()]
    return None
QMenu.exec = fake_exec
from PyQt6.QtGui import QContextMenuEvent
QApplication.sendEvent(tl, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPointF(20, ty + 5).toPoint(),
                                             tl.mapToGlobal(QPointF(20, ty + 5).toPoint())))
QMenu.exec = orig
check(seen.get("Show Track Keyframes") == ["None", "Track Volume", "Track Panner"], f"header menu ({seen})")
n = len(s.history.labels)
tl.set_auto_view(a1, "volume")
pump()
check(s.auto_view.get(a1.id) == "volume" and len(s.history.labels) == n, "shown (view state, no undo step)")
tl.grab()

# plain click on the line does not add a point
x1 = tl.x_of(2.0)
y_line = tl.auto_y("volume", 1.0, ty, h)
click(tl, x1, y_line)
check(not s.project.track(a1.id).automation.get("volume"), "plain click adds nothing")
# Ctrl+click adds a point at the line value; mode Off -> Read
s.project.track(a1.id).auto_mode = "off"
click(tl, x1, y_line, Qt.KeyboardModifier.ControlModifier)
keys = s.project.track(a1.id).automation.get("volume", [])
check(len(keys) == 1 and abs(keys[0][0] - 2.0) < 0.05 and abs(keys[0][1] - 1.0) < 1e-6, f"Ctrl+click adds ({keys})")
check(s.project.track(a1.id).auto_mode == "read" and s.history.labels[-1] == "Track Automation",
      "mode switched to Read, labelled step")
x2 = tl.x_of(5.0)
click(tl, x2, y_line, Qt.KeyboardModifier.ControlModifier)
keys = s.project.track(a1.id).automation["volume"]
check(len(keys) == 2, "second point")
# drag the second point down to about -12 dB and left
n = len(s.history.labels)
drag(tl, x2, y_line, x2 - 30, tl.auto_y("volume", 10 ** (-12 / 20), ty, h))
keys = s.project.track(a1.id).automation["volume"]
check(abs(20 * __import__("math").log10(keys[1][1]) + 12) < 1.5 and keys[1][0] < 5.0, f"drag moves the point ({keys})")
check(len(s.history.labels) == n + 1, "one undo step for the drag")
t_before = keys[1][0]
qy = tl.auto_y("volume", keys[1][1], ty, h)
drag(tl, tl.x_of(keys[1][0]), qy, tl.x_of(keys[1][0]) + 40, qy + 10, Qt.KeyboardModifier.ShiftModifier)
keys = s.project.track(a1.id).automation["volume"]
check(abs(keys[1][0] - t_before) < 1e-6, "Shift+drag keeps the time")
# a point cannot pass its neighbour
drag(tl, tl.x_of(keys[1][0]), tl.auto_y("volume", keys[1][1], ty, h), tl.x_of(0.5), tl.auto_y("volume", keys[1][1], ty, h))
keys = s.project.track(a1.id).automation["volume"]
check(keys[1][0] > keys[0][0], "points keep their order")
# the mix follows
ka = sound.track_auto(s.project.track(a1.id), "volume")
check(ka is not None and len(ka) == 2, "track_auto returns the drawn keys (mix uses them)")
tl.grab().save(os.path.join(out, "k5_auto.png"))
# Alt+click deletes
k1 = keys[1]
click(tl, tl.x_of(k1[0]), tl.auto_y("volume", k1[1], ty, h), Qt.KeyboardModifier.AltModifier)
check(len(s.project.track(a1.id).automation["volume"]) == 1, "Alt+click deletes a point")
s.undo()
pump()
check(len(s.project.track(a1.id).automation["volume"]) == 2, "undo the delete")
# multi-select (Ctrl+click points), move together, Delete key
from PyQt6.QtGui import QKeyEvent
tr_ = s.project.track(a1.id)
tr_.automation["volume"] = [[1.0, 1.0], [2.0, 1.0], [3.0, 1.0], [6.0, 1.0]]
s.commit()
pump()
yv = tl.auto_y("volume", 1.0, ty, h)
click(tl, tl.x_of(2.0), yv)                                   # select one
click(tl, tl.x_of(3.0), yv, Qt.KeyboardModifier.ControlModifier)   # add one
check(tl._auto_sel == (a1.id, {1, 2}), f"Ctrl+click adds to the selection ({tl._auto_sel})")
drag(tl, tl.x_of(3.0), yv, tl.x_of(3.0) + 0.5 * tl.pps, yv + 15)
ks = s.project.track(a1.id).automation["volume"]
check(abs(ks[1][0] - 2.5) < 0.02 and abs(ks[2][0] - 3.5) < 0.02 and ks[1][1] < 1.0 and ks[2][1] < 1.0
      and ks[0][0] == 1.0, f"selected points move together ({ks})")
drag(tl, tl.x_of(3.5), tl.auto_y("volume", ks[2][1], ty, h), tl.x_of(3.5) + 10 * tl.pps, tl.auto_y("volume", ks[2][1], ty, h))
ks = s.project.track(a1.id).automation["volume"]
check(ks[2][0] < 6.0 and ks[1][0] < ks[2][0], f"the group stops at the next unselected point ({ks})")
n = len(s.history.labels)
ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, NM)
QApplication.sendEvent(tl, ov)
check(ov.isAccepted(), "Delete is taken by the selected points")
QApplication.sendEvent(tl, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, NM))
pump()
ks = s.project.track(a1.id).automation["volume"]
check([k[0] for k in ks] == [1.0, 6.0] and len(s.history.labels) == n + 1, f"Delete removes them ({ks})")
check(len(s.project.clips) >= 2, "clips untouched")
ov = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, NM)
QApplication.sendEvent(tl, ov)
check(not ov.isAccepted(), "nothing selected: Delete goes back to clips")
# pan view
tl.set_auto_view(a1, "pan")
pump()
click(tl, x1, tl.auto_y("pan", 0.0, ty, h), Qt.KeyboardModifier.ControlModifier)
check(len(s.project.track(a1.id).automation.get("pan", [])) == 1, "pan points too")
tl.grab()
tl.set_auto_view(a1, "")
check(a1.id not in s.auto_view, "hidden again")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
