"""D3D11 layer compositing. Each PyAV decoder owns a different device."""
import ctypes as c
from contextlib import contextmanager
from functools import lru_cache
import math
from uuid import UUID

from .gpu_d3d11 import HR, P, U, RGBA, TEXTURE2D, check, compile_cs, method, ref

RESOURCE = UUID("035f3ab4-482e-4e50-b41f-8a7f8bd8960b").bytes_le
MUTEX = UUID("9d8e1289-d7b3-465f-8126-250e349af85d").bytes_le


@contextmanager
def locked(mutex, key):
    # WAIT_TIMEOUT and WAIT_ABANDONED are positive, not failed HRESULTs.
    status = method(mutex, 8, HR, c.c_uint64, U)(key, 16)
    if status != 0:
        raise RuntimeError(f"GPU layer synchronization failed ({status})")
    try:
        yield
    finally:
        check(method(mutex, 9, HR, c.c_uint64)(1 - key))


class SharedLayer:
    """The producer owns the legacy handle. The compositor owns its opened view."""
    def __init__(self, source, dest):
        self.source = source
        desc = (U * 11)(dest.width, dest.height, 1, 1, RGBA, 1, 0, 0, 8 | 32, 0, 256)
        self.shared = source._make(method(source.dev, 5, HR, P, P, P), desc, None)
        resource = source._make(method(self.shared, 0, HR, P, P), RESOURCE)
        handle = P()
        check(method(resource, 8, HR, P)(ref(handle)))
        opened = dest._make(method(dest.dev, 28, HR, P, P, P), handle, TEXTURE2D)
        self.writer = source._make(method(self.shared, 0, HR, P, P), MUTEX)
        self.reader = dest._make(method(opened, 0, HR, P, P), MUTEX)
        self.view = dest._make(method(dest.dev, 7, HR, P, P, P), opened, None)
        self.flush = method(source.ctx, 111, None)

    def publish(self):
        with locked(self.writer, 0):
            self.source.copy(self.shared, self.source.output)
            self.flush()


@lru_cache(maxsize=1)
def mix_code():
    return compile_cs(b"""
    Texture2D<float4> src : register(t0);
    Texture2D<float4> previous : register(t1);
    Texture2D<float4> original : register(t2);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> dst : register(u0);
    struct Mask { float4 shape; float4 rotation; float4 mode; };
    cbuffer Params : register(b0) {
        float opacity; float bottom; float horizontal; float vertical;
        float radius; float repeatEdges; float isolate; float transformLayer;
        float4 inverse; float4 centers;
        Mask clipMask; Mask blurMask;
        float4 weights[5];
    };
    float coverage(Mask m, float2 pos, float2 size) {
        if (m.mode.x == 0) return 1;
        float2 p = pos - m.shape.xy * size;
        float2 r = float2(dot(p,m.rotation.xy),dot(p,float2(-m.rotation.y,m.rotation.x)));
        float2 q = abs(r / (m.shape.zw * size));
        float d = (m.mode.x == 1) ? length(q) : max(q.x,q.y);
        float f = m.rotation.z;
        float a = saturate((1 + f - d)/(2*f));
        a = a*a*(3-2*a);
        if (m.mode.y != 0) a = 1-a;
        return floor(saturate(a*m.mode.z)*255+0.5)/255;
    }
    float4 sampleAt(int2 p, int2 extent) {
        if (repeatEdges != 0) p = clamp(p, int2(0,0), extent-1);
        return src.Load(int3(p,0)); // D3D11 returns zero outside the texture.
    }
    [numthreads(16,16,1)]
    void main(uint3 tid:SV_DispatchThreadID) {
        uint w,h;
        dst.GetDimensions(w,h);
        if (tid.x>=w || tid.y>=h) return;
        int2 p = tid.xy;
        int2 size = int2(w,h);
        float4 col = src[p];
        if (transformLayer != 0) {
            // Inverse of QPainter translate, rotate, scale, then anchor offset.
            float2 d = p + 0.5 - centers.xy;
            float2 q = float2(dot(d,inverse.xy),dot(d,inverse.zw)) + centers.zw;
            uint sw, sh;
            src.GetDimensions(sw, sh);
            float2 extent = float2(sw, sh);
            float2 edge = saturate(min(q, extent-q) + 0.5);
            col = src.SampleLevel(linearClamp,q/extent,0)*edge.x*edge.y;
        }
        if (horizontal != 0 || vertical != 0) {
            int2 dir = horizontal != 0 ? int2(1,0) : int2(0,1);
            col *= weights[0].x;
            [loop] for (int i=1;i<=(int)radius;i++) {
                col += (sampleAt(p+dir*i,size)+sampleAt(p-dir*i,size))*weights[i/4][i%4];
            }
        }
        if (horizontal != 0) { dst[p]=col; return; }
        if (transformLayer == 0 && blurMask.mode.x != 0)
            col = lerp(original[p],col,coverage(blurMask,p+0.5,size));
        if (transformLayer == 0) col *= coverage(clipMask,p+0.5,size);
        if (isolate != 0) { dst[p]=col; return; }
        float a = opacity;
        float3 base = bottom != 0 ? float3(0,0,0) : previous[p].rgb;
        dst[p] = float4(col.rgb*a + base*(1-col.a*a),1);
    }
    """)


def mask_values(mask, aspect):
    if not mask:
        return (0.,)*12
    f = mask["expansion"]
    rx = max(.001, mask["w"]*.5 + f)
    ry = max(.001, mask["h"]*.5 + f*aspect)
    angle = math.radians(mask["rotation"])
    feather = max(.001, mask["feather"]) / (2*min(rx, ry))
    return (mask["x"], mask["y"], rx, ry, math.cos(angle), math.sin(angle), feather, 0.,
            1. if mask["shape"] == "ellipse" else 2., float(mask["invert"]), mask["opacity"], 0.)


@lru_cache(maxsize=64)
def kernel(sigma):
    if sigma < .3:
        return (1.,)
    radius = (round(sigma*6+1) | 1) // 2
    raw = [math.exp(-.5*(i/sigma)**2) for i in range(radius+1)]
    total = 2*sum(raw) - 1
    return tuple(x/total for x in raw)


def graphic_view(p, item, renderer, project):
    """Rasterize glyphs with the editor's font engine. Transform and blend on device."""
    from PyQt6.QtGui import QImage
    from . import graphics, playback, render
    clip = item.clip
    fit = 1.
    if clip.kind == "image":
        pixels = renderer._image(clip.path)
        if pixels is None:
            raise ValueError("Unreadable PNG")
        img = render.np_to_qimage(pixels)
        fit = renderer._fit(project, clip, img, p.width, p.height)
        key = ("png", playback.source_key(clip.path))
    else:
        img = graphics.layer(clip, p.width, p.height, item.time)
        if img is None or img.isNull():
            return None
        key = ("graphics", img.cacheKey())
    w, h = img.width(), img.height()

    def upload():
        # Qt ARGB32 on Windows has BGRA bytes, including premultiplied alpha.
        image = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        if image.isNull():
            raise ValueError("Empty graphics texture")
        desc = (U*11)(w, h, 1, 1, 87, 1, 0, 1, 8, 0, 0)
        initial = (c.c_uint64*2)(int(image.constBits()), image.bytesPerLine())
        tex = p._make(method(p.dev, 5, HR, P, P, P), desc, initial)
        return p._make(method(p.dev, 7, HR, P, P, P), tex, None)

    return p.pool.get(p, key, upload, w*h*4), (w, h, fit)


class Mixer:
    def __init__(self, presenters):
        # Presenters allocate all permanent resources before the mixer.
        # Keep a boundary so a layer change can retire just the mixer views.
        self.marks = [(s, len(s.refs)) for s in presenters]
        self.dest = p = presenters[0]
        self.shared = [SharedLayer(s, p) for s in presenters[1:]]
        self.first = p.output_view
        code = mix_code()
        self.shader = p.pool.get(p, "mix", lambda: p._make(
            method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None))
        self.params = p.pool.get(p, "params", lambda: p._make(
            method(p.dev, 3, HR, P, P, P), (U * 6)(240, 0, 4, 0, 0, 0), None))

        def target(fmt):
            tex = p._make(method(p.dev, 5, HR, P, P, P),
                          (U * 11)(p.width, p.height, 1, 1, fmt, 1, 0, 0, 136, 0, 0), None)
            return (tex, p._make(method(p.dev, 7, HR, P, P, P), tex, None),
                    p._make(method(p.dev, 8, HR, P, P, P), tex, None))

        self._target = target
        self.outputs = [p.pool.get(p, ("output", i), lambda: target(RGBA)) for i in range(2)]
        self.temp = None
        self.isolated = None

    def close(self):
        for presenter, mark in self.marks:
            presenter.release_since(mark)
        self.marks.clear()

    def _layer(self, i, view, layer, geometry=None):
        p = self.dest
        k = kernel(layer.sigma)
        aspect = p.width/p.height
        transform = (0.,)*8
        if layer.motion:
            scale, angle, x, y, ax, ay = layer.motion
            w, h, fit = geometry or (p.width, p.height, 1.)
            scale *= fit
            co, si = math.cos(math.radians(angle))/scale, math.sin(math.radians(angle))/scale
            tx, ty = x*p.width, y*p.height
            if geometry and scale == 1. and angle == 0.:
                # QPainter snaps an unscaled translation to the nearest pixel.
                # A half-pixel sample here would soften every other glyph edge.
                tx = math.floor(tx-ax*w+.5) + ax*w
                ty = math.floor(ty-ay*h+.5) + ay*h
            transform = co, si, -si, co, tx, ty, ax*w, ay*h
        args = (*transform, *mask_values(layer.mask, aspect), *mask_values(layer.blur_mask, aspect), *k)

        def run(src, target, horizontal=False, vertical=False, isolate=False, motion=False):
            values = (c.c_float * 60)(layer.opacity, i == 0, horizontal, vertical,
                                      len(k)-1, layer.repeat, isolate, motion, *args)
            p.update(self.params, 0, None, values, 0, 0)
            prev = self.outputs[(i-1)%2][1] if i else None
            p.bind(0, 3, (P * 3)(src, prev, view))
            p.bind_out(0, 1, ref(target[2]), None)
            p.dispatch((p.width+15)//16, (p.height+15)//16, 1)
            p.bind_out(0, 1, (P*1)(), None)
            p.bind(0, 3, (P*3)())

        src = view
        if len(k) > 1 and layer.axes in ("both", "h"):
            if self.temp is None:
                self.temp = p.pool.get(p, "blur16", lambda: self._target(10))
            run(src, self.temp, True, False)
            src = self.temp[1]
        vertical = len(k) > 1 and layer.axes in ("both", "v")
        if layer.motion:
            # Blur and mask live in layer coordinates. Sample the premultiplied
            # result, never the backdrop, when moving a filtered layer.
            if layer.mask or len(k) > 1:
                if self.isolated is None:
                    self.isolated = p.pool.get(p, "isolate", lambda: self._target(RGBA))
                run(src, self.isolated, vertical=vertical, isolate=True)
                src = self.isolated[1]
            run(src, self.outputs[i%2], motion=True)
        else:
            run(src, self.outputs[i%2], vertical=vertical)

    def draw(self, layers, renderer=None, project=None):
        p = self.dest
        # Inactive overlay decoders may be parked briefly between cuts.
        active = self.shared[:len(layers)-1]
        for bridge in active:
            bridge.publish()
        p.set_shader(self.shader, None, 0)
        p.set_params(0, 1, ref(self.params))
        count = 0
        for i, layer in enumerate(layers):
            if i == 0:
                self._layer(count, self.first, layer)
            else:
                bridge = active[i-1]
                with locked(bridge.reader, 1):
                    self._layer(count, bridge.view, layer)
            count += 1
            for item in layer.overlays:
                graphic = graphic_view(p, item, renderer, project)
                if graphic:
                    view, geometry = graphic
                    self._layer(count, view, item, geometry)
                    count += 1
        self.result, self.result_view, _ = self.outputs[(count-1)%2]
        p.finish(self.result)
