"""Hardware export acceptance test. Only generated files in a fresh directory."""
import os
from pathlib import Path
import sys
import time

import av
import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication

if os.getenv("ASTROCUT_CPU_RUNNER"):
    raise SystemExit("Standalone GPU validation only")
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)
os.environ.update(ASTROCUT_SETTINGS=str(root/"test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
os.environ.pop("ASTROCUT_GPU_EXPORT", None)
sys.path.insert(0, os.getcwd())
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project
from editor.panels.export import ExportJob

app = QApplication([])
backend = sys.argv[2] if len(sys.argv) > 2 else "qsv"
pr = Project(width=1280, height=720, fps=30)
lo, hi = [tr.id for tr in pr.tracks_of("video")[-2:]][::-1]
a, b = [str(root/name) for name in ("a.mp4", "b.mp4")]
for path, filt in ((a, "testsrc2"), (b, "smptebars")):
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", filt+"=size=1280x720:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-c:a", "aac", path], check=True)
    pr.media[path] = fu.probe(path)
pr.clips = [Clip("video", lo, i*.5, .5, path=path) for i, path in enumerate((a, b, a))]
pr.clips.extend([Clip("audio", pr.tracks_of("audio")[0].id, 0., 1.5, path=a),
                 Clip("video", hi, .25, 1., path=b, scale=.4, opacity=.8,
                      lumetri={"exposure": .5})])


def export(tag, codec="h264", gpu=True, cancel=False, **kwargs):
    dst = root/(tag+".mp4")
    settings = dict(out=str(dst), format="mp4_"+codec, hw=codec+"_"+backend, gpu_export=gpu,
                    size=(1280, 720), fps=30, range=(0., 1.5), video=True, captions="none",
                    audio=True, start_tc="00:00:01:00", metadata={"title": "GPU validation"})
    settings.update(kwargs)
    job = ExportJob(pr.to_dict(), settings)
    events = []
    job.done.connect(lambda *args: events.append(args))
    if cancel:
        dst.write_bytes(b"keep")
        job.progress.connect(lambda n, _: job.cancel() if n > .2 else None)
    start = time.perf_counter()
    job.run()
    print(tag, round(time.perf_counter()-start, 3), events, job.attempts)
    if cancel:
        assert not events[0][0] and job.attempts[0]["status"] == "cancelled"
        assert dst.read_bytes() == b"keep"
    else:
        assert events[0][0] and job.attempts[0]["status"] == "encoded"
    return dst, job.attempts[0]


def check(path, count, rate, audio=True):
    with av.open(str(path)) as f:
        v = f.streams.video[0]
        assert v.frames == count and f.metadata["title"] == "GPU validation"
        assert v.metadata["timecode"] == "00:00:01:00"
        assert bool(f.streams.audio) == audio
        if audio:
            a = f.streams.audio[0]
            assert abs(float(a.duration*a.time_base)-1.5) < .002
        timestamps = [frame.pts*frame.time_base for frame in f.decode(video=0)]
        assert len(timestamps) == count and all(abs(t-i/rate) < 1e-6 for i, t in enumerate(timestamps))


base, _ = export("standard", gpu=False, rate=("vbr1", 8., 12.))
direct, result = export("direct", rate=("vbr1", 8., 12.), profile="High", level="4.2")
assert result.get("pipeline") == "D3D11"
check(direct, 45, 30)
assert result["devices"] == 1 and result["decoder_reuses"] > 0
assert 0 < result["direct_nv12"] < 45 and not result["direct_p010"]
if backend == "qsv":
    with av.open(str(direct)) as f:
        assert any(int(frame.pict_type) == 3 for frame in f.decode(video=0))
with av.open(str(base)) as x, av.open(str(direct)) as y:
    diffs = []
    for left, right in zip(x.decode(video=0), y.decode(video=0)):
        l, r = (f.to_ndarray(format="bgr24") for f in (left, right))
        diffs.append(cv2.norm(l, r, cv2.NORM_L1)/l.size)
    print("BGR MAE (mean / worst frame)", sum(diffs)/len(diffs), max(diffs))
    assert len(diffs) == 45 and max(diffs) < 6.
hevc, result = export("hevc", codec="hevc", profile="Main")
assert result.get("pipeline") == "D3D11"
check(hevc, 45, 30)
frac, result = export("fractional", fps=30000/1001, audio=False, rate=("cbr", 10., 10.))
assert result.get("pipeline") == "D3D11"
check(frac, 45, 30000/1001, False)
from editor import effects
pr.clips[-1].effects = [effects.new_effect(name, str(i)) for i, name in enumerate(
    ("horizontal_flip", "gamma", "vertical_flip", "posterize"))]
main10, result = export("main10", codec="hevc", bit_depth=10, pix_fmt="p010le", profile="main10")
assert result.get("pipeline") == "D3D11"
check(main10, 45, 30)
with av.open(str(main10)) as f:
    assert f.streams.video[0].codec_context.pix_fmt == "yuv420p10le"
pr.clips[-1].effects = []
export("cancel", cancel=True, replace=True)
pr.clips[1].enabled = pr.clips[-1].enabled = False
gap, result = export("gap")
assert result.get("gpu_fallback") and "pipeline" not in result
check(gap, 45, 30)
for transfer in (16, 18):
    src = str(root/f"hdr{transfer}.mp4")
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=size=1280x720:rate=30:duration=1.5,format=yuv420p10le", "-c:v", "libx265",
            "-preset", "ultrafast", "-x265-params",
            f"pools=3:log-level=error:colorprim=9:transfer={transfer}:colormatrix=9:range=limited",
            "-pix_fmt", "yuv420p10le", src], check=True)
    pr.media[src] = fu.probe(src)
    pr.clips = [Clip("video", lo, 0., 1.5, path=src)]
    path, result = export(f"out{transfer}", codec="hevc", bit_depth=10, pix_fmt="p010le",
                          profile="main10", hdr=transfer, audio=False)
    assert result.get("pipeline") == "D3D11"
    check(path, 45, 30, False)
    with av.open(src) as source, av.open(str(path)) as f:
        cc = f.streams.video[0].codec_context
        assert (cc.pix_fmt, cc.color_trc, cc.colorspace, cc.color_primaries, cc.color_range) == (
            "yuv420p10le", transfer, 9, 9, 1)
        for left, right in zip(source.decode(video=0), f.decode(video=0)):
            x, y = (frame.to_ndarray(format="yuv420p10le") for frame in (left, right))
            assert cv2.norm(x, y, cv2.NORM_L1)/x.size < 12
    assert result["direct_p010"] == 45 and not result["fp16_frames"]
    # Exercise a cut from original P010 to mixed linear-light video and back.
    pr.clips += [Clip("video", hi, .5, .5, path=b, opacity=.25, scale=.5)]
    mixed, result = export(f"mixed{transfer}", codec="hevc", bit_depth=10, pix_fmt="p010le",
                           profile="main10", hdr=transfer, audio=False)
    assert result["direct_p010"] == 30 and result["fp16_frames"] == 15
    check(mixed, 45, 30, False)
    with av.open(src) as source, av.open(str(mixed)) as output:
        for i, (left, right) in enumerate(zip(source.decode(video=0), output.decode(video=0))):
            x, y = (frame.to_ndarray(format="yuv420p10le")[:720] for frame in (left, right))
            if i == 20:
                assert cv2.absdiff(x, y)[250:470, 400:880].mean() > 10
            if i in (3, 39):
                assert cv2.absdiff(x, y).mean() < 12
pr.clips = [Clip("video", lo, 0., 1.5, path=a, speed=.5, interp="flow"),
            Clip("text", hi, 0., 1.5, text="AstroCut • Tiếng Việt")]
graded = pr.clips[0]
graded.lumetri = {"curve_master": [[0., 0.], [.5, .6], [1., 1.]]}
for mode in ("flow", "blend"):
    graded.interp = mode
    path, result = export(mode, codec="hevc", bit_depth=10, pix_fmt="p010le",
                          profile="main10", audio=False)
    check(path, 45, 30, False)
    assert result["fp16_frames"] == 45 and result[mode+"_layers"] == 22
    assert result["vector_rasters"] == 1
    with av.open(str(path)) as output:
        cc = output.streams.video[0].codec_context
        assert (cc.color_trc, cc.colorspace, cc.color_primaries, cc.color_range) == (1, 1, 1, 1)

# Neutral ramps make rounding, wrong transfer functions and gamma-space
# compositing observable independently of the editor's own color helpers.
for transfer in (1, 16):
    src = str(root/f"ramp{transfer}.mp4")
    matrix = 1 if transfer == 1 else 9
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "nullsrc=size=1280x720:rate=30:duration=1.5,format=yuv420p10le,"
            "geq=lum=64+floor(876*X/1279):cb=512:cr=512", "-c:v", "libx265",
            "-preset", "ultrafast", "-x265-params",
            f"pools=3:log-level=error:lossless=1:colorprim={matrix}:transfer={transfer}:"
            f"colormatrix={matrix}:range=limited", src], check=True)
    pr.media[src] = fu.probe(src)
    pr.clips = [Clip("video", lo, 0., 1.5, path=src, opacity=1. if transfer == 1 else .5)]
    path, result = export(f"graded{transfer}", codec="hevc", bit_depth=10, pix_fmt="p010le",
                          profile="main10", hdr=0 if transfer == 1 else 16, audio=False,
                          rate=("vbr1", 10., 12.))
    assert result["fp16_frames"] == 45
    check(path, 45, 30, False)
    with av.open(str(path)) as output:
        y = next(output.decode(video=0)).to_ndarray(format="yuv420p10le")[:720]
    reference = 64+np.floor(876*np.arange(1280)/1279)
    if transfer == 16:
        p = ((reference-64)/876)**(32/2523)
        linear = (np.maximum(p-.8359375, 0)/(18.8515625-18.6875*p))**(16384/2610)
        p = (.5*linear)**(2610/16384)
        reference = 64+876*((.8359375+18.8515625*p)/(1+18.6875*p))**(2523/32)
    mae = np.abs(y-reference).mean()
    print("Main10 transfer, luma MAE, levels", transfer, mae, np.unique(y).size)
    assert mae < 3 and np.unique(y).size > 400
print("OK")
