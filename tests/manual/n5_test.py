"""Panel menu on right-click (title, tab, empty panel area) and ≡ button (Maximize / Undock-Dock / Close),
Program Monitor Full Screen (Ctrl+`, button, Esc), a project opens with Video 1 / Audio 1 mid-way in the
timeline. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "n5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QContextMenuEvent, QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QTabBar, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, Track
from editor import timeline as tl

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
shown = []
QMenu.exec = lambda self, *a: shown.append(self)       # never block on a menu
texts = lambda m: [a.text() for a in m.actions() if a.text()]

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s

# ================= panel menu
d = w.docks["effects"]
pm = w.panel_menu(d)
check(texts(pm)[:2] == ["Maximize Panel", "Undock Panel"] and "Close Panel" in texts(pm), f"panel menu {texts(pm)}")
next(a for a in pm.actions() if a.text() == "Undock Panel").trigger()
pump()
check(d.isFloating(), "Undock Panel")
pm = w.panel_menu(d)
check("Dock Panel" in texts(pm), "floating panel offers Dock Panel")
next(a for a in pm.actions() if a.text() == "Dock Panel").trigger()
pump()
check(not d.isFloating(), "Dock Panel puts it back")
btn = d._title_widget.findChild(QToolButton, "PanelMenu")
btn.menu().aboutToShow.emit()
check("Maximize Panel" in texts(btn.menu()), "≡ button menu built on show")
shown.clear()
d._title_widget.customContextMenuRequested.emit(QPoint(5, 5))
check(len(shown) == 1 and "Close Panel" in texts(shown[0]), "right-click on the panel title")
# right-click inside a panel (area without its own menu) -> main window -> panel menu
inner = w.program.tc
gp = inner.mapToGlobal(inner.rect().center())
check(w.dock_at(gp) is w.docks["program"], "dock_at finds the panel under the mouse")
shown.clear()
QApplication.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, w.mapFromGlobal(gp), gp))
check(len(shown) == 1 and "Undock Panel" in texts(shown[0]), "right-click in a panel area shows the panel menu")
# right-click a panel tab (tabbed group)
bars = [b for b in w.findChildren(QTabBar) if b.parent() is w and b.isVisible() and b.count() > 1]
check(bool(bars), "tabbed panel groups")
if bars:
    b = bars[0]
    title = b.tabText(1)
    gp = b.mapToGlobal(b.tabRect(1).center())
    hit = w.dock_at(gp)
    check(hit is not None and hit.windowTitle() == title, f"dock_at on a tab -> {title}")
shown.clear()
w.fill_panel_menu(QMenu(w), w.docks["program"])
w._maximize_dock(w.docks["program"])
pm = w.panel_menu(w.docks["program"])
check("Restore Panel Size" in texts(pm), "maximized: menu offers restore")
w.toggle_maximize()
pump()

# ================= workspace navigation and layout
w.factory_layout()
pump()
for number, key in enumerate(("project", "source", "timeline", "program", "effect_controls", "mixer", "effects"), 1):
    QTest.keyClick(w, getattr(Qt.Key, "Key_" + str(number)), Qt.KeyboardModifier.ShiftModifier)
    pump()
    dock = w.docks[key]
    check(w.chrome.active is dock and w.chrome.isVisible() and w.chrome.geometry().contains(dock.geometry())
          and dock.isAncestorOf(app.focusWidget()), f"Shift+{number}: focus and outline on {key}")
fx = w.docks["effects"]
check(not w.tabifiedDockWidgets(fx) and fx.x() > w.docks["program"].x(),
      "Shift+7 focuses the standalone Effects dock")
# Exercise tab menus and reopening after the user groups Effects with Project.
w.removeDockWidget(fx)
w.addDockWidget(w.dockWidgetArea(w.docks["project"]), fx)
w.tabifyDockWidget(w.docks["project"], fx)
w.show_panel("effects")
pump()
# processEvents alone leaves Qt's discarded dock strips alive after restoreState.
# Flush deferred deletion as the normal event loop does before the next click.
app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
pump()
bar = next(b for b in w.findChildren(QTabBar) if b.isVisible() and b.tabText(b.currentIndex()) == "Effects"
           and b.geometry().bottom() + 1 == fx.y())
button = bar.tabButton(bar.currentIndex(), QTabBar.ButtonPosition.RightSide)
button.menu().aboutToShow.emit()
check(button.menu().property("panelKey") == "effects" and "Close Panel" in texts(button.menu()), "active tab menu targets Effects")
QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(bar.currentIndex()).center())
pump()
check(w._maximized_state is not None and w.docks["timeline"].isHidden(), "double-click tab maximizes")
w.toggle_maximize()
pump()
check(w.chrome.active is fx and w.docks["timeline"].isVisible(), "restore preserves focus")
w.close_panel(fx)
pump()
w.show_panel("effects")
pump()
check(w.docks["project"] in w.tabifiedDockWidgets(fx), "reopen in previous group")
w.close_panel(w.docks["program"])
pump()
w.save_layout()
w.show_panel("program")
w.set_workspace("Editing", reset=True)
pump()
check(w.docks["program"].isHidden(), "saved workspace remembers closed panels")
w.factory_layout()
pump()
check(w.docks["program"].isVisible(), "default layout brings back Program")

# ================= full screen
pr = s.project
v1 = pr.tracks_of("video")[0]
pr.clips.append(Clip("color", v1.id, 0.0, 5.0, fill="#3060c0"))
s.structure()
s.set_playhead(1.0)
pump()
actions = [w.quick_export_button, w.monitor_mute, w.program.btn_fullscreen]
check(all(b.parent() == w._ws_bar for b in actions) and actions == sorted(actions, key=lambda b: b.x())
      and "fullscreen" not in w.program.transport.buttons, "Quick Export, audio and Full Screen on the right")
def preview_levels():
    return w.audio_out.volume(), w.source.audio.volume(), w.live.volume
before = preview_levels()
undo = s.history.index
w.monitor_mute.click()
check(preview_levels() == (0., 0., 0.), "mute both monitors and live output")
w.monitor_mute.click()
check(preview_levels() == before and s.history.index == undo, "restore preview levels without an edit")
from editor.panels.export_dialog import ExportDialog
from unittest.mock import patch
quick = []
def inspect_quick(d):
    d.show()
    pump()
    quick.append(d.windowTitle() == "Quick Export" and d.preset.isVisible()
                 and d.export_btn.isVisible() and not d.preview.isVisible()
                 and d.collect()["format"] == "mp4_h264")
    d.reject()
    return d.result()
with patch.object(ExportDialog, "exec", inspect_quick), patch.object(w, "_export_now") as encode:
    w.quick_export_button.click()
    check(quick == [True] and not encode.called, "cancel Quick Export without encoding")
acts = {a.text(): a for a in w.findChildren(__import__("PyQt6.QtGui", fromlist=["QAction"]).QAction)}
check("Full Screen" in acts and acts["Full Screen"].shortcut().toString() == "Ctrl+`", "Ctrl+` shortcut")
acts["Full Screen"].trigger()
pump()
fs = w.fullscreen
check(fs.isVisible() and fs.isFullScreen() and w.program.btn_fullscreen.isChecked(), "full screen window")
img = fs.grab().toImage()
c = img.pixelColor(img.width() // 2, img.height() // 2)
check(abs(c.blue() - 0xc0) < 20 and abs(c.red() - 0x30) < 20, f"shows the program frame ({c.name()})")
r = fs.frame_rect()
check(abs(r.width() / r.height() - pr.width / pr.height) < 0.01, "keeps the aspect ratio")
check(w.program.view.render_size[0] >= min(pr.width, fs.width()) - 2,
      f"renders at screen size ({w.program.view.render_size} for {fs.width()}x{fs.height()})")
ph = s.playhead
QApplication.sendEvent(fs, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
check(s.playhead > ph, "→ steps a frame")
QApplication.sendEvent(fs, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
pump()
check(not fs.isVisible() and not w.program.btn_fullscreen.isChecked(), "Esc leaves full screen")
w.program.btn_fullscreen.click()
pump()
check(fs.isVisible(), "button opens it again")
w.toggle_fullscreen()
pump()
check(not fs.isVisible(), "Ctrl+` again closes")

# ================= timeline opens on Video 1 / Audio 1
w.resize(1600, 700)
pump()
p2 = Project()
for kind in ("video", "audio"):
    for _ in range(4):
        tr = Track(kind, f"X{kind}")
        p2.tracks.insert(0 if kind == "video" else len(p2.tracks), tr)
s.dirty = False
s.reset(p2, None)
pump(40)
tp = w.timeline_panel
bar = tp.track_sa.verticalScrollBar()
c = tp.canvas
y = next(ty for t_, ty, h in c.rows() if t_.kind == "audio")
vh = tp.track_sa.viewport().height()
mid = tl.RULER_H + (vh - tl.RULER_H) / 2
check(bar.maximum() > 0, f"many tracks: the timeline scrolls (max {bar.maximum()})")
check(abs((y - bar.value()) - mid) <= 2 or bar.value() in (bar.minimum(), bar.maximum()),
      f"V/A boundary mid-way ({y - bar.value()} vs {mid:.0f})")
check(bar.value() > 0, "scrolled past the top video tracks")
bar.setValue(0)
s.dirty = False
s.reset(Project(), None)
pump(40)
y = next(ty for t_, ty, h in c.rows() if t_.kind == "audio")
check(bar.maximum() == 0 or abs((y - bar.value()) - mid) <= 2 or bar.value() in (0, bar.maximum()),
      "default project centred (or fits)")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
