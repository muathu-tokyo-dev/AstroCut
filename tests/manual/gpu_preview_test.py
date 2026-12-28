"""Program GPU selection and safe fallback without opening any physical device."""
import os
import sys
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication
from editor import effects, ffmpeg_utils as fu, gpu_preview as gp
from editor.mainwindow import MainWindow
from editor.panels import playback_diagnostics as diagnostics
from editor.model import Clip, MASK_DEFAULT, Project, Track
from editor.render import Renderer

app = QApplication([])
path = str(Path(sys.argv[2]) / "sample.mp4")
pr = Project(width=1280, height=720)
pr.media[path] = fu.probe(path)
clip = Clip("video", pr.tracks_of("video")[-1].id, 0., 5., path=path)
pr.clips.append(clip)
r = Renderer()
with patch.dict(os.environ, ASTROCUT_HW_DECODE="1", ASTROCUT_GPU_PREVIEW="1"):
    assert not gp.requested()

from editor import gpu_export as ge
from editor.panels.export import ExportDialog, FramePlan
with patch.object(fu, "available_encoders", return_value=["h264_qsv", "hevc_qsv"]):
    dialog = ExportDialog(pr, sys.argv[2], "Native export")
    assert dialog.gpu_export.currentData() == "auto"
    dialog.hw.setCurrentIndex(dialog.hw.findData("exact:h264_qsv"))
    dialog.gpu_export.setCurrentIndex(dialog.gpu_export.findData("on"))
    assert dialog.collect()["gpu_export"]
    saved = dialog.preset_values()
    dialog.gpu_export.setCurrentIndex(dialog.gpu_export.findData("off"))
    dialog.apply_values(saved)
    assert dialog.collect()["gpu_export"]
    dialog.hw.setCurrentIndex(dialog.hw.findText("Software Encoding"))
    assert not dialog.collect()["gpu_export"]
    dialog.fmt.setCurrentIndex(dialog.fmt.findData("mp4_hevc"))
    dialog.hw.setCurrentIndex(0)
    dialog.gpu_depth.setCurrentIndex(dialog.gpu_depth.findData(16))
    assert dialog.collect()["bit_depth"] == 10 and dialog.collect()["hdr"] == 16
    hdr_preset = dialog.preset_values()
    dialog.gpu_depth.setCurrentIndex(0)
    dialog.apply_values(hdr_preset)
    assert dialog.collect()["profile"] == "main10" and dialog.collect()["hdr"] == 16
    dialog.close()
st = dict(format="mp4_h264", hw="h264_qsv", size=(1280, 720))
plan = FramePlan(pr, st, *st["size"])
assert ge.eligible(st, plan, [], [], None)
auto = dict(st, gpu_mode="auto", range=(0., 1.))
assert not ge.request(auto, pr)
from editor import gpu_color
from unittest.mock import Mock
import numpy as np
for interpolate in ("blend", "flow"):
    clip.interp = interpolate
    assert ge.request(auto, pr)
    assert not gp.scene(r, pr, .5, st["size"])
clip.interp = "sampling"
lut = gp._lumetri({"curve_master": [[0, 0], [.5, .6], [1, 1]]}, gp.IDENTITY, [], precise=True)
assert len(lut) == gpu_color.WORDS*4
channels = np.frombuffer(lut, "<f4", offset=gpu_color.TABLE*4).reshape(2, 4096, 3)
assert np.unique(channels[1, :, 1]).size > 4000
assert abs(channels[1, 2048, 1] - .6) < .001
stack = ge.Stack(device=Mock())
idle = Mock()
stack.parked.append(idle)
with patch("editor.gpu_d3d11.residency", side_effect=[
        dict(local=86, local_budget=100), dict(local=75, local_budget=100), dict(local=69, local_budget=100)]):
    stack.trim()
    assert stack.pressure and stack.evictions == 1 and not stack.parked
    idle.close.assert_called_once()
    stack.trim()
    assert stack.pressure
    stack.trim()
    assert not stack.pressure
stack.close()
print("PASS export interpolation policy, precise curves and DXGI pressure recovery")
assert ge.request(dict(auto, range=(0., 4.)), pr)
assert not ge.request(dict(auto, range=(0., 4.), hw="h264_nvenc"), pr)
with patch.dict(os.environ, ASTROCUT_GPU_EXPORT="0"):
    assert not ge.request(dict(auto, gpu_export=True, gpu_mode="on"), pr)
assert ge.eligible(dict(st, profile="High", level="4.2"), plan, [], [], None)
for reject in (dict(hw=""), dict(use_proxies=True), dict(interp="optical"), dict(bit_depth=10),
               dict(profile="High10"), dict(rate=("vbr2", 10, 15)), dict(size=(1279, 720))):
    assert not ge.eligible(dict(st, **reject), plan, [], [], None)
for hw in ("h264_qsv", "hevc_qsv", "h264_nvenc", "hevc_amf"):
    fmt = "mp4_"+hw.split("_")[0]
    cmd = fu.encode_command(fmt, 1280, 720, 29.97, "out.mp4", "mix.wav", hw=hw,
                            opts={"metadata": {"title": "tag"}, "keyint": 45})
    args, mux = ge.commands(cmd)
    assert "rawvideo" not in mux and "-shortest" not in mux and "title=tag" in mux
    assert mux[mux.index("-c:v")+1] == "copy" and "1:a" in mux and "nut" in mux
    assert args[-2:] == ["g", "45"] and ("hvc1" in mux) == hw.startswith("hevc")
print("PASS GPU export selection, presets, compatibility gates and packet mux options")
assert gp.plan(r, pr, 1.)[1:] == (30, gp.IDENTITY)
assert gp.composite_interval(60., 59., 2, 5.) == 1
assert gp.composite_interval(59.94, 60., 3, 4.) == 1
assert gp.composite_interval(50., 50., 2, 8.) == 1
for values in [(60, 30, 2, 5), (60, 144, 2, 5), (60, 60, 1, 5),
               (60, 60, 3, 17), (24, 24, 2, 5), (60, 0, 2, 5)]:
    assert gp.composite_interval(*values) == 0
formats = frozenset({"h264"})
assert gp.preview_policy("auto", True, formats) == (True, formats)
assert gp.preview_policy("auto", True, frozenset())[0] is False
assert gp.preview_policy("on", True, frozenset()) == (True, None)
assert not gp.preview_policy("off", True, formats)[0]
assert not gp.preview_policy("on", False, formats)[0]
with patch.object(r, "gpu_formats", frozenset({"hevc"}), create=True):
    assert gp.scene(r, pr, 1., (640, 360)) is None
with patch("editor.gpu_d3d11.decoder_formats", side_effect=OSError("no hardware")):
    assert gp.probe_preview() == ("", frozenset())
print("PASS automatic format filter, manual selection and device rejection")

import numpy as np
from editor import native_core, color
rng = np.random.default_rng(109)
table = rng.integers(0, 256, (64, 64, 64, 3), np.uint8)
with patch.object(color, "load_cube", return_value=table):
    for channels in (3, 4):
        src = rng.integers(0, 256, (73, 241, channels), np.uint8)
        original = src.copy()
        for amount in (-100., 0., 17., 100.):
            grade = dict(lut="test", lut_intensity=64., temperature=4., vignette=amount)
            with patch.object(native_core, "_color", None):
                expected = color.apply_lumetri(src, grade)
            assert np.array_equal(expected, color.apply_lumetri(src, grade))
            assert np.array_equal(src, original)
        assert native_core.color_pass(src[:, ::2], table, cube=True) is None
print("PASS exact native lookup and vignette with alpha and fallback")
for name, value in (("mask", dict(MASK_DEFAULT)), ("scale", 2.), ("rotation", 1.),
                    ("opacity", .4), ("reverse", True), ("speed", 5.), ("blend", "screen"),
                    ("trans_in", {"type": "cross", "dur": 2.})):
    with patch.object(clip, name, value):
        assert gp.plan(r, pr, 1.) is None, name
with patch.object(r, "use_proxy", True):
    assert gp.plan(r, pr, 1.)[0].path == path
    with patch.object(pr.media[path], "proxy", path+".missing"):
        assert gp.plan(r, pr, 1.)[0].path == path
with patch.object(pr.media[path], "vcodec", ""):
    assert gp.plan(r, pr, 1.)[0].vcodec == "h264" and not pr.media[path].vcodec
for speed in (.25, .5, 1.5, 2., 4.):
    with patch.object(clip, "speed", speed):
        assert gp.plan(r, pr, .2)[1] == int(6*speed)
with patch.object(clip, "keyframes", {"remap": [[0., 0.], [1., 2.], [2., .5]]}):
    for t in (.2, .5, .75, 1., 1.25):
        assert gp.plan(r, pr, t)[1] == int(r.source_time(pr, clip, t)*30+1e-6)
with patch.object(clip, "hold", .4):
    assert gp.plan(r, pr, 1.)[1] == 12
with patch.object(pr, "width", 720), patch.object(pr, "height", 1280):
    item = gp.scene(r, pr, 1., (270, 480))[0]
    assert not item.simple and item.fit_xy == (1., 81./256)
with patch.object(clip, "interp", "blending"):
    assert gp.plan(r, pr, 1.) is None
from editor.model import default_tracks
light = Project(width=1280, height=720, tracks=default_tracks(7, 1))
light.media[path] = pr.media[path]
for tr in list(light.visual_tracks_bottom_up())[:7]:
    light.clips.append(Clip("video", tr.id, 0., 1., path=path, opacity=.6))
    items = gp.scene(r, light, .1, (960, 540))
    assert (len(items) if items else None) == (len(light.clips) if len(light.clips) <= 6 else None)
light.clips.pop()
assert not gp.scene(r, light, .1, (1920, 1080))
print("PASS legacy codec, proxy default, speed, remapping, hold, portrait and decoder limits")
with patch.dict(pr.media[path].video_format, color_transfer="smpte2084"):
    assert gp.plan(r, pr, 1.) is None
size = (960, 540)
with patch.object(clip, "trans_in", dict(type="cross", dur=.5)):
    assert gp.scene(r, pr, .25, size)[0].opacity == .5
    assert gp.scene(r, pr, 1., size)[0].simple
from editor.model import TRANSITIONS
for name in TRANSITIONS:
    with patch.object(clip, "trans_in", dict(type=name, dur=.5)):
        assert gp.scene(r, pr, .25, size), name
        assert gp.scene(r, pr, 1., size)[0].simple, name
with patch.object(clip, "trans_out", dict(type="cross", dur=.5)):
    assert gp.scene(r, pr, 4.75, size)[0].opacity == .5
with patch.object(clip, "keyframes", {"scale":[[0., 1.], [1., .5]], "pos_x":[[0., .3]]}):
    assert gp.scene(r, pr, .5, size)[0].motion[:3] == (.75, 0., .3)
with patch.object(clip, "lumetri", {"vignette":12.}):
    why = []
    assert gp.scene(r, pr, .5, size, why)[0].simple and not why
with patch.object(clip, "lumetri", {"lut": path+".missing"}):
    assert not gp.scene(r, pr, .5, size)
cap = Track("caption", "C1")
pr.tracks.insert(0, cap)
title = Clip("text", cap.id, 0., 2., text="Subtitle")
pr.clips.append(title)
layer, = gp.scene(r, pr, .5, size)
assert not layer.simple and layer.overlays[0].clip is title
assert gp.plan(r, pr, .5) is None
with patch.object(title, "blend", "screen"):
    assert gp.scene(r, pr, .5, size)[0].overlays[0].blend == "screen"
from editor.gpu_composite import BLENDS
from editor.model import BLEND_MODES
assert set(BLENDS) == set(BLEND_MODES)
with patch.object(clip, "lumetri", {"hsl_width": 60., "hsl_exposure": 1.}):
    assert len(gp.scene(r, pr, .5, size)[0].curve) == 782*4
key = Track("video", "Key")
pr.tracks.insert(0, key)
source = Clip("video", key.id, 0., 1., path=path)
pr.clips.append(source)
with patch.object(title, "track_matte", dict(track=key.id, luma=True, reverse=True)):
    main, matte = gp.scene(r, pr, .5, size)
    assert matte.key_only and main.overlays[0].matte == (4, key.id, (0,))
    with patch.object(key, "hidden", True):
        main, = gp.scene(r, pr, .5, size)
        assert main.overlays[0].matte == (4, key.id, ())
    with patch.object(source, "kind", "adjust"):
        assert gp.scene(r, pr, .5, size) is None
with patch.object(source, "kind", "adjust"), patch.object(source, "lumetri", {"contrast": 20.}):
    assert any(isinstance(x, gp.Adjustment) for x in gp.scene(r, pr, .5, size)[0].overlays)
    with patch.object(source, "lumetri", {"curve_hue_sat": [[.3, .9]]}):
        assert any(isinstance(x, gp.Adjustment) and x.curve[2048] & 8
                   for x in gp.scene(r, pr, .5, size)[0].overlays)
pr.clips.pop()
pr.tracks.remove(key)
with patch.object(title, "kind", "image"), patch.object(title, "path", path+".missing.png"):
    assert gp.scene(r, pr, .5, size) is None
pr.clips.pop()
pr.tracks.remove(cap)
from editor.gpu_d3d11 import ResourcePool
pool = ResourcePool()
pool.limit = 8
host = SimpleNamespace(refs=[])
def alloc(key):
    host.refs.append(key)
    return key
with patch("editor.gpu_d3d11.release") as release:
    for key in "abac":
        assert pool.get(host, key, lambda: alloc(key), 4) == key
    assert pool.stats() == (1, 3, 8) and not host.refs
    release.assert_called_once_with("b")
    pool.close()
    pool.close()
    assert release.call_count == 3 and pool.used == 0
print("PASS overlay routing, missing assets, LRU eviction and release")
with patch.object(clip, "lumetri", {"temperature":15., "exposure":.25, "saturation":85.}):
    assert len(gp.scene(r, pr, .5, size)[0].curve) == 513*4
print("PASS animated motion, Lumetri selection and both fade edges")
clip.effects = [effects.new_effect("gamma", "g")]
clip.toggle_animation("fx:g:gamma", 0.)
clip.set_value("fx:g:gamma", 2., 1.7)
assert gp.plan(r, pr, 0.)[2] != gp.plan(r, pr, 2.)[2]
clip.effects[0]["mask"] = dict(MASK_DEFAULT)
assert gp.plan(r, pr, 0.) is None
clip.effects = [effects.new_effect("gaussian_blur", "b")]
assert gp.plan(r, pr, 0.) is None
assert gp.scene(r, pr, 0., (960, 540)) is None
clip.effects[0]["params"]["blurriness"] = 16
layer = gp.scene(r, pr, 0., (960, 540))[0]
assert layer.axes == "both" and layer.sigma == 6.
clip.effects[0]["mask"] = dict(MASK_DEFAULT, shape="rect", invert=True)
clip.mask = dict(MASK_DEFAULT, rotation=14.)
clip.keyframes["opacity"] = [[0., .2], [2., .8]]
layer = gp.scene(r, pr, 1., (960, 540))[0]
assert layer.blur_mask["invert"] and layer.mask["rotation"] == 14. and layer.opacity == .5
clip.mask["shape"] = "path"
assert gp.scene(r, pr, 1., (960, 540)) is None
clip.mask = None
clip.keyframes = {}
clip.effects[0]["params"]["blurriness"] = 100
assert gp.scene(r, pr, 1., (960, 540)) is None
clip.effects.clear()
pr.clips.append(Clip("color", pr.tracks_of("video")[0].id, 0., 5., opacity=.4))
assert gp.plan(r, pr, 0.) is None
assert gp.scene(r, pr, 1., (960, 540)) is None
pr.clips[-1] = Clip("video", pr.tracks_of("video")[0].id, 0., 5., path=path, opacity=.3)
assert [x.opacity for x in gp.scene(r, pr, 1., (960, 540))] == [1., .3]
print("PASS layer order, opacity, mask, blur limits and exact frame selection")

class FakeStream:
    closed = False
    fail = False
    def show(self, media, index, curve, hwnd, size):
        if self.fail:
            raise OSError("device removed")
        self.index = index

    def detach(self):
        self.detached = True

    def close(self):
        self.closed = True


with patch.object(gp, "Stream", FakeStream), patch.object(
        gp.Preload.pool, "submit", side_effect=lambda fn: fn()) as retire:
    group = gp.ProgramGPU()
    def key(paths):
        return (1, 2, (960, 540), tuple(paths))
    assert group._select_streams(key("abcd"))
    slots = list(group.streams)
    for paths in ("ab", "a", "abc", "abcd"):
        assert group._select_streams(key(paths))
        assert group.streams + group.parked == slots
    assert group._select_streams(key("ab"))
    group.park_until = 0.
    assert group._select_streams(key("ab"))
    assert not group.parked and all(s.closed for s in slots[2:])
    assert retire.call_count == 2
    assert group._select_streams(key("ax"))
    assert slots[1].closed and group.stream is slots[0]
    assert not group._select_streams(key("bx"))
    group.stop()
    assert all(s.closed for s in slots)
print("PASS bounded overlay decoder reuse and expiry")

# A replacement window must not expose the paused Qt frame during the swap.
# Cancelling before its next Present must also release the retained surface.
with patch.object(gp.Preload.pool, "submit", side_effect=lambda fn: fn()) as dispose:
    group = gp.ProgramGPU()
    events = []
    old = FakeStream()
    group.streams = [old]
    group.widget = SimpleNamespace(hide=lambda: events.append("hide"),
                                   deleteLater=lambda: events.append("delete"))
    group.stop(retiring=True)
    assert group.cover and not group.widget and not events and not old.closed
    group.stop()
    group.release_cover()
    assert events == ["hide", "delete"] and old.detached and old.closed
    assert not group.cover and dispose.call_count == 1
print("PASS last frame preserved at a base cut and released once on Stop")


size = (960, 540)
layers = gp.scene(r, pr, 1., size)
paths = tuple(gp.playback.source_key(x.media.path) for x in layers)
# A completed prefix transfers exactly once. A cancelled running job must
# close its result even when the playback controller has already gone away.
finished, running = Future(), Future()
first, late = FakeStream(), FakeStream()
finished.set_result(first)
assert running.set_running_or_notify_cancel()
with patch.object(gp.Preload.pool, "submit", side_effect=[finished, running]):
    batch = gp.Preload(pr, size, layers, 0, 1.)
    assert not batch.ready() and batch.matches(pr, size, paths, layers)
    assert not batch.matches(pr, (480, 270), paths, layers)
    assert not batch.matches(pr, size, paths[::-1] + (("changed",),), layers)
    assert not batch.matches(pr, size, paths, gp.scene(r, pr, 1.5, size))
    with patch.object(pr, "seq_id", "other"):
        assert not batch.matches(pr, size, paths, layers)
    assert batch.take() == [first] and not batch.take()
    running.set_result(late)
    assert late.closed and not first.closed
    first.close()

with patch.object(gp.Preload.pool, "submit", side_effect=lambda *args: Future()) as submit:
    pr.clips[-1].start = .5
    group = gp.ProgramGPU()
    group.key = (id(pr), 1, size, paths[:1])
    group.streams = [SimpleNamespace(size=(1280, 720))]
    ctl = SimpleNamespace(s=SimpleNamespace(project=pr), renderer=r, previews=SimpleNamespace(valid=set()))
    group._look_ahead(ctl, size, 0.)
    job = group.ahead.jobs[0]
    assert group.ahead.offset == 1 and group.ahead.indices[1] == 0
    group._look_ahead(ctl, size, .2)
    assert submit.call_count == 1
    group.cancel_preload()
    assert job.cancelled()
    ctl.previews.valid.add(gp.playback_frame(pr, .5))
    group._look_ahead(ctl, size, 0.)
    assert not group.ahead
    ctl.previews.valid.clear()
    group.scan_at = None
    # An active stack must not exceed the decoder cap. A parked suffix
    # may yield to a different incoming clip before the two-second expiry.
    group.streams *= 4
    group._look_ahead(ctl, size, 0.)
    assert not group.ahead
    group.scan_at = None
    group.streams = group.streams[:1]
    group.parked = [FakeStream() for _ in range(3)]
    for stream in group.parked:
        stream.size = (1280, 720)
    group.key = (*group.key[:3], paths[:1] + ("x", "y", "z"))
    retired = group.parked[:]
    submit.reset_mock()
    group._look_ahead(ctl, size, 0.)
    assert group.ahead.offset == 1 and len(group.ahead.jobs) == 1
    assert not group.parked and group.key[3] == paths[:1]
    assert [call.args[0] for call in submit.call_args_list[:3]] == [s.close for s in retired]
    assert submit.call_count == 4
    group.cancel_preload()
    # A new base under a running overlay needs only one new device.
    group.streams *= 2
    group.key = (*group.key[:3], ("old-base", paths[1]))
    group._look_ahead(ctl, size, 0.)
    assert group.ahead.base_only and group.ahead.offset == 0 and len(group.ahead.jobs) == 1
    group.cancel_preload()
print("PASS bounded lookahead, stale project/size/time, cancellation and partial startup")

w = MainWindow()
w.resize(1600, 940)
w.show()
app.processEvents()
s = w.s
p = s.project
p.width, p.height = 3840, 2160
with patch.object(w.program, "scale", return_value=1.):
    w.gpu_preview_enabled = True
    w.set_gpu_native(True)
    assert w._render_size(True) == (3840, 2160)
    assert w._render_size(False) == (1280, 720)
    w.set_gpu_cap("qhd")
    assert w._render_size(True) == (2560, 1440)
    assert w._render_size(False) == (1280, 720)
    assert (p.width, p.height) == (3840, 2160)
    w.set_gpu_cap("dci")
    assert w._render_size(True) == (1920, 1080)
    from editor.gpu_preview import preview_size
    assert preview_size(4096, 2160, "dci") == (2048, 1080)
    assert preview_size(2160, 3840, "qhd") == (1440, 2560)
    assert preview_size(1920, 1080, "qhd") == (1920, 1080)
    assert preview_size(3840, 2160, "qhd", .5) == (1280, 720)
    from editor.panels.new_sequence import PRESETS
    from editor.export_settings import builtin_presets
    both = {(2048, 1080), (2560, 1440)}
    for rate in (24., 30., 60.):
        assert both <= {(r["width"], r["height"]) for _, group in PRESETS for r in group if r["rate"] == rate}
    for fmt in ("mp4_hevc", "mp4_h264"):
        assert both <= {r["size"] for _, r in builtin_presets(fmt)}
    from editor.panels.monitor_controls import AdaptivePlayback
    from types import SimpleNamespace
    policy = AdaptivePlayback()
    policy.enabled = True
    load = SimpleNamespace(pressure=True, settle_until=0.)
    for n in range(31):
        policy.sample(n/30, n, gpu=load, fps=30)
    assert policy.level == 1
    load.pressure = False
    for n in range(31, 270):
        policy.sample(n/30, n, gpu=load, fps=30)
    assert policy.level == 0
    policy.reset(0)
    for n in range(61):
        policy.sample(n/30, n, gpu=load, fps=30, submission_ms=32)
    assert policy.level == 1
    for n in range(61, 241):
        policy.sample(n/30, n, gpu=load, fps=30)
    assert policy.level == 0
    for n in range(241, 301):
        policy.sample(n/30, n, gpu=load, fps=30, submission_ms=32)
    assert policy.level == 1 and policy.recovery_windows == 20
    for n in range(301, 541):
        policy.sample(n/30, n, gpu=load, fps=30)
    assert policy.level == 1
    for n in range(541, 961):
        policy.sample(n/30, n, gpu=load, fps=30)
    assert policy.level == 0
    policy.reset(0)
    assert policy.recovery_windows == 5 and policy.last_raise is None
    w.set_gpu_native(False)
    assert w._render_size(True) == (960, 540)
    w.gpu_preview_enabled = False
p.width, p.height = 1280, 720
p.media[path] = pr.media[path]
clip.track_id = p.tracks_of("video")[-1].id
p.clips.append(clip)
s.commit()
s.structure()
app.processEvents()
w.scopes.hide()
w.lumetri.hide()
w.program._fill_settings()
if os.name == "nt":
    item = next(a for a in w.program.settings_menu.actions() if a.text().startswith("GPU Preview"))
    assert not item.isEnabled()
from editor import recent
with patch.dict(os.environ):
    os.environ.pop("ASTROCUT_GPU_PREVIEW", None)
    previous = recent.settings().value("gpu_preview_mode")
    with patch.object(gp, "requested", return_value=True), patch.object(
            gp.Preload.pool, "submit", side_effect=lambda *args: Future()):
        w.set_gpu_mode("auto")
        pending = w._gpu_check
        assert not w.gpu_preview_enabled
        w.set_gpu_mode("off")
        pending.set_result(("stale", formats))
        w._resolve_gpu()
        assert not w.gpu_preview_enabled and gp.preview_mode() == "off"
        w.set_gpu_mode("auto")
        w._gpu_check.set_result(("mock", formats))
        w._resolve_gpu()
        assert w.gpu_preview_enabled and w.renderer.gpu_formats == formats
        w.set_gpu_mode("on")
        assert w.gpu_preview_enabled and w.renderer.gpu_formats is None
        with patch.dict(os.environ, ASTROCUT_GPU_PREVIEW="0"):
            w.set_gpu_mode("off")
            assert gp.preview_mode() == "off"
        assert gp.preview_mode() == "on"
    if previous is None:
        recent.settings().remove("gpu_preview_mode")
    else:
        recent.settings().setValue("gpu_preview_mode", previous)
    w._configure_gpu()
    assert not w.gpu_preview_enabled
    w._gpu_prime_timer.stop()
print("PASS preference, environment override, stale probe and CPU guard")
w.gpu_preview_enabled = True
with patch.object(gp, "requested", return_value=True), patch.object(gp, "Stream", FakeStream):
    # Exercise the real idle timer callbacks with fake GPU ownership.
    with patch.object(gp.Preload.pool, "submit", return_value=Future()) as submit:
        w._queue_gpu_prime()
        assert w._gpu_prime_timer.isActive()
        w._prime_gpu()
        assert w._idle_gpu and not w._idle_gpu.widget
        pending = w._idle_gpu.ahead.jobs[0]
        assert submit.call_count == 1
        w._drop_idle_gpu()
        assert pending.cancelled() and not w._gpu_prime_timer.isActive()
    primed = FakeStream()
    primed.index = 0
    primed.attach = lambda hwnd: None
    ready = Future()
    ready.set_result(primed)
    with patch.object(gp.Preload.pool, "submit", return_value=ready):
        w._prime_gpu(opening=True)
        assert w._idle_gpu.ahead.ready() and w._idle_gpu.widget is None
        w._queue_gpu_prime()
        assert w._gpu_prime_timer.interval() == 16
        w._prime_gpu()
        assert w._idle_gpu.primed and not w._idle_gpu.widget.isVisible()
        w._begin(False)
        assert w.gpu_preview.primed and w.gpu_preview.stream is primed
        w.stop()
        w._drop_idle_gpu()
        assert primed.closed
    print("PASS paused priming, hidden swap chain, handoff to Play and cleanup")
    w._begin(False)
    gpu = w.gpu_preview
    assert gpu is not None, w.gpu_preview_status
    stream = gpu.stream
    assert stream.index == 0 and not w.renderer.streams
    s.set_playhead(.2)
    w.render_program()
    assert stream.index == 6 and w.last_frame is None
    assert diagnostics.rows(w.renderer)[1][2] == "D3D11"
    dialog = diagnostics.show(w)
    assert dialog.live.isActive() and not dialog.isModal() and diagnostics.show(w) is dialog
    assert dialog.data[0][2] == "D3D11VA" and dialog.data[1][2] == "D3D11"
    gaps = w.frame_gaps
    gaps.record(.1, 0, 4_000_000, 100)
    gaps.record(.2, 98_000_000, 104_000_000, 80_000_100)
    gaps.record(.25, 150_000_000, 154_000_000, 80_000_100)
    assert (gaps.over50, gaps.over100, gaps.tick, gaps.timeline) == (2, 1, 6_000_000, 80_000_000)
    dialog.refresh()
    assert "timeline paint 80.0 ms" in dialog.summary() and "100.0 ms at 0.200 s" in dialog.summary()
    clip.lumetri = {"curve_hue_sat": [[i/64, .9] for i in range(65)]}
    w.render_program()
    assert not w.gpu_preview and w.last_frame is not None
    dialog.refresh()
    assert dialog.data[1][2] == "CPU" and "selective" in dialog.summary()
    assert "Top fallbacks:" in dialog.summary() and sum(w._gpu_recovery.reasons.values()) == 1
    clip.lumetri = {}
    pending = Future()
    with patch.object(gp.Preload.pool, "submit", return_value=pending):
        w.render_program()
        assert not w.gpu_preview and w._gpu_recovery.pending
        returning = FakeStream()
        returning.attach = lambda hwnd: None
        pending.set_result(returning)
        s.set_playhead(.55)
        w.render_program()
        assert w.playing and w.gpu_preview and w.gpu_preview.stream is returning
        assert returning.index == 16 and w._gpu_recovery.returns == 1
        dialog.refresh()
        assert "returns 1" in dialog.summary() and "D3D11VA" in dialog.summary()
    dialog.close()
    assert not dialog.live.isActive()
    print("PASS diagnostics on GPU and CPU, re-entry at the running playhead")
    stream = returning
    stream.fail = True
    w.render_program()
    assert w.gpu_preview is None and stream.closed and w.last_frame is not None
    recovery = w._gpu_recovery
    assert recovery.failures == 1
    with patch.object(gp.Preload.pool, "submit") as probe:
        assert not recovery.poll(w, size)
        recovery.fallback("device removed", .55, True)
        recovery.retry_after = 0.
        assert not recovery.poll(w, size)
        probe.assert_not_called()
    w.stop()
    assert w._gpu_recovery is None
    print("PASS bounded device retry, cleanup on Stop")
    w._begin(False)
    stream = w.gpu_preview.stream
    w.stop()
    assert not stream.closed and w.gpu_preview is None and w._gpu_expiry.isActive()
    w._begin(False)
    assert w.gpu_preview.reused and w.gpu_preview.stream is stream
    w.stop()
    w._gpu_expiry.timeout.emit()
    assert stream.closed and w._idle_gpu is None
    w._begin(False)
    stream = w.gpu_preview.stream
    w.stop()
    with patch.object(gp.playback, "source_key", return_value=("replaced",)):
        w._begin(False)
        assert stream.closed and not w.gpu_preview.reused
    w.stop()
    w.render_program()
    assert w.program.view.image is not None
s.dirty = False
w.close()
print("PASS Program playback, device failure, same-tick fallback and cleanup")
print("FAILS: 0")
