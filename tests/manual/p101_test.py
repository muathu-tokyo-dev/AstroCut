"""Repeatable CPU seek probe. ASTROCUT_P101_DATA points at the P85 synthetic A pair."""
import hashlib
import json
import os
from pathlib import Path
import random
import sys
from time import perf_counter_ns

import cv2
import numpy as np

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2]) / "out" / "p101"
out.mkdir()
data = os.getenv("ASTROCUT_P101_DATA")
paths = [Path(data) / n for n in ("a.mp4", "proxy.mp4")] if data else [out.parents[1] / "sample.mp4"]
report = []
for path in paths:
    base = {}
    indices = random.Random(7).sample(range(1800), 60) if data else [0, 1, 119, 239]
    targets = indices[:12] if data else indices
    stamp = hashlib.sha256(path.read_bytes()).hexdigest()
    for threads in ([0, 1, 2, 4, 8, 12, 16, 0] if data else [0]):
        runs = []
        for n in targets:
            t = perf_counter_ns()
            cap = (cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, threads])
                   if threads else cv2.VideoCapture(str(path)))
            assert cap.isOpened()
            opened = perf_counter_ns()
            assert cap.set(cv2.CAP_PROP_POS_FRAMES, n)
            seek = perf_counter_ns()
            ok, raw = cap.read()
            ready = perf_counter_ns()
            assert ok
            h, w = raw.shape[:2]
            if w > 960:
                raw = cv2.resize(raw, (960, h*960//w), interpolation=cv2.INTER_AREA)
            end = perf_counter_ns()
            code = hashlib.sha256(raw).hexdigest()
            if data:
                bits = [int(raw[10, (2*i+1)*raw.shape[1]//32, 0] > 128) for i in range(15)]
                assert sum(b << i for i,b in enumerate(bits[:12])) == n and bits[14] == (path.name == "proxy.mp4")
            assert base.setdefault(n, code) == code
            runs.append(dict(n=n, open=opened-t, seek=seek-opened, read=ready-seek, scale=end-ready,
                             total=end-t, sha256=code, effective=cap.get(cv2.CAP_PROP_N_THREADS)))
            cap.release()
        row = dict(source=path.name, sha256=stamp, seed=7, targets=indices, threads=threads,
                   median_ms=np.median([r["total"] for r in runs])/1e6,
                   p95_ms=np.percentile([r["total"] for r in runs],95)/1e6, samples_ns=runs)
        report.append(row)
        print(path.name, threads, runs[0]["effective"], round(row["median_ms"],2), round(row["p95_ms"],2), flush=True)
        (out/"probe.json").write_text(json.dumps(report), encoding="utf8")
print("FAILS: 0")
