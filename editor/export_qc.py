"""Read-only checks of a finished export against its queued settings."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
from fractions import Fraction

from PyQt6.QtCore import QThread, pyqtSignal

from . import ffmpeg_utils as fu


VIDEO = {"mp4_h264": "h264", "mp4_hevc": "hevc", "mov_prores": "prores", "gif": "gif"}
AUDIO = {"mp3": "mp3", "wav": "pcm_s16le", "mov_prores": "pcm_s16le"}


def inspect_streams(st, probe):
    """Rows: check, expected, measured, status. Never infer a stream from the extension."""
    rows = []
    fmt = st["format"]
    video = fmt in VIDEO and st.get("video", True) is not False
    audio = fmt in ("wav", "mp3") or (fmt != "gif" and st.get("audio", True))
    streams = [s for s in probe.get("streams", []) if not s.get("disposition", {}).get("attached_pic")]
    vs = [s for s in streams if s.get("codec_type") == "video"]
    sound = [s for s in streams if s.get("codec_type") == "audio"]
    fps = 15. if fmt == "gif" else float(st.get("fps") or 30)
    duration = st["range"][1] - st["range"][0]
    # One frame, allowing encoder padding and GIF's centisecond timestamps.
    tolerance = max(1 / fps if video else 0., .06 if audio else .001, .1 if fmt == "gif" else 0.)

    def duration_row(name, raw):
        try:
            actual = float(raw)
        except (ValueError, TypeError):
            actual = 0.
        ok = math.isfinite(actual) and actual > 0
        rows.append((name, f"{duration:.3f} s ± {tolerance:.3f}",
                     f"{actual:.3f} s" if ok else "Unavailable",
                     "Pass" if ok and abs(actual-duration) <= tolerance + .001 else "Fail"))

    def compare(name, expected, actual):
        rows.append((name, str(expected), str(actual), "Pass" if expected == actual else "Fail"))

    if st.get("use_proxies"):
        rows.append(("Export settings", "Proxy Review", "Original audio" if audio else "Video only", "Pass"))
    duration_row("Duration", probe.get("format", {}).get("duration"))
    for name, wanted, found in (("Video", video, vs), ("Audio", audio, sound)):
        compare(name + " streams", int(wanted), len(found))
        if wanted and found and found[0].get("duration") is not None:
            duration_row(name + " duration", found[0]["duration"])
    if video and vs:
        v = vs[0]
        compare("Video codec", VIDEO[fmt], v.get("codec_name", "Unknown"))
        w, h = st["size"]
        if fmt == "gif":
            h, w = int(h * min(w, 640) / w + .5), min(w, 640)
        compare("Frame size", f"{w} × {h}", f"{v.get('width')} × {v.get('height')}")
        try:
            rate = float(Fraction(v.get("avg_frame_rate", "0")))
        except (ValueError, ZeroDivisionError, TypeError):
            rate = 0.
        if fmt != "gif":  # GIF uses variable frame delays
            rows.append(("Frame rate", f"{fps:g} fps", f"{rate:.3f} fps" if rate else "Unavailable",
                         "Pass" if abs(rate-fps) < .01 else "Fail"))
    if audio and sound:
        a = sound[0]
        codec = AUDIO.get(fmt, "aac")
        if codec == "pcm_s16le" and int(st.get("bits", 16)) == 24:
            codec = "pcm_s24le"
        compare("Audio codec", codec, a.get("codec_name", "Unknown"))
        compare("Sample rate", f"{st.get('arate', 48000)} Hz", f"{a.get('sample_rate')} Hz")
        compare("Channels", int(st.get("channels") or 2), a.get("channels"))
    return rows, bool(sound and audio)


def loudness_rows(log, normalized):
    # Read the integrated measurement of the file, not the normalized output of a filter.
    summary = log.rsplit("Summary:", 1)[-1]
    integrated = re.search(r"I:\s*(-?[\d.]+|[+-]?inf)\s+LUFS", summary)
    peak = re.search(r"Peak:\s*(-?[\d.]+|[+-]?inf)\s+dBFS", summary)
    if not integrated or not peak:
        raise ValueError("No EBU R128 summary. Check the FFmpeg installation.")
    level, tp = float(integrated[1]), float(peak[1])
    goal = None if normalized is False or normalized is None else (-14.0 if normalized is True else float(normalized))
    target = f"{goal:g} ± 1 LUFS".replace("-", "−") if goal is not None else "Measured only"
    weak = level <= -70
    return [
        ("Integrated loudness", target, "Below gate / too short" if weak else f"{level:.1f} LUFS",
         "Warn" if weak or (goal is not None and abs(level - goal) > 1) else "Pass"),
        ("True peak", "Below 0 dBTP", "No signal" if tp == -math.inf else f"{tp:.1f} dBTP",
         "Warn" if tp >= 0 or tp == -math.inf else "Pass"),
    ]


class QualityCheck(QThread):
    progress = pyqtSignal(str)
    completed = pyqtSignal(list)

    def __init__(self, settings):
        super().__init__()
        self.st = settings.copy()
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def _read(self, cmd, timeout=None):
        start = time.monotonic()
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              stdin=subprocess.DEVNULL, creationflags=fu.NO_WINDOW) as process:
            while True:
                if self.cancelled or (timeout and time.monotonic() - start > timeout):
                    process.kill()
                    process.communicate()
                    if self.cancelled:
                        raise InterruptedError()
                    raise RuntimeError("File inspection timed out.")
                try:
                    out, err = process.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
            log = err.decode("utf-8", "replace")
            if process.returncode:
                raise RuntimeError(log.strip()[-350:] or "Could not decode the output.")
            return out, log

    def run(self):
        rows = []
        path = os.path.abspath(self.st["out"])
        stage = "File inspection"
        try:
            self.progress.emit("Checking output streams…")
            before = os.stat(path)
            out, _ = self._read([fu.FFPROBE, "-v", "error", "-show_streams", "-show_format",
                                 "-of", "json", path], timeout=30)
            rows, audio = inspect_streams(self.st, json.loads(out))
            if audio:
                stage = "Audio analysis"
                if self.st.get("channels") == 6:
                    from .surround import LABELS
                    _, peaks = self._read([fu.FFMPEG, "-hide_banner", "-nostats", "-xerror", "-i", path,
                                           "-map", "0:a:0", "-af", "astats=measure_overall=none",
                                           "-f", "null", "-"])
                    levels = re.findall(r"Peak level dB: (-?[\d.]+|-inf)", peaks)
                    if len(levels) != 6:
                        raise ValueError("Expected six channel peaks.")
                    for speaker, value in zip(LABELS, levels):
                        rows.append((speaker, "Sample peak below 0 dBFS", f"{float(value):.2f} dBFS",
                                     "Warn" if float(value) >= 0 else "Pass"))
                self.progress.emit("Measuring loudness…")
                _, log = self._read([fu.FFMPEG, "-hide_banner", "-nostats", "-xerror", "-i", path,
                                     "-map", "0:a:0", "-af", "ebur128=peak=true:framelog=verbose",
                                     "-f", "null", "-"])
                rows.extend(loudness_rows(log, self.st.get("loudnorm", False)))
            after = os.stat(path)
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise RuntimeError("File changed during inspection. Run QC again.")
        except InterruptedError:
            self.cancelled = True
        except Exception as exc:
            rows.append((stage, "Readable output", str(exc), "Fail"))
        self.completed.emit([] if self.cancelled else rows)
