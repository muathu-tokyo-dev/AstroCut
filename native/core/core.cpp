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
