"""Redesign phase 5 — Project panel like Premiere Pro 2021: nested bins (paths in Project.bins, old projects load),
New Bin / rename in place (List and Icon View; empty, taken, "/" and Esc), open a bin in place, path row and
Navigate Up, drag items / bins onto bins (List, Icon, Freeform, New Bin button) and files from Explorer into a bin,
one undo step per move, Clear Bin (asks; used media and sequences kept, files on disk untouched), selection and
scroll kept across rebuilds and view changes, type filter, Sort Icons, the panel's keys winning over the
Timeline's, drag to the Source Monitor, save / reopen, screenshots at 1366x768 and 1920x1080.
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "ui5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor import mainwindow as mwm
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels import project_panel as ppm
from editor.panels.project_panel import (MEDIA_MIME, PROJECT_MIME, ROLE_PATH, VIEW_FREE, VIEW_ICON, VIEW_LIST)

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def wait(cond, sec=20):
    t0 = time.time()
    while time.time() - t0 < sec and not cond():
        app.processEvents()
        time.sleep(0.03)
    return cond()

src = os.path.join(scratch, "sample.mp4")
med = os.path.join(out, "ui5_media")
os.makedirs(med, exist_ok=True)
wav = os.path.join(med, "Music Bed.wav")
png = os.path.join(med, "Logo.png")
b2 = os.path.join(med, "Broll.mp4")
if not os.path.exists(wav):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", wav], check=True)
if not os.path.exists(png):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=orange:size=320x180", "-frames:v", "1", png],
           check=True)
if not os.path.exists(b2):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", b2], check=True)

# ---------------- old projects: flat bins load; an old "A/B" bin gets its parent
q = Project.from_dict({**Project().to_dict(), "bins": ["Old", "A/B", "Old", " "]})
check(q.bins == ["Old", "A", "A/B"], f"old bin lists load, parents added ({q.bins})")

w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pp = w.project_panel
pr = lambda: s.project
s.import_files([src, wav, png, b2])
check(wait(lambda: len(pr().media) == 4), "four files imported")
keys = {os.path.basename(k): k for k in pr().media}
V, A, I, B = keys["sample.mp4"], keys["Music Bed.wav"], keys["Logo.png"], keys["Broll.mp4"]
s.commit()
pp.set_view(VIEW_LIST)
pump()

def tree_item(k):
    return next((it for it in pp._all_tree_items() if it.data(0, ROLE_PATH) == k), None)
def grid_item(view, k):
    return next((view.item(i) for i in range(view.count()) if view.item(i).data(ROLE_PATH) == k), None)

# ---------------- New Bin, rename in place
n0 = len(s.history.labels)
path = pp.new_bin(edit=False)
pump()
check(path == "Bin 1" and pr().bins == ["Bin 1"] and tree_item("bin:Bin 1") is not None, f"New Bin -> {path}")
check(s.history.labels[-1] == "Bin" and len(s.history.labels) == n0 + 1, f"one undo step ({s.history.labels[-1]})")
check(pp.selected_keys() == ["bin:Bin 1"], f"the new bin is selected ({pp.selected_keys()})")
check(pp.count.text() == "1 of 6 items selected", f"count counts bins ({pp.count.text()})")
s.undo()
pump()
check(pr().bins == [] and tree_item("bin:Bin 1") is None, "Undo removes the bin")
s.redo()
pump()
check(pr().bins == ["Bin 1"], "Redo brings it back")
pp.rename_item("bin:Bin 1")
pump()
check(pp.tree.state() == pp.tree.State.EditingState, "Rename edits the bin name in place")
ed = app.focusWidget()
check(isinstance(ed, QLineEdit), "an editor has the focus")
if isinstance(ed, QLineEdit):
    ed.setText("Should Not Stay")
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    pump()
check(pr().bins == ["Bin 1"] and pp.tree.state() != pp.tree.State.EditingState, "Esc cancels the rename")
check(pp.apply_rename("bin:Bin 1", "Footage") and pr().bins == ["Footage"], "rename the bin")
pump()
check(tree_item("bin:Footage") is not None and tree_item("bin:Footage").text(0) == "Footage", "row renamed")
s.new_bin("", "Audio")
pump()
for bad, why in (("", "empty"), ("Audio", "taken"), ("A/B", "slash"), ("   ", "blank")):
    check(not pp.apply_rename("bin:Footage", bad) and "Footage" in pr().bins, f"bin name refused: {why}")
pump()

# ---------------- moves: Move to Bin, one undo step for several items
pp._select_keys([V, B])
n0 = len(s.history.labels)
check(pp._move_to_bin(pp.selected_keys(), "Footage") == 2, "Move to Bin moves both")
pump()
check(s.item_bin(V) == "Footage" and s.item_bin(B) == "Footage" and len(s.history.labels) == n0 + 1,
      "one undo step for the move")
check(set(pp.selected_keys()) == {V, B}, f"selection kept after the move ({pp.selected_keys()})")
s.undo()
pump()
check(s.item_bin(V) == "" and s.item_bin(B) == "", "Undo puts both back")
s.redo()
pump()
check(s.item_bin(V) == "Footage", "Redo")

# nested: a bin in a bin; open in place, path row, Navigate Up
check(pp.open_bin("Footage") and pp.cur_bin == "Footage", "open the bin in place")
pump()
check(pp.up_btn.isVisibleTo(pp) and "Footage" in pp.bin_path.text(), "path row + Navigate Up")
check({it.data(0, ROLE_PATH) for it in pp._all_tree_items()} == {V, B}, "List View shows the bin's items")
sub = pp.new_bin(edit=False, name="B-Roll")
pump()
check(sub == "Footage/B-Roll" and s.item_bin("bin:" + sub) == "Footage", f"a bin inside the open bin ({sub})")
check(pp.drop_into_bin([B], sub) == 1 and s.item_bin(B) == "Footage/B-Roll", "into the nested bin")
pump()
check(tree_item(B) is not None and tree_item(B).parent() is tree_item("bin:" + sub), "nested row under its bin")
pp.go_up()
pump()
check(pp.cur_bin == "" and pp.selected_keys() == ["bin:Footage"] and not pp.up_btn.isVisibleTo(pp),
      "Navigate Up: back at the root, the bin selected")
# a bin never goes into itself or a bin inside it; a name taken there is refused too
check(s.move_to_bin([], ["Footage"], "Footage/B-Roll") == 0 and "Footage" in pr().bins, "not into itself")
s.new_bin("Audio", "B-Roll")
check(s.move_to_bin([], ["Footage/B-Roll"], "Audio") == 0, "name taken in the target")
s.undo()
pump()
# rename a parent: children and items follow, the List View keeps the bin open
pp._expanded.add("Footage")
check(pp.apply_rename("bin:Footage", "Shots") and {"Shots", "Shots/B-Roll"} <= set(pr().bins) and
      "Footage" not in pr().bins and
      s.item_bin(B) == "Shots/B-Roll" and s.item_bin(V) == "Shots", f"children follow a rename ({pr().bins})")
pump()
check("Shots" in pp._expanded and tree_item("bin:Shots").isExpanded(), "still expanded after the rename")

# ---------------- drag and drop inside the panel
def drop(view, md, pos):
    vp = view.viewport()
    e1 = QDragEnterEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, e1)
    e2 = QDragMoveEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, e2)
    hint = getattr(view, "_hint_key", None)
    e3 = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, e3)
    pump(30)
    return e2.isAccepted(), hint, e3.dropAction()

pp.rebuild()
pump()
md = pp.tree.mimeData([tree_item(A), tree_item(I)])
check(md.hasFormat(PROJECT_MIME) and md.hasFormat(MEDIA_MIME), "a drag carries the keys and the Timeline's data")
row = pp.tree.visualItemRect(tree_item("bin:Audio")).center()
n0 = len(s.history.labels)
ok, hint, act = drop(pp.tree, md, row)
check(ok and hint == "bin:Audio", f"List View: drag over a bin highlights it ({hint})")
check(act != Qt.DropAction.MoveAction, "never a Move action (the view would delete its rows)")
check(s.item_bin(A) == "Audio" and s.item_bin(I) == "Audio" and len(s.history.labels) == n0 + 1,
      "two items dropped on a bin: moved, one undo step")
check(len(pr().media) == 4, "nothing lost from the project")
# a bin dropped on itself: refused
md = pp.mime_for(["bin:Shots"])
ok, hint, _ = drop(pp.tree, md, pp.tree.visualItemRect(tree_item("bin:Shots")).center())
check(not ok and hint is None and "Shots" in pr().bins, "a bin cannot be dropped on itself")
lines = bytes(md.data(MEDIA_MIME)).decode().split("\n")
check(set(lines) == {V, B}, f"dragging a bin to the Timeline brings what is in it ({len(lines)} lines)")
# Explorer files dropped on a bin row: imported into that bin
s.remove_media([I])
pump()
pp.rebuild()
pump()
mdx = QMimeData()
mdx.setUrls([QUrl.fromLocalFile(png)])
ok, hint, _ = drop(pp.tree, mdx, pp.tree.visualItemRect(tree_item("bin:Audio")).center())
check(ok and wait(lambda: any(os.path.basename(k) == "Logo.png" for k in pr().media)), "Explorer drop imported")
I = next(k for k in pr().media if os.path.basename(k) == "Logo.png")
check(s.item_bin(I) == "Audio", f"…into the bin under the mouse ({s.item_bin(I)})")

# Icon View: drop on a bin card moves; on a clip card nothing happens
pp.set_view(VIEW_ICON)
pump()
s.move_to_bin([A], [], "")
pump()
ga, gb = grid_item(pp.grid, A), grid_item(pp.grid, "bin:Shots")
check(ga is not None and gb is not None, "Icon View: bins and items of the open bin")
ok, hint, _ = drop(pp.grid, pp.mime_for([A]), pp.grid.visualItemRect(gb).center())
check(ok and s.item_bin(A) == "Shots", "Icon View: dropped on a bin card")
gs = next(pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).data(ROLE_PATH).startswith("seq:"))
ok, hint, _ = drop(pp.grid, pp.mime_for(["bin:Audio"]), pp.grid.visualItemRect(gs).center())
check(not ok and "Audio" in pr().bins and s.item_bin("bin:Audio") == "", "on a clip card: no move")
# New Bin button: items dropped on it go into a new bin
md = pp.mime_for([I])
QApplication.sendEvent(pp.new_bin_btn, QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, md,
                                                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
e = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
QApplication.sendEvent(pp.new_bin_btn, e)
pump(30)
nb = s.item_bin(I)
check(nb not in ("", "Audio") and nb in pr().bins, f"dropped on New Bin: a new bin holds it ({nb})")
pump(20)
QTest.keyClick(app.focusWidget() or pp.grid, Qt.Key.Key_Escape)     # the new bin's name editor
pump()

# Icon View rename in place (the card's name editor)
pp.rename_item("bin:" + nb)
pump()
ed = app.focusWidget()
check(pp.grid.state() == pp.grid.State.EditingState and isinstance(ed, QLineEdit) and ed.text() == nb,
      "Icon View: the name is edited in place")
if isinstance(ed, QLineEdit):
    ed.setText("Graphics")
    QTest.keyClick(ed, Qt.Key.Key_Return)
    pump(30)
check("Graphics" in pr().bins and s.item_bin(I) == "Graphics", f"typed name applied ({pr().bins})")
pp.rename_item(V)
pump()
ed = app.focusWidget()
if isinstance(ed, QLineEdit):
    ed.setText("Interview")
    QTest.keyClick(ed, Qt.Key.Key_Return)
    pump(30)
check(pr().media[V].label == "Interview", "a clip renamed in Icon View")

# Freeform View: a card dropped on a bin card goes into it; elsewhere it just moves
pp.open_bin("")
pp.set_view(VIEW_FREE)
pump()
fa, fb = grid_item(pp.free, A), grid_item(pp.free, "bin:Audio")
if fa is None:
    s.move_to_bin([A], [], "")
    pump()
    fa, fb = grid_item(pp.free, A), grid_item(pp.free, "bin:Audio")
md = pp.free.mimeData([fa])
vp = pp.free.viewport()
pos = pp.free.visualItemRect(fb).center()
QApplication.sendEvent(vp, QDragEnterEvent(pos, Qt.DropAction.MoveAction, md, Qt.MouseButton.LeftButton,
                                           Qt.KeyboardModifier.NoModifier))
check(pp.free._onto_bin(QDropEvent(QPointF(pos), Qt.DropAction.MoveAction, md, Qt.MouseButton.LeftButton,
                                   Qt.KeyboardModifier.NoModifier)), "Freeform: a card over a bin card = into it")
pp.drop_into_bin([A], "Audio")
pump()
check(s.item_bin(A) == "Audio", "Freeform drop into a bin")

# ---------------- selection and scroll stay; views keep the selection
pp.set_view(VIEW_LIST)
pp.open_bin("")
pp._select_keys(["bin:Audio"])
pp.rebuild()
pump()
check(pp.selected_keys() == ["bin:Audio"], "selection kept across a rebuild")
pp.set_view(VIEW_ICON)
check(pp.selected_keys() == ["bin:Audio"], "and across a view change")
pp.set_view(VIEW_LIST)
for i in range(60):
    pr().subclips.append({"id": f"x{i}", "name": f"Take {i:02d}", "path": V, "in": 0.0, "out": 1.0, "bin": ""})
pp.rebuild()
pump()
sb = pp.tree.verticalScrollBar()
check(sb.maximum() > 0, "long list scrolls")
sb.setValue(sb.maximum() // 2)
v0 = sb.value()
pp._select_keys(["sub:x30"], scroll=False)
pp.rebuild()
pump()
check(sb.value() == v0 and pp.selected_keys() == ["sub:x30"], f"rebuild keeps the scroll position ({sb.value()} / {v0})")
pp._refresh_icon(V)
check(pp.selected_keys() == ["sub:x30"], "a thumbnail arriving keeps the selection")
pr().subclips = [x for x in pr().subclips if not x["id"].startswith("x")]
pp.rebuild()
pump()

# ---------------- search and filter look into every bin
pp.search.setText("broll")
pump()
it = tree_item(B)
check(it is not None and it.parent() is not None and it.parent().isExpanded(), "search finds a clip in a nested bin")
check(pp.count.text() == "1 item", f"count ({pp.count.text()})")
pp.search.clear()
pp.set_filter("audio")
pump()
shown = {k for k, _ in pp._view_items(pp.tree) if not k.startswith("bin:")}
check(shown == {A}, f"filter: audio only ({shown})")
check("Audio" in pp.search.placeholderText(), "the search box says what it filters")
m = pp._filter_menu()
check([a.text() for a in m.actions()][:3] == ["All Items", "Video", "Audio"] and
      next(a for a in m.actions() if a.text() == "Audio").isChecked(), "filter menu on the magnifier")
pp.set_filter("all")
pump()

# ---------------- Sort Icons
pp.set_view(VIEW_ICON)
pp.open_bin("Shots")
pump()
pp.set_icon_sort("name")
pump()
names = [pp.grid.item(i).data(ppm.ROLE_NAME) for i in range(pp.grid.count())]
check(names[0] == "B-Roll" and names[1:] == sorted(names[1:], key=str.lower), f"bins first, then by name ({names})")
check(pp.sort_btn.isEnabled(), "Sort Icons in Icon View")
pp.set_icon_sort("user")
pp.set_view(VIEW_LIST)
check(not pp.sort_btn.isEnabled(), "not in List View")
pp.open_bin("")
pump()

# ---------------- keys: the panel's own keys win over the Timeline's
s.place_media(V, 0.0)
s.commit()
pump()
s.set_playhead(1.0)
pp.tree.setFocus()
pp._select_keys(["bin:Audio"])
pump()
QTest.keyClick(pp.tree, Qt.Key.Key_Down)
pump()
check(abs(s.playhead - 1.0) < 1e-6, f"Down moves the selection, not the playhead ({s.playhead})")
cur = pp.tree.currentItem()
check(cur is not None and cur.data(0, ROLE_PATH) != "bin:Audio", "…to the next row")
sel_before = list(s.selected)
QTest.keyClick(pp.tree, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
pump()
check(len(pp.selected_keys()) >= 5 and s.selected == sel_before, "Ctrl+A selects the panel's items, not clips")
pp._select_keys(["bin:Audio"])
QTest.keyClick(pp.tree, Qt.Key.Key_F2)
pump()
check(pp.tree.state() == pp.tree.State.EditingState, "F2 renames")
QTest.keyClick(app.focusWidget(), Qt.Key.Key_Escape)
pump()
pp.tree.setFocus()
QTest.keyClick(pp.tree, Qt.Key.Key_Return)
pump()
check(pp.tree.state() == pp.tree.State.EditingState, "Enter renames too")
QTest.keyClick(app.focusWidget(), Qt.Key.Key_Escape)
pump()
pp.tree.setFocus()
QTest.keyClick(pp.tree, Qt.Key.Key_Backslash, Qt.KeyboardModifier.ShiftModifier)
pump()
check(pp.stack.currentIndex() == VIEW_ICON and pp.view_buttons.button(VIEW_ICON).isChecked(), "Shift+\\ toggles views")
t0 = pp.thumb_size.value()
QTest.keyClick(pp.grid, Qt.Key.Key_BracketRight, Qt.KeyboardModifier.ShiftModifier)
check(pp.thumb_size.value() > t0, "Shift+] larger thumbnails")
QTest.keyClick(pp.grid, Qt.Key.Key_BracketLeft, Qt.KeyboardModifier.ShiftModifier)
check(pp.thumb_size.value() == t0, "Shift+[ smaller")
QTest.keyClick(pp.grid, Qt.Key.Key_H, Qt.KeyboardModifier.ShiftModifier)
check(not pp.hover_scrub, "Shift+H turns hover scrub off")
g = grid_item(pp.grid, V) or grid_item(pp.grid, "bin:Shots")
pp._scrub(pp.grid, grid_item(pp.grid, "bin:Shots"), 0.5)
check(pp._scrubbing is None, "no scrubbing while off")
QTest.keyClick(pp.grid, Qt.Key.Key_H, Qt.KeyboardModifier.ShiftModifier)
check(pp.hover_scrub, "Shift+H on again")
QTest.keyClick(pp.grid, Qt.Key.Key_PageUp, Qt.KeyboardModifier.ControlModifier)
check(pp.stack.currentIndex() == VIEW_LIST, "Ctrl+Page Up = List View")
QTest.keyClick(pp.tree, Qt.Key.Key_PageDown, Qt.KeyboardModifier.ControlModifier)
check(pp.stack.currentIndex() == VIEW_ICON, "Ctrl+Page Down = Icon View")
pp.set_view(VIEW_LIST)
# typing in the search box never reaches the panel's or the Timeline's keys
nclips = len(pr().clips)
s.select([c.id for c in pr().clips])
pp.search.setFocus()
pump()
QTest.keyClicks(pp.search, "x ")
QTest.keyClick(pp.search, Qt.Key.Key_Delete)
QTest.keyClick(pp.search, Qt.Key.Key_Backspace)
QTest.keyClick(pp.search, Qt.Key.Key_Backspace)
pump()
check(len(pr().clips) == nclips and len(pr().media) == 4 and pp.search.text() == "", "search box keeps its keys")
s.select([])
pp.search.clear()
QTest.keyClick(pp, Qt.Key.Key_Slash, Qt.KeyboardModifier.ControlModifier)
pump()
check(any(b.startswith("Bin ") for b in pr().bins), f"Ctrl+/ New Bin ({pr().bins})")
QTest.keyClick(app.focusWidget(), Qt.Key.Key_Escape)
pump()

# ---------------- context menus
pp._no_exec_menu = True
pp.sender = lambda: pp.tree
pp._select_keys(["bin:Shots"])
pp._menu(QPoint(5, 5))
names = [a.text() for a in pp._last_menu.actions() if a.text()]
check(names[0] == "View" and {"Open Bin", "Rename (F2)", "Move to Bin", "New Bin", "Clear (Delete)"} <= set(names),
      f"bin menu ({names})")
mv = next(a for a in pp._last_menu.actions() if a.text() == "Move to Bin").menu()
targets = [a.text() for a in mv.actions()]
check("Shots" not in targets and "Shots › B-Roll" not in targets and "(Root)" in targets,
      f"Move to Bin leaves out the bin and its children ({targets})")
pp._select_keys([V])
pp._menu(QPoint(5, 5))
names = [a.text() for a in pp._last_menu.actions() if a.text()]
check("New Bin from Selection" in names and names.index("Rename (F2)") < names.index("New Item"),
      f"item menu ({names})")
pp.open_bin("Shots")
pp._menu(QPoint(5, 400))
check("Navigate Up" in [a.text() for a in pp._last_menu.actions()], "Navigate Up in the menu inside a bin")
pp.open_bin("")

# ---------------- import into the open bin; double-click a bin card
pp.open_bin("Graphics")
tmp = os.path.join(med, "Logo2.png")
if not os.path.exists(tmp):
    import shutil
    shutil.copy(png, tmp)
_dlg = mwm.QFileDialog.getOpenFileNames
mwm.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([tmp], ""))
w.import_dialog()
mwm.QFileDialog.getOpenFileNames = _dlg
pump()
L2 = next((k for k in pr().media if os.path.basename(k) == "Logo2.png"), None)
check(L2 is not None and s.item_bin(L2) == "Graphics", "Import Media goes into the open bin")
pp.open_bin("")
pp.set_view(VIEW_ICON)
pump()
pp.grid.itemDoubleClicked.emit(grid_item(pp.grid, "bin:Graphics"))
pump()
check(pp.cur_bin == "" and w.bin_panels[-1].cur_bin == "Graphics", "double-click opens an independent bin")
w.bin_panels[-1].bin_dock.hide()
w.show_panel("project")
pp.open_bin("")
pp.set_view(VIEW_LIST)

# ---------------- drag a clip onto the Source Monitor
md = pp.mime_for([B])
e = QDragEnterEvent(QPoint(30, 30), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
QApplication.sendEvent(w.source, e)
check(e.isAccepted(), "Source Monitor accepts a Project item")
QApplication.sendEvent(w.source, QDropEvent(QPointF(30, 30), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                                            Qt.KeyboardModifier.NoModifier))
check(wait(lambda: w.source.media is not None and w.source.media.path == B, 5), "…and opens it")

# ---------------- Clear Bin: asks, keeps what is used, never touches files
s.move_to_bin(["seq:" + pr().seq_id, I], [], "Shots/B-Roll")
pump()
asked = []
pp._confirm_hook = lambda t, txt: (asked.append(txt), True)[1]
pp._select_keys(["bin:Shots"])
n0 = len(s.history.labels)
media0 = set(pr().media)
pp.remove_selected()
pump()
check(asked and "Files on disk are not deleted" in asked[0] and "Sequences" in asked[0], "Clear Bin asks first")
check("Shots" not in pr().bins and "Shots/B-Roll" not in pr().bins, "bin and its sub-bin gone")
check(V in pr().media and s.item_bin(V) == "" and s.item_bin("seq:" + pr().seq_id) == "",
      "used media and the sequence kept, moved up")
check(B not in pr().media and I not in pr().media and os.path.exists(b2) and os.path.exists(png),
      "unused items removed from the project, files still on disk")
check(len(s.history.labels) == n0 + 1, "one undo step")
s.undo()
pump()
check({"Shots", "Shots/B-Roll"} <= set(pr().bins) and set(pr().media) == media0 and s.item_bin(B) == "Shots/B-Roll",
      "Undo brings the bins and items back")
asked.clear()
pp.new_bin(edit=False, name="Empty")
pp._select_keys(["bin:Empty"])
pp.remove_selected()
pump()
check(not asked and "Empty" not in pr().bins, "an empty bin goes without asking")

# ---------------- save / reopen
pr().freeform["bin:Shots"] = [10, 20]
proj = os.path.join(out, "ui5_bins.hcproj")
s.path = proj
check(w.save_project(), "saved")
bins0 = list(pr().bins)
check(w.open_project(proj, confirm=False), "reopened")
pump()
check(pr().bins == bins0 and s.item_bin(B) == "Shots/B-Roll" and pr().freeform.get("bin:Shots") == [10, 20],
      f"bins, item bins and Freeform places survive ({pr().bins})")

# ---------------- screenshots (narrow and wide)
s.path = None
for size in ((1366, 768), (1920, 1080)):
    w.resize(*size)
    pump(30)
    for view, nm in ((VIEW_LIST, "list"), (VIEW_ICON, "icon")):
        pp.set_view(view)
        pp._expanded |= {"Shots", "Audio"}
        pp.rebuild()
        pump(30)
        pp.grab().save(os.path.join(out, f"ui5_project_{nm}_{size[0]}.png"))
    w.grab().save(os.path.join(out, f"ui5_window_{size[0]}.png"))
pp.open_bin("Shots")
pp.set_view(VIEW_ICON)
pump(30)
pp.grab().save(os.path.join(out, "ui5_project_in_bin.png"))
check(pp.width() > 200, f"panel size {pp.width()}x{pp.height()}")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
