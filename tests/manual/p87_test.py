"""Byte pressure, retained buffers, source freshness and nested reader teardown."""
import csv
import gc
import os
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2]) / "out" / "p87"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out / "p87.ini")
from editor import ffmpeg_utils as fu
from editor.frame_budget import FrameBudget
from editor.render import CvReader, Renderer
from editor.session import Session

app = QApplication(sys.argv)
src = str(Path(sys.argv[2])/"sample.mp4")
size = 320*180*3
pool = FrameBudget(2*size)
a, b = [CvReader(src, 30, 320, pool) for _ in range(2)]
held = a.frame_at(0)
ref = held.copy()
b.frame_at(.5)
a.frame_at(1/30)
assert 0 not in a.cache and len(b.cache) == 1
a.frame_at(0)
assert 15 not in b.cache and b.frame_at(.5) is b.last
assert pool.total == pool.limit and pool.evicted > 0
with ThreadPoolExecutor(2) as workers:
    def load(r):
        for n in range(40):
            assert r.frame_at(n/30) is not None
    list(workers.map(load, (a, b)))
assert pool.total <= pool.limit
a.close()
b.close()
assert pool.total == 0 and np.array_equal(held, ref)
forgotten = CvReader(src, 30, 320, pool)
forgotten.frame_at(0)
del forgotten
gc.collect()
assert not pool.total

r = Renderer(budget=pool)
for turn in range(20):
    s = Session()
    p = s.project
    p.width, p.height = 640, 360
    p.media[src] = fu.probe(src)
    clips = s.place_media(src, 0.)
    s.select([c.id for c in clips])
    assert s.nest_selected("Child")
    image, arr = r.render(p, turn/30, 320, 180)
    stats = r.cache_stats()
    assert stats["readers"] == stats["nests"] == 1 and stats["in_use"] > 0, stats
    assert stats["reclaimable"] <= pool.limit
    old = list(r.readers.values())
    if turn%2:
        assert r.close_idle(-1) == 1
    r.clear()
    assert not any(reader.cap.isOpened() for reader in old)
    assert not r.readers and not r._nests and not pool.total and arr.max() > 0
print("PASS LRU, worker references, nested projects x20")

# A changed source at the same name cannot return an old decoder.
path = out/"replacement.mp4"
path.write_bytes(Path(src).read_bytes())
s = Session()
p = s.project
p.media[str(path)] = fu.probe(str(path))
s.place_media(str(path), 0.)
r.render(p, 0, 320, 180)
before = next(iter(r.readers.values()))
before.cap.release()  # allow the fixture to replace the locked file on Windows
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=640x360:r=30:d=1",
        "-c:v", "libx264", str(path)], check=True)
image, arr = r.render(p, 0, 320, 180)
assert next(iter(r.readers.values())) is not before and arr[:, :, 2].mean() > 240
r.clear()

rows = []
long = os.getenv("ASTROCUT_P87_BENCH") == "1"
for label, width, fps, seconds in ([("A", 1920, 30, 60), ("B", 3840, 24, 10)] if long else [("quick", 640, 30, 4)]):
    video = str(out/f"{label}.mp4")
    filters = ["drawbox=0:0:iw:ih/6:black:t=fill"]
    for i in range(12):
        filters.append(f"drawbox={i*width//16}:0:{width//16}:ih/6:white:t=fill:enable='bitand(n,{1<<i})'")
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
            f"testsrc2=size={width}x{width*9//16}:rate={fps}:duration={seconds}",
            "-vf", ",".join(filters), "-c:v", "libx264", "-g", "240", "-sc_threshold", "0",
            "-preset", "veryfast" if label == "A" else "ultrafast", video], check=True)
    for pair, order in enumerate(("AB", "BA", "AB", "BA") if long else ("AB",)):
        for variant in order:
            budget = FrameBudget(1 << 30 if variant == "A" else 256 << 20)
            reader = CvReader(video, fps, 960, budget)
            try:
                for delta in (1, 12, 24):
                    for start in ([45, 78, 130, 175, 221] if long else [60]):
                        reader.frame_at(start/fps)
                        t = time.perf_counter_ns()
                        frame = reader.frame_at((start-delta)/fps)
                        ms = (time.perf_counter_ns()-t)/1e6
                        h, w = frame.shape[:2]
                        code = sum(1 << i for i in range(12) if frame[h//12, int((i+.5)*w/16), 1] > 127)
                        assert code == start-delta, (label, delta, code, start)
                        rows.append(dict(sample=label, pair=pair, variant=variant, fps=fps, width=width,
                                         start=start, back=delta, code=code, elapsed_ms=ms,
                                         **budget.snapshot([reader])))
            finally:
                reader.close()
            assert budget.total == 0
with (out/"cache.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
print("PASS source replaced, coded backward steps", len(rows))
print("FAILS: 0")
