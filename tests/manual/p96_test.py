"""P-96. Transport reachability and coded monitor frames, CPU only."""
import os
import sys
import json
import time
import random
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

out = Path(sys.argv[2])/"out"/"p96"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"monitor.ini")
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.panels.monitors import ProgramView
from editor.theme import apply_theme
from angle_media import source

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1366, 768)
w.show()
QTest.qWait(180)
s, pm, sm = w.s, w.program, w.source
p = s.project
long = os.getenv("ASTROCUT_P96_A")
p.width, p.height, p.fps = (1920, 1080, 30.) if long else (320, 180, 30.)
path = long or source(s, out, "angle", 0)
p.media[path] = fu.probe(path)
p.clips.append(Clip("video", p.tracks_of("video")[0].id, 0., 60. if long else 4., path=path))
s.commit()
s.structure()
sm.load(p.media[path])
QTest.qWait(130)
data = {"transport":[], "paint":[], "sample":"A" if long else "camera"}


def focus(key):
    w.focus_panel(w.docks[key])
    QTest.qWait(30)


def press(key):
    QTest.keyClick(app.focusWidget() or w, getattr(Qt.Key, "Key_"+key))
    QTest.qWait(45)


for mon in (sm, pm):
    t = mon.transport
    original = list(t.order)
    buttons = dict(t.buttons)
    for order in (list(reversed(original)), original):
        t.order = order
        for width in (106, 176, 265, 740, 265, 740):
            t.resize(width, 37)
            t.arrange()
            shown = sorted((k for k in order if k not in t.hidden_keys), key=lambda k:buttons[k].x())
            data["transport"].append([t.key,width,shown,t.hidden_keys])
            assert "play" in shown and shown == [k for k in order if k in shown]
            assert len(shown)+len(t.hidden_keys) == len(order) and t.buttons == buttons
            if width >= 265:
                assert {"in","out","step_back","step_fwd"} <= set(shown)
            for k in shown:
                assert buttons[k].geometry().right() < (t.more.x() if t.hidden_keys else t.plus.x())
    for aspect in (9/16, 16/9):
        mon.view.aspect = aspect
        rect = mon.view.fit_rect()
        assert abs(rect.width()/rect.height()-aspect) < 1e-6
        assert abs(rect.center().x()-mon.view.width()/2) < .01
    mon.dropped.frame(1)
    mon.dropped.frame(4)
    assert mon.dropped.count == 2
    mon.dropped.click()
    assert not mon.dropped.count

w.resizeDocks([w.docks["source"], w.docks["program"]], [1100,266], Qt.Orientation.Horizontal)
QTest.qWait(80)
assert pm.wrench.x()+pm.wrench.width() <= pm.width()
pm.set_adaptive(True)
assert "Adaptive Playback" in pm.wrench.toolTip()
pm.set_adaptive(False)
w.grab().save(str(out/"narrow.png"))
w.factory_layout()
QTest.qWait(150)
focus("source")
sm.cue(.5)
press("I")
sm.cue(1.)
press("O")
marks = sm.in_pt, sm.out_pt
assert 0 <= marks[0] < marks[1]
focus("program")
QTest.mouseClick(pm.tc, Qt.MouseButton.LeftButton)
pm.tc.field.selectAll()
QTest.keyClicks(pm.tc.field, "00000200")
QTest.keyClick(pm.tc.field, Qt.Key.Key_Return)
QTest.qWait(100)
assert abs(s.playhead-2) < .001, s.playhead
pm.transport.buttons["step_fwd"].click()
QTest.qWait(70)
assert round(s.playhead*30) == 61 and pm.tc.text().endswith("01"), pm.tc.text()
assert marks == (sm.in_pt, sm.out_pt)
focus("timeline")
for key in ("L","J","Space"):
    press(key)
    assert w.playing
    focus("program")
    press("K" if key != "Space" else "Space")
    assert not w.playing
    focus("timeline")
w.toggle_fullscreen()
QTest.qWait(60)
QTest.keyClick(w.fullscreen, Qt.Key.Key_Escape)
QTest.qWait(60)
assert not w.fullscreen.isVisible() and not pm.btn_fullscreen.isChecked()
w.activateWindow()
focus("program")
original_paint = ProgramView.paintEvent


def paint(view, e):
    start = time.perf_counter_ns()
    original_paint(view,e)
    end = time.perf_counter_ns()
    if view is pm.view and view.image is not None:
        im = view.image
        if long:
            code = sum((im.pixelColor(int((i+.5)*im.width()/16), im.height()//12).green()>127)<<i for i in range(12))
        else:
            code = sum((im.pixelColor(14+20*i, 12).green()>127)<<i for i in range(7))
        data["paint"].append([n,code,(end-start)/1e6,im.width(),im.height()])


with patch.object(ProgramView, "paintEvent", paint):
    for n in (random.Random(7).sample(range(1800),60) if long else [27, 59, 60, 61, 89]):
        s.set_playhead(n/30)
        w.render_program()
        pm.view.repaint()
        assert data["paint"][-1][:2] == [n,n], data["paint"][-1]
        assert pm.tc.text() == p.clock.show(n/30)
data["paint_p95_ms"] = float(np.percentile([r[2] for r in data["paint"]], 95))
(out/"monitor-states.json").write_text(json.dumps(data, indent=2))
s.dirty = False
w.close()
QTest.qWait(35)
print("PASS narrow controls, source marks, focus, timecode, coded paint, JKL, full screen", data["paint_p95_ms"])
print("FAILS: 0")
