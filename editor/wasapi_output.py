"""Shared 48 kHz stereo playback. Render service and writes stay on the UI thread."""
import ctypes as c
from concurrent.futures import Future, InvalidStateError
import threading
import time
from uuid import UUID

import numpy as np

from .gpu_d3d11 import HR, P, U, check, method, ref, release


class OutputPrime:
    """Prepare an idle endpoint, never a stream writer, on a private STA."""

    def __init__(self, identifier, seconds):
        self.identifier = identifier
        self.future = Future()
        self.seconds = seconds
        self.elapsed = None
        threading.Thread(target=self._prepare, daemon=True, name="audio-prime").start()

    def _prepare(self):
        start = time.perf_counter()
        output = None
        client = None
        try:
            output = SharedOutput(self.identifier, self.seconds, prepare=True)
            # Only transfer an agile IAudioClient. Leave the enumerator,
            # endpoint and COM apartment on their creating thread.
            client = output.objects.pop()
        except (OSError, ValueError):
            pass
        finally:
            self.elapsed = time.perf_counter()-start
            try:
                self.future.set_result(client)
            except InvalidStateError:  # expired while the driver was opening
                if client:
                    release(client)
            if output:
                output.close()

    def take(self):
        client = self.future.result(timeout=1.5)
        self.future = None
        return client

    def close(self):
        if self.future and not self.future.cancel():
            client = self.take()
            if client:
                release(client)


class SharedOutput:
    """Fill the first endpoint buffer before Start. Never acquire a capture device."""
    def __init__(self, identifier, seconds, *, prepare=False, primed=None):
        self.identifier = identifier
        self.objects = []
        self.started = self.initialized = False
        self.volume = 1.
        try:
            self._open(identifier, seconds, prepare, primed)
        except Exception:
            self.close()
            raise

    def _open(self, identifier, seconds, prepare, primed):
        if not identifier.startswith(b"{0.0.0."):
            raise ValueError("Unknown output endpoint")
        ole = c.windll.ole32
        hr = ole.CoInitializeEx(None, 2)
        if hr != -2147417850:  # RPC_E_CHANGED_MODE: thread already has a COM apartment
            check(hr)
            self.initialized = True

        if primed:
            client = primed.take()
            if client:
                self.objects.append(client)
                self._render_service(client)
                return

        def obtain(fn, *args):
            obj = P()
            check(fn(*args, ref(obj)))
            self.objects.append(obj)
            return obj

        enum = obtain(ole.CoCreateInstance, UUID("BCDE0395-E52F-467C-8E3D-C4579291692E").bytes_le,
                      None, 1, UUID("A95664D2-9614-4F35-A746-DE8DB63617E6").bytes_le)
        device = obtain(method(enum, 5, HR, c.c_wchar_p, P), identifier.decode("utf8"))
        client = obtain(method(device, 3, HR, P, U, P, P),
                        UUID("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2").bytes_le, 23, None)
        if prepare:
            agile = P()
            iid = UUID("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90").bytes_le  # IAgileObject
            check(method(client, 0, HR, P, P)(iid, ref(agile)))
            release(agile)
        fmt = P()
        check(method(client, 8, HR, P)(ref(fmt)))
        try:
            import struct
            tag, channels, rate, _, stride, bits, extra = struct.unpack("<HHIIHHH", c.string_at(fmt, 18))
            if tag == 0xfffe and extra >= 22:
                if c.string_at(fmt.value+24, 16) == UUID("00000003-0000-0010-8000-00AA00389B71").bytes_le:
                    tag = 3
            if (tag, channels, rate, stride, bits) != (3, 2, 48000, 8, 32):
                raise ValueError("Use Qt for format conversion")
            check(method(client, 3, HR, U, U, c.c_int64, c.c_int64, P, P)(
                0, 0, round(seconds*10000000), 0, fmt, None))
        finally:
            ole.CoTaskMemFree(fmt)
        if not prepare:
            self._render_service(client)

    def _render_service(self, client):
        capacity = U()
        check(method(client, 4, HR, P)(ref(capacity)))
        self.capacity = capacity.value
        render = P()
        check(method(client, 14, HR, P, P)(UUID("F294ACFC-3146-4483-A7BF-ADDCA7C260E2").bytes_le, ref(render)))
        self.objects.append(render)
        self._padding = method(client, 6, HR, P)
        self._start = method(client, 10, HR)
        self._stop = method(client, 11, HR)
        self._reset = method(client, 12, HR)
        self._get = method(render, 3, HR, U, P)
        self._release = method(render, 4, HR, U, U)

    def setVolume(self, volume):
        self.volume = max(0., min(1., volume))

    def start(self):
        return self

    def bufferSize(self):
        return self.capacity * 4

    def bytesFree(self):
        padding = U()
        check(self._padding(ref(padding)))
        return (self.capacity-padding.value)*4

    def write(self, data):
        # LiveMix uses interleaved signed 16-bit stereo. Keep volume local.
        if not data or len(data) % 4 or len(data) > self.bufferSize():
            raise ValueError("Expected whole stereo frames")
        samples = np.frombuffer(data, np.int16).astype(np.float32)
        samples *= self.volume/32768.
        count = len(data)//4
        dst = P()
        check(self._get(count, ref(dst)))
        c.memmove(dst, samples.ctypes.data, samples.nbytes)
        check(self._release(count, 0))
        if not self.started:
            check(self._start())
            self.started = True
        return len(data)

    def reset(self):
        if self.started:
            check(self._stop())
            self.started = False
        check(self._reset())

    def close(self):
        if self.started:
            self._stop()
            self.started = False
        while self.objects:
            release(self.objects.pop())
        if self.initialized:
            c.windll.ole32.CoUninitialize()
            self.initialized = False
