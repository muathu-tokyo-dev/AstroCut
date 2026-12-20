"""Bounded, latest-only video seeks. Only scalar media data crosses into the worker."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os

from PyQt6.QtCore import QTimer

from .render import CvReader


@dataclass(frozen=True)
class Target:
    key: str
    path: str
    fps: float
    seconds: float
    width: int
    stamp: tuple

    @classmethod
    def make(cls, key, path, fps, seconds, width):
        try:
            info = os.stat(path)
        except OSError:
            return None
        return cls(key, path, fps, seconds, width, (info.st_size, info.st_mtime_ns))


def decode(targets):
    result = {}
    for target in targets:
        reader = CvReader(target.path, target.fps, target.width)
        try:
            frame = reader.frame_at(target.seconds)
            if frame is None or reader.last_idx != int(target.seconds*reader.fps + .0001):
                raise IOError("No frame at the requested position")
            result[target.key] = frame
        finally:
            reader.close()
    return result


class LatestSeek:
    """One active request, one replacement. Poll on the GUI thread, never post back from a worker."""

    def __init__(self, owner):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="monitor-seek")
        self.timer = QTimer(owner)
        self.timer.setInterval(5)
        self.timer.timeout.connect(self.collect)
        self.serial = self.discarded = 0
        self.active = self.pending = None
        self.closed = False
        owner.destroyed.connect(self.close)

    def cancel(self):
        self.serial += 1
        self.pending = None

    def submit(self, targets, present):
        if self.closed:
            return
        self.serial += 1
        self.pending = self.serial, tuple(targets), present
        if not self.active:
            self._start()

    def _start(self):
        serial, targets, present = self.pending
        self.pending = None
        self.active = serial, self.pool.submit(decode, targets), present
        self.timer.start()

    def collect(self):
        if not self.active or not self.active[1].done():
            return
        serial, future, present = self.active
        self.active = None
        self.timer.stop()
        if self.pending:
            self._start()
        if serial != self.serial or self.closed:
            self.discarded += 1
            return
        try:
            frames = future.result()
        except Exception:
            frames = None  # the normal synchronous renderer handles unsupported files
        present(frames)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel()
        self.active = None
        self.timer.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
