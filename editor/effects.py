"""Video effects stack (Clip.effects): definitions + processing.

Each effect instance on a clip is a dict {"id", "type", "on", "params"}. Numeric parameters can be
keyframed under the attribute name "fx:<id>:<param>" (see Clip.value). Processing works on
premultiplied BGRA uint8 arrays (the layer image before Motion / Opacity, like Premiere), so the same
code serves preview and export. Pixel-sized parameters are in sequence pixels; `k` converts them to
pixels of the image being processed.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

# param kinds: num (keyframeable) | bool | choice | color
def _num(key, label, lo, hi, default, step=1.0, dec=1, suffix=""):
    return {"key": key, "label": label, "kind": "num", "lo": lo, "hi": hi, "default": default,
            "step": step, "dec": dec, "suffix": suffix}


EFFECT_DEFS = {
    "gaussian_blur": {
        "name": "Gaussian Blur", "cat": "Blur & Sharpen",
        "params": [_num("blurriness", "Blurriness", 0, 500, 20.0, 1, 1),
                   {"key": "dimensions", "label": "Blur Dimensions", "kind": "choice", "default": "both",
                    "choices": [("both", "Horizontal and Vertical"), ("h", "Horizontal"), ("v", "Vertical")]},
                   {"key": "repeat_edges", "label": "Repeat Edge Pixels", "kind": "bool", "default": False}]},
    "sharpen": {
        "name": "Sharpen", "cat": "Blur & Sharpen",
        "params": [_num("amount", "Sharpen Amount", 0, 500, 50.0, 1, 0)]},
    "crop": {
        "name": "Crop", "cat": "Transform",
        "params": [_num("left", "Left", 0, 100, 0.0, 0.5, 1, " %"), _num("top", "Top", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("right", "Right", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("bottom", "Bottom", 0, 100, 0.0, 0.5, 1, " %"),
                   _num("feather", "Edge Feather", 0, 500, 0.0, 1, 0, " px")]},
    "mirror": {
        "name": "Mirror", "cat": "Distort",
        "params": [_num("center_x", "Reflection Center X", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("center_y", "Reflection Center Y", -100, 200, 50.0, 0.5, 1, " %"),
                   _num("angle", "Reflection Angle", -3600, 3600, 0.0, 1, 1, " °")]},
    "lens_distortion": {
        "name": "Lens Distortion", "cat": "Distort",
        "params": [_num("curvature", "Curvature", -100, 100, 0.0, 1, 0),
                   _num("v_decenter", "Vertical Decentering", -100, 100, 0.0, 1, 0),
                   _num("h_decenter", "Horizontal Decentering", -100, 100, 0.0, 1, 0)]},
    "black_white": {"name": "Black & White", "cat": "Image Control", "params": []},
    "tint": {
        "name": "Tint", "cat": "Image Control",
        "params": [{"key": "map_black", "label": "Map Black To", "kind": "color", "default": "#000000"},
                   {"key": "map_white", "label": "Map White To", "kind": "color", "default": "#ffffff"},
                   _num("amount", "Amount to Tint", 0, 100, 100.0, 1, 1, " %")]},
}
EFFECT_CATEGORIES = ("Blur & Sharpen", "Distort", "Image Control", "Transform")


def new_effect(kind: str, fid: str) -> dict:
    d = EFFECT_DEFS[kind]
    return {"id": fid, "type": kind, "on": True, "params": {p["key"]: p["default"] for p in d["params"]}}


def param_spec(kind: str, key: str) -> dict | None:
    return next((p for p in EFFECT_DEFS.get(kind, {}).get("params", []) if p["key"] == key), None)


def fx_attr(e: dict, key: str) -> str:
    return f"fx:{e['id']}:{key}"


def resolved_params(clip, e: dict, tk: float) -> dict:
    """Effect parameters at time tk (keyframed numbers evaluated)."""
    out = {}
    for p in EFFECT_DEFS[e["type"]]["params"]:
        if p["kind"] == "num":
            out[p["key"]] = float(clip.value(fx_attr(e, p["key"]), tk))
        else:
            out[p["key"]] = e["params"].get(p["key"], p["default"])
    return out


def active(clip) -> list:
    return [e for e in clip.effects if e.get("on", True) and e.get("type") in EFFECT_DEFS]


def blur_pad(clip, tk: float, k: float) -> int:
    """Transparent margin a text / shape layer needs so a blur can spread past its tight bounds."""
    pad = 0
    for e in active(clip):
        if e["type"] == "gaussian_blur":
            pad += int(math.ceil(3 * resolved_params(clip, e, tk)["blurriness"] * k / 2))
    return min(pad, 2000)


# ---------------------------------------------------------------------- processing
def _blur(a: np.ndarray, sx: float, sy: float, border) -> np.ndarray:
    if sx < 0.3 and sy < 0.3:
        return a
    h, w = a.shape[:2]
    # big blurs: work on a smaller copy (same look, much faster); each axis shrinks only by its own blur
    fx_, fy_ = max(1.0, sx / 6.0), max(1.0, sy / 6.0)
    if fx_ > 1.0 or fy_ > 1.0:
        sw, sh = max(1, int(round(w / fx_))), max(1, int(round(h / fy_)))
        kx, ky = w / sw, h / sh
        small = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), sigmaX=max(1e-3, sx / kx), sigmaY=max(1e-3, sy / ky), borderType=border)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(a, (0, 0), sigmaX=max(1e-3, sx), sigmaY=max(1e-3, sy), borderType=border)


def gaussian_blur(a, p, k):
    s = p["blurriness"] * k / 2
    sx = s if p["dimensions"] in ("both", "h") else 0.0
    sy = s if p["dimensions"] in ("both", "v") else 0.0
    if sx < 0.3 and sy < 0.3:
        return a
    border = cv2.BORDER_REPLICATE if p["repeat_edges"] else cv2.BORDER_CONSTANT
    # one-dimensional blur: a tiny sigma on the other axis keeps it effectively untouched
    return _blur(a, sx if sx >= 0.3 else 0.01, sy if sy >= 0.3 else 0.01, border)


def sharpen(a, p, k):
    amt = p["amount"] / 100.0
    if amt <= 1e-4:
        return a
    soft = cv2.GaussianBlur(a, (0, 0), 1.0 * max(0.5, k))
    out = a.astype(np.int16) + (amt * (a.astype(np.int16) - soft.astype(np.int16))).astype(np.int16)
    out = np.clip(out, 0, 255).astype(np.uint8)
    out[..., :3] = np.minimum(out[..., :3], a[..., 3:4])        # stay premultiplied
    out[..., 3] = a[..., 3]
    return out


def crop(a, p, k):
    h, w = a.shape[:2]
    x0, x1 = p["left"] / 100 * w, w - p["right"] / 100 * w
    y0, y1 = p["top"] / 100 * h, h - p["bottom"] / 100 * h
    if x0 <= 0 and y0 <= 0 and x1 >= w and y1 >= h:
        return a
    xs = np.arange(w, dtype=np.float32) + 0.5
    ys = np.arange(h, dtype=np.float32) + 0.5
    fe = max(1e-3, p["feather"] * k)
    if p["feather"] > 0:
        mx = np.clip(np.minimum(xs - x0, x1 - xs) / fe, 0, 1)
        my = np.clip(np.minimum(ys - y0, y1 - ys) / fe, 0, 1)
    else:
        mx = np.clip(np.minimum(xs - x0, x1 - xs) + 0.5, 0, 1)
        my = np.clip(np.minimum(ys - y0, y1 - ys) + 0.5, 0, 1)
    m = (my[:, None] * mx[None, :])[..., None]
    return (a.astype(np.float32) * m + 0.5).astype(np.uint8)


def mirror(a, p, k):
    h, w = a.shape[:2]
    cx, cy = p["center_x"] / 100 * w, p["center_y"] / 100 * h
    ang = math.radians(p["angle"])
    nx, ny = math.cos(ang), math.sin(ang)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    d = (xs - cx) * nx + (ys - cy) * ny
    d = np.maximum(d, 0)                          # only the far side is replaced by its reflection
    mapx = xs - 2 * d * nx
    mapy = ys - 2 * d * ny
    return cv2.remap(a, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def lens_distortion(a, p, k):
    curv = p["curvature"] / 100.0
    dx, dy = p["h_decenter"] / 100.0, p["v_decenter"] / 100.0
    if abs(curv) < 1e-4:
        return a
    h, w = a.shape[:2]
    cx, cy = w / 2 * (1 + dx), h / 2 * (1 + dy)
    half = math.hypot(w / 2, h / 2)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    ux, uy = (xs - cx) / half, (ys - cy) / half
    r2 = ux * ux + uy * uy
    kk = curv * 0.6                               # > 0: bulge (barrel) • < 0: pinch / fisheye fix
    f = (1 + kk * r2) / (1 + kk)
    mapx = cx + ux * f * half
    mapy = cy + uy * f * half
    return cv2.remap(a, mapx.astype(np.float32), mapy.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def _luma(a):
    return (a[..., 0].astype(np.float32) * 0.0722 + a[..., 1].astype(np.float32) * 0.7152
            + a[..., 2].astype(np.float32) * 0.2126)


def black_white(a, p, k):
    y = np.clip(_luma(a) + 0.5, 0, 255).astype(np.uint8)
    out = a.copy()
    out[..., 0] = out[..., 1] = out[..., 2] = y
    return out


def _bgr(hexcol: str):
    s = (hexcol or "#000000").lstrip("#")
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        r = g = b = 0
    return np.array([b, g, r], np.float32)


def tint(a, p, k):
    amt = p["amount"] / 100.0
    if amt <= 1e-4:
        return a
    alpha = a[..., 3:4].astype(np.float32) / 255.0
    y = (_luma(a) / 255.0)[..., None]                          # premultiplied luma (0..alpha)
    lo, hi = _bgr(p["map_black"]), _bgr(p["map_white"])
    mapped = lo * alpha + (hi - lo) * y                         # still premultiplied
    src = a[..., :3].astype(np.float32)
    out = a.copy()
    out[..., :3] = np.clip(src + (mapped - src) * amt + 0.5, 0, 255).astype(np.uint8)
    return out


PROCESS = {"gaussian_blur": gaussian_blur, "sharpen": sharpen, "crop": crop, "mirror": mirror,
           "lens_distortion": lens_distortion, "black_white": black_white, "tint": tint}


def apply_stack(arr: np.ndarray, clip, tk: float, k: float) -> np.ndarray:
    """Run the clip's enabled effects, top to bottom, on a premultiplied BGRA array."""
    a = np.ascontiguousarray(arr)
    for e in active(clip):
        a = np.ascontiguousarray(PROCESS[e["type"]](a, resolved_params(clip, e, tk), k))
    return a
