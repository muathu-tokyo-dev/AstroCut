"""Reproducible headless export through the application's normal ExportJob."""
import ctypes as c
import json
import os
from pathlib import Path
import time

from PyQt6.QtCore import QEventLoop

from . import ffmpeg_utils as fu
from .gpu_d3d11 import P, ref, residency
from .model import Project
from .panels.export import ExportJob


def memory(device):
    """Current process working set and per-adapter DXGI residency in bytes."""
    stats = {}
    fields = (c.c_size_t * 10)()
    kernel = c.WinDLL("kernel32", winmode=0x800)
    fields[0] = c.sizeof(fields)
    # PROCESS_MEMORY_COUNTERS_EX starts with two DWORDs then nine SIZE_Ts.
    if kernel.K32GetProcessMemoryInfo(P(-1), ref(fields), c.sizeof(fields)):
        stats.update(working_set=fields[2], private=fields[9])
    stats.update(residency(device))
    return stats


def run(args):
    """--benchmark-export PROJECT NEW_DIRECTORY [auto|on|off] [ENCODER] [sdr|main10|pq|hlg]."""
    if (len(args) not in (2, 3, 4, 5) or os.getenv("QT_QPA_PLATFORM") != "offscreen"
            or not os.getenv("ASTROCUT_SETTINGS", "").lower().endswith(".ini")
            or os.getenv("ASTROCUT_CPU_RUNNER")):
        return 2
    source, root = map(Path, args[:2])
    mode = args[2] if len(args) > 2 else "auto"
    if mode not in ("auto", "on", "off") or source.suffix.lower() != ".hcproj":
        return 2
    root.mkdir(exist_ok=False)
    report = root/"result.json"
    try:
        pr = Project.load(str(source.resolve()))
        hardware = [name for name in fu.available_encoders() if name.startswith(("h264_", "hevc_"))]
        hw = args[3] if len(args) >= 4 else next(iter(hardware), "")
        signal = args[4] if len(args) == 5 else "sdr"
        hevc = hw.startswith("hevc_")
        if signal != "sdr" and (not hevc or signal not in ("main10", "pq", "hlg")):
            raise ValueError("Main10 output requires HEVC.")
        if hw not in hardware or not (0 < pr.duration() <= 1800.001):
            raise ValueError("A working hardware encoder and up to 30 minutes of media are required.")
        dest = root.resolve()/"benchmark.mp4"
        settings = dict(out=str(dest), range=(0., pr.duration()), size=(pr.width, pr.height),
                        fps=pr.rate, format="mp4_hevc" if hevc else "mp4_h264", video=True, audio=True, captions="none",
                        encoder_mode="auto", profile="main" if hevc else "High", rate=("vbr1", 10., 12.),
                        hw=hw, gpu_mode=mode, gpu_export=mode == "on")
        if signal != "sdr":
            settings.update(bit_depth=10, pix_fmt="p010le", profile="main10",
                            hdr={"main10": 0, "pq": 16, "hlg": 18}[signal])
        job = ExportJob(pr.to_dict(), settings)
        loop = QEventLoop()
        results = []
        job.done.connect(lambda ok, text: (results.append((ok, text)), loop.quit()))
        with (root/"samples.jsonl").open("x", encoding="utf8") as log:
            def sample(device, frame):
                data = memory(device)
                data.update(frame=frame, elapsed=time.perf_counter()-start)
                log.write(json.dumps(data)+"\n")
                log.flush()

            job.gpu_sample = sample
            start = time.perf_counter()
            job.start()
            loop.exec()
            job.wait()
        payload = dict(result=results, settings=settings, attempts=job.attempts, timings=job.timings)
        report.write_text(json.dumps(payload, indent=2), encoding="utf8")
        return 0 if results and results[0][0] else 1
    except Exception as exc:
        report.write_text(json.dumps(dict(error=str(exc))), encoding="utf8")
        return 1
