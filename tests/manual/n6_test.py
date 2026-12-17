"""Keyboard Shortcuts editor: every command + tool, shortcut and alternate (alternate empty unless the
command had two keys), a key in use is refused, Clear, Undo, Reset to Defaults, OK applies + saves only the
changes, a new window loads them. argv: app_dir scratch_dir"""
import json, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "n6_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import shortcuts
from editor.recent import settings

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
keys = lambda a: [k.toString() for k in a.shortcuts()]

w = MainWindow()
w.show()
pump()
reg = w.shortcut_reg
ids = set(reg.items)
check({"Edit/Undo", "Edit/Redo", "Edit/Copy", "Tools/Razor Tool", "Tools/Rectangle Tool"} <= ids,
      f"commands and tools listed ({len(ids)})")
check(not any(i.startswith("File/Open Recent") for i in ids), "Open Recent (dynamic) left out")
d = reg.defaults()
check(d["Edit/Undo"] == ["Ctrl+Z", ""] and d["Edit/Redo"] == ["Ctrl+Shift+Z", "Ctrl+Y"],
      "one shortcut + empty alternate (two when the command had two)")
check(d["Tools/Rectangle Tool"] == ["", ""], "a tool without a key can get one")
check(any(a.text() == "Keyboard Shortcuts…" and keys(a) == ["Ctrl+Alt+K"] for a in w.findChildren(type(reg.items["Edit/Undo"][0]))),
      "Edit > Keyboard Shortcuts… (Ctrl+Alt+K)")

dlg = shortcuts.ShortcutsDialog(reg, w)
dlg.quiet = True
check(dlg.table.rowCount() == len(ids), "dialog lists every command")
dlg.search.setText("undo")
check(0 < dlg.table.rowCount() < 5, f"search filters ({dlg.table.rowCount()})")
dlg.search.setText("")
# alternate for Undo
check(dlg.assign("Edit/Undo", 1, "Ctrl+Alt+U") is None and dlg.map["Edit/Undo"] == ["Ctrl+Z", "Ctrl+Alt+U"],
      "set an alternate")
# a key in use is refused
c = dlg.assign("Edit/Undo", 0, "Ctrl+C")
check(c is not None and "Copy" in c and dlg.map["Edit/Undo"][0] == "Ctrl+Z", f"Ctrl+C refused (used by {c})")
c = dlg.assign("Edit/Copy", 1, "C")
check(c is not None and "Razor" in c, f"a tool key is refused too ({c})")
c = dlg.assign("Edit/Undo", 0, "Ctrl+Alt+U")
check(c is not None, "its own alternate key cannot also be the shortcut")
# through the key editors
dlg.select("Edit/Copy")
check(dlg.cmd.text().endswith("Copy") and dlg.edits[0].keySequence().toString() == "Ctrl+C", "editors show the row")
dlg.edits[1].setKeySequence(QKeySequence("Ctrl+Insert"))
dlg.edits[1].editingFinished.emit()
check(dlg.map["Edit/Copy"] == ["Ctrl+C", "Ctrl+Ins"], f"typed in the Alternate field ({dlg.map['Edit/Copy']})")
dlg.edits[0].setKeySequence(QKeySequence("Ctrl+V"))
dlg.edits[0].editingFinished.emit()
check(dlg.map["Edit/Copy"][0] == "Ctrl+C" and dlg.edits[0].keySequence().toString() == "Ctrl+C",
      "a refused key puts the field back")
# Clear frees the key for another command
dlg.assign("Edit/Paste Attributes", 0, "")
check(dlg.assign("Edit/Copy", 0, "Ctrl+Alt+V") is None, "after Clear the key is free")
# Undo steps back
dlg.undo()
check(dlg.map["Edit/Copy"][0] == "Ctrl+C", "Undo: back to the previous key")
dlg.undo()
check(dlg.map["Edit/Paste Attributes"][0] == "Ctrl+Alt+V", "Undo again: Clear undone")
n = len(dlg.undo_stack)
dlg.reset_defaults()
check(dlg.map == reg.defaults(), "Reset to Defaults")
dlg.undo()
check(dlg.map["Edit/Undo"][1] == "Ctrl+Alt+U" and len(dlg.undo_stack) == n, "Undo the reset")
dlg.assign("Tools/Rectangle Tool", 0, "Shift+R")
dlg.accept()
check(keys(reg.items["Edit/Undo"][0]) == ["Ctrl+Z", "Ctrl+Alt+U"], "OK applies to the action")
check(keys(w.tool_actions["rect"]) == ["Shift+R"], "tool key applied")
saved = json.loads(settings().value("shortcuts"))
check(set(saved) == {"Edit/Undo", "Edit/Copy", "Tools/Rectangle Tool"}, f"only the changes are saved ({sorted(saved)})")
w.tool_actions["rect"].trigger()
check(w.s.tool == "rect", "tool action works")

# cancel keeps everything
dlg2 = shortcuts.ShortcutsDialog(reg, w)
dlg2.quiet = True
dlg2.assign("Edit/Undo", 1, "")
dlg2.reject()
check(keys(reg.items["Edit/Undo"][0]) == ["Ctrl+Z", "Ctrl+Alt+U"], "Cancel changes nothing")

w.s.dirty = False
w.close()
pump()
w2 = MainWindow()
pump()
check(keys(w2.shortcut_reg.items["Edit/Undo"][0]) == ["Ctrl+Z", "Ctrl+Alt+U"]
      and keys(w2.tool_actions["rect"]) == ["Shift+R"], "a new window loads the saved keys")
# a saved key that clashes later is dropped, the default stays
settings().setValue("shortcuts", json.dumps({"Edit/Undo": ["Ctrl+C", ""]}))
w3 = MainWindow()
pump()
check(keys(w3.shortcut_reg.items["Edit/Undo"][0]) == [] and keys(w3.shortcut_reg.items["Edit/Copy"][0]) == ["Ctrl+C"],
      "a clashing saved key is dropped (Copy keeps Ctrl+C)")
settings().remove("shortcuts")
for x in (w2, w3):
    x.s.dirty = False
    x.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
