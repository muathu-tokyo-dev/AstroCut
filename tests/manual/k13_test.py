"""Project panel Freeform View groups / stacks: group selected cards (frame + title), drag the title to
move all of them, Stack / Unstack, rename, ungroup, undo, save / load. argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "l5")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k13_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import cv2
import numpy as np
from PyQt6.QtCore import QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QStyleOptionViewItem
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels.project_panel import COLUMNS, ROLE_PATH, SCRUB_FRAMES, VIEW_FREE, VIEW_ICON, VIEW_LIST

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from editor import ffmpeg_utils as fu
from editor.model import Project
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, pt, btn=Qt.MouseButton.LeftButton):
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    p = QPointF(pt)
    QApplication.sendEvent(widget, QMouseEvent(typ, p, p, btn, held, NM))

work = os.path.join(out, f"k13_{os.getpid()}")
os.makedirs(work, exist_ok=True)
files = []
for i, f in enumerate((300, 500, 700, 900)):
    p = os.path.join(work, f"t{i}.wav")
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f={f}:d=1", p])
    files.append(p)
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pp = w.project_panel
s.import_files(files)
pump()
pp.stack.setCurrentIndex(VIEW_FREE)
w.docks["project"].show()
w.docks["project"].raise_()
pump()
fv = pp.free
items = fv.items_by_key()
keys = [k for k in items if not k.startswith("seq:")][:4]
check(len(keys) == 4, "four media cards")
for i, k in enumerate(keys):
    fv.place(items[k], 20 + i * 150, 30)
pp.save_freeform()
pump()

# --- group
n = len(s.history.labels)
gid = pp.group_selected(keys[:3], name="Interviews")
pump()
check(gid is not None and len(pp.groups()) == 1 and pp.groups()[0]["keys"] == keys[:3], "group of three")
check(len(s.history.labels) == n + 1, "one undo step")
check(pp.group_selected(keys[:1]) is None, "a group needs two cards")
rects = fv.group_rects()
check(len(rects) == 1, "group frame")
g, frame, title = rects[0]
inside = all(frame.contains(fv.visualItemRect(items[k])) for k in keys[:3])
check(inside and not frame.contains(fv.visualItemRect(items[keys[3]]).center()), "frame wraps its cards only")
img = fv.grab()
img.save(os.path.join(out, "k13_group.png"))

# --- drag the title moves every member
p0 = {k: fv.item_pos(items[k]) for k in keys}
start = title.center()
mouse(fv.viewport(), QEvent.Type.MouseButtonPress, start)
for i in range(1, 6):
    mouse(fv.viewport(), QEvent.Type.MouseMove, start + QPoint(12 * i, 8 * i), Qt.MouseButton.LeftButton)
mouse(fv.viewport(), QEvent.Type.MouseButtonRelease, start + QPoint(60, 40))
pump()
moved = [fv.item_pos(items[k]) - p0[k] for k in keys[:3]]
check(all((d.x(), d.y()) == (60, 40) for d in moved), f"title drag moves all members ({[(d.x(), d.y()) for d in moved]})")
check(fv.item_pos(items[keys[3]]) == p0[keys[3]], "non-members stay")
check(s.project.freeform[keys[0]] == [p0[keys[0]].x() + 60, p0[keys[0]].y() + 40], "new places stored")

# --- stack / unstack
pp.stack_group(gid, True)
pump()
ps = [fv.item_pos(items[k]) for k in keys[:3]]
check(all(ps[i + 1] - ps[i] == QPoint(pp.STACK_STEP, pp.STACK_STEP) for i in range(2)), "Stack piles the cards")
check(pp.groups()[0]["stacked"], "stacked flag")
pp.stack_group(gid, False)
pump()
ps = [fv.item_pos(items[k]) for k in keys[:3]]
check(all(ps[i].y() == ps[0].y() and ps[i + 1].x() > ps[i].x() + 50 for i in range(2)), "Unstack lays them in a row")

# --- rename, regroup, ungroup, undo, save
pp.rename_group(gid, "Takes")
check(pp.groups()[0]["name"] == "Takes", "rename")
g2 = pp.group_selected([keys[2], keys[3]])
check(len(pp.groups()) == 2 and keys[2] not in pp._group(gid)["keys"], "a card belongs to one group only")
pp.ungroup(g2)
check(len(pp.groups()) == 1, "ungroup")
s.undo()
pump()
check(len(pp.groups()) == 2, "undo ungroup")
p_save = os.path.join(work, "k13.acproj")
s.project.save(p_save)
check(len(Project.load(p_save).freeform.get("__groups__", [])) == 2, "groups saved with the project")
pp.rebuild()
pump()
check(len(fv.group_rects()) == 2, "groups survive a rebuild")
pp.reset_freeform()
check(pp.groups() == [], "Reset Freeform Layout clears groups too")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
