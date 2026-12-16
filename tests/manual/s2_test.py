"""Sequence Settings (frame size / timebase / name, undo, packed sequences), closing sequence tabs, and
nested sequences of another frame size keeping their aspect ratio. argv: app_dir scratch_dir"""
import json, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "s2")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "s2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip, Project
from editor.panels.seq_settings import SequenceSettingsDialog

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
tabs = w.timeline_panel.seq_tabs
A = pr().seq_id

# ---------------- dialog
dlg = SequenceSettingsDialog(w, "Seq", 1920, 1080, 30)
dlg.show()
pump()
check(dlg.preset.currentText().startswith("1080p") and dlg.aspect.text() == "16:9", "dialog: preset + aspect")
dlg.w.setValue(1081)
check(dlg.preset.currentText() == "Custom", "a custom size selects Custom")
dlg.preset.setCurrentIndex(3)
check((dlg.w.value(), dlg.h.value()) == (1080, 1920) and dlg.aspect.text() == "9:16", "a preset sets the size")
dlg.w.setValue(1001)
check(dlg.values()[1] == 1000, "sizes are rounded to even numbers")
dlg.close()

# ---------------- settings of the open sequence
pr().clips.append(Clip("color", pr().tracks_of("video")[-1].id, 0.0, 3.0, fill="#2040ff"))
s.structure()
n = len(s.history.labels)
check(s.sequence_settings(A, "Main", 1080, 1920, 25), "settings applied")
pump()
check((pr().width, pr().height, pr().fps, pr().seq_name) == (1080, 1920, 25, "Main"), "open sequence changed")
check(len(s.history.labels) == n + 1 and s.history.labels[-1] == "Sequence Settings", "one undo step, labelled")
check(abs(w.program.view.aspect - 1080 / 1920) < 1e-6, "Program Monitor aspect follows")
check(tabs.tabText(tabs.currentIndex()) == "Main" and "1080×1920" in tabs.tabToolTip(tabs.currentIndex()),
      "tab name + tooltip updated")
check(not s.sequence_settings(A, "Main", 1080, 1920, 25), "no change -> no step")
s.undo()
pump()
check((pr().width, pr().height, pr().fps, pr().seq_name) == (1920, 1080, 30, "Sequence 01"), "undo restores")
check(abs(w.program.view.aspect - 16 / 9) < 1e-6, "aspect back after undo")
s.redo()
pump()
check((pr().width, pr().height) == (1080, 1920), "redo")
s.undo()
pump()

# ---------------- nested sequence with another frame size keeps its aspect
B = s.new_sequence("Square")
pump()
check(s.sequence_settings(B, "", 1000, 1000, 30), "square sequence")
pr().clips.append(Clip("color", pr().tracks_of("video")[-1].id, 0.0, 2.0, fill="#ff0000"))
s.structure()
s.switch_sequence(A)
pump()
nest = s.place_sequence(B, 0.0, pr().tracks_of("video")[-2].id)
check(nest is not None, "square sequence nested in the 16:9 one")
W, H = 320, 180
_, arr = w.renderer.render(pr(), 1.0, W, H)
a = arr[:, :, :3].astype(int).copy()
red = (a[:, :, 2] > 200) & (a[:, :, 0] < 60)
cols = np.where(red.any(axis=0))[0]
rows = np.where(red.any(axis=1))[0]
check(len(cols) and abs((cols[-1] - cols[0] + 1) - 180) <= 2 and abs((rows[-1] - rows[0] + 1) - 180) <= 2,
      f"nest is letterboxed square ({len(cols) and cols[-1] - cols[0] + 1}x{len(rows) and rows[-1] - rows[0] + 1})")
check(a[90, 10, 0] > 200 and a[90, 10, 2] < 80, "the 16:9 sequence shows beside the square nest")
check(len(cols) and abs((cols[0] + cols[-1]) / 2 - W / 2) <= 2, "nest centered")
# packed (closed) sequence settings: nest cache follows
check(s.sequence_settings(B, "", 2000, 1000, 30), "settings of a sequence that is not open")
check(pr().seq_data(B)["width"] == 2000 and pr().width == 1920, "packed sequence changed, open one not")
_, arr = w.renderer.render(pr(), 1.0, W, H)
a = arr[:, :, :3].astype(int).copy()
cols = np.where(((a[:, :, 2] > 200) & (a[:, :, 0] < 60)).any(axis=0))[0]
check(len(cols) and cols[-1] - cols[0] + 1 >= W - 2, "nest re-rendered at its new size (2:1 fills the width)")
s.undo()
pump()
check(pr().seq_data(B)["width"] == 1000 and pr().seq_id == A, "undo a packed change keeps the open sequence")

# ---------------- closing tabs
C = s.new_sequence("Third")
pump()
check(tabs.count() == 3, "three tabs")
check(s.close_tab(C) and pr().seq_id != C and tabs.count() == 2, "closing the open tab opens a neighbour")
check(C in pr().sequence_ids(), "the sequence stays in the project")
check(s.close_tab(B) and tabs.count() == 1, "close another")
check(not s.close_tab(pr().seq_id), "the last open tab cannot be closed")
btns = [tabs.tabButton(0, side) for side in (tabs.ButtonPosition.RightSide, tabs.ButtonPosition.LeftSide)]
check(all(b is None or not b.isVisible() for b in btns), "no close button on the only tab")
n = len(s.history.labels)
s.switch_sequence(C)
pump()
check(tabs.count() == 2 and pr().seq_id == C, "opening a closed sequence brings its tab back")
check(len(s.history.labels) == n, "tabs are view state: no undo step")
# close via the tab's close button signal (deferred)
i = [tabs.tabData(k) for k in range(tabs.count())].index(C)
tabs.tabCloseRequested.emit(i)
pump()
check(tabs.count() == 1 and pr().seq_id == A, "close button works")
# menu wiring
acts = {a.text(): a for m in w.menuBar().findChildren(type(w.menuBar().actions()[0].menu())) for a in m.actions()}
check("Sequence Settings…" in acts and "Close Sequence Tab" in acts, "Sequence menu entries")
QTimer.singleShot(200, lambda: [x.reject() for x in app.topLevelWidgets() if isinstance(x, SequenceSettingsDialog)])
acts["Sequence Settings…"].trigger()
pump()
check(pr().width == 1920, "dialog cancel changes nothing")

# ---------------- save / load
path = os.path.join(work, "s2.astrocut")
s.sequence_settings(A, "", 1280, 720, 24)
pr().save(path)
p2 = Project.load(path)
check((p2.width, p2.height, p2.fps) == (1280, 720, 24) and p2.seq_data(B)["width"] == 1000, "save / load")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
