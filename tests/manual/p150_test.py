"""Large timeline scheduling and continuous vs discontinuous edits."""
import json
import os
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2])/"out/p150"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project
from editor.playback import StreamReader
from editor.render import Renderer, transition_mods

app = QApplication(sys.argv)
src = str(out.parent.parent/"sample.mp4")
p = Project(width=1280, height=720, fps=60)
p.media[src] = fu.probe(src)
p.media[src].fps = 60
tr = p.tracks_of("video")[-1]
r = Renderer()
r.streaming = True
profile = os.getenv("ASTROCUT_P145") == "1"
count = 1000 if profile else 180
p.clips = [Clip("video", tr.id, i*.5, .5, path=src, in_point=(i%12)*.5) for i in range(count)]
report = {}


def start(s, time):
    s.t0 = time
    s.proc = object()
    s.delivered = True


def close(s):
    s.proc = None


with patch.object(StreamReader, "start", start), patch.object(StreamReader, "close", close):
    for transitions in (False, True):
        r.streaming = True
        if transitions:
            for c in p.clips[1::9]:
                c.trans_in = {"type": "cross", "dur": .2}
        costs = []
        for i in range(12):
            t = (i*9+1)*.5 - .05
            begin = perf_counter()
            r.preroll(p, t)
            mid = perf_counter()
            layers, _ = r._layers(p, t)
            end = perf_counter()
            costs.append([(mid-begin)*1000, (end-mid)*1000])
            assert layers and all(transition_mods(p, c, t)[0] for c, _ in layers)
            assert p.clips[i*9+1].id in {c.id for c, _ in layers} if transitions else len(layers) == 1
        report[str(transitions)] = dict(clips=count, times=costs, median=np.median(costs, axis=0).tolist())
        print("transitions", transitions, report[str(transitions)]["median"])
        r.stop_streams()

    # Same file and track. Only exact continuity at normal speed can share a decoder.
    p.clips = p.clips[:2]
    a, b = p.clips
    for scenario in ("continuous", "offset", "dissolve", "speed", "disabled"):
        a.enabled = scenario != "disabled"
        b.in_point = .5 if scenario != "offset" else 1.
        b.trans_in = {"type": "cross", "dur": .2} if scenario == "dissolve" else None
        b.speed = .5 if scenario == "speed" else 1.
        r.streaming = True
        r.warm(p, 0., timeout=0)
        first = r.streams.get(a.id)
        r.preroll(p, .2)
        r.preroll(p, .5)
        same = first is not None and r.streams.get(b.id) is first
        report[scenario] = same
        if not profile:
            assert same == (scenario == "continuous"), (scenario, same)
        r.stop_streams()
# During a high-rate edit, a new eligible clip should not spawn a
# synchronous FFmpeg process on the UI thread. Other routes stay intact.
p.clips = [Clip("video", tr.id, 1., 1., path=src, in_point=2.)]
p.media[src].fps = 60
for eligible, gpu, speed in [(True, False, 1.), (False, False, 1.), (True, True, 1.), (True, False, 2.)]:
    r.streaming = True
    with (patch("editor.render.avc_seek.eligible", return_value=eligible),
          patch("editor.playback.prefer_gpu_avc", return_value=gpu),
          patch.object(StreamReader, "start_avc") as queued,
          patch.object(StreamReader, "start") as launch):
        r.preroll(p, .1, speed=speed)
        if eligible and not gpu and speed == 1.:
            queued.assert_called_once_with(120)
            launch.assert_not_called()
        else:
            launch.assert_called_once_with(2.)
            queued.assert_not_called()
        r.stop_streams()
print("PASS checked AVC preroll and FFmpeg fallback")
# A trimmed parent must schedule on the child clock. At a razor cut
# keep the same decoder and do not silently substitute a new process.
from dataclasses import asdict
inner = [Clip("video", tr.id, i*.5, .5, path=src, in_point=i*.5) for i in range(3)]
sid = p.add_sequence("Action", {"width": p.width, "height": p.height, "fps": 60,
                               "tracks": [asdict(tr)], "clips": [asdict(x) for x in inner]})
nest = Clip("nest", tr.id, 4., 1., seq_ref=sid, in_point=.25)
p.clips = [nest]
r.streaming = True
with (patch.object(StreamReader, "start", start), patch.object(StreamReader, "close", close),
      patch("editor.render.avc_seek.eligible", return_value=False)):
    r.warm(p, 4., timeout=0.)
    stream = r.streams[inner[0].id]
    assert stream.t0 == .25
    r.preroll(p, 4.1)
    r.preroll(p, 4.25)
    assert r.streams[inner[1].id] is stream
    nest.speed = 2.
    assert r._playback_sequence(p, 4.)[0] is p
    nest.speed = 1.
    p.clips.append(Clip("text", tr.id, 4., 1.))
    assert r._playback_sequence(p, 4.)[0] is p
    r.stop_streams()
print("PASS nested timing, reuse, retime and overlay fallback")
(out/"timings.json").write_text(json.dumps(report, indent=2))
# Compare the frozen export lookup with the live renderer at cuts and in
# reverse request order. A nested project must not use the parent index.
from editor.export_layers import ExportLayers
from editor.export_settings import frame_count, seq_frame_times


def check_export_lookup():
    project = Project(width=320, height=180, fps=30)
    tid = project.tracks_of("video")[-1].id
    first = Clip("color", tid, 0., 1., fill="#ff0000")
    second = Clip("color", tid, 1., 1., fill="#0000ff")
    second.trans_in = {"type": "cross", "dur": .2}
    overlay = Clip("text", tid, .25, 1.25, text="Title")
    project.clips = [second, first, overlay]
    live, frozen = Renderer(export=True), Renderer(export=True)
    try:
        frozen.export_layers = ExportLayers(project)
        for t in (0., .25, .89, .9, 1.-1e-9, 1., 1.1, 1.5, 2., .3):
            # Both NumPy views borrow Qt storage. Keep their owners alive
            # until the full byte comparison has finished.
            live_image, a = live.render(project, t, 320, 180)
            frozen_image, b = frozen.render(project, t, 320, 180)
            assert np.array_equal(a, b), t
        assert frozen._layers(Project(), .5) == ([], {})
    finally:
        live.clear()
        frozen.clear()
    for fps in (24., 30000/1001, 60.):
        for mode in ("sampling", "blending"):
            args = (.3, 3.71, fps, 30., mode)
            times = list(seq_frame_times(*args))
            assert len(times) == frame_count(*args[:3])
            assert times == list(seq_frame_times(*args))


check_export_lookup()
print("PASS export layer pixels, independent projects and repeatable pass timing")
print("FAILS: 0")
