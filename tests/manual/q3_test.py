"""The Timeline panel's title names the open sequence, like Premiere's "Sequence 01" tab: "Timeline: <name>",
kept up to date on rename, new / switched / deleted sequence, undo, workspace change and project open; the
Window menu still says "Timeline".
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "q3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication, QMenu, QTabBar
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
QMenu.exec = lambda self, *a: None

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
d = w.docks["timeline"]
def title_is(name):
    return d.windowTitle() == f"Timeline: {name}" and d._label.text() == f"Timeline: {name}"

check(title_is(pr().seq_name), f"title names the sequence ({d.windowTitle()})")
first = pr().seq_id
s.rename_sequence(first, "Intro cut")
pump()
check(title_is("Intro cut"), "rename follows")
sid = s.new_sequence("Chương 2")
pump()
check(title_is("Chương 2"), "a new sequence (opened) follows")
s.switch_sequence(first)
pump()
check(title_is("Intro cut"), "switching sequences follows")
check(w.docks["program"].windowTitle() == "Program: Intro cut", "Program title agrees")
s.rename_sequence(first, "Final")
pump()
s.undo()
pump()
check(title_is("Intro cut"), "undo of a rename follows")
s.switch_sequence(sid)
s.delete_sequence(sid)
pump()
check(title_is(pr().seq_name) and pr().seq_name == "Intro cut", "deleting the open sequence follows")
wm = next(a.menu() for a in w.menuBar().actions() if a.text() == "&Window")
check("Timeline" in [a.text() for a in wm.actions()], "Window menu still says Timeline")
w.set_workspace("Color")
pump()
w.set_workspace("Editing")
pump()
check(title_is("Intro cut"), "kept through workspace changes")
w.docks["timeline"].setVisible(True)
tabbed = [b for b in w.findChildren(QTabBar) if b.parent() is w and b.isVisible()
          and any(b.tabText(i) == "Timeline: Intro cut" for i in range(b.count()))]
check(bool(tabbed) or d.titleBarWidget() is d._title_widget, "shown in its tab or its title bar")
path = os.path.join(out, "q3.hcproj")
s.path = path
w.save_project()
s.new_sequence("Other")
s.dirty = False
check(w.open_project(path, confirm=False), "reopens")
pump()
check(title_is("Intro cut"), f"opened project: title of its open sequence ({d.windowTitle()})")
w.grab().save(os.path.join(out, "q3_window.png"))

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
