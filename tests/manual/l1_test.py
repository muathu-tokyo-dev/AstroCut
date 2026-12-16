"""Low #1: Markers, History and Info panels. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "l1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import MARKER_COLORS, describe_change
from editor.panels.info_panels import parse_tc

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

check(parse_tc("00:00:01:15", 30) == 1.5 and parse_tc("2.5", 30) == 2.5 and parse_tc("01:02", 30) == 1 + 2 / 30
      and parse_tc("x", 30) is None, "timecode parsing")

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
for k, title in (("markers", "Markers"), ("history", "History"), ("info", "Info")):
    check(k in w.docks and w.docks[k].windowTitle() == title, f"{title} panel exists")
check(all(w.docks[k].isVisible() for k in ("markers", "history", "info")), "Editing workspace shows them (tabbed)")

# ---------------- History
A = s.place_media(src, 0.0, None, 0.0, 4.0)
s.structure()
h = s.history
check(h.labels[-1] == "Add Clips", f"label for placing a clip ({h.labels[-1]})")
v = next(c for c in A if c.kind == "video")
s.project.clip(v.id).start = 1.0
s.project.clip(next(c for c in A if c.kind == "audio").id).start = 1.0
s.commit()
check(h.labels[-1] == "Move", f"move label ({h.labels[-1]})")
w.apply_effect_to(s.project.clip(v.id), "vfx:black_white")
check(h.labels[-1] == "Effect", f"effect label ({h.labels[-1]})")
s.set_playhead(2.0)
s.add_marker()
check(h.labels[-1] == "Marker", f"marker label ({h.labels[-1]})")
s.project.clip(v.id).opacity = 0.5
s.commit()
check(h.labels[-1] == "Opacity", f"opacity label ({h.labels[-1]})")
hp = w.history_panel
pump()
labels = [hp.list.item(i).text() for i in range(hp.list.count())]
check(labels == h.labels and hp.list.currentRow() == h.index, f"History panel lists every step ({len(labels)})")
# click the "Move" step -> back to it
i_move = h.labels.index("Move")
hp.list.itemClicked.emit(hp.list.item(i_move))
pump()
check(h.index == i_move and abs(s.project.clip(v.id).start - 1.0) < 1e-6 and not s.project.clip(v.id).effects
      and s.project.clip(v.id).opacity == 1.0, "clicking a step restores that state")
check(hp.list.item(i_move + 1).foreground().color().name() == "#6a6a6a", "later steps are greyed (redo-able)")
s.redo()
pump()
check(h.index == i_move + 1 and s.project.clip(v.id).effects, "redo after jumping goes forward one step")
s.project.clip(v.id).scale = 2.0
s.commit()
pump()
check(len(h.labels) == i_move + 3 and h.labels[-1] == "Motion", "a new edit drops the undone steps")
check(describe_change({"clips": [{"id": "a", "kind": "video", "track_id": "t", "start": 0, "duration": 4}]},
                      {"clips": [{"id": "a", "kind": "video", "track_id": "t", "start": 0, "duration": 2},
                                 {"id": "b", "kind": "video", "track_id": "t", "start": 2, "duration": 2}]})
      == "Add Edit (Razor)", "razor is recognised")
check(describe_change({"clips": [], "in_point": -1, "out_point": -1}, {"clips": [], "in_point": 1, "out_point": -1})
      == "Mark In / Out", "In/Out is recognised")

# ---------------- Markers
mp = w.markers_panel
s.project.markers = []
s.commit()
for t in (0.5, 3.0):
    s.set_playhead(t)
    s.add_marker()
pump()
check(mp.table.rowCount() == 2 and mp.table.item(0, 2).text() == "00:00:00:15", "markers listed with timecode")
mp.table.item(0, 1).setText("Intro")
pump()
check(s.project.markers[0]["name"] == "Intro", "rename a marker in the table")
mp.table.item(1, 4).setText("check audio here")
mp.table.item(1, 3).setText("00:00:01:00")
pump()
m2 = s.project.markers[1]
check(m2["comment"] == "check audio here" and abs(m2["dur"] - 1.0) < 1e-6, "comment and duration editable")
mp.table.item(1, 2).setText("00:00:02:00")
pump()
check(abs(s.project.markers[1]["t"] - 2.0) < 1e-6, "edit In moves the marker")
mp.set_color([0], MARKER_COLORS["Red"])
pump()
check(s.project.markers[0]["color"] == MARKER_COLORS["Red"], "marker color")
mp.filter.setCurrentIndex(mp.filter.findText("Red"))
pump()
check(mp.table.rowCount() == 1 and mp.table.item(0, 1).text() == "Intro" and "1 of 2" in mp.count.text(),
      "filter by color")
mp.filter.setCurrentIndex(0)
pump()
s.set_playhead(0.0)
mp._clicked(1, 1)
pump()
check(abs(s.playhead - 2.0) < 1e-6, "clicking a marker jumps to it")
mp.table.selectRow(0)
mp.delete_selected()
pump()
check(len(s.project.markers) == 1 and mp.table.rowCount() == 1, "delete marker")
s.undo()
pump()
check(len(s.project.markers) == 2 and mp.table.rowCount() == 2, "marker edits are undoable and the table follows")

# ---------------- Info
ip = w.info_panel
s.select([v.id])
s.set_playhead(2.0)
pump()
txt = ip.text()
check("sample.mp4" in txt and "Start" in txt and "00:00:01:00" in txt, "Info shows the selected clip")
check("Video" in txt and "fps" in txt, "Info shows media format")
check("Under the playhead" in txt and "V1" in txt and "A1" in txt, "Info lists clips under the playhead per track")
s.set_playhead(20.0)
pump()
check("nothing" in ip.text(), "nothing under the playhead past the end")
s.project.in_point, s.project.out_point = 1.0, 3.0
s.changed.emit()
pump()
check("In / Out" in ip.text(), "Info shows In / Out")
w.show_panel("history")
pump()
w.docks["history"].grab().save(os.path.join(out, "l1_history.png"))
w.show_panel("markers")
pump()
w.docks["markers"].grab().save(os.path.join(out, "l1_markers.png"))

print(f"FAILS: {len(fails)}")
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
