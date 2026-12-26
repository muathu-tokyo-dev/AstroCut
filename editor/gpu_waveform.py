"""GPU timeline waveforms. One serial D3D11 worker, no decoder or UI device sharing."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
import logging
from threading import Event

import numpy as np
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QImage

from .gpu_d3d11 import HR, P, U, ComputeDevice, check, compile_cs, method, ref

log = logging.getLogger(__name__)
WAVE_CS = b"""
StructuredBuffer<uint> data : register(t0);
RWTexture2D<float4> waveform : register(u0);
float heightAt(uint column, uint w) {
    uint lo=data[2+column], hi=max(lo+1,data[3+column]);
    float peak=0;
    [loop] for (uint j=lo;j<hi;j++) peak=max(peak,asfloat(data[w+3+j]));
    float floorDB=asfloat(data[1]);
    return saturate(1+20*log10(max(0.000001,peak*asfloat(data[0])))/floorDB);
}
[numthreads(64,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    uint w,h;
    waveform.GetDimensions(w,h);
    if (id.x>=w) return;
    // Sample at the pixel centre between the same two path vertices as Qt.
    float amp=0;
    if (id.x+1<w) amp=(heightAt(id.x,w)+heightAt(id.x+1,w))*0.5*(h*0.5-1);
    int top=(int)round(h*0.5-amp), bottom=(int)round(h*0.5+amp);
    for (int y=0;y<(int)h;y++) {
        bool paint=(y>=top && y<bottom) || y==(int)(h/2);
        // BGRA memory for Qt ARGB32 premultiplied, opaque green or transparent.
        waveform[uint2(id.x,y)] = paint ? float4(56,86,21,255)/255.0 : 0;
    }
}
"""


class WaveDevice(ComputeDevice):
    def __init__(self):
        super().__init__(compile_cs(WAVE_CS, "waveform"))

    def raster(self, wave, width, height, offset, step, volume, floor_db):
        # Compute exact double-precision source boundaries. Transfer only
        # the visible peak range and read back just this small UI bitmap.
        edges = np.floor(offset+np.arange(width+1, dtype=np.float64)*step)
        edges = np.clip(edges, 0, len(wave)).astype(np.int64)
        edges[:-1] = np.minimum(edges[:-1], len(wave)-1)
        lo, hi = int(edges[0]), int(max(edges[-1], edges[-2]+1))
        if hi-lo > 4*1024*1024:
            raise ValueError("Wave range too large")
        words = np.empty(width+3+hi-lo, np.uint32)
        words[:2].view(np.float32)[:] = volume, floor_db
        words[2:width+3] = edges-lo
        words[width+3:].view(np.float32)[:] = wave[lo:hi]
        dev, ctx = self.dev, self.ctx
        mark = len(self.refs)
        try:
            initial = (c.c_uint64*2)(words.ctypes.data, 0)
            source = self._make(method(dev, 3, HR, P, P, P), (U*6)(words.nbytes, 1, 8, 0, 64, 4), initial)
            view = self._make(method(dev, 7, HR, P, P, P), source, None)
            texture = method(dev, 5, HR, P, P, P)
            desc = (U*11)(width, height, 1, 1, 28, 1, 0, 0, 128, 0, 0)
            out = self._make(texture, desc, None)
            target = self._make(method(dev, 8, HR, P, P, P), out, None)
            desc[7:10] = 3, 0, 0x20000
            stage = self._make(texture, desc, None)
            method(ctx, 67, None, U, U, P)(0, 1, ref(view))
            method(ctx, 68, None, U, U, P, P)(0, 1, ref(target), None)
            method(ctx, 41, None, U, U, U)((width+63)//64, 1, 1)
            method(ctx, 68, None, U, U, P, P)(0, 1, (P*1)(), None)
            method(ctx, 67, None, U, U, P)(0, 1, (P*1)())
            method(ctx, 47, None, P, P)(stage, out)
            mapped = (c.c_uint64*2)()
            check(method(ctx, 14, HR, P, U, U, U, P)(stage, 0, 1, 0, mapped))
            try:
                pitch = mapped[1] & 0xffffffff
                if pitch < width*4:
                    raise ValueError("Invalid waveform row pitch")
                pixels = c.string_at(mapped[0], pitch*height)
                return QImage(pixels, width, height, pitch, QImage.Format.Format_ARGB32_Premultiplied).copy()
            finally:
                method(ctx, 15, None, P, U)(stage, 0)
        finally:
            self.release_since(mark)


class WaveCache(QObject):
    """Paint last completed matching bitmap or use the normal path on a miss."""
    completed = pyqtSignal(object, object, object)
    limit = 16*1024*1024

    def __init__(self, canvas):
        super().__init__(canvas)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wave-gpu")
        self.pending = set()
        self.images = OrderedDict()
        self.used = self.hits = self.renders = 0
        self.device = None
        self.stopped = Event()
        self.completed.connect(self._store, Qt.ConnectionType.QueuedConnection)
        canvas.destroyed.connect(self.close)

    def image(self, wave, width, height, offset, step, volume, floor_db):
        if (self.stopped.is_set() or wave.nbytes+width*height*4 > self.limit
                or not (32 <= width <= 8192 and 6 <= height <= 256 and step > 0 and len(wave))):
            return None
        key = (id(wave), width, height, offset, step, volume, floor_db)
        cached = self.images.get(key)
        if cached:
            self.images.move_to_end(key)
            self.hits += 1
            return cached[1]
        if key not in self.pending and len(self.pending) < 8:
            self.pending.add(key)
            self.pool.submit(self._build, key, wave)
        return None

    def _build(self, key, wave):
        if self.stopped.is_set():
            return
        try:
            if self.device is None:
                self.device = WaveDevice()
            image = self.device.raster(wave, *key[1:])
            if image.isNull():
                raise ValueError("Missing waveform")
        except Exception:
            log.debug("GPU waveform unavailable", exc_info=True)
            image = None
        if not self.stopped.is_set():
            try:
                self.completed.emit(key, wave, image)
            except RuntimeError:
                pass  # Canvas destroyed while copying the bitmap.

    def _store(self, key, wave, image):
        if self.stopped.is_set():
            return
        self.pending.discard(key)
        if image is None:
            self.close()
            return
        self.renders += 1
        cost = image.sizeInBytes()+wave.nbytes
        if cost > self.limit:
            return
        while self.images and (self.used+cost > self.limit or len(self.images) >= 64):
            self.used -= self.images.popitem(last=False)[1][2]
        # Retain the source to prevent id reuse after project changes.
        self.images[key] = wave, image, cost
        self.used += cost
        # The miss was already painted by Qt. Avoid a repaint feedback loop
        # when the visible clips exceed the cache budget.

    def _release(self):
        if self.device:
            self.device.close()
            self.device = None

    def close(self):
        if not self.stopped.is_set():
            self.stopped.set()
            self.images.clear()
            self.used = 0
            self.pending.clear()
            self.pool.submit(self._release)
            self.pool.shutdown(wait=False)
