"""Playback decoding: hardware (GPU) decoding and decode-ahead for smooth playback.

* ``StreamReader``: decode ahead with PyAV on eligible AVC clips, or an FFmpeg pipe. On Windows,
  prefer CPU for AVC startup. A GPU request can fall back to software. Scaling, BGR conversion
  and Qt presentation remain CPU work. Measure both throughput and CPU time on the target device.
* ``hw_capture``: an OpenCV capture for scrubbing / paused frames. GPU decoding only for HEVC / AV1 / VP9
  (seeks 2× faster there); H.264 and others decode faster on the CPU (OpenCV's D3D11 path copies every
  frame back and its open costs ~100 ms): measured Dec 2026, 1080p H.264 paused frame 11.0 → 6.4 ms, worst
  seek 253 → 167 ms; 4K HEVC seek 180 (CPU) vs 80 ms (GPU).

Measured on an Intel Iris Xe laptop (i7-1165G7), preview size 960 px:
  1080p H.264 12.2 → 4.1 ms/frame, 1080p HEVC 10.3 → 4.3, 4K H.264 43.7 → 15.1; seeks 286 → 114 ms (1080p),
  1286 → 377 ms (4K).
"""
from __future__ import annotations

import os
import math
import subprocess
import threading
import time
from collections import deque
from contextlib import contextmanager

import cv2
import numpy as np

from . import ffmpeg_utils as fu


class FrameGaps:
    """Constant-space Program tick timing for 50–60 fps. No inference about display refresh."""
    def __init__(self):
        self.last = None
        self.paint = self.over50 = self.over100 = 0
        self.worst = self.position = self.tick = self.timeline = 0

    def record(self, position, start, end, paint):
        if self.last is not None:
            gap = end - self.last
            self.over50 += gap >= 50_000_000
            self.over100 += gap >= 100_000_000
            if gap > self.worst:
                self.worst, self.position = gap, position
                self.tick, self.timeline = end - start, paint - self.paint
        self.last, self.paint = end, paint

    def summary(self):
        return (f"Program tick gaps ≥50 ms: {self.over50}, ≥100 ms: {self.over100}"
                f" · longest {self.worst/1e6:.1f} ms at {self.position:.3f} s"
                f" · timeline paint {self.timeline/1e6:.1f} ms · tick work {self.tick/1e6:.1f} ms")


class FrameAlarm:
    """A local, single-shot Windows deadline. Never change global timer resolution."""

    def __init__(self, parent, callback):
        import ctypes
        from PyQt6.QtCore import QWinEventNotifier

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        create = api.CreateWaitableTimerExW
        create.restype = ctypes.c_void_p
        # Auto-reset, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION.
        handle = ctypes.c_void_p(create(None, None, 2, 0x100002))
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.notifier = QWinEventNotifier(handle.value, parent)
            self.notifier.setEnabled(False)
            self.notifier.activated.connect(self._ready)
        except Exception:
            api.CloseHandle(handle)
            raise
        self.notifier.destroyed.connect(lambda: api.CloseHandle(handle))
        self.api, self.handle = api, handle
        self.callback = callback
        self._task = None
        self._avrt = None
        try:
            avrt = ctypes.WinDLL("avrt")
            avrt.AvSetMmThreadCharacteristicsW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
            avrt.AvSetMmThreadCharacteristicsW.restype = ctypes.c_void_p
            avrt.AvRevertMmThreadCharacteristics.argtypes = [ctypes.c_void_p]
            self._avrt = avrt
        except (OSError, AttributeError):
            pass  # A high-resolution timer also works without MMCSS.
        self.armed = False
        self._dispatcher = None
        self._wait = ctypes.WinDLL("user32").MsgWaitForMultipleObjectsEx
        self._wait.argtypes = [ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p),
                               ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        self._wait.restype = ctypes.c_ulong
        self._handles = (ctypes.c_void_p * 1)(handle.value)
        self.notifier.destroyed.connect(self.end_playback)

    def begin_playback(self):
        if self._dispatcher is None:
            from PyQt6.QtCore import QAbstractEventDispatcher
            self._dispatcher = QAbstractEventDispatcher.instance()
            self._dispatcher.awake.connect(self._on_wake)
            self._dispatcher.aboutToBlock.connect(self._idle)
        # Register once on the Qt thread. A boost inside _tick alone cannot
        # protect the wait between the timer firing and the first callback.
        if self._task is None and self._avrt is not None:
            import ctypes
            index = ctypes.c_ulong()
            self._task = self._avrt.AvSetMmThreadCharacteristicsW("Playback", ctypes.byref(index)) or 0

    def _idle(self):
        # In the idle part of the event loop, let the UI thread wait for
        # either the frame or any Windows message. Never pump nested events.
        if not self.armed or self.notifier.isEnabled():
            return
        left = self._due - time.monotonic()
        if left > .020:
            return
        # QS_ALLINPUT, MWMO_INPUTAVAILABLE. A pending input or timer message
        # returns immediately to Qt. The precise QTimer remains a backstop.
        if left > 0 and self._wait(1, self._handles, math.ceil(left*1000), 0x04ff, 4) != 0:
            return
        if self.armed and self._dispatcher is not None:
            self._dispatcher.wakeUp()
            self._ready()

    def _on_wake(self):
        # Windows can deliver other messages long before the signalled
        # handle reaches Qt. Serve an overdue frame on that first wake;
        # the receiver rechecks the actual media clock before drawing.
        if self.armed and time.monotonic() >= self._due:
            self._ready()

    def end_playback(self):
        if self._dispatcher is not None:
            self._dispatcher.awake.disconnect(self._on_wake)
            self._dispatcher.aboutToBlock.disconnect(self._idle)
            self._dispatcher = None
        task, self._task = self._task, None
        if task:
            self._avrt.AvRevertMmThreadCharacteristics(task)

    def start(self, seconds):
        import ctypes
        self._due = time.monotonic() + seconds
        due = ctypes.c_longlong(-max(1, math.ceil(seconds * 10_000_000)))
        if not self.api.SetWaitableTimer(self.handle, ctypes.byref(due), 0, None, None, 0):
            self.stop()
            return False
        self.armed = True
        self.notifier.setEnabled(self._dispatcher is None or seconds > .020)
        return True

    def _ready(self, *_):
        if self.armed:
            self.armed = False
            self.callback()

    def stop(self):
        self.end_playback()
        self.disarm()

    def disarm(self):
        self.armed = False
        self.notifier.setEnabled(False)
        self.api.CancelWaitableTimer(self.handle)


@contextmanager
def presentation_priority():
    """Keep a Windows frame callback ahead of competing decoder workers."""
    raised = False
    if os.name == "nt":
        import ctypes
        api = ctypes.windll.kernel32
        thread = ctypes.c_void_p(-2)  # GetCurrentThread pseudo-handle
        # Respect a non-default priority, including one set by the host.
        if api.GetThreadPriority(thread) == 0:
            raised = api.SetThreadPriority(thread, 1)  # ABOVE_NORMAL
    try:
        yield
    finally:
        if raised:
            api.SetThreadPriority(thread, 0)


AHEAD = 6                   # frames decoded ahead of the playhead
RESTART_AHEAD_S = 1.5       # a request further ahead than this restarts the decoder at that time
MAX_RATE = 4.0              # faster clips (source seconds per second) use the seeking reader instead

_hw_ok = {}


def source_key(path):
    try:
        stat = os.stat(path)
        return path, stat.st_size, stat.st_mtime_ns, stat.st_ino
    except (ValueError, OSError):
        return path, None


def hw_enabled() -> bool:
    """Hardware decoding on (default) — settings key "hw_decode", or env ASTROCUT_HW_DECODE=0 to switch off."""
    env = os.environ.get("ASTROCUT_HW_DECODE")
    if env is not None:
        return env not in ("0", "false", "off")
    try:
        from .recent import settings
        return str(settings().value("hw_decode", "true")).lower() not in ("false", "0")
    except Exception:
        return True


def set_hw_enabled(on: bool):
    from .recent import settings
    settings().setValue("hw_decode", bool(on))
    if on and fu.LINUX:
        from . import linux_gpu
        linux_gpu.warmup()


def prefer_gpu_avc():
    # Explicit user / environment overrides take priority over automatic routing.
    if not hw_enabled():
        return False
    if os.getenv("ASTROCUT_HW_DECODE") is not None:
        return True
    from .recent import settings
    if fu.LINUX:
        from . import linux_gpu
        if not linux_gpu.avc_ready():
            return False
    return settings().value("prefer_gpu_avc", fu.LINUX, type=bool)


def hw_args() -> list[str]:
    """FFmpeg input options for GPU decoding on this platform ([] = software)."""
    if not hw_enabled():
        return []
    if os.name == "nt":
        return ["-hwaccel", "d3d11va"]
    if os.uname().sysname == "Darwin":
        return ["-hwaccel", "videotoolbox"]
    # Explicit Linux paths are selected per preview stream. Keep export
    # decode deterministic when the hardware encoder is retried on CPU.
    return [] if fu.LINUX else ["-hwaccel", "auto"]


HW_SEEK_CODECS = ("hevc", "hvc1", "hev1", "av01", "av1", "vp09", "vp90")    # FOURCCs the GPU seeks faster


def capture_codec(cap) -> str:
    try:
        return int(cap.get(cv2.CAP_PROP_FOURCC)).to_bytes(4, "little").decode("ascii", "replace").lower()
    except Exception:
        return ""


def hw_capture(path: str):
    """cv2.VideoCapture with hardware decoding when it works for this file and helps (HEVC / AV1 / VP9),
    else software. Returns (capture, used_hw)."""
    key = (source_key(path), cv2.__version__)
    if hw_enabled() and _hw_ok.get(key, True):
        cap = cv2.VideoCapture(path)
        if not capture_codec(cap).strip().startswith(HW_SEEK_CODECS):
            return cap, False
        cap.release()
        accel = cv2.VIDEO_ACCELERATION_D3D11 if os.name == "nt" else cv2.VIDEO_ACCELERATION_ANY
        try:
            cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_HW_ACCELERATION, accel])
            if cap.isOpened() and cap.get(cv2.CAP_PROP_HW_ACCELERATION) > 0:
                ok, _ = cap.read()
                if ok:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    return cap, True
            cap.release()
        except Exception:
            pass
        _hw_ok[key] = False
    cap = cv2.VideoCapture(path)
    return cap, False


def out_size(w: int, h: int, max_w: int) -> tuple[int, int]:
    """The preview frame size for a w×h file (same as CvReader's resize: width capped at max_w)."""
    if w <= 0 or h <= 0:
        return max_w, max_w * 9 // 16
    if w <= max_w:
        return w, h
    return max_w, max(2, int(h * max_w / w))


def ahead_limit(fps, size):
    """Cover a short scheduling stall at 50/60 Hz, bounded by 24 MiB per queue."""
    if 50 <= fps <= 60.1:
        return max(AHEAD, min(16, (24 << 20) // max(1, size)))
    return AHEAD


class StreamReader:
    """Sequential decoder for playback (see the module doc). ``frame_at(t, wait)`` returns the frame at
    source time t, or None while the decoder is still starting (the caller shows another reader's frame)."""

    def __init__(self, path: str, fps: float, w: int, h: int, max_w: int):
        self.path = path
        self.fps = fps if fps and fps > 1 else 30.0
        self.w, self.h = out_size(w, h, max_w)
        self.size = self.w * self.h * 3
        self.stride = 1
        self.capacity = ahead_limit(self.fps, self.size)
        self.cond = threading.Condition()
        self.frames: deque = deque()            # (index, frame) decoded and not yet shown
        from .native_core import playback
        self._take_ready = playback.take if playback is not None else None
        self.t0 = 0.0                           # source time of frame index 0 of the running decoder
        self.missing = False
        self.waited = 0.0
        self.gen = 0                            # bumped at every (re)start: old threads stop
        self.native = None
        self.prefer_cpu = False
        self.device = None
        self.proc = None
        self.eof = False
        self.delivered = False                  # the running decoder has produced a frame
        self.last = None
        self.last_idx = -1
        self.used = time.monotonic()
        self.restarts = 0
        self.hw = False
        self.failure = self.fallback = ""
        self.duration = 0.
        self.identity = source_key(path)
        self.disabled = None
        self.started_at = 0.0
        self.limit_threads = False
        self.first_latency = None               # s from (re)start to the first frame, last time

    # ------------------------------------------------------------------ decoder
    def adopt(self, reader):
        """Consume an exact, already-open 60 Hz AVC reader on a single producer."""
        first = reader.last
        if first.shape[:2] != (self.h, self.w):
            first = cv2.resize(first, (self.w, self.h), interpolation=cv2.INTER_AREA)
        self.t0 = reader.last_idx/self.fps
        self.gen += 1
        self.native = threading.Event()
        self.frames.append((0, first))
        self.first_latency = 0.
        self.delivered = True
        threading.Thread(target=self._decode_avc, args=(reader, self.gen, self.native), daemon=True).start()

    def start_avc(self, index):
        """Start an eligible, new AVC stream before a pending paused seek paints."""
        self.gen += 1
        self.native = threading.Event()
        self.t0 = index/self.fps
        self.started_at = time.monotonic()
        threading.Thread(target=self._decode_avc, args=(None, self.gen, self.native, index), daemon=True).start()

    def _decode_avc(self, reader, gen, cancel, index=0):
        reason = ""
        k = 1 if reader is not None else 0
        cap = None
        try:
            from av.video.reformatter import VideoReformatter
            converter = VideoReformatter()
            if reader is None:
                from .avc_seek import AvcSeek
                cap = AvcSeek(self.path, self.fps)
                if index:
                    cap.seek(index)
            else:
                cap = reader.cap
            cap.cancel = cancel
            while not cancel.is_set():
                with self.cond:
                    # Do not saturate all cores filling sixteen slots on every
                    # layer while Qt presents the first few frames after Play.
                    while self.gen == gen and not cancel.is_set():
                        target = min(self.capacity, 5 + max(0, self.last_idx)//4)
                        if len(self.frames) < target:
                            break
                        self.cond.wait(.2)
                    if self.gen != gen or cancel.is_set():
                        return
                if cap.index >= cap.stream.frames:
                    if self.duration and self.t0 + (k+1.5)/self.fps < self.duration:
                        reason = "Unexpected end of AVC preview"
                    break
                image = cap._next()
                frame = converter.reformat(image, width=self.w, height=self.h, format="bgr24",
                                           interpolation="BILINEAR", threads=2).to_ndarray()
                with self.cond:
                    if self.gen != gen or cancel.is_set():
                        return
                    self.frames.append((k, np.ascontiguousarray(frame)))
                    if not self.delivered:
                        self.first_latency = time.monotonic() - self.started_at
                        self.delivered = True
                    self.cond.notify_all()
                k += 1
        except Exception as ex:
            reason = "AVC preview: " + type(ex).__name__
        finally:
            if reader is not None:
                reader.close()
            elif cap is not None:
                cap.release()
            with self.cond:
                if self.gen == gen and not cancel.is_set():
                    self.failure = reason
                    self.eof = True
                    self.cond.notify_all()

    def start(self, t: float):
        """(Re)start decoding at source time t (also called ahead of time, before the clip is reached)."""
        self._kill()
        with self.cond:
            self.gen += 1
            gen = self.gen
            self.frames.clear()
            # Seek at or immediately before the boundary of the containing frame.
            self.t0 = max(0, math.floor(t*self.fps+1e-6))/self.fps
            self.first_latency = self.last = None
            self.eof = False
            self.delivered = False
            self.last_idx = -1
        self.restarts += 1
        self.started_at = time.monotonic()
        self.failure = ""
        self.identity = source_key(self.path)
        hw = [] if self.prefer_cpu else hw_args()
        gpu_filter = None
        if fu.LINUX and self.device and not self.prefer_cpu and hw_enabled() and not (self.w % 2 or self.h % 2):
            from . import linux_gpu
            hw, gpu_filter = linux_gpu.preview_args(self.device, self.w, self.h)
        self.config = self.identity, self.w, self.h, self.fps, tuple(hw), fu.FFMPEG
        if self.disabled == self.config:
            hw = []
        else:
            self.fallback = ""
        self.hw = bool(hw)
        # Leave CPU time for painting and the sequential reader during a cold seek.
        threads = []
        if hw and (os.name == "nt" or fu.LINUX):
            # Hardware frames still need CPU conversion to BGR.
            # Avoid a full filter thread pool for each simultaneous layer.
            threads = ["-filter_threads", "2"]
        elif self.limit_threads and not hw:
            threads = ["-threads", "4", "-filter_threads", "2"]
        video_filter = f"scale={self.w}:{self.h}:flags=bilinear"
        if hw and gpu_filter:
            video_filter = gpu_filter
        cadence = []
        if self.stride > 1:
            # Drop before scaling and the raw pipe. Preserve original indices below.
            video_filter = f"select='not(mod(n,{self.stride}))'," + video_filter
            cadence = ["-fps_mode", "passthrough"]
        cmd = [fu.FFMPEG, "-v", "error", "-nostdin", *hw, *threads, "-ss", f"{int(self.t0*1_000_000)/1_000_000:.6f}", "-i", self.path,
               "-an", "-sn", "-dn", "-vf", video_filter, *cadence, "-pix_fmt", "bgr24",
               "-f", "rawvideo", "-"]
        # Keep normal priority throughout playback so a busy system cannot
        # starve the decoder once the short startup bridge is gone.
        flags = fu.NO_WINDOW
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                    creationflags=flags, bufsize=self.size * 2)
        except OSError:
            with self.cond:
                self.failure = "Decoder could not start"
                self.eof = True
                self.cond.notify_all()
            return
        self.proc = proc
        threading.Thread(target=self._run, args=(proc, gen), daemon=True).start()

    def _run(self, proc, gen):
        k = 0
        out = proc.stdout
        while True:
            try:
                buf = out.read(self.size)
            except (OSError, ValueError):
                reason = "Decoder pipe closed"
                break
            if len(buf) < self.size:
                try:
                    code = proc.wait(timeout=1.)
                    reason = "Incomplete frame" if buf else ("Decoder exited with error" if code else "")
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    reason = "Decoder did not exit"
                if not reason and self.duration and self.t0 + (k+1.5)/self.fps < self.duration:
                    reason = "Unexpected end of video"
                break
            frame = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)
            with self.cond:
                while len(self.frames) >= self.capacity and self.gen == gen:
                    self.cond.wait(0.2)
                if self.gen != gen:
                    return
                self.frames.append((k, frame))
                if not self.delivered:
                    self.first_latency = time.monotonic() - self.started_at
                self.delivered = True
                self.cond.notify_all()
            k += self.stride
        with self.cond:
            if self.gen == gen:
                self.failure = reason
                self.eof = True
                self.cond.notify_all()

    def _kill(self):
        if self.native is not None:
            with self.cond:
                self.native.set()
                self.native = None
                self.cond.notify_all()
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.kill()
                p.stdout.close()
            except Exception:
                pass
            # reap it in the background: wait() can take a moment and the UI thread must not block
            threading.Thread(target=lambda: p.wait(timeout=5), daemon=True).start()

    # ------------------------------------------------------------------ frames
    def frame_at(self, t: float, wait: float = 0.05):
        self.used = time.monotonic()
        deadline = self.used + max(0., wait)
        for _ in range(2):
            frame = self._take(t, deadline)
            if (fu.LINUX and self.hw and self.missing and not self.delivered
                    and time.monotonic() - self.started_at > 5):
                self.failure = "Hardware decoder startup timeout"
            if not self.failure or not self.missing:
                return frame
            if self.native is not None:
                self.start(t)
                continue
            if not self.hw:
                return None
            # Retry only the failing configuration, once, at the current request.
            self.disabled = self.config
            self.fallback = self.failure
            self.start(t)
        return None

    def _take(self, t, deadline):
        with self.cond:
            started = self.proc is not None or self.native is not None or self.eof
            if self._take_ready and started and self.delivered and not self.failure and self.frames:
                ready = self._take_ready(self.frames, self.frames.popleft, t, self.t0,
                                         self.fps, self.stride, self.last_idx)
                if ready is not None:
                    self.last_idx, self.last = ready
                    self.cond.notify_all()
                    self.waited = time.monotonic() - self.used
                    self.missing = False
                    return self.last
            k = math.floor((t - self.t0)*self.fps+1e-6)
            k -= k % self.stride
            head = self.frames[-1][0] if self.frames else self.last_idx
            delivered = self.delivered
        # restart: not running, the playhead went back, or it is far ahead of a decoder that is already
        # running (a decoder still starting is never restarted for being behind: that loop never caught up
        # with 4K files, whose decoder needs ~0.9 s to start)
        if self.failure and not self.hw and k > head:
            self.missing = True
            return None
        # A slow first picture must be consumed before a catch-up restart.
        # At 4x the clock can already be >1.5 source seconds ahead when the
        # first packet arrives. Restarting then could starve every presentation.
        if not started or k < self.last_idx or k < 0 or (not self.failure and delivered and self.last_idx >= 0
                                                        and k > head + RESTART_AHEAD_S * self.fps):
            self.start(t)
            k = 0
        with self.cond:
            while True:
                while self.frames and self.frames[0][0] <= k:
                    self.last_idx, self.last = self.frames.popleft()
                    self.cond.notify_all()
                if self.last_idx >= k or self.eof:
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            self.waited = time.monotonic() - self.used
            self.missing = self.last_idx != k
            if not self.delivered and self.last_idx < 0:
                return None                         # still starting: the caller shows another reader's frame
            return self.last

    def prime_queue(self, deadline, minimum=4):
        """Allow the first convert burst to finish before starting the clock."""
        with self.cond:
            while self.native is not None and not self.eof and len(self.frames) < minimum:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)

    def buffered(self, t: float) -> bool:
        """True only for a queued picture that can be consumed without decoding."""
        with self.cond:
            if self.failure or self.stride != 1 or not self.frames:
                return False
            k = math.floor((t - self.t0)*self.fps+1e-6)
            return self.frames[0][0] <= k <= self.frames[-1][0]

    def wait_ready(self, timeout: float) -> bool:
        """Block until the first frame is decoded (or EOF / timeout)."""
        end = time.monotonic() + timeout
        with self.cond:
            while not self.delivered and not self.eof:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
            return self.delivered

    def ahead(self) -> int:
        with self.cond:
            return len(self.frames)

    def close(self):
        with self.cond:
            self.gen += 1
            self.frames.clear()
            self.cond.notify_all()
        self._kill()


def streamable(clip) -> bool:
    """Clips the stream reader can play: video at a constant forward speed up to MAX_RATE."""
    if clip.kind != "video" or (clip.keyframes or {}).get("remap"):
        return False
    if getattr(clip, "reverse", False) or getattr(clip, "hold", -1.0) >= 0 or \
            getattr(clip, "interp", "sampling") != "sampling":
        return False        # backwards / one frame / blended frames: the renderer's readers
    rate = clip.speed * max(0.0, clip.remap)
    return 0 < rate <= MAX_RATE
