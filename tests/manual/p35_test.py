"""P-35 shortcuts that follow the focused panel, like Premiere Pro 2021. argv: app_dir scratch_dir
Copy / Paste go to the Project panel, Effect Controls or the Timeline, whichever has the focus. Renaming a bin or
typing a caption: Delete and Space edit the text only. Shift+1..7 bring the panels forward, ` maximizes the panel.
J/K/L: K held + tap L / J = one frame, K held + L / J held = slow play that stops when a key is let go or the app
loses the focus; holding L alone does not keep doubling the speed. Keyboard Shortcuts: a key in use names the
command, Reassign takes it over (one Undo gives it back)."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"p35-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.theme import apply_theme
from editor import shortcuts

app = QApplication(sys.argv)
apply_theme(app)
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def pump(ms=40):
    QTest.qWait(ms)
    for _ in range(5):
        app.processEvents()


w = MainWindow()
w.resize(1600, 940)
w.show()
w.activateWindow()
pump(150)
s = w.s
pr = s.project
v1 = pr.tracks_of("video")[-1]
clip = Clip("color", v1.id, 0.0, 4.0, fill="#3070c0")
pr.clips.append(clip)
s.commit()
s.select([clip.id])
pump()

# ---------------------------------------------------------------- Copy / Paste follow the focus
calls = []
w.project_panel.copy_items = lambda: calls.append("project copy")
w.project_panel.paste_items = lambda: calls.append("project paste")
w.effect_controls.lanes.copy_keys = lambda: calls.append("keys copy")
w.effect_controls.lanes.paste_keys = lambda: calls.append("keys paste")
real_copy, real_paste = s.copy_selection, s.paste
s.copy_selection = lambda: calls.append("clips copy")
s.paste = lambda insert=False: calls.append("clips paste")
for key, panel, focus, want in (("project", "project", lambda: w.project_panel.stack.currentWidget(), "project"),
                                ("effect_controls", "effect_controls", lambda: w.effect_controls, "keys"),
                                ("timeline", "timeline", lambda: w.timeline.canvas if hasattr(w.timeline, "canvas")
                                 else w.timeline, "clips")):
    w.show_panel(key)
    pump()
    target = focus()
    target.setFocus()
    pump()
    calls.clear()
    QTest.keyClick(app.focusWidget() or target, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(app.focusWidget() or target, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    pump()
    check(calls == [f"{want} copy", f"{want} paste"], f"Ctrl+C / Ctrl+V in {panel} -> {want} ({calls})")
s.copy_selection, s.paste = real_copy, real_paste
del w.project_panel.copy_items, w.project_panel.paste_items
del w.effect_controls.lanes.copy_keys, w.effect_controls.lanes.paste_keys

# ---------------------------------------------------------------- typing: Delete and Space edit the text only
w.show_panel("project")
pump()
path = s.new_bin("", "Interviews") if hasattr(s, "new_bin") else None
if path is None:
    w.project_panel.new_bin()
    pump()
w.project_panel.rebuild()
pump()
tree = w.project_panel.stack.currentWidget()
items = tree.findItems("Interviews", Qt.MatchFlag.MatchRecursive | Qt.MatchFlag.MatchContains) \
    if hasattr(tree, "findItems") else []
if not items:
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
             if "Bin" in tree.topLevelItem(i).text(0) or "Interviews" in tree.topLevelItem(i).text(0)]
check(bool(items), "a bin to rename")
s.select([clip.id])
playing0 = w.playing
if items:
    tree.editItem(items[0], 0)
    pump()
    ed = app.focusWidget()
    check(isinstance(ed, QLineEdit), f"renaming opens a text field ({type(ed).__name__})")
    if isinstance(ed, QLineEdit):
        ed.setText("Inter")
        ed.end(False)
        QTest.keyClick(ed, Qt.Key.Key_Space)
        QTest.keyClick(ed, Qt.Key.Key_X)
        ed.home(False)
        QTest.keyClick(ed, Qt.Key.Key_Delete)
        pump()
        check(ed.text() == "nter x" and w.playing == playing0 and clip in pr.clips,
              f"renaming a bin: Space and Delete type ({ed.text()!r}), nothing plays or is deleted")
        QTest.keyClick(ed, Qt.Key.Key_Escape)
        pump()
w.show_panel("captions")
pump()
caps = w.captions
caps.add()                                     # + Add Caption at Playhead
caps.reload()
pump()
check(caps.table.rowCount() >= 1, "a caption to type in")
caption = next(c for c in pr.clips if c.id == caps.table.item(0, 2).data(Qt.ItemDataRole.UserRole))
s.select([clip.id])
caps.table.setFocus()
caps.table.setCurrentCell(0, 2)
caps.table.editItem(caps.table.item(0, 2))
pump()
ed = app.focusWidget()
check(isinstance(ed, QLineEdit), f"editing a caption opens a text field ({type(ed).__name__})")
if isinstance(ed, QLineEdit):
    ed.setText("ab")
    ed.end(False)
    QTest.keyClick(ed, Qt.Key.Key_Space)
    QTest.keyClick(ed, Qt.Key.Key_Backspace)
    QTest.keyClick(ed, Qt.Key.Key_Space)
    QTest.keyClick(ed, Qt.Key.Key_Home)
    QTest.keyClick(ed, Qt.Key.Key_Delete)
    pump()
    text = ed.text()
    QTest.keyClick(ed, Qt.Key.Key_Return)
    pump()
    check(text == "b " and not w.playing and clip in pr.clips and caption in pr.clips and caption.text == "b ",
          f"typing a caption: Space, Backspace and Delete type ({text!r} -> {caption.text!r}), nothing plays or is deleted")

# ---------------------------------------------------------------- panels from the keyboard, maximize
w.timeline.setFocus()
for n, key in ((1, "project"), (2, "source"), (3, "timeline"), (4, "program"), (5, "effect_controls"),
               (6, "mixer"), (7, "effects")):
    QTest.keyClick(app.focusWidget() or w, Qt.Key(Qt.Key.Key_Exclam + 0) if False else Qt.Key(Qt.Key.Key_0 + n),
                   Qt.KeyboardModifier.ShiftModifier)
    pump()
    d = w.docks[key]
    check(not d.visibleRegion().isEmpty() and w.chrome.active is d, f"Shift+{n}: {d._base_title} in front with the focus")
w.show_panel("timeline")
w.focus_panel(w.docks["timeline"])
pump()
QTest.keyClick(app.focusWidget() or w, Qt.Key.Key_QuoteLeft)
pump(120)
check(w._maximized_state is not None and w.docks["program"].isHidden(), "` maximizes the panel")
QTest.keyClick(app.focusWidget() or w, Qt.Key.Key_QuoteLeft)
pump(120)
check(w._maximized_state is None and not w.docks["program"].isHidden(), "` again restores it")

# ---------------------------------------------------------------- J / K / L
w.focus_panel(w.docks["timeline"])
w.timeline.setFocus()
pump()
fw = lambda: app.focusWidget() or w
fps = pr.clock.fps
s.set_playhead(1.0)
w.stop()
QTest.keyClick(fw(), Qt.Key.Key_L)
QTest.keyClick(fw(), Qt.Key.Key_L)
pump()
check(w.playing and w.shuttle == 2.0, f"L, L: twice the speed ({w.shuttle})")
QTest.keyClick(fw(), Qt.Key.Key_K)
pump()
check(not w.playing, "K stops")
s.set_playhead(1.0)
QTest.keyPress(fw(), Qt.Key.Key_K)
QTest.keyClick(fw(), Qt.Key.Key_L)
pump(400)
check(not w.playing and abs(s.playhead - (1.0 + 1 / fps)) < 1e-6, f"K held + tap L: one frame on ({s.playhead:.4f})")
QTest.keyClick(fw(), Qt.Key.Key_J)
pump(400)
check(not w.playing and abs(s.playhead - 1.0) < 1e-6, f"K held + tap J: one frame back ({s.playhead:.4f})")
QTest.keyPress(fw(), Qt.Key.Key_L)
pump(450)
check(w.playing and 0 < w.shuttle < 1, f"K held + L held: slow play ({w.shuttle})")
QTest.keyRelease(fw(), Qt.Key.Key_L)
pump()
check(not w.playing, "letting L go stops the slow play")
QTest.keyPress(fw(), Qt.Key.Key_J)
pump(450)
check(w.playing and -1 < w.shuttle < 0, f"K held + J held: slow play backwards ({w.shuttle})")
app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
pump()
check(not w.playing and not w.jkl.down, "the app losing the focus stops it and forgets the held keys")
QTest.keyRelease(fw(), Qt.Key.Key_J)
QTest.keyRelease(fw(), Qt.Key.Key_K)
pump()
check(not w.playing, "the keys let go later: still stopped")
acts = {a.text(): a for a in w.findChildren(type(w.menuBar().actions()[0]))}
check(not any(acts[n].autoRepeat() for n in ("Shuttle Left (J)", "Shuttle Stop (K)", "Shuttle Right (L)")),
      "holding L does not keep doubling the speed (no auto-repeat)")
s.set_playhead(1.0)
QTest.keyClick(fw(), Qt.Key.Key_L)
pump()
w.jkl.release_all()
pump()
check(w.playing and w.shuttle == 1.0, "a playback started by a tap keeps playing when the focus goes")
w.stop()

# ---------------------------------------------------------------- Keyboard Shortcuts: conflicts
dlg = shortcuts.ShortcutsDialog(w.shortcut_reg, w)
dlg.quiet = True
cut = next(c for c in dlg.map if c.endswith("Edit/Cut"))
copy_ = next(c for c in dlg.map if c.endswith("Edit/Copy"))
other = dlg.assign(cut, 1, "Ctrl+C")
check(other and "Copy" in other and dlg.map[copy_][0] == "Ctrl+C" and dlg.map[cut][1] == "",
      f"a key in use names the command and changes nothing ({other})")
other = dlg.assign(cut, 1, "Ctrl+C", take=True)
check(dlg.map[cut][1] == "Ctrl+C" and "Ctrl+C" not in dlg.map[copy_] and "Copy" in (dlg.last_reassigned or ""),
      "Reassign moves the key to the new command")
dlg.undo()
check(dlg.map[copy_][0] == "Ctrl+C" and dlg.map[cut][1] == "", "one Undo gives it back to both")
dlg.reject()
dlg.deleteLater()

s.dirty = False
w.close()
pump()
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
