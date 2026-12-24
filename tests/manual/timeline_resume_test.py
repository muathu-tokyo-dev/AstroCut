"""Restore the rail independently of the playhead across windows and sequences."""
import os
import sys
from pathlib import Path
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ.get("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2]) / "out"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out / "timeline.ini")
from editor.mainwindow import MainWindow
from editor.model import Project, Clip

app = QApplication(sys.argv)
p = Project()
p.clips.append(Clip("color", p.tracks_of("video")[0].id, 0., 120.))
path, other = (str(out / f"{n}.hcproj") for n in ("a", "b"))
p.save(path)
p.save(other)

def window():
    w = MainWindow()
    w.resize(1420, 870)
    w.show()
    QTest.qWait(100)
    assert w.open_project(path)
    QTest.qWait(100)
    return w

def move(head, left, zoom):
    w.s.set_playhead(head)
    w.timeline.set_zoom(zoom)
    w.timeline.offset = left
    w.timeline.viewChanged.emit()

def check(sid, head, left, zoom):
    QTest.qWait(100)
    c = w.timeline
    state = (w.s.project.seq_id, w.s.playhead, c.offset, c.pps)
    print(state, flush=True)
    assert state == (sid, head, left, zoom)
    assert not w.s.dirty

w = window()
first = w.s.project.seq_id
second, = w.s.duplicate_sequences([first])
w.s.switch_sequence(first)
move(15.5, 40., 210.)
assert w.s.switch_sequence(second)
assert w.save_project()
move(60., 58., 170.)
assert w.close()
w = window()
check(second, 60., 58., 170.)
assert w.s.switch_sequence(first)
check(first, 15.5, 40., 210.)
assert w.open_project(other)
QTest.qWait(100)
assert w.s.playhead == w.timeline.offset == 0 and w.timeline.pps < 100
assert w.open_project(path)
check(first, 15.5, 40., 210.)
assert w.close()
print("FAILS: 0")
