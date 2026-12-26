"""Clip tone fusion must reproduce every rounded byte in the original chain."""
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
import numpy as np
from PyQt6.QtGui import QImage

from editor import effects as fx
from editor.model import Clip, MASK_DEFAULT
from editor.render import Renderer, apply_effects, image_view


def verify(names):
    clip = Clip("video", "v", 0., 3.)
    clip.effects = [fx.new_effect(name, str(i)) for i, name in enumerate(names)]
    for e in clip.effects:
        e["params"].update(params[e["type"]])
    if names[0] == "exposure":
        clip.toggle_animation("fx:0:stops", 0.)
        clip.set_value("fx:0:stops", 2., 1.8)
    for t in (0., .75, 2.):
        steps = tuple((e["type"], tuple(fx.resolved_params(clip, e, t).items()), None)
                      for e in fx.active(clip))
        expected = source.copy()
        for name, values, _ in steps:
            expected = fx.PROCESS[name](expected, dict(values), 1.)
        assert np.array_equal(fx.apply_stack(source, clip, t, 1.), expected)
        assert np.array_equal(Renderer._filter_video(bgr, steps, 1.), expected)
        result = apply_effects(image, clip, t, 1.)
        assert np.array_equal(image_view(result), expected)
    return clip


params = {"exposure": {"stops": -.82, "offset": .012}, "gamma": {"gamma": 1.37},
          "invert": {"blend": 19.}, "solarize": {"level": 141.}}
source = np.random.default_rng(39).integers(0, 256, (27, 263, 4), dtype=np.uint8)[:, :257]
source[0, :256, :3] = np.arange(256)[:, None]
source[:, :, 3] = 255
original = source.copy()
bgr = source[:, :, :3].copy()
image = QImage(source.base.data,
               257, 27, source.strides[0], QImage.Format.Format_ARGB32_Premultiplied)
with ThreadPoolExecutor(3) as pool:
    list(pool.map(verify, permutations(params)))
clip = verify(("exposure", "gamma"))
assert np.array_equal(source, original) and np.array_equal(bgr, original[:, :, :3])
print("PASS ordered curves, animation, shared input and worker parity")

for alpha in (0, 123, 255):
    a = original.copy()
    a[5, 8] = alpha
    for mask in (None, dict(MASK_DEFAULT)):
        clip.effects[-1]["mask"] = mask
        expected = a.copy()
        for e in clip.effects:
            before = expected
            expected = fx.PROCESS[e["type"]](before, fx.resolved_params(clip, e, .5), 1.)
            if e.get("mask"):
                expected = fx._masked(before, expected, clip.fx_mask_at(e, .5), 0)
        assert np.array_equal(fx.apply_stack(a, clip, .5, 1.), expected)
clip.effects[-1]["on"] = False
assert np.array_equal(fx.apply_stack(source, clip, 0., 1.), fx.exposure(source, params["exposure"], 1.))
assert fx.opaque_lut((("gamma", (), None), ("invert", (), False))) is None
assert fx.opaque_lut((("gamma", (), None), ("gaussian_blur", (), None))) is None
print("PASS translucent pixels, bypass, spatial and masked boundaries")
print("FAILS: 0")
