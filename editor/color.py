"""Chỉnh màu kiểu Lumetri: cân bằng trắng, phơi sáng, tương phản, vùng sáng/tối, bão hòa, LUT .cube, vignette."""
from __future__ import annotations

from functools import lru_cache
import os

import cv2
import numpy as np

LUMETRI_DEFAULTS = {
    "temperature": 0.0, "tint": 0.0, "exposure": 0.0, "contrast": 0.0,
    "highlights": 0.0, "shadows": 0.0, "whites": 0.0, "blacks": 0.0,
    "saturation": 100.0, "vibrance": 0.0, "vignette": 0.0, "lut": "", "lut_intensity": 100.0,
    # HSL Secondary: key (hue centre / width in degrees, min saturation %, luma range %, softness %) + correction
    "hsl_hue": 30.0, "hsl_width": 0.0, "hsl_sat_min": 15.0, "hsl_lum_min": 0.0, "hsl_lum_max": 100.0,
    "hsl_soft": 50.0, "hsl_hue_shift": 0.0, "hsl_saturation": 100.0, "hsl_exposure": 0.0, "hsl_show_mask": 0.0,
}
HSL_KEY_PARAMS = ("hsl_hue", "hsl_width", "hsl_sat_min", "hsl_lum_min", "hsl_lum_max", "hsl_soft")
HSL_CORRECTIONS = ("hsl_hue_shift", "hsl_saturation", "hsl_exposure", "hsl_show_mask")

PRESETS = {
    "Original": {},
    "Warm": {"temperature": 35, "tint": 5, "saturation": 110, "contrast": 8},
    "Cool Blue": {"temperature": -35, "tint": -4, "saturation": 95, "contrast": 10},
    "Cinematic": {"temperature": 12, "contrast": 22, "highlights": -25, "shadows": 18, "saturation": 85,
                 "vignette": 35, "blacks": 10},
    "Vivid": {"saturation": 135, "vibrance": 30, "contrast": 15},
    "Black & White": {"saturation": 0, "contrast": 25},
    "Vintage": {"temperature": 25, "saturation": 70, "blacks": 25, "contrast": -10, "vignette": 30},
    "Bright & Clean": {"exposure": 0.35, "shadows": 25, "highlights": -15, "saturation": 105},
    "Moody Dark": {"exposure": -0.4, "contrast": 30, "temperature": -15, "saturation": 80, "vignette": 45},
}


# Curves: list of [x, y] points (0..1) per channel; Color Wheels: [dx, dy, lum] (unit disc, lum -1..1)
CURVE_KEYS = ("curve_master", "curve_red", "curve_green", "curve_blue")
WHEEL_KEYS = ("wheel_shadows", "wheel_midtones", "wheel_highlights")
GRADE_KEYS = CURVE_KEYS + WHEEL_KEYS
_WHEEL_GAIN = 0.35


def curve_is_identity(pts) -> bool:
    return not pts or all(abs(x - y) < 1e-4 for x, y in pts) and len(pts) <= 2


def wheel_is_identity(w) -> bool:
    return not w or all(abs(float(v)) < 1e-4 for v in w)


def curve_values(pts, n: int = 256) -> np.ndarray:
    """Monotone cubic (Fritsch–Carlson) through the points, sampled at n steps of 0..1."""
    x = np.linspace(0.0, 1.0, n)
    if curve_is_identity(pts):
        return x
    pts = sorted((float(a), float(b)) for a, b in pts)
    if pts[0][0] > 0:
        pts.insert(0, (0.0, pts[0][1]))
    if pts[-1][0] < 1:
        pts.append((1.0, pts[-1][1]))
    xs = np.array([p[0] for p in pts])
    ys = np.array([p[1] for p in pts])
    keep = np.concatenate([[True], np.diff(xs) > 1e-6])
    xs, ys = xs[keep], ys[keep]
    if len(xs) < 2:
        return np.full(n, ys[0] if len(ys) else 0.0)
    h = np.diff(xs)
    delta = np.diff(ys) / h
    m = np.empty(len(xs))
    m[0], m[-1] = delta[0], delta[-1]
    for i in range(1, len(xs) - 1):
        if delta[i - 1] * delta[i] <= 0:
            m[i] = 0.0
        else:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
    i = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, len(xs) - 2)
    t = (x - xs[i]) / h[i]
    t2, t3 = t * t, t * t * t
    y = ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * m[i]
         + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h[i] * m[i + 1])
    return np.clip(y, 0.0, 1.0)


def wheel_tint(dx: float, dy: float) -> np.ndarray:
    """Zero-mean RGB shift for a wheel offset; hue angle is counter-clockwise from 3 o'clock."""
    r = min(1.0, float(np.hypot(dx, dy)))
    if r < 1e-6:
        return np.zeros(3)
    hue = (np.degrees(np.arctan2(dy, dx)) % 360.0) / 60.0
    c = np.array([max(0.0, min(1.0, abs((hue + k) % 6 - 3) - 1)) for k in (0.0, 4.0, 2.0)])  # r, g, b
    return (c - c.mean()) * r


def grade_lut(d: dict, *, n=256) -> np.ndarray | None:
    """Byte BGR for the editor, normalized float RGB for Main10."""
    d = d or {}
    curves = {k: d.get(k) for k in CURVE_KEYS}
    wheels = {k: d.get(k) for k in WHEEL_KEYS}
    if all(curve_is_identity(v) for v in curves.values()) and all(wheel_is_identity(v) for v in wheels.values()):
        return None
    x = np.linspace(0.0, 1.0, n)
    master = curve_values(curves["curve_master"], n)
    out = []
    for ch, key in enumerate(("curve_red", "curve_green", "curve_blue")):
        y = np.interp(master, x, curve_values(curves[key], n))
        shift = np.zeros_like(y)
        for wk, weight in (("wheel_shadows", (1 - y) ** 2), ("wheel_midtones", 4 * y * (1 - y)),
                           ("wheel_highlights", y ** 2)):
            w = wheels[wk]
            if wheel_is_identity(w):
                continue
            dx, dy, lum = (list(w) + [0, 0, 0])[:3]
            shift += weight * _WHEEL_GAIN * (wheel_tint(dx, dy)[ch] + float(lum))
        out.append(np.clip(y + shift, 0.0, 1.0))
    if n != 256:
        return np.stack(out, axis=-1).astype("<f4")
    r, g, b = out
    return np.clip(np.stack([b, g, r], axis=-1) * 255.0 + 0.5, 0, 255).astype(np.uint8).reshape(256, 1, 3)


def hsl_active(p: dict) -> bool:
    if float(p["hsl_width"]) <= 0:
        return False
    return any(abs(float(p[k]) - float(LUMETRI_DEFAULTS[k])) > 1e-6 for k in HSL_CORRECTIONS)


def _ramp(x, a, b):
    """0 below a, 1 above b, smooth in between (a == b gives a hard step)."""
    if b - a < 1e-6:
        return (x >= a).astype(np.float32)
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def hsl_mask(bgr: np.ndarray, p: dict) -> np.ndarray:
    """Float mask 0..1 of the pixels selected by the HSL Secondary key."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV_FULL).astype(np.float32)
    hue = hsv[:, :, 0] * (360.0 / 256.0)
    sat = hsv[:, :, 1] / 255.0
    lum = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    half = float(p["hsl_width"]) / 2.0
    soft = max(0.0, float(p["hsl_soft"]) / 100.0)
    dist = np.abs((hue - float(p["hsl_hue"]) + 180.0) % 360.0 - 180.0)
    fall = max(1.0, half * soft)
    mh = 1.0 - _ramp(dist, half, half + fall)
    smin = float(p["hsl_sat_min"]) / 100.0
    ms = _ramp(sat, smin - 0.08 * soft, smin + 0.08 * soft)
    lo, hi = float(p["hsl_lum_min"]) / 100.0, float(p["hsl_lum_max"]) / 100.0
    e = 0.06 * soft
    ml = _ramp(lum, lo - e, lo + e) * (1.0 - _ramp(lum, hi - e, hi + e))
    return mh * ms * ml


def apply_hsl_secondary(bgr: np.ndarray, p: dict) -> np.ndarray:
    m = hsl_mask(bgr, p)
    if float(p["hsl_show_mask"]) >= 0.5:      # key preview: selected = white
        g = np.clip(m * 255.0 + 0.5, 0, 255).astype(np.uint8)
        return cv2.merge([g, g, g])
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV_FULL).astype(np.float32)
    shift = float(p["hsl_hue_shift"]) * 256.0 / 360.0
    hsv[:, :, 0] = (hsv[:, :, 0] + shift * m) % 256.0
    hsv[:, :, 1] = hsv[:, :, 1] * (1.0 + (float(p["hsl_saturation"]) / 100.0 - 1.0) * m)
    hsv[:, :, 2] = hsv[:, :, 2] * np.power(2.0, float(p["hsl_exposure"]) * m)
    hsv = np.clip(hsv, 0, 255).astype(np.uint8)
    fixed = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR_FULL).astype(np.float32)
    # blend by the mask so unselected pixels stay bit-exact (the HSV round trip alone would shift them)
    m3 = m[:, :, None]
    return np.clip(bgr.astype(np.float32) * (1.0 - m3) + fixed * m3 + 0.5, 0, 255).astype(np.uint8)


def match_curves(cur_bgr: np.ndarray, ref_bgr: np.ndarray, existing: dict) -> dict:
    """Color Match: per-channel mean/std transfer from the reference, folded into the R/G/B curves."""
    out = {}
    xs = np.linspace(0.0, 1.0, 256)
    for ch, key in ((2, "curve_red"), (1, "curve_green"), (0, "curve_blue")):
        c = cur_bgr[:, :, ch].astype(np.float32) / 255.0
        r = ref_bgr[:, :, ch].astype(np.float32) / 255.0
        gain = float(np.clip(r.std() / max(c.std(), 1e-3), 0.5, 2.0))
        off = float(r.mean() - gain * c.mean())
        old = curve_values(existing.get(key))
        pts = []
        for x in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = float(np.interp(x, xs, old))
            pts.append([x, round(float(np.clip(gain * y + off, 0.0, 1.0)), 4)])
        out[key] = None if curve_is_identity(pts) else pts
    return out


def match_samples(image, rect):
    """Normalized rectangle on an 8-bit SDR frame. Exclude alpha, black bars and clipped lights."""
    h, w = image.shape[:2]
    x, y, right, bottom = np.clip(rect, 0, 1)
    region = image[round(y*h):round(bottom*h), round(x*w):round(right*w)]
    bgr = region[:, :, :3]
    valid = (bgr.max(2) > 8) & (bgr.max(2) < 251)
    if region.shape[2] == 4:
        valid &= region[:, :, 3] == 255
    pixels = bgr[valid]
    if len(pixels) < 128:
        raise ValueError("Too few usable pixels. Select a larger opaque region.")
    sample = pixels[::max(1, len(pixels)//100000)].astype(float)
    luma = sample @ [.0722, .7152, .2126]
    lo, hi = np.percentile(luma, [10, 90])
    if hi-lo < 12:
        raise ValueError("Flat region. Include more shadows and highlights.")
    return sample, luma


def region_grade(current, reference, target_box, ref_box, existing, amount, legacy=False):
    """Fit channel percentiles, with a neutral midtone anchor when both samples have one."""
    if amount == 0:
        return dict(existing)
    target, ty = match_samples(current, target_box)
    ref, ry = match_samples(reference, ref_box)
    tn = target[(np.ptp(target, axis=1) <= 24) & (ty > 40) & (ty < 215)]
    rn = ref[(np.ptp(ref, axis=1) <= 24) & (ry > 40) & (ry < 215)]
    old_mode = match_curves(target[:, None], ref[:, None], existing) if legacy else {}
    result = dict(existing)
    xs = np.linspace(0., 1., 256)
    for i, key in enumerate(("curve_blue", "curve_green", "curve_red")):
        old = curve_values(existing.get(key))
        if legacy:
            full = curve_values(old_mode[key])
        else:
            q = [5, 20, 35, 50, 65, 80, 95]
            a, b = (np.percentile(sample[:, i], q) for sample in (target, ref))
            if np.ptp(a) < 8:
                continue
            gain = np.clip((b[-1]-b[0])/(a[-1]-a[0]), .5, 2.)
            offset = np.median(b - gain*a)
            if min(len(tn), len(rn)) >= 32:
                anchor = np.median(rn[:, i]) - gain*np.median(tn[:, i])
                offset += .25 * np.clip(anchor-offset, -12, 12)
            full = np.clip(old*gain + offset/255., 0., 1.)
        values = old + (full-old) * (amount/100.)
        knots = sorted({*np.linspace(0., 1., 17), *(x for x, y in existing.get(key) or [])})
        result[key] = [[float(x), float(np.interp(x, xs, values))] for x in knots]
    return result


def lumetri_params(d: dict) -> dict:
    p = dict(LUMETRI_DEFAULTS)
    p.update({k: v for k, v in (d or {}).items() if k in LUMETRI_DEFAULTS})
    return p


SELECTIVE = {"curve_hue_sat": "Hue vs Sat", "curve_hue_hue": "Hue vs Hue",
             "curve_hue_luma": "Hue vs Luma", "curve_luma_sat": "Luma vs Sat",
             "curve_sat_sat": "Sat vs Sat"}


def selective_active(d):
    return d and not d.get("bypass_selective") and any(
        abs(y - .5) > 1e-6 for key in SELECTIVE for _, y in d.get(key, []))


def selective_values(key, pts, x):
    xp, yp = np.asarray(pts, dtype=np.float32).T
    if key.startswith("curve_hue_"):
        yp[-1] = yp[0]  # red is one position on the circle
    return np.interp(x, xp, yp).astype(np.float32)


def selective_grade(img, d):
    """Sample every curve from the same SDR input. Neutral is 0.5."""
    rgb = img.astype(np.float32) / 255.
    hsv = cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV)
    hue, sat, value = cv2.split(hsv)
    hue /= 360.
    gain = 1.
    shift = 0.
    for key in SELECTIVE:
        pts = d.get(key)
        if not pts or all(abs(y-.5) < 1e-6 for _, y in pts):
            continue
        if key == "curve_luma_sat":
            x = rgb[:,:,2]*.2126 + rgb[:,:,1]*.7152 + rgb[:,:,0]*.0722
        else:
            x = sat if key == "curve_sat_sat" else hue
        y = selective_values(key, pts, x)
        if key == "curve_hue_hue":
            shift = y-.5
        elif key == "curve_hue_luma":
            value *= np.where(sat > 1e-5, y*2, 1.)
        else:
            gain = gain * (y*2)
    hsv[:,:,0] = ((hue + shift) % 1.) * 360.
    hsv[:,:,1] = np.clip(sat*gain, 0., 1.)
    hsv[:,:,2] = np.clip(value, 0., 1.)
    return np.rint(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)*255).astype(np.uint8)


def is_identity(d: dict) -> bool:
    if selective_active(d):
        return False
    p = lumetri_params(d)
    for k, v in LUMETRI_DEFAULTS.items():
        if k in ("lut_intensity",) or k in HSL_KEY_PARAMS or k in HSL_CORRECTIONS:
            continue
        if k == "lut":
            if p["lut"]:
                return False
            continue
        if abs(float(p[k]) - float(v)) > 1e-6:
            return False
    if hsl_active(p):
        return False
    d = d or {}
    return all(curve_is_identity(d.get(k)) for k in CURVE_KEYS) and \
        all(wheel_is_identity(d.get(k)) for k in WHEEL_KEYS)


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


@lru_cache(maxsize=256)
def _tone_lut(temperature, tint, exposure, contrast, highlights, shadows, whites, blacks, *, n=256) -> np.ndarray:
    x = np.arange(n, dtype=np.float32) / (n - 1)
    y = x * (2.0 ** exposure)
    c = contrast / 100.0
    y = (y - 0.5) * (1 + c) + 0.5
    y = y + highlights / 100.0 * 0.3 * _smooth(0.45, 1.0, y) * (1 - 0.3 * _smooth(0.9, 1.0, y))
    y = y + shadows / 100.0 * 0.3 * (1 - _smooth(0.0, 0.5, y))
    y = y + whites / 100.0 * 0.18 * y
    y = y + blacks / 100.0 * 0.18 * (1 - y)
    T = temperature / 100.0
    G = tint / 100.0
    r = y * (1 + 0.16 * T) * (1 + 0.06 * G)
    g = y * (1 - 0.12 * G)
    b = y * (1 - 0.16 * T) * (1 + 0.06 * G)
    lut = np.stack([b, g, r], axis=-1)  # thứ tự BGR
    if n != 256:
        return np.clip(lut, 0., 1.)
    return np.clip(lut * 255.0 + 0.5, 0, 255).astype(np.uint8).reshape(256, 1, 3)


@lru_cache(maxsize=64)
def _sat_lut(saturation, vibrance) -> np.ndarray:
    s = np.arange(256, dtype=np.float32)
    v = vibrance / 100.0
    out = s * (saturation / 100.0)
    out = out * (1 + v * (1 - out / 255.0))
    return np.clip(out, 0, 255).astype(np.uint8)


@lru_cache(maxsize=16)
def _vignette_mask(w: int, h: int, amount: float) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w / 2) / (w / 2)
    ny = (yy - h / 2) / (h / 2)
    r = np.sqrt(nx * nx * 0.75 + ny * ny * 0.75)
    m = 1.0 - (amount / 100.0) * _smooth(0.45, 1.25, r)
    m = np.clip(m, 0, 2)
    return cv2.merge([m, m, m])


def load_cube(path: str) -> np.ndarray | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return _load_cube(path, st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=8)
def _load_cube(path, mtime, size_bytes) -> np.ndarray | None:
    """Đọc LUT .cube và nội suy sẵn thành bảng 64×64×64 (chỉ số [b][g][r] -> BGR)."""
    try:
        size = 0
        rows = []
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if s.upper().startswith("LUT_3D_SIZE"):
                    size = int(s.split()[1])
                    continue
                parts = s.split()
                if len(parts) == 3:
                    try:
                        rows.append([float(x) for x in parts])
                    except ValueError:
                        pass
        if size < 2 or len(rows) < size ** 3:
            return None
        data = np.array(rows[: size ** 3], np.float32).reshape(size, size, size, 3)  # [b][g][r] -> rgb
        g = np.linspace(0, size - 1, 64, dtype=np.float32)
        i0 = np.floor(g).astype(int)
        i1 = np.minimum(i0 + 1, size - 1)
        f = (g - i0)
        B0, G0, R0 = np.meshgrid(i0, i0, i0, indexing="ij")
        B1, G1, R1 = np.meshgrid(i1, i1, i1, indexing="ij")
        fb, fg, fr = np.meshgrid(f, f, f, indexing="ij")
        fb, fg, fr = fb[..., None], fg[..., None], fr[..., None]

        def at(b, g_, r):
            return data[b, g_, r]
        c000, c001 = at(B0, G0, R0), at(B0, G0, R1)
        c010, c011 = at(B0, G1, R0), at(B0, G1, R1)
        c100, c101 = at(B1, G0, R0), at(B1, G0, R1)
        c110, c111 = at(B1, G1, R0), at(B1, G1, R1)
        c00 = c000 * (1 - fr) + c001 * fr
        c01 = c010 * (1 - fr) + c011 * fr
        c10 = c100 * (1 - fr) + c101 * fr
        c11 = c110 * (1 - fr) + c111 * fr
        c0 = c00 * (1 - fg) + c01 * fg
        c1 = c10 * (1 - fg) + c11 * fg
        rgb = c0 * (1 - fb) + c1 * fb
        bgr = rgb[..., ::-1]
        return np.clip(bgr * 255 + 0.5, 0, 255).astype(np.uint8)
    except Exception:
        return None


def apply_lumetri(img: np.ndarray, d: dict, strength: float = 1.0) -> np.ndarray:
    """img: uint8 BGR hoặc BGRA. Trả về ảnh mới cùng định dạng."""
    if not d or is_identity(d):
        return img
    p = lumetri_params(d)
    alpha = None
    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[:, :, 3]
        src = np.ascontiguousarray(img[:, :, :3])
    else:
        src = img
    out = src
    tone = (p["temperature"], p["tint"], p["exposure"], p["contrast"], p["highlights"], p["shadows"],
            p["whites"], p["blacks"])
    if any(abs(v) > 1e-6 for v in tone):
        out = cv2.LUT(out, _tone_lut(*[float(v) for v in tone]))
    if abs(p["saturation"] - 100) > 1e-6 or abs(p["vibrance"]) > 1e-6:
        hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV)
        hsv[:, :, 1] = cv2.LUT(hsv[:, :, 1], _sat_lut(float(p["saturation"]), float(p["vibrance"])))
        out = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if p["lut"]:
        table = load_cube(p["lut"])
        if table is not None:
            from .native_core import color_pass
            looked = color_pass(out, table, cube=True)
            if looked is None:
                q = out >> 2
                looked = table[q[:, :, 0], q[:, :, 1], q[:, :, 2]]
            k = max(0.0, min(1.0, p["lut_intensity"] / 100.0))
            out = looked if k >= 0.999 else cv2.addWeighted(looked, k, out, 1 - k, 0)
    grade = grade_lut(d)
    if grade is not None:        # Curves, then Color Wheels (Lumetri order: after Creative, before Vignette)
        out = cv2.LUT(np.ascontiguousarray(out), grade)
    if selective_active(d):
        out = selective_grade(out, d)
    if hsl_active(p):            # HSL Secondary comes after Curves / Color Wheels
        out = apply_hsl_secondary(np.ascontiguousarray(out), p)
    if abs(p["vignette"]) > 1e-6:
        h, w = out.shape[:2]
        from .native_core import color_pass
        mask = _vignette_mask(w, h, float(p["vignette"]))
        shaded = color_pass(out, mask, cube=False)
        if shaded is None:
            shaded = np.clip(cv2.multiply(out.astype(np.float32), mask), 0, 255).astype(np.uint8)
        out = shaded
    if strength < 0.999:
        out = cv2.addWeighted(out, strength, src, 1 - strength, 0)
    if alpha is not None:
        out = np.dstack([out, alpha])
    return np.ascontiguousarray(out)
