"""Tools column: tool groups (one button per group, small triangle, hover shows the group's tools in a row),
drag the right edge to widen (buttons flow into columns, width kept in settings), Effects panel tree.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "n3_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import timeline as tl
from editor.recent import settings

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, gx):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(gx, y), btn, held, NM))

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s, panel = w.s, w.timeline_panel

# --- groups
gb = panel.group_buttons
check(len(gb) == len(tl.TOOL_GROUPS) < len(tl.TOOLS), f"{len(gb)} group buttons for {len(tl.TOOLS)} tools")
check(sorted(k for g in tl.TOOL_GROUPS for k in g) == sorted(k for k, _, _ in tl.TOOLS), "every tool in one group")
check(all(b.isVisible() for b in gb) and not panel.tool_buttons["rolling"].isVisible(), "column shows groups only")
edit = next(b for b in gb if "rolling" in b.grp)
check(edit.current == "ripple", "edit group starts on Ripple")
s.set_tool("rolling")
pump()
check(edit.current == "rolling" and edit.isChecked() and panel.tool_buttons["rolling"].isChecked(),
      "picking Rolling (shortcut) puts it on the group button")
check(not gb[0].isChecked(), "Selection group unchecked")
edit.click()
check(s.tool == "rolling", "clicking the group button picks its current tool")
img = edit.grab().toImage()
check(img.pixelColor(img.width() - 3, img.height() - 3).lightness() > 120, "triangle drawn in the corner")
gb[0].click()
check(s.tool == "select", "Selection")

# hover -> row of the group's tools to the right of the button
edit.show_group()
pump()
pop = edit.popup
check(pop is not None and pop.isVisible(), "group row opens")
check(all(panel.tool_buttons[k].isVisible() and panel.tool_buttons[k].parent() is pop for k in edit.grp),
      "row holds the group's tools")
bx = [panel.tool_buttons[k].mapToGlobal(panel.tool_buttons[k].rect().topLeft()).x() for k in edit.grp]
check(bx == sorted(bx) and len(set(bx)) == 3 and bx[0] >= edit.mapToGlobal(edit.rect().topRight()).x(),
      "tools in a horizontal row right of the button")
panel.tool_buttons["rate"].click()
pump()
check(s.tool == "rate" and edit.current == "rate" and not pop.isVisible(), "picking from the row selects + closes it")
edit.show_group()
pump()
check(edit.popup is pop and pop.isVisible(), "row reopens (same widget)")
pop.close()
single = next(b for b in gb if b.grp == ["razor"])
single.show_group()
check(single.popup is None, "single-tool group has no row")

# --- width: drag the right edge
grip = w.docks["tools"].findChild(tl._ToolsGrip)
check(grip is not None, "grip at the right edge")
x0 = grip.mapToGlobal(grip.rect().topLeft()).x()
check(x0 >= panel.tools_sa.mapToGlobal(panel.tools_sa.rect().topRight()).x(), "grip is right of the column")
w_tl0 = w.timeline.width()
mouse(grip, QEvent.Type.MouseButtonPress, 2, 50, 100)
mouse(grip, QEvent.Type.MouseMove, 2, 50, 140)
mouse(grip, QEvent.Type.MouseButtonRelease, 2, 50, 140)
pump()
check(panel.tools_width == 78 and panel.tools_sa.width() == 78, f"dragged 40 px wider ({panel.tools_width})")
ys = {b.mapTo(panel.tools_panel, b.rect().topLeft()).y() for b in gb}
xs = {b.mapTo(panel.tools_panel, b.rect().topLeft()).x() for b in gb}
check(len(xs) == 2 and len(ys) == (len(gb)+1)//2, f"buttons flow into 2 columns ({len(xs)} x {len(ys)})")
check(w.timeline.width() < w_tl0, "the timeline gives up the space (grows toward the timeline)")
check(int(settings().value("tools_width")) == 78, "width kept in settings")
mouse(grip, QEvent.Type.MouseButtonPress, 2, 50, 100)
mouse(grip, QEvent.Type.MouseMove, 2, 50, -500)
mouse(grip, QEvent.Type.MouseButtonRelease, 2, 50, -500)
check(panel.tools_width == tl.TOOLS_W[0], "cannot shrink below one column")
mouse(grip, QEvent.Type.MouseButtonPress, 2, 50, 100)
mouse(grip, QEvent.Type.MouseMove, 2, 50, 2000)
mouse(grip, QEvent.Type.MouseButtonRelease, 2, 50, 2000)
check(panel.tools_width == tl.TOOLS_W[1], "capped width")
pump()
xs = {b.mapTo(panel.tools_panel, b.rect().topLeft()).x() for b in gb}
check(len(xs) >= 7, f"wide column: one row ({len(xs)} columns)")
# the buttons stay centred in the column at every width (one column, part-way to two, several)
for wd in (38, 50, 66, 78, 100, 150, 240):
    panel.set_tools_width(wd)
    pump()
    col = panel.tools_sa.viewport()
    lefts = [b.mapTo(col, b.rect().topLeft()).x() for b in gb]
    rights = [b.mapTo(col, b.rect().topRight()).x() for b in gb]
    gap_l, gap_r = min(lefts), col.width() - 1 - max(rights)
    check(abs(gap_l - gap_r) <= 2 and gap_l >= 0, f"width {wd}: buttons centred (left {gap_l}, right {gap_r})")
panel.set_tools_width(78)
settings().setValue("tools_width", 78)
w.close()
pump()
w2 = MainWindow()
w2.show()
pump()
check(w2.timeline_panel.tools_width == 78, "width restored in a new window")
w2.close()
pump()

print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
