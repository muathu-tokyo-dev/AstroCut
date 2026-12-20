"""Long-only P-85 survey. Run after p68_test and p84_test in a fresh scratch."""
import json
from pathlib import Path
from time import monotonic_ns

import numpy as np
from PyQt6.QtCore import QPoint
from PyQt6.QtTest import QTest

from editor import ffmpeg_utils as fu
from editor.livemix import LiveMix, SR
from editor.model import Project, Clip, default_tracks
from editor.render import Renderer


def four_k(out, memory):
    data = []
    for codec in ("libx264", "libx265"):
        path = str(out / f"{codec}.mp4")
        cmd = [fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
               "testsrc2=size=3840x2160:rate=24:duration=10", "-c:v", codec,
               "-preset", "ultrafast", "-threads", "4", "-g", "24"]
        if codec == "libx265":
            cmd.extend(["-x265-params", "pools=4:log-level=error"])
        fu.run(cmd+[path], check=True, timeout=300)
        for layers in (1, 3):
            p = Project(width=3840, height=2160, fps=24, tracks=default_tracks(3))
            p.media[path] = fu.probe(path)
            for i, tr in enumerate(p.tracks_of("video")[:layers]):
                for t in (0, 5):
                    p.clips.append(Clip("video", tr.id, t, 5, in_point=5-t, path=path,
                                        opacity=1. if i == layers-1 else .4))
            r = Renderer()
            try:
                for n in (0, 119, 120, 121):
                    for width in (1280, 640):
                        start = monotonic_ns()
                        image, arr = r.render(p, n/24, width, width*9//16)
                        end = monotonic_ns()
                        copied = arr.copy()
                        done = monotonic_ns()
                        data.append(dict(codec=codec, frame=n, layers=layers, source=[3840, 2160],
                                         width=width, elapsed_ms=(end-start)/1e6, timeout=end-start > 5e9,
                                         bytes_per_s=int(copied.nbytes*1e9/max(1, done-end)),
                                         memory=memory(), readers=len(r.readers), stats=r.stats.copy(),
                                         black=not bool(np.any(copied[:, :, :3]))))
            finally:
                r.clear()
    return data


class Sink:
    def __init__(self):
        self.pulses = []
        self.frames = 0

    def setVolume(self, level):
        self.level = level

    def start(self):
        return self

    def reset(self):
        self.frames = 0

    def bytesFree(self):
        return SR*4

    bufferSize = bytesFree

    def write(self, data):
        pcm = np.frombuffer(data, np.int16).reshape(-1, 2)
        self.pulses.extend((np.flatnonzero(abs(pcm[:, 1]) > 5000)+self.frames).tolist())
        self.frames += len(pcm)
        return len(data)


def sync(out):
    p = Project(width=160, height=90, fps=30)
    track = p.tracks_of("audio")[0]
    track.output_bus = "2"
    p.submixes = {"2": {"fx": "Swap Channels", "output": "3"}, "3": {"fx": "Invert Polarity"}}
    live = LiveMix(str(out))
    stem = np.zeros((120*SR, 2), dtype=np.float32)
    stem[SR//2::SR, 0] = .5
    live.stems = {track.id: stem}
    live._sink = sink = Sink()
    r = Renderer()
    v = p.tracks_of("video")[0]
    for i in range(120):
        p.clips.append(Clip("color", v.id, i+.5, 1/30, fill="#ffffff"))
    flashes = []
    try:
        live.start(p, 0.)
        for i in range(120):
            if i:
                live._pump()
            for n in (30*i+14, 30*i+15, 30*i+16):
                image, arr = r.render(p, n/30, 160, 90)
                if arr[45, 80, 1] > 127:
                    flashes.append(n)
        assert SR == 48000 and len(flashes) == 120 and sink.pulses == [n*1600 for n in flashes]
        return dict(flashes=flashes, samples=sink.pulses, rate=SR, position=live.position(), buses=2)
    finally:
        live.release()
        r.clear()


def timeline(w):
    p, tl = w.s.project, w.timeline
    p.tracks = default_tracks(8)
    p.clips = [Clip("color", t.id, float(n), 1., fill="#376f9e")
               for t in p.tracks_of("video") for n in range(125)]
    w.s.structure()
    QTest.qWait(100)
    values = []
    for i in range(100):
        start = monotonic_ns()
        tl.set_zoom(45+i%10*4)
        tl.offset = float(i)
        tl.repaint()
        values.append((monotonic_ns()-start)/1e6)
    return dict(count=len(p.clips), times_ms=values, p95_ms=float(np.percentile(values, 95)))


def layout(w, out):
    rows = []
    for width, height in ((1366, 768), (1920, 1080)):
        for scale in (1, 1.25, 1.5):
            w.resize(round(width/scale), round(height/scale))
            QTest.qWait(150)
            logical = [w.width(), w.height()]
            shot = w.grab()
            physical = [round(n*scale) for n in logical]
            name = f"Editing-{width}-{int(scale*100)}.png"
            assert shot.scaled(*physical).save(str(out/name))
            widgets = {}
            for key in ("source", "program", "timeline", "project_panel", "meter"):
                widget = getattr(w, key)
                pos = widget.mapTo(w, QPoint())
                widgets[key] = [pos.x(), pos.y(), widget.width(), widget.height(), widget.isVisible()]
            rows.append(dict(target=[width, height], logical=logical, physical=physical, png=name,
                             scale_simulated=scale, dpr=w.devicePixelRatioF(), dpi=w.logicalDpiX(),
                             font=w.font().toString(), widgets=widgets))
    return rows


def survey(w, out, memory):
    result = {}
    try:
        result["B"] = four_k(out, memory)
        result["C"] = {}
        for name in ("p68", "p84"):
            path = out.parent/name/"acceptance.json"
            result["C"][name] = json.loads(path.read_text(encoding="utf8"))
        result["D"] = sync(out)
        result["E"] = layout(w, out)
        result["timeline"] = timeline(w)
        assert not any(r["black"] or r["timeout"] for r in result["B"])
    except Exception as error:
        result["error"] = repr(error)
        raise
    finally:
        (out/"survey.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
