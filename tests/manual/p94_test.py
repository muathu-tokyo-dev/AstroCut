"""P-94. Policy clock, quality limits, and a separately labelled three-camera trace."""
import csv
import os
import sys
from pathlib import Path
import numpy as np
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

out = Path(sys.argv[2])/"out"/"p94"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"p94.ini")
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.theme import apply_theme
from angle_media import source

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1366, 768)
w.show()
pm = w.program
a = pm.adaptive
assert not a.enabled and pm.scale() == 1
pm._fill_settings()
next(act for act in pm.settings_menu.actions() if act.text() == "Adaptive Playback").trigger()
assert a.enabled
pm.quality.setCurrentIndex(1)
assert a.level == 1
rows = []


def trace(name, pattern):
    a.reset(pm.quality.currentIndex())
    a.sample(0, 0)
    levels = []
    for sec, step in enumerate(pattern):
        for n in range(step, 31, step):
            a.sample(sec+n/30, sec*30+n)
        levels.append(a.level)
        rows.append([name, sec+1, 30-30//step, a.level, a.reason])
    return levels


assert trace("rise", [2]*4+[1]*10) == [1, 2, 2, 3]+[3]*4+[2]*5+[1]
assert trace("alternate", [2, 1]*6) == [1]*12
assert trace("busy", [3, 3]) == [1, 2]
a.sample(4., 120)
assert a.level == 1 and "clock" in a.reason
trace("busy", [2, 2])
pm.set_adaptive(False)
assert a.level == 1 and pm.scale(False) == 1
pm.quality.setCurrentIndex(0)
p = w.s.project
p.width, p.height, p.fps = 320, 180, 30.
for i in range(3):
    path = source(w.s, out, "angle"+str(i), i)
    p.clips.append(Clip("video", p.tracks_of("video")[0].id, i, 1., path=path, in_point=i))
w.s.commit()
w.s.structure()
QTest.qWait(100)
original = p.to_dict()
saved = pm.view.zoom, pm.proxy.isChecked()
for mode in (False, True):
    pm.set_adaptive(mode)
    w.s.set_playhead(0.)
    w._begin(False)
    w.play_timer.stop()
    clock = w.clock

    class Schedule:
        def nsecsElapsed(self):
            return self.elapsed() * 1_000_000

        def elapsed(self):
            return round(n*1000/30)

    w.clock = Schedule()
    try:
        for n in range(0, 90, 3):
            # The simulated clock skips 58 frames. A real decoder starting
            # at a cut can independently miss a deadline (covered by p141).
            if n % 30 == 0:
                assert w.renderer.warm(p, n/30, timeout=2.) == 1
            w._tick()
            assert not any(ev.get("pending") for ev in w.renderer.stream_events)
            assert pm.view.render_size == w._render_size(True)
            rows.append(["C simulated adaptive" if mode else "C simulated fixed", n/30,
                         pm.dropped.count, a.level, a.reason])
        assert a.level == int(mode)
        assert pm.dropped.count == 58
        assert pm.scale(False) == 1
        assert saved == (pm.view.zoom, pm.proxy.isChecked())
    finally:
        w.clock = clock
        w.stop()
    w.render_program()
    assert pm.view.render_size == (320, 180) and a.level == 0
    if not mode:
        paused = w.last_frame.copy()
    else:
        assert np.array_equal(paused, w.last_frame)
assert original == p.to_dict()
if os.getenv("ASTROCUT_P94_BENCH") == "1":
    for pair, order in enumerate(("AB", "BA", "AB", "BA")):
        for mode in order:
            pm.set_adaptive(mode == "B")
            w.s.set_playhead(0.)
            w._begin(False)
            while w.playing:
                QTest.qWait(5)
                rows.append([f"live {pair} {mode}", w.clock.elapsed()/1000., pm.dropped.count,
                             a.level, a.reason])
with (out/"quality-trace.csv").open("w", encoding="utf8", newline="") as f:
    csv.writer(f).writerows([["schedule", "second", "drops_window_or_C_total", "level", "reason"], *rows])
w.s.dirty = False
w.close()
QTest.qWait(30)
print("PASS fixed and adaptive, overload, stable, freeze, pause, three angles")
print("FAILS: 0")
