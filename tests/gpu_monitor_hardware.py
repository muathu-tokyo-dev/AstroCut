"""Hidden Windows GPU monitor tests with independent PQ/HLG references."""
import ctypes as c
import os
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

if os.getenv("ASTROCUT_CPU_RUNNER"):
    raise SystemExit("Standalone hardware test only")
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)
os.environ.update(ASTROCUT_SETTINGS=str(root/"test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
sys.path.insert(0, os.getcwd())
from editor import ffmpeg_utils as fu, gpu_preview as gp, gpu_display as display
from editor.gpu_d3d11 import HR, P, U, check, method, ref, decoder_formats
from editor.gpu_scopes import ScopeReader
from editor.model import Clip, Project
from editor.preview_benchmark import Surface, controller, drain
from editor.render import image_view


def read_linear(p, texture):
    mark = len(p.refs)
    try:
        desc = (U*11)(p.width, p.height, 1, 1, 10, 1, 0, 3, 0, 0x20000)
        stage = p._make(method(p.dev, 5, HR, P, P, P), desc, None)
        p.copy(stage, texture)
        data = (c.c_uint64*2)()
        check(method(p.ctx, 14, HR, P, U, U, U, P)(stage, 0, 1, 0, data))
        try:
            return np.frombuffer(c.string_at(data[0], p.width*8), "<f2").reshape(-1, 4)[:, 0].astype(float)
        finally:
            method(p.ctx, 15, None, P, U)(stage, 0)
    finally:
        p.release_since(mark)


app = QApplication([])
size = (640, 360)
adapter, formats = decoder_formats()
print(adapter, formats)
assert "hevc10" in formats
paths = {}
pr = Project(width=640, height=360, fps=30)
lo, hi = [t.id for t in pr.tracks_of("video")[-2:]][::-1]
for trc in (1, 16, 18):
    path = paths[trc] = str(root/f"ramp{trc}.mp4")
    matrix = 1 if trc == 1 else 9
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "nullsrc=size=640x360:rate=30:duration=1,format=yuv420p10le,"
            "geq=lum=64+floor(876*X/639):cb=512:cr=512", "-c:v", "libx265", "-preset", "ultrafast",
            "-x265-params", f"pools=2:log-level=error:lossless=1:colorprim={matrix}:"
            f"transfer={trc}:colormatrix={matrix}:range=limited", path], check=True)
    pr.media[path] = fu.probe(path)
    pr.clips = [Clip("video", lo, 0., 1., path=path)]
    win = controller(pr, size)
    win.renderer.gpu_formats = formats
    win._dragging = lambda: False
    win.scopes.set_frame = lambda pixels: None
    win.program.view.image = QImage(*size, QImage.Format.Format_RGB32)
    gpu = gp.ProgramGPU()
    with patch.object(gp, "_child", lambda parent: Surface(size)):
        try:
            assert gpu.prime(win, size)
            for job in gpu.ahead.jobs:
                assert job.result(timeout=15) is not None
            assert gpu.finish_prime(win, size)
            gpu.paused(win, size)
            paused = image_view(win.program.view.image)[0, :, 2].astype(float)
            assert gpu.display(win, size), gpu.reason
            p = gpu.stream.presenter
            assert p.target_format == 10 and p.display and p.presents == 1
            signal = np.floor(876*np.arange(640)/639)/876
            expected = signal
            if trc != 1:
                if trc == 16:
                    v = signal**(32/2523)
                    nits = 10000*(np.maximum(v-.8359375, 0)/(18.8515625-18.6875*v))**(16384/2610)
                else:
                    v = np.where(signal <= .5, signal**2/3,
                                 (np.exp((signal-.55991073)/.17883277)+.28466892)/12)
                    nits = 1000*v**1.2
                light = nits/203
                z = np.maximum(0, light-.75)
                expected = (light-z+z/(1+4*z))**(1/2.4)
                assert np.max(np.abs(read_linear(p, p.output)-light)/(1+light)) < .002
                # Exercise both shader branches, without claiming a physical HDR panel.
                for wide in (True, False):
                    with patch.object(display, "hdr_enabled", return_value=wide), patch.object(
                            display, "enable_scrgb", return_value=True):
                        p.display.next_probe = 0
                        texture = p.display.map(p, p.output_view)
                        actual = read_linear(p, texture)
                        reference = nits/80 if wide else np.where(expected <= .04045, expected/12.92,
                                                                  ((expected+.055)/1.055)**2.4)
                        assert np.max(abs(actual-reference)/(1+reference)) < .004
                reader = ScopeReader(p, 2, True)
                try:
                    reader.submit(p.output_view)
                    drain(p)
                    counts, thumb = reader.poll()
                    assert counts[2].sum() == reader.height*360*3
                    assert np.abs(thumb[0, :, 0]-255*np.interp(
                        (np.arange(360)+.5)*640/360-.5, np.arange(640), expected)).mean() < 1
                finally:
                    reader.close()
            assert np.max(abs(paused-expected*255)) < 1.1
            print(trc, gpu.display_mode, "direct UAV", p.display.texture is p.back,
                  "paused max error", np.max(abs(paused-expected*255)))
        finally:
            gpu.stop()
            win.renderer.clear()

# Same SDR base across the entry and exit of a PQ overlay. No stale device
# views or 8-bit promotion of the linear composite, including a timeline seek.
base = str(root/"base.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", base], check=True)
pr.media[base] = fu.probe(base)
pr.clips = [Clip("video", lo, 0., 1., path=base),
            Clip("video", hi, .2, .5, path=paths[16], opacity=.5)]
win = controller(pr, size)
gpu = gp.ProgramGPU()
with patch.object(gp, "_child", lambda parent: Surface(size)):
    try:
        for n in (0, 1, 6, 7, 8, 21, 22, 10, 11, 24):
            win.s.playhead = n/30
            assert gpu.display(win, size), (n, gpu.reason)
            active = 6 <= n < 21
            assert gpu.stream.presenter.target_format == (10 if active else 28)
            if active:
                row = read_linear(gpu.stream.presenter, gpu.mixer.result)
                assert abs(row[-1]-5000/203) < .1 and row[0] < .001
    finally:
        gpu.stop()
        win.renderer.clear()
# Compare compact 2x2 footprints and dirty-region blending against
# full-size FP16 processing. Include fractional translation, edge clipping,
# a repeated frame, a seek, and an additional graphic.
chart = str(root/"detail.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", chart], check=True)
pr.media[chart] = fu.probe(chart)
size = (1920, 1080)
pr.width, pr.height = size
pr.clips = [Clip("video", lo, 0., 1., path=paths[16]),
            Clip("video", hi, 0., 1., path=chart, scale=.317, pos_x=.8883, pos_y=.6073, opacity=.65)]
from editor.model import Track
pr.tracks.insert(0, Track("video", "V3"))
pr.clips.append(Clip("text", pr.tracks[0].id, 0., 1., text="AstroCut", pos_y=.67, font_size=57))


def compare(compact, native=False):
    from editor.gpu_composite import Mixer
    original = Mixer.draw
    def draw(self, *args, **kw):
        kw["playback"] = compact
        return original(self, *args, **kw)
    tile = gp._inset_tile if compact else lambda *_: ()
    gpu = gp.ProgramGPU(surface_factory=lambda _: Surface(size))
    win = controller(pr, size)
    rows = []
    try:
        with (patch.object(gp, "_inset_tile", tile), patch.object(Mixer, "draw", draw),
              patch.object(gp, "shared_preview", return_value=native)):
            for index in (0, 0, 1, 6, 2):
                win.s.playhead = index/30
                assert gpu.display(win, size), gpu.reason
                assert bool(gpu.streams[1].presenter.tile) == compact
                assert bool(gpu.mixer.in_place) == compact
                if native:
                    assert gpu.native and gpu.mixer.shared == [None]
                    assert gpu.mixer.pool is gpu.native.mix_pools[10]
                    assert len({s.presenter.dev.value for s in gpu.streams}) == 1
                image = display.still_image(gpu.stream.presenter, gpu.mixer.result_view)
                rows.append(image_view(image).copy())
    finally:
        gpu.stop()
        win.renderer.clear()
    assert np.array_equal(rows[0], rows[1])
    return rows


baseline, compact = compare(False), compare(True)
diff = np.abs(np.asarray(compact, dtype=np.int16)-baseline)
print("FP16 inset mean, peak", diff.mean(), diff.max())
assert diff.mean() < .01 and diff.max() <= 3
shared = compare(True, True)
assert np.max(np.abs(np.asarray(shared, dtype=np.int16)-compact)) <= 1

# Switch the actual decoder inputs on one HWND. Test the fused compute
# path against the two-pass still even on a desktop using scRGB.
size = (640, 360)
pr.width, pr.height = 3840, 2160
pr.clips = [Clip("video", lo, i*.4, .4, path=path)
            for i, path in enumerate((base, paths[16], paths[18], base))]
gpu = gp.ProgramGPU(surface_factory=lambda _: Surface(size))
win = controller(pr, size)
try:
    assert gpu.prime(win, size)
    assert gpu.ahead.jobs[0].result(timeout=20)
    assert gpu.finish_prime(win, size)
    output = gpu.native.output
    chain = output.chain.value
    for index in (0, 1, 12, 13, 24, 25, 36, 13, 25, 0):
        win.s.playhead = index/30
        assert gpu.display(win, size), gpu.reason
        assert output.chain.value == chain and gpu.native.output is output
        s = gpu.stream
        p = s.presenter
        assert p.dev.value == output.dev.value
        assert p.hdr == (0, 16, 18, 0)[index//12]
        assert 0 < p.slices <= 20
        if p.hdr or p.target_format == display.RGBA:
            layer, = gp.scene(win.renderer, pr, win.s.playhead, size)
            p.convert(s.frame, layer.curve)
            reference = display.still_image(p, p.output_view)
            mark = len(p.refs)
            try:
                screen = display.Display(p, display.RGBA)
                p.convert(s.frame, layer.curve, screen=screen.target)
                with patch.object(display.Display, "map", return_value=screen.texture):
                    actual = display.still_image(p, p.output_view)
                delta = np.abs(image_view(actual).astype(np.int16)-image_view(reference))
                assert delta.max() <= (2 if p.hdr else 0), (p.hdr, delta.max())
            finally:
                p.release_since(mark)
    assert output.presents == 10 and gpu.native.warm_errors == 0
    if not output.display.floating and output.display.texture is output.back:
        assert gpu.native.direct_sdr == 4 and gpu.native.direct == 6
    print("Native decoder slices", [s.presenter.slices for s in gpu.native.slots if s.presenter])
    # Under memory pressure, release parked decoders and suspend warmup.
    from editor import gpu_playback as native
    # Change only output size. The D3D device, decoder and clock survive.
    device = gpu.native.device
    current = gpu.stream
    for resized in ((512, 288), size):
        assert gpu.display(win, resized), gpu.reason
        assert gpu.native.device is device and gpu.stream is current
        assert gpu.native.size == resized and gpu.native.output.width == resized[0]
    assert gpu.native.resizes == 2
    with patch.object(native, "power_source", side_effect=[0, 1]):
        gpu.native.power = None
        for n in (16, 24):
            gpu.native.frames = n
            assert gpu.display(win, size), gpu.reason
        assert gpu.native.power_changes == 1 and gpu.native.settle_until > 0
    with patch.object(native, "residency", return_value={"local_budget": 100, "local": 90}):
        gpu.native.frames = 90
        assert gpu.display(win, size), gpu.reason
        assert gpu.native.pressure and len(gpu.native.slots) == 1
    with patch.object(native, "residency", return_value={"local_budget": 100, "local": 50}):
        gpu.native.frames = 180
        assert gpu.display(win, size), gpu.reason
        assert not gpu.native.pressure
    # Switch two compatible files with visibly different pixels. Recheck
    # the first picture after flush, and reject a mismatched configuration.
    red = str(root/"red.mp4")
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=red:s=640x360:r=30:d=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", red], check=True)
    media = fu.probe(red)
    from editor.gpu_decode import Decoder
    idle = Decoder(device, pr.media[base])
    try:
        idle.lib.astro_preview_pool(idle.ptr)
        idle.read(pr.media[base], 3)
        assert Decoder.switch_idle([idle], pr.media[paths[16]]) is None
        assert Decoder.switch_idle([idle], media) is idle
        assert idle.frame is None and idle.index == -1
        idle.read(media, 0)
        p = native.Presenter(idle.frame, None, *size)
        try:
            p.convert(idle.frame, gp.IDENTITY)
            image = display.still_image(p, p.output_view)
            pixel = image.pixelColor(20, 20)
            assert pixel.red() > 240 and pixel.blue() < 10 and pixel.green() < 10
        finally:
            p.close()
    finally:
        idle.close()
finally:
    gpu.stop()
    win.renderer.clear()
print("OK")
