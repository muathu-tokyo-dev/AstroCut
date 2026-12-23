"""Medium #2: two-ended zoom bar under the Timeline (drag body = scroll, drag an end = zoom,
click outside = jump, double-click = fit). argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m2_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import timeline as tl

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def mouse(widget, typ, x, y, btn=Qt.MouseButton.LeftButton):
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held,
                                               Qt.KeyboardModifier.NoModifier))
def drag(widget, x0, x1, y=7, steps=8):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y)
    for i in range(1, steps + 1):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / steps, y)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y)

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
cv = w.timeline
zb = w.timeline_panel.hbar
check(isinstance(zb, tl.ZoomScrollBar), "timeline uses the two-ended zoom bar")
for i in range(6):                       # ~24 s of clips
    s.place_media(src, i * 4.0, None, 0.0, 4.0)
s.structure()
cv.set_zoom(60, anchor_x=tl.HEADER_W)
pump()
check(abs(zb.start - cv.offset) < 1e-6 and abs(zb.end - (cv.offset + cv.visible_seconds())) < 1e-6,
      f"bar mirrors the visible range ({zb.start:.2f}-{zb.end:.2f})")
r = zb.thumb_rect()
check(r.width() < zb.width() * 0.9, f"thumb narrower than the track when zoomed in ({r.width():.0f}/{zb.width()})")

# drag the body → scroll, zoom unchanged
pps0, off0 = cv.pps, cv.offset
drag(zb, r.center().x(), r.center().x() + 80)
pump()
check(abs(cv.pps - pps0) < 1e-6 and cv.offset > off0 + 1, f"dragging the body scrolls ({off0:.2f}->{cv.offset:.2f}), zoom kept")

# drag the right end outward → zoom out, start fixed
r = zb.thumb_rect()
st0, pps0 = cv.offset, cv.pps
drag(zb, r.right() - 3, r.right() + 120)
pump()
check(cv.pps < pps0 * 0.9 and abs(cv.offset - st0) < 1e-6, f"dragging the right end zooms out ({pps0:.1f}->{cv.pps:.1f} pps)")

# drag the left end inward → zoom in, end fixed
r = zb.thumb_rect()
en0, pps0 = cv.offset + cv.visible_seconds(), cv.pps
drag(zb, r.left() + 3, r.left() + 100)
pump()
en1 = cv.offset + cv.visible_seconds()
check(cv.pps > pps0 * 1.1 and abs(en1 - en0) < 0.05, f"dragging the left end zooms in ({pps0:.1f}->{cv.pps:.1f} pps, end {en0:.2f}->{en1:.2f})")

# zoom slider stays in sync
import math
floor = (cv.width() - tl.HEADER_W) / zb.total
exp = round(1000 * math.log(cv.pps / floor) / math.log(1200. / floor))
check(w.timeline_panel.zoom.value() == exp, "zoom slider follows the bar")

# click outside the thumb → jump there
r = zb.thumb_rect()
x = 3 if r.left() > 40 else zb.width() - 3
off0 = cv.offset
mouse(zb, QEvent.Type.MouseButtonPress, x, 7)
mouse(zb, QEvent.Type.MouseButtonRelease, x, 7)
pump()
check(abs(cv.offset - off0) > 0.5, f"clicking the track jumps ({off0:.2f}->{cv.offset:.2f})")

# cursor over an end
mouse(zb, QEvent.Type.MouseMove, zb.thumb_rect().right() - 2, 7, btn=Qt.MouseButton.NoButton)
check(zb.cursor().shape() == Qt.CursorShape.SizeHorCursor, "resize cursor over an end")

# double-click → fit
QApplication.sendEvent(zb, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(50, 7), QPointF(50, 7),
                       Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
pump()
check(cv.offset == 0.0 and cv.visible_seconds() >= s.project.duration(), "double-click fits the whole sequence")

# extreme zoom-in stays clamped and the thumb stays grabbable
cv.set_zoom(1200)
pump()
check(zb.thumb_rect().width() >= zb.MIN_W - 0.5, "thumb keeps a minimum width at max zoom")
w.timeline_panel.grab().save(os.path.join(out, "m2_zoombar.png"))

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
