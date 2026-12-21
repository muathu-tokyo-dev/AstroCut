"""Effect processors, exact linear-light dissolve and 960x540 cost."""
import os
import sys
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PyQt6.QtWidgets import QApplication

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
out = Path(sys.argv[2])/"out/p162"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import effects as fx, fx_registry, render
from editor.model import Clip

app = QApplication(sys.argv)
grid = np.empty((256, 256, 4), np.uint8)
grid[..., :3] = np.arange(256, dtype=np.uint8)[None, :, None]
grid[..., 3] = np.arange(256, dtype=np.uint8)[:, None]
for lut in (np.arange(256, dtype=np.float32)**.85, np.arange(255, -1, -1, dtype=np.float32)):
    straight, alpha = fx._unpremul(grid)
    expected = fx._premul(np.clip(lut+.5, 0, 255).astype(np.uint8)[(straight+.5).astype(np.uint8)], alpha)
    assert np.array_equal(fx._tone(grid, lut), expected)
print("PASS exact alpha tone across 65536 pairs")
sample = np.random.default_rng(25).integers(0, 256, (24, 44, 4), np.uint8)
sample[..., 3] = 255
c = Clip("video", "v", 0., 2.)
# The playback worker must reproduce the same premultiplied pixels as export.
from editor import playback
layer = render.Renderer()
src = np.random.default_rng(91).integers(0, 256, (90, 160, 3), np.uint8)
stream = playback.StreamReader("unused", 60., 160, 90, 160)
layer.streams[c.id] = stream
c.effects = [fx.new_effect(key, key) for key in ("exposure", "gaussian_blur", "gamma")]
stream.frames.append((0, src))
layer._ahead_layer(c, src, 0., .5, prime_until=perf_counter()+1.)
stream.last = stream.frames.popleft()[1]
for value in (1.3, .7):
    c.effects[-1]["params"]["gamma"] = value
    prepared = layer._ahead_layer(c, src, 0., .5)
    normal = render.apply_effects(render.np_to_qimage(src), c, 0., .5)
    assert np.array_equal(render.image_view(prepared), render.image_view(normal))
layer.clear()
print("PASS prepared layer and parameter change match ordinary render")
for key in fx.EFFECT_DEFS:
    assert fx_registry.get("vfx:"+key).desc
    e = fx.new_effect(key, "e")
    c.effects = [e]
    before = sample.copy()
    res = fx.apply_stack(sample, c, .5, 1.)
    assert res.shape == sample.shape and res.dtype == np.uint8, key
    assert np.array_equal(before, sample), key
    e["on"] = False
    assert np.array_equal(fx.apply_stack(sample, c, .5, 1.), sample)
print("PASS all registered effects, no input changes and bypass", len(fx.EFFECT_DEFS))

e = fx.new_effect("asc_cdl", "g")
c.effects = [e]
assert np.array_equal(sample, fx.apply_stack(sample, c, 0., 1.))
e["params"]["saturation"] = 0.
mono = fx.apply_stack(sample, c, .5, 1.)
assert np.all(mono[..., 0] == mono[..., 1]) and np.all(mono[..., 0] == mono[..., 2])
e = fx.new_effect("channel_blur", "b")
c.effects = [e]
blur = fx.apply_stack(sample, c, .5, 1.)
assert np.array_equal(blur[..., :2], sample[..., :2]) and not np.array_equal(blur[..., 2], sample[..., 2])
e = fx.new_effect("alpha_adjust", "a")
c.effects = [e]
c.keyframes[fx.fx_attr(e, "opacity")] = [[0., 0.], [1., 100.]]
for t, a in [(0., 0), (.5, 128), (1., 255)]:
    changed = fx.apply_stack(sample, c, t, 1.)
    assert np.all(abs(changed[..., 3].astype(int)-a) <= 1)
    assert np.all(changed[..., :3] <= changed[..., 3:])
e["params"]["invert"] = True
assert not np.any(fx.apply_stack(sample, c, 1., 1.))
print("PASS RGB channels, opacity keyframes and alpha bounds")

def reference(arr, layer, progress):
    la = layer.astype(np.float32) / 255.
    base = arr.astype(np.float32) / 255.
    w = la[..., 3:4] * float(progress)
    straight = np.clip(la[..., :3] / np.maximum(la[..., 3:4], 1e-6), 0, 1)
    lin_l = render._LIN[(straight * 255 + .5).astype(np.uint8)]
    lin_b = render._LIN[arr[..., :3]]
    mixed = lin_b * (1 - w) + lin_l * w
    result = np.empty_like(arr)
    result[..., :3] = render._GAM[np.clip(mixed * 4095 + .5, 0, 4095).astype(np.int32)]
    result[..., 3] = np.clip((base[..., 3] * (1 - w[..., 0]) + w[..., 0]) * 255 + .5, 0, 255).astype(np.uint8)
    return result


mods = render.Mods()
for t in (0., .03, .2, .35, .5, .9, 1.):
    a = np.empty((256, 256, 4), np.uint8)
    a[..., :3] = np.arange(256, dtype=np.uint8)[:, None, None]
    a[..., 3] = 255
    b = a.transpose(1, 0, 2).copy()
    ref = reference(a, b, t)
    mods.film = t
    render.composite_offscreen(a, b, mods, 256, 256, 1.)
    assert np.array_equal(ref, a), t
rng = np.random.default_rng(24)
base, layer = rng.integers(0, 256, (2, 540, 960, 4), np.uint8)
base[..., 3] = layer[..., 3] = 255
timings = []
for n in range(7):
    a = base.copy()
    mods.film = (n+1)/9
    t0 = perf_counter()
    ref = reference(base, layer, mods.film)
    t1 = perf_counter()
    render.composite_offscreen(a, layer, mods, 960, 540, 1.)
    t2 = perf_counter()
    assert np.array_equal(ref, a)
    timings.append([(t1-t0)*1000, (t2-t1)*1000])
result = dict(median_ms=np.median(timings, axis=0).tolist(), samples=timings, effects=len(fx.EFFECT_DEFS))
(out/"film.json").write_text(json.dumps(result, indent=2))
print("PASS 65536 channel pairs at seven weights and 960x540 pixels", result["median_ms"])
print("FAILS: 0")
