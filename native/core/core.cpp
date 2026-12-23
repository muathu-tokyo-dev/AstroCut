#include "api.hpp"

// Increment the ABI when a signature or ownership contract changes.
AC_API int ac_version() noexcept { return 1; }

#include <algorithm>
#include <cmath>
#include <emmintrin.h>

// Match the NumPy strip exactly: float pan/gain, double bus coefficients,
// one rounding into the float output per channel. Never fuse multiply/add.
AC_API int ac_mix(float* out, const float* in, int n, const float* automation,
                  float gain, const float* pan, const double* post) noexcept {
    if (!out || !in || !post || !pan || n < 0 || n > (1<<26)) return 0;
    for (int i = 0; i < n; ++i) {
        float g = automation ? automation[i] : gain;
        float l = in[2*i]*g*std::min(1.f, 1.f-pan[i]);
        float r = in[2*i+1]*g*std::min(1.f, 1.f+pan[i]);
        out[2*i] += l*post[0] + r*post[2];
        out[2*i+1] += l*post[1] + r*post[3];
    }
    return 1;
}

AC_API int ac_pcm(const float* in, std::int16_t* out, int n) noexcept {
    if (!in || !out || n < 0) return 0;
    auto pack = [](const float* p) {
        __m128 x = _mm_loadu_ps(p);
        x = _mm_and_ps(x, _mm_cmpord_ps(x, x));
        x = _mm_min_ps(_mm_set1_ps(1),_mm_max_ps(_mm_set1_ps(-1),x));
        return _mm_cvttps_epi32(_mm_mul_ps(x,_mm_set1_ps(32767)));
    };
    int i = 0;
    for (; n-i >= 8; i+=8)
        _mm_storeu_si128(reinterpret_cast<__m128i*>(out+i),
                         _mm_packs_epi32(pack(in+i),pack(in+i+4)));
    for (; i<n; ++i)
        out[i] = std::isnan(in[i]) ? 0 : static_cast<std::int16_t>(
            std::clamp(in[i], -1.f, 1.f)*32767.f);
    return 1;
}

AC_API int ac_matte(Byte* dst, const Byte* matte, int n, int flags) noexcept {
    if (!dst || !matte || n < 1 || n > (1<<26) || flags < 0 || flags > 3) return 0;
    for (int i = 0; i < n; ++i, dst+=4, matte+=4) {
        unsigned a = flags & 1 ? (19*matte[0]+183*matte[1]+54*matte[2]+128)>>8 : matte[3];
        if (flags & 2) a = 255-a;
        for (int c = 0; c < 4; ++c)
            dst[c] = (dst[c]*a + 127)/255;
    }
    return 1;
}

// Only process the bounding rectangle. The mask is one byte per BGRA pixel.
AC_API int ac_mask(Byte* dst, const Byte* fx, const Byte* mask, int width, int height,
                   int x, int y, int w, int h) noexcept {
    if (!dst || !fx || !mask || width < 1 || height < 1 ||
        static_cast<long long>(width)*height > (1<<26) ||
        x < 0 || y < 0 || w < 1 || h < 1 || x > width-w || y > height-h) return 0;
    for (int row = y; row < y+h; ++row) {
        int end = row*width + x+w;
        for (int i = row*width+x; i < end; ++i) {
            unsigned a = mask[i];
            if (!a) continue;
            for (int j = i*4; j < i*4+4; ++j)
                dst[j] = (dst[j]*(255-a) + fx[j]*a + 127)/255;
        }
    }
    return 1;
}

// LUT construction stays in the renderer to share gamma quantisation.
AC_API int ac_film(Byte* dst, const Byte* src, const Byte* table, int bytes) noexcept {
    if (!dst || !src || !table || bytes < 4 || bytes % 4) return 0;
    for (int i=0; i<bytes; ++i)
        dst[i] = table[dst[i]*256+src[i]];
    return 1;
}

// Blend arbitrary opacity in the same float32 order as the reference.
// Keep the original alpha (or force 255 for an opaque blit).
AC_API int ac_adjust(Byte* dst, const Byte* fx, int n, float a, float b, int opaque) noexcept {
    if (!dst || !fx || n < 1 || n > (1<<26) || !(a>=0 && a<=1 && b>=0 && b<=1)) return 0;
    const __m128 left = _mm_set1_ps(a), right = _mm_set1_ps(b);
    const __m128i zero = _mm_setzero_si128();
    auto mix = [&](const __m128i u, const __m128i v) {
        auto x = _mm_mul_ps(_mm_cvtepi32_ps(u),left);
        auto y = _mm_mul_ps(_mm_cvtepi32_ps(v),right);
        return _mm_cvttps_epi32(_mm_add_ps(_mm_add_ps(x,y),_mm_set1_ps(.5f)));
    };
    auto pair = [&](const __m128i u, const __m128i v) {
        auto lo = mix(_mm_unpacklo_epi16(u,zero),_mm_unpacklo_epi16(v,zero));
        auto hi = mix(_mm_unpackhi_epi16(u,zero),_mm_unpackhi_epi16(v,zero));
        return _mm_packs_epi32(lo,hi);
    };
    const auto mask = _mm_set1_epi32(0x00ffffff);
    int i = 0;
    for (; i+4<=n; i+=4) {
        auto p = reinterpret_cast<__m128i*>(dst+i*4);
        auto x = _mm_loadu_si128(p);
        auto y = _mm_loadu_si128(reinterpret_cast<const __m128i*>(fx+i*4));
        auto lo = pair(_mm_unpacklo_epi8(x,zero),_mm_unpacklo_epi8(y,zero));
        auto hi = pair(_mm_unpackhi_epi8(x,zero),_mm_unpackhi_epi8(y,zero));
        auto rgb = _mm_and_si128(mask,_mm_packus_epi16(lo,hi));
        auto alpha = _mm_andnot_si128(mask,opaque ? _mm_set1_epi32(-1) : x);
        _mm_storeu_si128(p,_mm_or_si128(rgb,alpha));
    }
    for (; i<n; ++i) {
        for (int k=i*4; k<i*4+3; ++k)
            dst[k] = static_cast<Byte>(dst[k]*a + fx[k]*b + .5f);
        if (opaque) dst[i*4+3] = 255;
    }
    return 1;
}

// Unrotated masks are separable up to the distance operation. The caller
// supplies the original cropped pixel centres and both rounded feather terms.
template<bool Ellipse>
static void raster(Byte* dst, const float* x, const float* y, int w, int h,
                   float top, float span, float opacity, bool invert) noexcept {
    for (int j=0; j<h; ++j) {
        const float yy = y[j];
        for (int i=0; i<w; ++i) {
            const float xx = x[i];
            float d = Ellipse ? std::sqrt(xx*xx + yy*yy) : std::max(std::abs(xx), std::abs(yy));
            float t = std::clamp((top-d)/span, 0.f, 1.f);
            float a = t*t*(3.f-2.f*t);
            if (invert) a = 1.f-a;
            dst[i] = static_cast<Byte>(std::clamp(a*opacity*255.f+.5f,0.f,255.f));
        }
        dst += w;
    }
}

AC_API int ac_shape(Byte* dst, const float* x, const float* y, int w, int h,
                    float top, float span, float opacity, int flags) noexcept {
    if (!dst || !x || !y || w<=0 || h<=0 || w>32768 || h>32768 ||
        !std::isfinite(top) || !std::isfinite(span) || span<=0 ||
        !(opacity>=0 && opacity<=1)) return 0;
    for (int i=0; i<w; ++i) if (!std::isfinite(x[i])) return 0;
    for (int j=0; j<h; ++j) if (!std::isfinite(y[j])) return 0;
    auto fn = flags & 1 ? raster<true> : raster<false>;
    fn(dst,x,y,w,h,top,span,opacity,flags & 2);
    return 1;
}

#include <cstring>

namespace {
inline __m128 read_bgra(const Byte* p) noexcept {
    int pixel;
    std::memcpy(&pixel, p, 4);
    auto zero = _mm_setzero_si128();
    auto words = _mm_unpacklo_epi8(_mm_cvtsi32_si128(pixel), zero);
    return _mm_div_ps(_mm_cvtepi32_ps(_mm_unpacklo_epi16(words,zero)), _mm_set1_ps(255.f));
}

inline void write_bgra(Byte* dst, __m128 rgba) noexcept {
    auto x = _mm_add_ps(_mm_mul_ps(rgba, _mm_set1_ps(255.f)), _mm_set1_ps(.5f));
    auto ints = _mm_cvttps_epi32(x);
    auto words = _mm_packs_epi32(ints,ints);
    int pixel = _mm_cvtsi128_si32(_mm_packus_epi16(words,words));
    std::memcpy(dst, &pixel, 4);
}
}

// Premultiplied source-over, then the optional border. Preserve float32
// operation order through the final quantisation, including alpha.
AC_API int ac_transition(Byte* dst, const Byte* src, const float* mask,
                         const float* edge, const float* color, int n) noexcept {
    if (!dst || !src || !mask || !color || n < 1 || n > (1<<26)) return 0;
    const auto one = _mm_set1_ps(1.f);
    const auto border = _mm_loadu_ps(color);
    for (int i=0; i<n; ++i, dst+=4, src+=4) {
        const float a = mask[i], b = edge ? edge[i] : 0.f;
        if (b == 0.f) {
            if (a == 0.f) continue;
            if (a == 1.f && src[3] == 255) {
                std::memcpy(dst,src,4);
                continue;
            }
        }
        auto layer = _mm_mul_ps(read_bgra(src), _mm_set1_ps(a));
        auto coverage = _mm_shuffle_ps(layer,layer,_MM_SHUFFLE(3,3,3,3));
        auto mixed = _mm_add_ps(layer,_mm_mul_ps(read_bgra(dst),_mm_sub_ps(one,coverage)));
        if (b > 0.f)
            mixed = _mm_add_ps(_mm_mul_ps(border,_mm_set1_ps(b)),
                               _mm_mul_ps(mixed,_mm_set1_ps(1.f-b)));
        write_bgra(dst,mixed);
    }
    return 1;
}
