"""P-85. Frame-coded offscreen trace. Run through run_all.sh, never on hardware."""
import ctypes
import threading
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
from pathlib import Path
from time import monotonic_ns as now, time
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import QT_VERSION_STR
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2]) / "out" / "p85"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out / "p85.ini")
from editor import ffmpeg_utils as fu, playback
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.panels.monitors import ProgramView
from editor.render import CvReader
from editor.theme import apply_theme

pair_data = os.getenv("ASTROCUT_P118_DATA")
long = os.getenv("ASTROCUT_P85_BASELINE") == "1" or bool(pair_data)
width, height, duration = (1920, 1080, 60) if long else (640, 360, 5)
src, proxy = (str(out / name) for name in ("a.mp4", "proxy.mp4"))
targets = random.Random(7).sample(range(1800), 60)
app = QApplication(sys.argv)
apply_theme(app)
assert app.platformName() == "offscreen" and not playback.hw_args() and not fu.available_encoders()


def make():
    unit = width // 16
    filters = ["drawbox=0:0:iw:ih/6:black:t=fill"]
    for bit in range(12):
        filters.append(f"drawbox={unit*bit}:0:{unit}:ih/6:white:t=fill:enable='bitand(n,{1<<bit})'")
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
            f"testsrc2=size={width}x{height}:rate=30:duration={duration}", "-vf", ",".join(filters),
            "-c:v", "libx264", "-g", "240", "-sc_threshold", "0", "-preset", "veryfast", src], check=True)
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-i", src, "-vf",
            "scale=iw/2:ih/2,drawbox=iw*0.875:0:iw/16:ih/6:white:t=fill",
            "-c:v", "libx264", "-g", "8", "-bf", "0", "-preset", "veryfast", proxy], check=True)


def clock(image, rect=None):
    # Use the painted QImage, never the requested time or MainWindow.last_frame.
    r = rect or image.rect()

    def bit(i):
        return image.pixelColor(int(r.x()+r.width()*(i+.5)/16), int(r.y()+r.height()/12)).green() > 127

    return sum(int(bit(i)) << i for i in range(12)), bit(14)


def replay(rows):
    result = dict(correct=0, coalesced=0, wrong=0, repeated=0, stale=0, timeout=0)
    last = None
    for row in rows:
        if row.get("discarded"):
            result["stale"] += 1
        elif row.get("coalesced"):
            result["coalesced"] += 1
        elif "paint_end" not in row:
            result["timeout"] += 1
        else:
            actual = row["sequence"], row["image"], row["proxy_bit"]
            good = actual == (row["sequence"], row["target"], row["proxy"])
            result["correct" if good else "wrong"] += 1
            result["repeated"] += int(not good and last == actual and row["image"] < row["target"])
            last = actual
    return result


def stats(rows):
    ok = [r for r in rows if r.get("correct_ns") is not None]
    data = dict(count=len(rows), **replay(rows))
    if ok:
        for key, start, end in (("total", "requested", "correct_ns"), ("queue", "requested", "render_start"),
                                ("render_incl_decode", "render_start", "render_end"),
                                ("paint", "paint_start", "paint_end")):
            data[key] = percentiles([(r[end]-r[start])/1e6 for r in ok])
        data["decode"] = percentiles([sum(b-a for a, b in r["decode"])/1e6 for r in ok])
    return data


def percentiles(values):
    return dict(zip(("p50", "p95", "max"), np.percentile(values, [50, 95, 100]).round(3).tolist()))


def working_set():
    if os.name == "nt":
        values = (ctypes.c_size_t*10)()
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(values), ctypes.sizeof(values)):
            return dict(current=values[2], peak=values[1])


class Window(MainWindow):
    active = None
    tracing = False
    serial = 0

    def request(self, n):
        t = now()
        if self.active is not None and "paint_end" not in self.active:
            self.active["coalesced"] = True
        self.serial += 1
        self.active = dict(id=self.serial, sequence=self.s.project.seq_id, target=n, requested=t,
                           proxy=self.renderer.use_proxy, decode=[])
        return self.active

    def render_program(self):
        if self.tracing and self.playing:
            self.play_rows.append(self.request(int(self.s.playhead*30+1e-6)))
        r = self.active
        if r is None or "render_start" in r:
            return super().render_program()
        r["render_start"] = now()
        super().render_program()
        if not self._seeks.active:
            r.update(render_end=now(), raster=self.program.view.render_size)
        if self.s.project.seq_id != r["sequence"]:
            r["discarded"] = True

    def _render_program(self, prepared=None, *, sample_time=None):
        super()._render_program(prepared, sample_time=sample_time)
        if prepared is not None and self.active is not None:
            self.active.update(render_end=now(), raster=self.program.view.render_size)

    def move_to(self, n):
        row = self.request(n)
        self.s.set_playhead(n/30)
        self.request_render()  # also render repeats of the same target
        return row

    def wait_paint(self):
        row = self.active
        while "paint_end" not in row and now()-row["requested"] < 5_000_000_000:
            app.processEvents()
        self.active = None
        return row


def painted(view, event):
    begin = now()
    original_paint(view, event)
    end = now()
    row = w.active
    if view is w.program.view and row and "render_end" in row and "paint_end" not in row:
        code, flag = clock(view.image)
        row.update(paint_start=begin, paint_end=end, image=code, proxy_bit=flag)
        if code == row["target"] and flag == row["proxy"] and not row.get("discarded"):
            row["correct_ns"] = end


def timed(fn):
    def call(reader, *args):
        row = w.active
        t = now()
        try:
            return fn(reader, *args)
        finally:
            if row is not None:
                row["decode"].append([t, now()])
                row.setdefault("threads", []).append(threading.current_thread().name)
    return call


def reproduce():
    d = w.program.dropped
    d.reset()
    d.frame(119)
    w.move_to(119)
    first = w.wait_paint()
    d.frame(120)
    with patch.object(CvReader, "frame_at", lambda reader, t: decode(reader, 119/30)):
        w.move_to(120)
        wrong = w.wait_paint()
    view = w.program.view
    assert clock(view.grab().toImage(), view.target_rect()) == (119, False)
    assert w.s.playhead == 4 and d.count == 0 and wrong["image"] == 119
    merged = w.move_to(121)
    w.move_to(120)
    fixed = w.wait_paint()
    assert clock(view.grab().toImage(), view.target_rect()) == (120, False)
    rows = [first, wrong, merged, fixed]
    saved = json.loads(json.dumps(rows))
    assert replay(rows) == replay(saved) == dict(correct=2, wrong=1, repeated=1, coalesced=1, stale=0, timeout=0)
    extra = replay([dict(fixed, discarded=True), {}])
    assert extra["stale"] == extra["timeout"] == 1
    assert all(fixed[a] <= fixed[b] for a, b in zip(
        ["requested", "render_start", "render_end", "paint_start"],
        ["render_start", "render_end", "paint_start", "paint_end"]))
    print("PASS 120 requested / 119 painted / 0 skipped; replay", replay(saved))
    return dict(rows=rows, counts=replay(rows), dropped=d.count)


def record():
    report.update(memory_bytes=working_set(), elapsed_s=(now()-start)/1e9)
    temp = out / "writing.json"
    temp.write_text(json.dumps(report, ensure_ascii=False), encoding="utf8")
    temp.replace(out / "baseline.json")


def run_a(index):
    sample = dict(run=index, groups=[])
    report["A"].append(sample)
    for use in (False, True):
        w._toggle_proxy(use)
        for q in (0, 1):
            w.program.paused_quality.setCurrentIndex(q)
            QTest.qWait(50)
            group = dict(proxy=use, quality=["Full", "1/2"][q], cold=[], warm=[])
            sample["groups"].append(group)
            for n in targets:
                w.renderer.clear()
                for mode in ("cold", "warm"):
                    w.move_to(n)
                    row = w.wait_paint()
                    if pair_data:
                        # Sample only after paint_end. The paired harness uses this same code on both builds.
                        reader = w.renderer.readers.get(proxy if use else src)
                        row.update(raster_sha256=hashlib.sha256(w.last_frame).hexdigest(),
                                   avc=bool(getattr(reader, "avc", False)),
                                   discarded_packets=getattr(getattr(reader, "cap", None), "skipped", 0))
                    group[mode].append(row)
            for mode in ("cold", "warm"):
                group[mode+"_ms"] = stats(group[mode])
            group["memory_bytes"] = working_set()
            print("A", index, use, q, group["cold_ms"], flush=True)
            record()
    w._toggle_proxy(False)
    w.program.paused_quality.setCurrentIndex(0)
    sample["backward"] = []
    for n in (960, 959, 947, 923, 899, 887, 886):
        w.move_to(n)
        sample["backward"].append(w.wait_paint())
    sample["drag"] = [w.move_to(n) for n in targets]
    w.wait_paint()
    w.move_to(0)
    w.wait_paint()
    w._settle.stop()
    w.shuttle = 1.
    w.play_rows = []
    w.tracing = True
    begin = now()
    w.play()
    ready = now()
    while w.playing and now()-ready < 62_000_000_000:
        QTest.qWait(5)
    w.tracing = False
    w.active = None
    w.stop()
    rows = w.play_rows
    first = next((r["correct_ns"] for r in rows if "correct_ns" in r), None)
    motion = next((r["correct_ns"] for r in rows if r["target"] > 0 and "correct_ns" in r), None)
    sample["play"] = dict(expected=1800, startup_ms=(ready-begin)/1e6, rows=rows, counts=replay(rows),
                          first_ms=(first-begin)/1e6 if first else None,
                          motion_ms=(motion-begin)/1e6 if motion else None,
                          skipped=w.program.dropped.count, distinct=len({r["image"] for r in rows if "image" in r}))
    record()


start = now()
report = dict(schema=1, epoch=time(), sha=subprocess.check_output(
    ["rtk", "proxy", "git", "rev-parse", "HEAD"], text=True).strip(),
    script=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), seed=7, codec="libx264", gop=240,
    size=[width, height], fps=30, seconds=duration, qt=QT_VERSION_STR, python=platform.python_version(),
    platform=platform.platform(), targets=targets if long else [119, 120, 121, 120], A=[],
    timing="monotonic ns through ProgramView.paintEvent; decode includes seek/resize or stream wait",
    cache="cold reader cleared, warm immediate repeat, OS uncontrolled",
    hardware="Pending hardware", child_memory="N/A: no per-child sampler in this run")
if pair_data:
    src, proxy = (str(Path(pair_data)/name) for name in ("a.mp4", "proxy.mp4"))
    report["sources"] = [hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in (src, proxy)]
else:
    make()
w = Window()
w.resize(1600, 940)
w.show()
p = w.s.project
p.width, p.height = width, height
p.media[src] = fu.probe(src)
p.media[src].proxy = proxy
p.clips.append(Clip("video", p.tracks_of("video")[0].id, 0., duration, path=src))
w.s.structure()
QTest.qWait(300)
original_paint = ProgramView.paintEvent
decode = timed(CvReader.frame_at)
try:
    with patch.object(ProgramView, "paintEvent", painted), patch.object(CvReader, "frame_at", decode), \
            patch.object(playback.StreamReader, "frame_at", timed(playback.StreamReader.frame_at)):
        report["injection"] = reproduce()
        record()
        if os.getenv("ASTROCUT_P85_SURVEY") == "1":
            from p85_survey import survey
            survey(w, out, working_set)
        if long:
            for i in range(1 if pair_data else 4):
                run_a(i+1)
            assert all(g[m+"_ms"]["correct"] == 60 for a in report["A"] for g in a["groups"]
                       for m in ("cold", "warm"))
except Exception as error:
    report["error"] = repr(error)
    raise
finally:
    record()
    w.s.dirty = False
    w.close()
print("FAILS: 0")
