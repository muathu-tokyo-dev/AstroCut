"""Effect controls, deterministic mattes, alpha and low-delay preview readers."""
import json
import os
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2])/"out/p176"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import avc_seek, effects as fx, ffmpeg_utils as fu, fx_registry, render
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, Track, transition_params

app = QApplication(sys.argv)
w = MainWindow()
pr = w.s.project
tr = pr.tracks_of("video")[0]
left = Clip("video", tr.id, 0., 2.)
right = Clip("video", tr.id, 2., 2., link_id="av")
audio = Clip("audio", pr.tracks_of("audio")[0].id, 2., 2., link_id="av")
pr.clips = [left, right, audio]
w.s.structure()
w.s.select([left.id])
ec = w.effect_controls
_, combo, spin = ec._transition_inputs[1]
combo.setCurrentIndex(combo.findData("inset"))
assert right.trans_in["type"] == "inset" and not left.trans_out
assert ec._transition_inputs[1][1] is combo
right.trans_in.update(before=.25, params={"corner": "br"})
spin.setValue(.75)
snapped = round(.75 * pr.fps) / pr.fps
assert right.trans_in == dict(type="inset", before=.25, params={"corner": "br"}, dur=snapped)
tr.locked = True
combo.setCurrentIndex(0)
assert combo.currentData() == "inset" and right.trans_in["dur"] == snapped
tr.locked = False
combo.setCurrentIndex(0)
assert not right.trans_in and not left.trans_out
w.s.undo()
pr = w.s.project
left, right, audio = pr.clips
assert right.trans_in["params"]["corner"] == "br"
w.s.select([right.id, audio.id])
assert w.apply_effect_to(audio, "trans:spiral_boxes")
assert ec._transition_inputs[0][1].currentData() == "spiral_boxes"
assert not audio.audio_fade_in
assert fx_registry.get("trans:zigzag_blocks").matches("snake wipe")
assert fx_registry.get("vfx:rgb_split").matches("glitch")
assert w.apply_effect_to(right, "vfx:exposure")
assert Project.from_dict(pr.to_dict()).clips[1].effects[-1]["type"] == "exposure"
from copy import deepcopy
from editor.model import transition_lead
w.s.reset(Project(), None)
s=w.s
p=s.project
p.fps=30
v=p.tracks_of("video")[0].id
a=Clip("color",v,0.,1.,fill="#ff0000")
b=Clip("color",v,1.,4.,fill="#0000ff")
p.clips=[a,b]
s.structure()
ed=w.timeline.transitions
cases=[]
def span():
    t=b.trans_in
    return [round(b.start-transition_lead(t),5), round(b.start-transition_lead(t)+t["dur"],5)]
for ratio, seconds in [(.5,2.),(1.,2.),(0.,3.),(.75,2.),(.25,3.),(.5,.01)]:
    original=dict(type="inset",before=ratio,dur=.5,params={"corner":"br","reverse":True})
    b.trans_in=deepcopy(original)
    s.changed.emit()
    s.select([a.id])
    app.processEvents()
    left=w.effect_controls._transition_inputs[1]
    assert left[1].currentData()=="inset"
    left[2].setValue(seconds)
    one=deepcopy(b.trans_in)
    point=span()
    b.trans_in=deepcopy(original)
    s.changed.emit()
    s.select([b.id])
    app.processEvents()
    w.effect_controls._transition_inputs[0][2].setValue(seconds)
    two=deepcopy(b.trans_in)
    b.trans_in=deepcopy(original)
    s.changed.emit()
    ed.select((b.id,"in"))
    app.processEvents()
    ed.change(b,round(seconds*30))
    three=deepcopy(b.trans_in)
    cases.append([ratio,seconds,one["dur"],two["dur"],three["dur"],point,span()])
b.trans_in=deepcopy(original)
b.trans_in["before"]=.25
s.changed.emit()
s.select([a.id])
app.processEvents()
cb=w.effect_controls._transition_inputs[1][1]
cb.setCurrentIndex(cb.findData("checkerboard"))
one=deepcopy(b.trans_in)
b.trans_in=deepcopy(original)
b.trans_in["before"]=.25
s.changed.emit()
ed.select((b.id,"in"))
app.processEvents()
ed.set_type("checkerboard")
two=deepcopy(b.trans_in)
for ratio, seconds, end, start, frames, point, actual in cases:
    assert end == start == frames and point == actual and point[0] >= 0 and point[1] <= 5
assert one == two and one["before"] == .25 and one["params"]["reverse"]
assert Project.from_dict(p.to_dict()).clips[1].trans_in == two
print("PASS six clip edge/editor durations and shared parameters", cases)
w.s.dirty = False
w.close()
print("PASS linked cut controls, lock, clear, undo, search and serialization")

for kind in render._REVEALS:
    prm = transition_params({"type": kind})
    def field(t):
        return render._reveal_sdf(kind, prm, t)(173, 107)
    early, mid, late = field(.25), field(.5), field(.75)
    assert np.all(early >= mid) and np.all(mid >= late)
    assert np.array_equal(mid, field(.5))
    assert mid.min() < 0 < mid.max()
    prm["reverse"] = True
    assert np.allclose(field(.75), -early)
print("PASS repeatable reveals, odd frame size and reverse")

rng = np.random.default_rng(177)
src = rng.integers(0, 256, (47, 81, 4), dtype=np.uint8)
np.minimum(src[..., :3], src[..., 3:], out=src[..., :3])
c = Clip("video", "v", 0., 2.)
bench = {}
large = rng.integers(0, 256, (540, 960, 4), dtype=np.uint8)
large[..., 3] = 255
for key in ["fast_box_blur", "focus_blur", "replicate", "threshold", "solarize", "exposure", "gamma", "rgb_split", "channel_mixer", "edge_feather", "linear_wipe"]:
    effect = fx.new_effect(key, "one")
    c.effects = [effect]
    if key == "channel_mixer":
        effect["params"].update(rr=0., rg=100.)
    changed = fx.apply_stack(src, c, .5, 1.)
    assert not np.array_equal(src, changed), key
    assert np.all(changed[..., :3] <= changed[..., 3:]), key
    if key == "channel_mixer":
        assert np.array_equal(changed[..., 2], src[..., 1])
    costs = []
    for _ in range(7):
        start = perf_counter()
        fx.apply_stack(large, c, .5, 1.)
        costs.append(1000*(perf_counter()-start))
    bench[key] = costs
effect = fx.new_effect("linear_wipe", "anim")
c.effects = [effect]
c.keyframes[fx.fx_attr(effect, "completion")] = [[0., 0.], [1., 100.]]
assert np.array_equal(src, fx.apply_stack(src, c, 0., 1.))
assert not np.any(fx.apply_stack(src, c, 1., 1.))
half = fx.apply_stack(src, c, .5, 1.)
assert not np.any(half[:, :20]) and np.array_equal(half[:, -20:], src[:, -20:])
(out/"timing.json").write_text(json.dumps(bench))
print("PASS eleven processors, partial alpha, keyframes, channel routing")

path = str(out/"proxy.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:d=2",
        "-c:v", "libx264", "-g", "8", "-bf", "0", "-pix_fmt", "yuv420p", path], check=True)
m = fu.probe(path)
m.path, m.proxy = "source.mp4", path
assert avc_seek.eligible(m, path) and not avc_seek.eligible(m, "other.mp4")
with patch.dict(os.environ, ASTROCUT_AVC_SEEK="0"):
    assert not avc_seek.eligible(m, path)
r = render.CvReader(path, 30., 960, avc=True)
ref = cv2.VideoCapture(path)
try:
    assert r.avc and r.cap.low_delay
    truth = [ref.read()[1] for _ in range(60)]
    for i in (18, 19, 0, 59, 25, 25, 26, 9, 8):
        assert np.array_equal(truth[i], r.frame_at(i/30.)), i
    assert r.avc and r.cap.seeks >= 3
finally:
    ref.release()
    r.close()
print("PASS attached proxy matches sequential software decode and respects opt-out")

master = str(out/"master.mp4")
Path(master).write_bytes(Path(path).read_bytes())
m.path, m.proxy = master, ""
pr = Project()
pr.media[master] = m
clip = Clip("video", pr.tracks_of("video")[0].id, 0., 2., path=master)
pr.clips = [clip]
renderer = render.Renderer()
renderer.seek_proxies[master] = path
try:
    target, = renderer.seek_targets(pr, .25, True)
    assert target.avc and target.path == path
    renderer.scrubbing = True
    reader = renderer._reader(pr, clip)
    assert reader.path == path and reader.avc and reader.cap.low_delay
    renderer.scrubbing = False
    assert renderer._reader(pr, clip).path == master
    target, = renderer.seek_targets(pr, .25, False)
    assert target.path == master and not target.avc
finally:
    renderer.clear()
print("PASS scrub-only proxy, worker, direct reader and return to master")

# Compare the sparse opaque path with the full float formula, including borders.
from types import SimpleNamespace
for kind in ("checkerboard", "spiral_boxes", "wedge_wipe", "paint_splatter"):
    prm = transition_params({"type": kind, "params": {"border_width": 2, "softness": 5}})
    matte = render._sdf_matte(render._reveal_sdf(kind, prm, .48), prm)
    mods = SimpleNamespace(film=None, matte=matte)
    base = rng.integers(0, 256, large.shape, dtype=np.uint8)
    base[..., 3] = 255
    alpha, border, color = matte(960, 540, 1.)
    a = alpha[..., None]
    b = border[..., None]
    target = (large.astype(np.float32)/255)*a + (base.astype(np.float32)/255)*(1-a)
    target = np.array([*color, 255], np.float32)/255*b + target*(1-b)
    target = np.clip(target*255+.5, 0, 255).astype(np.uint8)
    for _ in range(7):
        actual = base.copy()
        start = perf_counter()
        render.composite_offscreen(actual, large, mods, 960, 540, 1.)
        bench.setdefault(kind, []).append(1000*(perf_counter()-start))
        assert np.array_equal(actual, target), kind
(out/"timing.json").write_text(json.dumps(bench))
print("PASS 960x540 reveal, feather and border against full float reference")
# All 16,777,216 possible channel, result and mask byte combinations.
row = np.arange(256, dtype=np.uint8)
a = np.repeat(row, 256).reshape(256,256)
b = a.T.copy()
before, after = [np.repeat(v[:,:,None], 4, axis=2) for v in (a,b)]
for m in range(256):
    mask = np.full(a.shape, m, np.uint8)
    expected = ((255-m)*a.astype(np.uint32) + m*b.astype(np.uint32) + 127)//255
    assert np.all(fx.blend_mask(before, after, mask) == expected[:,:,None])
for amount in (0., 12.5, 50., 75., 100.):
    color = large[:100,:160]
    rgb, alpha = fx._unpremul(color)
    factor = amount/100.
    ref = fx._premul((255.-rgb)*(1-factor) + rgb*factor, alpha)
    assert np.array_equal(ref, fx.invert(color, dict(blend=amount), 1.))
print("PASS exact BGRA mask arithmetic and opaque Invert")

# Compare the actual asynchronous path against the canonical ordered effect stack.
from editor.playback import StreamReader
from editor.model import MASK_DEFAULT
layer = Clip("video", tr.id, 0., 5.)
layer.effects = [fx.new_effect(name, name) for name in ("exposure","invert","gaussian_blur")]
renderer = render.Renderer()
stream = StreamReader("test", 60., 320, 180, 320)
renderer.streams[layer.id] = stream
frames = [rng.integers(0, 256, (180,320,3), dtype=np.uint8) for _ in range(8)]
for i, frame in enumerate(frames):
    stream.frames.append((i,frame))
layer.keyframes["pos_y"] = [[0., .4], [1., .6]]
layer.keyframes["opacity"] = [[0., 1.], [1., .75]]
mask = layer.effects[-1]["mask"] = dict(MASK_DEFAULT, shape="ellipse", feather=.04)
try:
    for n in range(7):
        if n==1:
            mask["x"]=.18
        if n==3:
            layer.keyframes["fx:gaussian_blur:mask:x"]=[[0.,.2],[1.,.8]]
        if n==5:
            layer.effects[1]["on"]=False
        _,stream.last=stream.frames.popleft()
        image=renderer._ahead_layer(layer, stream.last, n/10, .5)
        ref=fx.apply_stack(cv2.cvtColor(stream.last,cv2.COLOR_BGR2BGRA), layer, n/10, .5)
        assert image is not None and np.array_equal(render.image_view(image),ref), n
finally:
    renderer.clear()
print("PASS speculative frames, edits, bypass and animated final mask")

# The unrotated crop must preserve clipped feather, inverted and offscreen pixels.
for shape in ("ellipse", "rectangle"):
    for x in (-1., .07, .5, .956, 2.):
        for inv in (False, True):
            m = dict(MASK_DEFAULT, shape=shape, x=x, y=.87, w=.25, h=.4,
                     opacity=.7, invert=inv, feather=.057, expansion=0.)
            yy, xx = np.mgrid[:180, :320].astype(np.float32)
            dx = ((xx+.5)/320-x)/.125
            dy = ((yy+.5)/180-.87)/.2
            dist = np.sqrt(dx*dx + dy*dy) if shape == "ellipse" else np.maximum(np.abs(dx), np.abs(dy))
            feather = .057/.125/2
            weight = np.clip((1+feather-dist)/(2*feather), 0., 1.)
            opacity = weight*weight*(3-2*weight)
            ref = ((1-opacity if inv else opacity)*.7*255+.5).astype(np.uint8)
            assert np.array_equal(render.mask_alpha(320,180,m),ref)
for inner in (False, True):
    pixels = np.zeros((182,320,4), np.uint8)
    pixels[8:-8, 8:-8] = 255
    pixels[8:-8, 8:-8, :3] = frames[0][7:-7,8:-8]
    if inner:
        pixels[60,100] = 0
    blurred = cv2.GaussianBlur(pixels,(0,0),3.)
    actual = fx.gamma(blurred, {"gamma":1.3}, 1.)
    ref = np.concatenate([fx.gamma(part, {"gamma":1.3}, 1.) for part in np.array_split(blurred,4)])
    assert np.array_equal(actual, ref)
print("PASS cropped mask feather and translucent tone mapping")

# Cover every possible byte pair at every accelerated opacity, plus
# fractional keyframes, dissimilar alpha and the original .999 cutoff.
left, right = np.indices((256, 256), dtype=np.uint8)
src = np.stack((left, right, left, right), axis=2)
out = np.stack((right, left, right, left), axis=2)
amounts = [i / 256 for i in range(257)] + [.01, .33, .47, .612345, .99899, .999]
for amount in amounts + rng.random(128).tolist():
    canvas = src.copy()
    ref = ((src.astype(np.float32)*(1-amount) + out.astype(np.float32)*amount + .5).astype(np.uint8)
           if amount < .999 else out)
    render.composite_adjustment(canvas, out, amount)
    assert np.array_equal(canvas[:, :, :3], ref[:, :, :3]), amount
    assert np.array_equal(canvas[:, :, 3], src[:, :, 3])
with patch.object(render, "_pair_lut", return_value=None):
    canvas = src.copy()
    ref = (src.astype(np.float32)*.4 + out.astype(np.float32)*.6 + .5).astype(np.uint8)
    render.composite_adjustment(canvas, out, .6)
    assert np.array_equal(canvas[:, :, :3], ref[:, :, :3])
print("PASS exact adjustment opacity and alpha preservation")
# Verify the actual adjustment render, the post-blit cache and its fallbacks.
p = Project()
p.width, p.height, p.fps = 320, 180, 60
p.media[master] = fu.probe(master)
p.media[master].width, p.media[master].height = 320, 180
base = Clip("video", p.tracks_of("video")[-1].id, 0., 2., path=master, fit=True)
adjust = Clip("adjust", p.tracks_of("video")[-2].id, 0., 2., opacity=.75)
adjust.effects = [fx.new_effect(name, name) for name in ("gamma", "gaussian_blur")]
adjust.effects[-1]["mask"] = dict(MASK_DEFAULT, x=.3, w=.4, h=.5, feather=.03)
adjust.keyframes["opacity"] = [[0., .66], [1., .88]]
p.clips = [base, adjust]
renderer = render.Renderer()
stream = StreamReader(master, 60., 320, 180, 320)
renderer.streams[base.id] = stream
for i, frame in enumerate(frames):
    stream.frames.append((i, frame))
try:
    for n in range(6):
        _, stream.last = stream.frames.popleft()
        base.scale = 1.1 if n == 3 else 1.
        if n == 2:
            adjust.effects[-1]["mask"]["x"] = .6
        if n == 4:
            adjust.effects[0]["on"] = False
        size = (160, 90) if n == 5 else (320, 180)
        saved = stream.last.copy()
        with patch.object(renderer, "_prefetch", return_value={base.id:render._Fixed(stream.last)}):
            renderer.streaming = False
            ref_image, ref_data = renderer._render_raster(p, n / 60, *size, False)
            renderer.streaming = True
            with patch.object(renderer, "_ahead_layer", wraps=renderer._ahead_layer) as ahead:
                image, data = renderer._render_raster(p, n / 60, *size, False)
                assert ahead.called == (n not in (3, 5)), n
            assert np.array_equal(data, ref_data) and np.array_equal(stream.last, saved), n
finally:
    renderer.clear()
print("PASS adjustment preview, transforms, resizing, bypass and immutable decoded frames")
# A moving, masked overlay on a second stream and a partially opaque
# adjustment must match the unoptimized renderer at the same timestamp.
overlay = Clip("video", p.tracks_of("video")[-2].id, 0., 2., path=master, fit=True, scale=.35)
overlay.effects = [fx.new_effect("invert", "inv")]
overlay.effects[0]["mask"] = dict(MASK_DEFAULT, shape="ellipse", feather=.05)
overlay.keyframes["fx:inv:mask:x"] = [[0., .15], [1., .83]]
p.tracks.insert(0, Track("video", "V3"))
adjust.track_id = p.tracks_of("video")[-3].id
adjust.effects = [fx.new_effect("exposure", "exp"), fx.new_effect("gamma", "g")]
p.clips = [base, overlay, adjust]
renderer = render.Renderer()
stream = StreamReader(master, 24., 320, 180, 320)
renderer.streams[overlay.id] = stream
for i, frame in enumerate(frames):
    stream.frames.append((i, frame))
try:
    for n, stops in enumerate((.2, -1., .7, 0., -.55, .25)):
        adjust.effects[0]["params"]["stops"] = stops
        if n == 4:
            adjust.effects[0]["mask"] = dict(MASK_DEFAULT)
        if n % 2 == 0:
            _, stream.last = stream.frames.popleft()
        readers = {base.id: render._Fixed(frames[n]), overlay.id: render._Fixed(stream.last)}
        with patch.object(renderer, "_prefetch", return_value=readers):
            renderer.streaming = False
            ref_image, expected = renderer._render_raster(p, n / 60., 320, 180, False)
            renderer.streaming = True
            image, got = renderer._render_raster(p, n / 60., 320, 180, False)
            assert np.array_equal(got, expected), (n, stops)
    transparent = np.zeros((12, 12, 4), np.uint8)
    adjust.effects[0].pop("mask")
    assert not render._adjust_tones(transparent, adjust, .2, .5)
finally:
    renderer.clear()
print("PASS moving overlay and partially opaque tone stack")

from editor import native_core as core

if core._lib is not None:
    rng = np.random.default_rng(176)
    for shape in ("ellipse", "rectangle"):
        for x in (.07, .5, .93):
            for inv in (False, True):
                m = dict(MASK_DEFAULT, shape=shape, x=x, y=.41, opacity=.73,
                         invert=inv, feather=.087, expansion=.032)
                render._mask_cache.clear()
                with patch.object(core, "_lib", None):
                    expected = render.mask_alpha(961, 541, m)
                render._mask_cache.clear()
                actual = render.mask_alpha(961, 541, m)
                assert np.array_equal(actual, expected)
    print("PASS animated native mask coverage")

    # Uneven raster and soft border over premultiplied and opaque footage.
    for solid in (True, False):
        base, src = [rng.integers(0, 256, (181, 321, 4), np.uint8) for _ in range(2)]
        if solid:
            src[..., 3] = 255
        for edge in (0., 7.5):
            mods = render.Mods()
            mods.matte = render._sdf_matte(render._wipe_sdf("top", .43),
                {"border_width": edge, "border_color": "#05baf1", "softness": 28.})
            expected, actual = base.copy(), base.copy()
            with patch.object(core, "_lib", None):
                render.composite_offscreen(expected, src, mods, 321, 181, 1.)
            render.composite_offscreen(actual, src, mods, 321, 181, 1.)
            assert np.array_equal(expected, actual)
    print("PASS native premultiplied transition and soft edges")
    a, b = [rng.integers(0, 256, (121, 191, 4), np.uint8) for i in range(2)]
    mask = rng.integers(0, 256, a.shape[:2], np.uint8)
    mask[:7] = mask[:, :5] = 0
    mask[-3:] = 0
    mask[18:35] = 255
    with patch.object(core, "_lib", None):
        expected = fx.blend_mask(a, b, mask)
    for inplace in (True, False):
        base = a.copy()
        result = fx.blend_mask(base, b, mask, in_place=inplace)
        assert np.array_equal(expected, result)
        assert np.array_equal(base, expected if inplace else a)
    for progress in (0., .13, .5, .91, 1.):
        for opacity in (127, 255):
            a[:, :, 3] = b[:, :, 3] = opacity
            mods = render.Mods()
            mods.film = progress
            expected, actual = a.copy(), a.copy()
            with patch.object(core, "_lib", None):
                render.composite_offscreen(expected, b, mods, 191, 121, 1.)
            render.composite_offscreen(actual, b, mods, 191, 121, 1.)
            assert np.array_equal(expected, actual)
    print("PASS C++ mask edges and Film Dissolve")

    a, b = [rng.integers(0, 256, (721, 1281, 4), np.uint8) for i in range(2)]
    for opaque in (True, False):
        expected, actual = a.copy(), a.copy()
        with patch.object(core, "_lib", None):
            render.composite_adjustment(expected, b, .373, opaque=opaque)
        assert core.adjustment(actual, b, .373, opaque)
        assert np.array_equal(expected, actual)

    # Identical decoded pixels and resolution, separate Preview/Export renderers.
    p = Project()
    p.width, p.height, p.fps = 1280, 720, 60
    base = Clip("color", p.tracks_of("video")[-1].id, 0., 2., fill="#c04395")
    adjust = Clip("adjust", p.tracks_of("video")[-2].id, 0., 2., opacity=.373)
    adjust.effects = [fx.new_effect("invert", "invert")]
    adjust.effects[0]["mask"] = dict(MASK_DEFAULT, x=.3, w=.4, h=.5, feather=.03)
    p.clips = [base, adjust]
    images = []
    for use in (None, core._lib):
        for export in (False, True):
            renderer = render.Renderer(export=export)
            try:
                with patch.object(core, "_lib", use):
                    image, data = renderer.render(p, .5, p.width, p.height)
                    images.append(data.copy())
            finally:
                renderer.clear()
    assert np.ptp(images[0][:,:,0]) > 0
    assert all(np.array_equal(images[0], im) for im in images[1:])
    print("PASS C++ Preview/Export masked adjustment parity")
print("FAILS: 0")
