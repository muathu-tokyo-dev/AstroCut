"""Main10 export shaders. HDR working RGB is linear BT.2020, one unit = 203 cd/m²."""
from functools import lru_cache

# ITU-R BT.2100 PQ and HLG (1000 nit reference display, gamma 1.2).
# SDR inputs are display-referred, using a 2.4 power law with zero black.
TRANSFER = b"""
static const float3 k2020 = float3(.2627,.6780,.0593);
static const float a=.17883277, b=.28466892, c=.55991073;
static const float m1=2610./16384, m2=2523./32, c1=3424./4096, c2=2413./128, c3=2392./128;
float3 fromSignal(float3 x, uint trc) {
    x=saturate(x);
    if(trc==16) {
        float3 p=pow(x,1/m2);
        return (10000./203)*pow(max(p-c1,0)/(c2-c3*p),1/m1);
    }
    if(trc==18) {
        float3 E=x<=.5 ? x*x/3 : (exp((x-c)/a)+b)/12;
        return (1000./203)*E*pow(dot(k2020,E),.2);
    }
    return mul(float3x3(.627404,.329283,.043313, .069097,.91954,.011363,
                        .016391,.088013,.895596),pow(x,2.4));
}
float3 toSignal(float3 x, uint trc) {
    if(trc==16) {
        float3 p=pow(saturate(x*(203./10000)),m1);
        return pow((c1+c2*p)/(1+c3*p),m2);
    }
    if(trc==18) {
        float3 D=saturate(x*(203./1000));
        float3 E=D*pow(max(dot(k2020,D),1e-9),-1./6);
        return saturate(E<=1./12 ? sqrt(3*E) : a*log(max(12*E-b,1e-8))+c);
    }
    // Luminance shoulder above 0.75 diffuse white. Preserve ratios before gamut clipping.
    float L=dot(x,k2020), z=max(L-.75,0);
    x*= (L-z+z/(1+4*z))/max(L,1e-9);
    return pow(saturate(mul(float3x3(1.660491,-.587641,-.07285, -.12455,1.1329,-.00835,
                         -.018151,-.100579,1.11873),x)),1./2.4);
}
"""

# A normalized tone table, then a full precision 4096-entry RGB curve/wheel
# table. Keep the packed HSL/selective parameters at the preview offsets.
TABLE = 1427
WORDS = TABLE + 6*4096


@lru_cache(maxsize=32)
def tables(tone, grade):
    import numpy as np
    from .color import _tone_lut
    first = _tone_lut(*tone, n=4096)[:, ::-1]
    second = np.frombuffer(grade, '<f4').reshape(-1, 3) if grade else np.linspace(
        0, 1, 4096, dtype=np.float32)[:, None].repeat(3, axis=1)
    return np.asarray([first, second], dtype='<f4').tobytes()


@lru_cache(maxsize=1)
def hlg_screen_code():
    """Plain P010 HLG on SDR. Keep the same BT.2100 transfer as FP16."""
    from .gpu_d3d11 import compile_cs
    return compile_cs(TRANSFER + b"""
    Texture2D<float> Y : register(t0);
    Texture2D<float2> UV : register(t1);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> dst : register(u0);
    cbuffer Frame : register(b0) {
        float2 visible; float2 padded; uint matrixCode; uint flip; uint sourceTrc; uint targetTrc;
    };
    [numthreads(16,16,1)]
    void main(uint3 id: SV_DispatchThreadID) {
        uint w,h; dst.GetDimensions(w,h);
        if(id.x>=w || id.y>=h) return;
        float2 pos=(id.xy+.5)*visible/float2(w,h);
        float y=(Y.SampleLevel(linearClamp,clamp(pos,.5,visible-.5)/padded,0)*(65535./256)-16)/219;
        float2 uv=(UV.SampleLevel(linearClamp,clamp(pos,1.,visible-1.)/padded,0)*(65535./256)-128)/224;
        float3 x=float3(y+2*(1-k2020.r)*uv.y,0,y+2*(1-k2020.b)*uv.x);
        x.g=(y-dot(x,k2020))/k2020.g;
        dst[id.xy]=float4(toSignal(fromSignal(x,18),0),1);
    }
    """, "hlg_screen")


@lru_cache(maxsize=1)
def color_code():
    from .gpu_d3d11 import compile_cs
    return compile_cs(TRANSFER + b"""
    Texture2D<float> Y : register(t0);
    Texture2D<float2> UV : register(t1);
    StructuredBuffer<uint> curve : register(t2);
    Texture3D<float4> look : register(t3);
    Texture2D<float4> composite : register(t4);
    SamplerState linearClamp : register(s0);
    RWTexture2D<float4> dst : register(u0);
    cbuffer Frame : register(b0) {
        float2 visible; float2 padded; uint matrixCode; uint flip; uint sourceTrc; uint targetTrc;
    };
    cbuffer Tile : register(b1) {
        float2 tileOrigin; float2 canvas; float2 inverseScale; float2 center; float2 anchor;
    };
    float param(uint i) { return asfloat(curve[i]); }
    float knot(uint channel, float x) {
        uint start=782+129*channel, n=(uint)param(start);
        if (!n) return .5;
        uint lo=0, hi=n-1;
        [loop] while (lo+1<hi) {
            uint mid=(lo+hi)/2;
            if (x<param(start+1+2*mid)) hi=mid;
            else lo=mid;
        }
        uint i=start+1+2*lo, j=start+1+2*hi;
        return lerp(param(i+1),param(j+1),saturate((x-param(i))/max(param(j)-param(i),1e-8)));
    }
    float3 hsv(float3 x) {
        float v=max(x.r,max(x.g,x.b)), d=v-min(x.r,min(x.g,x.b));
        float h=v==x.r ? x.g-x.b : v==x.g ? x.b-x.r+2*d : x.r-x.g+4*d;
        return float3(frac(h/max(6*d,1e-7)),d/max(v,1e-7),v);
    }
    float3 rgb(float3 v) {
        float3 h=abs(frac(v.x+float3(0,2.0/3,1.0/3))*6-3);
        return saturate(v.z)*lerp(float3(1,1,1),saturate(h-1),saturate(v.y));
    }
    float3 table(float3 x, uint base) {
        float3 pos=saturate(x)*4095;
        uint3 i=base+3*min((uint3)pos,4094)+uint3(0,1,2);
        return lerp(float3(param(i.x),param(i.y),param(i.z)),
                    float3(param(i.x+3),param(i.y+3),param(i.z+3)),pos-min(floor(pos),4094));
    }
    float3 grade(float3 x, float2 pos) {
        uint flags=curve[512];
        if(flags==16) return x;
        if(!(flags&32)) {
            uint3 i=(uint3)round(saturate(x)*255);
            return float3(curve[i.r]&255,curve[i.g]&255,curve[i.b]&255)/255;
        }
        x=table(x,1427);
        if(flags&1) {
            float3 v=hsv(x);
            float s=v.y*255;
            uint i=min((uint)s,254);
            v.y=lerp(curve[i]>>24,curve[i+1]>>24,s-i)/255;
            x=rgb(v);
        }
        if(flags&2 && curve[513]) x=lerp(x,look.SampleLevel(linearClamp,(x*63+.5)/64,0).rgb,param(513));
        x=table(x,1427+4096*3);
        if(flags&8) {
            float3 v=hsv(x);
            float h=v.x;
            v.y*=8*knot(0,h)*knot(3,dot(x,float3(.2126,.7152,.0722)))*knot(4,v.y);
            v.x+=knot(1,h)-.5;
            if(v.y>1e-5) v.z*=2*knot(2,h);
            x=rgb(v);
        }
        if(flags&4) {
            float3 v=hsv(x);
            float hue=abs(frac(v.x-param(772)/360+.5)-.5)*360;
            float width=param(773)*.5, soft=max(.00001,param(777)*.01);
            float l=dot(x,float3(.299,.587,.114));
            float m=1-smoothstep(width,width+max(1,width*soft),hue);
            m*=smoothstep(-.08*soft,.08*soft,v.y-param(774)*.01);
            m*=smoothstep(-.06*soft,.06*soft,l-param(775)*.01);
            m*=1-smoothstep(-.06*soft,.06*soft,l-param(776)*.01);
            v.x+=param(778)/360*m;
            v.y*=lerp(1,param(779)*.01,m);
            v.z*=exp2(param(780)*m);
            x=param(781)>=.5 ? m.xxx : lerp(x,rgb(v),m);
        }
        if(flags&2) x=saturate(x*clamp(1-param(514)*smoothstep(.45,1.25,length(pos)*.8660254),0,2));
        if(flags&64) {
            uint3 i=515+(uint3)round(x*255);
            x=float3(curve[i.r],curve[i.g],curve[i.b])/255;
        }
        return x;
    }
    [numthreads(16,16,1)]
    void main(uint3 tid: SV_DispatchThreadID) {
        uint w,h; dst.GetDimensions(w,h);
        if(tid.x>=w || tid.y>=h) return;
        float2 extent=float2(w,h);
        if(matrixCode==2) {
            float4 base=composite[tid.xy];
            float3 y=grade(targetTrc ? toSignal(base.rgb,targetTrc) : base.rgb,tid.xy*2./extent-1);
            dst[tid.xy]=float4(lerp(base.rgb,targetTrc ? fromSignal(y,targetTrc) : y,visible.x),base.a);
            return;
        }
        uint2 px=uint2((flip&1) ? w-1-tid.x : tid.x,(flip&2) ? h-1-tid.y : tid.y);
        if (matrixCode&32) {
            // One 2x2 block per covered canvas pixel. Evaluate the same
            // neighbors before nonlinear grading and HDR conversion.
            extent=canvas;
            float2 d=tileOrigin+float2(tid.xy/2)+.5-center;
            float2 q=d*inverseScale+anchor;
            px=uint2(clamp(floor(q-.5)+float2(tid.xy&1),0,extent-1));
        }
        float2 pos=(px+.5)*visible/extent;
        float scale=(matrixCode&16) ? 65535./256 : 255;
        float y=(Y.SampleLevel(linearClamp,clamp(pos,.5,visible-.5)/padded,0)*scale-16)/219;
        float2 uv=(UV.SampleLevel(linearClamp,clamp(pos,1.,visible-1.)/padded,0)*scale-128)/224;
        float3 k=(matrixCode&8) ? k2020 : (matrixCode&1) ? float3(.2126,.7152,.0722) : float3(.299,.587,.114);
        float3 x=float3(y+2*(1-k.r)*uv.y,0,y+2*(1-k.b)*uv.x);
        x.g=(y-dot(x,k))/k.g;
        x=grade(saturate(x),px*2./extent-1);
        if(sourceTrc || targetTrc) x=fromSignal(x,sourceTrc);
        if(sourceTrc && !targetTrc) x=toSignal(x,0);
        dst[tid.xy]=float4(x,1);
    }
    """, "color16")


@lru_cache(maxsize=3)
def encode_code(trc):
    from .gpu_d3d11 import compile_cs
    return compile_cs(TRANSFER + (b"""
    Texture2D<float4> src : register(t0);
    RWTexture2D<float> y : register(u0);
    RWTexture2D<float2> uv : register(u1);
    [numthreads(16,16,1)]
    void main(uint3 id : SV_DispatchThreadID) {
        uint2 pos=id.xy*2;
        uint w,h; src.GetDimensions(w,h);
        if(pos.x>=w || pos.y>=h) return;
        const uint trc=%d;
        float3 k=trc ? k2020 : float3(.2126,.7152,.0722);
        float2 chroma=0;
        [unroll] for(uint i=0;i<4;i++) {
            uint2 p=pos+uint2(i%%2,i/2);
            float3 x=trc ? toSignal(src[p].rgb,trc) : saturate(src[p].rgb);
            float l=dot(x,k);
            y[p]=(64+round(l*876))*64/65535;
            chroma+=(x.br-l)/(1-k.br);
        }
        uv[pos/2]=(512+round(chroma*112))*64/65535;
    }
    """ % trc), "export_p010" + (str(trc) if trc else ""))
