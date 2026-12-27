"""Measure Program's unpaced decode, compositing and DXGI Present on a hidden HWND."""
import ctypes as c
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np
from PyQt6.QtCore import QRectF

from editor import gpu_preview as gp
from editor.gpu_d3d11 import P, U, HR, check, method, ref, release, residency
from editor.model import Project
from editor.render import Renderer


class Surface:
    def __init__(self, size):
        self.user = c.WinDLL("user32", winmode=0x800)
        create = self.user.CreateWindowExW
        create.argtypes = [U, c.c_wchar_p, c.c_wchar_p, U, c.c_int, c.c_int, c.c_int, c.c_int, P, P, P, P]
        create.restype = P
        self.hwnd = create(0, "STATIC", "AstroCut DXGI benchmark", 0x80000000, 0, 0,
                           *size, None, None, None, None)
        if not self.hwnd:
            raise OSError("Cannot create benchmark window")
        self.visible = False

    def winId(self):
        return self.hwnd

    def setGeometry(self, rect):
        pass

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def raise_(self):
        pass

    def deleteLater(self):
        if self.hwnd:
            self.user.DestroyWindow(P(self.hwnd))
            self.hwnd = None


def drain(p):
    event = P()
    check(method(p.dev, 24, HR, P, P)((U*2)(0, 0), ref(event)))
    try:
        method(p.ctx, 28, None, P)(event)
        get = method(p.ctx, 29, HR, P, P, U, U)
        until = time.monotonic()+10
        while True:
            rc = get(event, None, 0, 0)
            check(rc)
            if not rc:
                return
            if time.monotonic() > until:
                raise TimeoutError("GPU did not drain")
            time.sleep(.0002)
    finally:
        release(event)


def controller(pr, size):
    ns = SimpleNamespace
    hidden = ns(isVisible=lambda: False)
    view = ns(update=lambda: None, isVisible=lambda: True, fit_rect=lambda: QRectF(0, 0, *size), screen=lambda: None,
              zoom=0, safe=False, compare=False, overlay_text=False, pick_cb=None, _pen=False,
              _shape_drag=False, guides=ns(show_rulers=False, show_guides=False))
    return ns(s=ns(project=pr, playhead=0.), program=ns(view=view, cameras=hidden),
              renderer=Renderer(), shuttle=1, trim=ns(active=False, review=False),
              scopes=hidden, lumetri=hidden, previews=ns(valid=set()))


def measure(pr, size, count):
    win = controller(pr, size)
    gpu = gp.ProgramGPU(surface_factory=lambda parent: Surface(size))
    times = []
    modes = {}
    try:
        start = time.perf_counter()
        for i in range(count):
            win.s.playhead = i/pr.clock.fps
            t = time.perf_counter()
            if not gpu.display(win, size):
                raise RuntimeError(f"Frame {i}: {gpu.reason}")
            p = gpu.stream.presenter
            mode = getattr(p, "display_mode", "SDR")
            modes[mode] = modes.get(mode, 0)+1
            if not i:
                drain(p)
                first = time.perf_counter()
            else:
                times.append((time.perf_counter()-t)*1000)
        drain(p)
        end = time.perf_counter()
        return dict(adapter=gpu.adapter, size=size, frames=gpu.frames, modes=modes,
                    first_ms=(first-start)*1000, total_seconds=end-start, fps=count/(end-start),
                    steady_fps=(count-1)/(end-first), submit_ms_p50_p95_p99=np.percentile(
                        times, [50, 95, 99]).tolist(), memory=residency(p.dev))
    finally:
        gpu.stop()
        win.renderer.clear()


def timed(pr, size, count, root):
    """Play against a wall clock with a real muted Qt output, never a microphone."""
    from PyQt6.QtCore import QCoreApplication, QUrl
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from . import ffmpeg_utils as fu

    fps = float(pr.clock.fps)
    win = controller(pr, size)
    gpu = gp.ProgramGPU(surface_factory=lambda parent: Surface(size))
    audio = QAudioOutput()
    audio.setMuted(True)
    player = QMediaPlayer()
    player.setAudioOutput(audio)
    now, events = time.perf_counter, QCoreApplication.processEvents
    start = now()
    modes = {}
    samples = []
    gaps, submissions, offsets = [], [], []
    try:
        if audio.device().isNull():
            raise RuntimeError("No audio output device")
        if not gpu.prime(win, size):
            raise RuntimeError("Unsupported initial GPU scene")
        wav = root/"mix.wav"
        cmd = fu.build_audio_mix_command(pr, str(wav), str(root), end=count/fps)
        if not cmd:
            raise ValueError("A timeline with audio is required")
        fu.run(cmd, check=True, timeout=300)
        player.setSource(QUrl.fromLocalFile(str(wav.resolve())))
        loaded = QMediaPlayer.MediaStatus.LoadedMedia
        while not gpu.ahead.ready() or player.mediaStatus() != loaded:
            events()
            if now()-start > 320 or player.error() != QMediaPlayer.Error.NoError:
                raise RuntimeError(player.errorString() or "Media load timeout")
            time.sleep(.002)
        if not gpu.finish_prime(win, size):
            raise RuntimeError("GPU priming failed")
        ready = now()
        if not gpu.display(win, size):
            raise RuntimeError(gpu.reason)
        drain(gpu.stream.presenter)
        first = now()
        modes[gpu.display_mode] = 1
        player.play()
        # Opening an output endpoint is asynchronous. A call to play() does
        # not establish the audio epoch. Count any pictures missed at startup.
        while not player.position():
            events()
            if now()-first > 10:
                raise RuntimeError(player.errorString() or "Audio did not start")
            time.sleep(.001)
        audio_start = now()
        epoch = audio_start-player.position()/1000
        last = epoch
        next_sample = i = 1
        dropped = 0
        with (root/"samples.jsonl").open("x", encoding="utf8") as log:
            while i < count:
                due = epoch+i/fps
                while now() < due:
                    events()
                    time.sleep(max(0., min(.003, due-now())))
                events()
                if player.error() != QMediaPlayer.Error.NoError:
                    raise RuntimeError(player.errorString())
                target = min(count-1, max(i, int((now()-epoch)*fps)))
                dropped += target-i
                i = target
                win.s.playhead = i/fps
                t = now()
                if not gpu.display(win, size):
                    raise RuntimeError(f"Frame {i}: {gpu.reason}")
                p = gpu.stream.presenter
                elapsed = now()
                ms = (elapsed-t)*1000
                gap = (elapsed-last)*1000
                submissions.append(ms)
                gaps.append(gap)
                last = elapsed
                mode = gpu.display_mode
                modes[mode] = modes.get(mode, 0)+1
                if i >= next_sample or gap > 66:
                    events()
                    memory = residency(p.dev)
                    offset = player.position()-1000*win.s.playhead
                    if i >= next_sample:
                        next_sample = (int(i/fps)+1)*fps
                        offsets.append(offset)
                    sample = dict(frame=i, mode=mode, presented=gpu.frames, dropped=dropped,
                                  gap_ms=gap, submit_ms=ms, player_minus_pts_ms=offset,
                                  prefetched=gpu.prefetched, local=memory.get("local"),
                                  budget=memory.get("local_budget"))
                    samples.append(sample)
                    print(json.dumps(sample), file=log, flush=True)
                i += 1
        drain(gpu.stream.presenter)
        while player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia:
            events()
            if now()-epoch > count/fps+5:
                raise RuntimeError(player.errorString() or "Audio did not finish")
            time.sleep(.003)
        if abs(player.duration()-1000*count/fps) > 100 or gpu.frames+dropped != count:
            raise ValueError("Audio length or video accounting mismatch")
        def stats(a):
            return np.percentile(a, [50, 95, 99, 100]).tolist()
        return dict(adapter=gpu.adapter, size=size, audio_device=audio.device().description(),
                    audio_ms=player.duration(), elapsed_s=now()-epoch,
                    ready_s=ready-start, first_primed_ms=1000*(first-ready),
                    audio_start_ms=1000*(audio_start-first),
                    modes=modes, frames=gpu.frames, dropped=dropped, prefetched=gpu.prefetched,
                    gap_ms=stats(gaps), submit_ms=stats(submissions),
                    abs_player_minus_pts_ms=stats(np.abs(offsets)),
                    max_local=max((row["local"] for row in samples if row["local"] is not None), default=None))
    finally:
        player.stop()
        gpu.stop()
        win.renderer.clear()


def run(args):
    paced = len(args) == 5 and args[-1] == "av"
    if ((len(args) != 4 and not paced) or os.getenv("QT_QPA_PLATFORM") != "offscreen"
            or not os.getenv("ASTROCUT_SETTINGS", "").lower().endswith(".ini")
            or os.getenv("ASTROCUT_CPU_RUNNER")):
        return 2
    path, dest, level, frames = args[:4]
    root = Path(dest)
    root.mkdir(exist_ok=False)
    try:
        pr = Project.load(str(Path(path).resolve()))
        count = int(frames)
        w, h = pr.width, pr.height
        limit = int(1800*pr.clock.fps) if paced else 1800
        if (level not in ("native", "fit") or not 2 <= count <= min(limit, round(pr.duration()*pr.clock.fps))
                or not 2 <= w <= 4096 or not 2 <= h <= 4096 or w*h > 4096*2160):
            raise ValueError("Unsupported size or duration")
        ratio = min(1., 960/max(w, h)) if level == "fit" else 1.
        size = tuple(max(2, int(x*ratio)//2*2) for x in (w, h))
        result = timed(pr, size, count, root) if paced else measure(pr, size, count)
    except Exception as exc:
        result = dict(error=str(exc))
    (root/"result.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return int("error" in result)
