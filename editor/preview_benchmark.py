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


def run(args):
    if (len(args) != 4 or os.getenv("QT_QPA_PLATFORM") != "offscreen"
            or not os.getenv("ASTROCUT_SETTINGS", "").lower().endswith(".ini")
            or os.getenv("ASTROCUT_CPU_RUNNER")):
        return 2
    path, dest, level, frames = args
    root = Path(dest)
    root.mkdir(exist_ok=False)
    try:
        pr = Project.load(str(Path(path).resolve()))
        count = int(frames)
        w, h = pr.width, pr.height
        if (level not in ("native", "fit") or not 2 <= count <= min(1800, round(pr.duration()*pr.clock.fps))
                or not 2 <= w <= 4096 or not 2 <= h <= 4096 or w*h > 4096*2160):
            raise ValueError("Unsupported size or duration")
        ratio = min(1., 960/max(w, h)) if level == "fit" else 1.
        result = measure(pr, tuple(max(2, int(x*ratio)//2*2) for x in (w, h)), count)
    except Exception as exc:
        result = dict(error=str(exc))
    (root/"result.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return int("error" in result)
