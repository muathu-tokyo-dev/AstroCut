"""Bounded, latest-only video seeks. Only scalar media data crosses into the worker."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from threading import Event
from time import monotonic
import os

from PyQt6.QtCore import QAbstractEventDispatcher, QObject, QTimer, Qt, pyqtSignal

from . import frame_budget
from .render import CvReader
from .playback import hw_enabled


@dataclass(frozen=True)
class Target:
    key: str
    path: str
    fps: float
    seconds: float
    width: int | tuple[int, int]  # width cap, or exact inset raster at 100%
    stamp: tuple
    avc: bool = False
    proxy: bool = False

    @classmethod
    def make(cls, key, path, fps, seconds, width, *, avc=False, proxy=False):
        try:
            info = os.stat(path)
        except OSError:
            return None
        return cls(key, path, fps, seconds, width, (info.st_size, info.st_mtime_ns, info.st_ino), avc, proxy)


class _Slot:
    """One decoder per serial executor. Close only after its final operation."""
    reader = key = None
    CACHE = 12

    def __init__(self):
        # Preserve a small number of exact scrub images across file changes.
        # Count them against the existing process-wide decoded-frame budget.
        self.budget = frame_budget.shared
        self.cache = OrderedDict()
        self.owner = self.budget.register(self)
        self.extra = []
        self.grade = None
        self.grade_failed = False

    def lanes(self, count):
        # Preserve up to four readers across adjacent multi-layer requests.
        # All use the shared frame budget and the same serial worker.
        size = min(3, max(0, count-1))
        while len(self.extra) > size:
            self.extra.pop().clear()
        while len(self.extra) < size:
            self.extra.append(_Slot())
        return (self, *self.extra)

    @staticmethod
    def signature(target):
        return target.path, target.stamp, target.fps, target.width, target.avc, hw_enabled()

    def recent(self, target):
        index = int(target.seconds*target.fps+.0001)
        return self.budget.get(self, (self.signature(target), index)) if index >= 0 else None

    def cached(self, target):
        # Called exclusively between completed work and idle retirement.
        # Never open a file or advance a decoder from the UI thread.
        r = self.reader
        if r is None or self.key != self.signature(target):
            return self.recent(target)
        index = int(target.seconds*r.fps + .0001)
        if index < 0:
            return None
        frame = r.last if index == r.last_idx else r.budget.get(r, index)
        if frame is not None:
            r.last, r.last_idx = frame, index
        return frame

    def open(self, target):
        key = self.signature(target)
        if self.key != key:
            r = self.reader
            if (r is not None and r.last is not None and r.last_idx >= 0
                    and r.fps == self.key[2] and r.last.nbytes <= 2 << 20):
                self.budget.put(self, (self.key, r.last_idx), r.last)
            self._close_reader()
            self.reader = CvReader(target.path, target.fps, target.width, avc=target.avc)
            # The next drag target is unpredictable. Avoid converting 23 extra frames.
            self.reader.BACK_FILL = 0
            self.key = key
        return self.reader

    def clear(self):
        with self.budget.lock:
            self.budget.release(self.owner)
            self.cache.clear()
        if self.grade is not None:
            self.grade.close()
            self.grade = None
        self.lanes(1)
        self._close_reader()

    def _close_reader(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = self.key = None


class _Batch(tuple):
    """No QObject references. Cancellation is cooperative between sources."""
    def __new__(cls, targets, slot):
        batch = super().__new__(cls, targets)
        batch.slot = slot
        batch.cancelled = Event()
        return batch


class _Frames(dict):
    # Keep the master intact for an exact handoff if release wins the race.
    graded = None


def decode(targets):
    result = _Frames()
    slot = getattr(targets, "slot", None)
    incoming = getattr(targets, "incoming", None)
    if incoming is not None:
        slot.clear()
        slot.reader, slot.key = incoming, slot.signature(targets[0])
    lanes = slot.lanes(len(targets)) if slot else (None,)
    for i, target in enumerate(targets):
        slot = lanes[min(i, len(lanes)-1)]
        if slot and targets.cancelled.is_set():
            return {}
        if slot and incoming is None and slot.key != slot.signature(target):
            frame = slot.recent(target)
            if frame is not None:
                result[target.key] = frame
                continue
        reader = slot.open(target) if slot else CvReader(target.path, target.fps, target.width, avc=target.avc)
        try:
            if slot and reader.avc:
                reader.cap.allow_native = not target.proxy
                reader.cap.cancel = targets.cancelled
            frame = reader.frame_at(target.seconds)
            if frame is None or reader.last_idx != int(target.seconds*reader.fps + .0001):
                raise IOError("No frame at the requested position")
            result[target.key] = frame
        except Exception:
            if slot:
                slot.clear()
            raise
        finally:
            if reader.avc:
                reader.cap.cancel = None
                reader.cap.allow_native = False
            if not slot:
                reader.close()
    curve = getattr(targets, "curve", None)
    if (slot and len(targets) == 1 and curve and not slot.grade_failed
            and not targets.cancelled.is_set() and frame.ndim == 3 and frame.shape[2] == 3):
        try:
            if slot.grade is None:
                from .gpu_d3d11 import ScrubGrade
                slot.grade = ScrubGrade()
            result.graded = slot.grade.apply(frame, curve)
        except Exception:
            if slot.grade:
                slot.grade.close()
                slot.grade = None
            slot.grade_failed = True
    return result


class LatestSeek(QObject):
    """One active request, one replacement. Notify via a queued signal and publish on the GUI thread."""

    completed = pyqtSignal()

    def __init__(self, owner):
        super().__init__()
        self.completed.connect(self.collect, Qt.ConnectionType.QueuedConnection)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="monitor-seek")
        self.slot = _Slot()
        self.tail = None
        self.batch = None
        self.idle = QTimer(owner)
        self.idle.setSingleShot(True)
        self.idle.setInterval(1500)
        self.idle.timeout.connect(self._retire)
        # A direct seek hands its reader to the renderer before idle retirement.
        # Reclaim unused allocator pages separately, on the allocating worker.
        self.trim = QTimer(owner)
        self.trim.setSingleShot(True)
        self.trim.setInterval(2200)
        self.trim.timeout.connect(self._trim)
        self.timer = QTimer(owner)
        self.timer.setInterval(100)  # safety net if Qt delivery is delayed
        self.timer.timeout.connect(self.collect)
        self.serial = self.discarded = 0
        self.active = self.pending = None
        self._dispatcher = None
        self.closed = False
        owner.destroyed.connect(self.close)

    def take_avc(self, signature, st):
        """Transfer exclusive ownership on Play, before the idle timer fires."""
        if self.closed or self.active or self.pending or not self.idle.isActive():
            return None
        r = self.slot.reader
        if r is None or not r.avc or r.last is None:
            return None
        path, stamp, _, width, *_ = self.slot.key
        index = int(st*r.fps + 1e-6)
        if ((path, width, *stamp) != signature or r.last_idx != index or r.next_idx != index+1):
            return None
        self.idle.stop()
        self.slot.reader = self.slot.key = None
        if self.slot.grade is not None or self.slot.extra:
            self.tail = self.pool.submit(self.slot.clear)
        r.BACK_FILL = type(r).BACK_FILL
        r._signature = signature
        return r

    def _trim(self):
        if not self.closed and not self.active:
            from .avc_native import trim
            self.tail = self.pool.submit(trim)

    def _retire(self):
        if not self.closed and not self.active:
            self.tail = self.pool.submit(self.slot.clear)

    def cancel(self):
        if self.batch is not None:
            self.batch.cancelled.set()
        self.serial += 1
        self.pending = None

    def finish_drag(self, targets, present):
        """Replace only the presentation callback of an identical pending picture."""
        if (self.closed or not self.active or self.pending or self.active[0] != self.serial
                or self.batch is None or self.batch.cancelled.is_set()
                or tuple(targets) != self.batch):
            return False
        self.active = self.serial, self.active[1], present
        if len(targets) == 1 and targets[0].avc and not targets[0].proxy:
            self._watch_dispatch()
        return True

    def submit(self, targets, present, *, detach=None, curve=None):
        if self.closed:
            return
        targets = tuple(targets)
        available = (self.idle.isActive() and self.active is None and len(targets) == 1
                     and not curve)
        self.idle.stop()
        self.cancel()
        if available:
            target, = targets
            frame = self.slot.cached(target)
            if frame is not None:
                # Already on the owner thread with no in-flight request.
                # The monitor still validates its live target before drawing.
                self.idle.start()
                present({target.key: frame})
                return
        self.pending = self.serial, targets, present, detach, curve
        if not self.active:
            self._start()

    def _start(self):
        serial, targets, present, detach, curve = self.pending
        self.pending = None
        self.batch = _Batch(targets, self.slot)
        self.batch.curve = curve
        # Move the idle UI decoder only when this request actually starts.
        # A superseded pending request never takes ownership of a reader.
        if detach:
            self.batch.incoming = detach(targets[0])
        self.tail = self.pool.submit(decode, self.batch)
        self.active = serial, self.tail, present
        self.timer.start()
        self.trim.stop()
        if detach and not targets[0].proxy:
            self._watch_dispatch()
        self.tail.add_done_callback(self._notify)

    def _watch_dispatch(self):
        if self._dispatcher is None:
            self._dispatcher = QAbstractEventDispatcher.instance()
            self._last_wake = monotonic()
            self._dispatcher.awake.connect(self._yield_busy)

    def _yield_busy(self):
        # An idle Qt loop already sleeps. Only yield on back-to-back
        # dispatches during a master seek, once per event batch.
        now = monotonic()
        gap = now - self._last_wake
        if (gap < .00025 and self.active and self.active[0] == self.serial
                and not self.active[1].done()):
            wait((self.active[1],), timeout=.003)
        self._last_wake = monotonic()

    def _stop_yield(self):
        if self._dispatcher is not None:
            self._dispatcher.awake.disconnect(self._yield_busy)
            self._dispatcher = None

    def _notify(self, _):
        if not self.closed:
            self.completed.emit()

    def collect(self):
        if not self.active or not self.active[1].done():
            return
        self._stop_yield()
        serial, future, present = self.active
        self.active = None
        self.timer.stop()
        self.batch = None
        self.trim.start()
        if self.pending:
            self._start()
        else:
            self.idle.start()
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
        self._stop_yield()
        self.closed = True
        self.cancel()
        self.active = None
        self.timer.stop()
        self.trim.stop()
        self.idle.stop()
        # QObject destruction can run after the interpreter has stopped accepting
        # executor submissions. Retire after the last operation without starting
        # a thread or capturing the widget in a callback.
        if self.tail is not None:
            self.tail.add_done_callback(lambda _, slot=self.slot: slot.clear())
            self.tail = None
        self.pool.shutdown(wait=False)
