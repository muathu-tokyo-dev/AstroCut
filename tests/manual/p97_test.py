"""P-97. Compare the same 1,000 clips across pan/zoom and verify DF pointer edits."""
import csv
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
out = Path(sys.argv[2])/"out"/"p97"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"tl.ini")
from editor.timeline import TimelineCanvas, HEADER_W
from editor.model import Clip, Project, Track
from editor.session import Session
from editor.timecode import DF
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
s = Session()
p = Project(fps=30)
p.settings.update(rate=30000/1001, display_format=DF)
p.tracks = [Track("video", "V"+str(8-i)) for i in range(8)]
fps = p.clock.fps
assert p.clock.drop and p.clock.show(1800/fps).endswith("01:00;02")
p.clips = [Clip("text", tr.id, j*30/fps, 18/fps, text=f"{i}/{j}")
           for i,tr in enumerate(p.tracks) for j in range(125)]
s.reset(p, None)
samples = []
areas = []
tracking = False


class Canvas(TimelineCanvas):
    def paintEvent(self, e):
        if tracking:
            areas.append((e.region().rectCount(), sum(1 for x in range(self.width()) if e.region().contains(QPoint(x,10)))))
        super().paintEvent(e)


tl = Canvas(s, None)
tl.previews = SimpleNamespace(bars=[])
tl.update_height()
tl.resize(round(1366/1.5), tl.height())
tl.show()
QTest.qWait(50)


def measure(pair, mode):
    total = []
    for i in range(100):
        start = time.perf_counter_ns()
        tl.offset = (i*17)%110
        tl.set_zoom(75+15*(i%10), HEADER_W)
        tl.repaint()
        elapsed = (time.perf_counter_ns()-start)/1e6
        samples.append([pair, mode, i, tl.offset, tl.pps, elapsed])
        total.append(elapsed)
    print(mode, pair, "ms", np.percentile(total, [50,95,100]), flush=True)


if os.getenv("ASTROCUT_P97_AB") == "1":
    # Read only the frozen project revision. Same Qt process, fixture and dependencies.
    import subprocess
    import types
    old = types.ModuleType("editor.timeline_p85")
    old.__package__ = "editor"
    code = subprocess.check_output(["rtk","proxy","git","show","b0272d4:editor/timeline.py"])
    exec(compile(code, "P85/editor/timeline.py", "exec"), old.__dict__)
    new = tl
    baseline = old.TimelineCanvas(s,None)
    baseline.previews = tl.previews
    baseline.resize(tl.size())
    baseline.show()
    QTest.qWait(60)
    for pair, order in enumerate(("AB","BA","AB","BA")):
        for mode in order:
            tl = baseline if mode == "A" else new
            measure(pair, mode)
        assert baseline.grab().toImage() == new.grab().toImage()
    baseline.close()
    tl = new
else:
    measure(0,"B")
tl.offset = 0
tl.repaint()
areas.clear()
tracking = True
s.set_playhead(.5)
app.processEvents()
assert areas and areas[-1][0] == 2 and areas[-1][1] < tl.width()*.07, areas
print("playhead region count, pixel width", areas[-1], tl.width())

with (out/"timeline.csv").open("w",newline="") as f:
    csv.writer(f).writerows([["pair","mode","i","offset","pps","ms"], *samples])
tl.pps = fps*10
tl.offset = 1790/fps
tl.repaint()
for tr, ty, h in tl.rows():
    pt = QPointF(tl.x_of(1801/fps), ty+h/2)
    c, rect, hit = tl.clip_at(pt)
    assert hit is tr and c.track_id == tr.id and round(c.start*fps)==1800
    assert round(tl.t_of(pt.x())*fps)==1801
tr, ty, h = next(iter(tl.rows()))
buttons = {k:r.center().toPoint() for k,r,on in tl._header_buttons(tr,ty,h)}
target = tr.targeted
QTest.mouseClick(tl, Qt.MouseButton.LeftButton, pos=buttons["patch"])
assert tr.targeted == target
patch = p.patch_video
QTest.mouseClick(tl, Qt.MouseButton.LeftButton, pos=buttons["target"])
assert tr.targeted != target and p.patch_video == patch
s.snapping = False
c = tl.clip_at(QPointF(tl.x_of(1807/fps),ty+8))[0]
pos = QPoint(round(tl.x_of(1807/fps)),round(ty+8))
before = s.history.index
QTest.mousePress(tl, Qt.MouseButton.LeftButton, pos=pos)
QTest.mouseMove(tl, pos+QPoint(30,0), 15)
QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, pos=pos+QPoint(30,0))
assert s.history.index == before+1 and abs(c.start*fps-1803)<.01, (s.history.index,before,c.start*fps)
s.undo()
assert s.history.index==before and abs(s.project.clip(c.id).start*fps-1800)<.01
tl.grab().save(str(out/"df.png"))
tl.close()
print("PASS 1000 clips, 8 tracks, DF, header isolation, 150% drag and undo")
print("FAILS: 0")
