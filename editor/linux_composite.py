"""Shared Preview / Export fast path for opaque SDR sources on Linux."""
import json
import mmap
import os
from pathlib import Path
import select
import subprocess
import sys
import time

import cv2
import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPolygonF

from . import color, effects
from .model import media_missing

BLENDS = ("normal", "multiply", "screen", "darken", "lighten", "difference", "exclusion", "add")
TONES = {"brightness_contrast", "exposure", "gamma", "levels", "invert", "posterize", "solarize"}
RAMP = np.repeat(np.arange(256, dtype=np.uint8), 4).reshape(1, 256, 4)
RAMP[:, :, 3] = 255
LIMIT = 128 << 20


def curves(clip, tk, opacity):
    # Resolve keyframes with the same processors and byte rounding as raster.
    ramp = RAMP.copy()
    flags = 0
    if not color.is_identity(clip.lumetri):
        p = color.lumetri_params(clip.lumetri)
        if (p["lut"] or p["saturation"] != 100 or p["vibrance"] or p["vignette"]
                or color.selective_active(clip.lumetri) or color.hsl_active(p)):
            return None
        if clip.kind == "adjust" and opacity != 1:
            return None
        ramp = color.apply_lumetri(ramp, clip.lumetri)
        flags |= 8
    stack = effects.active(clip)
    blur = None
    if stack and stack[-1]["type"] == "gaussian_blur" and clip.kind != "adjust" and clip.blend == "normal":
        if stack[-1].get("mask"):
            return None
        blur = effects.resolved_params(clip, stack.pop(), tk)
    for effect in stack:
        kind = effect["type"]
        if effect.get("mask"):
            return None
        if kind in ("horizontal_flip", "vertical_flip") and clip.kind != "adjust":
            flags ^= 1 if kind == "horizontal_flip" else 2
        elif kind == "black_white":
            flags |= 12
        elif kind in TONES and not flags & 4:
            ramp = effects.PROCESS[kind](ramp, effects.resolved_params(clip, effect, tk), 1.)
            flags |= 8
        else:
            return None
    return ramp[:, :, :3].tobytes(), flags, blur


def plan(renderer, project, layers, t, w, h):
    rows, payload, boxes = [], [], {}
    for clip, mods in layers:
        if (mods.moved or mods.overlay or clip.mask or clip.track_matte
                or clip.kind not in ("video", "image", "adjust") or clip.blend not in BLENDS):
            return None
        tk = min(max(t, clip.start), clip.end-1e-4)
        opacity = min(1., max(0., clip.value("opacity", tk))) * mods.opacity
        if opacity <= .001:
            continue
        fx = curves(clip, tk, opacity)
        if fx is None:
            return None
        table, flags, blur = fx
        if clip.kind == "adjust":
            if flags:
                rows.append(((1, 1), (0, 0, w, h), -1, opacity, flags, None))
                payload.append(table)
            continue
        media = project.media.get(clip.path)
        if (not media or media.offline or media_missing(clip.path) or not clip.fit
                or clip.value("rotation", tk) or clip.interp != "sampling" or media.field_mode != "None"
                or media.video_format.get("color_transfer") in ("smpte2084", "arib-std-b67")):
            return None
        if clip.kind == "video":
            reader = renderer._frame_readers.get(clip.id)
            if reader is None:
                return None
            frame = reader.frame_at(renderer.source_time(project, clip, t))
        else:
            frame = renderer._image(clip.path)
        if frame is None or frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3:
            return None
        sh, sw = frame.shape[:2]
        fit = min(w/sw, h/sh) * clip.value("scale", tk)
        rw, rh = sw*fit, sh*fit
        x = clip.value("pos_x", tk)*w - clip.value("anchor_x", tk)*rw
        y = clip.value("pos_y", tk)*h - clip.value("anchor_y", tk)*rh
        rect = (x, y, rw, rh)
        # Preserve antialiased boundaries, and the area filter used by plain blits.
        if fit <= 0 or any(abs(v-round(v)) > .0001 for v in rect):
            return None
        if not rows and sw > w and renderer._plain_full(project, clip, mods, t):
            if flags or blur:
                return None
            frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
            sw, sh = w, h
            rect = (0, 0, w, h)
        kernel = None
        if blur:
            sigma = blur["blurriness"] * h / (2 * max(1, project.height) * min(w/sw, h/sh))
            if sigma > 6 or sw*sh > 4096*2160:
                return None
            if sigma >= .3:
                radius = (round(sigma*6+1) | 1) // 2
                weights = cv2.getGaussianKernel(2*radius+1, sigma)[radius:, 0].tolist()
                kernel = (weights, blur["dimensions"], bool(blur["repeat_edges"]))
        rows.append(((sw, sh), rect, BLENDS.index(clip.blend), opacity, flags, kernel))
        payload.extend((memoryview(np.ascontiguousarray(frame)).cast("B"), table))
        boxes[clip.id] = QPolygonF(QRectF(*rect))
    if not rows or (len(rows) == 1 and not any(rows[0][4:])):
        return None
    return rows, payload, boxes


class Worker:
    def __init__(self):
        fd = os.memfd_create("astrocut-frames")
        try:
            os.ftruncate(fd, LIMIT)
            self.buf = mmap.mmap(fd, LIMIT)
            script = Path(__file__).with_name("egl_worker.py")
            self.proc = subprocess.Popen([sys.executable, "-E", "-s", "-B", str(script), str(fd)],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=None if os.getenv("ASTROCUT_TEST_SOFTWARE_GL") else subprocess.DEVNULL,
                                         pass_fds=(fd,), bufsize=0)
        finally:
            os.close(fd)
        self.name = None
        self.started = time.monotonic()

    def response(self, timeout):
        deadline = time.monotonic() + timeout
        line = b""
        while not line.endswith(b"\n"):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.proc.stdout], [], [], remaining)[0]:
                raise TimeoutError("EGL timeout")
            part = os.read(self.proc.stdout.fileno(), 1024)
            if not part or len(line) + len(part) > 1024:
                raise RuntimeError("EGL worker stopped")
            line += part
        return line.strip()

    def draw(self, arr, rows, payload, export):
        if self.name is None:
            if not export and time.monotonic()-self.started < 4 and not select.select([self.proc.stdout], [], [], 0)[0]:
                return False
            self.name = json.loads(self.response(4 if export else .05))
        h, w = arr.shape[:2]
        header = json.dumps(((w, h), rows), allow_nan=False).encode()
        self.buf.seek(0)
        self.buf.write(header)
        for chunk in payload:
            self.buf.write(chunk)
        self.proc.stdin.write(f"{len(header)}\n".encode())
        timeout = 4 if export or os.getenv("ASTROCUT_TEST_SOFTWARE_GL") else .35
        if self.response(timeout) != b"OK":
            raise RuntimeError("EGL readback failed")
        arr[:] = np.ndarray(arr.shape, dtype=np.uint8, buffer=self.buf)
        return True

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=1)
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.buf.close()


def release(renderer):
    worker, renderer.egl = renderer.egl, None
    if worker:
        try:
            worker.close()
        except (OSError, subprocess.TimeoutExpired):
            pass


def render(renderer, project, layers, t, arr):
    if (renderer.egl_failed or not layers or len(layers) > 8 or project.settings.get("sdr709")
            or os.getenv("ASTROCUT_CPU_RUNNER") or arr.nbytes > 4096*2160*4):
        return False
    if len(layers) == 1 and not layers[0][0].effects and not layers[0][0].lumetri:
        return False
    if renderer.export:
        mode = renderer.egl_mode
    else:
        from .gpu_preview import preview_mode
        mode = preview_mode()
    if mode == "off" or (mode == "auto" and arr.nbytes < 640*360*4):
        return False
    try:
        h, w = arr.shape[:2]
        start = time.perf_counter()
        key = (w, h, tuple((c.id, c.blend, tuple(e["type"] for e in effects.active(c)),
                            bool(c.lumetri)) for c, _ in layers))
        if mode == "auto" and renderer.egl_cost.get(key) is False:
            return False
        task = plan(renderer, project, layers, t, w, h)
        if not task:
            return False
        rows, payload, boxes = task
        if sum(map(len, payload)) + 8192 > LIMIT:
            return False
        if not renderer.egl:
            renderer.egl = Worker()
        if not renderer.egl.draw(arr, rows, payload, renderer.export):
            return False
        if mode == "auto" and key not in renderer.egl_cost:
            # Exclude cold shader compilation. Compare a warm end-to-end frame
            # against raster on the same decoded inputs before committing to GL.
            if renderer.egl_trial != key:
                renderer.egl_trial = key
                return False
            renderer.egl_compare = key, time.perf_counter()-start, arr.copy(), time.perf_counter()
            return False
        renderer.boxes = boxes
        renderer.stats["egl"] = renderer.egl.name
        return True
    except Exception as error:
        renderer.egl_failed = str(error) or type(error).__name__
        release(renderer)
        return False


def compare(renderer, arr):
    key, gpu_time, reference, start = renderer.egl_compare
    renderer.egl_compare = None
    cpu_time = time.perf_counter() - start
    if len(renderer.egl_cost) >= 64:
        renderer.egl_cost.clear()
    error = cv2.norm(arr, reference, cv2.NORM_INF)
    renderer.egl_cost[key] = gpu_time < cpu_time and error <= 4
    renderer.stats["egl_trial"] = (gpu_time, cpu_time, error)
