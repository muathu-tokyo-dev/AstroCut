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


def rows(renderer, build=None, tests=None, media=None, table=None):
    streams = list(renderer.streams.values())
    readers = list(renderer.readers.values())
    if streams and renderer.streaming:
        observed = "Unconfirmed" if any(s.hw for s in streams) else "FFmpeg CPU"
        detail = "Hardware requested, decoder not verified" if observed == "Unconfirmed" else "Software stream"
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
    return [("Decode", "Auto" if playback.hw_enabled() else "Software", observed, detail),
            ("Image Processing", "Software", "CPU", "OpenCV and Qt raster"),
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
        self.refresh()

    def refresh(self):
        parent = self.parent()
        project, t = parent.s.project, parent.s.playhead
        media = next((project.media.get(c.path) for c in project.clips if c.kind == "video"
                      and c.start <= t < c.end and c.enabled), None)
        self.data = rows(parent.renderer, self.build, media=media,
                         table=getattr(parent.renderer, "tested_formats", {}))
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
    dialog = Diagnostics(parent)
    dialog.open()
    return dialog
