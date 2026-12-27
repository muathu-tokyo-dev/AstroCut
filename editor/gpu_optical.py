"""Isolated optical transitions. Two source planes, never the sequence backdrop."""
import ctypes as c
from functools import lru_cache
import math

from .gpu_d3d11 import HR, P, U, compile_cs, method, ref


@lru_cache(maxsize=1)
def optical_code():
    return compile_cs(b"""
    Texture2D<float4> a : register(t0);
    Texture2D<float4> b : register(t1);
    Texture2D<float4> light : register(t2);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> dst : register(u0);
    cbuffer Params : register(b0) {
        float mode; float mixValue; float2 size;
        float4 params; float4 extra;
    };
    float2 reflect101(float2 q, float2 extent) {
        float2 edge=max(extent-1,1);
        return edge-abs(frac(q/(2*edge))*2*edge-edge);
    }
    float4 zoomAt(float2 pos, float2 delta, float factor) {
        float2 q=reflect101(pos+delta/factor,size);
        return lerp(a.SampleLevel(linearClamp,(q+0.5)/size,0),
                    b.SampleLevel(linearClamp,(q+0.5)/size,0),mixValue);
    }
    [numthreads(16,16,1)]
    void main(uint3 tid : SV_DispatchThreadID) {
        int2 p=tid.xy;
        if (any(p>=size)) return;
        float2 uv=(p+0.5)/size;
        if (mode==1) {
            float2 v=p-params.xy;
            float2 delta=float2(dot(v,params.zw),dot(v,float2(-params.w,params.z)));
            float4 col=zoomAt(params.xy,delta,1);
            if (extra.x>0) {
                col.r=min(col.a,zoomAt(params.xy,delta,1+extra.x).r);
                col.b=min(col.a,zoomAt(params.xy,delta,1-extra.x).b);
            }
            dst[p]=col;
        } else if (mode==2) {
            float4 col=lerp(a[p],b[p],mixValue);
            col.rgb+=(col.a-col.rgb)*light.SampleLevel(linearClamp,uv,0).rgb;
            dst[p]=col;
        } else if (mode==3) {
            float2 ua=(reflect101(p-params.xy,size)+0.5)/size;
            float2 ub=(reflect101(p-params.zw,size)+0.5)/size;
            dst[p]=lerp(a.SampleLevel(linearClamp,ua,0),b.SampleLevel(linearClamp,ub,0),mixValue);
        } else if (mode==4) {
            // Fractional area averaging for non-divisible preview sizes.
            float2 ratio=params.xy/size;
            float2 lo=p*ratio, hi=min((p+1)*ratio,params.xy);
            float4 sum=0;
            [loop] for (int y=(int)lo.y;y<hi.y;y++) {
                [loop] for (int x=(int)lo.x;x<hi.x;x++) {
                    float2 q=float2(x,y);
                    float2 weight=saturate(min(hi,q+1)-max(lo,q));
                    sum+=a[int2(x,y)]*weight.x*weight.y;
                }
            }
            dst[p]=sum/(ratio.x*ratio.y);
        } else if (mode==5) {
            float4 sum=0;
            int r=(int)params.z;
            [loop] for (int i=-r;i<=r;i++) {
                float2 q=p+i*params.xy;
                q=params.w ? clamp(q,0,size-1) : reflect101(q,size);
                sum+=a[int2(round(q))];
            }
            dst[p]=sum/(2*r+1);
        } else if (mode==6) {
            float2 q=clamp(uv*params.xy,0.5,params.xy-0.5);
            dst[p]=lerp(b[p],a.SampleLevel(linearClamp,q/size,0),mixValue);
        } else {
            dst[p]=lerp(a[p],b[p],mixValue);
        }
    }
    """, "optical")


def _light(p, progress, params):
    # Reuse the seeded low-resolution light generator. Only 128x72 bytes
    # per channel cross to D3D11, never a decoded or composited frame.
    import numpy as np
    from .optical import _leaks

    def allocate():
        desc = (U*11)(128, 72, 1, 1, 87, 1, 0, 0, 8, 0, 0)
        tex = p._make(method(p.dev, 5, HR, P, P, P), desc, None)
        return tex, p._make(method(p.dev, 7, HR, P, P, P), tex, None)

    texture, view = p.pool.get(p, "optical-light", allocate)
    black = np.zeros((72, 128, 4), np.uint8)
    black[:, :, 3] = 255
    light = _leaks(black, progress, params)
    p.update(texture, 0, None, light.ctypes.data, 512, 0)
    return view


def _filter(kind, t, cfg, w, h):
    if kind == "swish_pan":
        horizontal = cfg["direction"] in ("left", "right")
        length, cross = (w, h) if horizontal else (h, w)
        peak = math.sin(math.pi*t)**4
        along = round(peak*cfg["blur"]*.002*length)
        across = round(peak*cfg["soft"]*.0002*cross)
        factor = min(12, max(1, (2*along+1)//11))
        length = max(1, length//factor)
        radius = round(along/factor)
        if horizontal:
            return length, h, radius, across, 2, False, 1.
        return w, length, across, radius, 2, False, 1.
    radius = h*.001*cfg["blur"]*math.sin(math.pi*t)**2
    x, y = (radius*cfg[axis]/100 for axis in ("horizontal", "vertical"))
    sw, sh = max(1, w//min(4, 1+int(x/6))), max(1, h//min(4, 1+int(y/6)))
    return (sw, sh, round(x*sw/w), round(y*sh/h), 2 if cfg["kernel"] == "soft" else 1,
            cfg["edge"] == "repeat", min(1., max(x, y)))


def process(mixer, a, b, spec):
    _, data, t, cfg = spec
    kind = data["type"]
    p = mixer.dest
    w, h = p.width, p.height
    code = optical_code()
    shader = p.pool.get(p, "optical", lambda: p._make(
        method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None))
    p.set_shader(shader, None, 0)
    planes = [p.pool.get(p, ("optical", i), lambda: mixer._target(p.target_format)) for i in range(3)]

    def run(index, mode, left, right=None, weight=1., args=(), light=None, size=(w, h)):
        values = (c.c_float*84)(mode, weight, *size, *args)
        target = planes[index]
        p.update(mixer.params, 0, None, values, 0, 0)
        p.bind(0, 3, (P*3)(left, right, light))
        p.bind_out(0, 1, ref(target[2]), None)
        p.dispatch((size[0]+15)//16, (size[1]+15)//16, 1)
        p.bind_out(0, 1, (P*1)(), None)
        p.bind(0, 3, (P*3)())
        return target[1]

    u = min(1., max(0., .5+(t-.5)*100/cfg["blend"]))
    mix = u*u*(3-2*u)
    try:
        if t <= 0 or t >= 1:
            return run(2, 0, a, b, float(t >= 1))
        if kind == "crash_zoom":
            envelope = math.sin(math.pi*t)**2
            angle = math.radians(cfg["spin"]*envelope*(1 if cfg["reverse"] else -1))
            scale = 1+cfg["amount"]*envelope*.01
            args = ((w-1)*cfg["center_x"]*.01, (h-1)*cfg["center_y"]*.01,
                    math.cos(angle)/scale, -math.sin(angle)/scale, cfg["prism"]*envelope*.00075)
            return run(2, 1, a, b, mix, args)
        if kind == "light_leaks":
            return run(2, 2, a, b, mix, light=_light(p, t, cfg))
        if kind == "swish_pan":
            sign = 1 if cfg["direction"] in ("left", "top") else -1
            distance = sign*cfg["travel"]*.01*(-1 if cfg["reverse"] else 1)
            x, y = (distance*w, 0.) if cfg["direction"] in ("left", "right") else (0., distance*h)
            ease = t**3*(10+t*(6*t-15))
            raw = run(2, 3, a, b, mix, (x*ease, y*ease, x*(ease-1), y*(ease-1)))
        else:
            raw = run(2, 0, a, b, mix)
        sw, sh, rx, ry, repeats, clamp, weight = _filter(kind, t, cfg, w, h)
        if not (rx or ry):
            return raw
        size = sw, sh
        current, index = raw, 0
        if size != (w, h):
            current = run(index, 4, current, args=(w, h), size=size)
            index ^= 1
        for _ in range(repeats):
            for direction in ((1, 0, rx), (0, 1, ry)):
                if direction[2]:
                    current = run(index, 5, current, args=(*direction, clamp), size=size)
                    index ^= 1
        if size != (w, h) or weight < 1:
            current = run(index, 6, current, raw, weight, size)
        return current
    finally:
        p.set_shader(mixer.shader, None, 0)
