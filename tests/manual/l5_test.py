"""Low #5: Project panel — hover scrub (Icon / Freeform View), editable metadata columns, Freeform View.
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "l5")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "l5_settings.ini")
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
def wait(cond, secs=30):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(5)
        if cond():
            return True
        time.sleep(0.05)
    return cond()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
pp = w.project_panel
s.import_files([src])
pump()
key = next(iter(s.project.media))
m = s.project.media[key]
sc = s.make_subclip(key, 2.0, 4.0, "Middle")
pp.rebuild()
pump()

def tree_items():
    out_, stack = [], [pp.tree.invisibleRootItem()]
    while stack:
        n_ = stack.pop()
        for k in range(n_.childCount()):
            out_.append(n_.child(k))
            stack.append(n_.child(k))
    return out_
def tree_item(k):
    return next(i for i in tree_items() if i.data(0, ROLE_PATH) == k)
def grid_item(view, k):
    return next(view.item(i) for i in range(view.count()) if view.item(i).data(ROLE_PATH) == k)

# ================= metadata columns
check([pp.tree.headerItem().text(c) for c in range(pp.tree.columnCount())] == COLUMNS, "List View has the metadata columns")
it = tree_item(key)
dlg = pp.tree.itemDelegate()
vp = pp.tree.viewport()
idx = lambda c: pp.tree.indexFromItem(it, c)
check(dlg.createEditor(vp, QStyleOptionViewItem(), idx(1)) is None and dlg.createEditor(vp, QStyleOptionViewItem(), idx(2)) is None,
      "Type / Duration are not editable")
ed = dlg.createEditor(vp, QStyleOptionViewItem(), idx(5))
check(ed is not None, "Scene is editable")
if ed is not None:
    ed.hide()          # made by hand here, not by the view
    ed.deleteLater()
it.setText(5, "12")
it.setText(6, "3A")
it.setText(7, "Wide shot of the street")
it.setText(8, "good take")
m = s.project.media[key]
check((m.scene, m.shot, m.description, m.log_note) == ("12", "3A", "Wide shot of the street", "good take"),
      "editing cells saves the metadata")
check(s.history.labels[-1] == "Project Item", f"history label ({s.history.labels[-1]})")
it = tree_item(key)
it.setText(0, "Street")
pump()
m = s.project.media[key]
check(m.label == "Street" and m.display == "Street" and m.name == os.path.basename(src), "renaming sets a display name")
check(grid_item(pp.grid, key).text().startswith("Street\n") and grid_item(pp.free, key).text().startswith("Street\n"),
      "Icon and Freeform views show the new name")
tree_item("sub:" + sc["id"]).setText(0, "Middle part")
tree_item("sub:" + sc["id"]).setText(5, "13")
check(s.project.subclip(sc["id"])["name"] == "Middle part" and s.project.subclip(sc["id"])["scene"] == "13",
      "subclips have metadata too")
pp.search.setText("street")
pump()
check(pp.count.text() == "1 item", f"search looks at names and metadata ({pp.count.text()})")
pp.search.setText("good take")
pump()
check(pp.count.text() == "1 item", "search finds a log note")
pp.search.setText("")
pump()
pp.tree.sortByColumn(2, pp.tree.header().sortIndicatorOrder().AscendingOrder)
top = [pp.tree.topLevelItem(i).text(2) for i in range(pp.tree.topLevelItemCount())]
check(top == sorted(top), f"clicking a header sorts ({top})")
pp.tree.setColumnHidden(7, True)
check(pp.tree.isColumnHidden(7), "columns can be hidden (header menu)")
pp.tree.setColumnHidden(7, False)
tree_item(key).setText(0, "")
check(s.project.media[key].label == "" and s.project.media[key].display == os.path.basename(src),
      "an empty name goes back to the file name")
s.undo()
pump()
check(s.project.media[key].label == "Street" and tree_item(key).text(0) == "Street", "undo the rename")
p_save = os.path.join(work, "l5.acut")
s.project.save(p_save)
lm = next(iter(Project.load(p_save).media.values()))
check((lm.label, lm.scene, lm.log_note) == ("Street", "12", "good take"), "metadata saved / loaded")
pp.stack.setCurrentIndex(VIEW_LIST)
pp.resize(900, 400)
pump()
pp.grab().save(os.path.join(out, "l5_list.png"))

# ================= hover scrub
pp.stack.setCurrentIndex(VIEW_ICON)
pump()
g = grid_item(pp.grid, key)
icon0 = g.icon().pixmap(150, 84).toImage()
pp._scrub(pp.grid, g, 0.5)
check(wait(lambda: m.path in w.assets.scrub or key in w.assets.scrub), "the scrub strip is made in the background")
sprite = w.assets.scrub.get(m.path) or w.assets.scrub.get(key)
check(sprite is not None and sprite.width() == SCRUB_FRAMES * 160, f"{SCRUB_FRAMES} frames side by side")
pump()
check(g.icon().pixmap(150, 84).toImage() != icon0 and pp._scrubbing is not None, "hovering shows a frame")
check(g.toolTip().startswith("00:00:04:00"), f"the tooltip shows the time ({g.toolTip()})")
check(abs(pp.scrub_time() - 4.0) < 1e-6, "scrub time = fraction of the clip")
# compare with the real frame at 2 s (frame 5 of 20 for 8 s)
ref = os.path.join(work, "ref.jpg")
fu.thumbnail(m.path, ref, 2.0, 160)
fr = w.assets.scrub_frame(m.path, 0.25 + 0.01).toImage()
from editor.render import image_view
a = image_view(fr.convertToFormat(fr.Format.Format_RGB32))[:, :, :3].astype(np.int16)
b = cv2.imread(ref).astype(np.int16)
h_ = min(a.shape[0], b.shape[0]) - 6
diff = np.abs(a[:h_, :160] - b[:h_, :160]).mean()
check(diff < 14, f"the frame matches the video at that time (mean diff {diff:.1f})")
gs = grid_item(pp.grid, "sub:" + sc["id"])
pp._scrub(pp.grid, gs, 0.5)
check(abs(pp.scrub_time() - 3.0) < 1e-6 and gs.toolTip().startswith("00:00:03:00"), "a subclip scrubs within its range")
pp._scrub(pp.grid, None, 0.0)
check(pp._scrubbing is None and not gs.toolTip().startswith("00:"), "leaving restores the item")
# a real mouse move over the item
r = pp.grid.visualItemRect(g)
QTest.mouseMove(pp.grid.viewport(), QPoint(r.x() + int(r.width() * 0.9), r.center().y()))
pump()
check(pp._scrubbing is not None and abs(pp.scrub_time() - 0.9 * m.duration) < 0.5, f"mouse move scrubs ({pp.scrub_time()})")
pp.grab().save(os.path.join(out, "l5_scrub.png"))
QTest.mouseMove(pp.grid.viewport(), QPoint(5, pp.grid.viewport().height() - 5))
pump()
check(pp._scrubbing is None, "moving off the item stops scrubbing")
pp._scrub(pp.grid, g, 0.3)
pp.rebuild()
pump()
w.assets.scrubReady.emit(m.path)
check(pp._scrubbing is None, "a rebuild while scrubbing is safe")

# ================= Freeform View
pp.stack.setCurrentIndex(VIEW_FREE)
pump()
fv = pp.free
check(fv.count() == 3 and fv.movement() == fv.Movement.Free, "Freeform View lists the items (media, subclip, sequence), free movement")
fg = grid_item(fv, key)
fv.place(fg, 420, 260)
pp.save_freeform()
check(s.project.freeform.get(key) == [420, 260], f"moving a card stores its place ({s.project.freeform.get(key)})")
check(s.history.labels[-1] == "Freeform Layout", f"history label ({s.history.labels[-1]})")
pp.rebuild()
pump()
pt = fv.item_pos(grid_item(fv, key))
check((pt.x(), pt.y()) == (420, 260), f"the place survives a rebuild ({pt.x()}, {pt.y()})")
other = fv.item_pos(grid_item(fv, "sub:" + sc["id"]))
check(other.y() >= 260 or other.x() != 420, "other cards do not land on it")
fv.resize(900, 600)
pump()
pt = fv.item_pos(grid_item(fv, key))
check((pt.x(), pt.y()) == (420, 260), "and a resize")
s.project.save(p_save)
check(Project.load(p_save).freeform.get(key) == [420, 260], "layout saved / loaded")
fg = grid_item(fv, key)
fg.setSelected(True)
check(pp.selected_paths() == [key], "selected_paths reads the Freeform View")
pp._scrub(fv, fg, 0.5)
check(pp._scrubbing is not None, "hover scrub works in Freeform View too")
pp._scrub(fv, None, 0)
pp.resize(900, 520)
pump()
pp.grab().save(os.path.join(out, "l5_free.png"))
pp.reset_freeform()
check(s.project.freeform == {}, "Reset Freeform Layout")
s.undo()
pump()
check(s.project.freeform.get(key) == [420, 260], "undo the reset")

print("FAILS:", len(fails))
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
