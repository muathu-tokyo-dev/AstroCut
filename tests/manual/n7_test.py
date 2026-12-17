"""Trim to the playhead: Q / W ripple trim (remove before / after the playhead and close the gap) and
Ctrl+Alt+Q / W (remove, leave the gap), linked audio follows, locked tracks are skipped, undo, clip menu.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "n7_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, QPointF
from PyQt6.QtGui import QAction, QContextMenuEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
shown = []
QMenu.exec = lambda self, *a: shown.append(self)
src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
acts = {a.text(): a for a in w.findChildren(QAction)}
for name, key in (("Ripple Trim Previous Edit to Playhead", "Q"), ("Ripple Trim Next Edit to Playhead", "W"),
                  ("Trim Previous Edit to Playhead", "Ctrl+Alt+Q"), ("Trim Next Edit to Playhead", "Ctrl+Alt+W")):
    check(name in acts and acts[name].shortcut().toString() == key, f"{name} ({key})")

def setup():
    s.dirty = False
    s.reset(type(pr())(), None)
    A = s.place_media(src, 0.0, None, 0.0, 4.0)      # video + linked audio, 0-4
    B = s.place_media(src, 4.0, None, 4.0, 8.0)      # 4-8
    s.structure()
    return [c.id for c in A], [c.id for c in B]
span = lambda ids: sorted({(round(pr().clip(i).start, 3), round(pr().clip(i).end, 3)) for i in ids})
inpt = lambda ids: sorted({round(pr().clip(i).in_point, 3) for i in ids})

# --- Q: ripple trim previous
A, B = setup()
s.set_playhead(1.5)
acts["Ripple Trim Previous Edit to Playhead"].trigger()
check(span(A) == [(0.0, 2.5)] and inpt(A) == [1.5], f"Q: start removed, clip moves to 0 ({span(A)})")
check(span(B) == [(2.5, 6.5)], f"Q: later clips close the gap ({span(B)})")
check(abs(s.playhead) < 1e-6, "Q: playhead to the new edit")
s.undo()
check(span(A) == [(0.0, 4.0)] and span(B) == [(4.0, 8.0)], "undo")
# --- W: ripple trim next
s.set_playhead(1.5)
acts["Ripple Trim Next Edit to Playhead"].trigger()
check(span(A) == [(0.0, 1.5)] and span(B) == [(1.5, 5.5)], f"W: end removed, gap closed ({span(A)} {span(B)})")
s.undo()
# --- Ctrl+Alt+Q: trim previous, gap stays
s.set_playhead(1.5)
acts["Trim Previous Edit to Playhead"].trigger()
check(span(A) == [(1.5, 4.0)] and inpt(A) == [1.5] and span(B) == [(4.0, 8.0)],
      f"Ctrl+Alt+Q: start removed, gap left ({span(A)} {span(B)})")
check(abs(s.playhead - 1.5) < 1e-6, "playhead stays")
s.undo()
# --- Ctrl+Alt+W: trim next, gap stays
acts["Trim Next Edit to Playhead"].trigger()
check(span(A) == [(0.0, 1.5)] and span(B) == [(4.0, 8.0)], f"Ctrl+Alt+W: end removed, gap left ({span(A)})")
s.undo()
# --- locked track skipped
atr = pr().clip(A[1]).track_id if pr().clip(A[1]).kind == "audio" else pr().clip(A[0]).track_id
pr().track(atr).locked = True
s.set_playhead(2.0)
acts["Trim Next Edit to Playhead"].trigger()
aud = next(i for i in A if pr().clip(i).track_id == atr)
vid = next(i for i in A if i != aud)
check(span([vid]) == [(0.0, 2.0)] and span([aud]) == [(0.0, 4.0)], "a locked track is not trimmed")
s.undo()
pr().track(atr).locked = False
# --- playhead outside any clip: nothing happens
s.set_playhead(20.0)
n = len(s.history.labels)
acts["Ripple Trim Next Edit to Playhead"].trigger()
check(len(s.history.labels) == n, "no clip under the playhead: no change")
# --- clip context menu
s.set_playhead(1.0)
cv = w.timeline
tr, ty, h = next(r for r in cv.rows() if r[0].id == pr().clip(vid).track_id)
x = cv.x_of(0.5)
shown.clear()
cv.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(int(x), int(ty + h / 2)),
                                      cv.mapToGlobal(QPoint(int(x), int(ty + h / 2)))))
menu = shown[-1] if shown else None
sub = next((a.menu() for a in menu.actions() if a.menu() is not None and a.text() == "Trim to Playhead"), None) if menu else None
check(sub is not None and len([a for a in sub.actions() if a.text()]) == 4, "clip menu > Trim to Playhead (4 entries)")
if sub is not None:
    next(a for a in sub.actions() if a.text().startswith("Trim Next")).trigger()
    check(span([vid]) == [(0.0, 1.0)], "menu entry trims")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
