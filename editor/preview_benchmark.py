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
                    **counters(gpu),
                    first_ms=(first-start)*1000, total_seconds=end-start, fps=count/(end-start),
                    steady_fps=(count-1)/(end-first), submit_ms_p50_p95_p99=np.percentile(
                        times, [50, 95, 99]).tolist(), memory=residency(p.dev))
    finally:
        gpu.stop()
        win.renderer.clear()


def counters(gpu):
    stack = gpu.native
    if not stack:
        return {"shared_device": False}
    return dict(shared_device=True, decoder_opens=stack.opens, evictions=stack.evictions,
                decoder_rebinds=stack.rebinds, resizes=stack.resizes, power_changes=stack.power_changes,
                warm_errors=stack.warm_errors, direct_hdr=stack.direct, direct_sdr=stack.direct_sdr,
                decoder_slices=[s.presenter.slices for s in stack.slots if s.presenter],
                output_changes=stack.output.switches, presents=stack.output.presents)


def timed(pr, size, count, root, *, use_live=False, adaptive=False):
    """Play against a wall clock with a real muted Qt output, never a microphone."""
    from PyQt6.QtCore import QCoreApplication, QUrl
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from . import ffmpeg_utils as fu

    from .audio_sync import AudioSync
    from .livemix import LiveMix, supported, has_audio
    from .model import PlaybackIndex
    from .panels.monitor_controls import AdaptivePlayback
    quality = AdaptivePlayback()
    quality.enabled = adaptive
    initial_size = size
    sizes = []
    fps = float(pr.clock.fps)
    live = LiveMix(str(root)) if use_live else None
    clock = AudioSync()
    corrections = 0
    endpoint_s = 0.
    prime = None
    levels = []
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
        if live:
            if not supported(pr) or not has_audio(pr):
                raise ValueError("A supported live audio project is required")
            live.volume = 0.
            live.gpu_monitor = True
            endpoint = now()
            prime = live.prime_output()
            endpoint_s = now()-endpoint
            if not live.install(pr, live.render(pr, live.missing(pr))):
                raise RuntimeError("Cannot render playback stems")
            # Record the strongest pre-mute sample in each one-second bin
            # while the actual monitor mixes and feeds the endpoint.
            original = live.mix
            def measured(project, offset, frames):
                block = original(project, offset, frames)
                at = 0
                while at < frames:
                    sec, pos = divmod(offset+at, 48000)
                    length = min(frames-at, 48000-pos)
                    if sec >= count/fps:
                        break
                    while len(levels) <= sec:
                        levels.append([-1., -1])
                    row = np.abs(block[at:at+length, 0])
                    k = int(row.argmax())
                    if row[k] > levels[sec][0]:
                        levels[sec] = [float(row[k]), pos+k]
                    at += length
                return block
            live.mix = measured
        else:
            wav = root/"mix.wav"
            cmd = fu.build_audio_mix_command(pr, str(wav), str(root), end=count/fps)
            if not cmd:
                raise ValueError("A timeline with audio is required")
            fu.run(cmd, check=True, timeout=300)
            player.setSource(QUrl.fromLocalFile(str(wav.resolve())))
        loaded = QMediaPlayer.MediaStatus.LoadedMedia
        while not gpu.ahead.ready() or (not live and player.mediaStatus() != loaded):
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
        if live:
            live.start(pr, 0.)
            if not live.has_output():
                raise RuntimeError("Audio output did not open")
        else:
            player.play()
        def position():
            return live.position() if live else player.position()/1000
        while not position():
            events()
            if now()-first > 10:
                raise RuntimeError(player.errorString() or "Audio did not start")
            time.sleep(.001)
        audio_start = now()
        epoch = audio_start-position()
        index = None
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
                if live:
                    if not live.has_output():
                        raise RuntimeError("Lost audio output")
                    target_s = clock.observe(t, t-epoch, live.position(), fps, "live")
                    if target_s is not None:
                        live.seek(target_s)
                        corrections += 1
                if adaptive:
                    quality.sample(t-epoch, i, gpu=gpu.native, fps=fps, submission_ms=gpu.last_ms)
                    target_size = gp.preview_size(*initial_size, "native", 1./(2**quality.level))
                    if target_size != size:
                        size = target_size
                        sizes.append((i, size, quality.reason))
                if len(pr.clips) >= 100 and gpu.native:
                    index = PlaybackIndex.for_frame(pr, index)
                    pr._frame_index = index
                try:
                    if not gpu.display(win, size):
                        raise RuntimeError(f"Frame {i}: {gpu.reason}")
                finally:
                    pr._frame_index = None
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
                    offset = 1000*(position()-win.s.playhead)
                    if i >= next_sample:
                        next_sample = (int(i/fps)+1)*fps
                        offsets.append(offset)
                    sample = dict(frame=i, mode=mode, presented=gpu.frames, dropped=dropped,
                                  size=size, decoder_opens=gpu.native.opens if gpu.native else None,
                                  pressure=gpu.native.pressure if gpu.native else False,
                                  gap_ms=gap, submit_ms=ms, player_minus_pts_ms=offset,
                                  prefetched=gpu.prefetched, local=memory.get("local"),
                                  budget=memory.get("local_budget"))
                    samples.append(sample)
                    print(json.dumps(sample), file=log, flush=True)
                i += 1
        drain(gpu.stream.presenter)
        while (position() < count/fps if live else
               player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia):
            events()
            if now()-epoch > count/fps+5:
                raise RuntimeError(player.errorString() or "Audio did not finish")
            time.sleep(.003)
        final_audio = position()*1000 if live else player.duration()
        if live:
            (root/"levels.json").write_text(json.dumps(levels), encoding="utf8")
        if abs(final_audio-1000*count/fps) > 100 or gpu.frames+dropped != count:
            raise ValueError("Audio length or video accounting mismatch")
        def stats(a):
            return np.percentile(a, [50, 95, 99, 100]).tolist()
        return dict(adapter=gpu.adapter, size=initial_size, size_changes=sizes, audio_device=audio.device().description(),
                    **counters(gpu), audio_ms=final_audio, elapsed_s=now()-epoch,
                    endpoint_ms=1000*((prime.elapsed or 0.) if prime else endpoint_s),
                    prime_call_ms=1000*endpoint_s, corrections=corrections,
                    audio_path=("WASAPI" if live._shared else "Qt sink") if live else "Qt player",
                    ready_s=ready-start, first_primed_ms=1000*(first-ready),
                    audio_start_ms=1000*(audio_start-first),
                    modes=modes, frames=gpu.frames, dropped=dropped, prefetched=gpu.prefetched,
                    gap_ms=stats(gaps), submit_ms=stats(submissions),
                    abs_player_minus_pts_ms=stats(np.abs(offsets)),
                    max_local=max((row["local"] for row in samples if row["local"] is not None), default=None))
    finally:
        player.stop()
        if live:
            live.release()
        gpu.stop()
        win.renderer.clear()


def run(args):
    paced = len(args) == 5 and args[-1] in ("av", "live")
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
        if (level not in ("native", "fit", "qhd", "dci", "adaptive") or (level == "adaptive" and not paced) or not 2 <= count <= min(limit, round(pr.duration()*pr.clock.fps))
                or not 2 <= w <= 4096 or not 2 <= h <= 4096 or w*h > 4096*2160):
            raise ValueError("Unsupported size or duration")
        size = gp.preview_size(w, h, level)
        result = (timed(pr, size, count, root, use_live=args[-1] == "live", adaptive=level == "adaptive")
                  if paced else measure(pr, size, count))
    except Exception as exc:
        result = dict(error=str(exc))
    (root/"result.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return int("error" in result)
