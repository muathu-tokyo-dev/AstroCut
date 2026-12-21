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
from editor.model import Clip, Project, transition_params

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
print("FAILS: 0")
