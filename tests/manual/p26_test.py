"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")
from editor.panels.project_panel import VIEW_LIST, VIEW_ICON, ROLE_LABEL
from editor.panels.project_search import FindDialog, matches
from editor import theme

pp = w.project_panel
pp.set_view(VIEW_LIST)
s.new_bin(name="Shots")
s.new_bin("Shots", "B-Roll")
s.new_bin(name="Delivery")
s.import_files([src], bin_name="Shots/B-Roll")
path = next(iter(p.media))
p.media[path].scene = "Night"
s.commit()
pp.activate_bin("Shots", mods=Qt.KeyboardModifier.ControlModifier)
assert pp.cur_bin == "Shots"
pp.open_bin("")
pp.open_key("bin:Shots")
bin1 = w.bin_panels[-1]
assert bin1.cur_bin == "Shots" and pp.cur_bin == ""
bin1.set_view(VIEW_ICON)
bin1.activate_bin("Shots/B-Roll", mods=Qt.KeyboardModifier.AltModifier)
floating = w.bin_panels[-1]
assert floating.bin_dock.isFloating()
floating.bin_dock.hide()
assert pp.stack.currentIndex() == VIEW_LIST
s.rename_bin("Shots", "Footage")
assert bin1.cur_bin == "Footage" and floating.cur_bin == "Footage/B-Roll"
print("PASS new tab, in-place, floating and rename")
bin1.bin_dock.hide()
w.show_panel("project")
def dialog():
    d = app.activeModalWidget()
    assert isinstance(d, FindDialog)
    d.rows[0][0].setCurrentText("Scene")
    d.rows[0][2].setText("night")
    d.rows[1][0].setCurrentText("Media Type")
    d.rows[1][1].setCurrentText("Equals")
    d.rows[1][2].setText("Video")
    d.name.setText("Night footage")
    d.grab().save(str(out / ("find26.png" if d.name.isHidden() else "search26.png")))
    d.accept()
w.activateWindow()
pump()
pp.tree.setFocus()
assert pp.tree.hasFocus(), app.focusWidget()
QTimer.singleShot(0, dialog)
QTest.keyClick(pp.tree, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
assert pp.selected_paths() == [path], pp.selected_paths()
assert not matches({"Scene": "Night"}, dict(pp.last_query, case=True))
assert matches({"Scene": "Night"}, {**pp.last_query, "any": True})
QTimer.singleShot(0, dialog)
pp.search_bin_btn.click()
pump()
key = next(iter(p.search_bins))
smart = w.bin_panels[-1]
smart.set_view(VIEW_LIST)
def shown():
    return [k for k, _ in smart._view_items(smart.tree)]
assert shown() == [path], shown()
smart.tree.topLevelItem(0).setText(5, "Morning")
pump()
assert shown() == []
s.undo()
pump()
p = s.project
assert shown() == [path]
smart._select_keys([path])
smart.label_items("Violet")
assert smart.tree.topLevelItem(0).data(0, ROLE_LABEL) == theme.LABELS["Violet"]
assert Project.from_dict(p.to_dict()).search_bins == p.search_bins
print("PASS Find, Search Bin live metadata and persistence")
w.activateWindow()
pump()
smart.tree.setFocus()
QTest.keyClick(smart.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
assert s.project_clipboard == [path]
dest = w.open_bin_panel("Delivery")
pump()
dest.stack.currentWidget().setFocus()
QTest.keyClick(dest.stack.currentWidget(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
pump()
assert p.subclips[-1]["bin"] == "Delivery" and p.media[path].bin == "Footage/B-Roll"
assert s.item_bin("sub:" + p.subclips[-1]["id"]) == "Delivery"
w._seq_dialog_hook = lambda d: d.accept()
sid = w.new_sequence_dialog(panel=dest)
assert p.seq_meta(sid)["bin"] == "Delivery"
item = w.new_synthetic("adjust", dict(name="Adjustment", width=320, height=180, fps=30, duration=2), panel=dest)
assert item["bin"] == "Delivery"
dest._select_keys(["seq:" + sid, "syn:" + item["id"]])
dest.copy_items()
dest.paste_items()
assert len(p.synthetics) == 2 and len(p.visible_seqs()) == 3
s.undo()
pump()
p = s.project
assert len(p.synthetics) == 1 and len(p.visible_seqs()) == 2
assert path not in pp.unused_media()
from copy import deepcopy
spare = str(out / "spare.mp4")
p.media[spare] = deepcopy(p.media[path])
p.media[spare].path = spare
s.commit()
assert pp.unused_media() == [spare]
QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
pp.remove_unused()
assert spare in p.media
QTimer.singleShot(0, lambda: app.activeModalWidget().accept())
pp.remove_unused()
assert spare not in p.media and path in p.media
s.undo()
p = s.project
assert spare in p.media
s.redo()
p = s.project
print("PASS project clipboard and bin-aware item creation")
dest._select_keys(["syn:" + item["id"]])
QTimer.singleShot(0, lambda: app.activeModalWidget().accept())
dest.automate()
assert len(p.clips) == 1
smart.bin_dock.raise_()
pump()
w.grab().save(str(out / "project26.png"))
pp.open_bin("")
pp._select_keys([key])
pp.remove_selected()
assert not p.search_bins and path in p.media
s.undo()
assert key in s.project.search_bins
s.reset(Project(), None)
pump()
assert not w.bin_panels
print("PASS Automate, deleting search preserves media, reset")
s.dirty = False
w.close()
print("FAILS: 0")
