"""D3D11 Program scopes. Transfer counters, plus a small image only for Lumetri."""
import ctypes as c
from functools import lru_cache
import time

import numpy as np

from .gpu_d3d11 import HR, P, U, check, compile_cs, method, ref, release


@lru_cache(maxsize=1)
def _code():
    from .gpu_color import TRANSFER
    return compile_cs(TRANSFER + b"""
    Texture2D<float4> picture : register(t0);
    RWStructuredBuffer<uint> result : register(u0);
    cbuffer Params : register(b0) {
        uint2 size; uint2 small;
        uint luma; uint parade; uint hist; uint vectorBase;
        uint thumb; uint hdr; uint2 pad;
    }
    [numthreads(16,16,1)]
    void main(uint3 tid:SV_DispatchThreadID) {
        if (any(tid.xy >= small)) return;
        // Cover the same source area as ScopesPanel's INTER_AREA reduction.
        float2 step = float2(size)/small;
        float2 lo = tid.xy*step, hi = min(float2(size), (tid.xy+1)*step);
        float3 sum = 0;
        [loop] for (int y=(int)lo.y;y<hi.y;++y) {
            [loop] for (int x=(int)lo.x;x<hi.x;++x) {
                float2 p = float2(x,y);
                float2 overlap = min(hi,p+1)-max(lo,p);
                sum += picture[int2(x,y)].rgb*overlap.x*overlap.y;
            }
        }
        // Scopes and the Lumetri thumbnail are SDR display references.
        float3 average=sum/(step.x*step.y);
        uint3 rgb = (uint3)clamp(round((hdr ? toSignal(average,0) : average)*255),0,255);
        uint column = tid.x*256;
        if (thumb) result[thumb+tid.y*small.x+tid.x] =
            rgb.b | (rgb.g<<8) | (rgb.r<<16) | 0xff000000;
        if (hist) {
            InterlockedAdd(result[hist+rgb.r],1);
            InterlockedAdd(result[hist+256+rgb.g],1);
            InterlockedAdd(result[hist+512+rgb.b],1);
        }
        if (parade) {
            InterlockedAdd(result[parade+column+rgb.r],1);
            InterlockedAdd(result[parade+92160+column+rgb.g],1);
            InterlockedAdd(result[parade+184320+column+rgb.b],1);
        }
        if (luma) {
            uint gray = (9798*rgb.r + 19235*rgb.g + 3735*rgb.b + 16384)>>15;
            InterlockedAdd(result[luma+column+gray],1);
        }
        if (vectorBase) {
            int y = (4899*rgb.r+9617*rgb.g+1868*rgb.b+8192)>>14;
            int cr = clamp(128+(((int(rgb.r)-y)*11682+8192)>>14),0,255);
            int cb = clamp(128+(((int(rgb.b)-y)*9241+8192)>>14),0,255);
            InterlockedAdd(result[vectorBase+(255-cr)*256+cb],1);
        }
    }
    """, "scopes")


class ScopeReader:
    """Single in-flight copy. Never wait for the driver to map a busy buffer."""
    def __init__(self, p, mode, thumb):
        self.presenter, self.mode, self.thumb = p, mode, thumb
        self.pending = False
        self.next_sample = 0.
        self.height = h = max(1, min(640, int(p.height*360/p.width)))
        lengths = (360*256, 3*360*256, 3*256, 256*256)
        n = 1  # zero means disabled
        self.offsets = []
        for i, length in enumerate(lengths):
            self.offsets.append(n if mode in (i, 4) else 0)
            if self.offsets[-1]:
                n += length
        self.image = n if thumb else 0
        self.count = n + (360*h if thumb else 0)
        # Own the views independently of the Mixer's allocation boundary.
        start = len(p.refs)
        try:
            code = _code()
            self.shader = p._make(method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None)
            buf = method(p.dev, 3, HR, P, P, P)
            self.params = p._make(buf, (U*6)(48, 0, 4, 0, 0, 0), None)
            p.update(self.params, 0, None, (U*12)(p.width, p.height, 360, h, *self.offsets, self.image, p.hdr), 0, 0)
            self.bins = p._make(buf, (U*6)(4*self.count, 0, 128, 0, 64, 4), None)
            self.out = p._make(method(p.dev, 8, HR, P, P, P), self.bins, None)
            self.stage = p._make(buf, (U*6)(4*self.count, 3, 0, 0x20000, 0, 0), None)
        except Exception:
            p.release_since(start)
            raise
        self.refs = p.refs[start:]
        del p.refs[start:]

    def close(self):
        while self.refs:
            release(self.refs.pop())

    def submit(self, view):
        p = self.presenter
        method(p.ctx, 51, None, P, P)(self.out, (U*4)())
        p.set_shader(self.shader, None, 0)
        p.set_params(0, 1, ref(self.params))
        p.bind(0, 1, ref(view))
        p.bind_out(0, 1, ref(self.out), None)
        p.dispatch(23, (self.height+15)//16, 1)
        p.bind_out(0, 1, (P*1)(), None)
        p.bind(0, 1, (P*1)())
        p.copy(self.stage, self.bins)
        self.pending = True

    def poll(self):
        if not self.pending:
            return None
        p = self.presenter
        data = (c.c_uint64*2)()
        hr = method(p.ctx, 14, HR, P, U, U, U, P)(self.stage, 0, 1, 0x100000, data)
        if hr & 0xffffffff == 0x887A000A:  # DXGI_ERROR_WAS_STILL_DRAWING
            return None
        check(hr)
        try:
            buf = np.frombuffer(c.string_at(data[0], self.count*4), np.uint32)
        finally:
            method(p.ctx, 15, None, P, U)(self.stage, 0)
        self.pending = False
        l, r, h, v = self.offsets
        counts = {}
        if l:
            counts[0] = buf[l:l+92160].reshape(360, 256).T[::-1]
        if r:
            counts[1] = buf[r:r+276480].reshape(3, 360, 256).transpose(0, 2, 1)[:, ::-1]
        if h:
            counts[2] = buf[h:h+768].reshape(3, 256)
        if v:
            counts[3] = buf[v:v+65536].reshape(256, 256)
        image = buf[self.image:].view(np.uint8).reshape(self.height, 360, 4) if self.image else None
        return counts, image

    def tick(self, view):
        result = self.poll()
        now = time.monotonic()
        if not self.pending and now >= self.next_sample:
            self.submit(view)
            self.next_sample = now + .12
        return result
