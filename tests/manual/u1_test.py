"""UI fixes: switching workspaces never grows the window minimum width (Effect Controls head label
used to lock it), the monitors can be dragged far down over the Timeline, compact default track
heights, and the track name clips gradually instead of vanishing. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "u1_settings.ini")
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
from PyQt6.QtGui import QImage
from editor import timeline as tlm
from editor.mainwindow import WORKSPACES

w = MainWindow()
w.show()
w.resize(1366, 728)
pump(40)
s = w.s
tl = w.timeline
D = w.docks

# --- 1. workspace switching keeps the minimum width (right side never pushed off screen)
mins = []
for _ in range(2):
    for name in WORKSPACES:
        w.set_workspace(name)
        pump(40)
        mins.append((name, w.minimumSizeHint().width()))
print("min widths:", mins)
check(max(m for _, m in mins) <= 1100, f"minimum width fits a small laptop screen ({max(m for _, m in mins)})")
first = dict(mins[:len(WORKSPACES)])
again = dict(mins[len(WORKSPACES):])
check(first == again, "second round of switches gives the same minimum widths (no growth)")
check(w.width() <= 1366 + 2, f"window not widened ({w.width()})")
ec = w.effect_controls
check(ec.head.minimumWidth() == 0, "EC head label has no fixed minimum width")
w.set_workspace("Effects")
pump(40)
check(abs(ec.head.width() - ec.left.width()) <= 2,
      f"EC head still lines up with the property column ({ec.head.width()} vs {ec.left.width()})")

# --- 2. monitors can be dragged down over the Timeline
w.set_workspace("Editing")
pump(40)
check(D["timeline"].minimumSizeHint().height() <= 120,
      f"timeline dock min height small ({D['timeline'].minimumSizeHint().height()})")
for k in ("project", "effects", "markers", "history", "info", "queue"):
    check(D[k].minimumSizeHint().height() <= 120, f"{k} dock min height small ({D[k].minimumSizeHint().height()})")
w.resizeDocks([D["program"], D["timeline"]], [5000, 10], Qt.Orientation.Vertical)
pump(30)
tot = D["program"].height() + D["timeline"].height()
frac = D["program"].height() / tot
check(frac >= 0.75, f"program can take most of the height ({frac:.0%})")
w.set_workspace("Editing")
pump(30)

# --- 3. compact default track heights
check(tlm.TRACK_H["video"] <= 44 and tlm.TRACK_H["audio"] <= 42, f"default track heights {tlm.TRACK_H}")
v1 = s.project.tracks_of("video")[0]
check(tlm.track_h(v1) == tlm.TRACK_H["video"], "new video track uses the compact height")

# --- 4. the name clips gradually instead of vanishing
def name_ink(height):
    v1.height = height
    tl.update_height()
    w.timeline_panel.track_sa.verticalScrollBar().setValue(0)   # the timeline opens centred on V1 / A1
    pump(10)
    img = tl.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    tr, ty, h = next(r for r in tl.rows() if r[0].id == v1.id)
    n = 0
    for x in range(114, 170):
        for y in range(int(ty) + 1, int(ty + h) - 1):
            c = img.pixelColor(x, y)
            if c.red() > 110:
                n += 1
    return n
inks = {hh: name_ink(hh) for hh in (60, 30, tlm.TRACK_H_MIN)}
print("name ink by height:", inks)
check(inks[60] > 20, "name drawn on a tall track")
check(inks[30] > 20, "name still drawn at 30px")
check(inks[tlm.TRACK_H_MIN] > 10, "name still visible (clipped) at the minimum height")
v1.height = 0
tl.update_height()

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
