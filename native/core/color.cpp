#include "api.hpp"

// The caller supplies contiguous BGR pixels, a 64^3 BGR cube and distinct
// output storage. Match NumPy's three six-bit indices, with no interpolation.
AC_API int ac_cube_v1(const Byte* src, const Byte* cube, Byte* out, int pixels) noexcept {
    if (!src || !cube || !out || pixels <= 0 || pixels > (1 << 26)) return 0;
    for (int i = 0; i < pixels; ++i, src += 3, out += 3) {
        const auto index = ((src[0] >> 2) << 12) | ((src[1] >> 2) << 6) | (src[2] >> 2);
        const auto* color = cube + 3 * index;
        out[0] = color[0];
        out[1] = color[1];
        out[2] = color[2];
    }
    return 1;
}

// The mask is a finite float32 value in [0, 2] per channel. Truncate
// the clamped float product just like NumPy's astype(uint8).
AC_API int ac_vignette_v1(const Byte* src, const float* mask, Byte* out, int count) noexcept {
    if (!src || !mask || !out || count <= 0 || count > (1 << 28)) return 0;
    for (int i = 0; i < count; ++i) {
        const float x = src[i] * mask[i];
        out[i] = x > 0.f ? static_cast<Byte>(x < 255.f ? x : 255.f) : 0;
    }
    return 1;
}
