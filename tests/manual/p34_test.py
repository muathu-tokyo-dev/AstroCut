"""P-34 Editing layout like Premiere Pro 2021 and panels on several screens. argv: app_dir scratch_dir
Panel groups too narrow for their tabs get Premiere's ">>" menu, every tab a tooltip with its full name, the wheel
over the tabs steps through the panels. Workspace changes stay with the workspace (switching, quitting and
reopening) until Window > Workspace > Reset to Saved Layout (Alt+Shift+0). A screen unplugged or changed brings
floating panels and the window back where they can be seen. Screen sizes 1366x768 and 1920x1080 at 100 / 125 /
150 %: the menus, workspace bar, monitors' transport (or its >> menu) and the timeline stay reachable."""
import os
import subprocess
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
ini = str(out / f"p34-{os.getpid()}.ini")


def screens_config(screens, tag):
    """Qt's offscreen platform with virtual screens (name, x, y, width, height, scale), sized in the logical pixels
    Windows' display scaling gives Qt (1366x768 at 150 % = 911x512; the offscreen dpr is not applied the same way
    on every screen, so it is not used). The path goes without its drive letter: the platform string splits at ':'."""
    import json
    cfg = out / f"screens-{os.getpid()}-{tag}.json"
    cfg.write_text(json.dumps({"windowFrameMargins": False, "screens": [
        {"name": n, "x": round(x), "y": y, "width": round(w / d), "height": round(h / d), "logicalDpi": 96,
         "logicalBaseDpi": 96, "dpr": 1.0} for n, x, y, w, h, d in screens]}))
    path = str(cfg.resolve()).replace("\\", "/")
    if len(path) > 1 and path[1] == ":":
        if path[0].lower() != os.getcwd()[0].lower():
            return "offscreen"
        path = path[2:]
    return "offscreen:configfile=" + path


CHILD = len(sys.argv) > 3 and sys.argv[3] == "child"
if CHILD:
    W, H, sc = int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6])
    plat = screens_config([("Laptop", 0, 0, W, H, sc)], f"{W}-{sc}")
else:
    plat = screens_config([("Main", 0, 0, 1920, 1080, 1.0), ("Side", 1920, 0, 1366, 768, 1.5)], "two")
os.environ.update(QT_QPA_PLATFORM=plat, QT_QPA_FONTDIR=r"C:\Windows\Fonts", ASTROCUT_SETTINGS=ini)
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDockWidget, QPushButton, QTabBar, QToolBar, QToolButton
from editor.mainwindow import MainWindow
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def pump(ms=60):
    QTest.qWait(ms)
    for _ in range(10):
        app.processEvents()


def inside(widget, window):
    """Shown, not covered by its parents' edges, and within the window."""
    if not widget.isVisible() or widget.visibleRegion().isEmpty():
        return False
    r = widget.rect().translated(widget.mapTo(window, QPoint(0, 0)))
    return window.rect().contains(r)


def reachable(w):
    """What has to stay usable on a small screen, as a list of the names of what is not."""
    bad = []
    if not inside(w.menuBar(), w):
        bad.append("menu bar")
    for name, b in w.ws_buttons.items():
        if not inside(b, w):
            # the toolbar's own >> holds what does not fit
            tb = next((t for t in w.findChildren(QToolBar) if t.objectName() == "WorkspaceTools"), None)
            ext = tb.findChild(QToolButton, "qt_toolbar_ext_button") if tb else None
            if not (ext and ext.isVisible()):
                bad.append("workspace " + name)
    for b in (w.quick_export_button, w.monitor_mute, w.program.btn_fullscreen):
        if not inside(b, w):
            bad.append(b.toolTip())
    for mon in (w.program, w.source):
        t = mon.transport
        if mon.isVisible() and not mon.visibleRegion().isEmpty():
            for k, b in t.buttons.items():
                if k in t.order and not inside(b, w) and not (k in t.hidden_keys and inside(t.more, w)):
                    bad.append(f"{t.key} {k}")
    tl = w.docks["timeline"]
    if tl.visibleRegion().isEmpty() or tl.height() < 120:
        bad.append(f"timeline ({tl.height()} px)")
    return bad


if CHILD:
    # one screen of that size at that scale (Windows' display scaling), the window filling it less a task bar
    scr = app.primaryScreen().availableGeometry()
    w = MainWindow()
    w.resize(scr.width(), scr.height() - round(40 / sc))
    w.move(scr.topLeft())
    w.show()
    pump(150)
    bad = reachable(w)
    print("UNREACHABLE", bad)
    print("WINDOW", w.width(), w.height(), "MIN", w.minimumSizeHint().width(), w.minimumSizeHint().height())
    sys.exit(1 if bad or not scr.contains(w.frameGeometry()) else 0)

w = MainWindow()
w.resize(1024, 601)
w.show()
pump(150)
D = w.docks
source, program, fx = (D[k] for k in ("source", "program", "effects"))
widths = [d.width() for d in (source, program, fx)]
check(w.width() == 1024 and w.height() == 601 and not reachable(w), "compact Editing controls reachable")
check(source.geometry().right() < program.x() and program.geometry().right() < fx.x()
      and inside(fx, w) and inside(w.effects.search, w)
      and all(abs(px / w.width() - ratio) < .035 for px, ratio in zip(widths, (.40, .41, .19))),
      f"Editing widths at 1024x601: {widths}")
check(abs(D["timeline"].y() - 400) <= 18, f"Editing divider near 400: {D['timeline'].y()}")
buttons = sorted(w._ws_bar.findChildren(QPushButton), key=lambda b: b.x())
check([b.text() for b in buttons] == ["Import", "Edit", "Color", "Export"]
      and all(b.objectName() == "WsButton" for b in buttons)
      and all(inside(b, w) for b in buttons[:4]) and buttons[3].geometry().right() < w.width() // 2
      and w.ws_buttons["Editing"].isChecked(), "primary actions grouped on the left")
w.resizeDocks([program, fx], [widths[1] - 50, widths[2] + 50], Qt.Orientation.Horizontal)
pump(120)
check(fx.width() > widths[2] + 25 and program.width() < widths[1], "Effects splitter resizes Program")
w.resize(1366, 728)
w.set_workspace("Editing", reset=True)
pump(150)

# ---------------------------------------------------------------- tabs: tooltips, >> menu, wheel
check(w.settings.value("workspace", "Editing") == "Editing" and set(w.tabifiedDockWidgets(D["source"])) >=
      {D["effect_controls"], D["mixer"]}, "Editing: Source grouped with Effect Controls and Audio Track Mixer")
check(D["program"].x() > D["source"].x() and D["timeline"].x() > D["project"].x()
      and D["project"].y() > D["source"].y(), "Editing: Source left, Program right, Project and Timeline below")


def group_bar(dock):
    for bar in w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
        if bar.isVisible() and any(bar.tabText(i) == dock.windowTitle() for i in range(bar.count())):
            return bar
    return None


def move_into(first, second):
    """Drag a panel into another group (Qt's tabify does nothing to a panel that is in a group already)."""
    w.removeDockWidget(second)
    w.addDockWidget(w.dockWidgetArea(first), second)
    w.tabifyDockWidget(first, second)
    second.show()


check(len(app.screens()) == 2 and app.screens()[1].availableGeometry().width() == 911, "two screens: 1920x1080 and 1366x768 at 150 %")
for k in ("history", "info"):
    move_into(D["source"], D[k])
D["source"].raise_()
w.resizeDocks([D["source"], D["program"]], [260, 1100], Qt.Orientation.Horizontal)
pump(120)
bar = group_bar(D["source"])
check(bar is not None and bar.sizeHint().width() > bar.width(), f"Source group narrower than its tabs ({bar and bar.width()} < {bar and bar.sizeHint().width()}, {bar and bar.count()} tabs, dock {D['source'].width()})")
check(bar is not None and all(bar.tabToolTip(i) == bar.tabText(i) for i in range(bar.count())),
      "every panel tab has its full name as a tooltip")
more = bar.findChild(QToolButton, "DockTabOverflow") if bar else None
check(more is not None and more.isVisible() and more.text() == "\u00bb" and more.geometry().right() <= bar.width(),
      "a >> button at the end of the crowded tabs")
arrows = [b for b in bar.findChildren(QToolButton) if b.objectName() in ("ScrollLeftButton", "ScrollRightButton")]
check(all(b.width() <= 2 for b in arrows) and bar.minimumSizeHint().width() < 200,
      "the >> replaces the scroll arrows; the group can still be narrow")
menu = more.menu()
w.chrome.fill_overflow(bar, menu)
names = [a.text() for a in menu.actions()]
check(names == [bar.tabText(i) for i in range(bar.count())] and sum(a.isChecked() for a in menu.actions()) == 1,
      f">> lists every panel of the group, the front one checked ({names})")
last = names[-1]
next(a for a in menu.actions() if a.text() == last).trigger()
pump()
front = next(d for d in D.values() if d.windowTitle() == last)
check(bar.tabText(bar.currentIndex()) == last and not front.visibleRegion().isEmpty()
      and bar.tabRect(bar.currentIndex()).right() <= more.x(), "choosing a hidden panel brings it to the front, clear of the >>")
check(w.focused_panel() is front if hasattr(w, "focused_panel") else True, "…and gives it the focus")
i0 = bar.currentIndex()
pos = QPointF(bar.tabRect(0).center())
ev = QWheelEvent(pos, QPointF(bar.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, 120),
                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
QApplication.sendEvent(bar, ev)
pump()
check(bar.currentIndex() != i0, "the wheel over the tabs steps through the panels")
w.resizeDocks([D["source"], D["program"], D["effects"]], [720, 456, 180], Qt.Orientation.Horizontal)
pump(120)
check(bar.sizeHint().width() <= bar.width() + 1 and not more.isVisible(), "wide enough: no >>")

# ---------------------------------------------------------------- Reset to Saved Layout keeps Premiere's meaning
acts = {a.text(): a for a in w.findChildren(type(w.menuBar().actions()[0]))}
reset = acts.get("Reset to Saved Layout")
check(reset is not None and reset.shortcut().toString() == "Alt+Shift+0", "Window > Workspace > Reset to Saved Layout (Alt+Shift+0)")
w.resizeDocks([D["project"], D["timeline"]], [700, 666], Qt.Orientation.Horizontal)
move_into(D["program"], D["effects"])
pump(150)
changed = D["project"].width()
check(D["effects"] in w.tabifiedDockWidgets(D["program"]), "a panel moved into the Program group")
w.set_workspace("Color")
pump(150)
w.set_workspace("Editing")
pump(200)
check(D["effects"] not in w.tabifiedDockWidgets(D["program"]),
      "switching away and back lays the workspace out from its saved layout (the bottom row stays put, t1)")
move_into(D["program"], D["effects"])
pump(150)
reset.trigger()
pump(200)
check(not w.tabifiedDockWidgets(D["effects"]) and inside(D["effects"], w)
      and D["effects"].x() > D["program"].geometry().right(),
      "Reset to Saved Layout restores the independent Effects dock")

# ---------------------------------------------------------------- quit and reopen: same groups and proportions
move_into(D["program"], D["markers"])
w.resizeDocks([D["source"], D["program"]], [520, 846], Qt.Orientation.Horizontal)
pump(150)
ratio = D["source"].width() / w.width()
groups = {k: {x.objectName() for x in w.tabifiedDockWidgets(d)} for k, d in D.items() if d.isVisible()}
w.s.dirty = False
w.move(40, 30)
w.close()
pump(150)
w2 = MainWindow()
w2.show()
pump(250)
D2 = w2.docks
groups2 = {k: {x.objectName() for x in w2.tabifiedDockWidgets(d)} for k, d in D2.items() if d.isVisible()}
check(w2.size() == w.size(), f"reopened at the same size ({w2.size().width()}x{w2.size().height()})")
check(groups2 == groups, f"reopened with the same panel groups ({ {k: (groups.get(k), groups2.get(k)) for k in set(groups) | set(groups2) if groups.get(k) != groups2.get(k)} })")
check(abs(D2["source"].width() / w2.width() - ratio) < 0.03, f"…and proportions ({ratio:.3f} -> {D2['source'].width() / w2.width():.3f})")

# ---------------------------------------------------------------- screens unplugged / changed
dock = D2["graphics"]
dock.show()
dock.setFloating(True)
dock.resize(5000, 4000)
dock.move(50000, 50000)
pump()
app.screenRemoved.emit(app.primaryScreen())
pump(500)
scr = app.primaryScreen().availableGeometry()
check(dock.frameGeometry().intersects(scr) and dock.height() <= scr.height(),
      "a screen unplugged: a floating panel comes back, fitted to the screen")
dock.move(-9000, 200)
pump()
app.primaryScreen().availableGeometryChanged.emit(scr)
pump(500)
check(dock.frameGeometry().intersects(scr), "a screen's area changed: the same")
w2.move(30000, 30000)
pump()
w2._recover_docks()
pump()
check(w2.frameGeometry().intersects(scr), "the window itself comes back from a missing screen")
dock.setFloating(False)
w2.s.dirty = False
w2.close()
pump()

# ---------------------------------------------------------------- screen sizes and scales
for W, H in ((1366, 768), (1920, 1080)):
    for sc in (1.0, 1.25, 1.5):
        env = dict(os.environ, ASTROCUT_SETTINGS=str(out / f"p34-{os.getpid()}-{W}-{sc}.ini"))
        runner = [str(Path(sys.argv[1]) / "tests/cpu_runner.py")] if os.getenv("ASTROCUT_CPU_RUNNER") else []
        r = subprocess.run([sys.executable, "-u", *runner, __file__, sys.argv[1], sys.argv[2], "child", str(W), str(H), str(sc)],
                           env=env, capture_output=True, text=True, timeout=300)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith(("UNREACHABLE", "WINDOW"))]
        check(r.returncode == 0, f"{W}x{H} at {round(sc * 100)} %: everything reachable {lines or r.stderr[-300:]}")
for f in list(out.glob(f"p34-{os.getpid()}*")) + list(out.glob(f"screens-{os.getpid()}-*")):
    f.unlink(missing_ok=True)

print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
