"""Windows x64 D3D11 preview. Only the UI thread owns swap chains. Decoder devices have a single owner at a time.

The decoder owns its texture array. Copy one slice on the same device before
releasing the PyAV frame. No mapping or download in the presentation path.
"""
import ctypes as c
from collections import OrderedDict
from functools import lru_cache
from uuid import UUID

P, U, HR = c.c_void_p, c.c_uint32, c.c_int32
ref = c.byref
NV12, RGBA = 103, 28
DXGI_DEVICE = UUID("54ec77fa-1377-44e6-8c32-88fd5f44c84c").bytes_le
DXGI_FACTORY = UUID("7b7166ec-21c7-44ae-b21a-c9ae321ae369").bytes_le
TEXTURE2D = UUID("6f15aaf2-d208-4e89-9ab4-489535d34f9c").bytes_le


def method(obj, slot, result, *types):
    """Bind an inherited COM interface slot using the Windows SDK ABI."""
    if not obj or c.sizeof(P) != 8:
        raise ValueError("Invalid D3D11 interface")
    entry = c.cast(obj, c.POINTER(c.POINTER(P))).contents[slot]
    fn = c.WINFUNCTYPE(result, P, *types)(entry)
    return lambda *args: fn(obj, *args)


def check(status):
    if status < 0:
        raise OSError(f"D3D11 HRESULT 0x{status & 0xffffffff:08x}")


def release(obj):
    method(obj, 2, U)()


class AdapterDesc(c.Structure):
    _fields_ = [("description", c.c_wchar * 128), ("ids", U * 4),
                ("memory", c.c_size_t * 3), ("luid", U * 2)]


def decoder_formats():
    """Check the default hardware adapter, video interfaces and actual NV12 decode profiles."""
    device, video, dx, adapter = P(), P(), P(), P()
    try:
        create = c.WinDLL("d3d11.dll", winmode=0x800).D3D11CreateDevice
        create.argtypes = [P, U, P, U, P, U, U, P, P, P]
        # HARDWARE, VIDEO_SUPPORT, feature level 11.0 (cs_5_0). Never request WARP.
        check(create(None, 1, None, 0x800, (U*1)(0xb000), 1, 7, ref(device), None, None))
        query = method(device, 0, HR, P, P)
        check(query(DXGI_DEVICE, ref(dx)))
        check(method(dx, 7, HR, P)(ref(adapter)))
        desc = AdapterDesc()
        check(method(adapter, 8, HR, P)(ref(desc)))
        check(query(UUID("10ec4d5b-975a-4689-b9e4-d0aac30fe333").bytes_le, ref(video)))
        supports = method(video, 13, HR, P, U, P)
        formats = set()
        for name, profile in (("h264", "1b81be68-a0c7-11d3-b984-00c04f2e73c5"),
                              ("hevc", "5b11d51b-2f4c-4452-bcc3-09f2a1160cc0")):
            yes = U()
            if supports(UUID(profile).bytes_le, NV12, ref(yes)) == 0 and yes.value:
                formats.add(name)
        main10 = UUID("107af0e0-ef1a-4d19-aba8-67a163073d13").bytes_le
        yes = U()
        if supports(main10, 104, ref(yes)) == 0 and yes.value:
            formats.add("hevc10")
        return desc.description, frozenset(formats)
    finally:
        for obj in (adapter, dx, video, device):
            if obj:
                release(obj)


class SwapDesc(c.Structure):
    _fields_ = [("mode", U * 7), ("samples", U * 2), ("usage", U),
                ("buffers", U), ("window", P), ("windowed", U), ("effect", U), ("flags", U)]


CURVE_WORDS = 782 + 5*129


@lru_cache(maxsize=1)
def shader_code():
    # NV12 planes can have padding beyond the visible image. Restrict both
    # samplers to visible texel centres. LUT entries are the CPU's exact bytes.
    src = b"""
    Texture2D<float> Y : register(t0);
    Texture2D<float2> UV : register(t1);
    StructuredBuffer<uint> curve : register(t2);
    Texture3D<float4> look : register(t3);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> outputImage : register(u0);
    cbuffer Frame : register(b0) { float2 visible; float2 padded; uint hd; uint flip; };
    Texture2D<float4> composite : register(t4);
    float ramp(float x, float center, float span) {
        if (span < 0.0000005) return step(center,x);
        return smoothstep(center-span,center+span,x);
    }
    uint3 secondary(uint3 rgb) {
        // OpenCV HSV_FULL uses 256 hue bins on input and 255 on output.
        int r=rgb.r, g=rgb.g, b=rgb.b;
        int v=max(r,max(g,b)), d=v-min(r,min(g,b));
        int h=0, s=0;
        if (d>0) {
            h = v==r ? g-b : v==g ? b-r+2*d : r-g+4*d;
            h = (h*(int)round(1048576.0/(6*d))+2048)>>12;
            if (h<0) h+=256;
            s = (d*(int)round(1044480.0/v)+2048)>>12;
        }
        int gray=(9798*r+19235*g+3735*b+16384)>>15;
        float center=asfloat(curve[772]);
        float width=asfloat(curve[773])*0.5;
        float soft=max(0,asfloat(curve[777])*0.01);
        float dist=h*(360.0/256)-center;
        dist=abs(dist-360*floor((dist+180)/360));
        float m=1-smoothstep(width,width+max(1,width*soft),dist);
        m*=ramp(s/255.0,asfloat(curve[774])*0.01,0.08*soft);
        m*=ramp(gray/255.0,asfloat(curve[775])*0.01,0.06*soft);
        m*=1-ramp(gray/255.0,asfloat(curve[776])*0.01,0.06*soft);
        if (asfloat(curve[781])>=0.5) return (uint)floor(m*255+0.5);
        if (m==0) return rgb;
        h=(int)floor(h+asfloat(curve[778])*(256.0/360)*m)&255;
        s=(int)clamp(s*lerp(1,asfloat(curve[779])*0.01,m),0,255);
        v=(int)clamp(v*exp2(asfloat(curve[780])*m),0,255);
        float3 hue=abs(frac(h/255.0+float3(0,2.0/3,1.0/3))*6-3);
        float3 corrected=round(v*lerp(float3(1,1,1),saturate(hue-1),s/255.0));
        return (uint3)floor(lerp(float3(rgb),corrected,m)+0.5);
    }
    float control(uint channel, float x) {
        uint start=782+129*channel;
        uint n=(uint)asfloat(curve[start]);
        if (!n) return 0.5;
        uint lo=0, hi=n-1;
        [loop] while (lo+1<hi) {
            uint mid=(lo+hi)/2;
            if (x<asfloat(curve[start+1+2*mid])) hi=mid;
            else lo=mid;
        }
        uint i=start+1+2*lo, j=start+1+2*hi;
        float a=asfloat(curve[i]), b=asfloat(curve[j]);
        float t=saturate((x-a)/max(b-a,1e-8));
        return lerp(asfloat(curve[i+1]),asfloat(curve[j+1]),t);
    }
    uint3 selectiveGrade(uint3 rgb) {
        float3 c=float3(rgb)/255;
        float v=max(c.r,max(c.g,c.b)), d=v-min(c.r,min(c.g,c.b));
        float s=d/max(v,1e-7);
        float h=v==c.r ? c.g-c.b : v==c.g ? c.b-c.r+2*d : c.r-c.g+4*d;
        h=frac(h/max(6*d,1e-7));
        float luma=dot(c,float3(.2126,.7152,.0722));
        float gain=8*control(0,h)*control(3,luma)*control(4,s);
        if(s>1e-5) v=saturate(v*2*control(2,h));
        h+=control(1,h)-.5;
        float3 dist=abs(frac(h+float3(0,2.0/3,1.0/3))*6-3);
        return (uint3)round(255*v*lerp(float3(1,1,1),saturate(dist-1),saturate(s*gain)));
    }
    // Match OpenCV's 8-bit BGR -> HSV hue bins and saturation LUT.
    uint3 grade(uint3 b, uint2 xy, float2 extent) {
        if (curve[512]==16) return b;
        uint3 rgb = uint3(curve[b.r]&255, (curve[b.g]>>8)&255, (curve[b.b]>>16)&255);
        if (curve[512] == 0) return rgb;
        int r=rgb.r,g=rgb.g,blue=rgb.b;
        int v=max(r,max(g,blue)), d=v-min(r,min(g,blue));
        if ((curve[512]&1) && d > 0) {
            int h = v==r ? g-blue : v==g ? blue-r+2*d : r-g+4*d;
            h = (h*(int)round(122880.0/d)+2048)>>12;
            if(h<0) h+=180;
            uint s = (d*(int)round(1044480.0/v)+2048)>>12;
            float sat = (curve[s]>>24)/255.0;
            float3 dist = abs(frac(h/180.0+float3(0,2.0/3,1.0/3))*6-3);
            rgb = (uint3)round(v*lerp(float3(1,1,1),saturate(dist-1),sat));
        }
        bool extended = (curve[512]&2) != 0;
        if (extended && curve[513] != 0) {
            // Same 64-cube quantization as color.apply_lumetri, x=red.
            float3 picked = round(look.Load(int4(rgb>>2,0)).rgb * 255);
            precise float3 original = float3(rgb)*asfloat(curve[771]);
            precise float3 weighted = mad(picked,asfloat(curve[513]),original);
            rgb = (uint3)round(weighted);
        }
        rgb = uint3(curve[256+rgb.r]&255,(curve[256+rgb.g]>>8)&255,(curve[256+rgb.b]>>16)&255);
        if (extended) {
            if (curve[512]&8) rgb=selectiveGrade(rgb);
            if (curve[512]&4) rgb=secondary(rgb);
            float2 pos = float2(xy)*2/extent-1;
            float r = sqrt(dot(pos,pos)*0.75);
            float f = clamp(1-asfloat(curve[514])*smoothstep(0.45,1.25,r),0,2);
            rgb = (uint3)min(float3(rgb)*f,255.0);
            rgb = uint3(curve[515+rgb.r],curve[515+rgb.g],curve[515+rgb.b]);
        }
        return rgb;
    }
    [numthreads(16,16,1)]
    void main(uint3 tid: SV_DispatchThreadID) {
        uint w,h;
        outputImage.GetDimensions(w,h);
        if (tid.x>=w || tid.y>=h) return;
        if (hd==2) {
            // Adjustment pass over the already composited sequence.
            float4 base=composite[tid.xy];
            uint3 adjusted=grade((uint3)round(base.rgb*255),tid.xy,float2(w,h));
            outputImage[tid.xy]=float4(lerp(base.rgb,adjusted/255.0,visible.x),base.a);
            return;
        }
        uint2 pixel=uint2((flip&1) ? w-1-tid.x : tid.x, (flip&2) ? h-1-tid.y : tid.y);
        float2 pos=(pixel+0.5)*visible/float2(w,h);
        float y=Y.SampleLevel(linearClamp,clamp(pos,0.5,visible-0.5)/padded,0)*255;
        float2 uv=UV.SampleLevel(linearClamp,clamp(pos,1.0,visible-1.0)/padded,0)*255-128;
        float3 redBlue=hd ? float3(1.792741,-0.532909,2.112402)
                          : float3(1.596027,-0.812968,2.017232);
        float3 rgb=(y-16)*1.164384 + redBlue*uv.yyx;
        rgb.g-=uv.x*(hd ? 0.213249 : 0.391762);
        uint3 b=uint3(clamp(rgb+0.5,0,255));
        outputImage[tid.xy]=float4(grade(b,pixel,float2(w,h)),255)/255.0;
    }
    """
    return compile_cs(src, "preview")


def compile_cs(src, name=None):
    # Single-file builds ship the exact shader sources compiled by this build.
    # Keep source checkouts and older packages usable without generated files.
    import sys
    if name and getattr(sys, "frozen", False):
        from pathlib import Path
        try:
            code = Path(__file__).with_name("shaders").joinpath(name + ".cso").read_bytes()
            if code.startswith(b"DXBC"):
                return code
        except OSError:
            pass
    compile_shader = c.WinDLL("d3dcompiler_47.dll", winmode=0x800).D3DCompile
    compile_shader.argtypes = [c.c_char_p, c.c_size_t, P, P, P, c.c_char_p, c.c_char_p, U, U, P, P]
    blob, errors = P(), P()
    try:
        status = compile_shader(src, len(src), None, None, None, b"main", b"cs_5_0", 1 << 15, 0, ref(blob), ref(errors))
        if status < 0 and errors:
            raise RuntimeError(c.string_at(method(errors, 3, P)()).decode(errors="replace"))
        check(status)
        return c.string_at(method(blob, 3, P)(), method(blob, 4, c.c_size_t)())
    finally:
        for ptr in (blob, errors):
            if ptr:
                release(ptr)


def p010(frame):
    return frame.sw_format.name == "p010le" if hasattr(frame, "format") else frame.depth == 10


def surface(frame, *, fp16=False, hdr=0):
    if not hasattr(frame, "format"):
        from .gpu_decode import Frame
        if isinstance(frame, Frame) and frame.depth in (8, 10):
            return P(frame.texture), frame.slice
    if (frame.format.name != "d3d11" or frame.is_corrupt or frame.interlaced_frame or frame.rotation
            or frame.sw_format.name not in (("nv12", "p010le") if fp16 else ("nv12",))):
        raise ValueError("Expected progressive NV12 or Main10 P010")
    if frame.color_trc in (16, 18):
        if (not hdr or not p010(frame) or frame.color_range != 1
                or frame.colorspace != 9 or frame.color_primaries != 9):
            raise ValueError("HDR preview requires limited-range BT.2020 PQ or HLG P010")
    elif (frame.color_range not in (0, 1) or frame.colorspace not in (1, 2, 5, 6)
          or fp16 and (frame.color_trc not in (1, 2, 6, 14, 15) or frame.color_primaries not in (1, 2, 5, 6))):
        raise ValueError("Unsupported SDR signal")
    planes = frame.planes
    # FFmpeg AV_PIX_FMT_D3D11: data[0] is ID3D11Texture2D*, data[1] the
    # subresource index (a null index is omitted by PyAV).
    return P(planes[0].buffer_ptr), planes[1].buffer_ptr if len(planes) > 1 else 0


def residency(device):
    """DXGI current usage and OS budget, optional on older adapters."""
    stats = {}
    dx, base, adapter = P(), P(), P()
    try:
        check(method(device, 0, HR, P, P)(DXGI_DEVICE, ref(dx)))
        check(method(dx, 7, HR, P)(ref(base)))
        iid = UUID("645967a4-1392-4310-a798-8053ce3e93fd").bytes_le
        check(method(base, 0, HR, P, P)(iid, ref(adapter)))
        query = method(adapter, 14, HR, U, U, P)
        for segment, name in enumerate(("local", "nonlocal")):
            info = (c.c_uint64*4)()
            if query(0, segment, info) == 0:
                stats[name] = info[1]
                stats[name+"_budget"] = info[0]
    except (OSError, RuntimeError):
        pass
    finally:
        for obj in (adapter, base, dx):
            if obj:
                release(obj)
    return stats


class ResourcePool:
    """One presenter/device. Fixed compositor targets plus bounded immutable inputs."""
    limit = 32 * 1024 * 1024
    capacity = 32

    def __init__(self):
        self.fixed = {}
        self.inputs = OrderedDict()
        self.used = self.hits = self.misses = 0

    def get(self, presenter, key, create, size=0):
        entries = self.inputs if size else self.fixed
        if key in entries:
            self.hits += 1
            if size:
                entries.move_to_end(key)
            return entries[key][0]
        if size > self.limit:
            raise ValueError("Graphics texture exceeds GPU budget")
        while size and (self.used+size > self.limit or len(entries) >= self.capacity):
            _, (_, refs, cost) = entries.popitem(last=False)
            self.used -= cost
            for obj in reversed(refs):
                release(obj)
        # Transfer ownership out of the transient mixer allocation range.
        mark = len(presenter.refs)
        try:
            value = create()
        except Exception:
            presenter.release_since(mark)
            raise
        entries[key] = value, presenter.refs[mark:], size
        del presenter.refs[mark:]
        self.misses += 1
        self.used += size
        return value

    def stats(self):
        return self.hits, self.misses, self.used

    def close(self):
        for entries in (self.inputs, self.fixed):
            for _, refs, _ in entries.values():
                for obj in reversed(refs):
                    release(obj)
            entries.clear()
        self.used = 0


class Presenter:
    def __init__(self, frame, hwnd, width, height, *, fp16=False, hdr=0, tile=()):
        self.tile = tile
        if tile:
            if hwnd is not None or not hdr or not fp16:
                raise ValueError("A compact tile requires a secondary HDR presenter")
            width, height = tile[:2]
        self.display_mode = "SDR"
        self.display = None
        self.hdr = hdr
        self.target_format = 10 if fp16 else RGBA
        self.words = CURVE_WORDS
        if fp16:
            from .gpu_color import WORDS
            self.words = WORDS
        self.refs = []
        self.last_curve = self.converted_frame = self.converted_curve = None
        self.repeated = False
        self.pool = ResourcePool()
        self.presents = 0
        self.width, self.height = width, height
        try:
            self._init(frame, hwnd)
        except Exception:
            self.close()
            raise

    def _make(self, fn, *args):
        obj = P()
        status = fn(*args, ref(obj))
        if status is not None:
            check(status)
        if not obj:
            raise RuntimeError("Missing COM object")
        self.refs.append(obj)
        return obj

    def _init(self, frame, hwnd):
        texture, _ = surface(frame, fp16=self.target_format == 10, hdr=self.hdr)
        self.transfer = frame.color_trc
        self.source = texture.value
        self.shape = frame.width, frame.height, frame.colorspace
        self.dev = d = self._make(method(texture, 3, None, P))  # GetDevice
        self.ctx = ctx = self._make(method(d, 40, None, P))     # GetImmediateContext
        desc = (U * 11)()
        method(texture, 10, None, P)(desc)
        fmt = 104 if p010(frame) else NV12
        if desc[4] != fmt or desc[2] != 1 or desc[0] < frame.width or desc[1] < frame.height:
            raise ValueError("Unsupported decoder surface")
        self.shared_device = not hasattr(frame, "format")
        self.slices = desc[3]
        make_tex = method(d, 5, HR, P, P, P)
        self.yuv = self._make(make_tex, (U * 11)(desc[0], desc[1], 1, 1, fmt, 1, 0, 0, 8, 0, 0), None)
        self.output = self._make(make_tex, (U * 11)(self.width, self.height, 1, 1, self.target_format, 1, 0, 0, 128 | 8, 0, 0), None)
        srv = method(d, 7, HR, P, P, P)
        formats = (61, 49) if fmt == NV12 else (56, 35)
        y, uv = [self._make(srv, self.yuv, (U * 6)(plane, 4, 0, 1, 0, 0)) for plane in formats]
        self.output_view = self._make(srv, self.output, None)
        self.target = self._make(method(d, 8, HR, P, P, P), self.output, None)
        make_buf = method(d, 3, HR, P, P, P)
        self.table = self._make(make_buf, (U * 6)(self.words*4, 0, 8, 0, 64, 4), None)
        self.inputs = (P * 3)(y, uv, self._make(srv, self.table, None))
        self.params = self._make(make_buf, (U * 6)(32, 0, 4, 0, 0, 0), None)
        self.update = method(ctx, 48, None, P, U, P, P, U, U)
        constants = (c.c_float * 8)(frame.width, frame.height, desc[0], desc[1])
        fields = c.cast(constants, c.POINTER(U))
        fields[4] = int(frame.colorspace == 1)
        if self.target_format == 10:
            fields[4] |= (16 if fmt == 104 else 0) | (8 if frame.colorspace == 9 else 0)
            fields[6] = frame.color_trc if frame.color_trc in (16, 18) else 0
            fields[7] = self.hdr
        if self.tile:
            fields[4] |= 32
            self.tile_params = self._make(make_buf, (U * 6)(48, 0, 4, 0, 0, 0), None)
            self.update(self.tile_params, 0, None, (c.c_float*12)(*self.tile[2:]), 0, 0)
        self.constants, self.flip = constants, 0
        self.update(self.params, 0, None, constants, 0, 0)
        if self.target_format == 10:
            from .gpu_color import color_code
            code = color_code()
        else:
            code = shader_code()
        self.shader = self._make(method(d, 18, HR, P, c.c_size_t, P, P), code, len(code), None)
        # D3D11_SAMPLER_DESC: linear, clamp, no mip levels.
        self.sampler = self._make(method(d, 23, HR, P, P), (U * 13)(21, 3, 3, 3, 0, 1, 1))
        if hwnd is not None:
            self.attach(hwnd)
        self.copy_slice = method(ctx, 46, None, P, U, U, U, U, P, U, P)
        self.copy = method(ctx, 47, None, P, P)
        self.dispatch = method(ctx, 41, None, U, U, U)
        self.bind = method(ctx, 67, None, U, U, P)
        self.bind_out = method(ctx, 68, None, U, U, P, P)
        self.set_shader = method(ctx, 69, None, P, P, U)
        self.set_params = method(ctx, 71, None, U, U, P)
        method(ctx, 70, None, U, U, P)(0, 1, ref(self.sampler))

    def attach(self, hwnd):
        mark = len(self.refs)
        d = self.dev
        dx = self._make(method(d, 0, HR, P, P), DXGI_DEVICE)
        adapter = self._make(method(dx, 7, HR, P))
        desc = AdapterDesc()
        self.adapter_name = desc.description if method(adapter, 8, HR, P)(ref(desc)) == 0 else ""
        factory = self._make(method(adapter, 6, HR, P, P), DXGI_FACTORY)
        swap = SwapDesc((U * 7)(self.width, self.height, 0, 1, RGBA), (U * 2)(1, 0),
                        32, 2, hwnd, 1, 4, 0)
        create = method(factory, 10, HR, P, P, P)
        if self.hdr:
            swap.mode[4] = 10
        if self.target_format == 10:
            swap.usage |= 0x400  # DXGI_USAGE_UNORDERED_ACCESS
        try:
            self.chain = self._make(create, d, ref(swap))
        except OSError:
            if self.target_format != 10:
                raise
            swap.usage = 32
            try:
                self.chain = self._make(create, d, ref(swap))
            except OSError:
                if not self.hdr:
                    raise
                swap.mode[4] = RGBA
                self.chain = self._make(create, d, ref(swap))
        self.back = self._make(method(self.chain, 9, HR, U, P, P), 0, TEXTURE2D)
        if self.target_format == 10:
            from .gpu_display import Display
            self.display = Display(self, swap.mode[4], direct=bool(swap.usage & 0x400))
        self.present = method(self.chain, 8, HR, U, U)
        self.window_refs = self.refs[mark:]
        del self.refs[mark:]

    def detach_window(self):
        # Only DXGI window objects need synchronous UI-thread teardown.
        # Decoder, compute targets and pools can retire on the owning worker.
        while getattr(self, "window_refs", None):
            release(self.window_refs.pop())
        self.display = self.present = self.chain = self.back = None

    def _look(self, path):
        from .color import load_cube
        table = load_cube(path)
        if table is None:
            raise ValueError("Invalid Lumetri LUT")

        def upload():
            import numpy as np
            rgba = np.empty((64, 64, 64, 4), np.uint8)
            rgba[..., :3] = table[..., ::-1]
            rgba[..., 3] = 255
            desc = (U*9)(64, 64, 64, 1, RGBA, 1, 8, 0, 0)
            initial = (c.c_uint64*2)(rgba.ctypes.data, 256 | (16384 << 32))
            tex = self._make(method(self.dev, 6, HR, P, P, P), desc, initial)
            # Retain the exact table so its id cannot be recycled on LUT refresh.
            return self._make(method(self.dev, 7, HR, P, P, P), tex, None), table

        return self.pool.get(self, ("lut", id(table)), upload, 64**3*4)[0]

    def upload_curve(self, curve):
        look = None
        if isinstance(curve, tuple):
            curve, path = curve
            look = self._look(path)
        if self.last_curve != curve:
            if len(curve) == 256:
                data = (U * self.words)(*(v*0x010101 for v in curve))
                if curve == bytes(range(256)):
                    data[512] = 16
            else:
                data = (U * self.words).from_buffer_copy(curve.ljust(self.words*4, b'\0'))
            self.update(self.table, 0, None, data, 0, 0)
            self.last_curve = curve
        return look

    def convert(self, frame, curve, *, flip=0, screen=None):
        # An unlayered HDR video can tone-map directly to an SDR back
        # buffer. The regular FP16 target remains available to scopes/edits.
        direct = screen is not None
        if direct != getattr(self, "direct_screen", False):
            self.direct_screen = direct
            self.converted_frame = None
            c.cast(self.constants, c.POINTER(U))[7] = 0 if direct else self.hdr
            self.update(self.params, 0, None, self.constants, 0, 0)
        if self.flip != flip:
            self.flip, self.converted_frame = flip, None
            c.cast(self.constants, c.POINTER(U))[5] = flip
            self.update(self.params, 0, None, self.constants, 0, 0)
        # A 30 fps plane on a 60 fps sequence often repeats. Retain the actual
        # AVFrame, not its recyclable pool index. External LUTs can change on disk.
        self.repeated = (not direct and frame is self.converted_frame and not isinstance(curve, tuple)
                         and self.converted_curve == curve)
        if self.repeated:
            return
        self.converted_frame = None
        shader = self.shader
        if (direct and self.transfer == self.hdr == 18 and not flip and not self.tile
                and curve == bytes(range(256))):
            from .gpu_color import hlg_screen_code

            def create():
                code = hlg_screen_code()
                return self._make(method(self.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None)

            shader = getattr(self, "mix_pool", self.pool).get(self, "hlg_screen", create)
        self.set_shader(shader, None, 0)
        self.set_params(0, 1, ref(self.params))
        if self.tile:
            self.set_params(1, 1, ref(self.tile_params))
        texture, index = surface(frame, fp16=self.target_format == 10, hdr=self.hdr)
        if (texture.value != self.source or frame.color_trc != self.transfer or index >= self.slices or
                (frame.width, frame.height, frame.colorspace) != self.shape):
            raise ValueError("Decoder format changed")
        look = self.upload_curve(curve)
        self.copy_slice(self.yuv, 0, 0, 0, 0, texture, index, None)
        self.bind(0, 3, self.inputs)
        if look:
            self.bind(3, 1, ref(look))
        self.bind_out(0, 1, ref(screen if direct else self.target), None)
        self.dispatch((self.width + 15) // 16, (self.height + 15) // 16, 1)
        self.bind_out(0, 1, (P * 1)(), None)
        self.bind(0, 4, (P * 4)())
        self.converted_frame, self.converted_curve = frame, curve

    def draw(self, frame, curve):
        self.convert(frame, curve)
        self.finish(self.output)

    def finish(self, result, interval=0, view=None):
        if self.display:
            result = self.display.map(self, view if view is not None else self.output_view)
        if result is not self.back:
            self.copy(self.back, result)
        check(self.present(interval, 0))
        self.presents += 1

    def release_since(self, mark):
        while len(self.refs) > mark:
            release(self.refs.pop())

    def close(self):
        if hasattr(self, "ctx") and self.refs and not getattr(self, "shared_device", False):
            # The decoder is private to this preview and is closed immediately afterwards.
            method(self.ctx, 110, None)()  # ClearState
            method(self.ctx, 111, None)()  # Flush
        self.converted_frame = None
        self.detach_window()
        self.pool.close()
        self.release_since(0)


class ComputeDevice:
    _make = Presenter._make
    release_since = Presenter.release_since

    def __init__(self, code):
        self.refs = []
        dev, ctx = P(), P()
        create = c.WinDLL("d3d11.dll", winmode=0x800).D3D11CreateDevice
        create.argtypes = [P, U, P, U, P, U, U, P, P, P]
        check(create(None, 1, None, 0, (U*1)(0xb000), 1, 7, ref(dev), None, ref(ctx)))
        self.refs.extend((dev, ctx))
        self.dev, self.ctx = dev, ctx
        try:
            shader = self._make(method(dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None)
            method(ctx, 69, None, P, P, U)(shader, None, 0)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.refs:
            method(self.ctx, 110, None)()
            self.release_since(0)


class ScrubGrade(ComputeDevice):
    """One worker-owned staging pair for graded fit-view seeks, never playback."""
    words = CURVE_WORDS
    upload_curve = Presenter.upload_curve
    _look = Presenter._look

    def __init__(self):
        self.pool = ResourcePool()
        super().__init__(shader_code())
        self.last_curve = self.size = None
        try:
            make = method(self.dev, 3, HR, P, P, P)
            self.table = self._make(make, (U*6)(CURVE_WORDS*4, 0, 8, 0, 64, 4), None)
            self.view = self._make(method(self.dev, 7, HR, P, P, P), self.table, None)
            self.update = method(self.ctx, 48, None, P, U, P, P, U, U)
            params = self._make(make, (U*6)(32, 0, 4, 0, 0, 0), None)
            args = (c.c_float*8)(1.)
            c.cast(args, c.POINTER(U))[4] = 2
            self.update(params, 0, None, args, 0, 0)
            method(self.ctx, 71, None, U, U, P)(0, 1, ref(params))
            self.mark = len(self.refs)
        except Exception:
            self.close()
            raise

    def _allocate(self, w, h):
        self.release_since(self.mark)
        texture = method(self.dev, 5, HR, P, P, P)
        desc = (U*11)(w, h, 1, 1, RGBA, 1, 0, 0, 8, 0, 0)
        self.source = self._make(texture, desc, None)
        self.input = self._make(method(self.dev, 7, HR, P, P, P), self.source, None)
        desc[8] = 128
        self.output = self._make(texture, desc, None)
        self.target = self._make(method(self.dev, 8, HR, P, P, P), self.output, None)
        desc[7:10] = 3, 0, 0x20000
        self.stage = self._make(texture, desc, None)
        self.size = w, h

    def apply(self, frame, curve):
        import cv2
        import numpy as np
        h, w = frame.shape[:2]
        if self.size != (w, h):
            self._allocate(w, h)
        look = self.upload_curve(curve)
        rgba = cv2.cvtColor(frame, cv2.COLOR_BGR2RGBA)
        self.update(self.source, 0, None, rgba.ctypes.data, w*4, 0)
        bind = method(self.ctx, 67, None, U, U, P)
        bind_out = method(self.ctx, 68, None, U, U, P, P)
        bind(2, 3, (P*3)(self.view, look, self.input))
        bind_out(0, 1, ref(self.target), None)
        method(self.ctx, 41, None, U, U, U)((w+15)//16, (h+15)//16, 1)
        bind_out(0, 1, (P*1)(), None)
        bind(2, 3, (P*3)())
        method(self.ctx, 47, None, P, P)(self.stage, self.output)
        mapped = (c.c_uint64*2)()
        check(method(self.ctx, 14, HR, P, U, U, U, P)(self.stage, 0, 1, 0, mapped))
        try:
            pitch = mapped[1] & 0xffffffff
            if pitch < w*4:
                raise ValueError("Invalid seek surface pitch")
            buf = (c.c_ubyte*(pitch*h)).from_address(mapped[0])
            pixels = np.ndarray((h, w, 4), np.uint8, buf, strides=(pitch, 4, 1))
            return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)
        finally:
            method(self.ctx, 15, None, P, U)(self.stage, 0)

    def close(self):
        self.pool.close()
        super().close()
