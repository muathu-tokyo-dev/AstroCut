"""Windows Advanced Color presentation of linear BT.2020 Program frames."""
import ctypes as c
from functools import lru_cache
import time
from uuid import UUID

from .gpu_d3d11 import HR, P, U, RGBA, check, compile_cs, method, ref, release

OUTPUT6 = UUID("068346e8-aaec-4b84-add7-137f513f77a1").bytes_le
CHAIN3 = UUID("94d99bdb-f1f8-4ab0-b236-7da0170edab1").bytes_le
SCRGB, HDR10 = 1, 12  # DXGI_COLOR_SPACE_RGB_FULL_G10_NONE_P709, G2084_NONE_P2020


class OutputDesc(c.Structure):
    _fields_ = [("name", c.c_wchar*32), ("rect", c.c_int*4), ("attached", U),
                ("rotation", U), ("monitor", P), ("bits", U), ("space", U),
                ("primaries", c.c_float*8), ("min_nits", c.c_float),
                ("peak_nits", c.c_float), ("full_frame_nits", c.c_float)]


def hdr_enabled(chain):
    """Query the actual containing monitor. A capable adapter alone is insufficient."""
    output, advanced = P(), P()
    try:
        check(method(chain, 15, HR, P)(ref(output)))
        check(method(output, 0, HR, P, P)(OUTPUT6, ref(advanced)))
        desc = OutputDesc()
        check(method(advanced, 27, HR, P)(ref(desc)))
        return bool(desc.attached and desc.space == HDR10)
    except OSError:
        return False
    finally:
        for obj in (advanced, output):
            if obj:
                release(obj)


def enable_scrgb(chain):
    # FP16 flip chains default to linear scRGB. Explicitly verify support
    # before presenting anything brighter than SDR reference white.
    advanced = P()
    try:
        check(method(chain, 0, HR, P, P)(CHAIN3, ref(advanced)))
        supported = U()
        check(method(advanced, 37, HR, U, P)(SCRGB, ref(supported)))
        if supported.value & 1:
            check(method(advanced, 38, HR, U)(SCRGB))
            return True
    except OSError:
        pass
    finally:
        if advanced:
            release(advanced)
    return False


@lru_cache(maxsize=1)
def display_code():
    from .gpu_color import TRANSFER
    return compile_cs(TRANSFER + b"""
    Texture2D<float4> src : register(t0);
    RWTexture2D<float4> dst : register(u0);
    cbuffer Mode : register(b0) { uint hdr; uint floating; uint wide; uint pad; };
    [numthreads(16,16,1)]
    void main(uint3 id : SV_DispatchThreadID) {
        uint w,h;
        dst.GetDimensions(w,h);
        if (id.x>=w || id.y>=h) return;
        float3 x=src[id.xy].rgb;
        if(wide) {
            // scRGB uses linear Rec.709, including negative/out-of-gamut
            // components. Windows maps 1.0 to 80 cd/m^2 in Advanced Color.
            x=mul(float3x3(1.660491,-.587641,-.07285, -.12455,1.1329,-.00835,
                           -.018151,-.100579,1.11873),x)*(203./80);
        } else {
            x=hdr ? toSignal(x,0) : saturate(x);
            // Preserve the SDR code values after DWM's linear-to-sRGB mapping.
            if(floating) x=x<=.04045 ? x/12.92 : pow((x+.055)/1.055,2.4);
        }
        dst[id.xy]=float4(x,1);
    }
    """, "display16")


class Display:
    def __init__(self, p, fmt, *, direct=False):
        self.floating = fmt != RGBA
        self.next_probe = 0.
        self.wide = None
        code = display_code()
        self.shader = p._make(method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None)
        self.params = p._make(method(p.dev, 3, HR, P, P, P), (U*6)(16, 0, 4), None)
        if direct:
            try:
                self.target = p._make(method(p.dev, 8, HR, P, P, P), p.back, None)
                self.texture = p.back
                return
            except OSError:
                pass
        self.texture = p._make(method(p.dev, 5, HR, P, P, P),
                               (U*11)(p.width, p.height, 1, 1, fmt, 1, 0, 0, 128), None)
        self.target = p._make(method(p.dev, 8, HR, P, P, P), self.texture, None)

    def map(self, p, view, *, snapshot=False):
        now = time.monotonic()
        if now >= self.next_probe or getattr(self, "transfer", None) != p.hdr:
            self.next_probe = now + 1.
            wide = bool(p.hdr and self.floating and hdr_enabled(p.chain) and enable_scrgb(p.chain))
            if wide != self.wide or getattr(self, "transfer", None) != p.hdr:
                self.wide, self.transfer = wide, p.hdr
                p.update(self.params, 0, None, (U*4)(p.hdr, self.floating, wide), 0, 0)
                source = {16: "PQ", 18: "HLG", 0: "SDR"}[p.hdr]
                output = "HDR scRGB" if wide else "SDR tone map" if p.hdr else "SDR"
                if not snapshot:
                    p.display_mode = f"FP16 {source} → {output}"
        p.set_shader(self.shader, None, 0)
        p.set_params(0, 1, ref(self.params))
        p.bind(0, 1, ref(view))
        p.bind_out(0, 1, ref(self.target), None)
        p.dispatch((p.width+15)//16, (p.height+15)//16, 1)
        p.bind_out(0, 1, (P*1)(), None)
        p.bind(0, 1, (P*1)())
        return self.texture


def still_image(p, view):
    """One SDR readback after settling, for Qt editing, picking and scopes only."""
    from PyQt6.QtGui import QImage
    mark = len(p.refs)
    try:
        mapped = Display(p, RGBA).map(p, view, snapshot=True)
        desc = (U*11)(p.width, p.height, 1, 1, RGBA, 1, 0, 3, 0, 0x20000)
        stage = p._make(method(p.dev, 5, HR, P, P, P), desc, None)
        p.copy(stage, mapped)
        data = (c.c_uint64*2)()
        check(method(p.ctx, 14, HR, P, U, U, U, P)(stage, 0, 1, 0, data))
        try:
            pitch = data[1] & 0xffffffff
            raw = c.string_at(data[0], pitch*p.height)
            image = QImage(raw, p.width, p.height, pitch, QImage.Format.Format_RGBA8888)
            return image.convertToFormat(QImage.Format.Format_RGB32)
        finally:
            method(p.ctx, 15, None, P, U)(stage, 0)
    finally:
        p.release_since(mark)
