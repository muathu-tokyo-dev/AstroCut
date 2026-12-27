"""Fractional source-time interpolation on the export device."""
import ctypes as c
from functools import lru_cache

from .gpu_d3d11 import HR, P, U, compile_cs, method, ref


@lru_cache(maxsize=1)
def motion_code():
    return compile_cs(b"""
    Texture2D<float4> A : register(t0);
    Texture2D<float4> B : register(t1);
    Texture2D<float4> field : register(t2);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> outImage : register(u0);
    cbuffer Params : register(b0) { float2 extent; float weight; uint passId; };
    float errorAt(float2 p, float2 d) {
        float sum=0;
        [loop] for(int j=-6;j<=6;j+=3) {
            [loop] for(int i=-6;i<=6;i+=3) {
                float2 q=p+float2(i,j);
                float3 x=A.SampleLevel(linearClamp,(q-d*weight)/extent,0).rgb;
                float3 y=B.SampleLevel(linearClamp,(q+d*(1-weight))/extent,0).rgb;
                sum+=dot(abs(x-y),float3(.25,.5,.25));
            }
        }
        return sum/25;
    }
    [numthreads(8,8,1)]
    void main(uint3 id : SV_DispatchThreadID) {
        uint w,h; outImage.GetDimensions(w,h);
        if(id.x>=w || id.y>=h) return;
        if(passId==1) {
            // Symmetric block matching about the requested intermediate time.
            float2 center=id.xy*8+4;
            float2 best=0;
            float initial=errorAt(center,best), score=initial;
            if(initial>.003) {
                [loop] for(int stepSize=8;stepSize>0;stepSize/=2) {
                    float2 origin=best;
                    [loop] for(int k=0;k<9;k++) {
                        if(k==4) continue;
                        float2 d=origin+float2(k%3-1,k/3-1)*stepSize;
                        float e=errorAt(center,d)+length(d)*.00025;
                        if(e<score) { score=e; best=d; }
                    }
                }
            }
            // Unreliable correspondences (occlusions/cuts) revert to a dissolve.
            float trust=(1-smoothstep(.04,.17,score))*smoothstep(.001,.01,initial-score);
            outImage[id.xy]=float4(best*trust,0,1);
            return;
        }
        float2 p=id.xy+.5;
        float2 d=0;
        if(passId==2) d=field.SampleLevel(linearClamp,p/(ceil(extent/8)*8),0).xy;
        float4 left=A.SampleLevel(linearClamp,(p-weight*d)/extent,0);
        float4 right=B.SampleLevel(linearClamp,(p+(1-weight)*d)/extent,0);
        outImage[id.xy]=lerp(left,right,weight);
    }
    """, "motion")


def interpolate(p, other, weight, flow):
    """Both readers share the export device. Never overwrite cached source frames."""
    def target(w, h, fmt):
        tex = p._make(method(p.dev, 5, HR, P, P, P), (U*11)(w, h, 1, 1, fmt, 1, 0, 0, 136), None)
        return (p._make(method(p.dev, 7, HR, P, P, P), tex, None),
                p._make(method(p.dev, 8, HR, P, P, P), tex, None))

    w, h = p.width, p.height
    code = motion_code()
    shader = p.pool.get(p, "motion_cs", lambda: p._make(
        method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None))
    params = p.pool.get(p, "motion_params", lambda: p._make(
        method(p.dev, 3, HR, P, P, P), (U*6)(16, 0, 4), None))
    p.set_shader(shader, None, 0)
    p.set_params(0, 1, ref(params))

    def run(mode, size, output, field=None):
        values = (c.c_float*4)(w, h, weight)
        c.cast(values, c.POINTER(U))[3] = mode
        p.update(params, 0, None, values, 0, 0)
        p.bind(0, 3, (P*3)(p.output_view, other.output_view, field))
        p.bind_out(0, 1, ref(output[1]), None)
        p.dispatch((size[0]+7)//8, (size[1]+7)//8, 1)
        p.bind_out(0, 1, (P*1)(), None)
        p.bind(0, 3, (P*3)())
        return output[0]

    vectors = None
    if flow:
        size = (w+7)//8, (h+7)//8
        vectors = run(1, size, p.pool.get(p, "vectors", lambda: target(*size, 10)))
    out = p.pool.get(p, "interpolated", lambda: target(w, h, p.target_format))
    return run(2 if flow else 0, (w, h), out, vectors)
