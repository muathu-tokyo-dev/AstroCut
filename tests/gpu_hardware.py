"""Windows standalone D3D11 validation. No application, audio or real projects.
Run from the repo root with a fresh scratch path. Uses a hidden native HWND.
The staging copy is only used in verification, never the timed presentation path.
"""
import ctypes as c
import json
import os
from pathlib import Path
import sys
import time

import av
import cv2
import numpy as np

sys.path.insert(0, os.getcwd())
d = Path(sys.argv[1]).resolve()
if os.getenv("ASTROCUT_CPU_RUNNER"):
    raise SystemExit("Standalone GPU validation only")
d.mkdir(parents=True, exist_ok=False)
os.environ.update(ASTROCUT_SETTINGS=str(d / "test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
from editor import gpu_preview as gp, ffmpeg_utils as fu, render, effects
from editor.model import Project, Clip
from editor.gpu_d3d11 import method, P, U, HR, check, ref, release

user = c.WinDLL("user32", use_last_error=True)
create = user.CreateWindowExW
create.argtypes = [U, c.c_wchar_p, c.c_wchar_p, U, c.c_int, c.c_int, c.c_int, c.c_int, P, P, P, P]
create.restype = P
user.DestroyWindow.argtypes = [P]


def window():
    hwnd = create(0, "STATIC", "GPU test", 0x80000000, 0, 0, 960, 540, None, None, None, None)
    assert hwnd
    return hwnd


def pixels(p):
    stage = P()
    desc = (U * 11)(p.width, p.height, 1, 1, 28, 1, 0, 3, 0, 0x20000, 0)
    check(method(p.dev, 5, HR, P, P, P)(desc, None, ref(stage)))
    try:
        p.copy(stage, p.output)
        data = (c.c_uint64 * 2)()
        check(method(p.ctx, 14, HR, P, U, U, U, P)(stage, 0, 1, 0, data))
        try:
            pitch = data[1] & 0xffffffff
            assert pitch >= p.width * 4
            return np.frombuffer(c.string_at(data[0], pitch*p.height), np.uint8).reshape(
                p.height, pitch)[:, :p.width*4].reshape(p.height, p.width, 4)
        finally:
            method(p.ctx, 15, None, P, U)(stage, 0)
    finally:
        release(stage)


def drain(p):
    # Wait for the GPU work before reporting wall time, without downloading pixels.
    event = P()
    check(method(p.dev, 24, HR, P, P)((U*2)(0, 0), ref(event)))
    try:
        method(p.ctx, 28, None, P)(event)
        get = method(p.ctx, 29, HR, P, P, U, U)
        until = time.perf_counter() + 3
        while True:
            status = get(event, None, 0, 0)
            check(status)
            if not status:
                break
            assert time.perf_counter() < until
            time.sleep(.0001)
    finally:
        release(event)


def fixture(w, h, fps, codec):
    path = d / f"{w}-{fps}-{codec}.mp4"
    if not path.exists():
        filters = ["drawbox=x=0:y=0:w=iw:h=ih/6:color=black:t=fill"]
        for bit in range(8):
            filters.append(f"drawbox=x={bit}*iw/10:y=0:w=iw/12:h=ih/7:color=white:t=fill:enable='mod(floor(n/{2**bit}),2)'")
        fu.run([fu.FFMPEG, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                f"testsrc2=size={w}x{h}:rate={fps}", "-frames:v", "126", "-vf", ",".join(filters),
                "-c:v", codec, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-threads", "4",
                "-g", "30", "-bf", "2", "-an", str(path)], check=True)
    pr = Project(width=w, height=h, fps=fps)
    path = str(path)
    pr.media[path] = media = fu.probe(path)
    clip = Clip("video", pr.tracks_of("video")[-1].id, 0., media.duration, path=path)
    clip.effects = [effects.new_effect("exposure", "e"), effects.new_effect("gamma", "g")]
    clip.effects[0]["params"].update(stops=-.45, offset=.01)
    clip.effects[1]["params"]["gamma"] = 1.18
    pr.clips.append(clip)
    return pr, clip


def verify(pr, clip):
    win, stream, r = window(), gp.Stream(), render.Renderer()
    errors = []
    try:
        with av.open(clip.path) as sw:
            for i, cpu in enumerate(sw.decode(video=0)):
                if i >= 90:
                    break
                if i == 30:
                    clip.effects[0]["on"] = False
                if i == 60:
                    clip.effects[0]["on"] = True
                req = gp.plan(r, pr, i/pr.fps)
                stream.show(*req, win, (960, 540))
                a = pixels(stream.presenter)
                assert a[:, :, 3].min() == 255
                code = sum(int(a[32, 36+96*j, 0] > 127) << j for j in range(8))
                assert code == i == stream.index, (code, i, stream.index)
                if i % 15 == 0:
                    b = cpu.to_ndarray(format="rgb24")
                    b = cv2.resize(b, (960,540), interpolation=cv2.INTER_LINEAR)
                    expected = cv2.LUT(b, np.frombuffer(req[2], np.uint8))
                    errors.append(float(np.abs(a[:, :, :3].astype(np.int16)-expected).mean()))
        assert stream.presenter.presents == 90
        print("90 correct IDs, RGB MAE vs software", errors, flush=True)
        assert max(errors) < 3.
    finally:
        stream.close()
        user.DestroyWindow(win)
        r.clear()
    # Start at a non-keyframe with fresh decoder and swap chain.
    win, stream = window(), gp.Stream()
    try:
        stream.show(*gp.plan(r, pr, 47/pr.fps), win, (960, 540))
        a = pixels(stream.presenter)
        assert sum(int(a[32,36+96*j,0] > 127) << j for j in range(8)) == 47
    finally:
        stream.close()
        user.DestroyWindow(win)
    return errors


def bench(pr, clip, gpu):
    r = render.Renderer()
    win = window() if gpu else None
    stream = gp.Stream() if gpu else None
    raw = []
    try:
        for i in range(120):
            t = i / pr.fps
            if i == 10:
                if gpu:
                    drain(stream.presenter)
                start, cpu = time.perf_counter(), time.process_time()
            t0 = time.perf_counter()
            if gpu:
                stream.show(*gp.plan(r, pr, t), win, (960, 540))
            else:
                q, a = r.render(pr, t, 960, 540)
                assert not q.isNull() and r.stats["decoded"]
            raw.append((time.perf_counter()-t0)*1000)
        if gpu:
            drain(stream.presenter)
            assert stream.presenter.presents == 120
        return dict(ms=raw[10:], startup=raw[0], wall=time.perf_counter()-start, cpu=time.process_time()-cpu)
    finally:
        if gpu:
            stream.close()
            user.DestroyWindow(win)
        r.clear()


for config in [(1280,720,30,"libx264"), (1920,1080,60,"libx264"), (3840,2160,30,"libx264"),
               (1920,1080,30,"libx265")]:
    print(config, flush=True)
    pr, clip = fixture(*config)
    errors = verify(pr, clip)
    rows = []
    for i in range(4):
        row = {k:bench(pr,clip,k=="B") for k in ("AB" if i%2==0 else "BA")}
        rows.append(row)
    for key in "AB":
        x = np.array([r[key]["ms"] for r in rows])
        print(key, "p50,p95,p99", np.percentile(x,[50,95,99]).round(3),
              "fps", round(440/sum(r[key]["wall"] for r in rows),2),
              "CPU s", sum(r[key]["cpu"] for r in rows), flush=True)
    with (d/"measurements.jsonl").open("a") as f:
        f.write(json.dumps([config, errors, rows])+"\n")
from gpu_layers import (verify_effects, verify_graphics, verify_layers, verify_program, verify_retime,
                        verify_transitions, verify_waveforms, verify_scrub_grade)
verify_layers([fu.probe(str(d/name)) for name in ("1920-60-libx264.mp4", "1280-30-libx264.mp4",
                                                 "1920-30-libx265.mp4")], window, user.DestroyWindow, pixels)
verify_retime(fu.probe(str(d/"1920-60-libx264.mp4")), fu.probe(str(d/"1280-30-libx264.mp4")),
              window, user.DestroyWindow, pixels)
verify_program(fu.probe(str(d/"1920-60-libx264.mp4")), window, user.DestroyWindow, pixels, drain)
verify_graphics(fu.probe(str(d/"1920-60-libx264.mp4")), window, user.DestroyWindow, pixels, d)
verify_effects(fu.probe(str(d/"1920-60-libx264.mp4")), window, user.DestroyWindow, pixels, d)
verify_transitions(fu.probe(str(d/"1920-60-libx264.mp4")), window, user.DestroyWindow, pixels)
verify_waveforms()
verify_scrub_grade(fu.probe(str(d/"1920-60-libx264.mp4")), d)
print("OK")
