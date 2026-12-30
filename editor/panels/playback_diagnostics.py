"""Playback evidence. A build listing, a test result and actual use are distinct."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import os
import re
import subprocess
import threading
import time

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import ffmpeg_utils as fu, playback


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Format:
    codec: str
    profile: str
    depth: int
    width: int
    height: int
    version: str


def capabilities(key, table):
    # Never infer support for a second profile, resolution or backend version.
    return table.get(key, ("Unknown", "Unknown"))


def inspect_build(cancel):
    if os.getenv("ASTROCUT_CPU_RUNNER") == "1":
        return ("Software test", (), ())
    results = []
    for option in ("-version", "-hwaccels", "-encoders"):
        if cancel.is_set():
            raise InterruptedError
        with subprocess.Popen([fu.FFMPEG, "-hide_banner", option], creationflags=fu.NO_WINDOW,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            deadline = time.monotonic()+4
            try:
                while True:
                    if cancel.is_set():
                        raise InterruptedError
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    try:
                        data, _ = proc.communicate(timeout=.1)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    proc.kill()
            if proc.returncode:
                raise RuntimeError
            results.append(data.decode("utf8", "replace"))
    version = re.search(r"ffmpeg version ([A-Za-z0-9.+_-]+)", results[0])
    methods = tuple(name for name in ("d3d11va", "qsv", "cuda", "videotoolbox", "vaapi") if name in results[1])
    encoders = tuple(name for name in fu.HW_ENCODERS if name in results[2])
    return version[1] if version else "Unknown", methods, encoders


def rows(renderer, build=None, tests=None, media=None, table=None, gpu=None, recovery=None):
    streams = list(renderer.streams.values())
    readers = list(renderer.readers.values())
    if streams and renderer.streaming:
        observed = "Unconfirmed" if any(s.hw for s in streams) else "FFmpeg CPU"
        detail = "Hardware requested, decoder not verified" if observed == "Unconfirmed" else "Software stream"
        active = [s.device[0].upper() for s in streams if getattr(s, "device", None)
                  and s.hw and s.delivered and not s.failure]
        if active:
            observed = ", ".join(sorted(set(active))) if len(active) == len(streams) else "Mixed"
            detail = "Hardware decode and scale: " + ", ".join(sorted(set(active)))
        if any(getattr(s, "native", None) is not None for s in streams):
            observed = "PyAV CPU" if all(getattr(s, "native", None) is not None for s in streams) else "Mixed"
            detail = "Continuing from paused AVC reader. Other streams may use FFmpeg."
        elif any(getattr(s, "prefer_cpu", False) for s in streams) and observed == "FFmpeg CPU":
            detail = "Software H.264 playback for faster starts"
    elif any(getattr(r, "hw", False) for r in readers):
        observed, detail = "OpenCV hardware", "Accelerated reader opened and decoded"
    elif any(getattr(r, "avc", False) for r in readers):
        observed, detail = "PyAV CPU", "Frame-accurate AVC preview"
    elif any(hasattr(r, "cap") for r in readers):
        observed, detail = "OpenCV CPU", "Software seek or fallback"
    else:
        observed, detail = "Unknown", "No active decoder evidence"
    reasons = sorted({getattr(s, "failure", "") or getattr(s, "fallback", "")
                      for s in streams + readers} - {""})
    if reasons:
        detail += " · " + ", ".join(reasons)
    key = None
    if media is not None and build:
        fmt = media.video_format
        depth = str(fmt.get("bits_per_raw_sample") or "")
        key = Format(media.vcodec, str(fmt.get("profile", "")), int(depth) if depth.isdecimal() else 0,
                     media.width, media.height, build[0])
    decoded, encoded = capabilities(key, table or {})
    checked = fu._ENCODERS if tests is None else tests
    encoding = "Not checked"
    if build is not None:
        detail += " · Build: " + (", ".join(build[1]) or "no known methods")
        encoding = "Listed: " + (", ".join(build[2]) or "none")
    if checked is not None:
        encoding += " · Tested OK: " + (", ".join(e for e in checked if e in fu.HW_ENCODERS) or "none")
    if key is not None:
        detail += f" · Format test: {decoded}"
        encoding += f" · Format test: {encoded}"
    encoder, when = fu.last_video_encoder
    if encoder not in (*fu.HW_ENCODERS, "libx264", "libx265", "prores_ks"):
        encoder, when = "Unknown", ""
    image = ("Image Processing", "Software", "CPU", "OpenCV and Qt raster")
    if getattr(renderer, "stats", {}).get("egl"):
        image = ("Image Processing", "GPU Preview", "OpenGL", renderer.stats["egl"])
    elif getattr(renderer, "egl_failed", ""):
        image = ("Image Processing", "Software", "CPU", renderer.egl_failed)
    if gpu is not None and gpu.frames and not gpu.reason:
        observed = "D3D11VA"
        count = len(gpu.streams)
        suffix = "" if count == 1 else "s"
        detail = f"{count} active decoder{suffix} · {len(gpu.parked)} parked · {gpu.prefetched} preloaded"
        native = getattr(gpu, "native", None)
        if native:
            detail += (f" · 1 shared device · {native.opens} opens · {native.rebinds} source changes"
                       f" · {native.evictions} evictions · {native.size[0]}×{native.size[1]}"
                       f" · {native.local_ratio:.0%} of local budget · {native.power_changes} power changes")
        if gpu.adapter:
            detail = gpu.adapter + " · " + detail
        route = "reused" if gpu.reused else "primed" if gpu.primed else "cold"
        stats = renderer.stats
        overlays = stats.get("overlays", 0)
        total = count + overlays
        details = (f"{total} layer{'s' if total != 1 else ''} · {gpu.frames} frames · {route}"
                   f" · last CPU submission {gpu.last_ms:.2f} ms")
        if overlays:
            details += f" · {overlays} graphics"
        if stats.get("pool"):
            hits, misses, used = stats["pool"]
            details += (f" · base pool {hits} hits / {misses} allocations"
                        f" · cached inputs {used/1048576:.1f} MiB")
        details += " · " + getattr(gpu, "display_mode", "SDR")
        if gpu.scopes and gpu.scopes.mode >= 0:
            details += " · GPU scopes"
        image = ("Image Processing", "GPU Preview", "D3D11", details)
    elif recovery is None and renderer.streaming and getattr(renderer, "stats", {}).get("gpu"):
        observed = "D3D11VA"
        detail = renderer.stats.get("adapter") or "Last presented GPU frame"
        image = ("Image Processing", "GPU Preview", "D3D11", f"{renderer.stats['layers']} layers")
    if recovery is not None and recovery.last_reason:
        why = f"Last fallback at {recovery.last_time:.3f} s · {recovery.last_reason}"
        counts = ", ".join(f"{reason} ({n})" for reason, n in recovery.reasons.most_common(3))
        why += f" · Top fallbacks: {counts}"
        if recovery.pending:
            why += " · preparing GPU"
        elif recovery.failures >= 2:
            why += " · retry on next Play"
        image = (image[0], "GPU Preview", image[2], f"{image[3]} · {why} · returns {recovery.returns}")
    return [("Decode", "Auto" if playback.hw_enabled() else "Software", observed, detail),
            image,
            ("Encode", "Per export", encoder, encoding + (" · Last encode " + when if when else ""))]


class Diagnostics(QDialog):
    def __init__(self, parent, probe=inspect_build):
        super().__init__(parent)
        self.setWindowTitle("Playback Diagnostics")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(780, 305)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Preview readers and last completed video encode"))
        self.table = QTableWidget(3, 4)
        self.table.setHorizontalHeaderLabels(["Stage", "Selection", "Observed", "Evidence"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self.status = QLabel("Build not checked")
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.check = QPushButton("Check FFmpeg Build")
        self.check.clicked.connect(self.toggle)
        bar.addWidget(self.check)
        bar.addStretch()
        copy = QPushButton("Copy Diagnostics")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.summary()))
        bar.addWidget(copy)
        button = QPushButton("Close")
        button.clicked.connect(self.close)
        bar.addWidget(button)
        self.probe = probe
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.poll)
        self.future = None
        self.build = None
        self.live = QTimer(self)
        self.live.setInterval(500)
        self.live.timeout.connect(self.refresh)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.live.start()

    def hideEvent(self, event):
        self.live.stop()
        super().hideEvent(event)

    def refresh(self):
        parent = self.parent()
        project, t = parent.s.project, parent.s.playhead
        media = next((project.media.get(c.path) for c in project.clips if c.kind == "video"
                      and c.start <= t < c.end and c.enabled), None)
        self.data = rows(parent.renderer, self.build, media=media,
                         table=getattr(parent.renderer, "tested_formats", {}),
                         gpu=parent.gpu_preview, recovery=parent._gpu_recovery)
        if getattr(getattr(parent, "live", None), "_shared", False):
            stage, selection, observed, detail = self.data[1]
            self.data[1] = (stage, selection, observed, detail + " · WASAPI 48 kHz stereo")
        waves = getattr(getattr(parent, "timeline", None), "wave_cache", None)
        if waves:
            stage, selection, observed, detail = self.data[1]
            status = ("CPU fallback" if waves.stopped.is_set() else
                      f"D3D11 {waves.renders} built / {waves.hits} hits" if waves.renders else "preparing")
            self.data[1] = (stage, selection, observed, detail + " | Timeline waveforms: " + status)
        gaps = getattr(parent, "frame_gaps", None)
        if gaps and gaps.worst:
            stage, selection, observed, detail = self.data[1]
            self.data[1] = (stage, selection, observed, detail + " · " + gaps.summary())
        for i, row in enumerate(self.data):
            for j, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(i, j, item)
        self.table.resizeRowsToContents()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.table.resizeRowsToContents()

    def summary(self):
        return "\n".join([self.status.text(), *(" | ".join(r) for r in self.data)])

    def toggle(self):
        if self.future is not None:
            self.cancel()
            return
        self.cancelled = threading.Event()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="build-info")
        self.future = pool.submit(self.probe, self.cancelled)
        pool.shutdown(wait=False)
        self.until = time.monotonic()+14
        self.status.setText("Reading FFmpeg build…")
        self.check.setText("Cancel")
        self.timer.start()

    def cancel(self, reason="Cancelled"):
        self.timer.stop()
        if self.future is not None:
            self.cancelled.set()
            self.future.cancel()
            self.future = None
        self.status.setText(reason)
        self.check.setText("Check FFmpeg Build")

    def poll(self):
        if self.future is None:
            return
        if time.monotonic() > self.until:
            self.cancel("Check timed out")
        elif self.future.done():
            try:
                self.build = self.future.result()
                self.cancel("FFmpeg " + self.build[0] + " · " + timestamp())
            except TimeoutError:
                self.cancel("Check timed out")
            except Exception:
                self.cancel("Build unavailable")
            self.refresh()

    def done(self, code):
        self.cancel()
        super().done(code)


def show(parent):
    # Let the editor keep keyboard and transport control during inspection.
    for dialog in parent.findChildren(Diagnostics):
        if dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return dialog
    dialog = Diagnostics(parent)
    dialog.show()
    return dialog
