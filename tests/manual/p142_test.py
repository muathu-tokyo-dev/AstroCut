"""60 fps Program paint trace, AVC with AAC and a distinct proxy, simulated PCM clock."""
import json
import os
import sys
from pathlib import Path
from time import perf_counter as now, process_time
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2]) / "out/p142"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out / "guard.ini")
from editor import ffmpeg_utils as fu
from editor.livemix import SR
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.panels.monitors import ProgramView
from editor.playback import StreamReader
from editor.theme import apply_theme

profile = os.getenv("ASTROCUT_P145") == "1"
long = profile or bool(os.getenv("ASTROCUT_60_BENCH"))
width, height, duration, span = (1920, 1080, 24, 240) if long else (640, 360, 6, 45)
base = Path(os.getenv("ASTROCUT_60_DATA", out))
src, proxy = (str(base / n) for n in ("a.mp4", "proxy.mp4"))
if base == out:
    filters = ["drawbox=0:0:iw:ih/6:black:t=fill"]
    for bit in range(12):
        filters.append(f"drawbox={width//16*bit}:0:iw/16:ih/6:white:t=fill:enable='bitand(n,{1<<bit})'")
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            f"testsrc2=size={width}x{height}:rate=60:duration={duration}", "-f", "lavfi", "-i",
            f"sine=frequency=400:sample_rate=48000:duration={duration}", "-vf", ",".join(filters),
            "-c:a", "aac", "-c:v", "libx264", "-g", "240", "-sc_threshold", "0",
            "-preset", "veryfast", src], check=True)
    fu.run([fu.FFMPEG, "-v", "error", "-i", src, "-vf",
            "scale=iw/2:ih/2,drawbox=iw*0.875:0:iw/16:ih/6:white:t=fill",
            "-c:v", "libx264", "-g", "8", "-bf", "0", "-preset", "veryfast",
            "-c:a", "copy", proxy], check=True)


class Sink:
    def start(self):
        self.started = now()
        self.written = 0
        self.sound = False
        return self

    def setVolume(self, value):
        pass

    def bytesFree(self):
        return self.bufferSize() - 4*max(0, self.written - int((now()-self.started)*SR))

    def bufferSize(self):
        return 4*(SR//8)

    def write(self, data):
        self.written += len(data)//4
        self.sound |= any(data)
        return len(data)

    def reset(self):
        pass


def paint(view, event):
    before = now()
    original(view, event)
    if view is not w.program.view or not w.playing or not w.live.running:
        return
    stamp = now()
    timings["paint"].append((stamp-before)*1000)
    im = view.image

    def bit(i):
        return im.pixelColor(int(im.width()*(i+.5)/16), im.height()//12).green() > 127

    n = sum(int(bit(i)) << i for i in range(12))
    target = int(w.s.playhead*60+1e-6)
    rows.append(dict(target=target, code=n, proxy=bit(14), ms=(stamp-started)*1000,
                     drift_ms=(w.live.position()-n/60)*1000))
    if target >= start+span-1:
        loop.quit()


def launch(reader, t):
    launches.append(t)
    return start_stream(reader, t)


def fetch(reader, *args, **kwargs):
    t = now()
    try:
        return decode(reader, *args, **kwargs)
    finally:
        waits.append((now()-t)*1000)


def measured(name, fn):
    def call(*args, **kwargs):
        t = now()
        try:
            return fn(*args, **kwargs)
        finally:
            if "w" in globals() and w.playing:
                timings[name].append((now()-t)*1000)
    return call


from editor.timeline import TimelineCanvas, wave_key
timings = {key: [] for key in ("tick", "render", "timeline", "paint", "timecode")}
app = QApplication(sys.argv)
apply_theme(app)
class Window(MainWindow):
    _tick = measured("tick", MainWindow._tick)
    render_program = measured("render", MainWindow.render_program)
    _sync_timecode = measured("timecode", MainWindow._sync_timecode)


w = Window()
w.resize(1600, 940)
w.show()
p = w.s.project
p.width, p.height, p.fps = width, height, 60
p.media[src] = fu.probe(src)
p.media[src].proxy = proxy
for kind in ("video", "audio"):
    p.clips.append(Clip(kind, p.tracks_of(kind)[-1].id, 0., duration, path=src, link_id="av"))
w.s.structure()
sink = w.live._sink = Sink()
w.timeline.zoom_fit()
QTest.qWait(350)
assert p.clock.fps == 60
original, decode = ProgramView.paintEvent, StreamReader.frame_at
start_stream = StreamReader.start
launches = []
results = []
loop = QEventLoop()
timeout = QTimer()
timeout.setSingleShot(True)
timeout.timeout.connect(loop.quit)
with (patch.object(ProgramView, "paintEvent", paint), patch.object(StreamReader, "frame_at", fetch),
      patch.object(StreamReader, "start", launch),
      patch.object(TimelineCanvas, "paintEvent", measured("timeline", TimelineCanvas.paintEvent))):
    if profile:
        w.assets.waves[wave_key(src)] = np.linspace(.05, .9, duration*200)
    for mode in (("master", "proxy", "cuts") if profile else ("master", "proxy")):
        use = mode == "proxy"
        if mode == "cuts":
            # Six contiguous edits with unique clip IDs, preserving the source clock.
            p.clips = [c for c in p.clips if c.kind == "audio"]
            for n in range(6):
                p.clips.append(Clip("video", p.tracks_of("video")[-1].id, n*1.5, 1.5,
                                    path=src, in_point=n*1.5))
            w.s.structure()
        for start in ((0,) if mode == "cuts" else (0, 1171 if long else 271)):
            if profile:
                span = 480 if mode == "cuts" else (240 if start else 720)
            w._toggle_proxy(use)
            w.s.set_playhead(start/60)
            w.request_render()
            QTest.qWait(300)
            w._settle.stop()
            rows, waits = [], []
            launches.clear()
            for values in timings.values():
                values.clear()
            w.shuttle = 1.
            started, cpu = now(), process_time()
            w.play()
            returned = (now()-started)*1000
            timeout.start(20000)
            loop.exec()
            timeout.stop()
            elapsed = now()-started
            cpu = (process_time()-cpu)/elapsed
            skipped = w.program.dropped.count
            w.stop()
            codes = {r["code"] for r in rows}
            wrong = sum(r["code"] != r["target"] or r["proxy"] != use for r in rows)
            unique = [r for i,r in enumerate(rows) if not i or rows[i-1]["code"] != r["code"]]
            gaps = np.diff([r["ms"] for r in unique])
            stats = dict(proxy=use, start=start, expected=span, returned_ms=returned, first_ms=rows[0]["ms"],
                         motion_ms=unique[1]["ms"], distinct=len(codes), wrong=wrong, skips=skipped,
                         missing=len(set(range(start, start+span))-codes), repeats=len(rows)-len(unique),
                         gap95_ms=float(np.percentile(gaps, 95)), max_gap_ms=float(max(gaps)),
                         fetch95_ms=float(np.percentile(waits or [0], 95)), python_cores=cpu,
                         drift95_ms=float(np.percentile([abs(r["drift_ms"]) for r in rows], 95)),
                         audio=sink.sound)
            stats.update(mode=mode, launches=len(launches), over_two=int(np.sum(gaps > 2000/60)))
            for name, values in timings.items():
                stats[name+"_p95"] = float(np.percentile(values or [0], 95))
                stats[name+"_count"] = len(values)
            print(stats, flush=True)
            results.append(dict(summary=stats, rows=rows, fetch_ms=waits, timings={k:v[:] for k,v in timings.items()}))
            (out/"trace.json").write_text(json.dumps(results, indent=2))
            QTest.qWait(100)
w.s.dirty = False
w.close()
QTest.qWait(100)
assert all(x["summary"]["audio"] and not x["summary"]["wrong"] and
           x["summary"]["distinct"] >= x["summary"]["expected"]*.80 for x in results)
print("FAILS: 0")
