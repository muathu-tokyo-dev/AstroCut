"""Latest-only monitor scrubbing. Run through run_all.sh in an empty scratch."""
import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2]) / "out" / "p86"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out / "test.ini")
from editor import ffmpeg_utils as fu, monitor_seek
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.render import Renderer, CvReader, image_view
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.show()
s, pm, sm = w.s, w.program, w.source
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")
p.media[src] = fu.probe(src)
p.width, p.height = 1280, 720
track = p.tracks_of("video")[0].id
p.clips = [Clip("video", track, 0., 2., path=src),
           Clip("video", track, 2., 2., path=src, in_point=5.)]
s.commit()
s.structure()
sm.load(p.media[src])
pm.paused_quality.setCurrentIndex(1)
QTest.qWait(250)
trace = dict(ui_ms=[], release_ms=[], worker_calls=[], submitted=200)
original = monitor_seek.decode
gate = threading.Event()
entered = threading.Event()
ui = threading.get_ident()


def wait(condition):
    limit = time.monotonic()+10
    while not condition():
        assert time.monotonic() < limit, trace["worker_calls"][-4:]
        QTest.qWait(5)


def slow(targets):
    assert threading.get_ident() != ui
    trace["worker_calls"].append(targets[0].seconds)
    entered.set()
    assert gate.wait(5)
    return original(targets)


def drain():
    wait(lambda: not w._render_timer.isActive() and not w._seeks.active and not sm.seeks.active)


def move(n):
    begin = time.perf_counter()
    pm.scrub.seek.emit(n/30)
    sm.scrub.seek.emit(n/30)
    app.processEvents()
    trace["ui_ms"].append((time.perf_counter()-begin)*1000)


def release():
    start = time.perf_counter()
    for mon in (pm, sm):
        mon.scrub.drag = None
        mon.scrub.released.emit()
    gate.set()
    drain()
    pm.view.repaint()
    sm.view.repaint()
    trace["release_ms"].append((time.perf_counter()-start)*1000)


def check_cut():
    assert s.playhead == sm.t == 2.
    assert pm.tc.text() == sm.tc.text() == p.clock.show(2.)
    assert pm.view.render_size == (640, 360) and not w.renderer.scrubbing and not sm.scrubbing
    ref = Renderer()
    image, data = ref.render(p, 2., 640, 360)
    assert np.array_equal(w.last_frame, data)
    ref.clear()
    reader = CvReader(src, 30, 1280)
    source_image = sm.view.image.convertToFormat(QImage.Format.Format_RGB32)
    assert np.array_equal(image_view(source_image)[:, :, :3], reader.frame_at(2.))
    reader.close()


try:
    # These scenarios exercise worker ordering and faults even on revisits.
    with (patch.object(monitor_seek._Slot, "cached", return_value=None),
          patch.object(monitor_seek, "decode", slow)):
        pm.scrub.drag = sm.scrub.drag = "seek"
        move(10)
        wait(lambda: w._seeks.active and sm.seeks.active and entered.is_set())
        for i in range(1, 100):
            move((17*i)%119)
        # Source queues its replacement. Program keeps one live sample
        # and collects the latest cursor position when the worker finishes.
        assert len(trace["worker_calls"]) == 2 and sm.seeks.pending
        assert w._seeks.active and not w._seeks.pending and not w._seeks.batch.cancelled.is_set()
        assert w._seeks.active[0] == w._seeks.serial
        assert abs(s.playhead-((17*99)%119)/30) < 1e-6
        seq = p.seq_id
        s.new_sequence("Other")
        assert p.seq_id != seq
        s.switch_sequence(seq)
        assert s.project.seq_id == seq
        pm.scrub.drag = sm.scrub.drag = "seek"
        for i in range(100, 199):
            move(1+(11*i)%110)
        move(60)
        assert len(trace["worker_calls"]) == 2
        release()
        check_cut()
        assert w._seeks.discarded and sm.seeks.discarded
        trace["discarded"] = [w._seeks.discarded, sm.seeks.discarded]
        for n in (5, 12, 18, 24, 29, 44, 57, 59, 70):
            pm.scrub.drag = sm.scrub.drag = "seek"
            move(n)
            move(60)
            release()
            check_cut()
        # A failed worker falls back once to the normal synchronous path.
        with patch.object(monitor_seek, "decode", side_effect=IOError("test")) as fault:
            pm.scrub.drag = sm.scrub.drag = "seek"
            move(60)
            release()
            assert fault.called
            check_cut()

        # An old completion after a reset must not change the empty sequence.
        gate.clear()
        entered.clear()
        pm.scrub.drag = sm.scrub.drag = "seek"
        move(24)
        wait(entered.is_set)
        pm.scrub.drag = sm.scrub.drag = None
        s.new_sequence("Blank")
        QTest.qWait(50)
        gate.set()
        drain()
        assert not np.any(w.last_frame[:, :, :3])
        s.switch_sequence(seq)
        QTest.qWait(150)

        # The older Program request completes after a later Source request.
        gate.clear()
        entered.clear()
        pm.scrub.drag = "seek"
        pm.scrub.seek.emit(.5)
        wait(entered.is_set)
        with patch.object(monitor_seek, "decode", original):
            sm.scrub.drag = "seek"
            sm.scrub.seek.emit(2.)
            sm.scrub.drag = None
            sm.scrub.released.emit()
            wait(lambda: not sm.seeks.active)
            assert w._seeks.active and sm.tc.text() == p.clock.show(2.)
            pm.scrub.seek.emit(2.)
            pm.scrub.drag = None
            pm.scrub.released.emit()
            gate.set()
            drain()
            check_cut()

        # Closing with a worker still busy must leave no GUI callback.
        gate.clear()
        entered.clear()
        pm.scrub.drag = sm.scrub.drag = "seek"
        move(40)
        wait(entered.is_set)
        s.dirty = False
        w.close()
        assert w._seeks.closed and sm.seeks.closed
        gate.set()
        wait(lambda: not any(t.name.startswith("monitor-seek") for t in threading.enumerate()))
        assert not any(q.active or q.pending or q.timer.isActive() for q in (w._seeks, sm.seeks))
finally:
    gate.set()
    trace.update(ui_p95=float(np.percentile(trace["ui_ms"], 95)) if trace["ui_ms"] else None,
                 release_p95=float(np.percentile(trace["release_ms"][:10], 95)) if trace["release_ms"] else None)
    (out/"seek-trace.json").write_text(json.dumps(trace, indent=2))
print("PASS 200 targets, sequence reset, cut, failure and close", trace["ui_p95"], trace["release_p95"])
print("FAILS: 0")
