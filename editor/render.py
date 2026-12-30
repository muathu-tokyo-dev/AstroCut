"""Bộ dựng hình: giải mã khung hình, ghép track, keyframe, chuyển cảnh, Lumetri, lớp điều chỉnh.
Dùng chung cho màn hình Program và khi xuất video, nên xem trước và thành phẩm giống nhau."""
from __future__ import annotations

import math
from functools import lru_cache
import weakref
from threading import Event
import os
import time
import subprocess
from collections import OrderedDict
from concurrent.futures import CancelledError, ThreadPoolExecutor

import cv2
import numpy as np

from . import effects, avc_seek, optical
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPolygonF, QTransform

from . import ffmpeg_utils as fu
from . import graphics, playback, synthetic, frame_budget
from .color import apply_lumetri, is_identity
from .model import Clip, Project, media_missing, transition_lead, transition_params

PREVIEW_DECODE_W = 960
_CM = QPainter.CompositionMode
BLEND_QT = {  # Clip.blend -> QPainter mode ("normal" = default source-over)
    "darken": _CM.CompositionMode_Darken, "multiply": _CM.CompositionMode_Multiply,
    "color_burn": _CM.CompositionMode_ColorBurn, "lighten": _CM.CompositionMode_Lighten,
    "screen": _CM.CompositionMode_Screen, "color_dodge": _CM.CompositionMode_ColorDodge,
    "add": _CM.CompositionMode_Plus, "overlay": _CM.CompositionMode_Overlay,
    "soft_light": _CM.CompositionMode_SoftLight, "hard_light": _CM.CompositionMode_HardLight,
    "difference": _CM.CompositionMode_Difference, "exclusion": _CM.CompositionMode_Exclusion,
}


def cv_path(path: str) -> str:
    """OpenCV trên Windows không mở được đường dẫn có dấu -> dùng tên ngắn 8.3."""
    if os.name != "nt":
        return path
    try:
        path.encode("ascii")
        return path
    except UnicodeEncodeError:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024):
            return buf.value
        return path


class _Backfill:
    """Two reverse windows in the shared budget. The worker owns its decoder."""
    BLOCK = 48
    CACHE = BLOCK * 2

    def __init__(self, reader, stride):
        self.stride = stride
        self.path, self.fps, self.avc = reader.path, reader.fps, reader.avc
        self.width = min(PREVIEW_DECODE_W, reader.max_w or PREVIEW_DECODE_W)
        self.budget = reader.budget
        self.owner = self.budget.register(self)
        self.cache = OrderedDict()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.cancel = Event()
        self.future = None
        self.start = self.end = -1
        self.prefetch = self.BLOCK

    def _fill(self, lo, hi):
        if self.cancel.is_set():
            return
        cap = None
        try:
            if self.avc:
                cap = avc_seek.AvcSeek(self.path, self.fps)
                cap.cancel = self.cancel
                cap.seek(lo)
                from .native_core import reverse
                if reverse is not None and 0 <= lo <= hi < 2**31 - 1:
                    from av.video.reformatter import VideoReformatter
                    converter = VideoReformatter()

                    def convert(image, width):
                        w = min(image.width, width)
                        h = max(1, image.height*w//image.width)
                        scaled = converter.reformat(image, w, h, "bgr24",
                                                    interpolation="BILINEAR", threads=4)
                        return np.ascontiguousarray(scaled.to_ndarray())

                    first = lo
                    frames = cap.reverse_frames(first, self.stride)
                    # The native FIFO uses an origin of zero. Map relative
                    # indices back to the sampled source phase at publication.
                    phase = first % self.stride
                    publish = self._publish if not phase else lambda i, f: self._publish(i+phase, f)
                    return reverse.fill(frames, convert, self.cancel.is_set, publish,
                                        first-phase, hi-phase, self.stride, self.width)
            else:
                cap = cv2.VideoCapture(cv_path(self.path))
                if not cap.isOpened() or (lo and not cap.set(cv2.CAP_PROP_POS_FRAMES, lo)):
                    return
            for k in range(lo, hi+1):
                if self.cancel.is_set():
                    return
                if (k-lo) % self.stride:
                    if not cap.grab():
                        return
                    continue
                if self.avc:
                    image = cap._next()
                    w = min(image.width, self.width)
                    h = max(1, image.height*w//image.width)
                    frame = image.to_ndarray(format="bgr24", width=w, height=h,
                                             interpolation="BILINEAR").copy()
                else:
                    ok, frame = cap.read()
                    if not ok:
                        return
                    if frame.shape[1] > self.width:
                        h = max(1, frame.shape[0]*self.width//frame.shape[1])
                        frame = cv2.resize(frame, (self.width, h), interpolation=cv2.INTER_AREA)
                if not self._publish(k, frame):
                    return
        finally:
            if cap is not None:
                cap.release()

    def _publish(self, index, frame):
        with self.budget.lock:
            if self.cancel.is_set():
                return False
            self.budget.put(self, index, frame)
            return True

    def _request(self, end):
        # The first window blocks presentation. Keep the following decode
        # asynchronous within the existing byte budget.
        count = self.BLOCK
        if self.avc:
            from .native_core import reverse
            if reverse is not None:
                count = self.BLOCK // 2 if self.future is None else self.CACHE * 2 // 3
                self.prefetch = self.CACHE // 3
        if self.stride >= 4 and self.avc:
            count = 36 if self.future is None else self.BLOCK
            self.prefetch = self.BLOCK
        self.start = max(end % self.stride, end-(count-1)*self.stride)
        self.end = end
        self.future = self.pool.submit(self._fill, self.start, end)

    def _peek(self, k):
        # FIFO by decode window. Promoting already shown frames to MRU
        # evicts the low indices we still need when the third window arrives.
        with self.budget.lock:
            return self.cache.get(k)

    def get(self, k):
        if self.start >= 0:
            k -= (k-self.start) % self.stride
        hit = self._peek(k)
        if hit is None:
            if not self.start <= k <= self.end:
                if self.future and not self.future.done():
                    return None
                self._request(k)
            self.future.result()
            hit = self._peek(k)
        if (hit is not None and self.start >= self.stride and k <= self.end and self.future.done()
                and k < self.start + self.prefetch*self.stride):
            if self.prefetch < self.BLOCK:
                # Decode fills low indices first. Keep the unplayed tail
                # behind already shown frames before the next FIFO eviction.
                with self.budget.lock:
                    for i in range(self.start, k+1, self.stride):
                        if i in self.cache:
                            self.cache.move_to_end(i)
            self._request(self.start-self.stride)
        return hit

    def close(self):
        self.cancel.set()
        self.pool.shutdown(wait=False, cancel_futures=True)
        with self.budget.lock:
            self.budget.release(self.owner)
            self.cache.clear()


class CvReader:
    """Random access (scrubbing, paused frames) for the preview. Keeps the last CACHE frames it made; a short
    jump backward also decodes the BACK_FILL frames before the target (decoding from the keyframe passes
    them anyway), so stepping back frame by frame does not decode from the keyframe again each time."""
    CACHE = 24
    BACK_FILL = CACHE - 1
    _backfill = None

    def backward(self, t, stride=1):
        if self._backfill is not None and stride != self._backfill.stride:
            self.stop_backfill()
        if self._backfill is None:
            self._backfill = _Backfill(self, stride)
        try:
            frame = self._backfill.get(max(0, int(t*self.fps+1e-4)))
        except Exception:
            self.stop_backfill()
            frame = None
        return frame if frame is not None else self.frame_at(t)

    def stop_backfill(self):
        if self._backfill is not None:
            self._backfill.close()
            self._backfill = None

    def __init__(self, path: str, fps: float, max_w: int | tuple[int, int] | None, budget=None, *, avc=False):
        # A pair is the exact export raster for 1:1 inset inspection.
        inset = max_w if isinstance(max_w, tuple) else None
        if inset:
            max_w = inset[0]
        self.budget = budget or frame_budget.shared
        self.owner = self.budget.register(self)
        self.path = path
        self.avc = False
        self.fallback = ""
        if avc:
            try:
                self.cap = avc_seek.AvcSeek(path, fps)
                self.cap.inset = inset
                self.hw = False
                self.fps = self.cap.fps
                self.avc = True
            except Exception as ex:
                self.fallback = type(ex).__name__
        if not self.avc:
            self._open_cv(fps)
        self.max_w = max_w
        self.next_idx = 0
        self.last_idx = -1
        self.last = None
        self.cache: OrderedDict[int, np.ndarray] = OrderedDict()

    def _open_cv(self, fps):
        self.cap, self.hw = playback.hw_capture(cv_path(self.path))
        if not self.cap.isOpened():
            raise IOError("OpenCV could not open")
        f = self.cap.get(cv2.CAP_PROP_FPS)
        self.fps = f if f and f > 1 else fps

    def _read(self):
        ok, frame = self.cap.read()
        if not ok:
            return None
        if self.max_w and frame.shape[1] > self.max_w:
            h = int(frame.shape[0] * self.max_w / frame.shape[1])
            frame = cv2.resize(frame, (self.max_w, h), interpolation=cv2.INTER_AREA)
        self.budget.put(self, self.next_idx, frame)
        self.next_idx += 1
        return frame

    def frame_at(self, t: float):
        idx = max(0, int(t * self.fps + 1e-4))
        if idx == self.last_idx:
            return self.last
        hit = self.budget.get(self, idx)
        if hit is not None:
            self.last, self.last_idx = hit, idx
            return hit
        if self.avc:
            try:
                return self._decode_at(idx, t)
            except CancelledError:
                # LatestSeek owns and closes this interrupted reader.
                raise
            except Exception as ex:
                # Do not retain a stale frame or a decoder with a partial seek.
                self.fallback = type(ex).__name__
                self.close()
                self.avc = False
                self.next_idx = 0
                self._open_cv(self.fps)
                return self.frame_at(t)
        return self._decode_at(idx, t)

    def _decode_at(self, idx, t):
        # Do not walk up to two seconds of a short-GOP proxy, or decode
        # disposable frames on a new AVC reader's first random access.
        forward = 8 if self.avc and self.cap.low_delay else int(self.fps * 2)
        if (idx < self.next_idx or idx > self.next_idx + forward
                or self.avc and self.next_idx == 0 and idx > 1):
            start = idx
            if idx < self.next_idx <= idx + self.fps * 2:      # a short jump back: fill the frames before it
                start = max(0, idx - self.BACK_FILL)
                with self.budget.lock:
                    while start < idx and start in self.cache:
                        start += 1
            if self.avc:
                self.cap.seek(start)
            else:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, start)
            self.next_idx = start
            while self.next_idx < idx:
                if self._read() is None:
                    break
        while self.next_idx < idx:
            if not self.cap.grab():
                break
            self.next_idx += 1
        frame = self._read()
        if frame is None and self.hw and idx < self.cap.get(cv2.CAP_PROP_FRAME_COUNT):
            self.close()
            path = cv_path(self.path)
            playback._hw_ok[(playback.source_key(path), cv2.__version__)] = False
            self.cap, self.hw = cv2.VideoCapture(path), False
            self.next_idx = 0
            return self.frame_at(t)
        if frame is not None:
            self.last, self.last_idx = frame, idx
        return self.last

    def close(self):
        self.stop_backfill()
        with self.budget.lock:
            self.budget.release(self.owner)
            self.cache.clear()
            self.last = None
            self.last_idx = -1
        self.cap.release()


def export_hw(m) -> list[str]:
    """GPU decoding for an export decoder: only HEVC / AV1 / VP9 gain (4K HEVC export +15–20 %); H.264 decodes
    faster on the CPU (QSV export 111 → 98 fps with the GPU decoding too, measured Dec 2026)."""
    codec = (getattr(m, "vcodec", "") or "").lower()
    return playback.hw_args() if codec in ("hevc", "av1", "vp9") else []


def _pipe_size(w, h, max_w):
    sc = min(1.0, (max_w or w) / max(1, w))
    return max(2, int(w * sc) // 2 * 2), max(2, int(h * sc) // 2 * 2)


class PipeReader:
    """Đọc tuần tự qua FFmpeg (dùng khi xuất, hoặc khi OpenCV không mở được file). The pipe holds a few frames
    (ffmpeg_utils.popen_out): FFmpeg decodes the next ones while the caller draws."""

    def __init__(self, path: str, w: int, h: int, rate: float, max_w: int | None, hw: list[str] | None = None):
        self.path = path
        self.hw = list(hw or [])        # FFmpeg -hwaccel options (FFmpeg falls back to the CPU by itself)
        self.w, self.h = _pipe_size(w, h, max_w)
        self.filters = None
        self.rate = rate or 30.0
        self.proc = None
        self.t0 = 0.0
        self.cur = -1
        self.last = None

    def _start(self, t: float):
        self.close()
        # Truncate to microseconds. Rounding 29/30 to .9667 discards frame 29.
        self.t0 = max(0.0, t)
        seek_us = int(self.t0*1_000_000)
        size = self.w * self.h * 3
        self.proc = fu.popen_out(
            [fu.FFMPEG, "-v", "error", *self.hw, "-ss", f"{seek_us}us", "-i", self.path, "-an", "-sn",
             # GPU frames arrive as NV12: repack to yuv420p first (lossless) so the colour conversion and the
             # picture are the same as the CPU decoder's
             "-vf", self.filters or ("format=yuv420p," if self.hw else "") + f"fps={self.rate},scale={self.w}:{self.h}",
             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
            max(8 << 20, 3 * size), stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.cur = -1

    def frame_at(self, t: float):
        k = int(round((t - self.t0) * self.rate))
        if self.proc is None or k < self.cur or k > self.cur + int(self.rate * 2) + 1:
            self._start(t)
            k = 0
        if k == self.cur and self.last is not None:
            return self.last
        size = self.w * self.h * 3
        buf = None
        while self.cur < k:
            b = self.proc.stdout.read(size)
            if len(b) < size:
                if b or self.proc.wait(timeout=2):
                    raise RuntimeError("Video decoder failed or returned an incomplete frame")
                break
            self.cur += 1
            buf = b
        if buf is not None:
            self.last = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)
        return self.last

    def close(self):
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2)
            except Exception:
                pass
            try:
                self.proc.stdout.close()
            except Exception:
                pass
            self.proc = None


class ReverseReader:
    """Reverse Speed: frames asked for going backwards. FFmpeg decodes one chunk (CHUNK s) before the
    asked time forwards into memory; the following (earlier) frames come from it, the next chunk is decoded
    when the time leaves it. Works for preview and export (any order of times, best backwards)."""
    CHUNK = 1.0

    def __init__(self, path: str, w: int, h: int, fps: float, max_w: int | None):
        self.path = path
        sc = min(1.0, (max_w or w) / max(1, w))
        self.w = max(2, int(w * sc) // 2 * 2)
        self.h = max(2, int(h * sc) // 2 * 2)
        self.fps = fps or 30.0
        self.t0 = self.t1 = -1.0
        self.frames: list = []

    def _decode(self, t: float):
        t1 = t + 1.5 / self.fps
        t0 = max(0.0, t1 - self.CHUNK)
        r = subprocess.run(
            [fu.FFMPEG, "-v", "error", "-ss", f"{t0:.4f}", "-i", self.path, "-t", f"{t1 - t0:.4f}", "-an", "-sn",
             "-vf", f"fps={self.fps},scale={self.w}:{self.h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
            capture_output=True, creationflags=fu.NO_WINDOW)
        size = self.w * self.h * 3
        data = r.stdout
        self.frames = [np.frombuffer(data, np.uint8, size, k * size).reshape(self.h, self.w, 3)
                       for k in range(len(data) // size)]
        self.t0, self.t1 = t0, t0 + len(self.frames) / self.fps

    def frame_at(self, t: float):
        t = max(0.0, t)
        if not self.frames or not (self.t0 - 1e-6 <= t < self.t1):
            self._decode(t)
        if not self.frames:
            return None
        k = int((t - self.t0) * self.fps + 1e-4)
        return self.frames[max(0, min(k, len(self.frames) - 1))]

    def close(self):
        self.frames = []


_dis = None


def blend_frames(a, b, w: float, flow: bool):
    """Time Interpolation between two source frames (w = 0..1 towards b): Frame Blending mixes them;
    Optical Flow moves both along the motion (OpenCV DIS flow, measured at ≤ 480 px) and mixes them."""
    if a is None or b is None or a.shape != b.shape:
        return a if b is None else b if a is None else a
    if not flow:
        return cv2.addWeighted(a, 1.0 - w, b, w, 0.0)
    global _dis
    if _dis is None:
        _dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    h, wd = a.shape[:2]
    k = min(1.0, 480.0 / wd)
    sw, sh = max(8, int(wd * k)), max(8, int(h * k))
    ga = cv2.cvtColor(cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(cv2.resize(b, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    f = _dis.calc(ga, gb, None)
    f = cv2.resize(f, (wd, h), interpolation=cv2.INTER_LINEAR) / k
    gx, gy = np.meshgrid(np.arange(wd, dtype=np.float32), np.arange(h, dtype=np.float32))
    wa = cv2.remap(a, gx - w * f[..., 0], gy - w * f[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    wb = cv2.remap(b, gx + (1 - w) * f[..., 0], gy + (1 - w) * f[..., 1], cv2.INTER_LINEAR,
                   borderMode=cv2.BORDER_REPLICATE)
    return cv2.addWeighted(wa, 1.0 - w, wb, w, 0.0)


class _Fixed:
    """A frame already picked for this render (from a playback stream)."""

    def __init__(self, frame):
        self.frame = frame

    def frame_at(self, t):
        return self.frame


_mask_cache: "OrderedDict[tuple, np.ndarray]" = OrderedDict()


@lru_cache(maxsize=1)
def _pair_lut():
    # Older OpenCV builds accept only 8-bit indices. Probe once instead
    # of depending on the package version or requiring a new dependency.
    table = np.zeros(65536, np.uint8)
    table[-1] = 1
    try:
        if cv2.LUT(np.array([[65535]], np.uint16), table)[0, 0] == 1:
            return np.arange(256, dtype=np.float32)
    except cv2.error:
        pass
    return None


def composite_adjustment(canvas, result, opacity, *, opaque=False):
    """Replace BGR only. Preserve the original coverage, including in nested sequences."""
    from . import native_core
    if native_core.adjustment(canvas, result, opacity, opaque):
        return
    alpha = None if opaque else cv2.extractChannel(canvas, 3)
    if opacity >= .999:
        canvas[:] = result
    elif float(opacity * 256).is_integer():
        # Exact multiples of 1/256. Bias by half a grid step so nearest
        # rounding agrees with floor(value + .5), including half ties.
        cv2.addWeighted(canvas, 1 - opacity, result, opacity, 1/512, dst=canvas)
    elif canvas.size <= 960 * 540 * 4 and (values := _pair_lut()) is not None:
        # Exact float32 formula for every possible byte pair. Combine
        # the two bytes numerically, independent of machine byte order.
        table = (values[:, None] * (1 - opacity) + values * opacity + .5).astype(np.uint8)
        pairs = cv2.addWeighted(canvas, 256, result, 1, 0, dtype=cv2.CV_16U)
        cv2.LUT(pairs, table.reshape(-1), dst=canvas)
    else:
        # Preserve both float32 products and their order at arbitrary
        # keyframe values. Bound temporary storage to a few scanlines.
        for y in range(0, len(canvas), 16):
            row = canvas[y:y+16]
            mixed = np.multiply(row, 1 - opacity, dtype=np.float32)
            mixed += np.multiply(result[y:y+16], opacity, dtype=np.float32)
            mixed += .5
            row[:] = mixed
    if opaque:  # _direct_adjustment over the exact BGR-to-BGRA blit
        canvas[:, :, 3] = 255
    else:
        cv2.insertChannel(alpha, canvas, 3)


def _adjust_tones(canvas, clip, tk, opacity):
    """Apply independent byte curves to an opaque preview, including layer opacity."""
    stack = effects.active(clip)
    if not stack or any(e["type"] not in ("gamma", "exposure") or e.get("mask") for e in stack):
        return False
    if cv2.extractChannel(canvas, 3).min() != 255:
        return False
    # Evaluate the same stack and rounding on every possible byte once.
    ramp = np.repeat(np.arange(256, dtype=np.uint8), 4).reshape(1, 256, 4)
    ramp[:, :, 3] = 255
    result = effects.apply_stack(ramp, clip, tk, 1.)
    composite_adjustment(ramp, result, opacity, opaque=True)
    if ramp[0, -1, 0] != 255:
        ramp[0, :, 3] = np.arange(256, dtype=np.uint8)
        cv2.LUT(canvas, ramp, dst=canvas)
    else:
        cv2.LUT(canvas, ramp[0, :, 0].copy(), dst=canvas)
    return True


def mask_alpha(w: int, h: int, m: dict) -> np.ndarray:
    """uint8 alpha (h×w) for an ellipse / rectangle / free-form path mask with feather, expansion,
    opacity and invert."""
    key = (w, h, repr(sorted(m.items())))
    a = _mask_cache.get(key)
    if a is not None:
        return a
    from .model import MASK_DEFAULT
    m = {**MASK_DEFAULT, **m}
    region = None
    if m["shape"] == "path":
        alpha = _path_alpha(w, h, m)
    else:
        alpha, region = _shape_alpha(w, h, m)
    if alpha.dtype == np.uint8:  # The native raster includes inversion and opacity.
        a = alpha
    else:
        if m["invert"]:
            alpha = 1.0 - alpha
        a = np.ascontiguousarray(np.clip(alpha * float(m["opacity"]) * 255 + 0.5, 0, 255).astype(np.uint8))
    if region is not None:
        base = np.ones(1, np.float32) if m["invert"] else np.zeros(1, np.float32)
        outside = np.clip(base * float(m["opacity"]) * 255 + 0.5, 0, 255).astype(np.uint8)
        full = np.full((h, w), outside[0], np.uint8)
        full[region] = a
        a = full
    _mask_cache[key] = a
    while len(_mask_cache) > 16:
        _mask_cache.popitem(last=False)
    return a


def _path_alpha(w: int, h: int, m: dict) -> np.ndarray:
    """Free-form (Pen) mask: polygon through m["pts"] (fractions of the layer), grown or shrunk by
    expansion (fraction of the width) and softened by feather (fraction of the shorter side)."""
    from .model import path_outline
    pts = m.get("pts") or []
    out = np.zeros((h, w), np.uint8)
    if len(pts) >= 3:
        poly = np.array([[x * w * 4, y * h * 4] for x, y in path_outline(pts, 24)], np.float64).round().astype(np.int32)
        cv2.fillPoly(out, [poly], 255, lineType=cv2.LINE_AA, shift=2)     # sub-pixel (2 bits)
    grow = int(round(float(m["expansion"]) * w))
    if grow:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(grow) + 1, 2 * abs(grow) + 1))
        out = cv2.dilate(out, k) if grow > 0 else cv2.erode(out, k)
    alpha = out.astype(np.float32) / 255.0
    sigma = float(m["feather"]) * min(w, h) / 2
    if sigma > 0.3:
        alpha = cv2.GaussianBlur(alpha, (0, 0), sigma)
    return alpha


def _shape_alpha(w: int, h: int, m: dict):
    xs = (np.arange(w, dtype=np.float32)[None, :] + 0.5) / w
    ys = (np.arange(h, dtype=np.float32)[:, None] + 0.5) / h
    rx = max(1e-3, m["w"] / 2 + m["expansion"])
    ry = max(1e-3, m["h"] / 2 + m["expansion"] * w / max(1, h))
    rot = math.radians(float(m.get("rotation", 0.0)))
    if abs(rot) > 1e-6:     # rotate in pixels (not fractions) so the shape keeps its proportions
        dx, dy = (xs - m["x"]) * w, (ys - m["y"]) * h
        ca, sa = math.cos(rot), math.sin(rot)
        nx, ny = (dx * ca + dy * sa) / (rx * w), (-dx * sa + dy * ca) / (ry * h)
        region = None
    else:
        nx, ny = (xs - m["x"]) / rx, (ys - m["y"]) / ry
    f = max(1e-3, m["feather"]) / min(rx, ry) / 2
    if abs(rot) <= 1e-6:
        # Outside the feather support the alpha is exactly zero. Keep the
        # original normalized pixel centres even for a moving, clipped shape.
        def bounds(axis):
            hits = np.flatnonzero(np.abs(axis) <= 1 + f + 1e-5)
            return slice(hits[0], hits[-1]+1) if hits.size else slice(0, 0)

        region = (bounds(ny), bounds(nx))
        ny, nx = ny[region[0], :], nx[:, region[1]]
        from .native_core import shape
        pixels = shape(nx, ny, f, m)
        if pixels is not None:
            return pixels, region
    d = np.sqrt(nx * nx + ny * ny) if m["shape"] == "ellipse" else np.maximum(np.abs(nx), np.abs(ny))
    t = np.clip((1 + f - d) / (2 * f), 0.0, 1.0)
    return t * t * (3 - 2 * t), region


def apply_mask(img: QImage, m: dict, pad: int = 0) -> QImage:
    """Opacity mask; `pad` = transparent margin added around the layer (blur room), outside the mask's frame."""
    out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    a = mask_alpha(out.width() - 2 * pad, out.height() - 2 * pad, m)
    if pad:
        from .model import MASK_DEFAULT
        mm = {**MASK_DEFAULT, **m}
        full = np.full((out.height(), out.width()), int(255 * float(mm["opacity"])) if mm["invert"] else 0, np.uint8)
        full[pad:pad + a.shape[0], pad:pad + a.shape[1]] = a
        a = np.ascontiguousarray(full)
    mq = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format.Format_Alpha8)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.drawImage(0, 0, mq)
    p.end()
    return out


def apply_effects(img: QImage, c, tk: float, k: float, pad: int = 0) -> QImage:
    """Run the clip's effect stack on its layer image (premultiplied), with an optional transparent margin."""
    if pad:
        out = QImage(img.width() + 2 * pad, img.height() + 2 * pad, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        q = QPainter(out)
        q.drawImage(pad, pad, img)
        q.end()
    else:
        out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    # constBits avoids detaching a shared QImage. Only the read-only LUT path
    # can borrow it. Other processors get their own writable storage.
    ptr = out.constBits()
    ptr.setsize(out.sizeInBytes())
    pixels = np.frombuffer(ptr, np.uint8).reshape(out.height(), out.bytesPerLine() // 4, 4)
    pixels.flags.writeable = False
    a = effects.apply_stack(pixels[:, :out.width()], c, tk, k, pad)
    res = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format.Format_ARGB32_Premultiplied)
    res._keep = a
    return res


OFFLINE_RED = "#b3261e"


def draw_offline(p: QPainter, rect: QRectF, name: str, opacity: float = 1.0):
    """The frame of a Media Offline clip (its file was moved or deleted): red, with the clip's name."""
    p.save()
    p.setOpacity(opacity)
    p.fillRect(rect, QColor(OFFLINE_RED))
    f = p.font()
    f.setBold(True)
    f.setPixelSize(max(10, int(rect.height() * 0.075)))
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    top = QRectF(rect.x(), rect.y(), rect.width(), rect.height() * 0.55)
    p.drawText(top, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, "Media Offline")
    f.setBold(False)
    f.setPixelSize(max(8, int(rect.height() * 0.035)))
    p.setFont(f)
    p.setPen(QColor(255, 225, 220))
    p.drawText(QRectF(rect.x() + rect.width() * 0.05, rect.y() + rect.height() * 0.58, rect.width() * 0.9,
                      rect.height() * 0.3), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop |
               Qt.TextFlag.TextWordWrap, name)
    p.restore()


def np_to_qimage(arr: np.ndarray) -> QImage:
    h, w = arr.shape[:2]
    if arr.ndim == 3 and arr.shape[2] == 4:
        q = QImage(arr.data, w, h, arr.strides[0], QImage.Format.Format_ARGB32)
    else:
        q = QImage(arr.data, w, h, arr.strides[0], QImage.Format.Format_BGR888)
    q._keep = arr
    return q


def image_view(img: QImage) -> np.ndarray:
    """Mảng numpy dùng chung bộ nhớ với QImage 32-bit (thứ tự B, G, R, A)."""
    ptr = img.bits()
    ptr.setsize(img.sizeInBytes())
    a = np.frombuffer(ptr, np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, : img.width()]


def _dipped(fill: str, mods) -> QColor:
    """A color matte under Dip to Black / White: its own color mixed toward the dip color (its alpha kept),
    exactly what the overlay over an opaque layer gives, without covering what shows through a see-through fill."""
    col = QColor(fill)
    k = min(1.0, mods.overlay)
    if k <= 0.001:
        return col
    o = mods.overlay_color
    return QColor(round(col.red() + (o.red() - col.red()) * k), round(col.green() + (o.green() - col.green()) * k),
                  round(col.blue() + (o.blue() - col.blue()) * k), col.alpha())


def _smooth(p):
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


class Mods:
    __slots__ = ("opacity", "overlay", "overlay_color", "dx", "dy", "scale", "wipe", "matte", "pieces", "film", "additive", "non_additive", "optical")

    def __init__(self):
        self.opacity = 1.0
        self.overlay = 0.0
        self.overlay_color = QColor(0, 0, 0)
        self.dx = 0.0
        self.dy = 0.0      # fractions of the frame
        self.scale = 1.0
        self.wipe = None   # (from, to) theo tỉ lệ chiều ngang
        self.matte = None  # callable(W, H, k) -> (alpha HxW float, border HxW float | None, border BGR): drawn offscreen
        self.pieces = None # [(QRectF in frame px, dx px, dy px)]: the layer drawn once per piece, moved and clipped
        self.optical = None
        self.additive = None
        self.non_additive = None
        self.film = None   # Film Dissolve: the layer's weight, blended with what is below in linear light

    @property
    def offscreen(self) -> bool:
        return (self.optical is not None or self.matte is not None or self.film is not None
                or self.additive is not None or self.non_additive is not None)

    @property
    def moved(self) -> bool:
        return (abs(self.dx) > 1e-9 or abs(self.dy) > 1e-9 or self.wipe is not None or self.pieces is not None
                or self.offscreen or abs(self.scale - 1) > 1e-9)

    def drawn_part(self) -> "Mods":
        """The same mods without the offscreen ones (the layer drawn into its own image first)."""
        m = Mods()
        for k in ("opacity", "overlay", "overlay_color", "dx", "dy", "scale", "wipe", "pieces"):
            setattr(m, k, getattr(self, k))
        return m


_DIRS = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "top": (0.0, -1.0), "bottom": (0.0, 1.0)}


def _grid(W, H):
    return (np.arange(W, dtype=np.float32) + 0.5)[None, :], (np.arange(H, dtype=np.float32) + 0.5)[:, None]


def _sdf_matte(sdf, prm):
    """A matte from a signed distance (pixels, < 0 = the incoming layer shows): Edge Softness feathers it (100 %
    = a tenth of the frame width), Border Width draws a band of Border Color centred on the edge."""
    def make(W, H, k):
        d = sdf(W, H)
        soft = max(1.0, prm.get("softness", 0.0) / 100 * 0.1 * W)
        alpha = np.clip(0.5 - d / soft, 0.0, 1.0).astype(np.float32)
        bw = prm.get("border_width", 0.0) * k
        border = None
        if bw > 0.01:
            border = np.clip(bw / 2 + 0.5 - np.abs(d), 0.0, 1.0).astype(np.float32)
        col = QColor(prm.get("border_color", "#ffffff"))
        return alpha, border, (col.blue(), col.green(), col.red())
    return make


def _wipe_sdf(direction, s):
    """Revealed from `direction` (left = the edge moves left to right) up to s of the frame."""
    def sdf(W, H):
        xs, ys = _grid(W, H)
        if direction == "left":
            return np.broadcast_to(xs - s * W, (H, W))
        if direction == "right":
            return np.broadcast_to((W - xs) - s * W, (H, W))
        if direction == "top":
            return np.broadcast_to(ys - s * H, (H, W))
        return np.broadcast_to((H - ys) - s * H, (H, W))
    return sdf


def _band_sdf(n, direction, s):
    """n bands, alternate bands wiping from opposite sides."""
    n = max(2, int(round(n)))
    def sdf(W, H):
        xs, ys = _grid(W, H)
        if direction == "top":           # vertical bands wiping down / up
            band = np.minimum((xs / W * n).astype(np.int32), n - 1)
            fwd, bwd = ys - s * H, (H - ys) - s * H
        else:                            # horizontal bands wiping right / left
            band = np.minimum((ys / H * n).astype(np.int32), n - 1)
            fwd, bwd = xs - s * W, (W - xs) - s * W
        return np.where(band % 2 == 0, fwd, bwd) * np.ones((H, W), np.float32)
    return sdf


def _iris_sdf(shape, prm, s):
    """Grows from the center (Reverse: the outgoing layer shrinks to the center instead)."""
    def sdf(W, H):
        xs, ys = _grid(W, H)
        cx, cy = prm["center_x"] / 100 * W, prm["center_y"] / 100 * H
        ax, ay = max(cx, W - cx), max(cy, H - cy)          # reach of the farthest corner
        if shape == "round":
            reach = math.hypot(ax, ay) + 1.0
            dist = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2)
            inside = dist - s * reach if not prm["reverse"] else (1 - s) * reach - dist
        else:
            fx, fy = (ax + 1.0) / max(1.0, max(ax, ay) + 1.0), (ay + 1.0) / max(1.0, max(ax, ay) + 1.0)
            reach = max(ax, ay) + 1.0
            dist = np.maximum(np.abs(xs - cx) / fx, np.abs(ys - cy) / fy)
            inside = dist - s * reach if not prm["reverse"] else (1 - s) * reach - dist
        return inside
    return sdf


def _angle_phase(W, H, kind, cx, cy, reverse, blades):
    x, y = _grid(W, H)
    angle = np.arctan2(x-W*cx/100, H*cy/100-y)
    if reverse:
        angle = -angle
    phase = abs(angle)/np.pi if kind == "radial_wipe" else np.mod(angle/(2*np.pi), 1.)
    if kind == "pinwheel":
        phase = np.mod(phase*blades, 1.)
    phase.flags.writeable = False
    return phase


# A single immutable angle field up to 1080p, never decoded media.
_angle_cache = lru_cache(maxsize=1)(_angle_phase)


_REVEALS = ("checkerboard", "inset", "paint_splatter", "random_wipe", "spiral_boxes", "wedge_wipe",
            "zigzag_blocks")


def _reveal_phase(W, H, kind, n, seed, corner, direction):
    """Immutable reveal time per pixel, independent of playback order and duration."""
    x, y = _grid(W, H)
    u, v = x/W, y/H
    if kind == "inset":
        phase = np.maximum(1-u if corner.endswith("r") else u, 1-v if corner.startswith("b") else v)
    elif kind == "wedge_wipe":
        if direction in ("top", "bottom"):
            u, v = v, u
        if direction in ("right", "bottom"):
            u = 1-u
        phase = .5*u + np.abs(v-.5)
    elif kind == "random_wipe":
        delays = np.random.default_rng(seed).random(n, dtype=np.float32)
        phase = .55*u + .45*delays[(v*n).astype(np.int32)]
    else:
        rows = max(1, round(H*n/W))
        col, row = (u*n).astype(np.int32), (v*rows).astype(np.int32)
        dx = np.abs(np.mod(u*n, 1.)-.5)
        dy = np.abs(np.mod(v*rows, 1.)-.5)
        if kind == "checkerboard":
            phase = ((col+row) % 2).astype(np.float32)*.5 + np.maximum(dx, dy)
        elif kind == "paint_splatter":
            # Overlapping radii in jittered cells. Visit only a small ROI per drop.
            rng = np.random.default_rng(seed)
            phase = np.ones((H, W), np.float32)
            for j in range(rows):
                for i in range(n):
                    a, b, delay = rng.random(3)
                    cx, cy = i+.25+.5*a, j+.25+.5*b
                    xx = slice(max(0, int((cx-1.1)*W/n)), math.ceil((cx+1.1)*W/n))
                    yy = slice(max(0, int((cy-1.1)*H/rows)), math.ceil((cy+1.1)*H/rows))
                    dist = np.hypot(u[:, xx]*n-float(cx), v[yy]*rows-float(cy))
                    np.minimum(phase[yy, xx], float(.64*delay)+.33*dist, out=phase[yy, xx])
        else:
            order = np.arange(rows*n, dtype=np.float32).reshape(rows, n)
            if kind == "spiral_boxes":
                view, index = order, 0
                while view.size:
                    count = view.shape[1]
                    view[0] = np.arange(index, index+count)
                    index += count
                    view = np.rot90(view[1:])
            else:
                order[1::2] = order[1::2, ::-1].copy()
            phase = (order[row, col] + np.maximum(dx, dy)*2)/(n*rows)
    phase = .01 + .98*phase
    phase.flags.writeable = False
    return phase


_reveal_cache = lru_cache(maxsize=2)(_reveal_phase)


def _reveal_sdf(kind, prm, progress):
    def sdf(W, H):
        build = _reveal_cache if W*H <= 1920*1080 else _reveal_phase
        phase = build(W, H, kind, round(prm.get("bands", 1)), int(prm.get("seed", 0)),
                      prm.get("corner"), prm.get("direction"))
        if prm["reverse"]:
            return ((1-progress)-phase)*max(W, H)
        return (phase-progress)*max(W, H)
    return sdf


def _band_pieces(orientation, offset, W, H, count):
    horizontal = orientation == "horizontal"
    length = H if horizontal else W
    for i in range(count):
        a, b = round(i*length/count), round((i+1)*length/count)
        d = offset if i % 2 else -offset
        if horizontal:
            yield QRectF(0, a, W, b-a), d*W, 0.
        else:
            yield QRectF(a, 0, b-a, H), 0., d*H


def _pattern_sdf(kind, prm, s):
    def sdf(W, H):
        x, y = _grid(W, H)
        n = int(round(prm.get("bands", 1)))
        reverse = prm["reverse"]
        if kind in ("iris_diamond", "iris_cross"):
            cx, cy = prm["center_x"] * W / 100, prm["center_y"] * H / 100
            u, v = np.abs(x-cx) / max(cx, W-cx), np.abs(y-cy) / max(cy, H-cy)
            phase = (u+v)*.5 if kind == "iris_diamond" else np.minimum(u, v)
        elif kind in ("barn_doors", "venetian"):
            u = y/H if prm["orientation"] == "horizontal" else x/W
            phase = np.abs(2*u-1) if kind == "barn_doors" else np.mod(u*n, 1.)
        else:
            col, row = np.floor(x*n/W).astype(np.int32), np.floor(y*n/W).astype(np.int32)
            if kind == "checker_wipe":
                phase = ((col+row)%2 + np.mod(x*n/W, 1.))*.5
            else:
                # A fixed permutation keeps every revealed tile stable across seeks.
                rows = math.ceil(H*n/W)
                order = np.random.default_rng(int(prm["seed"])).permutation(rows*n)
                phase = (order.reshape(rows,n)[row,col].astype(np.float32)+.5)/(rows*n)
        if reverse:
            phase = 1.-phase
        distance = (phase-s) * (max(W,H) if kind != "random_blocks" else W*H)
        return np.broadcast_to(distance, (H,W))
    return sdf


def _split_sdf(orientation, s):
    """The incoming layer in the gap the two halves of the outgoing one leave."""
    def sdf(W, H):
        xs, ys = _grid(W, H)
        if orientation == "horizontal":
            return np.abs(ys - H / 2) - s * H / 2 + np.zeros((H, W), np.float32)
        return np.abs(xs - W / 2) - s * W / 2 + np.zeros((H, W), np.float32)
    return sdf


def _split_pieces(orientation, s, W, H):
    if orientation == "horizontal":
        return [(QRectF(0, 0, W, H / 2), 0.0, -s * H / 2), (QRectF(0, H / 2, W, H / 2), 0.0, s * H / 2)]
    return [(QRectF(0, 0, W / 2, H), -s * W / 2, 0.0), (QRectF(W / 2, 0, W / 2, H), s * W / 2, 0.0)]


_LIN = ((np.arange(256, dtype=np.float32) / 255.0) ** 2.2).astype(np.float32)          # sRGB-ish -> linear
_GAM = np.clip(((np.arange(4096, dtype=np.float32) / 4095.0) ** (1 / 2.2)) * 255 + 0.5, 0, 255).astype(np.uint8)


@lru_cache(maxsize=2)
def _film_table(progress):
    # One 64 KiB table per weight. Preserve the original float32 order
    # and 12-bit gamma quantisation for every possible byte pair.
    w = np.float32(progress)
    mixed = _LIN[:, None]*(1-w) + _LIN[None, :]*w
    return _GAM[np.clip(mixed*4095+.5, 0, 4095).astype(np.int32)].reshape(-1)


def composite_offscreen(arr: np.ndarray, layer: np.ndarray, mods: "Mods", W: int, H: int, k: float) -> None:
    """Put a layer drawn into its own image onto the canvas (both premultiplied BGRA uint8, in place):
    through the transition's matte (+ border), or as a Film Dissolve blended in linear light."""
    if getattr(mods, "non_additive", None) is not None:
        v = mods.non_additive
        alpha = cv2.addWeighted(cv2.extractChannel(arr, 3), 1-v, cv2.extractChannel(layer, 3), v, 0.)
        cv2.max(cv2.convertScaleAbs(arr, alpha=1-v), cv2.convertScaleAbs(layer, alpha=v), dst=arr)
        cv2.insertChannel(alpha, arr, 3)
        return
    if getattr(mods, "additive", None) is not None:
        v = mods.additive
        cv2.addWeighted(arr, min(1., 2*(1-v)), layer, min(1., 2*v), 0., dst=arr)
        return
    if mods.film is not None:
        if cv2.extractChannel(layer, 3).min() == 255 and cv2.extractChannel(arr, 3).min() == 255:
            from . import native_core
            if native_core.film(arr, layer, _film_table(mods.film)):
                return
            # uint16 pair index for each channel, alpha is fully opaque.
            indices = cv2.addWeighted(arr, 256., layer, 1., 0., dtype=cv2.CV_16U)
            arr[:] = _film_table(mods.film)[indices]
            return
        la = layer.astype(np.float32) / 255.0
        base = arr.astype(np.float32) / 255.0
        w = la[..., 3:4] * float(mods.film)
        straight = np.clip(la[..., :3] / np.maximum(la[..., 3:4], 1e-6), 0, 1)
        lin_l = _LIN[(straight * 255 + 0.5).astype(np.uint8)]
        lin_b = _LIN[arr[..., :3]]
        mixed = lin_b * (1 - w) + lin_l * w
        out = np.empty_like(arr)
        out[..., :3] = _GAM[np.clip(mixed * 4095 + 0.5, 0, 4095).astype(np.int32)]
        out[..., 3] = np.clip((base[..., 3] * (1 - w[..., 0]) + w[..., 0]) * 255 + 0.5, 0, 255).astype(np.uint8)
        arr[:] = out
        return
    alpha, border, col = mods.matte(W, H, k)
    # Work in strips to keep the float buffers in cache. Most rows have no border.
    color = np.array([col[0] / 255, col[1] / 255, col[2] / 255, 1.0], np.float32)
    from . import native_core
    if native_core.transition(arr, layer, alpha, border, color):
        return
    # On opaque footage, only the feather and border need float arithmetic.
    if W*H >= 262144 and cv2.extractChannel(layer, 3).min() == 255:
        edge = (alpha > 0) & (alpha < 1)
        if border is not None:
            edge |= border > 0
        count = cv2.countNonZero(edge.view(np.uint8))
        if count < W*H//6:
            cv2.copyTo(layer, ((alpha == 1) & ~edge).view(np.uint8), arr)
            if count:
                xx, yy = cv2.findNonZero(edge.view(np.uint8)).reshape(-1, 2).T
                a = alpha[yy,xx,None]
                la = layer[yy,xx].astype(np.float32) / 255.
                base = arr[yy,xx].astype(np.float32) / 255.
                out = la*a + base*(1-a)
                if border is not None:
                    b = border[yy,xx,None]
                    out = color*b + out*(1-b)
                arr[yy,xx] = np.clip(out*255+.5,0,255).astype(np.uint8)
            return
    for y in range(0, H, 32):
        rows = slice(y, y + 32)
        a = alpha[rows, :, None]
        b = border[rows] if border is not None else None
        if not np.any(a) and (b is None or not np.any(b)):
            continue
        la = layer[rows].astype(np.float32) / 255.0
        base = arr[rows].astype(np.float32) / 255.0
        out = la * a + base * (1 - la[..., 3:4] * a)
        if b is not None:
            yy, xx = np.nonzero(b)
            if yy.size:
                amount = b[yy, xx, None]
                out[yy, xx] = color * amount + out[yy, xx] * (1 - amount)
        arr[rows] = np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


def render_lead(project, data):
    """Keep the sole sample on a complete frame, including late timer ticks."""
    duration = data["dur"]
    if 0 < duration * project.clock.fps <= 1.00001:
        return duration if data.get("before", .5) > .5 else 0.
    return transition_lead(data)


def visible_span(project: Project, c: Clip, nb=None) -> tuple[float, float]:
    """Extend each shot by its share of a two-sided transition."""
    prev, nxt = nb if nb is not None else project.neighbors(c)
    vs, ve = c.start, c.end
    if c.kind != "audio" and c.trans_in and prev is not None:
        vs = c.start - render_lead(project, c.trans_in)
    if nxt is not None and nxt.trans_in:
        ve = c.end + (nxt.trans_in["dur"] - render_lead(project, nxt.trans_in))
    return vs, ve


def transition_mods(project: Project, c: Clip, t: float, nb=None):
    """Trả về (có hiển thị không, Mods) cho clip tại thời điểm t, tính cả vùng chuyển cảnh.
    nb: (prev, next) already found (Project.neighbor_finder), else looked up."""
    prev, nxt = nb if nb is not None else project.neighbors(c)
    m = Mods()
    vis_start, vis_end = visible_span(project, c, (prev, nxt))
    tin = c.trans_in if c.kind != "audio" else None
    nin = nxt.trans_in if (nxt is not None and nxt.trans_in) else None
    # A cut at 3/30 minus 1/30 can exceed 2/30 by one ULP. Use
    # the same half-open boundary for both participants and prefetch.
    if not (vis_start <= t + 1e-9 < vis_end):
        return False, m

    def apply(kind, p, role, paired, data):
        # A single sample at p=0 is indistinguishable from a hard cut.
        if 0 < data["dur"] * project.clock.fps <= 1.00001:
            p = .5
        prm = transition_params(data)
        previous_matte = m.matte
        s = _smooth(p)
        if kind in optical.KINDS:
            m.optical = (role, data, optical.phase(data, p), prm)
        elif kind == "cross":
            if role == "in":
                m.opacity *= p
            elif not paired:
                m.opacity *= 1 - p
        elif kind in ("additive", "non_additive"):
            if paired and role == "in":
                setattr(m, kind, p)
            elif not paired:
                m.opacity *= p if role == "in" else 1-p
        elif kind in _REVEALS or kind in ("iris_cross", "iris_diamond", "barn_doors", "venetian",
                                          "checker_wipe", "random_blocks"):
            sdf = _reveal_sdf(kind, prm, s) if kind in _REVEALS else _pattern_sdf(kind, prm, s)
            if role == "in":
                m.matte = _sdf_matte(sdf, prm)
            elif not paired:
                m.matte = _sdf_matte(lambda W,H: -sdf(W,H), prm)
        elif kind == "film_dissolve":
            if role == "in":
                m.film = p if m.film is None else m.film * p
            elif not paired:
                m.opacity *= 1 - p
        elif kind in ("clock_wipe", "radial_wipe", "pinwheel"):
            def angular(W, H):
                args = W, H, kind, prm["center_x"], prm["center_y"], prm["reverse"], round(prm.get("bands", 1))
                phase = _angle_cache(*args) if W*H <= 1920*1080 else _angle_phase(*args)
                return (phase - s)*max(W,H)
            if role == "in":
                m.matte = _sdf_matte(angular, prm)
            elif not paired:
                m.matte = _sdf_matte(lambda W,H: -angular(W,H), prm)
        elif kind in ("iris_round", "iris_box", "band_wipe") or (kind == "wipe" and (
                prm["direction"] != "left" or prm["softness"] > 0 or prm["border_width"] > 0)):
            if kind == "wipe":
                sdf = _wipe_sdf(prm["direction"], s)
            elif kind == "band_wipe":
                sdf = _band_sdf(prm["bands"], prm["direction"], s)
            else:
                sdf = _iris_sdf("round" if kind == "iris_round" else "box", prm, s)
            if role == "in":
                m.matte = _sdf_matte(sdf, prm)
            elif not paired:                  # at a clip end: the clip leaves through the shape
                m.matte = _sdf_matte(lambda W, H, f=sdf: -f(W, H), prm)
        elif kind == "split":
            if role == "in":
                m.matte = _sdf_matte(_split_sdf(prm["orientation"], s), prm)
            else:
                m.pieces = ("split", prm["orientation"], s)
        elif kind in ("band_slide", "center_split"):
            if role == "in" or not paired:
                offset = 1-s if role == "in" else s
                if kind == "center_split":
                    m.pieces = ("split", prm["orientation"], offset)
                else:
                    m.pieces = ("bands", prm["orientation"], offset, round(prm["bands"]))
        elif kind == "slide":
            vx, vy = _DIRS.get(prm["direction"], (1.0, 0.0))
            if role == "in":
                m.dx += vx * (1 - s)
                m.dy += vy * (1 - s)
            elif not paired:
                m.dx -= vx * s
                m.dy -= vy * s
        elif kind in ("dip_black", "dip_white", "dip_color"):
            m.overlay_color = QColor(prm["color"] if kind == "dip_color" else
                                     "#000000" if kind == "dip_black" else "#ffffff")
            if paired:
                if role == "in":
                    if p < 0.5:
                        m.opacity = 0.0
                    else:
                        m.overlay = max(m.overlay, 1 - (p - 0.5) * 2)
                else:
                    if p >= 0.5:
                        m.opacity = 0.0
                    else:
                        m.overlay = max(m.overlay, p * 2)
            else:
                m.overlay = max(m.overlay, 1 - p if role == "in" else p)
        elif kind in ("push", "whip"):
            if kind == "whip":
                s = _smooth(_smooth(s))
            vx, vy = _DIRS.get(prm["direction"], (1.0, 0.0))
            f = (1 - s) if role == "in" else -s
            m.dx += vx * f
            m.dy += vy * f
        elif kind == "wipe":
            if role == "in":
                m.wipe = (0.0, _smooth(p))
            elif not paired:
                m.wipe = (_smooth(p), 1.0)
        elif kind in ("zoom", "cross_zoom"):
            if kind == "cross_zoom":
                m.scale *= 1 + (s if role == "out" else 1-s)*prm["amount"]/100
                if role == "in" or not paired:
                    m.opacity *= s if role == "in" else 1-s
            elif role == "in":
                m.scale *= 0.6 + 0.4 * _smooth(p)
                m.opacity *= p
            else:
                m.scale *= 1 + 0.5 * _smooth(p)
                if not paired:
                    m.opacity *= 1 - p
            m.dx += (1 - m.scale) * (prm["center_x"] / 100 - .5)
            m.dy += (1 - m.scale) * (prm["center_y"] / 100 - .5)

        if m.matte is not previous_matte:
            # Keep the same alignment, easing and single-frame phase on D3D11.
            m.matte.gpu = kind, prm, s, role

    if tin:
        d = max(1e-3, tin["dur"])
        w0 = vis_start
        if w0 <= t + 1e-9 < w0 + d:
            apply(tin["type"], max(0., t - w0) / d, "in", prev is not None, tin)
    if nin:
        d = max(1e-3, nin["dur"])
        w0 = c.end - render_lead(project, nin)
        if w0 <= t + 1e-9 < w0 + d:
            apply(nin["type"], max(0., t - w0) / d, "out", True, nin)
    elif c.trans_out:
        d = max(1e-3, c.trans_out["dur"])
        w0 = c.end - d
        if w0 <= t + 1e-9 < c.end:
            apply(c.trans_out["type"], max(0., t - w0) / d, "out", False, c.trans_out)
    return True, m


class _ScopeImage:
    """Keep an implicitly shared Qt buffer alive for NumPy, even after the
    monitor replaces its image. NumPy holds this owner as ndarray.base.
    A writer on the Qt side detaches from our private QImage handle.
    """
    def __init__(self, image):
        self.image = QImage(image)
        self.__array_interface__ = {
            "version": 3, "typestr": "|u1", "shape": (image.height(), image.width(), 4),
            "strides": (image.bytesPerLine(), 4, 1), "data": (int(self.image.constBits()), True),
        }


def scope_pixels(image, pixels):
    """Only borrow a known, fully painted RGB32 Qt allocation."""
    if (image.format() == QImage.Format.Format_RGB32
            and pixels.shape == (image.height(), image.width(), 4)
            and pixels.dtype == np.uint8 and pixels.strides == (image.bytesPerLine(), 4, 1)
            and pixels.ctypes.data == int(image.constBits())):
        return np.asarray(_ScopeImage(image))
    return pixels.copy()


class _PreviewRaster:
    def __init__(self, raw, image):
        self.source = weakref.ref(raw)
        self.image = QImage(image)
        self.nbytes = image.sizeInBytes()


class _PreviewFrames:
    """Short return seeks only. Charge each raster to the decode LRU.
    No strong references to source frames or decoders.
    """
    CACHE = 12

    def __init__(self, budget):
        self.budget = budget
        self.cache = OrderedDict()
        self.owner = budget.register(self)

    def clear(self):
        with self.budget.lock:
            self.budget.release(self.owner)
            self.cache.clear()

    def remember(self, raw, image):
        if image.sizeInBytes() <= min(4 << 20, self.budget.limit // self.CACHE):
            key = id(raw), image.width(), image.height()
            self.budget.put(self, key, _PreviewRaster(raw, image))

    def recall(self, raw, width, height):
        hit = self.budget.get(self, (id(raw), width, height))
        if hit is not None and hit.source() is raw:
            return QImage(hit.image)


class Renderer:
    def __init__(self, export: bool = False, budget=None):
        self.budget = budget or frame_budget.shared
        self.export = export
        self.use_proxy = False
        self.export_layers = None
        self.review_paths = {}  # export-only, approved by media_links.review_sources
        # seek proxies (seekproxy.py): original path -> proxy, used by the preview while `scrubbing`
        self.seek_proxies: dict[str, str] = {}
        self.scrubbing = False
        self.readers: OrderedDict = OrderedDict()
        self._used: dict = {}           # reader key -> last use (time.monotonic)
        self.images: dict = {}
        self.lumetri_images: OrderedDict = OrderedDict()
        self.boxes: dict[str, QPolygonF] = {}
        self._nests: dict = {}      # nest clip id -> (its nested dict, Project built from it)
        self.egl = self.egl_trial = self.egl_compare = None
        self.egl_failed = ""
        self.egl_mode = "auto"
        self.egl_cost = {}
        self._depth = 0
        self.seek_frames = {}  # GUI-only, valid for a single non-nested preview render
        self._frame_readers: dict = {}   # clip id -> decoder for the frame being rendered
        self._pool = None                # decodes the video layers of a frame in parallel
        self.stats = {"layers": 0, "decoded": 0}     # last frame: layers drawn, videos decoded
        # playback (MainWindow sets these while playing forward): one GPU decode-ahead stream per clip
        self.streaming = self.backward = False
        self.shuttle_stride = 1
        self.stream_w = PREVIEW_DECODE_W
        self.inspect_hd = False
        self.cut_scheduler = os.getenv("ASTROCUT_CUT_SCHEDULER", "1") != "0"
        self.cut_time = None
        self._bridge = None
        self._prepared = set()
        self.stream_events = []
        self._deadline = 0.
        self.stream_wait = 0.04          # s to wait for a stream's frame before showing its previous one
        self._reverse_next = None
        self.streams: dict = {}          # clip id -> playback.StreamReader
        self._fx_pool = None
        self._fx_ahead = {}
        self.stream_hits = 0             # frames served by streams / by the seeking readers (playback)
        self.repeat_preview = None  # borrowed (monitor image, scope pixels) during one render
        self._preview_frames = _PreviewFrames(self.budget)
        self.stream_misses = 0

    def clear(self):
        if self.egl:
            from . import linux_composite
            linux_composite.release(self)
        self.egl_cost.clear()
        self.egl_trial = self.egl_compare = None
        self.egl_failed = ""
        self.stop_streams()
        for r in self.readers.values():
            r.close()
        self.readers.clear()
        self._used.clear()
        self._nests.clear()
        self.export_layers = None
        self.images.clear()
        self.lumetri_images.clear()
        self._preview_frames.clear()

    # ------------------------------------------------ nguồn hình
    def _reader(self, project: Project, clip: Clip, slot: int = 0):
        """Decoder of a clip's file. In preview one decoder per file is shared by its clips one after another;
        `slot` > 0 = another decoder of the same file, for clips of one file shown at the same time (stacked):
        sharing one would seek back and forth on every frame."""
        m = project.media.get(clip.path)
        path = self._preview_path(clip, m, self.scrubbing)
        return self._open_reader(project, clip, slot, path, m)

    def _preview_path(self, clip, m, scrub):
        path = self.review_paths.get(clip.path, clip.path)
        if not self.export and self.use_proxy and m and m.proxy and os.path.exists(m.proxy):
            path = m.proxy
        elif not self.export and scrub and self.seek_proxies.get(clip.path):
            sp = self.seek_proxies[clip.path]
            if os.path.exists(sp):
                path = sp
        return path

    @staticmethod
    def _signature(path, width):
        try:
            info = os.stat(path)
            return path, width, info.st_size, info.st_mtime_ns, info.st_ino
        except (ValueError, OSError):
            return path, width, None

    @staticmethod
    def _native_hd(project, w, h):
        # Small SDR sequences: keep HD originals through grading and do one
        # final resize in the compositor. An extra reader resize changes edges.
        return (max(project.width, project.height) <= PREVIEW_DECODE_W
                and max(w, h) <= 1920 and w > project.width)

    def _decode_size(self, project, clip, m, path):
        if m and self._native_hd(project, m.width, m.height):
            return m.width
        if (self.inspect_hd and not self._depth and m and path == clip.path
                and PREVIEW_DECODE_W < m.width <= 1920 and m.height <= 1920):
            # Match the small FFmpeg inset at Full/100% without changing
            # export or paying for a full raster on Fit / playback seeks.
            if not clip.reverse and avc_seek.eligible(m, path):
                bound = self._shown_width(project, clip, m.width, m.height, inspect=True)
                if bound:
                    return _pipe_size(m.width, m.height, bound)
            return m.width
        return PREVIEW_DECODE_W

    def _open_reader(self, project, clip, slot, path, m):
        from . import video_format as vf
        managed = m is not None and vf.enabled(project)
        key = clip.id if self.export else (path if not slot else f"{path}#{slot}")
        if managed:
            key = f"sdr:{clip.path}:{slot}:{clip.id}:{m.field_mode}:{m.video_format}"
        if not managed and clip.reverse and clip.hold < 0:
            key = f"rev:{clip.id}"
        self._used[key] = time.monotonic()
        r = self.readers.get(key)
        width = self._decode_size(project, clip, m, path)
        signature = None if self.export else self._signature(path, width)
        if r is not None and not self.export and getattr(r, "_signature", None) != signature:
            self.readers.pop(key).close()
            r = None
        if r is not None:
            self.readers.move_to_end(key)
            return r
        fps = m.fps if m else 30.0
        w, h = (m.width, m.height) if m else (1280, 720)
        if managed:
            r = vf.reader(m)
        elif clip.reverse and clip.hold < 0:      # backwards: its own chunked reader (per clip)
            r = ReverseReader(path, w, h, fps, None if self.export else PREVIEW_DECODE_W)
        elif self.export:      # decoded at the size it is shown at (a picture-in-picture needs far fewer pixels)
            r = PipeReader(path, w, h, project.fps * clip.speed, self._shown_width(project, clip, w, h),
                           export_hw(m) if path == clip.path else [])
        else:
            try:
                avc = avc_seek.eligible(m, path, scrub_proxy=self.seek_proxies.get(clip.path))
                r = CvReader(path, fps, width, self.budget, avc=avc)
            except Exception:
                r = PipeReader(path, w, h, fps, width[0] if isinstance(width, tuple) else width)
        if not self.export:
            r._signature = signature
        return self._remember_reader(key, r)

    def _remember_reader(self, key, r):
        self.readers[key] = r
        limit = 64 if self.export else 16
        while len(self.readers) > limit:
            k_old, old = self.readers.popitem(last=False)
            self._used.pop(k_old, None)
            old.close()
        return r

    # ------------------------------------------------ playback streams (playback.py)
    def _stream_path(self, project: Project, clip: Clip) -> str:
        m = project.media.get(clip.path)
        if self.use_proxy and m and m.proxy and os.path.exists(m.proxy):
            return m.proxy
        return clip.path

    def _stream(self, project: Project, clip: Clip):
        path = self._stream_path(project, clip)
        m = project.media.get(clip.path)
        w, h = (m.width, m.height) if m else (1280, 720)
        size = playback.out_size(w, h, self.stream_w)
        s = self.streams.get(clip.id)
        # At 2x the running full-rate decoder already has both sampling
        # phases. Consume alternate frames without restarting at a new GOP.
        reuse_full = (s is not None and s.stride == 1 and self.shuttle_stride == 2
                      and 50 <= project.clock.fps <= 60.1 and abs(s.fps - project.clock.fps) < .001
                      and s.delivered and not s.failure and clip.speed == 1. and clip.remap == 1.)
        if s is not None and ((s.stride != self.shuttle_stride and not reuse_full)
                              or s.identity != playback.source_key(path) or (s.w, s.h) != size
                              or (m and m.fps and s.fps != m.fps)):
            s.close()
            s = None
        if s is None:
            s = playback.StreamReader(path, m.fps if m else 30.0, w, h, self.stream_w)
            s.stride = self.shuttle_stride
            s.prefer_cpu = bool(os.name == "nt" and m and m.vcodec == "h264"
                                and not playback.prefer_gpu_avc())
            if fu.LINUX and m and path == clip.path:
                from . import linux_gpu
                s.device = linux_gpu.route(m)
                s.prefer_cpu = m.vcodec == "h264" and not playback.prefer_gpu_avc()
            s.limit_threads = bool(m and 50 <= s.fps <= 60.1 and w*h <= 1920*1080
                                   and m.vcodec == "h264" and path == clip.path)
            s.duration = m.duration if m and m.native_fps in (0, m.fps) else 0.
            self.streams[clip.id] = s
        return s

    def _continue_stream(self, project, previous, clip):
        """A razor cut in the same 1x source need not open a second FFmpeg.
        Keep independent streams for any transition, retime or discontinuity.
        """
        if (previous is None or previous.path != clip.path or previous.trans_out or clip.trans_in
                or previous.end != clip.start or previous.speed != 1. or clip.speed != 1.
                or previous.remap != 1. or clip.remap != 1. or clip.id in self.streams
                or abs(previous.in_point + previous.duration - clip.in_point) > 1e-9):
            return False
        stream = self.streams.get(previous.id)
        m = project.media.get(clip.path)
        return bool(stream and (stream.proc is not None or stream.native is not None) and not stream.failure and not stream.eof
                    and stream.path == self._stream_path(project, clip) and m and not m.offline
                    and not m.native_fps and stream.fps == m.fps
                    and not (m.video_format.get("rate_mismatch") or m.video_format.get("vfr")))

    def _playback_sequence(self, project, t):
        # A single 1:1 nest has its own cut list. Only change decoder
        # scheduling. Keep the actual layer, masks and alpha in the compositor.
        if project.settings.get("sdr709"):
            return project, t
        index = project._frame_index
        clips = index.visible if index is not None and index.window else None
        if clips:
            rows = (clips(tr.id, t, 0.) for tr in project.visual_tracks_bottom_up()
                    if not tr.hidden and tr.id in index.rows)
            items = (c for row in rows for c in row)
        else:
            items = project.clips
        for c in items:
            if c.kind != "nest" or not c.enabled or not c.start <= t < c.end:
                continue
            if (c.speed != 1. or c.remap != 1. or c.reverse or c.hold >= 0 or c.camera
                    or c.trans_in or c.trans_out or c.track_matte or "remap" in c.keyframes):
                continue
            layers, mattes = self._layers(project, t)
            if mattes or len(layers) != 1 or layers[0][0] is not c:
                break
            sub = self._nest(project, c)
            if sub and not sub.settings.get("sdr709") and sub.clock.fps == project.clock.fps:
                return sub, c.src_time(t)
        return project, t

    def _prepare_cuts(self, project, t, horizon, speed):
        if speed <= 0 or project.settings.get("sdr709"):
            self.stop_streams()
            return
        if self.cut_time is not None and (t < self.cut_time or t-self.cut_time > 1.5):
            self.stop_streams()
        self.cut_time = t
        running, upcoming = set(), []
        # Only incoming transitions can extend the visible spans. Most
        # clips are outside the playback window and need no neighbor lookup.
        margin = max((c.trans_in.get("dur", 0.) for c in project.clips if c.trans_in), default=0.)
        until = t + horizon * speed
        finders, ends = {}, {}
        candidates = []
        reuse = speed == 1. and project.clock.fps >= 50
        index = project._frame_index
        clips = (index.cuts(t, until, margin, self.streams if reuse else ())
                 if index is not None and index.window else project.clips)
        for c in clips:
            if c.kind != "video" or not c.enabled:
                continue
            active = reuse and c.id in self.streams
            outside = c.start > until + margin or c.end + margin <= t
            if (outside and not active) or not playback.streamable(c):
                continue
            if active:
                ends[c.track_id, c.end] = c
            if outside:
                continue
            tr = project.track(c.track_id)
            if tr is not None and tr.hidden:
                continue
            vs, ve = c.start, c.end
            if margin:
                if c.track_id not in finders:
                    finders[c.track_id] = project.neighbor_finder(c.track_id)
                vs, ve = visible_span(project, c, finders[c.track_id](c))
            if vs <= t + 1e-9 < ve:
                running.add(c.id)
                candidates.append(c)
            elif t < vs <= until:
                upcoming.append((vs, c))
        for c in candidates if reuse else ():
            prev = ends.get((c.track_id, c.start))
            if prev and prev.id not in running and self._continue_stream(project, prev, c):
                self.streams[c.id] = self.streams.pop(prev.id)
                ends[c.track_id, c.end] = c
        # Reserve the active layers first. Speculative readers have a separate
        # upper bound so a rapid series of edits cannot spawn dozens of FFmpegs.
        remaining = max(0, min(128 << 20, self.budget.limit - self.budget.total))
        for c in candidates:
            m = project.media.get(c.path)
            if m:
                w, h = playback.out_size(m.width, m.height, self.stream_w)
                size = w*h*3
                remaining = max(0, remaining-size*(playback.ahead_limit(m.fps or 30, size)+1))
        wanted = {}
        for start, c in sorted(upcoming, key=lambda item: item[0]):
            prev = ends.get((c.track_id, c.start))
            if prev and prev.id in running and self._continue_stream(project, prev, c):
                continue
            m = project.media.get(c.path)
            if not m or m.offline or media_missing(c.path):
                continue
            width, height = playback.out_size(m.width, m.height, self.stream_w)
            size = width*height*3
            size *= playback.ahead_limit(m.fps or 30, size)+1
            if size > remaining or len(wanted) >= max(1, 5-len(running)):
                break
            remaining -= size
            wanted[c.id] = (start, c)
        for cid, stream in list(self.streams.items()):
            if cid not in running and cid not in wanted and (
                    cid in self._prepared or time.monotonic()-stream.used > .5):
                self.streams.pop(cid).close()
        self._prepared = set(wanted)
        for start, c in wanted.values():
            stream = self._stream(project, c)
            if stream.proc is None and stream.native is None and not stream.eof:
                # Opening an FFmpeg process on the presentation thread can
                # exceed a frame budget. Match the checked AVC resume path
                # for high-rate cuts, including its fallback on decode errors.
                if (speed == self.shuttle_stride and speed > 1 and 50 <= project.clock.fps <= 60.1
                        and not c.trans_in and c.speed == 1. and c.remap == 1.):
                    # The first sampled frame after the cut need not be the
                    # first frame of this clip (e.g. a cut halfway into 8x).
                    step = speed / project.clock.fps
                    first = t + math.ceil((start-t)/step - 1e-7)*step
                    if start < first < c.end:
                        start = first
                st = self.source_time(project, c, start)
                m = project.media[c.path]
                if (reuse and project.clock.fps <= 60.1 and self.shuttle_stride == 1
                        and c.speed == 1. and c.remap == 1. and abs(m.fps-project.clock.fps) <= .001
                        and avc_seek.eligible(m, stream.path) and not playback.prefer_gpu_avc()):
                    stream.start_avc(max(0, int(st*m.fps+1e-6)))
                else:
                    stream.start(st)

    def preroll(self, project: Project, t: float, horizon: float = 1.5, speed: float = 1.):
        """While playing: start the streams of clips beginning within `horizon` seconds, so a cut does not
        wait for a decoder to start; close streams not used for a while."""
        if not self.streaming or self.export:
            return
        if self.cut_scheduler:
            project, t = self._playback_sequence(project, t)
            self._prepare_cuts(project, t, horizon, speed)
            return
        soon = set()
        for c in project.clips:
            if c.kind != "video" or not c.enabled:
                continue
            vs = visible_span(project, c)[0]       # a transition shows the clip before its cut
            if t < vs <= t + horizon:
                soon.add(c.id)
                if c.id not in self.streams and playback.streamable(c) and not (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
                    tr = project.track(c.track_id)
                    if tr is not None and getattr(tr, "hidden", False):
                        continue
                    self._stream(project, c).start(self.source_time(project, c, vs))
        now = time.monotonic()
        for cid in [k for k, s in self.streams.items() if now - s.used > 3.0 and k not in soon]:
            self.streams.pop(cid).close()

    def _ready_reader(self, project, clip, stream, st):
        """Bridge only an already decoded, sequential 1x frame. Never seek here."""
        m = project.media.get(clip.path)
        r = self.readers.get(stream.path)
        if (not isinstance(r, CvReader) or r.last is None or not m or m.width*m.height > 2560*1440
                or m.video_format.get("vfr") or m.video_format.get("rate_mismatch")
                or project.settings.get("sdr709") or clip.speed != 1
                or clip.remap != 1 or abs(r.fps-stream.fps) > .001
                or (m.native_fps and abs(m.native_fps-r.fps) > .001)
                or abs(project.clock.fps-r.fps) > .001
                or r._signature != self._signature(stream.path, PREVIEW_DECODE_W)):
            return None
        idx = int(st*r.fps + 1e-6)
        if idx != r.last_idx or r.next_idx != idx+1:
            return None
        return r

    def _bridge_frame(self, stream, st):
        if self._bridge is None:
            return None
        owner, r, end = self._bridge
        if owner is not stream:
            return None
        idx = int(st*r.fps + 1e-6)
        # The pipe may have delivered only frame 0 while the playhead is at 3.
        # Hand off when its queue includes the requested frame, not before.
        with stream.cond:
            target = idx - round(stream.t0*r.fps)
            # A long seek can take longer than the entire decode queue.
            # Release stale entries so the producer can catch the playhead.
            if stream.frames and stream.frames[-1][0] < target and not stream.eof:
                stream.frames.clear()
                stream.cond.notify_all()
            ready = bool(stream.frames and stream.frames[-1][0] >= target)
        if (ready or stream.failure or stream.eof or time.monotonic() >= end
                or self.readers.get(stream.path) is not r or idx < r.last_idx
                or idx > r.next_idx + 4 or idx != int(st*r.fps + 1e-4)):
            self._bridge = None
            return None
        frame = r.frame_at(st)
        if frame is not None and r.last_idx == idx:
            return frame
        self._bridge = None
        return None

    def _resume_layers(self, project, t, take_seek):
        # Match the exact same visible layer/slot order as _prefetch. Transfer
        # ownership to one stream only, leaving no decoder shared with seeks.
        layers, mattes = self._layers(project, t)
        if mattes or project.settings.get("sdr709") or self.shuttle_stride != 1:
            return
        slots = {}
        for clip, _ in layers:
            if clip.kind != "video":
                continue
            slot = slots.get(clip.path, 0)
            slots[clip.path] = slot+1
            path = self._stream_path(project, clip)
            m = project.media.get(clip.path)
            if (not playback.streamable(clip) or clip.speed != 1 or clip.remap != 1
                    or not m or m.offline or media_missing(clip.path)
                    or not avc_seek.eligible(m, path) or abs(m.fps-project.clock.fps) > .001
                    or clip.id in self.streams or playback.prefer_gpu_avc()):
                continue
            st = self.source_time(project, clip, t)
            key = path if not slot else f"{path}#{slot}"
            sig = self._signature(path, PREVIEW_DECODE_W)
            r = self.readers.get(key)
            idx = int(st*m.fps+1e-6)
            if r is None and take_seek and not slot:
                r = take_seek(sig, st)
                if r is not None:
                    self._remember_reader(key, r)
            if (not isinstance(r, CvReader) or not r.avc or r._signature != sig or r.last is None
                    or r.last_idx != idx or r.next_idx != idx+1 or r.cap.index != idx+1):
                # A rapid seek + Play can precede the paused reader. Start
                # directly on the same checked PTS grid, one decoder per layer.
                self._stream(project, clip).start_avc(idx)
                continue
            stream = self._stream(project, clip)
            self.readers.pop(key)
            self._used.pop(key, None)
            stream.adopt(r)

    def warm(self, project: Project, t: float, timeout: float = 0.0, big_timeout: float = 1.0,
             bridge: bool = False, take_seek=None) -> int:
        """Start visible streams. Wait within one shared deadline unless a single
        sequential reader can cover the first frames. Return the ready count."""
        self._bridge = None
        if not self.streaming or self.export:
            return 0
        if self.cut_scheduler:
            project, t = self._playback_sequence(project, t)
        todo = []
        if bridge and self.cut_scheduler and 50 <= project.clock.fps <= 60.1:
            self._resume_layers(project, t, take_seek)
        # Only the adjacent transition may extend a clip across the playhead.
        margin = max((c.trans_in.get("dur", 0.) for c in project.clips if c.trans_in), default=0.)
        finders = {}
        for c in project.clips:
            if c.kind != "video" or not c.enabled or t + 1e-9 < c.start-margin or t + 1e-9 >= c.end+margin:
                continue
            vs, ve = c.start, c.end
            if margin:
                if c.track_id not in finders:
                    finders[c.track_id] = project.neighbor_finder(c.track_id)
                vs, ve = visible_span(project, c, finders[c.track_id](c))
            if vs <= t + 1e-9 < ve and playback.streamable(c) and not (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
                tr = project.track(c.track_id)
                if tr is not None and getattr(tr, "hidden", False):
                    continue
                s = self._stream(project, c)
                st = self.source_time(project, c, t)
                if ((s.proc is None and s.native is None) or
                        (s.delivered and abs(st - (s.t0 + max(0, s.last_idx) / s.fps)) > 0.5)):
                    s.start(st)
                m = project.media.get(c.path)
                big = bool(m and m.width * m.height > 2560 * 1440)
                todo.append((s, big_timeout if big else timeout))
        if bridge and self.cut_scheduler and len(todo) == 1:
            layers, mattes = self._layers(project, t)
            if len(layers) == 1 and not mattes:
                clip, mods = layers[0]
                s = todo[0][0]
                if self.streams.get(clip.id) is s and self._plain_full(project, clip, mods, t):
                    st = self.source_time(project, clip, t)
                    r = self._ready_reader(project, clip, s, st)
                    if (r is None and take_seek and not s.failure
                            and (s.path in self.readers or len(self.readers) < 16)
                            and avc_seek.eligible(project.media.get(clip.path), s.path)):
                        moved = take_seek(self._signature(s.path, PREVIEW_DECODE_W), st)
                        if moved is not None:
                            previous = self.readers.pop(s.path, None)
                            if previous:
                                previous.close()
                            self.readers[s.path] = moved
                            self._used[s.path] = time.monotonic()
                            r = self._ready_reader(project, clip, s, st)
                    if r is not None and not s.failure:
                        # Long GOP cold starts can exceed half a second.
                        self._bridge = s, r, time.monotonic() + 2.
                        todo = [(s, 0.)]
        end = time.monotonic() + max((tm for _, tm in todo), default=0)
        ready = 0
        for s, tm in todo:
            if not s.wait_ready(max(0.0, min(tm, end - time.monotonic()))):
                if s.native is None or not s.failure:
                    continue
                s.start(s.t0)
                if not s.wait_ready(max(0., min(tm, end - time.monotonic()))):
                    continue
            ready += 1
        if (ready and bridge and len(todo) == 1 and 50 <= project.clock.fps <= 60.1
                and todo[0][0].native is not None):
            # An adopted still can be ready before decoding even starts.
            # Reserve one moving picture within the existing startup budget.
            todo[0][0].prime_queue(min(end, time.monotonic() + .008), minimum=2)
        if ready and bridge and len(todo) > 1:
            # A single frame on each layer leaves no slack for the first
            # tick. Share one short allowance, independent of layer count.
            deadline = min(end, time.monotonic() + .012)
            for s, _ in todo:
                if s.native is not None:
                    s.prime_queue(deadline)
        if ready and len(todo) == 1 and self.cut_scheduler and bridge:
            # Start the first static effect before the playback clock. This
            # shares the normal warm-up deadline, including on slow decoders.
            s = todo[0][0]
            if len(layers) in (1, 2) and not mattes and time.monotonic() < end:
                clip = layers[0][0]
                effect_layer = clip
                if len(layers) == 2:
                    if not self._direct_adjustment(project, layers, t):
                        return ready
                    effect_layer = layers[1][0]
                if (clip.fit and effect_layer.effects and self.streams.get(clip.id) is s
                        and not self._depth and hasattr(s, "cond")):
                    with s.cond:
                        frame = s.frames[0][1] if s.frames else None
                    if frame is not None:
                        # Fitted 16:9 or letterboxed video. A different layer
                        # scale at draw time simply misses the cache.
                        k = max(s.w / project.width, s.h / project.height)
                        if effect_layer is not clip:
                            k = s.h / max(1, project.height)
                        self._ahead_layer(effect_layer, frame, t, k, prime_until=end, source=clip)
        return ready

    def stop_streams(self):
        if self._reverse_next is not None:
            self._reverse_next[1].close()
            self._reverse_next = None
        self.backward = False
        self.shuttle_stride = 1
        for reader in self.readers.values():
            if isinstance(reader, CvReader):
                reader.stop_backfill()
        for _, task in self._fx_ahead.values():
            task.cancel()
        self._fx_ahead.clear()
        if self._fx_pool is not None:
            self._fx_pool.shutdown(wait=False, cancel_futures=True)
            self._fx_pool = None
        self._bridge = None
        self._prepared.clear()
        self.cut_time = None
        for s in self.streams.values():
            s.close()
        self.streams.clear()

    def cache_stats(self):
        # Nested sequences render recursively through these same readers.
        return dict(readers=len(self.readers), nests=len(self._nests),
                    **self.budget.snapshot([*self.readers.values(), self._preview_frames]))

    def close_idle(self, age: float = 10.0) -> int:
        """Close the decoders not used for `age` seconds: an open decoder locks its file on Windows, so the
        user could not move, rename or delete a file the project once showed."""
        now = time.monotonic()
        old = [k for k in self.readers if now - self._used.get(k, 0.0) > age]
        for k in old:
            self.readers.pop(k).close()
            self._used.pop(k, None)
        if old or age < 0:
            self._preview_frames.clear()
        return len(old)

    def _image(self, path: str):
        img = self.images.get(path)
        if img is None:
            data = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
            if img is None:
                return None
            if img.ndim == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            if img.dtype != np.uint8:
                img = (img / 256).astype(np.uint8)
            limit = 3840 if self.export else 1920
            if max(img.shape[:2]) > limit:
                s = limit / max(img.shape[:2])
                img = cv2.resize(img, (int(img.shape[1] * s), int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
            self.images[path] = img
        return img

    def _still_with_lumetri(self, clip: Clip):
        base = self._image(clip.path)
        if base is None or is_identity(clip.lumetri):
            return base
        key = (clip.path, repr(sorted(clip.lumetri.items())))
        out = self.lumetri_images.get(key)
        if out is None:
            out = apply_lumetri(base, clip.lumetri)
            self.lumetri_images[key] = out
            while len(self.lumetri_images) > 20:
                self.lumetri_images.popitem(last=False)
        return out

    @staticmethod
    def _fit(project: Project, c: Clip, img, W: int, H: int) -> float:
        """Layer image px -> output px: fitted into the frame (Scale to Frame Size), or the source's own pixels
        at the sequence's size (Scale to Frame Size off)."""
        if c.fit:
            return min(W / img.width(), H / img.height())
        m = project.media.get(c.path)
        src_w = m.width if m and m.width else img.width()
        if m and project.settings.get("sdr709"):
            from .video_format import source_par, par
            src_w *= source_par(m)/float(par(project))
        return (W / max(1, project.width)) * (src_w / img.width())

    def _interpolated(self, project: Project, c: Clip, st: float, frame):
        """Time Interpolation: between the source frames around `st` when it falls between two of them
        (slow motion / odd speeds); two extra readers keep their times in order for export pipes."""
        m = project.media.get(c.path)
        fps = m.fps if m and m.fps else 30.0
        pos = st * fps
        k0 = math.floor(pos + 1e-6)
        w = pos - k0
        if w < 0.05 or w > 0.95:
            return frame
        out = []
        for tag, k in (("a", k0), ("b", k0 + 1)):
            key = f"{tag}:{c.id}"
            r = self.readers.get(key)
            path = self._stream_path(project, c) if not self.export else self.review_paths.get(c.path, c.path)
            signature = None if self.export else (self._signature(path, frame.shape[1]), c.reverse)
            if r is not None and not self.export and getattr(r, "_signature", None) != signature:
                self.readers.pop(key).close()
                r = None
            if r is None:
                w0, h0 = (m.width, m.height) if m else (frame.shape[1], frame.shape[0])
                mw = None if self.export else frame.shape[1]
                r = self.readers[key] = (ReverseReader(path, w0, h0, fps, mw) if c.reverse else
                                         PipeReader(path, w0, h0, fps, mw, export_hw(m) if path==c.path else []) if self.export else
                                         CvReader(path, fps, mw, self.budget))
                if not self.export:
                    r._signature = signature
            self._used[key] = time.monotonic()
            out.append(r.frame_at((k + 0.01) / fps))
        a, b = out
        if a is None or b is None:
            return frame
        if a.shape != frame.shape:
            a = cv2.resize(a, (frame.shape[1], frame.shape[0]))
        if b.shape != frame.shape:
            b = cv2.resize(b, (frame.shape[1], frame.shape[0]))
        return blend_frames(a, b, w, c.interp == "flow")

    def source_time(self, project: Project, clip: Clip, t: float) -> float:
        src = clip.src_time(t)
        m = project.media.get(clip.path)
        from .video_format import enabled, fields
        multiplier = 2 if m and enabled(project) and fields(m) else 1
        hi = (m.duration - 1.0 / max(1.0, m.fps * multiplier)) if m and m.duration > 0 else src
        return max(0.0, min(src, hi)) * (m.fps / m.native_fps if m and m.native_fps else 1.)

    # ------------------------------------------------ dựng khung hình
    def _nest(self, project: Project, c: Clip) -> Project | None:
        src = project.nest_source(c)            # a closed sequence's stored dict: replaced whenever it changes
        hit = self._nests.get(c.id)
        angle = c.camera_id or c.camera
        if hit is not None and hit[0] is src and hit[2] == angle:
            return hit[1]
        sub = project.nest_project(c)
        if sub and c.camera:
            for i,tr in enumerate(reversed(sub.tracks_of("video")),1):
                tr.hidden = tr.id != c.camera_id if c.camera_id else i != c.camera
        self._nests[c.id] = (src, sub, angle)          # keeping the dict alive makes the `is` test safe
        return sub

    def render(self, project: Project, t: float, W: int, H: int,
               transparent: bool = False) -> tuple[QImage, np.ndarray]:
        from .video_format import par
        raster = max(2, round(W * par(project)))
        if self.export:
            # Each export pipe owns a decoder process. Mark all readers
            # touched by this picture (including nested and transition
            # layers), then retire pipes belonging only to past cuts.
            self._used.clear()
        image, array = self._render_raster(project, t, raster, H, transparent)
        if self.export:
            for key in self.readers.keys() - self._used.keys():
                self.readers.pop(key).close()
        if raster == W:
            return image, array
        image = image.scaled(W, H, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        for polygon in self.boxes.values():
            for i in range(len(polygon)):
                pt = polygon[i]
                polygon[i] = QPointF(pt.x()*W/raster, pt.y())
        return image, image_view(image)

    def _layers(self, project, t):
        from . import track_matte
        # Nested sequences and interactive renders retain their own live lookups.
        frozen = self.export_layers
        if frozen is not None and frozen.project is not project:
            frozen = None
        matte_ids = frozen.matte_ids if frozen else track_matte.sources(project)
        matte_layers = {tid:[] for tid in matte_ids}
        layers = []
        for tr in project.visual_tracks_bottom_up():
            if tr.hidden:
                continue
            if frozen:
                clips, margin, find = frozen.candidates(tr.id, t)
            else:
                index = project._frame_index
                indexed = index is not None and index.window
                clips = index.rows.get(tr.id, ()) if indexed else project.clips_on(tr.id)
                margin = max((c.trans_in.get("dur", 0.) for c in clips if c.trans_in), default=0.)
                if indexed and clips:
                    clips = index.visible(tr.id, t, margin)
                find = project.neighbor_finder(tr.id) if margin else None
            for c in clips:
                if c.kind == "audio" or not c.enabled or t + 1e-9 < c.start-margin or t + 1e-9 >= c.end+margin:
                    continue
                visible, mods = transition_mods(project, c, t, find(c) if find else (None, None))
                if visible:
                    matte_layers.get(tr.id,layers).append((c, mods))
        # a full-frame opaque layer hides everything under it: those layers are not decoded or drawn
        for i in range(len(layers) - 1, 0, -1):
            if self._covers(project, layers[i][0], layers[i][1], t):
                layers = layers[i:]
                break
        return layers, matte_layers

    def seek_targets(self, project, t, scrub):
        from . import video_format
        from .monitor_seek import Target
        if self.export or video_format.enabled(project):
            return ()
        layers, matte = self._layers(project, t)
        targets = []
        for c, _ in layers + [pair for group in matte.values() for pair in group]:
            m = project.media.get(c.path)
            if (c.kind != "video" or c.reverse or c.interp != "sampling" or not m or m.offline
                    or media_missing(c.path)):
                continue
            path = self._preview_path(c, m, scrub)
            target = Target.make(c.id, path, m.fps, self.source_time(project, c, t), self._decode_size(project, c, m, path),
                                 avc=avc_seek.eligible(m, path, scrub_proxy=self.seek_proxies.get(c.path)),
                                 proxy=path != c.path)
            if target:
                targets.append(target)
        return tuple(targets)

    def direct_seek(self, targets):
        """Only schedule a cold, single AVC layer. Warm hits stay synchronous."""
        if len(targets) != 1 or not targets[0].avc:
            return False
        target = targets[0]
        r = self.readers.get(target.path)
        if not isinstance(r, CvReader) or r._signature != (target.path, target.width, *target.stamp):
            return True
        idx = max(0, int(target.seconds*r.fps + 1e-4))
        return idx != r.last_idx and r.budget.get(r, idx) is None

    def detach_reader(self, target):
        r = self.readers.get(target.path)
        if isinstance(r, CvReader) and r._signature == (target.path, target.width, *target.stamp):
            self._used.pop(target.path, None)
            return self.readers.pop(target.path)

    def accept_reader(self, target, reader):
        if reader is None:
            return
        old = self.readers.pop(target.path, None)
        if old is not None:
            old.close()
        self._used[target.path] = time.monotonic()
        self._remember_reader(target.path, reader)

    def _render_raster(self, project, t, W, H, transparent):
        from . import track_matte
        self.boxes = {}
        if not self._depth:
            self._out = (W, H)
            self._deadline = time.monotonic()+self.stream_wait
            self.stream_events = []
        layers, matte_layers = self._layers(project, t)
        frame_readers = self._prefetch(project, layers + [pair for group in matte_layers.values() for pair in group], t)
        mattes = {}
        saved = self._frame_readers
        self._frame_readers = frame_readers
        self.stats = {"layers": len(layers), "decoded": len(frame_readers)}
        # Only the Program monitor opts in. The caller still owns the image and
        # its scope pixels. Re-evaluate layer eligibility and decode
        # before considering a hit, including on identical time requests.
        raw = None
        if (self.repeat_preview is not None and not self.export and not self.streaming
                and not transparent and not self._depth and len(layers) == 1):
            c, mods = layers[0]
            reader = frame_readers.get(c.id)
            if (c.interp == "sampling" and is_identity(c.lumetri)
                    and self._plain_full(project, c, mods, t)):
                if (isinstance(reader, CvReader)
                        and reader.last_idx == int(self.source_time(project, c, t)*reader.fps + 1e-4)):
                    raw = reader.last
                elif isinstance(reader, _Fixed) and c.id in self.seek_frames:
                    raw = reader.frame
                old, pixels = self.repeat_preview
                if (raw is not None and old is not None and pixels is not None
                        and getattr(old, "_plain_key", None) == old.cacheKey()
                        and old._plain_source() is raw and (old.width(), old.height()) == (W, H)
                        and pixels.shape == (H, W, 4)):
                    self.boxes[c.id] = QPolygonF(QRectF(0, 0, W, H))
                    self._frame_readers = saved
                    self.stats["repeat"] = True
                    return old, pixels
                if raw is not None:
                    hit = self._preview_frames.recall(raw, W, H)
                    if hit is not None:
                        hit._plain_source = weakref.ref(raw)
                        hit._plain_key = hit.cacheKey()
                        self.boxes[c.id] = QPolygonF(QRectF(0, 0, W, H))
                        self._frame_readers = saved
                        self.stats["return"] = True
                        return hit, np.asarray(_ScopeImage(hit))
        if transparent:     # a nested sequence: empty areas show the layers below it
            canvas = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        else:
            canvas = QImage(W, H, QImage.Format.Format_RGB32)
        arr = image_view(canvas)
        self.egl_compare = None
        if fu.LINUX and not self._depth and not transparent and not matte_layers:
            from . import linux_composite
            if linux_composite.render(self, project, layers, t, arr):
                self._frame_readers = saved
                return canvas, arr
        # the usual case, one video filling the frame at the bottom: OpenCV resizes it straight into the
        # canvas (no black fill, no QPainter scaling: ~2.5 ms less a 1080p frame)
        blit = (not transparent and layers and self._plain_full(project, layers[0][0], layers[0][1], t)
                and self._blit(project, layers[0][0], t, arr, W, H))
        prepared = None
        if blit:
            if (self.streaming and not self.export and not self._depth and not matte_layers
                    and self._direct_adjustment(project, layers, t)):
                base, adjust = layers[0][0], layers[1][0]
                fixed = frame_readers.get(base.id)
                if (isinstance(fixed, _Fixed) and fixed.frame is not None
                        and fixed.frame.shape == (H, W, 3)):
                    tk = min(max(t, adjust.start), adjust.end - 1e-4)
                    prepared = self._ahead_layer(adjust, fixed.frame, tk, H / max(1, project.height),
                                                 source=base)
            if len(layers) == 1 and not self.export and not self._depth:
                # Nothing remains to paint. No painter setup or output copy.
                self._frame_readers = saved
                if raw is not None:
                    canvas._plain_source = weakref.ref(raw)
                    canvas._plain_key = canvas.cacheKey()
                    self._preview_frames.remember(raw, canvas)
                if self.egl_compare:
                    linux_composite.compare(self, arr)
                return canvas, arr
            layers = layers[1:]
        else:
            canvas.fill(Qt.GlobalColor.transparent if transparent else QColor(0, 0, 0))
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            outgoing = None
            for index, (c, mods) in enumerate(layers):
                tk = min(max(t, c.start), c.end - 1e-4)
                opacity = max(0.0, min(1.0, c.value("opacity", tk))) * mods.opacity
                if c.kind == "adjust":
                    has_fx = bool(effects.active(c))
                    if opacity > 0.001 and (not is_identity(c.lumetri) or has_fx):
                        p.end()
                        if not is_identity(c.lumetri):
                            rgb = np.ascontiguousarray(arr[:, :, :3])
                            arr[:, :, :3] = apply_lumetri(rgb, c.lumetri, strength=opacity)
                        if (has_fx and self.streaming and prepared is None and not self.export
                                and not self._depth and _adjust_tones(arr, c, tk, opacity)):
                            has_fx = False
                        if has_fx:     # effects on an adjustment layer change everything below it
                            src = np.ascontiguousarray(arr)
                            # Reuse the worker buffer directly. Calling QImage.bits()
                            # on that read-only image would detach the whole frame.
                            res = (prepared._keep if prepared is not None else
                                   effects.apply_stack(src, c, tk, H / max(1, project.height)))
                            composite_adjustment(arr, res, opacity, opaque=prepared is not None)
                        p.begin(canvas)
                        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    continue
                if opacity <= 0.001 and mods.optical is None:
                    continue
                if c.track_matte:
                    tid=c.track_matte.get("track")
                    if not track_matte.valid(project,c,tid):
                        continue
                    if tid not in mattes:
                        matte=QImage(W,H,QImage.Format.Format_ARGB32_Premultiplied)
                        matte.fill(Qt.GlobalColor.transparent)
                        for src,changes in matte_layers[tid]:
                            st=min(max(t,src.start),src.end-1e-4)
                            strength=max(0.,min(1.,src.value("opacity",st)))*changes.opacity
                            plane=self._isolated(project,src,t,st,W,H,strength,changes)
                            if changes.offscreen:
                                composite_offscreen(image_view(matte),image_view(plane),changes,W,H,W/max(1,project.width))
                            else:
                                brush=QPainter(matte)
                                brush.drawImage(0,0,plane)
                                brush.end()
                            self.boxes.pop(src.id,None)
                        mattes[tid]=matte
                    lay=self._isolated(project,c,t,tk,W,H,opacity,mods)
                    track_matte.apply(image_view(lay),image_view(mattes[tid]),c.track_matte)
                    if not mods.offscreen:
                        p.save()
                        p.setCompositionMode(BLEND_QT.get(c.blend,_CM.CompositionMode_SourceOver))
                        p.drawImage(0,0,lay)
                        p.restore()
                        continue
                if mods.optical is not None:
                    role, data, progress, params = mods.optical
                    if not c.track_matte:
                        lay = self._isolated(project, c, t, tk, W, H, opacity, mods)
                    # The renderer enumerates each track in cut order. Only combine
                    # layers that share the exact same transition, never lower tracks.
                    if role == "out":
                        following = layers[index+1][1].optical if index+1 < len(layers) else None
                        if following and following[1] is data and layers[index+1][0].kind != "adjust":
                            outgoing = data, lay
                            continue
                        a, b = image_view(lay), None
                    else:
                        a = image_view(outgoing[1]) if outgoing and outgoing[0] is data else None
                        b = image_view(lay)
                    result = optical.process(a, b, data["type"], progress, params)
                    image = QImage(result.data, W, H, result.strides[0], QImage.Format.Format_ARGB32_Premultiplied)
                    p.drawImage(0, 0, image)
                    outgoing = None
                    continue
                if mods.offscreen:                   # matte / Film Dissolve: draw alone, then composite
                    p.end()
                    if not c.track_matte:
                        lay=self._isolated(project,c,t,tk,W,H,opacity,mods)
                    composite_offscreen(arr, image_view(lay), mods, W, H, W / max(1, project.width))
                    p.begin(canvas)
                    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    continue
                self._draw_clip(p, project, c, t, tk, W, H, opacity, mods)
        finally:
            self._frame_readers = saved
        p.end()
        if self.egl_compare:
            linux_composite.compare(self, arr)
        return canvas, arr

    def _isolated(self,project,c,t,tk,W,H,opacity,mods):
        lay=QImage(W,H,QImage.Format.Format_ARGB32_Premultiplied)
        if (mods.optical is not None and opacity == 1 and self._plain_full(project, c, mods.drawn_part(), t)
                and self._blit(project, c, t, image_view(lay), W, H)):
            return lay
        lay.fill(Qt.GlobalColor.transparent)
        q=QPainter(lay)
        try:
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
            q.setRenderHint(QPainter.RenderHint.Antialiasing,True)
            self._draw_clip(q,project,c,t,tk,W,H,opacity,mods.drawn_part())
        finally:
            q.end()
        return lay

    def _shown_width(self, project: Project, c: Clip, w: int, h: int, *, inspect=False) -> int | None:
        """Export: the widest the clip's picture is drawn in the output (largest Scale, keyframes too), so its
        decoder can make frames that size. None = full size (effects / masks / native size need the pixels)."""
        W, H = (project.width, project.height) if inspect else getattr(self, "_out", (0, 0))
        if (not W or not c.fit or effects.active(c) or c.mask or c.kind != "video"
                or self._native_hd(project, w, h)):
            return None
        scales = [c.scale] + [k[1] for k in c.keyframes.get("scale", [])]
        s = max(scales) if scales else 1.0
        need = int(math.ceil(min(W, H * w / max(1, h)) * max(0.01, s) * 1.05))
        return need if need < w * 0.9 else None

    def _plain_full(self, project: Project, c: Clip, mods, t: float) -> bool:
        """A video layer drawn exactly over the whole frame (fitted, Scale 100 %, centred, no rotation,
        opaque, no effects / mask / blend / transition): it can be copied instead of painted."""
        if c.kind != "video" or not c.fit or not self._covers(project, c, mods, t):
            return False
        tk = min(max(t, c.start), c.end - 1e-4)
        m = project.media.get(c.path)
        return (abs(c.value("scale", tk) - 1) < 1e-6 and m is not None and m.width > 0 and m.field_mode == "None"
                and abs(m.width / max(1, m.height) - project.width / max(1, project.height)) < 1e-3)

    def _blit(self, project: Project, c: Clip, t: float, arr, W: int, H: int) -> bool:
        if (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
            return False
        r = self._frame_readers.get(c.id) or self._reader(project, c)
        st = self.source_time(project, c, t)
        frame = r.frame_at(st)
        if frame is None:
            return False
        if c.interp != "sampling" and c.hold < 0:
            frame = self._interpolated(project, c, st, frame)
        if not is_identity(c.lumetri):
            graded = (getattr(self.seek_frames, "graded", None)
                      if self.scrubbing and not self.export and not self._depth
                      and self.seek_frames.get(c.id) is frame else None)
            frame = graded if graded is not None else apply_lumetri(frame, c.lumetri)
        if frame.shape[1] != W or frame.shape[0] != H:
            frame = cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA if frame.shape[1] > W
                               else cv2.INTER_LINEAR)
        if frame.ndim == 3 and frame.shape[2] == 4:
            arr[:] = frame
        elif arr.flags.c_contiguous:
            cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA, dst=arr)       # straight into the canvas
        else:
            arr[:] = cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)
        self.boxes[c.id] = QPolygonF(QRectF(0, 0, W, H))
        return True

    def _covers(self, project: Project, c: Clip, mods, t: float) -> bool:
        """Does this layer fill the whole frame with opaque pixels (so the layers under it cannot show)?"""
        if c.track_matte or mods.opacity < 0.999 or mods.overlay > 0.001 or mods.moved:
            return False
        if c.kind not in ("video", "color", "bars", "leader") or c.mask or c.blend != "normal" or effects.active(c):
            return False
        if c.kind == "color" and QColor(c.fill).alpha() < 255:
            return False
        tk = min(max(t, c.start), c.end - 1e-4)
        if c.value("opacity", tk) < 0.999 or abs(c.value("rotation", tk)) > 1e-6 or c.value("scale", tk) < 1 - 1e-6:
            return False
        if any(abs(c.value(a, tk) - 0.5) > 1e-6 for a in ("pos_x", "pos_y", "anchor_x", "anchor_y")):
            return False
        if c.kind == "video":
            if (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
                return True                     # the full-frame Media Offline card
            m = project.media.get(c.path)
            if m is None or m.width <= 0 or m.height <= 0:
                return False
            if project.settings.get("sdr709"):
                return False
            return abs(m.width / m.height - project.width / max(1, project.height)) < 0.005
        return True

    def _prefetch(self, project: Project, layers, t: float) -> dict:
        """Pick a decoder for each video layer and decode their frames at the same time (OpenCV / FFmpeg let
        go of the GIL while decoding, so stacked videos cost about as much as the slowest one)."""
        slots: dict = {}
        jobs = []
        out = {}
        for c, _ in layers:
            if c.kind != "video" or (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
                continue
            if not self.export and not self._depth and c.id in self.seek_frames:
                out[c.id] = _Fixed(self.seek_frames[c.id])
                continue
            slot = slots.get(c.path, 0)
            slots[c.path] = slot + 1
            st = self.source_time(project, c, t)
            if self.streaming and not self.export and playback.streamable(c) and not project.settings.get("sdr709"):
                stream = self.streams.get(c.id)
                # The producer already decoded this picture. Avoid two pool
                # handoffs per layer when there is no blocking work left.
                if (len(layers) > 1 and self.cut_scheduler and stream is not None
                        and stream.native is not None and stream.buffered(st)
                        and self._stream(project, c) is stream):
                    self._stream_job(project, c, slot, st, out, stream)
                else:
                    jobs.append((self._stream_job, (project, c, slot, st, out)))
                continue
            r = self._reader(project, c, 0 if self.export else slot)
            if self.backward and not self.export and isinstance(r, CvReader) and playback.streamable(c):
                if self._depth == 0 and len(layers) == 1 and r.avc:
                    self._prime_reverse(project, c, r, t)
                jobs.append((self._backward_job, (r, st, c.id, out)))
            else:
                out[c.id] = r
                jobs.append((r.frame_at, (st,)))
        if len(jobs) > 1:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2))
            for f in [self._pool.submit(fn, *args) for fn, args in jobs]:
                try:
                    f.result()
                except Exception:
                    pass
        elif jobs:
            fn, args = jobs[0]
            try:
                fn(*args)
            except Exception:
                pass
        return out

    def _prime_reverse(self, project, c, reader, t):
        # A previous take can share the file but need an independent GOP.
        # Hold at most one additional window, under the shared byte budget.
        stride = self.shuttle_stride
        if self._reverse_next is not None:
            key, ahead = self._reverse_next
            if key == (c.id, reader._signature, stride):
                self._reverse_next = None
                reader.stop_backfill()
                reader._backfill = ahead
            elif key[2] != stride:
                ahead.close()
                self._reverse_next = None
        if (self._reverse_next is not None or t-c.start > stride*1.2 or c.trans_in
                or c.speed != 1. or c.remap != 1. or abs(reader.fps-project.clock.fps) > .001):
            return
        prev = project.neighbors(c)[0]
        if (not prev or prev.end != c.start or prev.trans_out
                or not prev.enabled or not playback.streamable(prev)
                or prev.speed != 1. or prev.remap != 1.
                or (prev.path == c.path and abs(prev.in_point+prev.duration-c.in_point) < 1e-9)):
            return
        if prev.path != c.path:
            media = project.media.get(prev.path)
            if (not media or media.offline or abs(media.fps-reader.fps) > .001
                    or not avc_seek.eligible(media, self._preview_path(prev, media, False))):
                return
            reader = self._reader(project, prev)
            if not isinstance(reader, CvReader) or not reader.avc:
                return
        step = stride / reader.fps
        first = t - (math.floor((t-c.start)/step+1e-6)+1)*step
        if first < prev.start:
            return
        ahead = _Backfill(reader, stride)
        ahead._request(max(0, int(self.source_time(project, prev, first)*reader.fps+1e-4)))
        self._reverse_next = (prev.id, reader._signature, stride), ahead

    def _backward_job(self, reader, st, clip_id, out):
        out[clip_id] = _Fixed(reader.backward(st, self.shuttle_stride))

    def _stream_job(self, project, c, slot, st, out, stream=None):
        """A playing clip's frame from its decode-ahead stream; while the stream is still starting, from the
        seeking reader (so playback starts at once)."""
        s = stream if stream is not None else self._stream(project, c)
        wait = max(0., self._deadline-time.monotonic()) if self.cut_scheduler else self.stream_wait
        frame = self._bridge_frame(s, st)
        if frame is not None:
            self.stream_events.append(dict(clip=c.id, time=st, queued=s.ahead(), first=s.first_latency,
                                           waited=0., allowed=wait, missing=False, eof=s.eof, bridge=True,
                                           failure=s.failure, fallback=s.fallback))
            out[c.id] = _Fixed(frame)
            return
        # A stale result would block subsequent deadlines and stamp old pixels
        # with a new timecode. Limit the wait after the stream has started.
        if self.cut_scheduler and project.clock.fps >= 50 and s.delivered and 50 <= s.fps <= 60.1 and not s.eof:
            wait = min(wait, .75 / s.fps)
        frame = s.frame_at(st, wait)
        missing = frame is None or s.missing
        self.stream_events.append(dict(clip=c.id, time=st, queued=s.ahead(), first=s.first_latency,
                                       waited=s.waited, allowed=wait, missing=missing, eof=s.eof,
                                       pending=frame is None and self.cut_scheduler and not s.eof and not s.failure,
                                       late=missing and s.delivered and not s.eof and not s.failure,
                                       failure=s.failure, fallback=s.fallback))
        if missing:
            self.stream_misses += 1
            if frame is None and not s.failure and (not self.cut_scheduler or s.eof):
                frame = self._reader(project, c, slot).frame_at(st)
        else:
            self.stream_hits += 1
        out[c.id] = _Fixed(frame)

    @staticmethod
    def _filter_video(frame, steps, k):
        # The worker sees immutable decoded pixels, resolved parameters and mask rasters.
        table = effects.opaque_lut(steps)
        if table is not None:
            return cv2.cvtColor(cv2.LUT(frame, table), cv2.COLOR_BGR2BGRA)
        a = cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)
        for name, params, alpha in steps:
            before = a
            values = dict(params)
            if isinstance(alpha, np.ndarray) and name in ("invert", "gaussian_blur"):
                # Only the single-scale Gaussian has a bounded local kernel.
                # Keep its full radius plus a margin, including true image borders.
                sigma = values.get("blurriness", 0.)*k/2.
                if sigma <= 6.:
                    x, y, w, h = cv2.boundingRect(alpha)
                    if not w or not h:
                        continue
                    pad = math.ceil(sigma*4)+2
                    region = np.s_[max(0,y-pad):y+h+pad, max(0,x-pad):x+w+pad]
                    part = before[region]
                    filtered = effects.PROCESS[name](part, values, k)
                    # The worker owns its BGRA conversion. No decoded pixels
                    # or earlier mask result are shared with another frame.
                    effects.blend_mask(part, filtered, alpha[region], in_place=True)
                    continue
            a = effects.PROCESS[name](a, values, k)
            if alpha is False:  # animated final mask, evaluated at the presentation time
                return before, a
            if alpha is not None:
                a = effects.blend_mask(before, a, alpha, in_place=True)
        return a

    def _direct_adjustment(self, project, layers, t):
        # Only an unmodified full-frame blit can stand in for the composite.
        # Actual array size and identity are checked again at consumption.
        if len(layers) != 2 or layers[1][0].kind != "adjust":
            return False
        base, mods = layers[0]
        adjust = layers[1][0]
        return (base.interp == "sampling" and is_identity(base.lumetri)
                and is_identity(adjust.lumetri) and bool(effects.active(adjust))
                and self._plain_full(project, base, mods, t))

    def _ahead_layer(self, clip, frame, tk, k, prime_until=None, source=None):
        stream = self.streams.get((source or clip).id)
        if (stream is None or (prime_until is None and stream.last is not frame) or frame.ndim != 3 or frame.shape[2] != 3
                or frame.nbytes > 960 * 540 * 3 or self._depth):
            return None
        stack = effects.active(clip)
        if not stack or any(e["type"] not in ("exposure", "gaussian_blur", "gamma", "invert", "mosaic")
                            for e in stack):
            return None
        h, w = frame.shape[:2]
        # Motion and Opacity animate the subsequent painter, not these pixels.
        fx_keys = [attr for attr in clip.keyframes if attr.startswith("fx:")]
        animated = bool(fx_keys)
        if animated and (not stack[-1].get("mask") or any(
                not attr.startswith(f"fx:{stack[-1]['id']}:mask:") for attr in fx_keys)):
            return None

        def matte(e):
            if animated and e is stack[-1]:
                return False
            return mask_alpha(w, h, clip.fx_mask_at(e, tk)) if e.get("mask") else None

        steps = tuple((e["type"], tuple(effects.resolved_params(clip, e, tk).items()), matte(e))
                      for e in stack)
        # Bound work to four queued pictures of a single layer. A frame identity,
        # resolution or parameter change invalidates speculative work immediately.
        with stream.cond:
            ahead = [a for _, a in list(stream.frames)[:4]]
        # The cache owns the arrays until a job is consumed. Use the complete
        # mask specification so history edits cannot alias an evicted raster.
        key = (k, animated, tuple((name, params, repr(e.get("mask"))) for (name, params, _), e in zip(steps, stack)))
        current = self._fx_ahead.pop((id(frame), key), None)
        wanted = {(id(a), key) for a in ahead}
        for old in list(self._fx_ahead):
            if old not in wanted:
                self._fx_ahead.pop(old)[1].cancel()
        if self._fx_pool is None:
            self._fx_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview-fx")
        for a in ahead:
            token = id(a), key
            if token not in self._fx_ahead:
                self._fx_ahead[token] = a, self._fx_pool.submit(self._filter_video, a, steps, k)
        if prime_until is not None:
            item = self._fx_ahead.get((id(frame), key))
            if item:
                try:
                    item[1].result(timeout=max(0., prime_until - time.monotonic()))
                except (TimeoutError, cv2.error, ValueError):
                    pass
            return None
        if current is not None and current[0] is frame:
            pixels = current[1].result()
        else:
            pixels = self._filter_video(frame, steps, k)
        if animated:
            before, after = pixels
            alpha = mask_alpha(w, h, clip.fx_mask_at(stack[-1], tk))
            pixels = effects.blend_mask(before, after, alpha, in_place=True)
        image = QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0],
                       QImage.Format.Format_ARGB32_Premultiplied)
        image._keep = pixels
        return image

    def _draw_clip(self, p: QPainter, project: Project, c: Clip, t: float, tk: float, W: int, H: int,
                   opacity: float, mods: Mods):
        plain = (not c.keyframes and c.blend == "normal" and abs(c.scale - 1) < 1e-9 and abs(c.rotation) < 1e-9
                 and abs(c.pos_x - 0.5) < 1e-9 and abs(c.pos_y - 0.5) < 1e-9 and abs(c.anchor_x - 0.5) < 1e-9
                 and abs(c.anchor_y - 0.5) < 1e-9 and mods.wipe is None and abs(mods.scale - 1) < 1e-9
                 and abs(mods.dy) < 1e-9 and mods.pieces is None)
        if c.kind == "color" and plain and not c.mask and not effects.active(c):     # fast path: a plain fill
            p.save()
            p.setOpacity(opacity)
            p.fillRect(QRectF(mods.dx * W, 0, W, H), _dipped(c.fill, mods))
            p.restore()
            self.boxes[c.id] = QPolygonF(QRectF(0, 0, W, H))
            return
        if c.kind in ("video", "image") and (getattr(project.media.get(c.path), "offline", False) or media_missing(c.path)):
            draw_offline(p, QRectF(mods.dx * W, mods.dy * H, W, H), c.name, opacity)    # Media Offline (also exported)
            self.boxes[c.id] = QPolygonF(QRectF(0, 0, W, H))
            return
        if c.kind == "video":
            r = self._frame_readers.get(c.id) or self._reader(project, c)
            st = self.source_time(project, c, t)
            frame = r.frame_at(st)
            if frame is None:
                return
            if c.interp != "sampling" and c.hold < 0:
                frame = self._interpolated(project, c, st, frame)
            media = project.media.get(c.path)
            from . import video_format as vf
            if media and vf.enabled(project):
                ratio = vf.source_par(media)
                if ratio != 1:
                    frame = cv2.resize(frame, (max(1, round(frame.shape[1]*ratio)), frame.shape[0]))
            elif media and media.field_mode != "None" and len(frame) > 1:
                field = frame[int(media.field_mode == "Lower Field First")::2]
                frame = cv2.resize(field, (frame.shape[1], frame.shape[0]))
            if not is_identity(c.lumetri):
                frame = apply_lumetri(frame, c.lumetri)
            img = np_to_qimage(frame)
            fit = self._fit(project, c, img, W, H)
        elif c.kind == "image":
            frame = self._still_with_lumetri(c)
            if frame is None:
                return
            img = np_to_qimage(frame)
            fit = self._fit(project, c, img, W, H)
        elif c.kind == "color":          # masked / with effects: a full-frame layer through the normal path
            img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(_dipped(c.fill, mods))
            fit = 1.0
        elif c.kind == "nest":
            sub = self._nest(project, c)
            if sub is None or self._depth > 8:
                return
            boxes = self.boxes
            self._depth += 1
            # a nested sequence of another frame size is fitted (letterboxed), not stretched
            from .video_format import par
            k_fit = min(W / max(1, sub.width*float(par(sub))), H / max(1, sub.height))
            sw = max(2, int(round(sub.width * k_fit)))
            sh = max(2, int(round(sub.height * k_fit)))
            try:
                img, _ = self._render_raster(sub, c.src_time(t), max(2,round(sw*par(sub))), sh,
                                     transparent=True)
            finally:
                self._depth -= 1
                self.boxes = boxes
            fit = 1.0
        elif c.kind == "bars":           # synthetic items (synthetic.py): full-frame layers
            img = synthetic.bars_image(W, H)
            fit = 1.0
        elif c.kind == "leader":
            img = synthetic.leader_image(W, H, c.in_point + (t - c.start) * c.speed,
                                         float(c.synth.get("fps", project.fps)), c.synth)
            fit = 1.0
        else:  # text / shape
            img = graphics.layer(c, W, H, tk)
            if img is None:
                return
            fit = 1.0
        pad = 0
        if effects.active(c):
            k = (H / max(1, project.height)) / fit          # sequence px -> layer image px
            if c.kind in ("text", "shape"):
                pad = effects.blur_pad(c, tk, k)            # room for a blur to spread past tight bounds
            ready = (self._ahead_layer(c, frame, tk, k)
                     if c.kind == "video" and self.streaming and not self.export
                     and len(self._frame_readers) <= 2 else None)
            img = ready if ready is not None else apply_effects(img, c, tk, k, pad)
        if c.mask:
            img = apply_mask(img, c.mask_at(tk), pad)
        s = c.value("scale", tk) * mods.scale
        w, h = (img.width() - 2 * pad) * fit, (img.height() - 2 * pad) * fit
        pf = pad * fit
        pieces = [(None, 0.0, 0.0)]
        if mods.pieces is not None:
            if mods.pieces[0] == "bands":
                pieces = _band_pieces(mods.pieces[1], mods.pieces[2], W, H, mods.pieces[3])
            else:
                pieces = _split_pieces(mods.pieces[1], mods.pieces[2], W, H)
        for clip_r, pdx, pdy in pieces:
            p.save()
            if clip_r is not None:
                p.translate(pdx, pdy)
                p.setClipRect(clip_r)
            self._paint_layer(p, c, img, tk, W, H, w, h, pf, s, opacity, mods)
            p.restore()

    def _paint_layer(self, p, c, img, tk, W, H, w, h, pf, s, opacity, mods):
        p.save()
        if mods.wipe is not None:
            a, b = mods.wipe
            p.setClipRect(QRectF(a * W, 0, (b - a) * W, H),
                          Qt.ClipOperation.IntersectClip if p.hasClipping() else Qt.ClipOperation.ReplaceClip)
        p.translate(c.value("pos_x", tk) * W + mods.dx * W, c.value("pos_y", tk) * H + mods.dy * H)
        rot = c.value("rotation", tk)
        if abs(rot) > 1e-6:
            p.rotate(rot)
        p.scale(s, s)
        # the anchor point (in layer space) sits at Position; scale / rotation pivot around it
        target = QRectF(-c.value("anchor_x", tk) * w, -c.value("anchor_y", tk) * h, w, h)
        drawn = target.adjusted(-pf, -pf, pf, pf)
        p.setOpacity(opacity)
        mode = BLEND_QT.get(c.blend)
        if mode is not None:
            p.setCompositionMode(mode)
        p.drawImage(drawn, img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if mods.overlay > 0.001:
            col = QColor(mods.overlay_color)
            col.setAlphaF(min(1.0, mods.overlay))
            if c.kind in ("video", "image", "nest", "bars", "leader"):
                p.fillRect(target, col)
        self.boxes[c.id] = p.transform().map(QPolygonF(target))
        p.restore()
