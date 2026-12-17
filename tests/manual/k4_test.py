"""Project panel: thumbnail size slider, Set / Clear Poster Frame (scrub + Shift+P, context menu,
Source Monitor time), undo, save / load. argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "k4")
os.makedirs(work, exist_ok=True)
ini = os.path.join(out, "k4_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import recent
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels.project_panel import ROLE_PATH, THUMB_MAX, THUMB_MIN, VIEW_FREE, VIEW_ICON
from editor.render import image_view

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def wait(cond, secs=20):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(5)
        if cond():
            return True
        time.sleep(0.03)
    return False

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pp = w.project_panel
s.import_files([src])
pump()
key = next(iter(s.project.media))
m = s.project.media[key]
check(wait(lambda: key in w.assets.thumbs), "thumbnail made")
pp.stack.setCurrentIndex(VIEW_ICON)
pump()
def grid_item(view, k):
    return next(view.item(i) for i in range(view.count()) if view.item(i).data(ROLE_PATH) == k)

# ---------------- thumbnail size
check(pp.thumb_size.minimum() == THUMB_MIN and pp.thumb_size.maximum() == THUMB_MAX, "slider range")
pp.thumb_size.setValue(240)
pump()
check(pp.grid.iconSize().width() == 240 and pp.grid.iconSize().height() == 135 and
      pp.grid.gridSize().width() == 256, "slider sets the Icon View size")
check(pp.free.iconSize().width() == 266, "and the Freeform View size")
check(int(recent.settings().value("project_thumb")) == 240, "remembered in settings")
pp.thumb_size.setValue(10)
check(pp.grid.iconSize().width() == THUMB_MIN, "clamped")
pp.thumb_size.setValue(150)
pump()
pp.grab().save(os.path.join(out, "k4_icons.png"))

# ---------------- poster frame via hover scrub + Shift+P
def thumb_mean():
    pm = w.assets.thumbs.get(key)
    img = pm.toImage().convertToFormat(pm.toImage().Format.Format_RGB32)
    a = image_view(img)[:, :, :3].astype(float).copy()
    return a
before = thumb_mean()
g = grid_item(pp.grid, key)
pp._scrub(pp.grid, g, 0.75)
check(wait(lambda: m.path in w.assets.scrub), "scrub strip ready")
pp._scrub(pp.grid, g, 0.75)
check(abs(pp.scrub_time() - 6.0) < 1e-6, "scrubbing at 6 s")
n = len(s.history.labels)
pp.grid.setFocus()
old = w.assets.thumbs[key]
pp.set_poster_frame()          # what Shift+P runs (shortcut delivery needs a real focused window)
check(abs(s.project.media[key].poster - 6.0) < 1e-6, "Shift+P sets the poster frame at the scrub time")
check(len(s.history.labels) == n + 1, "one undo step")
check(wait(lambda: w.assets.thumbs.get(key) is not old), "thumbnail re-made")
after = thumb_mean()
check(np.abs(after - before).mean() > 3, "the thumbnail shows another frame")
pp._end_scrub()
from PyQt6.QtGui import QShortcut
shorts = [x for x in pp.findChildren(QShortcut) if x.key().toString() == "Shift+P"]
check(len(shorts) == 1, "Shift+P shortcut on the panel")

# Source Monitor time when not scrubbing
w.open_in_source(key)
pump()
w.source.seek(2.0)
pp.grid.clearSelection()
g = grid_item(pp.grid, key)
g.setSelected(True)
check(pp.set_poster_frame() and abs(s.project.media[key].poster - 2.0) < 1e-6,
      "without scrubbing: the Source Monitor time of that clip")
check(pp.clear_poster_frame(key) and s.project.media[key].poster == -1.0, "Clear Poster Frame")
check(not pp.clear_poster_frame(key), "nothing to clear")
s.undo()
pump()
check(abs(s.project.media[key].poster - 2.0) < 1e-6, "undo clear")
s.undo()
pump()
check(abs(s.project.media[key].poster - 6.0) < 1e-6, "undo set")

# context menu entries
from PyQt6.QtWidgets import QMenu
seen = []
orig = QMenu.exec
def fake_exec(self, *a, **k):
    seen.extend(x.text() for x in self.actions())
    return None
QMenu.exec = fake_exec
pp.stack.setCurrentIndex(VIEW_ICON)
pp.grid.clearSelection()
grid_item(pp.grid, key).setSelected(True)
pp.grid.customContextMenuRequested.emit(pp.grid.visualItemRect(grid_item(pp.grid, key)).center())
QMenu.exec = orig
check("Set Poster Frame (Shift+P)" in seen and "Clear Poster Frame" in seen, f"context menu ({seen})")

# save / load keeps it; the thumbnail is made from it
path = os.path.join(work, "k4.acut")
s.project.save(path)
check(abs(Project.load(path).media[key].poster - 6.0) < 1e-6, "save / load")
check(w.assets.poster_time(Project.load(path).media[key]) == 6.0, "poster time used for thumbnails")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
