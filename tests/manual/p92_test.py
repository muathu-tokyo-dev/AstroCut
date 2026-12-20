"""P-92: compare a single SDR resize through OpenCV UMat, explicitly on CPU."""
import hashlib
import json
import os
import sys
from pathlib import Path
from time import perf_counter_ns as now
from unittest.mock import patch

import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p92"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"p92.ini")
assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
cv2.ocl.setUseOpenCL(False)
assert not cv2.ocl.useOpenCL()
from editor import render, ffmpeg_utils as fu
from editor.model import Clip, Project
from editor.render import Renderer, CvReader

app = QApplication(sys.argv)
resize = cv2.resize
report = dict(seed=7, hardware="Pending hardware", experimental="UMat with OpenCL disabled", runs=[], stages={})
stages = []


def candidate(frame, size, mode):
    if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3:
        return resize(frame, size, interpolation=mode)
    try:
        t0 = now()
        src = cv2.UMat(frame)
        t1 = now()
        result = resize(src, size, interpolation=mode)
        t2 = now()
        dst = result.get()  # includes any synchronization at the host boundary
        t3 = now()
        stages.append([(t1-t0)/1e6, (t2-t1)/1e6, (t3-t2)/1e6])
        return dst
    except cv2.error:
        return resize(frame, size, interpolation=mode)


rng = np.random.default_rng(7)
for i in range(128):
    h, w = 63+i%11, 111+i%29
    shape = h, w, 4 if i%5 == 0 else 3
    frame = rng.integers(0, 256, shape, dtype=np.uint8)
    if i%3 == 0:
        frame[:, :, 0] = np.linspace(0, 255, w, dtype=np.uint8)
    size = (w+15, h+9) if i%2 else (w-25, h-17)
    mode = cv2.INTER_LINEAR if i%2 else cv2.INTER_AREA
    expected = resize(frame, size, interpolation=mode)
    assert np.array_equal(candidate(frame, size, mode), expected)
with patch.object(cv2, "UMat", side_effect=cv2.error("injected")):
    assert np.array_equal(candidate(frame, size, mode), expected)
report["pixel_cases"] = 128
print("PASS 128 exact SDR raster comparisons, gradients, odd edges, alpha bypass and fallback")


def profile(fn, key):
    def timed(*args, **kw):
        begin = now()
        result = fn(*args, **kw)
        buckets[key] = buckets.get(key, 0.)+(now()-begin)/1e6
        return result
    return timed


def measure(name, files):
    global buckets
    p = Project(width=1920, height=1080, fps=24 if name == "B" else 30)
    for i, path in enumerate(files):
        p.media[path] = fu.probe(path)
        tr = p.tracks_of("video")[-1-i]
        clip = Clip("video", tr.id, 0., 1., path=path)
        if i:
            clip.opacity = .55
            clip.scale = .6
            clip.lumetri = {"saturation": 115}
        p.clips.append(clip)
    # Profile inclusive stages before selecting the experimental operation.
    r = Renderer()
    samples = []
    with patch.object(cv2, "resize", profile(resize, "scale")), \
            patch.object(cv2, "cvtColor", profile(cv2.cvtColor, "color")), \
            patch.object(Renderer, "_paint_layer", profile(Renderer._paint_layer, "composite")), \
            patch.object(CvReader, "frame_at", profile(CvReader.frame_at, "reader")):
        for n in range(20):
            buckets = {}
            start = now()
            image, arr = r.render(p, n/p.fps, 1280, 720)
            buckets["total"] = (now()-start)/1e6
            samples.append(buckets)
    r.clear()
    report["stages"][name] = samples
    references = []
    for pair, order in enumerate(("AB", "BA", "AB", "BA")):
        for variant in order:
            r = Renderer()
            timings, hashes = [], []
            stages.clear()
            # Inject only the copy-to-canvas resize, leaving reader and alpha paths alone.
            def trial(frame, size, *args, **kw):
                if size == (1280, 720) and not args and "interpolation" in kw:
                    return candidate(frame, size, kw["interpolation"])
                return resize(frame, size, *args, **kw)
            with patch.object(cv2, "resize", trial if variant == "B" else resize):
                for n in range(20):
                    start = now()
                    image, arr = r.render(p, n/p.fps, 1280, 720)
                    timings.append((now()-start)/1e6)
                    hashes.append(hashlib.sha256(arr).hexdigest())
            r.clear()
            if not references:
                references = hashes
            assert hashes == references
            if variant == "B":
                assert stages
            report["runs"].append(dict(sample=name, pair=pair, variant=variant, times=timings,
                                       p50=float(np.median(timings)), p95=float(np.percentile(timings, 95)),
                                       maximum=max(timings), copy_resize_get_ms=stages.copy(), hashes=hashes))


if os.environ.get("ASTROCUT_P92_DATA"):
    root = Path(os.environ["ASTROCUT_P92_DATA"])
    measure("B", [str(root/"p85/libx264.mp4")])
    measure("C", [str(root/"p84/angle0.mov"), str(root/"p84/angle1.mov")])
report["decision"] = "Keep CPU. No evidence of GPU parity or speed."
(out/"backend.json").write_text(json.dumps(report, indent=2))
print("FAILS: 0")
