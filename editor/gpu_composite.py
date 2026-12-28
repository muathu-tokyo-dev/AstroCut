"""D3D11 layer compositing. Each PyAV decoder owns a different device."""
import ctypes as c
from contextlib import contextmanager
from functools import lru_cache
import math
from uuid import UUID

from .gpu_d3d11 import HR, P, U, TEXTURE2D, check, compile_cs, method, ref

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


# Keep numeric identifiers in sync with blendRGB in the compute shader.
BLENDS = ("normal", "darken", "multiply", "color_burn", "lighten", "screen",
          "color_dodge", "add", "overlay", "soft_light", "hard_light", "difference", "exclusion")


class SharedLayer:
    """The producer owns the legacy handle. The compositor owns its opened view."""
    def __init__(self, source, dest):
        if source.target_format != dest.target_format or source.hdr != dest.hdr:
            raise ValueError("Inconsistent GPU layer color space")
        self.source = source
        self.published = False
        desc = (U * 11)(source.width, source.height, 1, 1, dest.target_format, 1, 0, 0, 8 | 32, 0, 256)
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
            if not self.published or not self.source.repeated:
                self.source.copy(self.shared, self.source.output)
                self.flush()
                self.published = True


@lru_cache(maxsize=1)
def mix_code():
    from .gpu_color import TRANSFER
    return compile_cs(TRANSFER + b"""
    Texture2D<float4> src : register(t0);
    Texture2D<float4> previous : register(t1);
    Texture2D<float4> original : register(t2);
    Texture2D<float4> keyImage : register(t3);
    Texture2D<float> distanceField : register(t4);
    Texture2D<float> clipPath : register(t5);
    Texture2D<float> blurPath : register(t6);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> dst : register(u0);
    struct Mask { float4 shape; float4 rotation; float4 mode; };
    cbuffer Params : register(b0) {
        float opacity; float bottom; float horizontal; float vertical;
        float radius; float repeatEdges; float isolate; float transformLayer;
        float4 inverse; float4 centers;
        Mask clipMask; Mask blurMask;
        float4 weights[5];
        float blend; float keyMode; float writeKey; float adjustment;
        float4 transition; float4 border; float4 dip; float4 pieces;
        float isHDR; float graphic; float2 origin;
    };
    float3 blendRGB(float3 b, float3 s) {
        if (blend==1) return min(b,s);
        if (blend==2) return b*s;
        if (blend==3) return b>=1 ? 1 : saturate(1-(1-b)/max(s,0.000001));
        if (blend==4) return max(b,s);
        if (blend==5) return b+s-b*s;
        if (blend==6) return b<=0 ? 0 : saturate(b/max(1-s,0.000001));
        if (blend==8) return b<0.5 ? 2*b*s : 1-2*(1-b)*(1-s);
        if (blend==9) {
            float3 d=b<=0.25 ? ((16*b-12)*b+4)*b : sqrt(b);
            return b+(2*s-1)*(s<=0.5 ? b*(1-b) : d-b);
        }
        if (blend==10) return s<0.5 ? 2*b*s : 1-2*(1-b)*(1-s);
        if (blend==11) return abs(b-s);
        return b+s-2*b*s;
    }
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
        tid.xy += (uint2)origin;
        if (tid.x>=w || tid.y>=h) return;
        int2 p = tid.xy;
        int2 size = int2(w,h);
        float4 col = src[p];
        // Plain video, including the opacity ramp of a Cross Dissolve.
        [branch] if (transformLayer==0 && radius==0 && clipMask.mode.x==0 &&
                     blend==0 && keyMode==0 && writeKey==0 && adjustment==0 &&
                     transition.x==0 && dip.w==0 && isolate==0) {
            float3 bg = bottom!=0 ? 0 : previous[p].rgb;
            dst[p]=float4(col.rgb*opacity + bg*(1-col.a*opacity),1);
            return;
        }
        if (transformLayer != 0) {
            // Inverse of QPainter translate, rotate, scale, then anchor offset.
            float2 d = p + 0.5 - centers.xy;
            if (pieces.x > 0) {
                // Split travels perpendicular to the seam. Sliding bands
                // travel parallel to it and alternate their direction.
                float2 uv = (p+0.5)/size;
                bool row = pieces.y != 0;
                float coord = row ? uv.y : uv.x;
                bool split = pieces.x == 1;
                float polarity = split ? (coord<0.5 ? -1 : 1)
                                       : (((int)(coord*pieces.w)&1) ? 1 : -1);
                float shift = polarity*pieces.z*(split ? 0.5 : 1);
                if (split && (coord-0.5)*polarity < abs(shift)) {
                    dst[p] = bottom!=0 ? float4(0,0,0,1-writeKey) : previous[p];
                    return;
                }
                d -= (row==split ? float2(0,shift) : float2(shift,0))*size;
            }
            float2 q = float2(dot(d,inverse.xy),dot(d,inverse.zw)) + centers.zw;
            uint sw, sh;
            src.GetDimensions(sw, sh);
            bool tiled = pieces.x < 0;
            float2 extent = tiled ? float2(size) : float2(sw, sh);
            float2 edge = saturate(min(q, extent-q) + 0.5);
            // A translated or scaled picture often covers only a corner.
            // Do not skip distance borders, nonlinear dissolves or matte writes.
            [branch] if (min(edge.x,edge.y)==0 && transition.x==0 &&
                         blend==0 && writeKey==0 && isolate==0) {
                dst[p] = bottom!=0 ? float4(0,0,0,1) : previous[p];
                return;
            }
            float2 uv = tiled ? (2*(p-pieces.zw)+.5+frac(q-.5))/float2(sw,sh) : q/extent;
            col = src.SampleLevel(linearClamp,uv,0)*edge.x*edge.y;
            if (graphic && isHDR) col.rgb=fromSignal(col.rgb/max(col.a,1e-7),0)*col.a;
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
            col = lerp(original[p],col,blurMask.mode.x==3 ? blurPath[p] : coverage(blurMask,p+0.5,size));
        if (transformLayer == 0) col *= clipMask.mode.x==3 ? clipPath[p] : coverage(clipMask,p+0.5,size);
        if (isolate != 0) { dst[p]=col; return; }
        float a = opacity;
        if (transition.x==5) {
            float x=(p.x+0.5)/w;
            if (x<transition.y || x>=transition.z) a=0;
        }
        float4 back = bottom != 0 ? float4(0,0,0,0) : previous[p];
        if (writeKey != 0) {
            // Matte sources accumulate on transparent black, preserving coverage.
            dst[p] = col*a + back*(1-col.a*a);
            return;
        }
        if (keyMode != 0) {
            // A null SRV represents an empty or hidden matte track.
            float4 key = round(keyImage[p]*255);
            float amount = (keyMode==2 || keyMode==4)
                ? floor((dot(key.rgb,float3(54,183,19))+128)/256) : key.a;
            a *= keyMode>2 ? (255-amount)/255 : amount/255;
        }
        float3 base = back.rgb;
        float3 result = col.rgb*a + base*(1-col.a*a);
        if (adjustment != 0) result = lerp(base,col.rgb,a);
        else if (blend==7) {
            // Qt interpolates Plus after saturation. An isolated keyed plane
            // has already received painter opacity before the final Plus.
            result = keyMode!=0 ? saturate(base+col.rgb*a) : lerp(base,saturate(base+col.rgb),a);
        }
        else if (blend!=0) {
            float3 straight = saturate(col.rgb/max(col.a,0.000001));
            result = lerp(base,blendRGB(base,straight),col.a*a);
        }
        float t=transition.y;
        if (transition.x==1) {
            float dist=(distanceField[p]-t)*border.w;
            float cover=saturate(0.5-dist/transition.z);
            result=lerp(base,result,cover);
            if (transition.w>0.01)
                result=lerp(result,isHDR ? fromSignal(border.rgb,0) : border.rgb,saturate(0.5*transition.w+0.5-abs(dist)));
        } else if (transition.x==2) {
            float3 straight=saturate(col.rgb/max(col.a,0.000001));
            float3 linearColor=lerp(pow(base,2.2),pow(straight,2.2),col.a*a*t);
            result=isHDR ? lerp(base,col.rgb/max(col.a,1e-7),col.a*a*t)
                         : pow(round(linearColor*4095)/4095,1.0/2.2);
        } else if (transition.x==3) {
            result=base*min(1,2*(1-t))+col.rgb*a*min(1,2*t);
            if(!isHDR) result=saturate(result);
        } else if (transition.x==4) {
            result=max(base*(1-t),col.rgb*a*t);
        }
        if (dip.w!=0) result=lerp(result,isHDR ? fromSignal(dip.rgb,0) : dip.rgb,dip.w*a*col.a);
        dst[p] = float4(result,1);
    }
    """, "composite")


def mask_values(mask, aspect):
    if not mask:
        return (0.,)*12
    if mask["shape"] == "path":
        return (0.,)*8 + (3., 0., 0., 0.)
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
    if renderer.export and clip.kind in ("text", "shape"):
        from .gpu_vector import vector_view
        vector = vector_view(p, item, renderer)
        if vector:
            return vector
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


def path_view(p, mask):
    """Keep only the coverage plane in the input LRU. Video stays on the device."""
    if not mask or mask["shape"] != "path":
        return None
    w, h = p.width, p.height

    def upload():
        from .render import mask_alpha
        alpha = mask_alpha(w, h, mask)
        desc = (U*11)(w, h, 1, 1, 61, 1, 0, 1, 8, 0, 0)  # R8_UNORM
        initial = (c.c_uint64*2)(alpha.ctypes.data, alpha.strides[0])
        tex = p._make(method(p.dev, 5, HR, P, P, P), desc, initial)
        return p._make(method(p.dev, 7, HR, P, P, P), tex, None)

    return p.pool.get(p, ("path", repr(sorted(mask.items()))), upload, w*h)


class Mixer:
    def __init__(self, presenters):
        # Presenters allocate all permanent resources before the mixer.
        # Keep a boundary so a layer change can retire just the mixer views.
        self.marks = [(s, len(s.refs)) for s in presenters]
        self.dest = p = presenters[0]
        self.shared = [None if s.dev.value == p.dev.value else SharedLayer(s, p) for s in presenters[1:]]
        self.local = [s.output_view for s in presenters]
        self.first = p.output_view
        code = mix_code()
        self.pool = getattr(p, "mix_pool", p.pool)
        self.shader = self.pool.get(p, "mix", lambda: p._make(
            method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None))
        self.params = self.pool.get(p, "params", lambda: p._make(
            method(p.dev, 3, HR, P, P, P), (U * 6)(336, 0, 4, 0, 0, 0), None))

        def target(fmt):
            tex = p._make(method(p.dev, 5, HR, P, P, P),
                          (U * 11)(p.width, p.height, 1, 1, fmt, 1, 0, 0, 136, 0, 0), None)
            return (tex, p._make(method(p.dev, 7, HR, P, P, P), tex, None),
                    p._make(method(p.dev, 8, HR, P, P, P), tex, None))

        self._target = target
        self.outputs = []
        self.in_place = False
        self.temp = None
        self.isolated = None

    def scratch(self, index):
        p = self.dest
        return self.pool.get(p, ("output", index), lambda: self._target(p.target_format))

    def close(self):
        for presenter, mark in self.marks:
            presenter.release_since(mark)
        self.marks.clear()

    def _layer(self, i, view, layer, geometry=None, *, targets=None, key=None, adjustment=False):
        p = self.dest
        if p.hdr and (layer.blend != "normal" or getattr(layer, "optical", None)
                      or layer.matte and layer.matte[0] in (2, 4)):
            raise ValueError("Unsupported HDR blend, optical transition or luma matte")
        if geometry is not None:
            p.set_shader(self.shader, None, 0)
        write_key = targets is not None
        outputs = targets if write_key else self.outputs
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
            fx, fy = getattr(layer, "fit_xy", (1., 1.))
            transform = co/fx, si/fx, -si/fy, co/fy, tx, ty, ax*w, ay*h
        args = (*transform, *mask_values(layer.mask, aspect), *mask_values(layer.blur_mask, aspect), *k)

        extra = field = None
        clip_path = path_view(p, layer.mask)
        if clip_path and layer.blur_mask and layer.blur_mask["shape"] == "path":
            if 2*p.width*p.height > p.pool.limit:
                raise ValueError("Path mask pair exceeds GPU budget")
        blur_path = path_view(p, layer.blur_mask)
        if layer.transition:
            from .gpu_transitions import constants
            extra, field = constants(p, layer.transition)

        def run(src, target, horizontal=False, vertical=False, isolate=False, motion=False):
            values = (c.c_float * 84)(layer.opacity, i == 0, horizontal, vertical,
                                      len(k)-1, layer.repeat, isolate, motion, *args)
            values[80:82] = (bool(p.hdr), geometry is not None)
            values[60:64] = (BLENDS.index(layer.blend), layer.matte[0] if layer.matte else 0,
                             write_key, adjustment)
            if extra is not None:
                values[64:80] = extra
            elif getattr(layer, "tile", ()):
                values[76:80] = -1, 0, *layer.tile[2:4]
            # A small unrotated title or PiP over a finished composite only
            # changes its footprint. Never modify a retained decoder surface.
            width, height = p.width, p.height
            region = None
            if (motion and i and not write_key and (self.in_place or not (i == 1 and self.direct_base))
                    and angle == 0. and not layer.transition and layer.blend == "normal"
                    and not adjustment and not layer.matte):
                left = max(0, math.floor(tx-(ax*w+1)*scale*fx))
                top = max(0, math.floor(ty-(ay*h+1)*scale*fy))
                right = min(width, math.ceil(tx+((1-ax)*w+1)*scale*fx))
                bottom = min(height, math.ceil(ty+((1-ay)*h+1)*scale*fy))
                if right <= left or bottom <= top:
                    outputs.reverse()
                    return
                if self.in_place or (right-left)*(bottom-top) < width*height*.4:
                    region = (U*6)(left, top, 0, right, bottom, 1)
                    width, height = right-left, bottom-top
                    values[82:84] = left, top
            p.update(self.params, 0, None, values, 0, 0)
            prev = outputs[(i-1)%2][1] if i else None
            if i == 1 and not write_key and self.direct_base:
                prev = self.first
            p.bind(0, 7, (P * 7)(src, prev, view, key, field, clip_path, blur_path))
            p.bind_out(0, 1, ref(target[2]), None)
            p.dispatch((width+15)//16, (height+15)//16, 1)
            p.bind_out(0, 1, (P*1)(), None)
            p.bind(0, 7, (P*7)())
            if region is not None:
                p.copy_slice(outputs[(i-1)%2][0], 0, left, top, 0, target[0], 0, region)
                # The caller advances the ping-pong index after each layer.
                outputs.reverse()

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
                    self.isolated = p.pool.get(p, "isolate", lambda: self._target(p.target_format))
                run(src, self.isolated, vertical=vertical, isolate=True)
                src = self.isolated[1]
            run(src, outputs[i%2], motion=True)
        else:
            run(src, outputs[i%2], vertical=vertical)

    def _grade(self, src, target, curve, opacity):
        p = self.dest
        look = p.upload_curve(curve)
        values = (c.c_float * 84)(opacity)
        c.cast(values, c.POINTER(U))[7] = p.hdr
        c.cast(values, c.POINTER(U))[4] = 2  # RGBA input instead of NV12
        p.update(self.params, 0, None, values, 0, 0)
        p.set_shader(p.shader, None, 0)
        p.bind(2, 3, (P*3)(p.inputs[2], look, src))
        p.bind_out(0, 1, ref(target[2]), None)
        p.dispatch((p.width+15)//16, (p.height+15)//16, 1)
        p.bind_out(0, 1, (P*1)(), None)
        p.bind(2, 3, (P*3)())
        p.set_shader(self.shader, None, 0)

    def _adjust(self, count, item):
        from .gpu_preview import IDENTITY
        if item.opacity <= .001:
            return count
        strength = 1. if item.opacity >= .999 else item.opacity
        # CPU applies opacity independently to Lumetri and the complete FX stack.
        if item.curve != IDENTITY:
            self._grade(self.outputs[(count-1)%2][1], self.outputs[count%2], item.curve, strength)
            count += 1
        src = self.outputs[(count-1)%2][1]
        if item.sigma < .3:
            if item.tones == IDENTITY:
                return count
            self._grade(src, self.outputs[count%2], item.tones, strength)
        else:
            if item.tones != IDENTITY:
                temp = self.dest.pool.get(self.dest, "tones", lambda: self._target(self.dest.target_format))
                self._grade(src, temp, item.tones, 1.)
                src = temp[1]
            self._layer(count, src, item, adjustment=True)
        return count+1

    def draw(self, layers, renderer=None, project=None, *, interval=0, present=True, playback=False):
        from .gpu_preview import Adjustment
        p = self.dest
        # On a private playback presenter only, composite small inserts onto
        # the converted image. Never write the decoder texture. Invalidate
        # conversion even on failure or a held frame could accumulate overlays.
        def insert(x):
            return (x.motion and x.motion[1] == 0 and not x.transition and not x.matte
                    and not x.mask and x.sigma < .3 and x.blend == "normal"
                    and not getattr(x, "key_only", False) and not getattr(x, "optical", None))

        self.in_place = (playback and (not p.shared_device or getattr(p, "preview_only", False))
                         and len(layers) > 1
                         and layers[0].simple and layers[1].motion is not None
                         and layers[1].motion[0] <= .55
                         and all(insert(x) and all(map(insert, x.overlays)) for x in layers[1:]))

        if self.in_place:
            p.converted_frame = None
            self.outputs = [(p.output, p.output_view, p.target), self.scratch(1)]
        else:
            self.outputs = [self.scratch(0), self.scratch(1)]
        p.set_shader(self.shader, None, 0)
        p.set_params(0, 1, ref(self.params))
        visible = next((i for i, x in enumerate(layers) if x.key_only), len(layers))
        for bridge in self.shared[:visible-1]:
            if bridge:
                bridge.publish()

        def video(i, count, targets=None, key=None):
            if i == 0:
                self._layer(count, self.first, layers[i], targets=targets, key=key)
            else:
                bridge = self.shared[i-1]
                if bridge is None:
                    self._layer(count, self.local[i], layers[i], targets=targets, key=key)
                    return
                if i >= visible:
                    bridge.publish()
                with locked(bridge.reader, 1):
                    self._layer(count, bridge.view, layers[i], targets=targets, key=key)

        last_track = last_view = None

        def matte(item):
            nonlocal last_track, last_view
            if not item.matte:
                return None
            _, tid, group = item.matte
            if tid == last_track:
                return last_view
            targets = [p.pool.get(p, ("matte", j), lambda: self._target(p.target_format)) for j in range(2)]
            n = 0
            for source in group:
                if isinstance(source, int):
                    video(visible+source, n, targets)
                else:
                    graphic = graphic_view(p, source, renderer, project)
                    if not graphic:
                        continue
                    self._layer(n, graphic[0], source, graphic[1], targets=targets)
                n += 1
            last_track, last_view = tid, targets[(n-1)%2][1] if n else None
            return last_view

        # The converted bottom video is already opaque RGBA. Read it directly
        # in the second pass without writing a redundant full-screen copy.
        self.direct_base = visible > 1 and layers[0].simple and not layers[1].optical
        count = int(self.direct_base)
        outgoing = None
        for i, layer in enumerate(layers[:visible]):
            if i == 0 and self.direct_base:
                continue
            if layer.optical:
                from dataclasses import replace
                from . import gpu_optical
                role, data, _, _ = layer.optical
                index = int(role == "in")
                plane = p.pool.get(p, ("optical", index), lambda: self._target(p.target_format))
                video(i, 0, [plane])
                if role == "out":
                    following = layers[i+1].optical if i+1 < visible and not layer.overlays else None
                    if following and following[1] is data and following[0] == "in":
                        outgoing = plane[1]
                        continue
                    a, b = plane[1], None
                else:
                    a, b = outgoing, plane[1]
                outgoing = None
                view = gpu_optical.process(self, a, b, layer.optical)
                # Only the isolated pair receives the optical transform.
                plain = replace(layer, mask=None, blur_mask=None, sigma=0., motion=None,
                                transition=(), optical=None, opacity=1.)
                self._layer(count, view, plain)
            else:
                video(i, count, key=matte(layer))
            count += 1
            for item in layer.overlays:
                if isinstance(item, Adjustment):
                    count = self._adjust(count, item)
                    continue
                key = matte(item)
                graphic = graphic_view(p, item, renderer, project)
                if graphic:
                    view, geometry = graphic
                    self._layer(count, view, item, geometry, key=key)
                    count += 1
        self.result, self.result_view, _ = self.outputs[(count-1)%2]
        if present:
            p.finish(self.result, interval, self.result_view)
