"""Chỉnh màu kiểu Lumetri: cân bằng trắng, phơi sáng, tương phản, vùng sáng/tối, bão hòa, LUT .cube, vignette."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

LUMETRI_DEFAULTS = {
    "temperature": 0.0, "tint": 0.0, "exposure": 0.0, "contrast": 0.0,
    "highlights": 0.0, "shadows": 0.0, "whites": 0.0, "blacks": 0.0,
    "saturation": 100.0, "vibrance": 0.0, "vignette": 0.0, "lut": "", "lut_intensity": 100.0,
}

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


def lumetri_params(d: dict) -> dict:
    p = dict(LUMETRI_DEFAULTS)
    p.update({k: v for k, v in (d or {}).items() if k in LUMETRI_DEFAULTS})
    return p


def is_identity(d: dict) -> bool:
    p = lumetri_params(d)
    for k, v in LUMETRI_DEFAULTS.items():
        if k in ("lut_intensity",):
            continue
        if k == "lut":
            if p["lut"]:
                return False
            continue
        if abs(float(p[k]) - float(v)) > 1e-6:
            return False
    return True


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


@lru_cache(maxsize=256)
def _tone_lut(temperature, tint, exposure, contrast, highlights, shadows, whites, blacks) -> np.ndarray:
    x = np.arange(256, dtype=np.float32) / 255.0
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


@lru_cache(maxsize=8)
def load_cube(path: str) -> np.ndarray | None:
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
            q = out >> 2
            looked = table[q[:, :, 0], q[:, :, 1], q[:, :, 2]]
            k = max(0.0, min(1.0, p["lut_intensity"] / 100.0))
            out = looked if k >= 0.999 else cv2.addWeighted(looked, k, out, 1 - k, 0)
    if abs(p["vignette"]) > 1e-6:
        h, w = out.shape[:2]
        out = cv2.multiply(out.astype(np.float32), _vignette_mask(w, h, float(p["vignette"])))
        out = np.clip(out, 0, 255).astype(np.uint8)
    if strength < 0.999:
        out = cv2.addWeighted(out, strength, src, 1 - strength, 0)
    if alpha is not None:
        out = np.dstack([out, alpha])
    return np.ascontiguousarray(out)
