"""P-130/132. Cancel a superseded demux, scrub both monitors and play after seeking."""
import json
import os
import sys
from concurrent.futures import CancelledError
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2]) / "out" / "p130"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import monitor_seek as ms, ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.panels import playback_diagnostics as diagnostics
from editor.model import Clip
from editor.render import CvReader, Renderer, image_view
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
source = os.getenv("ASTROCUT_P123_SOURCE")
path = source or str(out.parents[1]/"sample.mp4")
media = fu.probe(path)
n = 1193 if source else 150
slot = ms._Slot()
batch = ms._Batch([ms.Target.make("v",path,30,n/30,960,avc=True)],slot)
reader = slot.open(batch[0])
assert reader.avc
real = reader.cap.seek


def interrupt(index):
    real(index)
    batch.cancelled.set()


with patch.object(reader.cap,"seek",interrupt), patch.object(CvReader,"_open_cv",side_effect=AssertionError):
    try:
        ms.decode(batch)
    except CancelledError:
        pass
    else:
        raise AssertionError("obsolete seek was not interrupted")
    assert slot.reader is None and not reader.cap.isOpened()

# Exercise the real worker entry, including discardable pictures, backwards
# seeks, the next frame after transfer and recovery after a native error.
from editor import avc_native

if avc_native.supported() and os.getenv("ASTROCUT_NATIVE_AVC") != "0":
    ref = CvReader(path, 30, 960, avc=True)
    try:
        for index in (n, n + 1, 70, 71, 132, 133):
            item = ms.Target.make("v", path, 30, index/30, 960, avc=True)
            actual = ms.decode(ms._Batch([item], slot))["v"]
            assert np.array_equal(actual, ref.frame_at(index/30))
            assert slot.reader.cap.native and slot.reader.cap.index == index + 1
        with patch.object(avc_native.Decoder, "decode", side_effect=ValueError("injected")):
            assert np.array_equal(slot.reader.frame_at(134/30), ref.frame_at(134/30))
        assert slot.reader.avc and slot.reader.cap.native_failed
        assert np.array_equal(slot.reader.frame_at(135/30), ref.frame_at(135/30))
        slot.clear()
        with patch.dict(os.environ, ASTROCUT_NATIVE_AVC="0"):
            assert np.array_equal(ms.decode(ms._Batch([item], slot))["v"], ref.frame_at(133/30))
            assert slot.reader.avc and slot.reader.cap.native is None
        print("PASS native AVC, seek, continuation, exact fallback and opt-out")
    finally:
        ref.close()
        slot.clear()
        avc_native.trim()

from editor import native_core as core, render

if core._lib is not None:
    assert core._lib.ac_version() == 1
    with patch.dict(os.environ, ASTROCUT_CORE="0"):
        assert core._open() is None
    assert core._open(out/"not-installed.dll") is None
    with patch.object(core.c, "CDLL") as fake:
        fake.return_value.ac_version.return_value = 99
        assert core._open() is None

if core.reverse is not None:
    def window(stride, impl, end=205):
        r = CvReader(path, 30, 320, avc=True)
        block = render._Backfill(r, stride)
        try:
            with patch.object(core, "reverse", impl):
                return [block.get(k).copy() for k in range(end, 1, -stride)]
        finally:
            block.close()
            r.close()

    for stride in (1, 2, 3, 4, 8):
        reference = window(1, None)
        assert np.array_equal(window(stride, core.reverse), reference[::stride])
        assert np.array_equal(window(stride, None), reference[::stride])
    seen = []
    core.reverse.fill(iter(range(4)), lambda frame, width: frame, lambda: bool(seen),
                      lambda i, f: seen.append(i), 0, 3, 1, 320)
    assert seen == [0]
    print("PASS native reverse FIFO, stride and cancellation")

w = MainWindow()
w.resize(1366,768)
w.show()
p = w.s.project
p.width,p.height = media.width,media.height
p.media[path] = media
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,media.duration,path=path))
w.s.structure()
sm,pm = w.source,w.program
sm.load(media)
QTest.qWait(220)
report = dict(target=n, released=[], playback=[])


def drained():
    return not (w._render_timer.isActive() or w._seeks.active or sm.seeks.active)


try:
    # A deferred direct seek must not enter the decoder on the GUI thread.
    # Block a real request, change the sequence and confirm stale pixels cannot publish.
    import threading
    started, resume = threading.Event(), threading.Event()
    original = ms.decode
    def delayed(batch):
        assert threading.current_thread() is not threading.main_thread()
        started.set()
        assert resume.wait(5.)
        return original(batch)
    # Releasing at the same position reuses the running job. A change
    # of file identity, source, raster or destination must not match it.
    from dataclasses import replace
    with patch.object(ms, "decode", side_effect=delayed) as worker:
        pm.scrub.drag = "seek"
        w.s.set_playhead(1.)
        end = perf_counter()+3
        while not started.is_set() and perf_counter()<end:
            QTest.qWait(3)
        try:
            assert started.is_set()
            task = w._seeks.batch
            target, = task
            for change in (dict(seconds=1.5), dict(proxy=True), dict(width=128), dict(stamp=(0,0,0))):
                assert not w._seeks.finish_drag([replace(target, **change)], lambda x: None)
            pm.scrub.drag = None
            pm.scrub.released.emit()
            QTest.qWait(25)
            assert w._seeks.batch is task and not task.cancelled.is_set() and not w._seeks.pending
        finally:
            resume.set()
        while not drained() and perf_counter()<end:
            QTest.qWait(4)
        assert drained() and worker.call_count == 1 and w._seeks._dispatcher is None
        assert w._seeks.slot.reader.last_idx == 30
    print("PASS reuse only the exact drag target on release")
    # Moving faster than decode must not starve the monitor. Preserve one
    # sample while dragging and collapse intermediate targets into the last.
    started.clear()
    resume.clear()
    with patch.object(ms, "decode", side_effect=delayed) as worker:
        pm.scrub.drag = "seek"
        w.s.set_playhead(.5)
        end = perf_counter()+5
        while not started.is_set() and perf_counter()<end:
            QTest.qWait(3)
        try:
            assert started.is_set()
            task = w._seeks.batch
            for pos in (.6, .7, .8):
                w.s.set_playhead(pos)
                QTest.qWait(4)
            assert not task.cancelled.is_set() and not w._seeks.pending
        finally:
            resume.set()
        while not drained() and perf_counter()<end:
            QTest.qWait(4)
        assert drained() and worker.call_count == 2 and w._seeks.slot.reader.last_idx == 24
        pm.scrub.drag = None
        pm.scrub.released.emit()
        while not drained() and perf_counter()<end:
            QTest.qWait(4)
        assert drained() and w.s.playhead == .8
    print("PASS uninterrupted drag sample, latest position and exact release")
    started.clear()
    resume.clear()
    with patch.object(ms, "decode", delayed):
        w.renderer.clear()
        w.s.set_playhead(2.)
        end = perf_counter()+3
        while not started.is_set() and perf_counter()<end:
            QTest.qWait(3)
        assert started.is_set()
        original_id = p.seq_id
        try:
            # GUI work must still run while the cold decode is stalled.
            assert w._seeks._dispatcher is not None
            ticks = []
            QTimer.singleShot(10, lambda: ticks.append(perf_counter()))
            start = perf_counter()
            while not ticks and perf_counter()-start < 1.:
                app.processEvents()
            assert ticks and not resume.is_set() and w._seeks.active
            print("GUI timer during blocked direct seek (ms)", (ticks[0]-start)*1000)
            w.s.new_sequence("Fresh")
            assert w.s.project.seq_id != original_id
            w.s.set_playhead(.3)
        finally:
            resume.set()
        while not drained() and perf_counter()<end+2:
            QTest.qWait(3)
        assert drained() and w._seeks.discarded and w.s.playhead == .3
        assert w._seeks._dispatcher is None
        w.s.switch_sequence(original_id)
        QTest.qWait(120)
    print("PASS delayed direct seek cannot publish into another sequence")
    for target in (n-40, n-30, n):
        pm.scrub.drag = sm.scrub.drag = "seek"
        for pos in (1, n-15, n-10, target):
            pm.scrub.seek.emit(pos/30)
            sm.scrub.seek.emit(pos/30)
            app.processEvents()
        begin = perf_counter()
        for mon in (pm,sm):
            mon.scrub.drag = None
            mon.scrub.released.emit()
        while not drained() and perf_counter()-begin < 8:
            QTest.qWait(4)
        assert drained()
        pm.view.repaint()
        sm.view.repaint()
        report["released"].append((perf_counter()-begin)*1000)
        assert sm.t == target/30 and w.s.playhead == target/30
        assert w._seeks.take_avc(("wrong",), sm.t) is None
        assert w._seeks.slot.reader.avc and sm.seeks.slot.reader.avc
        with patch.dict(os.environ, ASTROCUT_AVC_SEEK="0"):
            ref = Renderer()
            image, arr = ref.render(p,target/30,*pm.view.render_size)
            assert np.array_equal(w.last_frame,arr)
            ref.clear()
        baseline = CvReader(path,30,1280)
        source_img = sm.view.image.convertToFormat(QImage.Format.Format_RGB32)
        assert np.array_equal(image_view(source_img)[:,:,:3],baseline.frame_at(target/30))
        baseline.close()
    w._settle.stop()
    released = w._seeks.slot.reader
    assert released is not None
    for at in (n, n-60):
        if at != n:
            w.s.set_playhead(at/30)
            w.render_program()
        w._settle.stop()
        w.shuttle = 1.
        start = perf_counter()
        w.play()
        ready = perf_counter()
        assert w.renderer._bridge
        if at == n:
            assert w.renderer.readers[path] is released and w._seeks.slot.reader is None
        records = []
        previous = -1
        try:
            while perf_counter()-start < 1.5:
                QTest.qWait(4)
                if not w.renderer.stream_events:
                    continue
                event = w.renderer.stream_events[-1]
                target = int(event["time"]*30+1e-6)
                if target == previous:
                    continue
                previous = target
                img = pm.view.image
                code = sum(1 << i for i in range(12) if img.pixelColor(
                    int(img.width()*(i+.5)/16),img.height()//12).green()>127) if source else None
                records.append(dict(ms=(perf_counter()-start)*1000, target=target, image=code, event=event))
        finally:
            w.stop()
        report["playback"].append(dict(at=at,call_ms=(ready-start)*1000,frames=records))
        assert len(records)>=12 and any(not r["event"].get("bridge") for r in records)
        if source:
            assert all(r["target"]==r["image"] for r in records), [r for r in records if r["target"]!=r["image"]]
        assert not w.renderer.streams and w.renderer._bridge is None
        assert diagnostics.rows(w.renderer)[0][2] == "PyAV CPU"
    assert w.s.project.media[path] is media

    # Fit stays capped. At Full / 100% both a full plate and a
    # picture-in-picture should retain the same pixels as export.
    hd = str(out/"detail.mp4")
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=s=1280x720:r=30:d=0.4", "-c:v", "libx264", "-pix_fmt", "yuv420p", hd], check=True)
    p.width, p.height, p.fps = 1280, 720, 30
    p.media[hd] = fu.probe(hd)
    track = p.tracks_of("video")[-1].id
    p.clips = [Clip("video", track, 0., .4, path=hd)]
    w.s.structure()
    w.s.set_playhead(0.)
    pm.paused_quality.setCurrentIndex(0)
    pm.zoom.setCurrentIndex(pm.zoom.findData(1.))
    for scale in (1., .28):
        p.clips[0].scale = scale
        w.render_program()
        assert w.renderer.inspect_hd
        expected = Renderer(export=True)
        try:
            _, pixels = expected.render(p, 0., 1280, 720)
            assert np.array_equal(image_view(pm.view.image)[:, :, :3], pixels[:, :, :3])
        finally:
            expected.clear()
    pm.zoom.setCurrentIndex(0)
    w.render_program()
    assert not w.renderer.inspect_hd
finally:
    (out/"handover.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    w.s.dirty = False
    w.close()
print("PASS cancel before fallback, exact Source and Program, Play after random access, handoff and shutdown")
print("FAILS: 0")
