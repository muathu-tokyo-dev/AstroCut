"""Inject FFmpeg process failures with no actual codec or device calls."""
import io
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p91"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"test.ini")
from editor import playback as pb, ffmpeg_utils as fu
from editor.render import Renderer, PipeReader
from editor.model import Clip, Project, MediaInfo

app = QApplication(sys.argv)
if os.name == "nt":
    import ctypes
    api = ctypes.windll.kernel32
    current = ctypes.c_void_p(-2)
    before = api.GetThreadPriority(current)
    try:
        with pb.presentation_priority():
            during = api.GetThreadPriority(current)
            with pb.presentation_priority():
                assert api.GetThreadPriority(current) == during
            assert api.GetThreadPriority(current) == during
            raise ValueError("frame interrupted")
    except ValueError:
        pass
    assert api.GetThreadPriority(current) == before
    assert during == (before or 1)
    print("PASS frame callback restores Windows thread priority")
report = []
src = str(out/"synthetic.mp4")
Path(src).write_bytes(b"version one")
size = 32*18*3


class Process:
    def __init__(self, payload, rc):
        self.stdout = io.BytesIO(payload)
        self.code = rc
        self.reaped = False

    def kill(self):
        pass

    def wait(self, timeout=None):
        self.reaped = True
        return self.code


def simulate(label, payload, rc, seconds, both=False):
    calls = []
    procs = []

    def fake(cmd, **kwargs):
        accelerated = "mock" in cmd
        if os.name == "nt" and accelerated:
            assert cmd[cmd.index("-filter_threads")+1] == "2"
            assert "-threads" not in cmd
        requested = float(cmd[cmd.index("-ss")+1])
        calls.append((accelerated, requested))
        if accelerated or both:
            proc = Process(payload, rc)
        else:
            proc = Process(bytes([round(requested*30)])*size, 0)
        procs.append(proc)
        return proc

    with patch.object(pb, "hw_args", return_value=["-hwaccel", "mock"]), patch.object(pb.subprocess, "Popen", fake):
        stream = pb.StreamReader(src, 30, 32, 18, 32)
        stream.start(0.)
        if payload and len(payload) >= size:
            assert stream.frame_at(0., 1.)[0, 0, 0] == 10
        frame = stream.frame_at(seconds, 1.)
        if both:
            for i in range(10):
                assert stream.frame_at(seconds+i/30, .1) is None
            assert stream.failure and len(calls) == 2
        elif rc or len(payload)%size:
            assert calls[0][0] and not calls[1][0] and len(calls) == 2
            assert stream.fallback and not stream.hw and np.all(frame == round(seconds*30))
        else:
            assert frame is None and len(calls) == 1 and not stream.failure
        report.append(dict(label=label, calls=list(calls), reason=stream.fallback, error=stream.failure))
        stream.close()
        assert all(proc.reaped for proc in procs)
        if label == "first":
            stream.start(0.)
            assert not stream.hw
            stream.close()
            Path(src).write_bytes(b"replacement, different signature")
            stream.start(0.)
            assert stream.hw
            stream.close()
            other = pb.StreamReader("separate", 30, 32, 18, 32)
            other.start(0.)
            assert other.hw
            other.close()


simulate("first", b"", 1, 29/30)
simulate("middle", bytes([10])*size, 7, 1/30)
simulate("short", bytes([10])*size + b"short", 0, 1/30)
simulate("both", b"", 1, 0., True)
simulate("natural end", b"", 0, 0.)
# A rejected native decoder must restart on exactly the requested frame.
with patch("editor.avc_seek.AvcSeek", side_effect=ValueError("unusable stream")), \
        patch.object(pb.subprocess, "Popen", return_value=Process(bytes([7])*size, 0)) as opened:
    cold = pb.StreamReader(src, 60, 32, 18, 32)
    cold.start_avc(3)
    assert not cold.wait_ready(3.) and cold.eof and cold.failure
    assert np.all(cold.frame_at(.05, 1.) == 7)
    args = opened.call_args.args[0]
    assert float(args[args.index("-ss")+1]) == .05
    cold.close()
assert cold.native is None and not cold.buffered(0)
print("PASS native startup fallback at the requested timestamp")
p = Project()
p.media[src] = MediaInfo(src, "video", 2., 32, 18)
clip = Clip("video", p.tracks_of("video")[0].id, 0., 2., path=src)
r = Renderer()
first = r._stream(p, clip)
proxy = out/"proxy.mp4"
proxy.write_bytes(b"proxy")
p.media[src].proxy = str(proxy)
r.use_proxy = True
second = r._stream(p, clip)
assert first is not second and second.path == str(proxy)
r.clear()
if os.name == "nt":
    p.media[src].vcodec = "h264"
    from editor.recent import settings
    with patch.dict(os.environ):
        os.environ.pop("ASTROCUT_HW_DECODE", None)
        settings().setValue("prefer_gpu_avc", True)
        pb.set_hw_enabled(False)
        assert not pb.prefer_gpu_avc() and not pb.hw_args()
        assert r._stream(p, clip).prefer_cpu
        r.clear()
        pb.set_hw_enabled(True)
        assert pb.prefer_gpu_avc()
        settings().setValue("prefer_gpu_avc", False)
        assert not pb.prefer_gpu_avc()
    with patch.object(pb, "prefer_gpu_avc", return_value=False):
        assert r._stream(p,clip).prefer_cpu
    r.clear()
    with patch.object(pb, "prefer_gpu_avc", return_value=True):
        assert not r._stream(p,clip).prefer_cpu
    r.clear()
    p.media[src].vcodec = "hevc"
    assert not r._stream(p,clip).prefer_cpu
    r.clear()
with patch.object(fu, "popen_out", return_value=Process(b"incomplete", 0)) as opening:
    pipe = PipeReader(src, 32, 18, 30, None)
    try:
        pipe.frame_at(0.)
        raise AssertionError("partial export frame accepted")
    except RuntimeError:
        pass
    pipe.close()
    assert opening.call_count == 1
(out/"fallback.json").write_text(json.dumps(report, indent=2))
print("PASS stream recovery, partial frame, dual failure, clean EOF, replacement and proxy")
print("FAILS: 0")
