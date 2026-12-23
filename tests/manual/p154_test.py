"""P-154. Image lifetime, LRU accounting, invalidation and clipped waveform drawing."""
import gc
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import QRect, QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2])/"out/p154"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import ffmpeg_utils as fu
from editor import monitor_seek
from editor.frame_budget import FrameBudget
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.render import Renderer, image_view, scope_pixels

app = QApplication(sys.argv)
w = MainWindow()
src = str(out.parent.parent/"sample.mp4")
pr = w.s.project
pr.width, pr.height = 1280, 720
pr.media[src] = fu.probe(src)
c = Clip("video", pr.tracks_of("video")[-1].id, 0., 7., path=src)
pr.clips.append(c)
r = w.renderer
w.s.structure()
w.program.paused_quality.setCurrentIndex(0)


def draw(i):
    w.s.set_playhead(i/30.)
    w.render_program()
    assert r.budget.total <= r.budget.limit
    return w.last_frame


held = draw(0)
assert not held.flags.writeable and w.scopes.frame is held
expected = held.copy()
assert held.ctypes.data == int(w.program.view.image.constBits())
# Qt copy-on-write must leave the NumPy view and the cached image intact.
w.program.view.image.fill(0)
assert np.array_equal(held, expected)
assert np.array_equal(draw(0), expected) and r.stats["return"]
draw(1)
c.opacity = .35
assert not np.array_equal(draw(0), expected) and not r.stats.get("return")
c.opacity = 1.
assert np.array_equal(draw(0), expected) and r.stats["return"]
w.program.paused_quality.setCurrentIndex(1)
assert draw(0).shape == (360, 640, 4)
w.program.paused_quality.setCurrentIndex(0)
assert np.array_equal(draw(0), expected)
for n in range(25):
    draw(n)
    assert len(r._preview_frames.cache) <= 12
stats = r.cache_stats()
assert 0 < stats["budgeted"] <= stats["limit"]
assert len(r._preview_frames.cache) == 12
assert not np.array_equal(draw(31), expected)
r.close_idle(-1)
assert not r._preview_frames.cache and r.budget.total == 0
gc.collect()
assert np.array_equal(held, expected)
assert np.array_equal(draw(0), expected) and not r.stats.get("return")
r.clear()
print("PASS immutable scopes, detached Qt writes, opacity, resolution, idle and LRU")

# An unrelated array must be copied even if its dimensions match.
image = QImage(640, 360, QImage.Format.Format_RGB32)
pixels = np.zeros((360,640,4), np.uint8)
assert not np.shares_memory(scope_pixels(image, pixels), pixels)
small = Renderer(budget=FrameBudget(1))
small.repeat_preview = None, None
img, data = small.render(pr, 0., 640, 360)
assert small.budget.total == 0 and not small._preview_frames.cache
small.clear()
print("PASS tiny budget and unrelated pixels")

# No disk/decode work when the slot is idle and the exact image is still cached.
worker = monitor_seek.LatestSeek(w)
target = monitor_seek.Target.make("v", src, 30, 0., 640)
results = []
worker.submit([target], results.append)
worker.tail.result(timeout=5)
worker.collect()
with patch.object(worker.pool, "submit", side_effect=AssertionError("unexpected worker request")):
    worker.submit([target], results.append)
assert results[0]["v"] is results[1]["v"]
from dataclasses import replace
assert worker.slot.cached(replace(target, stamp=(0,0,0))) is None
assert worker.slot.cached(replace(target, width=123)) is None
assert worker.slot.cached(replace(target, seconds=2)) is None
worker.close()
print("PASS idle-only hit, source stamp, dimensions and frame boundaries")

canvas = w.timeline
canvas.resize(1280, 480)
audio = Clip("audio", pr.tracks_of("audio")[0].id, .3, 15., path=src)
wave = np.random.default_rng(7).random(3600)
for scale in (.72, 47., 1200.):
    canvas.pps = scale
    audio.color_label = "#563780" if scale == 1200. else ""
    rect = QRectF(244.25, 0, 1024., 76.)
    strip = QRect(630, 0, 23, 76)
    samples = []
    for dirty in (None, strip):
        img = QImage(1280, 76, QImage.Format.Format_RGB32)
        img.fill(0)
        painter = QPainter(img)
        painter.setClipRect(strip)
        canvas._paint_wave(painter, audio, wave, rect, dirty)
        painter.end()
        samples.append(image_view(img).copy())
    assert np.array_equal(*samples), scale
    if scale >= 47.:
        green = sum(img.pixelColor(x, y).name() == "#155638"
                    for x in range(strip.left(), strip.right()+1) for y in range(strip.height()))
        assert green > 100, scale
print("PASS dirty region matches full wave at three scales")
(out/"memory.json").write_text(json.dumps(stats, indent=2))
# A late 60 Hz decoder must not publish an older raster as a new frame.
from editor.playback import ahead_limit, AHEAD
assert ahead_limit(30, 960*540*3) == AHEAD
assert ahead_limit(60, 960*540*3) == 16
assert ahead_limit(60, 1920*1080*3) == AHEAD
with patch.object(canvas, "update") as update:
    canvas.pps = 1.
    canvas._ph_t = .1
    canvas._on_playhead(.2)
    assert not update.called
    canvas._on_playhead(1.2)
    assert update.call_count == 1
pr.fps = 60
w.playing = True
w.shuttle = 1.
prior = w.program.view.image
previous = w.last_frame
assert prior is not None
w.program.dropped.reset()
r.stream_events = [dict(late=True, failure="")]
fresh = QImage(640, 360, QImage.Format.Format_RGB32)
fresh.fill(0)
with patch.object(w.previews, "read", return_value=None), patch.object(
        r, "render", return_value=(fresh, image_view(fresh))):
    w.render_program()
    assert w.program.view.image is prior and w.last_frame is previous and w.program.dropped.count == 1
    r.stream_events[0]["late"] = False
    w.render_program()
    assert w.program.view.image is fresh and w.program.dropped.count == 1
w.playing = r.streaming = False
print("PASS bounded queues, subpixel motion, stale presentation and recovery")
w.s.dirty = False
w.close()
print("FAILS: 0")
