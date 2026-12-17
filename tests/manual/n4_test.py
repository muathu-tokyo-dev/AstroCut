"""Markers on the ruler (dialog: name / color / duration / comments, M on a marker opens it, right-click menu,
double-click), Project panel (List View default, label stripes, right-click New Item / View / New Sequence
From Clip / Rename), sequences (no "+" tab button, in-place tab rename, the first clip conforms an untouched
sequence). argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "n4_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import MARKER_COLORS
from editor.panels.project_panel import LABEL_COLORS, ROLE_PATH, VIEW_ICON, VIEW_LIST
from editor.recent import settings

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def acts(menu, prefix=""):
    out = {}
    for a in menu.actions():
        if a.menu() is not None:
            out.update(acts(a.menu(), prefix + a.text() + "/"))
        elif a.text():
            out[prefix + a.text()] = a
    return out

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s, cv, tp, pp = w.s, w.timeline, w.timeline_panel, w.project_panel
pr = lambda: s.project

# ================= sequences: first clip conforms an untouched sequence
check(pr().width == 1920 and pr().seq_name == "Sequence 01", "new project: Sequence 01, 1920 wide")
check(not any(isinstance(b, QToolButton) and b.toolTip() == "New Sequence"
              for b in tp.findChildren(QToolButton)), "no '+' button next to the sequence tabs")
w.insert_paths([src], "overwrite")
pump()
check((pr().width, pr().height, pr().fps) == (1280, 720, 30) and pr().seq_name == "sample",
      f"first clip sets size / rate / name ({pr().width}x{pr().height}@{pr().fps} {pr().seq_name})")
check(tp.seq_tabs.tabText(tp.seq_tabs.currentIndex()) == "sample", "tab shows the clip name")
check(len(pr().clips) == 2, "clip placed")
s.undo()
s.undo()
check(pr().seq_name == "Sequence 01" and pr().width == 1920 and not pr().clips, "undo: back to the untouched sequence")
s.redo()
s.redo()
B = s.new_sequence("Custom", 640, 360, 25)
s.place_media(src, 0.0, None)
s.structure()
check(pr().width == 640, "Session.place_media alone never conforms")
s.undo()
check(not pr().clips, "back to empty Custom")
w.insert_paths([src], "overwrite")
check(pr().width == 640 and pr().seq_name == "Custom", "a renamed sequence is not conformed")
A = s.project.sequence_ids()[0]
s.switch_sequence(A)
pump()

# ================= tab rename in place
i = tp.seq_tabs.currentIndex()
tp.start_tab_rename(i)
ed = tp.tab_edit
check(ed is not None and ed.isVisible() and ed.text() == "sample", "F2 / click: line edit over the tab")
ed.setText("Main Cut")
QApplication.sendEvent(ed, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
pump()
check(pr().seq_name == "Main Cut" and tp.tab_edit is None, "Enter renames")
tp.start_tab_rename(tp.seq_tabs.currentIndex())
tp.tab_edit.setText("Nope")
QApplication.sendEvent(tp.tab_edit, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
pump()
check(pr().seq_name == "Main Cut", "Esc cancels")
tp.seq_tabs.tabBarClicked.emit(tp.seq_tabs.currentIndex())
pump()
check(tp.tab_edit is not None, "clicking the open tab starts renaming")
tp._tab_renamed(None, "", False)
f2 = [sc for sc in tp.findChildren(__import__("PyQt6.QtGui", fromlist=["QShortcut"]).QShortcut)
      if sc.key().toString() == "F2"]
check(len(f2) == 1, "F2 shortcut on the timeline")

# ================= markers
s.set_playhead(1.0)
w.add_or_edit_marker()
check(len(pr().markers) == 1, "M adds a marker")
mk = pr().markers[0]
y = cv.ruler_y() + 18
check(cv.marker_at(QPointF(cv.x_of(1.0) + 3, y)) is mk and cv.marker_at(QPointF(cv.x_of(1.0) + 30, y)) is None,
      "marker_at finds the marker under the mouse")
calls = []
def fill(dlg):
    calls.append(dlg)
    dlg.name.setText("Intro")
    dlg.color.setCurrentIndex(list(MARKER_COLORS).index("Red"))
    dlg.dur.setText("00:00:01:00")
    dlg.comment.setPlainText("first line\nsecond")
    return True
cv._dialog_hook = fill
n = len(s.history.labels)
w.add_or_edit_marker()                  # M again on the same spot opens it
check(len(calls) == 1 and len(pr().markers) == 1, "M on a marker opens the Marker dialog")
mk = pr().markers[0]
check((mk["name"], mk["color"], mk["dur"], mk["comment"]) == ("Intro", MARKER_COLORS["Red"], 1.0, "first line\nsecond"),
      f"name / color / duration / comments saved ({mk})")
check(len(s.history.labels) == n + 1, "one undo step")
s.undo()
check(pr().markers[0]["name"] != "Intro", "undo")
s.redo()
cv._dialog_hook = lambda dlg: (calls.append(dlg), dlg.name.setText("Changed"), False)[-1]
cv.edit_marker(pr().markers[0])
check(pr().markers[0]["name"] == "Intro", "Cancel keeps the marker")
cv._dialog_hook = lambda dlg: (calls.append(dlg), True)[-1]
x = cv.x_of(1.0)
k = len(calls)
QApplication.sendEvent(cv, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(x, y), QPointF(x, y),
                                      Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
check(len(calls) == k + 1, "double-click a marker on the ruler opens it")
menu = cv.marker_menu(pr().markers[0])
a = acts(menu)
check({"Edit Marker…", "Marker Color/Blue", "Clear Marker"} <= set(a), f"marker menu ({sorted(a)})")
check(a["Marker Color/Red"].isChecked(), "current color checked")
a["Marker Color/Blue"].trigger()
check(pr().markers[0]["color"] == MARKER_COLORS["Blue"], "menu changes the color")
img = cv.grab().toImage()
px = img.pixelColor(int(x), int(cv.ruler_y() + 16))
check(abs(px.blue() - QColor(MARKER_COLORS["Blue"]).blue()) < 30 and px.blue() > px.red() + 40, f"drawn blue ({px.name()})")
acts(cv.marker_menu(pr().markers[0]))["Clear Marker"].trigger()
check(not pr().markers, "Clear Marker")
check(any(a_.text() == "Edit Marker…" for a_ in w.findChildren(__import__("PyQt6.QtGui", fromlist=["QAction"]).QAction)),
      "Marker menu has Edit Marker…")

# ================= Project panel
check(pp.stack.currentIndex() == VIEW_LIST, "Project panel opens in List View")
pp.set_view(VIEW_ICON)
check(int(settings().value("project_view")) == VIEW_ICON, "view choice kept")
pp.set_view(VIEW_LIST)
pump()
pp.rebuild()
pump()
rows = {}
for it in pp._all_tree_items():
    rows[it.text(1).split(" (")[0]] = it
check("Video" in rows and "Sequence" in rows, f"rows ({sorted(rows)})")
img = pp.tree.viewport().grab().toImage()
for kind in ("Video", "Sequence"):
    r = pp.tree.visualItemRect(rows[kind])
    px = img.pixelColor(1, r.center().y())
    want = QColor(LABEL_COLORS[kind])
    check(abs(px.red() - want.red()) < 20 and abs(px.green() - want.green()) < 20 and abs(px.blue() - want.blue()) < 20,
          f"{kind} label stripe {px.name()} ~ {want.name()}")
check(LABEL_COLORS["Video"] != LABEL_COLORS["Sequence"] != LABEL_COLORS["Audio"], "types differ in color")

pp._no_exec_menu = True
pp.tree.clearSelection()
pp.sender = lambda: pp.tree
pp._menu(QPointF(5, 400).toPoint())
a = acts(pp._last_menu)
want = {"New Item/Sequence…", "New Item/Color Matte…", "New Item/Adjustment Layer…", "New Item/Bars and Tone…",
        "New Item/Black Video…", "New Item/Transparent Video…", "New Item/Universal Counting Leader…",
        "New Bin", "Import Media… (Ctrl+I)",
        "View/List", "View/Icon", "View/Freeform"}
check(want <= set(a), f"empty-area menu: {sorted(set(a))}")
check(a["View/List"].isChecked(), "current view checked")
nm0, ns0 = len(pr().clips), len(pr().synthetics)
_ns = w.new_synthetic
w.new_synthetic = lambda t, **k: _ns(t, values={}, color="#ff0000")     # (the dialogs: o2_test)
a["New Item/Color Matte…"].trigger()
pump()
w.new_synthetic = _ns
check(len(pr().clips) == nm0 and len(pr().synthetics) == ns0 + 1,
      "New Item > Color Matte… from the right-click menu goes to the Project panel, not the timeline")
rows = {it.text(1).split(" (")[0]: it for it in pp._all_tree_items()}     # the list was rebuilt
check("Color Matte" in rows, "the new Color Matte is listed")
pp.tree.setCurrentItem(rows["Video"])
rows["Video"].setSelected(True)
pp._menu(QPointF(5, 5).toPoint())
a = acts(pp._last_menu)
check({"Insert at Playhead", "New Sequence From Clip", "Rename (F2)", "New Item/Sequence…"} <= set(a),
      f"clip menu: {sorted(a)}")
nseq = len(pr().sequence_ids())
a["New Sequence From Clip"].trigger()
pump()
check(len(pr().sequence_ids()) == nseq + 1 and pr().seq_name == "sample" and (pr().width, pr().fps) == (1280, 30)
      and len(pr().clips) == 2, f"New Sequence From Clip ({pr().seq_name})")
pp.rebuild()
seq_it = next(it for it in pp._all_tree_items() if it.text(0) == "sample")
pp.rename_item(seq_it.data(0, ROLE_PATH))
pump()
check(pp.tree.isPersistentEditorOpen(seq_it, 0) or pp.tree.state() == pp.tree.State.EditingState,
      "Rename edits the name in place")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
