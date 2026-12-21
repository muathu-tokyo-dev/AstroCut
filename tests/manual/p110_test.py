"""P-108 to P-113. Program monitor repeat and exact startup bridge."""
import os
from pathlib import Path
import sys
from unittest.mock import patch
import numpy as np
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2]) / "out" / "p110"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor.mainwindow import MainWindow
from editor import ffmpeg_utils as fu, playback
from editor.render import Renderer, CvReader, image_view
from editor.model import Clip
from editor.theme import apply_theme

app = QApplication(sys.argv)

# A downscaled HD original must take the same sampling path in both renderers.
from editor.session import Session
sample = str(Path(sys.argv[2]) / "sample.mp4")
small = Session()
small.new_sequence("SDR", 640, 360, 30)
small.import_files([sample])
small.place_media(sample, 0.)
preview, export = Renderer(), Renderer(export=True)
try:
    for n in (0, 15, 30):
        q, a = preview.render(small.project, n/30, 640, 360)
        r, b = export.render(small.project, n/30, 640, 360)
        assert np.array_equal(a, b), n
finally:
    preview.clear()
    export.clear()
print("PASS downscaled HD preview matches pre-encode pixels")
apply_theme(app)
w = MainWindow()
w.show()
r, p = w.renderer, w.s.project
p.width, p.height = 1280, 720
src = str(Path(sys.argv[2])/"sample.mp4")
proxy = str(out/"alternate.mp4")
fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i","color=red:s=640x360:r=30:d=8",
        "-c:v","libx264",proxy],check=True)
p.media[src] = fu.probe(src)
p.media[src].proxy = proxy
c = Clip("video", p.tracks_of("video")[0].id, 0., 8., path=src)
p.clips.append(c)
w.s.structure()
QTest.qWait(200)

def check(hit):
    w.render_program()
    assert bool(r.stats.get("repeat")) == hit, (r.stats,hit)
    ref = Renderer()
    ref.use_proxy = r.use_proxy
    try:
        image, pixels = ref.render(p, w.s.playhead, *w.program.view.render_size)
        assert np.array_equal(pixels,w.last_frame)
        shown = w.program.view.image.copy()
        assert np.array_equal(pixels,image_view(shown))
    finally:
        ref.clear()

try:
    for proxy_on in (False, True):
        w._toggle_proxy(proxy_on)
        for q in (0,1):
            w.program.paused_quality.setCurrentIndex(q)
            r.clear()
            check(False)
            check(True)
            last = w.program.view.image
            w.s.set_playhead(1.)
            check(False)
            check(True)
            c.opacity = .5
            check(False)
            c.opacity = 1.
            check(False)
            check(True)
            w.s.set_playhead(0.)
            check(False)
            assert w.program.view.image is not last
    print("PASS master/proxy, quality, opacity, pixels, new frame and clear")
    w._toggle_proxy(False)
    w.program.paused_quality.setCurrentIndex(0)
    w.render_program()
    for index in (10, 50):
        w.s.set_playhead(index/30)
        w.render_program()
        reader = r.readers[src]
        assert reader.next_idx == index+1
        def cold(stream,t):
            stream.t0 = t
            stream.proc = object()
        with patch.object(playback.StreamReader,"start",cold):
            w.play()
            assert r._bridge and r._bridge[1] is reader
            stream = r._bridge[0]
            try:
                ref = CvReader(src,30,960)
                for n in range(3):
                    time = (index+n)/30
                    expected = ref.frame_at(time)
                    got = r._bridge_frame(stream,time)
                    assert np.array_equal(got,expected)
                stream.frames.append((1,expected))
                assert r._bridge_frame(stream,time) is got
                assert not stream.frames  # stale frames cannot block a full producer queue
                stream.frames.append((2,expected))
                assert r._bridge_frame(stream,time) is None and r._bridge is None
                assert np.array_equal(stream.frame_at(time,0),expected)
                ref.close()
            finally:
                stream.proc = None
                w.stop()
            assert r._bridge is None
    w.render_program()
    stream = r._stream(p,c)
    # Returning to frame 50 is a cache hit. The decoder itself is at 53.
    assert r.readers[src].last_idx == 50 and r.readers[src].next_idx == 53
    assert r._ready_reader(p,c,stream,w.s.playhead) is None
    w.s.set_playhead(3.)
    w.render_program()
    assert r._ready_reader(p,c,stream,6.) is None
    assert r._ready_reader(p,c,stream,w.s.playhead) is r.readers[src]
    p.media[src].video_format["rate_mismatch"] = True
    assert r._ready_reader(p,c,stream,w.s.playhead) is None
    r.stop_streams()
    print("PASS repeated starts, exact partial queue, handoff, mismatch and teardown")
finally:
    w.s.dirty = False
    w.close()
print("FAILS: 0")
