"""Media Offline: files moved / deleted while the project is closed or open. Red Project items and timeline
clips, red "Media Offline" frame, silent audio, no drag / place / Source Monitor, Link Media dialog on open
(Locate with automatic relink of the others, Search Folder, files found next to the project, Remove Missing
with undo), relink + undo / redo, save / reopen, export warning, recovery when a file comes back.
argv: app_dir scratch_dir"""
import os, shutil, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "o1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import cv2
import numpy as np
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QDragMoveEvent
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, theme
from editor import mainwindow as mw_mod
from editor.mainwindow import MainWindow
from editor.model import media_missing
from editor.panels.project_panel import MEDIA_MIME, ROLE_PATH

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None

root = os.path.normpath(os.path.join(scratch, "o1 thư mục"))
shutil.rmtree(root, ignore_errors=True)
media = os.path.join(root, "media")
os.makedirs(media)
src = os.path.join(scratch, "sample.mp4")
A, B = os.path.join(media, "clip_a.mp4"), os.path.join(media, "clip_b.mp4")
C = os.path.join(media, "still_c.png")
shutil.copy(src, A)
shutil.copy(src, B)
cv2.imencode(".png", np.full((90, 160, 3), (40, 200, 40), np.uint8))[1].tofile(C)   # (Unicode path)
proj = os.path.join(root, "o1.hcproj")

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
msgs = []
s.message.connect(lambda t, ms: msgs.append(t))
dialogs = []
w._link_hook = lambda d: dialogs.append(d)

check(s.import_files([A, B, C]) == 3, "three files imported")
s.place_media(A, 0.0)               # video + audio 0-8
s.place_media(C, 8.0)               # still 8-13
s.place_media(B, 13.0)              # 13-21
s.structure()
s.path = proj
w.save_project()
check(os.path.isfile(proj), "saved")
check(not s.offline, "nothing offline at first")

def wait_for_assets(*paths):
    # Windows does not allow a move while a relink thumbnail or audio reader is open.
    from PyQt6.QtTest import QTest
    for _ in range(500):
        if all(p in w.assets.thumbs and p in w.assets.waves for p in paths):
            return
        QTest.qWait(20)
    raise AssertionError(f"Media readers did not finish for {paths}")


# ---------------------------------------------------------------- moved / deleted while closed
wait_for_assets(A, B)
w.renderer.close_idle(-1)       # what the 2 s timer does after 10 s: no file stays locked
moved_dir = os.path.join(root, "elsewhere", "deep")
os.makedirs(moved_dir)
shutil.move(A, os.path.join(moved_dir, "clip_a.mp4"))
os.remove(C)
s.dirty = False
check(w.open_project(proj, confirm=False), "project opens")
pump(5)
check(s.offline == {A, C}, f"A and C are offline ({sorted(os.path.basename(p) for p in s.offline)})")
check(len(dialogs) == 1, "Link Media dialog opens by itself on open")
d = dialogs[-1]
rows = {d.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) for i in range(d.tree.topLevelItemCount())}
check(rows == {A, C}, "dialog lists both missing files")
check("2 media files are offline" in d.head.text(), "dialog says how many and why")
used = {d.tree.topLevelItem(i).text(0): d.tree.topLevelItem(i).text(2) for i in range(d.tree.topLevelItemCount())}
check(used.get("clip_a.mp4") == "2 clips" and used.get("still_c.png") == "1 clip", f"clip counts ({used})")
d.show()
pump()
d.grab().save(os.path.join(out, "o1_link_media.png"))
d.hide()
check(set(d.found) == {A}, "A found automatically under the project folder; C is gone")
check(d.b_found.isEnabled() and "(1)" in d.b_found.text(), "Relink Found (1) offered")

# Project panel: red, typed (offline), tooltip with the fix
pp = w.project_panel
pp.rebuild()
items = {it.data(0, ROLE_PATH): it for it in pp._all_tree_items() if it.data(0, ROLE_PATH)}
ia, ib = items[A], items[B]
check(ia.text(1) == "Video (offline)" and ib.text(1) == "Video", f"type column ({ia.text(1)}, {ib.text(1)})")
check(ia.foreground(0).color().name() != ib.foreground(0).color().name(), "offline row is red")
check("Link Media" in ia.toolTip(0) and A in ia.toolTip(0), "tooltip says where it was and how to fix it")
gi = next(pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).data(ROLE_PATH) == A)
check("MEDIA OFFLINE" in gi.text(), "Icon View card says MEDIA OFFLINE")
pp.tree.clearSelection()
ia.setSelected(True)
pp._no_exec_menu = True
pp._menu(QPoint(5, 5))
names = [a.text() for a in pp._last_menu.actions() if a.text()]
check(names[0] == "View" and names[1:3] == ["Link Media…", "Remove Missing Media…"] and names[-1] == "Properties…",
      f"right-click: View, then the fixes, Properties last ({names[:3]} … {names[-1:]})")

# timeline: red clips with the reason
cv = w.timeline
cv.zoom_fit()
pump()
img = cv.grab().toImage()
w.grab().save(os.path.join(out, "o1_window.png"))
ca = next(c for c in pr().clips if c.path == A and c.kind == "video")
cb = next(c for c in pr().clips if c.path == B and c.kind == "video")
def body_px(c):
    for tr, ty, h in cv.rows():
        if tr.id == c.track_id:
            r = cv.clip_rect(c, ty, h)
            return img.pixelColor(int(r.center().x()), int(r.y() + 5))   # name bar (body has thumbnails)
pa, pb = body_px(ca), body_px(cb)
check(pa.red() > 120 and pa.green() < 60, f"offline clip is red on the timeline ({pa.name()})")
check(not (pb.red() > 120 and pb.green() < 60), f"online clip keeps its colour ({pb.name()})")

# program monitor: Media Offline frame; online clip is not
_, arr = w.renderer.render(pr(), 2.0, 320, 180)
px = arr[150, 160]
check(px[2] > 150 and px[1] < 60 and px[0] < 60, f"Media Offline frame is red ({px[:3]})")
_, arr = w.renderer.render(pr(), 15.0, 320, 180)
px = arr[150, 160]
check(not (px[2] > 150 and px[1] < 60), "online clip renders its picture")
# audio: offline clip is silent (not in the mix, FFmpeg never sees the missing file)
aud = [c.path for c in fu.audible_clips(pr())]
check(A not in aud and B in aud, "offline audio left out of the mix")

# cannot add it to a sequence / open it
msgs.clear()
n0 = len(pr().clips)
check(s.place_media(A, 30.0) == [] and len(pr().clips) == n0, "place_media refuses offline media")
check(any("Media Offline" in m for m in msgs), "and says why")
md = QMimeData()
md.setData(MEDIA_MIME, A.encode("utf-8"))
ev = QDragMoveEvent(QPoint(400, 60), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
cv.dragMoveEvent(ev)
check(not ev.isAccepted() and cv._drop_hint is None, "drag over the timeline is refused")
md2 = QMimeData()
md2.setData(MEDIA_MIME, B.encode("utf-8"))
ev2 = QDragMoveEvent(QPoint(400, 60), Qt.DropAction.CopyAction, md2, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
cv.dragMoveEvent(ev2)
check(ev2.isAccepted(), "online media can still be dragged")
cv._drop_hint = None
w.open_in_source(A)
check(w.source.media is None or w.source.media.path != A, "offline media does not open in the Source Monitor")

# export warns
asked = []
made = []
orig_q = QMessageBox.question
QMessageBox.question = lambda *a, **k: (asked.append(a[2] if len(a) > 2 else ""), QMessageBox.StandardButton.No)[1]
orig_dlg = mw_mod.ExportDialog
mw_mod.ExportDialog = lambda *a, **k: made.append(1)
w.export_video()
check(asked and "Media Offline" in asked[0] and not made, "export asks first and stops on No")
QMessageBox.question = orig_q
mw_mod.ExportDialog = orig_dlg

# ---------------------------------------------------------------- Search Folder
A2 = os.path.join(moved_dir, "clip_a.mp4")
check(d.search(os.path.join(root, "elsewhere")) == 1, "Search Folder finds A in a subfolder")
check(s.offline == {C}, "A is online again")
check(all(c.path == A2 for c in pr().clips if c.kind in ("video", "audio") and c.start < 8), "clips point at the new file")
check(A2 in pr().media and A not in pr().media, "Project item moved to the new path")
check(not s.is_offline(A2), "not offline")
_, arr = w.renderer.render(pr(), 2.0, 320, 180)
px = arr[150, 160]
check(not (px[2] > 150 and px[1] < 60 and px[0] < 60), "relinked clip renders its picture again")
check(A2 in [c.path for c in fu.audible_clips(pr())], "and is heard again")
s.undo()
check(A in s.offline and A in pr().media and A2 not in pr().media, "undo: A offline again (no stray item)")
s.redo()
check(A not in s.offline and A2 in pr().media, "redo: relinked again")

# ---------------------------------------------------------------- Remove Missing (+ undo)
n_before = len(pr().clips)
n = d.remove_missing(confirm=False)
check(n == 1 and len(pr().clips) == n_before - 1, f"Remove Missing removes C and its clip ({n})")
check(C not in pr().media and not s.offline, "nothing offline left")
s.undo()
check(C in pr().media and C in s.offline and len(pr().clips) == n_before, "undo brings C and its clip back")
s.redo()

# ---------------------------------------------------------------- save / reopen keeps the new path
w.save_project()
s.dirty = False
dialogs.clear()
w.open_project(proj, confirm=False)
pump(3)
check(not dialogs and not s.offline, "reopened: no dialog, nothing offline")
check(A2 in pr().media, "relinked path saved")

# ---------------------------------------------------------------- found next to the project + Locate auto
os.makedirs(os.path.join(root, "moved here"))
B2 = os.path.join(root, "moved here", "clip_b.mp4")
wait_for_assets(A2, B)
w.renderer.close_idle(-1)
shutil.move(B, B2)
A3dir = os.path.normpath(os.path.join(scratch, "o1 other"))
shutil.rmtree(A3dir, ignore_errors=True)
os.makedirs(A3dir)
A3 = os.path.join(A3dir, "clip_a.mp4")
shutil.move(A2, A3)
s.dirty = False
w.open_project(proj, confirm=False)
pump(3)
d = dialogs[-1]
check(s.offline == {A2, B}, "A and B offline")
check(d.found.get(B) == os.path.normpath(B2), "B found next to the project automatically")
check("Found:" in "".join(d.tree.topLevelItem(i).text(3) for i in range(d.tree.topLevelItemCount())), "status shows it")
check(d.relink_found() == 1 and s.offline == {A2}, "Relink Found links B")
check(d.locate(A2, A3) and not s.offline, "Locate links A")
check(d.result() == 1 or not d.isVisible(), "dialog done when nothing is missing")

# Locate one: the others in the same folder follow
s.place_media(B2, 40.0)
s.structure()
w.save_project()
wait_for_assets(A3, B2)
w.renderer.close_idle(-1)
for p in (A3, B2):
    shutil.move(p, os.path.join(A3dir, "x_" + os.path.basename(p)))
os.makedirs(os.path.join(A3dir, "both"))
shutil.move(os.path.join(A3dir, "x_clip_a.mp4"), os.path.join(A3dir, "both", "clip_a.mp4"))
shutil.move(os.path.join(A3dir, "x_clip_b.mp4"), os.path.join(A3dir, "both", "clip_b.mp4"))
s.dirty = False
w.open_project(proj, confirm=False)
pump(3)
d = dialogs[-1]
check(len(s.offline) == 2, "both offline")
d.locate(A3, os.path.join(A3dir, "both", "clip_a.mp4"))
check(not s.offline, "locating A relinked B automatically (same folder)")

# ---------------------------------------------------------------- deleted / moved while open
Bnow = os.path.join(A3dir, "both", "clip_b.mp4")
pump()
wait_for_assets(Bnow)
w.renderer.close_idle(-1)
shutil.move(Bnow, Bnow + ".bak")
w.poll_offline()
check(Bnow in s.offline, "a file moved away while open goes offline")
check("Media Offline" in w.statusBar().currentMessage(), "status bar says so")
pp.rebuild()
it = next(i for i in pp._all_tree_items() if i.data(0, ROLE_PATH) == Bnow)
check(it.text(1).endswith("(offline)"), "Project panel follows")
shutil.move(Bnow + ".bak", Bnow)
media_missing(Bnow, fresh=True)
w.poll_offline()
check(not s.offline, "it comes back online when the file returns")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
