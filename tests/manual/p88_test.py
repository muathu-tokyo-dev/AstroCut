"""P-88. Real StreamReader queue with deterministic decoder delivery, plus optional software cuts."""
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p88"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"test.ini")
from editor import playback, ffmpeg_utils as fu
from editor.model import Project, Clip
from editor.render import Renderer

app = QApplication(sys.argv)
src = str(Path(sys.argv[2])/"sample.mp4")
p = Project(width=320, height=180)
p.media[src] = fu.probe(src)
track = p.tracks_of("video")[0].id
p.clips = [Clip("video", track, float(i), 1., path=src, in_point=float(i%3)) for i in range(31)]
report = dict(cuts=[], experiments=[])
r = Renderer()
r.streaming, r.stream_w = True, 320
r.stream_wait = .002


from editor import native_core as core

if core.playback is not None:
    from collections import deque
    for stride in (1, 2, 3, 4):
        for rate in (23.976, 29.97, 50., 59.94, 60.):
            frames = deque((j*stride, object()) for j in range(6))
            original = tuple(frames)
            for target in (-1, 20):
                assert core.playback.take(frames, frames.popleft, 20+target*stride/rate,
                                          20., rate, stride, -1) is None
                assert tuple(frames) == original
            hit = core.playback.take(frames, frames.popleft, 20+(3*stride+.9)/rate,
                                     20., rate, stride, -1)
            assert hit is original[3] and tuple(frames) == original[4:]
    print("PASS native queued picture selection across rates and strides")


class Dummy:
    def kill(self):
        pass

    def wait(self, **kwargs):
        return 0


def start(stream, t):
    stream.restarts += 1
    stream.t0 = t
    stream.proc = Dummy()
    stream.first_latency = None
    stream.last_idx, stream.last = -1, None
    stream.frames.clear()


def deliver(stream, code, index=0):
    frame = np.full((180, 320, 3), code, np.uint8)
    stream.frames.append((index, frame))
    stream.delivered = True
    stream.first_latency = .9


with patch.object(playback.StreamReader, "start", start):
    for i in range(1, 31):
        r.preroll(p, i-1.)
        stream = r.streams[p.clips[i].id]
        for tick in range(27):
            r.preroll(p, i-1+tick/30)
        assert stream.restarts == 1
        deliver(stream, i)
        deliver(stream, i+100, 1)
        r.preroll(p, float(i))
        image, data = r.render(p, float(i), 320, 180)
        assert data[90, 160, 0] == i and not r.stream_events[0]["missing"]
        assert stream.frame_at(i%3+.99/30, 0)[0, 0, 0] == i
        assert stream.frame_at(i%3+1/30, 0)[0, 0, 0] == i+100
        report["cuts"].append(dict(id=i, events=r.stream_events))
    stream.eof = True
    assert stream.frame_at(stream.t0+.4, 0) is stream.last and stream.missing
    r.preroll(p, .5)
    assert not stream.proc
    r.preroll(p, .5, speed=-1)
    assert not r.streams

    cold = playback.StreamReader(src, 30, 1280, 720, 320)
    cold.start(0.)
    for n in range(27):
        assert cold.frame_at(n/30, 0) is None and cold.missing
    assert cold.restarts == 1
    deliver(cold, 42, 27)
    assert cold.frame_at(.9, 0)[0, 0, 0] == 42 and not cold.missing
    cold.close()

    fast = playback.StreamReader(src, 30, 1280, 720, 320)
    fast.stride = 4
    fast.start(0.)
    assert fast.frame_at(1.6, 0) is None
    deliver(fast, 97)
    assert fast.frame_at(1.8, 0)[0, 0, 0] == 97 and fast.restarts == 1
    fast.close()
    # Simulate a queued layer reaching its turn after the shared deadline.
    r._deadline = time.monotonic()-1.
    result = {}
    r._stream_job(p, p.clips[0], 0, 0., result)
    assert r.stream_events[-1]["allowed"] == 0 and r.stream_events[-1]["missing"]
    assert result[p.clips[0].id].frame_at(0.) is None
    r.clear()

# A real 29/30 seek and subframe must not round up to the next frame.
real = playback.StreamReader(src, 30, 1280, 720, 320)
real.start(29/30)
assert real.wait_ready(5)
assert real.frame_at(29.95/30, .5) is not None and real.last_idx == 0
assert real.frame_at(1., .5) is not None and real.last_idx == 1
real.close()
print("PASS 30 cuts, early EOF, shared deadline, 900 ms startup, 29/30 and direction change")


def measure(label, paths, rate, pair, mode):
    project = Project(fps=rate, width=640, height=360)
    track = project.tracks_of("video")[0].id
    for i, path in enumerate(paths):
        project.media[path] = fu.probe(path)
        project.clips.append(Clip("video", track, i*.75, .75, path=path, in_point=i*.25))
    rd = Renderer()
    rd.streaming = True
    rd.stream_w = 640
    rd.cut_scheduler = mode == "B"
    rows = []
    try:
        start = time.monotonic()
        rd.warm(project, 0., timeout=.35 if rd.cut_scheduler else 0.)
        ready = time.monotonic()
        n = 0
        while n < int(2.25*rate):
            t = n/rate
            tick = time.monotonic()
            rd.preroll(project, t)
            image, data = rd.render(project, t, 640, 360)
            rows.append(dict(index=n, ms=(time.monotonic()-tick)*1000, events=rd.stream_events,
                             black=not bool(data[:, :, :3].any())))
            n = max(n+1, int((time.monotonic()-ready)*rate))
            time.sleep(max(0., ready+n/rate-time.monotonic()))
        report["experiments"].append(dict(sample=label, pair=pair, scheduler=mode, rows=rows,
                                          first_ms=(ready-start)*1000+rows[0]["ms"],
                                          skipped=int(2.25*rate)-len(rows), missing=rd.stream_misses))
    finally:
        rd.clear()


if os.getenv("ASTROCUT_P88_BENCH") == "1":
    for label, rate, width in (("A", 30, 1920), ("B", 24, 3840), ("C", 30, 320)):
        paths = []
        for i in range(3 if label == "C" else 1):
            path = str(out/f"{label}{i}.mp4")
            fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={width}x{width*9//16}:rate={rate}:duration=3", "-vf", f"hue=h={120*i}",
                    "-c:v", "libx264", "-g", "240", "-preset", "ultrafast", path], check=True)
            paths.append(path)
        for pair, order in enumerate(("AB", "BA", "AB", "BA")):
            for mode in order:
                measure(label, paths if len(paths) == 3 else paths*3, rate, pair, mode)
(out/"cut-trace.json").write_text(json.dumps(report, indent=2))
print("FAILS: 0")
