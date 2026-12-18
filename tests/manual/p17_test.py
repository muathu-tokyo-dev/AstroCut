"""P-17: Duplicate Sequence. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p17_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, new_id

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pr = lambda: s.project
sample = os.path.join(scratch, "sample.mp4")
from editor.model import Clip
from editor.panels.project_panel import VIEW_LIST, VIEW_ICON, VIEW_FREE
from editor.effects import new_effect
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMenu
import copy

pp = w.project_panel
w.show_panel("project")
pp.set_view(VIEW_LIST)
orig = pr().seq_id
s.rename_sequence(orig, "Rough Cut")
folder = s.new_bin(s.new_bin(name="Edits"), "Versions")
s.move_to_bin(["seq:" + orig], [], folder)
nested = pr().add_sequence("Titles")
s.closed_tabs.add(nested)
s.import_files([sample])
v, a = s.place_media(sample, 0., None, .5, 3.5)
v.group_id = a.group_id = new_id()
v.effects.append(new_effect("gaussian_blur", new_id()))
v.keyframes["opacity"] = [[0., .25], [1., 1.]]
v.trans_in = {"type": "wipe", "dur": .5}
p = pr()
p.clips.append(Clip("nest", v.track_id, 4., 2., seq_ref=nested, label="Titles"))
p.patch_video = v.track_id
p.patch_audio = "off"
p.track(a.track_id).automation["volume"] = [[0., .8]]
p.master_volume = -3.
p.mix_keys = [[0., -3.]]
p.settings["rate"] = 29.97
p.in_point, p.out_point = .5, 2.5
s.set_playhead(1.25)
s.add_marker("Intro")
s.structure()
s.select([v.id])
pump()
def select_original():
    pp.select_key("seq:" + orig)
    pp.stack.currentWidget().setFocus()
    pump()

def duplicate():
    QTest.keyClick(app.focusWidget(), Qt.Key.Key_Slash,
                   Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    pump()
select_original()
sel = list(s.selected)
before = copy.deepcopy(p.seq_data(orig))
count = w.timeline_panel.seq_tabs.count()
duplicate()
check(len(p.sequence_ids()) == 3, "Ctrl+Shift+/ duplicates selected sequence")
sid = p.sequence_ids()[-1]
check(p.seq_meta(sid) == dict(id=sid, name="Rough Cut Copy 01", bin=folder), "unique name, same nested bin")
check(pp.selected_keys() == ["seq:" + sid], "Project selects duplicate")
check(p.seq_id == orig and s.playhead == 1.25 and s.selected == sel and w.timeline_panel.seq_tabs.count() == count,
      "no timeline switch, seek or selection change")
check(s.history.labels[s.history.index] == "Duplicate Sequence", "history label")
new = p.seq_data(sid)
check(new["clips"][0]["path"] == v.path and new["clips"][2]["seq_ref"] == nested, "same media and nested source")
for key in ("width", "height", "fps", "settings", "markers", "mix_keys", "master_volume", "in_point", "out_point"):
    check(before[key] == new[key], "preserve " + key)
check(not ({t.id for t in p.tracks} & {t["id"] for t in new["tracks"]}), "independent track IDs")
nv, na, nn = new["clips"]
check(nv["id"] != v.id and nv["track_id"] == new["patch_video"] and new["patch_audio"] == "off", "remap IDs and patch")
check(all(nv[k] == na[k] != getattr(v, k) for k in ("link_id", "group_id")), "keep linked groups within copy")
check(new["clips"][0]["effects"] == before["clips"][0]["effects"] and nv["trans_in"] == v.trans_in,
      "effect and transition")
s.undo()
pump()
check(sid not in pr().sequence_ids() and pr().seq_id == orig, "one undo")
s.redo()
pump()
check(pr().seq_data(sid) == new and pr().seq_id == orig, "one redo")
pp.select_key("seq:" + sid)
pp.tree.itemDoubleClicked.emit(pp.tree.currentItem(), 0)
pump()
check(pr().seq_id == sid and sid not in s.closed_tabs, "double-click opens the copy")
pr().clip(nv["id"]).keyframes["opacity"][0][1] = .9
pr().track(na["track_id"]).automation["volume"][0][1] = .4
pr().markers[0]["name"] = "New intro"
s.commit()
check(pr().seq_data(orig) == before, "editing copy leaves original unchanged")
s.close_tab(orig)
pp.set_view(VIEW_ICON)
select_original()
pp._no_exec_menu = True
pp._menu(QPoint(0, 0))
next(act for act in pp._last_menu.actions() if act.text() == "Duplicate").trigger()
pump()
second = pr().sequence_ids()[-1]
check(pr().seq_meta(second)["name"] == "Rough Cut Copy 02" and orig in s.closed_tabs and pr().seq_id == sid,
      "duplicate a closed sequence from Project context menu")
check(pp.selected_keys() == ["seq:" + second] and pp.cur_bin == folder, "Icon View selects in bin")
check(pr().seq_data(second)["clips"][0]["keyframes"]["opacity"][0][1] == .25,
      "closed source uses packed contents")
path = os.path.join(out, "p17.hcproj")
pr().save(path)
loaded = Project.load(path)
check(loaded.seq_meta(second)["bin"] == folder and loaded.seq_data(second) == pr().seq_data(second),
      "save and load")
pp.set_view(VIEW_FREE)
pp._select_keys(["seq:" + orig, "seq:" + second])
pp.free.setFocus()
n = len(pr().sequence_ids())
duplicate()
check(len(pr().sequence_ids()) == n + 2 and len(pp.selected_keys()) == 2, "multi-duplicate in Freeform")
s.undo()
pump()
check(len(pr().sequence_ids()) == n, "multi-duplicate is one undo")
pp.select_key(v.path)
pp.free.setFocus()
duplicate()
check(len(pr().sequence_ids()) == n, "media selection leaves sequences alone")
w.timeline.setFocus()
duplicate()
check(len(pr().sequence_ids()) == n+1 and pr().seq_id == sid, "Timeline shortcut uses active sequence")
check(not s.duplicate_sequences(["missing"]) and len(pr().sequence_ids()) == n+1, "invalid ID is safe")
s.switch_sequence(orig)
pump()
pp.set_filter("video")
tabs = w.timeline_panel.seq_tabs
i = next(i for i in range(tabs.count()) if tabs.tabData(i) == sid)
menus = []
old_exec = QMenu.exec
try:
    QMenu.exec = lambda menu, *args: menus.append(menu)
    w.timeline_panel._tab_menu(tabs.tabRect(i).center())
finally:
    QMenu.exec = old_exec
next(act for act in menus[-1].actions() if act.text() == "Duplicate Sequence").trigger()
pump()
dup = pr().sequence_ids()[-1]
check(pr().seq_id == orig and pr().seq_data(dup)["markers"][0]["name"] == "New intro",
      "context menu duplicates inactive tab without switching")
check(pp.selected_keys() == ["seq:" + dup], "reveal even when hidden by the current filter")
s.switch_sequence(dup)
s.undo()
pump()
check(dup not in pr().sequence_ids() and pr().seq_id not in s.closed_tabs, "undo while editing duplicate")
s.reset(Project(), None)
s.delete_sequence(pr().seq_id)
check(not s.duplicate_sequences([pr().seq_id]) and pr().no_seq, "no hidden sequence copied")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
