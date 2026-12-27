"""Mô hình dữ liệu AstroCut: dự án, track, clip (có keyframe, chuyển cảnh, Lumetri), marker."""
from __future__ import annotations

import copy
import math
import json
import os
import re
import time
import uuid
import zlib
from dataclasses import dataclass, field, fields

_ATOMS = {str, int, float, bool, type(None)}
_FIELD_NAMES: dict = {}
_FIELD_SETS: dict = {}


def _plain(v):
    """A copy of a JSON-like value (lists / dicts / tuples of plain values)."""
    t = type(v)
    if t in _ATOMS:
        return v
    if t is list:
        return [_plain(x) for x in v]
    if t is dict:
        return {k: _plain(x) for k, x in v.items()}
    if t is tuple:
        return tuple(_plain(x) for x in v)
    if hasattr(v, "__dataclass_fields__"):
        return asdict(v)
    return copy.deepcopy(v)


def clone(obj):
    """A deep copy of a Clip / Track (JSON-like fields; extra attributes too), much faster than deepcopy."""
    new = object.__new__(type(obj))
    new.__dict__.update({k: _plain(v) for k, v in obj.__dict__.items()})
    return new


def _field_set(klass) -> frozenset:
    names = _FIELD_SETS.get(klass)
    if names is None:
        names = _FIELD_SETS[klass] = frozenset(f.name for f in fields(klass))
    return names


def asdict(obj) -> dict:
    """dataclasses.asdict for these dataclasses (their fields hold JSON-like values), several times faster:
    it does not deepcopy every number and string. History / save / sequence packing use it on every clip."""
    names = _FIELD_NAMES.get(type(obj))
    if names is None:
        names = _FIELD_NAMES[type(obj)] = tuple(f.name for f in fields(obj))
    # Fast path for ordinary Clip/Track instances. Preserve field order and exclude
    # transient attributes even on objects reconstructed from older snapshots.
    values = getattr(obj, "__dict__", None)
    if values is not None and tuple(values) == names:
        data = values.copy()
        for name, value in values.items():
            if type(value) not in _ATOMS:
                data[name] = _plain(value)
        return data
    return {n: _plain(getattr(obj, n)) for n in names}

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mts", ".ts", ".3gp", ".mxf"}
AUDIO_EXT = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".wma", ".aiff"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

OVERLAP_EPS = 1e-4
MIN_CLIP = 1 / 30
DEFAULT_STILL = 5.0
INF = float("inf")

VISUAL_KINDS = ("video", "image", "text", "shape", "color", "adjust", "nest", "bars", "leader")
TIMED_KINDS = ("video", "audio", "nest", "leader")    # clips with an in point into a timed source
ANIMATABLE = ("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y", "opacity", "volume", "remap")
# opacity mask (fractions of the layer): shape ellipse | rect | path
# ("path" = Pen mask: "pts" is a list of points in layer fractions; x/y/w/h are unused). A point is
# [x, y] (corner), [x, y, ox, oy] (smooth: out-handle offset, in-handle mirrored) or
# [x, y, ox, oy, ix, iy] (handles moved independently); segments between points are cubic Beziers.
MASK_DEFAULT = {"shape": "ellipse", "x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5, "feather": 0.05, "expansion": 0.0,
                "opacity": 1.0, "invert": False, "rotation": 0.0}


def mask_point(m: dict, sx: float, sy: float, aspect: float) -> tuple[float, float]:
    """Layer fractions (u, v) of the point (sx, sy) in an ellipse / rectangle mask's own unit frame
    (-1..1 across, before rotation). ``aspect`` = layer width / height: rotation happens in pixels so the
    shape does not skew. Rotation is in degrees, clockwise on screen."""
    rx, ry = m["w"] / 2 + m["expansion"], m["h"] / 2 + m["expansion"]
    a = math.radians(float(m.get("rotation", 0.0)))
    dx, dy = sx * rx * aspect, sy * ry
    return (m["x"] + (dx * math.cos(a) - dy * math.sin(a)) / aspect,
            m["y"] + dx * math.sin(a) + dy * math.cos(a))


def mask_local(m: dict, u: float, v: float, aspect: float) -> tuple[float, float]:
    """Inverse of the rotation in ``mask_point``: offset of layer point (u, v) from the mask centre, in the
    mask's unrotated frame (layer-width fractions across, layer-height fractions down)."""
    a = math.radians(float(m.get("rotation", 0.0)))
    dx, dy = (u - m["x"]) * aspect, v - m["y"]
    return (dx * math.cos(a) + dy * math.sin(a)) / aspect, -dx * math.sin(a) + dy * math.cos(a)
# keyframe interpolation (stored as an optional 3rd item of a key; missing = "bezier", the old behaviour)
# (Premiere's temporal interpolation; new keys are Linear, like Premiere)
INTERPOLATIONS = {"linear": "Linear", "bezier": "Bezier", "auto_bezier": "Auto Bezier",
                  "continuous": "Continuous Bezier", "hold": "Hold", "ease_in": "Ease In", "ease_out": "Ease Out"}
CURVE_MODES = ("bezier", "auto_bezier", "continuous", "ease_in", "ease_out")     # keys with graph handles
# Spatial Interpolation of Position keys (the motion path): Linear = straight (projects made before it, same
# numbers), Bezier = curved through handles (auto from the neighbours until one is dragged)
SPATIAL_MODES = {"linear": "Linear", "bezier": "Bezier"}
POS_ATTRS = ("pos_x", "pos_y")
# blend modes -> label (QPainter composition modes are picked in render.py)
BLEND_MODES = {"normal": "Normal", "darken": "Darken", "multiply": "Multiply", "color_burn": "Color Burn",
               "lighten": "Lighten", "screen": "Screen", "color_dodge": "Color Dodge", "add": "Linear Dodge (Add)",
               "overlay": "Overlay", "soft_light": "Soft Light", "hard_light": "Hard Light",
               "difference": "Difference", "exclusion": "Exclusion"}


_REMAP_CACHE: dict = {}


def key_interp(k) -> str:
    return k[2] if len(k) > 2 and k[2] in INTERPOLATIONS else "bezier"


def key_infl(k) -> dict:
    """Custom curve of a key (4th item): {"o": out influence, "i": in influence} (each 0..1 of the segment) and,
    once a handle was dragged up / down in the value graph, {"so": out speed, "si": in speed} (value / second)."""
    return k[3] if len(k) > 3 and isinstance(k[3], dict) else {}


def key_tangent(keys: list, j: int, side: str) -> tuple[float, float]:
    """(influence 0..1, speed in value / second) of key j leaving it (side "o") or arriving at it ("i"),
    like Premiere's keyframe handles: Linear points at the next / previous key, Bezier and Ease are flat
    until a handle is dragged, Auto Bezier follows its neighbours, Continuous keeps one speed both sides."""
    k = keys[j]
    m, inf = key_interp(k), key_infl(k)
    n = keys[j + 1] if side == "o" else keys[j - 1]
    slope = (n[1] - k[1]) / (n[0] - k[0]) if abs(n[0] - k[0]) > 1e-9 else 0.0
    if side == "i":
        slope = (k[1] - n[1]) / (k[0] - n[0]) if abs(n[0] - k[0]) > 1e-9 else 0.0
    infl = float(inf.get(side, 1 / 3))
    if "s" + side in inf:
        return infl, float(inf["s" + side])
    if m == "continuous" and "s" in inf:
        return infl, float(inf["s"])
    if m == "linear" or (m == "ease_in" and side == "o") or (m == "ease_out" and side == "i"):
        return 1 / 3, slope
    if m in ("auto_bezier", "continuous"):
        if 0 < j < len(keys) - 1:
            p, q = keys[j - 1], keys[j + 1]
            return infl, (q[1] - p[1]) / (q[0] - p[0]) if abs(q[0] - p[0]) > 1e-9 else 0.0
        return infl, 0.0
    return infl, 0.0


def seg_curved(k0, k1) -> bool:
    """Does the segment need the full value curve (handles with a speed, Auto / Continuous Bezier)?
    Other segments keep the classic ease() shapes (same numbers as before)."""
    return ("so" in key_infl(k0) or "si" in key_infl(k1) or key_interp(k0) in ("auto_bezier", "continuous")
            or key_interp(k1) in ("auto_bezier", "continuous"))


def curve_value(keys: list, j: int, t: float) -> float:
    """Value at time t between keys j and j + 1 on the cubic curve their handles make (time and value)."""
    k0, k1 = keys[j], keys[j + 1]
    t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
    dt = t1 - t0
    o, so = key_tangent(keys, j, "o")
    i, si = key_tangent(keys, j + 1, "i")
    x1, x2 = t0 + o * dt, t1 - i * dt
    y1, y2 = v0 + so * o * dt, v1 - si * i * dt
    lo, hi = 0.0, 1.0
    for _ in range(40):
        s = (lo + hi) / 2
        x = (1 - s) ** 3 * t0 + 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 * t1
        if x < t:
            lo = s
        else:
            hi = s
    s = (lo + hi) / 2
    return (1 - s) ** 3 * v0 + 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3 * v1


def keys_value(keys: list, t: float):
    """Value of a keyframed property at clip time t."""
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    for j in range(len(keys) - 1):
        k0, k1 = keys[j], keys[j + 1]
        t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
        if t0 <= t <= t1:
            if t1 - t0 < 1e-9:
                return v1
            if key_interp(k0) == "hold":
                return v1 if t >= t1 else v0
            if not isinstance(v0, list) and seg_curved(k0, k1):
                return curve_value(keys, j, t)
            u = seg_ease((t - t0) / (t1 - t0), k0, k1)
            if isinstance(v0, list):     # a mask path: point by point (same point count), else hold
                if len(v0) != len(v1):
                    return v0
                return lerp_path(v0, v1, u)
            return v0 + (v1 - v0) * u
    return keys[-1][1]


def keys_velocity(keys: list, t: float, side: str = "o") -> float:
    """Speed (value / second) of a keyframed property at clip time t: the derivative of keys_value inside
    the segment holding t (at a key, side "o" reads the segment after it, "i" the one before). 0 before the
    first and after the last key, on Hold segments, on zero-length segments and for mask paths."""
    if len(keys) < 2 or isinstance(keys[0][1], list):
        return 0.0
    j = None
    for n in range(len(keys) - 1):
        a, b = keys[n][0], keys[n + 1][0]
        if (a < t <= b) if side == "i" else (a <= t < b):
            j = n
            break
    if j is None:
        return 0.0
    t0, t1 = keys[j][0], keys[j + 1][0]
    dt = t1 - t0
    if dt < 1e-9 or key_interp(keys[j]) == "hold":
        return 0.0
    h = dt * 1e-4                     # second-order differences, kept inside the segment (exact to ~1e-8)
    f = lambda x: keys_value(keys, x)
    if t - h >= t0 and t + h <= t1:
        return (f(t + h) - f(t - h)) / (2 * h)
    if t - h < t0:
        a = max(t0, t)
        return (-3 * f(a) + 4 * f(a + h) - f(a + 2 * h)) / (2 * h)
    b = min(t1, t)
    return (3 * f(b) - 4 * f(b - h) + f(b - 2 * h)) / (2 * h)


def _bez(p0, c1, c2, p1, s: float) -> tuple:
    a, b, c, d = (1 - s) ** 3, 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s * s, s ** 3
    return (a * p0[0] + b * c1[0] + c * c2[0] + d * p1[0], a * p0[1] + b * c1[1] + c * c2[1] + d * p1[1])


def bezier_at_length(p0, c1, c2, p1, f: float, n: int = 48) -> tuple:
    """Point at fraction f (0..1) of the length of a cubic Bezier (equal steps of f = equal distances)."""
    pts = [_bez(p0, c1, c2, p1, i / n) for i in range(n + 1)]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    if cum[-1] < 1e-12:
        return pts[0] if f <= 0 else _bez(p0, c1, c2, p1, f)
    target = max(0.0, min(1.0, f)) * cum[-1]
    j = 1
    while j < n and cum[j] < target:
        j += 1
    seg = cum[j] - cum[j - 1]
    s = (j - 1 + ((target - cum[j - 1]) / seg if seg > 1e-15 else 0.0)) / n
    return _bez(p0, c1, c2, p1, s)


def _bezier_y(u: float, x1: float, y1: float, x2: float, y2: float) -> float:
    """CSS-style cubic-bezier timing curve: y at x = u."""
    def bx(s):
        return 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if bx(mid) < u:
            lo = mid
        else:
            hi = mid
    s = (lo + hi) / 2
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def seg_ease(u: float, k0, k1) -> float:
    """Progress 0..1 between two keys. Without custom influence this is the classic ease();
    with it (set by dragging handles in the value graph) a cubic-bezier curve is used."""
    m0, m1 = key_interp(k0), key_interp(k1)
    o, i = key_infl(k0).get("o"), key_infl(k1).get("i")
    if o is None and i is None:
        return ease(u, m0, m1)
    slow_start = m0 in ("bezier", "ease_out")
    slow_end = m1 in ("bezier", "ease_in")
    x1, y1 = ((o if o is not None else 1 / 3), 0.0) if slow_start else (1 / 3, 1 / 3)
    x2, y2 = (1 - (i if i is not None else 1 / 3), 1.0) if slow_end else (2 / 3, 2 / 3)
    return _bezier_y(max(0.0, min(1.0, u)), x1, y1, x2, y2)


def ease(u: float, out_mode: str, in_mode: str) -> float:
    """Shape of the segment between two keys: out_mode of the first key, in_mode of the second."""
    slow_start = out_mode in ("bezier", "ease_out")
    slow_end = in_mode in ("bezier", "ease_in")
    if slow_start and slow_end:
        return u * u * (3 - 2 * u)
    if slow_start:
        return u * u
    if slow_end:
        return 1 - (1 - u) * (1 - u)
    return u

def transition_lead(data):
    """Seconds before the edit point. Existing projects centre the transition."""
    return data["dur"] * max(0.0, min(1.0, data.get("before", 0.5)))


AUDIO_TRANSITIONS = {"power": "Constant Power", "gain": "Constant Gain", "exp": "Exponential Fade"}
AUDIO_TRANSITION_DEFAULT = "power"            # Premiere's default audio transition

TRANSITIONS = {
    "cross": "Cross Dissolve",
    "dip_black": "Dip to Black",
    "dip_white": "Dip to White",
    "push": "Push",
    "wipe": "Wipe",
    "zoom": "Zoom",
    "dip_color": "Dip to Color",
    "clock_wipe": "Clock Wipe",
    "radial_wipe": "Radial Wipe",
    "film_dissolve": "Film Dissolve",
    "iris_round": "Iris Round",
    "iris_box": "Iris Box",
    "slide": "Slide",
    "split": "Split",
    "band_wipe": "Band Wipe",
    "additive": "Additive Dissolve",
    "iris_diamond": "Iris Diamond",
    "iris_cross": "Iris Cross",
    "barn_doors": "Barn Doors",
    "venetian": "Venetian Blinds",
    "checker_wipe": "Checker Wipe",
    "random_blocks": "Random Blocks",
    "pinwheel": "Pinwheel",
    "checkerboard": "CheckerBoard",
    "inset": "Inset",
    "paint_splatter": "Paint Splatter",
    "random_wipe": "Random Wipe",
    "spiral_boxes": "Spiral Boxes",
    "wedge_wipe": "Wedge Wipe",
    "zigzag_blocks": "Zig-Zag Blocks",
    "band_slide": "Band Slide",
    "center_split": "Center Split",
    "whip": "Whip",
    "cross_zoom": "Cross Zoom",
    "crash_zoom": "Crash Zoom",
    "light_leaks": "Light Leaks Dissolve",
    "blur_dissolve": "Blur Dissolve",
    "swish_pan": "Swish Pan",
    "non_additive": "Non-Additive Dissolve",
}

# Parameters of a video transition, stored in trans_in / trans_out["params"] (missing = default; the defaults
# draw what the transition drew before it had parameters). kinds: choice | num | bool | color
_FROM = [("left", "From Left"), ("right", "From Right"), ("top", "From Top"), ("bottom", "From Bottom")]
_EDGE = [{"key": "softness", "label": "Edge Softness", "kind": "num", "default": 0.0, "lo": 0.0, "hi": 100.0,
          "suffix": " %"},
         {"key": "border_width", "label": "Border Width", "kind": "num", "default": 0.0, "lo": 0.0, "hi": 100.0,
          "suffix": " px"},
         {"key": "border_color", "label": "Border Color", "kind": "color", "default": "#ffffff"}]
_CENTER = [{"key": "center_x", "label": "Center X", "kind": "num", "default": 50.0, "lo": 0.0, "hi": 100.0,
            "suffix": " %"},
           {"key": "center_y", "label": "Center Y", "kind": "num", "default": 50.0, "lo": 0.0, "hi": 100.0,
            "suffix": " %"}]
_REVERSE = {"key": "reverse", "label": "Reverse", "kind": "bool", "default": False}
_TILES = [{"key": "bands", "label": "Bands", "kind": "num", "default": 12, "lo": 2, "hi": 48}]
_SEED = {"key": "seed", "label": "Seed", "kind": "num", "default": 1, "lo": 0, "hi": 9999}
_CORNER = {"key": "corner", "label": "Corner", "kind": "choice", "default": "tl",
           "choices": [("tl", "Top Left"), ("tr", "Top Right"), ("bl", "Bottom Left"), ("br", "Bottom Right")]}
_DIRECTION = {"key": "direction", "label": "Direction", "kind": "choice", "default": "right", "choices": _FROM}
_AXIS = {"key": "orientation", "label": "Orientation", "kind": "choice", "default": "vertical",
         "choices": [("vertical", "Vertical"), ("horizontal", "Horizontal")]}
TRANSITION_PARAMS = {
    "checkerboard": _TILES + _EDGE + [_REVERSE],
    "inset": [_CORNER] + _EDGE + [_REVERSE],
    "paint_splatter": _TILES + [_SEED] + _EDGE + [_REVERSE],
    "random_wipe": _TILES + [_SEED] + _EDGE + [_REVERSE],
    "spiral_boxes": _TILES + _EDGE + [_REVERSE],
    "wedge_wipe": [_DIRECTION] + _EDGE + [_REVERSE],
    "zigzag_blocks": _TILES + _EDGE + [_REVERSE],
    "band_slide": _TILES + [_AXIS],
    "center_split": [_AXIS],
    "whip": [_DIRECTION],
    "swish_pan": [
        dict(_DIRECTION, default="right"), _REVERSE,
        {"key": "travel", "label": "Travel", "kind": "num", "default": 85, "lo": 0, "hi": 250, "suffix": " %"},
        {"key": "blur", "label": "Motion Blur", "kind": "num", "default": 25, "lo": 0, "hi": 100, "suffix": " %"},
        {"key": "soft", "label": "Cross Blur", "kind": "num", "default": 0, "lo": 0, "hi": 100, "suffix": " %"},
        {"key": "blend", "label": "Dissolve Span", "kind": "num", "default": 40, "lo": 5, "hi": 100, "suffix": " %"},
    ],
    "blur_dissolve": [
        {"key":"blur","label":"Blur","kind":"num","default":35,"lo":0,"hi":100},
        {"key":"horizontal","label":"Horizontal (%)","kind":"num","default":100,"lo":0,"hi":200},
        {"key":"vertical","label":"Vertical (%)","kind":"num","default":100,"lo":0,"hi":200},
        {"key":"kernel","label":"Kernel","kind":"choice","default":"soft","choices":[["soft","Soft"],["box","Box"]]},
        {"key":"edge","label":"Edges","kind":"choice","default":"mirror","choices":[["mirror","Mirror"],["repeat","Repeat"]]},
        {"key":"blend","label":"Dissolve Span (%)","kind":"num","default":60,"lo":5,"hi":100},
    ],
    "light_leaks": [
        {"key":"opacity","label":"Intensity (%)","kind":"num","default":80,"lo":0,"hi":100},
        {"key":"hue","label":"Hue","kind":"num","default":12,"lo":0,"hi":359},
        {"key":"angle","label":"Rotation","kind":"num","default":15,"lo":-180,"hi":180},
        {"key":"scale","label":"Scale (%)","kind":"num","default":100,"lo":10,"hi":300},
        {"key":"position","label":"Offset (%)","kind":"num","default":0,"lo":-100,"hi":100},
        {"key":"flicker","label":"Flicker (%)","kind":"num","default":20,"lo":0,"hi":100},
        {"key":"seed","label":"Seed","kind":"num","default":3,"lo":0,"hi":999},
        {"key":"blend","label":"Dissolve Span (%)","kind":"num","default":65,"lo":5,"hi":100},
    ],
    "crash_zoom": _CENTER + [
        {"key": "amount", "label": "Zoom", "kind": "num", "default": 110, "lo": 0, "hi": 400, "suffix": " %"},
        {"key": "spin", "label": "Spin", "kind": "num", "default": 14, "lo": 0, "hi": 180, "suffix": "°"},
        _REVERSE,
        {"key": "prism", "label": "Prism", "kind": "num", "default": 12, "lo": 0, "hi": 100, "suffix": " %"},
        {"key": "blend", "label": "Dissolve Span", "kind": "num", "default": 62, "lo": 5, "hi": 100, "suffix": " %"},
    ],
    "cross_zoom": _CENTER + [{"key": "amount", "label": "Zoom", "kind": "num", "default": 75, "lo": 0, "hi": 300, "suffix": " %"}],
    "dip_color": [{"key": "color", "label": "Color", "kind": "color", "default": "#000000"}],
    "zoom": _CENTER,
    "clock_wipe": _CENTER + _EDGE + [_REVERSE],
    "radial_wipe": _CENTER + _EDGE + [_REVERSE],
    "push": [{"key": "direction", "label": "Direction", "kind": "choice", "default": "right", "choices": _FROM}],
    "slide": [{"key": "direction", "label": "Direction", "kind": "choice", "default": "right", "choices": _FROM}],
    "wipe": [{"key": "direction", "label": "Direction", "kind": "choice", "default": "left", "choices": _FROM}]
            + _EDGE,
    "band_wipe": [{"key": "bands", "label": "Bands", "kind": "num", "default": 7.0, "lo": 2.0, "hi": 40.0,
                   "suffix": ""},
                  {"key": "direction", "label": "Direction", "kind": "choice", "default": "left",
                   "choices": [("left", "Horizontal"), ("top", "Vertical")]}] + _EDGE,
    "iris_round": _CENTER + _EDGE + [_REVERSE],
    "iris_box": _CENTER + _EDGE + [_REVERSE],
    "iris_diamond": _CENTER + _EDGE + [_REVERSE],
    "iris_cross": _CENTER + _EDGE + [_REVERSE],
    "barn_doors": [{"key": "orientation", "label": "Orientation", "kind": "choice", "default": "vertical",
                    "choices": [("vertical", "Vertical"), ("horizontal", "Horizontal")]}] + _EDGE + [_REVERSE],
    "venetian": [{"key": "bands", "label": "Blinds", "kind": "num", "default": 12, "lo": 2, "hi": 80},
                 {"key": "orientation", "label": "Orientation", "kind": "choice", "default": "vertical",
                  "choices": [("vertical", "Vertical"), ("horizontal", "Horizontal")]}] + _EDGE + [_REVERSE],
    "checker_wipe": [{"key": "bands", "label": "Columns", "kind": "num", "default": 12, "lo": 2, "hi": 80}]
                    + _EDGE + [_REVERSE],
    "random_blocks": [{"key": "bands", "label": "Columns", "kind": "num", "default": 24, "lo": 2, "hi": 120},
                      {"key": "seed", "label": "Seed", "kind": "num", "default": 1, "lo": 0, "hi": 9999}]
                     + [_REVERSE],
    "pinwheel": [{"key": "bands", "label": "Blades", "kind": "num", "default": 4, "lo": 2, "hi": 16}]
                + _CENTER + _EDGE + [_REVERSE],
    "split": [{"key": "orientation", "label": "Orientation", "kind": "choice", "default": "vertical",
               "choices": [("vertical", "Vertical"), ("horizontal", "Horizontal")]}] + _EDGE[1:],
}


def transition_params(data) -> dict:
    """The transition's parameters with defaults filled in (numbers clamped)."""
    have = (data or {}).get("params") or {}
    out = {}
    for q in TRANSITION_PARAMS.get((data or {}).get("type"), []):
        v = have.get(q["key"], q["default"])
        if q["kind"] == "num":
            try:
                v = max(q["lo"], min(q["hi"], float(v)))
            except (TypeError, ValueError):
                v = q["default"]
        elif q["kind"] == "choice" and v not in [c[0] for c in q["choices"]]:
            v = q["default"]
        elif q["kind"] == "bool":
            v = bool(v)
        out[q["key"]] = v
    return out

AUDIO_ROLES = {"": "Unassigned", "dialogue": "Dialogue", "music": "Music", "sfx": "SFX",
               "ambience": "Ambience"}


def pt_handles(q) -> tuple[float, float, float, float]:
    """(ox, oy, ix, iy): out / in handle offsets of a path point."""
    if len(q) >= 6:
        return q[2], q[3], q[4], q[5]
    if len(q) >= 4:
        return q[2], q[3], -q[2], -q[3]
    return 0.0, 0.0, 0.0, 0.0


def _norm_pt(q) -> list:
    ox, oy, ix, iy = pt_handles(q)
    return [q[0], q[1], ox, oy, ix, iy]


def lerp_path(a: list, b: list, u: float) -> list:
    """Point-by-point blend of two paths with the same point count (handles included)."""
    out = []
    for p, q in zip(a, b):
        if len(p) <= 2 and len(q) <= 2:
            out.append([p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u])
        else:
            pn, qn = _norm_pt(p), _norm_pt(q)
            out.append([x + (y - x) * u for x, y in zip(pn, qn)])
    return out


def path_outline(pts: list, steps: int = 16) -> list[tuple[float, float]]:
    """The closed path as a polygon: straight segments stay single, Bezier ones are sampled."""
    n = len(pts)
    out = []
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        out.append((p[0], p[1]))
        ox, oy, _, _ = pt_handles(p)
        _, _, ix, iy = pt_handles(q)
        if abs(ox) + abs(oy) + abs(ix) + abs(iy) < 1e-9:
            continue
        c1 = (p[0] + ox, p[1] + oy)
        c2 = (q[0] + ix, q[1] + iy)
        for k in range(1, steps):
            s = k / steps
            a, b, c, d = (1 - s) ** 3, 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s * s, s ** 3
            out.append((a * p[0] + b * c1[0] + c * c2[0] + d * q[0], a * p[1] + b * c1[1] + c * c2[1] + d * q[1]))
    return out


_MISSING: dict[str, tuple[float, bool]] = {}     # path -> (checked at, missing): 1 s cache


def media_missing(path: str, fresh: bool = False) -> bool:
    """Media Offline: a clip / Project item whose file was moved, renamed or deleted. Generated items
    (color mattes, adjustment layers…) have no path and are never offline. Cached for a second because
    the timeline, renderer and audio mix ask for every clip on every frame."""
    if not path or path.startswith(("seq:", "sub:", "syn:")):
        return False
    now = time.monotonic()
    hit = _MISSING.get(path)
    if hit is None or fresh or now - hit[0] > 1.0:
        hit = (now, not os.path.isfile(path))
        _MISSING[path] = hit
    return hit[1]


def new_id() -> str:
    return uuid.uuid4().hex[:10]


# ---- Project panel bins. Nested bins are paths ("Footage/B-Roll") in the flat list Project.bins, and an item's
# "bin" field holds the full path ("" = the project's root): the file format stays as it was.
BIN_SEP = "/"


def bin_parent(b: str) -> str:
    return b.rpartition(BIN_SEP)[0]


def bin_leaf(b: str) -> str:
    return b.rpartition(BIN_SEP)[2]


def bin_join(parent: str, name: str) -> str:
    return f"{parent}{BIN_SEP}{name}" if parent else name


def bin_within(b: str, root: str) -> bool:
    """`b` is the bin `root` or inside it (any depth); every bin is within the root ""."""
    return not root or b == root or b.startswith(root + BIN_SEP)


def normalize_bins(bins) -> list[str]:
    """Bins in order, without duplicates or empty names, each parent listed (an old "A/B" adds "A")."""
    out: list[str] = []
    for b in bins:
        b = BIN_SEP.join(x.strip() for x in str(b).split(BIN_SEP) if x.strip())
        parts = b.split(BIN_SEP) if b else []
        for i in range(1, len(parts) + 1):
            p = BIN_SEP.join(parts[:i])
            if p not in out:
                out.append(p)
    return out


def media_kind_from_ext(path: str) -> str | None:
    ext = os.path.splitext(path)[1].lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    return None


@dataclass
class MediaInfo:
    path: str
    kind: str
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 30.0
    has_audio: bool = False
    audio_streams: int = 0  # number of audio streams (0 in old projects = 1 if has_audio)
    bin: str = ""          # thư mục (Bin) trong Project panel
    proxy: str = ""        # bản proxy độ phân giải thấp
    # Project panel metadata (List View columns, editable); label = display name ("" = file name)
    label: str = ""
    scene: str = ""
    shot: str = ""
    description: str = ""
    log_note: str = ""
    poster: float = -1.0   # Set Poster Frame: source time of the Project-panel thumbnail (-1 = automatic)
    # facts from ffprobe for Properties / Project-panel tooltips (0 / "" in projects saved before them)
    sample_rate: int = 0
    channels: int = 0
    vcodec: str = ""
    acodec: str = ""
    timecode: str = ""
    markers: list = field(default_factory=list)
    offline: bool = False
    channels_mode: str = "Stereo"
    native_fps: float = 0.
    field_mode: str = "None"
    video_format: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def display(self) -> str:
        return self.label or self.name

    @property
    def n_audio(self) -> int:
        return self.audio_streams or (1 if self.has_audio else 0)


@dataclass
class Track:
    kind: str              # video | audio | caption
    name: str
    id: str = field(default_factory=new_id)
    muted: bool = False
    solo: bool = False
    hidden: bool = False
    locked: bool = False
    targeted: bool = True      # track targeting: Add Edit, Lift/Extract, edit-point navigation
    sync_lock: bool = True     # follows ripple edits (insert / extract / ripple delete) on other tracks
    volume: float = 1.0    # bộ trộn âm theo track
    pan: float = 0.0
    height: int = 0        # px in the timeline; 0 = default for the kind
    # Audio Track Mixer: effect rack [{"id", "type", "on", "v"}] (sound.TRACK_FX), automation
    # {"volume" | "pan": [[t, v], ...]} in sequence time, and the automation mode (sound.AUTO_MODES)
    send_db: float = -96.
    sends: dict = field(default_factory=dict)
    output_bus: str = ""
    caption_style: dict = field(default_factory=dict)
    effects: list = field(default_factory=list)
    automation: dict = field(default_factory=dict)
    auto_mode: str = "read"

    def accepts(self, clip_kind: str) -> bool:
        if self.kind == "video":
            return clip_kind in VISUAL_KINDS
        if self.kind == "audio":
            return clip_kind == "audio"
        return clip_kind == "text"


def _default_shadows():
    return [{"color": "#000000", "dx": 4.0, "dy": 4.0, "blur": 6.0, "opacity": 0.75}]


@dataclass
class Clip:
    kind: str
    track_id: str
    start: float
    duration: float
    id: str = field(default_factory=new_id)
    path: str = ""
    in_point: float = 0.0
    speed: float = 1.0
    link_id: str = ""
    stream: int = 0            # audio stream of the source file (multi-track recordings)
    label: str = ""
    enabled: bool = True       # Clip > Enable (Shift+E): a disabled clip is neither shown nor heard
    takes: list = field(default_factory=list)   # voice-over takes recorded here (paths, oldest first)
    group_id: str = ""         # Clip > Group: grouped clips are selected and moved together
    # kind "nest" (Clip > Nest): the nested sequence {"tracks": [...], "clips": [...]}, times from 0
    nested: dict | None = None     # old projects only: moved into a real sequence when loaded
    camera: int = 0
    camera_id: str = ''  # stable source video track, camera is the legacy track number
    follow_track: str = ""  # audio nest follows angle edits on this video track
    split_audio: bool = False
    audio_before: float = .5
    audio_fx: list = field(default_factory=list)
    seq_ref: str = ""              # kind "nest": id of the sequence it shows (Project.seq_data)
    # made from a synthetic Project item (synthetic.py): the item's id, and what the clip needs to draw
    # itself (kind "leader": the Counting Leader setup); color mattes keep their color in `fill`
    syn_ref: str = ""
    synth: dict = field(default_factory=dict)
    # chuyển động
    pos_x: float = 0.5
    pos_y: float = 0.5
    scale: float = 1.0
    rotation: float = 0.0
    anchor_x: float = 0.5     # anchor point inside the layer (0..1 of its width / height)
    anchor_y: float = 0.5
    opacity: float = 1.0
    blend: str = "normal"
    mask: dict | None = None   # see MASK_DEFAULT
    remap: float = 1.0         # Time Remapping speed multiplier (keyframeable; video only)
    reverse: bool = False      # Speed/Duration > Reverse Speed: the source span plays backwards
    keep_pitch: bool = True    # Speed/Duration > Maintain Audio Pitch (off: faster = higher, like tape)
    interp: str = "sampling"   # Time Interpolation: sampling | blend (Frame Blending) | flow (Optical Flow)
    hold: float = -1.0         # Frame Hold: the source time shown for the whole clip (-1 = none)
    gain: float = 0.0          # Audio Gain in dB (before the Volume effect)
    color_label: str = ""      # Label (LABELS): the clip's color in the Timeline ("" = by kind)
    fit: bool = True           # Scale to Frame Size: fitted into the frame; False = source pixels × scale
    keyframes: dict = field(default_factory=dict)   # attr -> [[t_tương_đối, giá_trị], ...]
    # Spatial Interpolation of the Position keys: {"<clip time>": {"mode": "bezier", "i": [dx, dy], "o": [dx, dy]}}
    # (handles in frame fractions, like pos_x / pos_y); a time missing here = Linear (the old straight path)
    spatial: dict = field(default_factory=dict)
    # chuyển cảnh
    trans_in: dict | None = None    # {"type": "cross", "dur": 1.0}
    trans_out: dict | None = None
    # màu Lumetri
    lumetri: dict = field(default_factory=dict)
    # video effects stack (see effects.py): [{"id", "type", "on", "params": {...}}, ...]
    effects: list = field(default_factory=list)
    # âm thanh
    volume: float = 1.0
    pan: float = 0.0
    muted: bool = False
    audio_fade_in: float = 0.0
    audio_fade_out: float = 0.0
    # curve of each fade (AUDIO_TRANSITIONS); "" = the old linear fade inside the clip. A typed fade-out
    # meeting a typed fade-in of the next clip on the track is a crossfade centred on the cut (ffmpeg_utils)
    audio_fade_in_type: str = ""
    audio_fade_out_type: str = ""
    role: str = ""
    denoise: float = 0.0
    enhance: bool = False
    duck: bool = False
    duck_amount: float = 0.6
    dehum: str = ""            # Essential Sound > Repair > DeHum: "" | "50" | "60" Hz (and harmonics)
    rumble: float = 0.0        # Repair > Reduce Rumble 0..1 (low cut, 60..150 Hz)
    dereverb: float = 0.0      # Repair > Reduce Reverb 0..1 (downward expander on the tails)
    dyn_gate: float = 0.0      # Clarity > Dynamics > Auto Gate 0..1 (threshold)
    dyn_comp: float = 0.0      # Dynamics > Compressor 0..1
    dyn_limit: float = 0.0     # Dynamics > Limiter ceiling in dB (0 = off)
    deess: float = 0.0         # Repair > DeEss amount 0..1
    reverb: float = 0.0        # Creative > Reverb amount 0..1
    reverb_type: str = "room"  # see sound.REVERB_TYPES (convolution impulse responses)
    eq: str = ""               # EQ preset (sound.EQ_PRESETS), "" = none
    # chữ
    graphic_layers: list = field(default_factory=list)
    graphic_groups: dict = field(default_factory=dict)
    caption_overrides: list = field(default_factory=list)
    paragraph_width: float = 0.
    shape_points: list = field(default_factory=list)
    text: str = ""
    text_options: dict = field(default_factory=dict)
    text_horizontal: float = 1.
    font_family: str = "Arial"
    font_size: int = 72
    bold: bool = True
    italic: bool = False
    color: str = "#ffffff"
    gradient: bool = False
    color2: str = "#ffcc00"
    outline_color: str = "#000000"
    outline_width: float = 0.0
    bg_enabled: bool = False
    bg_color: str = "#000000"
    bg_opacity: float = 0.6
    shadows: list = field(default_factory=list)
    # hình khối / nền màu
    shape: str = "rect"
    shape_w: float = 0.4
    shape_h: float = 0.15
    fill: str = "#2d8ceb"
    stroke_color: str = "#ffffff"
    stroke_width: float = 0.0
    radius: float = 0.0
    unrendered: dict = field(default_factory=dict)
    track_matte: dict = field(default_factory=dict)
    sync_origin: float | None = None
    angle_name: str = ""
    raw_voice: bool = False  # new voice takes keep the mic spectrum, even with a Dialogue tag
    sync_pair_id: str = ""  # former link for offset display only, never linked editing

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def source_duration(self) -> float:
        return self.duration * self.speed

    @property
    def name(self) -> str:
        if self.label:
            return self.label
        if self.kind == "text":
            first = (self.text or "").strip().splitlines()
            return first[0] if first else "(empty text)"
        if self.kind == "shape":
            return "Rectangle" if self.shape == "rect" else "Ellipse"
        if self.kind == "color":
            return "Color Matte"
        if self.kind == "adjust":
            return "Adjustment Layer"
        if self.kind == "nest":
            return "Nested Sequence"
        if self.kind == "bars":
            return "Bars and Tone"
        if self.kind == "leader":
            return "Universal Counting Leader"
        return os.path.basename(self.path)

    # ------------------------------------------------ keyframe
    def animated(self, attr: str) -> bool:
        return bool(self.keyframes.get(attr))

    def effect(self, fid: str) -> dict | None:
        return next((e for e in self.effects if e.get("id") == fid), None)

    def graphic_item(self, layer_id):
        return next((x for x in self.graphic_layers if x["id"] == layer_id), None)

    def base_value(self, attr: str):
        """Un-keyframed value of a property; "fx:<id>:<param>" names an effect parameter."""
        if attr.startswith("layer:"):
            _, lid, field = attr.split(":")
            return (self.graphic_item(lid) or {}).get(field, 1. if field in ("scale", "opacity") else 0.)
        if attr.startswith("fx:"):
            _, fid, key = attr.split(":", 2)
            e = self.effect(fid)
            if e is None:
                return 0.0
            if key.startswith("mask:"):     # the effect's own mask: "fx:<id>:mask:<field>"
                return (e.get("mask") or {}).get(key[5:], MASK_DEFAULT.get(key[5:], 0.0))
            if key not in e["params"]:
                from .effects import param_spec
                spec = param_spec(e["type"], key)
                return spec["default"] if spec else 0.0
            return e["params"][key]
        if attr.startswith("mask:"):     # mask geometry: "mask:x", "mask:w", ..., "mask:pts" (Pen path)
            key = attr[5:]
            v = (self.mask or {}).get(key, MASK_DEFAULT.get(key, [] if key == "pts" else 0.0))
            return [list(q) for q in v] if key == "pts" else v
        return getattr(self, attr)

    def set_base(self, attr: str, v) -> None:
        if attr.startswith("layer:"):
            _, lid, field = attr.split(":")
            item = self.graphic_item(lid)
            if item is not None:
                item[field] = v
            return
        if attr.startswith("fx:"):
            _, fid, key = attr.split(":", 2)
            e = self.effect(fid)
            if e is not None and key.startswith("mask:"):
                if e.get("mask") is not None:
                    e["mask"] = {**e["mask"], key[5:]: v}
            elif e is not None:
                e["params"][key] = v
            return
        if attr.startswith("mask:"):
            if self.mask is not None:
                key = attr[5:]
                self.mask = {**self.mask, key: [list(q) for q in v] if key == "pts" else v}
            return
        setattr(self, attr, v)

    def value(self, attr: str, t_abs: float) -> float:
        if self.spatial and attr in POS_ATTRS:
            return self.position(t_abs - self.start)[0 if attr == "pos_x" else 1]
        keys = self.keyframes.get(attr)
        if not keys:
            return self.base_value(attr)
        return keys_value(keys, t_abs - self.start)

    # ---- Spatial Interpolation (motion path of Position)
    def _axis(self, attr: str, t_rel: float) -> float:
        keys = self.keyframes.get(attr)
        return keys_value(keys, t_rel) if keys else self.base_value(attr)

    def pos_times(self) -> list:
        """Clip times of the Position keys (X and Y may have their keys at different times)."""
        out = []
        for t in sorted(k[0] for a in POS_ATTRS for k in self.keyframes.get(a, [])):
            if not out or t - out[-1] > 1e-3:
                out.append(t)
        return out

    def spatial_at(self, t_rel: float) -> dict:
        """Spatial settings of the Position key at t_rel ({} = Linear)."""
        for k, v in self.spatial.items():
            try:
                if abs(float(k) - t_rel) < 1e-3:
                    return v
            except ValueError:
                continue
        return {}

    def spatial_mode(self, t_rel: float) -> str:
        m = self.spatial_at(t_rel).get("mode", "linear")
        return m if m in SPATIAL_MODES else "linear"

    def _spatial_key(self, t_rel: float) -> str:
        for k in self.spatial:
            try:
                if abs(float(k) - t_rel) < 1e-3:
                    return k
            except ValueError:
                continue
        return f"{round(t_rel, 4):.4f}"

    def set_spatial(self, t_rel: float, mode: str) -> None:
        """Linear / Bezier for the Position key at t_rel (Linear removes its handles)."""
        k = self._spatial_key(t_rel)
        if mode == "bezier":
            self.spatial[k] = {"mode": "bezier", **{s: v for s, v in self.spatial.get(k, {}).items() if s in "io"}}
        else:
            self.spatial.pop(k, None)

    def set_spatial_handle(self, t_rel: float, side: str, dx: float, dy: float, both: bool = True) -> None:
        """A path handle dragged in the Program Monitor: the key becomes Bezier; both = the opposite handle
        mirrors it (a smooth path through the key); without, only this side moves."""
        k = self._spatial_key(t_rel)
        sp = dict(self.spatial.get(k, {}))
        if sp.get("mode") != "bezier":
            sp = {"mode": "bezier"}
        other = "i" if side == "o" else "o"
        if other not in sp:
            sp[other] = [round(-x, 5) for x in self.path_handle(t_rel, side)]
        sp[side] = [round(dx, 5), round(dy, 5)]
        if both:
            sp[other] = [round(-dx, 5), round(-dy, 5)]
        self.spatial[k] = sp

    def move_spatial(self, moves) -> None:
        """Position keys moved in time [(old time, new time)]: their spatial settings go with them."""
        taken = []
        for t_old, t_new in {(round(a, 4), round(b, 4)) for a, b in moves if abs(b - a) > 1e-6}:
            k = self._spatial_key(t_old)
            if k in self.spatial:
                taken.append((self.spatial.pop(k), t_new))
        for v, t_new in taken:
            self.spatial[f"{t_new:.4f}"] = v

    def _pos_at_key(self, t_rel: float) -> tuple:
        return self._axis("pos_x", t_rel), self._axis("pos_y", t_rel)

    def path_handle(self, t_rel: float, side: str) -> tuple:
        """(dx, dy) of a Bezier key's path handle: the stored one, else automatic (along its neighbours)."""
        sp = self.spatial_at(t_rel)
        if side in sp:
            return tuple(sp[side])
        ts = self.pos_times()
        i = min(range(len(ts)), key=lambda j: abs(ts[j] - t_rel)) if ts else 0
        if len(ts) < 2:
            return 0.0, 0.0
        a = self._pos_at_key(ts[max(0, i - 1)])
        b = self._pos_at_key(ts[min(len(ts) - 1, i + 1)])
        dx, dy = (b[0] - a[0]) / 6, (b[1] - a[1]) / 6
        if i == 0 or i == len(ts) - 1:
            dx, dy = dx * 2, dy * 2        # end keys: a third of the way to the only neighbour
        return (dx, dy) if side == "o" else (-dx, -dy)

    def position(self, t_rel: float) -> tuple:
        """(pos_x, pos_y) at clip time t_rel. Between two Position keys where either is Bezier the point runs on
        the curved path; how far along it follows the temporal interpolation (the straight path's progress)."""
        x, y = self._axis("pos_x", t_rel), self._axis("pos_y", t_rel)
        if not self.spatial:
            return x, y
        ts = self.pos_times()
        if len(ts) < 2 or t_rel <= ts[0] or t_rel >= ts[-1]:
            return x, y
        i = next(j for j in range(len(ts) - 1) if ts[j] <= t_rel < ts[j + 1])
        b0, b1 = self.spatial_mode(ts[i]) == "bezier", self.spatial_mode(ts[i + 1]) == "bezier"
        if not (b0 or b1):
            return x, y
        p0, p1 = self._pos_at_key(ts[i]), self._pos_at_key(ts[i + 1])
        h0 = self.path_handle(ts[i], "o") if b0 else (0.0, 0.0)
        h1 = self.path_handle(ts[i + 1], "i") if b1 else (0.0, 0.0)
        c1 = (p0[0] + h0[0], p0[1] + h0[1])
        c2 = (p1[0] + h1[0], p1[1] + h1[1])
        cx, cy = p1[0] - p0[0], p1[1] - p0[1]
        l2 = cx * cx + cy * cy
        if l2 < 1e-12:
            f = (t_rel - ts[i]) / max(1e-9, ts[i + 1] - ts[i])
        else:
            f = max(0.0, min(1.0, ((x - p0[0]) * cx + (y - p0[1]) * cy) / l2))
        return bezier_at_length(p0, c1, c2, p1, f)

    def contains_key_time(self, t: float) -> bool:
        return -1e-4 <= t <= self.duration + 1e-4

    def motion_path(self, n: int = 120) -> list:
        """[(clip time, x, y)] along the Position keys (for drawing the path in the Program Monitor)."""
        ts = self.pos_times()
        if len(ts) < 2:
            return []
        start, end = max(0., ts[0]), min(self.duration, ts[-1])
        if end <= start:
            return []
        return [(t, *self.position(t)) for t in (start + (end - start) * i / n for i in range(n + 1))]

    def fx_mask_at(self, e: dict, t_abs: float) -> dict | None:
        """An effect's own mask (limits where the effect shows) with keyframes evaluated, or None."""
        if not e.get("mask"):
            return None
        m = {**MASK_DEFAULT, **e["mask"]}
        pre = f"fx:{e['id']}:mask:"
        for attr in self.keyframes:
            if attr.startswith(pre):
                m[attr[len(pre):]] = self.value(attr, t_abs)
        return m

    def mask_at(self, t_abs: float) -> dict | None:
        """The mask with its keyframed geometry evaluated at sequence time t_abs."""
        if not self.mask:
            return None
        m = dict(self.mask)
        for attr in self.keyframes:
            if attr.startswith("mask:"):
                m[attr[5:]] = self.value(attr, t_abs)
        return m

    def clear_mask(self) -> None:
        self.mask = None
        for attr in [a for a in self.keyframes if a.startswith("mask:")]:
            del self.keyframes[attr]

    def marker_time(self, source):
        """Invert monotone time remapping. Return None outside the trimmed interval."""
        if self.hold >= 0:
            return self.start if abs(source - self.hold) < .001 else None
        offset = source - self.in_point
        if offset < 0 or offset >= self.source_duration:
            return None
        if self.reverse:
            offset = max(0., self.source_duration - offset - .001)
        if not self.keyframes.get("remap"):
            t = self.start + offset / max(self.remap * self.speed, 1e-9)
            return t if t < self.end else None
        lo, hi = 0., self.duration
        for _ in range(26):
            mid = (lo + hi) / 2
            if self.remap_offset(mid) * self.speed < offset:
                lo = mid
            else:
                hi = mid
        return self.start + lo

    def edge_in_point(self, edge: str, delta: float) -> float:
        """in_point after moving one edge by delta seconds (l: the start moves by delta; r: the duration grows
        by delta). Reverse Speed shows the span backwards, so its In is set by the right edge."""
        if self.kind not in TIMED_KINDS:
            return self.in_point
        if self.reverse:
            return self.in_point - delta * self.speed if edge == "r" else self.in_point
        return self.in_point + delta * self.speed if edge == "l" else self.in_point

    def src_time(self, t: float) -> float:
        """Sequence time -> source time: Time Remapping and speed, backwards for Reverse Speed, one frame
        for a Frame Hold. (Not clamped to the file: Renderer.source_time does that.)"""
        if self.hold >= 0:
            return self.hold
        off = self.remap_offset(t - self.start) * self.speed
        if self.reverse:
            return self.in_point + max(0.0, self.source_duration - off - 1e-3)
        return self.in_point + off

    def remap_offset(self, dt: float) -> float:
        """Time Remapping: clip time -> source offset (integral of the remap speed, before clip.speed)."""
        keys = self.keyframes.get("remap")
        if not keys:
            return dt * max(0.0, self.remap)
        key = (self.id, repr(keys), round(self.duration, 4), self.start)
        table = _REMAP_CACHE.get(key)
        if table is None:
            import numpy as np
            n = max(2, int(self.duration * 120) + 2)        # 1/120 s steps
            ts = np.linspace(0.0, self.duration, n)
            v = np.array([max(0.0, self.value("remap", self.start + x)) for x in ts])
            cum = np.concatenate([[0.0], np.cumsum((v[1:] + v[:-1]) * 0.5 * np.diff(ts))])
            if len(_REMAP_CACHE) > 64:
                _REMAP_CACHE.clear()
            table = _REMAP_CACHE[key] = (ts, cum)
        import numpy as np
        ts, cum = table
        return float(np.interp(dt, ts, cum))

    def key_at(self, attr: str, t_rel: float, tol: float = 1e-3):
        return next((k for k in self.keyframes.get(attr, []) if abs(k[0] - t_rel) < tol), None)

    def set_interp(self, attr: str, t_rel: float, mode: str) -> bool:
        k = self.key_at(attr, t_rel)
        if k is None or mode not in INTERPOLATIONS:
            return False
        infl = dict(key_infl(k))
        # handle speeds that the new mode does not keep (Linear / Hold / Auto: computed; Ease: flat on its side)
        drop = {"linear": ("so", "si", "s"), "hold": ("so", "si", "s"), "auto_bezier": ("so", "si", "s"),
                "ease_in": ("si", "s"), "ease_out": ("so", "s"), "bezier": ("s",), "continuous": ()}[mode]
        if mode == "continuous" and "s" not in infl and ("so" in infl or "si" in infl):
            infl["s"] = infl.get("so", infl.get("si"))
        if mode == "bezier" and "s" in infl:
            infl.setdefault("so", infl["s"])
            infl.setdefault("si", infl["s"])
        if mode == "continuous":
            drop = ("so", "si")
        for x in drop:
            infl.pop(x, None)
        del k[2:]
        if mode != "bezier" or infl:
            k.append(mode)
        if infl:
            k.append(infl)
        return True

    @staticmethod
    def set_handle(keys: list, j: int, side: str, influence: float, speed: float) -> None:
        """A graph handle of key j dragged: its influence (0.02..1 of the segment) and speed (value / second).
        Auto Bezier becomes Continuous (both sides keep one speed), Linear / Ease become Bezier (Premiere)."""
        k = keys[j]
        m = key_interp(k)
        if m == "auto_bezier":
            m = "continuous"
        elif m not in ("bezier", "continuous"):
            m = "bezier"
        infl = dict(key_infl(k))
        infl[side] = round(max(0.02, min(1.0, influence)), 4)
        if m == "continuous":
            infl["s"] = float(speed)
            infl.pop("so", None)
            infl.pop("si", None)
        else:
            infl["s" + side] = float(speed)
            other = "i" if side == "o" else "o"
            if "s" + other not in infl and ((side == "o" and j > 0) or (side == "i" and j < len(keys) - 1)):
                infl["s" + other] = key_tangent(keys, j, other)[1]   # the other handle stays where it was
        del k[2:]
        k.append(m)
        k.append(infl)

    @staticmethod
    def key_speed(keys: list, j: int, side: str) -> float:
        """The speed the curve really has leaving (side "o") / arriving at ("i") key j (value / second)."""
        return keys_velocity(keys, keys[j][0], side)

    @staticmethod
    def velocity_split(keys: list, j: int) -> bool:
        """Do the speeds arriving at and leaving key j differ (Bezier with broken handles, Linear corner)?"""
        if not 0 < j < len(keys) - 1:
            return False
        a, b = Clip.key_speed(keys, j, "i"), Clip.key_speed(keys, j, "o")
        return abs(a - b) > 1e-4 * max(1.0, abs(a), abs(b))

    @staticmethod
    def set_velocity(keys: list, j: int, side: str, influence: float, speed: float, joined: bool) -> None:
        """A Velocity Graph handle of key j dragged: its speed (value / second) and influence (0.02..1 of the
        segment). joined: both sides take the speed (Continuous Bezier); else only this side changes and the
        other keeps the speed it has now (Bezier, the handles are split)."""
        k = keys[j]
        other = "i" if side == "o" else "o"
        has_other = 0 < j < len(keys) - 1
        keep = Clip.key_speed(keys, j, other) if has_other else None
        infl = dict(key_infl(k))
        for x in ("s", "so", "si"):
            infl.pop(x, None)
        infl[side] = round(max(0.02, min(1.0, float(influence))), 4)
        if joined and has_other:
            infl["s"] = float(speed)
            mode = "continuous"
        else:
            infl["s" + side] = float(speed)
            if keep is not None:
                infl["s" + other] = keep
            mode = "bezier"
        del k[2:]
        k.append(mode)
        k.append(infl)

    @staticmethod
    def join_velocity(keys: list, j: int) -> bool:
        """Ctrl + click a split handle: both sides take their mean speed again (Continuous Bezier)."""
        if not 0 < j < len(keys) - 1:
            return False
        sp = (Clip.key_speed(keys, j, "i") + Clip.key_speed(keys, j, "o")) / 2
        k = keys[j]
        infl = dict(key_infl(k))
        for x in ("so", "si"):
            infl.pop(x, None)
        infl["s"] = sp
        del k[2:]
        k.append("continuous")
        k.append(infl)
        return True

    @staticmethod
    def set_key_velocity(keys: list, j: int, sides: dict, joined: bool) -> None:
        """Keyframe Velocity dialog: sides = {"i" / "o": (speed value / second, influence 0..1)}."""
        k = keys[j]
        infl = dict(key_infl(k))
        for x in ("s", "so", "si"):
            infl.pop(x, None)
        for side, (sp, inf) in sides.items():
            infl[side] = round(max(0.02, min(1.0, float(inf))), 4)
            infl["s" + side] = float(sp)
        mode = "bezier"
        if joined and len(sides) == 2:
            infl["s"] = float(sides["o"][0])
            infl.pop("so")
            infl.pop("si")
            mode = "continuous"
        del k[2:]
        k.append(mode)
        k.append(infl)

    @staticmethod
    def set_influence(k, side: str, value: float) -> None:
        """side "o" (leaving the key) or "i" (arriving); value 0.02..1 of the segment length."""
        if len(k) < 3:
            k.append(key_interp(k))
        if len(k) < 4 or not isinstance(k[3], dict):
            del k[3:]
            k.append({})
        k[3][side] = round(max(0.02, min(1.0, value)), 4)

    def set_value(self, attr: str, t_abs: float, v: float) -> None:
        keys = self.keyframes.get(attr)
        if not keys:
            self.set_base(attr, v)
            return
        t = round(max(0.0, min(self.duration, t_abs - self.start)), 4)
        for k in keys:
            if abs(k[0] - t) < 1e-3:
                k[1] = v
                break
        else:
            keys.append([t, v, "linear"])        # a new keyframe is Linear (Premiere's default)
            keys.sort(key=lambda k: k[0])

    def toggle_animation(self, attr: str, t_abs: float) -> None:
        if self.animated(attr):
            self.set_base(attr, self.value(attr, t_abs))
            self.keyframes.pop(attr, None)
        else:
            t = round(max(0.0, min(self.duration, t_abs - self.start)), 4)
            self.keyframes[attr] = [[t, self.base_value(attr), "linear"]]

    def has_lumetri(self) -> bool:
        return any(abs(v) > 1e-6 for k, v in self.lumetri.items() if isinstance(v, (int, float))
                   and k != "lut_intensity") or bool(self.lumetri.get("lut")) or \
            any(k.startswith(("curve_", "wheel_")) for k in self.lumetri)


def default_tracks(video: int = 2, audio: int = 2) -> list[Track]:
    """A new sequence: V1, V2 and A1, A2 (more tracks appear when a clip is dragged past the last one;
    the Captions track is added with the first caption). New Sequence > Tracks may ask for other counts."""
    video, audio = max(1, int(video)), max(1, int(audio))
    return [Track("video", f"V{i}") for i in range(video, 0, -1)] + \
        [Track("audio", f"A{i}") for i in range(1, audio + 1)]


MIX_MIN_DB, MIX_MAX_DB = -60.0, 15.0


def db_gain(db: float) -> float:
    """dB -> linear gain; MIX_MIN_DB and below = silent (-inf)."""
    return 0.0 if db <= MIX_MIN_DB + 1e-9 else 10 ** (db / 20)


def mix_curve_gain(keys: list, t):
    """Linear gain of the Mix row's volume keyframes at time(s) t (numpy array or float); dB interpolated
    linearly, held before the first / after the last key, <= MIX_MIN_DB = silent."""
    import numpy as np
    db = np.interp(t, [k[0] for k in keys], [k[1] for k in keys])
    return np.where(db <= MIX_MIN_DB + 1e-6, 0.0, np.power(10.0, db / 20.0))


def fmt_db(db: float) -> str:
    """Mix volume as Premiere shows it: "0.0", "-6.0", "+3.5"… and "-∞" when silent."""
    if db <= MIX_MIN_DB + 1e-9:
        return "-\u221e"
    return f"{db:+.1f}" if db > 0.04 else f"{db:.1f}".replace("-0.0", "0.0")


class PlaybackIndex:
    # Read-only clip geometry for one high-rate Program callback.
    @classmethod
    def for_frame(cls, project, previous):
        # A trim or undo can change geometry without changing the clip count.
        signature = [(id(c), c.id, c.track_id, c.start, c.duration) for c in project.clips]
        if previous is not None and previous.signature == signature:
            return previous
        index = cls()
        index.signature = signature
        index.by_id = {}
        index.rows = {}
        index.finders = {}
        for c in project.clips:
            index.by_id.setdefault(c.id, c)
            index.rows.setdefault(c.track_id, []).append(c)
        for row in index.rows.values():
            row.sort(key=lambda c: c.start)
        index.duration = max((c.end for c in project.clips), default=0.)
        from .native_core import playback
        index.window = playback.window if playback is not None else None
        if index.window:
            from array import array

            def pack(clips):
                return tuple(clips), array("d", (v for c in clips for v in (c.start, c.end))).tobytes()

            index.all_clips = pack(project.clips)
            index.positions = {c.id: i for i, c in enumerate(project.clips)}
            index.spans = {tid: pack(row) for tid, row in index.rows.items()}
            if len(index.positions) != len(project.clips):
                index.window = None
        return index

    def cuts(self, t, until, margin, streams):
        # Retain streams outside the window to hand them across a contiguous cut.
        keep = tuple(sorted(self.positions[k] for k in streams if k in self.positions))
        return self.window(*self.all_clips, t, until, margin, False, keep)

    def visible(self, tid, t, margin):
        return self.window(*self.spans[tid], t + 1e-9, t, margin, True, ())


@dataclass
class Project:
    _frame_index = None

    width: int = 1920
    height: int = 1080
    fps: int = 30
    tracks: list = field(default_factory=default_tracks)
    clips: list = field(default_factory=list)
    media: dict = field(default_factory=dict)
    bins: list = field(default_factory=list)
    search_bins: dict = field(default_factory=dict)
    item_labels: dict = field(default_factory=dict)
    markers: list = field(default_factory=list)   # {"t":, "name":, "color":}
    in_point: float = -1.0
    out_point: float = -1.0
    # source patching: track id the Source monitor's video / audio go to; "" = default (V1 / A1), "off" = none
    patch_video: str = ""
    patch_audio: str = ""
    # Text-Based Editing transcript (see transcript.py): [{"s", "e", "words": [[s, e, w], ...]}, ...]
    transcript: list = field(default_factory=list)
    transcript_source: dict = field(default_factory=dict)
    # the sequence's Mix track (master) volume in dB, like Premiere's "Mix 0.0"; <= MIX_MIN_DB = silent
    submix_db: float = 0.
    submixes: dict = field(default_factory=dict)
    master_volume: float = 0.0
    # volume keyframes on the Mix row: [[t (sequence time), dB], ...], linear in dB, added to master_volume
    mix_keys: list = field(default_factory=list)
    # New Sequence / Sequence Settings choices of the open sequence (panels/new_sequence.py): exact "rate" (29.97…;
    # the timeline works in whole frames of `fps`), editing mode, pixel aspect, fields, color space, sample
    # rate, preview format, render switches. {} = defaults
    settings: dict = field(default_factory=dict)
    # Clip > Make Subclip: {"id", "name", "path", "in", "out", "bin"} (a range of a media file)
    subclips: list = field(default_factory=list)
    # Project panel Freeform View: item key (media path or "sub:<id>") -> [x, y]
    freeform: dict = field(default_factory=dict)
    # File > New items (synthetic.py): Color Matte, Adjustment Layer, Bars and Tone… (key "syn:<id>")
    synthetics: list = field(default_factory=list)
    # Sequences. The fields above from width to transcript (SEQ_FIELDS) belong to the OPEN sequence
    # (seq_id); every other sequence is kept serialized in `packed` (id -> dict of SEQ_FIELDS).
    # `seqs` lists all of them in order with their Project-panel data: {"id", "name", "bin"}.
    seq_id: str = field(default_factory=new_id)
    seqs: list = field(default_factory=list)
    packed: dict = field(default_factory=dict)
    # the last sequence was deleted: the open sequence (always there, empty) is hidden until a new one is
    # made, media is dropped into the Timeline or a clip lands in it
    no_seq: bool = False
    collected: bool = False
    caption_limits: dict = field(default_factory=dict)

    # ------------------------------------------------ sequences
    def _metas(self) -> list:
        if not any(m["id"] == self.seq_id for m in self.seqs):
            self.seqs.insert(0, {"id": self.seq_id, "name": f"Sequence {len(self.seqs) + 1:02d}", "bin": ""})
        return self.seqs

    def seq_meta(self, sid: str) -> dict | None:
        return next((m for m in self._metas() if m["id"] == sid), None)

    @property
    def seq_name(self) -> str:
        return "(no sequences)" if self.no_seq else self.seq_meta(self.seq_id)["name"]

    def sequence_ids(self) -> list[str]:
        return [m["id"] for m in self._metas()]

    def visible_seqs(self) -> list[dict]:
        """The sequences the Project panel and the Timeline tabs show (none after the last was deleted)."""
        return [] if self.no_seq else self._metas()

    def clear_active(self) -> None:
        """Empty the open sequence (Delete of the last sequence): no clips, default tracks, no marks."""
        self.clips, self.tracks, self.markers, self.transcript, self.mix_keys = [], default_tracks(), [], [], []
        self.in_point = self.out_point = -1.0
        self.patch_video = self.patch_audio = ""
        self.submix_db = 0.
        self.submixes = {}
        self.transcript_source = {}
        self.master_volume = 0.0
        self.settings = {}

    def transcript_signature(self, captions=False):
        from .transcript import sources
        return sources(self, captions)

    def mark_transcribed(self, captions=False):
        self.transcript_source = {"captions": captions, "signature": self.transcript_signature(captions)}

    def transcript_stale(self):
        src = self.transcript_source
        return bool(self.transcript and (not src or
                    src["signature"] != self.transcript_signature(src["captions"])))

    def _pack_active(self, previous=None) -> dict:
        def snapshot(c):
            old = previous.get(c.id) if previous else None
            return old if old is not None and vars(c)==old else asdict(c)

        return {"width": self.width, "height": self.height, "fps": self.fps,
                "tracks": [asdict(t) for t in self.tracks], "clips": [snapshot(c) for c in self.clips],
                "markers": _plain(self.markers), "in_point": self.in_point, "out_point": self.out_point,
                "patch_video": self.patch_video, "patch_audio": self.patch_audio,
                "transcript_source": _plain(self.transcript_source),
                "transcript": _plain(self.transcript), "master_volume": self.master_volume, "submix_db": self.submix_db,
                "submixes": _plain(self.submixes), "mix_keys": _plain(self.mix_keys), "settings": _plain(self.settings)}

    def _unpack(self, d: dict, own: bool = False) -> None:
        """Make `d` (a sequence's content) the live fields. own=True: `d` is a private copy nobody else
        holds, so its lists and dicts are used as they are."""
        cp = (lambda v: v) if own else _plain

        def build(klass, data):
            names = _field_set(klass)
            if own and klass is Clip and data.keys()==names:
                item = object.__new__(Clip)
                item.__dict__.update(data)
                return item
            return klass(**{k: cp(v) for k, v in data.items() if k in names})
        self.width, self.height, self.fps = d.get("width", 1920), d.get("height", 1080), d.get("fps", 30)
        tracks = []
        for t in d.get("tracks", []):
            if t.get("kind") == "text":      # dự án HuyCut 1: track chữ -> track video
                t = dict(t, kind="video")
            tracks.append(build(Track, t))
        self.tracks = tracks or default_tracks()
        self.clips = [build(Clip, c) for c in d.get("clips", [])]
        from .effects import EFFECT_ALIASES, migrate
        if EFFECT_ALIASES:                  # effect types renamed since the project was saved
            for c in self.clips:
                migrate(c.effects)
        self.markers = cp(d.get("markers", []))
        self.in_point = d.get("in_point", -1.0)
        self.out_point = d.get("out_point", -1.0)
        self.patch_video = d.get("patch_video", "")
        self.patch_audio = d.get("patch_audio", "")
        self.transcript = cp(d.get("transcript", []))
        self.transcript_source = cp(d.get("transcript_source", {}))
        self.submix_db = float(d.get("submix_db", 0.))
        self.submixes = cp(d.get("submixes", {}))
        if self.submixes:
            from .routing import returns
            returns(self.submixes, self.submix_db)
        self.master_volume = float(d.get("master_volume", 0.0))
        self.mix_keys = [[float(k[0]), float(k[1])] for k in d.get("mix_keys", [])]
        self.settings = cp(d.get("settings", {}))

    @property
    def rate(self) -> float:
        """The open sequence's exact frame rate (29.97 for a 29.97 timebase; `fps` is the whole-frame grid)."""
        r = self.settings.get("rate")
        return float(r) if r and abs(float(r) - self.fps) < 1 else float(self.fps)

    @property
    def clock(self):
        return self.seq_clock(self.seq_id)

    def seq_clock(self, sid):
        from .timecode import FrameClock, NDF, DF, formats
        if sid == self.seq_id:
            st, rate = self.settings, self.rate
        else:
            d = self.packed.get(sid) or {}
            st = d.get("settings") or {}
            fps = d.get("fps", self.fps)
            rate = float(st.get("rate") or fps)
            if abs(rate - fps) >= 1:
                rate = fps
        mode = st.get("display_format", NDF)
        if mode == DF and DF not in formats(rate):
            mode = NDF
        return FrameClock(rate, mode, max(0, int(st.get("start_frame", 0))))

    def seq_data(self, sid: str) -> dict | None:
        """A sequence's content (SEQ_FIELDS). The open one is packed fresh; others are the stored dicts."""
        if sid == self.seq_id:
            return self._pack_active()
        return self.packed.get(sid)

    def seq_duration(self, sid: str) -> float:
        if sid == self.seq_id:          # the open one: from the live clips, without packing them
            return max((c.start + c.duration for c in self.clips), default=0.0)
        d = self.seq_data(sid)
        return max((c["start"] + c["duration"] for c in (d or {}).get("clips", [])), default=0.0)

    def seq_head(self, sid: str) -> dict:
        """A sequence's frame size and rate (cheap: the open one is not packed)."""
        if sid == self.seq_id:
            return {"width": self.width, "height": self.height, "fps": self.fps}
        d = self.packed.get(sid) or {}
        return {k: d[k] for k in ("width", "height", "fps") if k in d}

    def switch(self, sid: str) -> bool:
        """Open another sequence: the current one is packed away, `sid` becomes the live fields."""
        if sid == self.seq_id or sid not in self.packed:
            return False
        self._metas()
        self.packed[self.seq_id] = self._pack_active()
        self._unpack(self.packed.pop(sid))
        self.seq_id = sid
        return True

    def add_sequence(self, name: str, content: dict | None = None) -> str:
        sid = new_id()
        self._metas().append({"id": sid, "name": name, "bin": ""})
        self.packed[sid] = content if content is not None else {
            "width": self.width, "height": self.height, "fps": self.fps,
            "tracks": [asdict(t) for t in default_tracks()], "clips": []}
        return sid

    def remove_sequence(self, sid: str) -> bool:
        if sid == self.seq_id or sid not in self.packed:
            return False
        del self.packed[sid]
        self.seqs = [m for m in self.seqs if m["id"] != sid]
        return True

    def refs_of(self, sid: str) -> set[str]:
        """Sequences that sequence `sid` shows through nest clips (directly)."""
        d = self.seq_data(sid) or {}
        return {c.get("seq_ref") for c in d.get("clips", []) if c.get("seq_ref")}

    def reaches(self, sid: str, target: str) -> bool:
        """Does sequence `sid` show `target` (itself or through nests at any depth)? Used to refuse cycles."""
        seen, todo = set(), [sid]
        while todo:
            x = todo.pop()
            if x == target:
                return True
            if x in seen:
                continue
            seen.add(x)
            todo += list(self.refs_of(x))
        return False

    def used_sequences(self) -> set[str]:
        return set().union(*(self.refs_of(i) for i in self.sequence_ids()))

    def all_clips(self):
        """Every clip of every sequence: Clip objects of the open one, stored dicts of the others."""
        yield from self.clips
        for sid, d in self.packed.items():
            yield from d.get("clips", [])

    def synthetic(self, key: str) -> dict | None:
        sid = key[4:] if key.startswith("syn:") else key
        return next((x for x in self.synthetics if x["id"] == sid), None)

    def synthetic_clips(self, sid: str) -> list:
        """Every clip (Clip objects and stored dicts of closed sequences) made from a synthetic item."""
        return [c for c in self.all_clips() if (c.syn_ref if isinstance(c, Clip) else c.get("syn_ref")) == sid]

    def clip_uses(self, path: str) -> int:
        """How many clips (in all sequences) and subclips use a media file (or a "syn:<id>" item)."""
        if path.startswith("syn:"):
            return len(self.synthetic_clips(path[4:]))
        n = sum(1 for c in self.all_clips() if (c.path if isinstance(c, Clip) else c.get("path")) == path)
        return n + sum(1 for x in self.subclips if x.get("path") == path)

    def subclip(self, key: str) -> dict | None:
        """A subclip by id, or by its Project panel key "sub:<id>"."""
        sid = key[4:] if key.startswith("sub:") else key
        return next((x for x in self.subclips if x["id"] == sid), None)

    def nest_source(self, clip: "Clip") -> dict | None:
        """The dict a nest clip shows (stored object for a closed sequence: its identity is a cache key)."""
        if clip.seq_ref:
            return self.seq_data(clip.seq_ref)
        return clip.nested

    def followed_angles(self, audio):
        """Camera cuts sharing this audio nest's source and timeline mapping."""
        if not audio.follow_track:
            return []
        return [c for c in self.clips_on(audio.follow_track)
                if c.camera and c.seq_ref == audio.seq_ref and c.enabled
                and c.start < audio.end and c.end > audio.start
                and abs(c.start - c.in_point - (audio.start - audio.in_point)) < 1e-4]

    def nest_project(self, clip: "Clip") -> "Project | None":
        """The sequence inside a nest clip, sharing this project's media and sequences."""
        d = self.nest_source(clip)
        if d is None:
            return None
        sub = Project.from_dict({"width": self.width, "height": self.height, "fps": self.fps, **d, "version": 2})
        sub.media = self.media
        if clip.seq_ref:    # nests inside it resolve too (shared, read only)
            sub.seq_id = clip.seq_ref
            sub.seqs, sub.packed = self.seqs, self.packed
        if clip.kind == "audio" and clip.follow_track:
            # Build an audio-only child on the source clock. Missing angle audio is silence.
            track = Track("audio", "Camera Audio")
            ids = [tr.id for tr in reversed(sub.tracks_of("video"))]
            pieces = []
            for angle in self.followed_angles(clip):
                tid = angle.camera_id or (ids[angle.camera-1] if angle.camera <= len(ids) else "")
                for src in sub.clips_on(tid):
                    media = self.media.get(src.path)
                    if not (src.enabled and media and media.has_audio):
                        continue
                    lo = max(src.start, angle.in_point)
                    hi = min(src.end, angle.in_point + angle.duration)
                    if hi > lo:
                        pieces.append(Clip("audio", track.id, lo, hi-lo, path=src.path,
                                           in_point=src.in_point + lo-src.start, stream=src.stream))
            sub.tracks, sub.clips = [track], pieces
        return sub

    def track(self, track_id: str) -> Track | None:
        return next((t for t in self.tracks if t.id == track_id), None)

    def clip(self, clip_id: str | None) -> Clip | None:
        if not clip_id:
            return None
        if self._frame_index is not None:
            return self._frame_index.by_id.get(clip_id)
        return next((c for c in self.clips if c.id == clip_id), None)

    def clips_by_ids(self, ids) -> list[Clip]:
        """Resolve a selection in click order, without keeping a stale edit-time cache."""
        if len(ids) <= 2 or self._frame_index is not None:
            return [c for i in ids if (c := self.clip(i)) is not None]
        by_id = {}
        for c in self.clips:
            by_id.setdefault(c.id, c)
        return [by_id[i] for i in ids if i and i in by_id]

    def clips_on(self, track_id: str) -> list[Clip]:
        if self._frame_index is not None:
            return list(self._frame_index.rows.get(track_id, ()))
        return sorted((c for c in self.clips if c.track_id == track_id), key=lambda c: c.start)

    def duration(self) -> float:
        if self._frame_index is not None:
            return self._frame_index.duration
        return max((c.end for c in self.clips), default=0.0)

    def tracks_of(self, kind: str) -> list[Track]:
        return [t for t in self.tracks if t.kind == kind]

    def visual_tracks_bottom_up(self) -> list[Track]:
        vids = [t for t in reversed(self.tracks) if t.kind == "video"]
        caps = [t for t in reversed(self.tracks) if t.kind == "caption"]
        return vids + caps

    def linked(self, clip: Clip) -> list[Clip]:
        if not clip.link_id:
            return [clip]
        return [c for c in self.clips if c.link_id == clip.link_id]

    def max_duration(self, clip: Clip, in_point: float | None = None, speed: float | None = None) -> float:
        if clip.kind == "nest" or clip.seq_ref:
            end = max((c["start"] + c["duration"] for c in (self.nest_source(clip) or {}).get("clips", [])),
                      default=0.0)
            ip = clip.in_point if in_point is None else in_point
            sp = clip.speed if speed is None else speed
            return max(0.0, (end - ip) / sp)
        if clip.kind not in ("video", "audio"):
            return INF
        m = self.media.get(clip.path)
        if not m or m.duration <= 0:
            return INF
        ip = clip.in_point if in_point is None else in_point
        sp = clip.speed if speed is None else speed
        return max(0.0, (m.duration - ip) / sp)

    def edge_room(self, clip: Clip, edge: str) -> float:
        """Seconds the clip's edge can still extend over unused media (Reverse Speed swaps the two ends)."""
        if clip.kind not in TIMED_KINDS:
            return INF
        head = clip.in_point / clip.speed if clip.speed > 0 else INF
        tail = max(0.0, self.max_duration(clip) - clip.duration)
        if clip.reverse:
            head, tail = tail, head
        return head if edge == "l" else tail

    def is_free(self, track_id: str, start: float, duration: float, ignore=()) -> bool:
        eps = OVERLAP_EPS
        if isinstance(ignore, str):
            ignore = (ignore,)
        end = start + duration
        for c in self.clips:
            if c.track_id != track_id or c.id in ignore:
                continue
            if start < c.end - eps and end > c.start + eps:
                return False
        return start >= -eps

    def move_overlaps(self, moving, ignore) -> bool:
        """Batch equivalent of is_free for a group being dragged."""
        if len(moving) <= 2:
            return any(not self.is_free(c.track_id, c.start, c.duration, ignore) for c in moving)
        from bisect import bisect_left
        from itertools import accumulate

        eps = OVERLAP_EPS
        tracks = {c.track_id: [] for c in moving}
        for c in self.clips:
            if c.track_id in tracks and c.id not in ignore:
                tracks[c.track_id].append(c)
        bounds = {}
        for tid, row in tracks.items():
            row.sort(key=lambda c: c.start)
            starts = [c.start + eps for c in row]
            ends = list(accumulate((c.end - eps for c in row), max))
            bounds[tid] = starts, ends
        for c in moving:
            starts, ends = bounds[c.track_id]
            i = bisect_left(starts, c.start + c.duration)
            if c.start < -eps or (i and c.start < ends[i - 1]):
                return True
        return False

    def track_end(self, track_id: str) -> float:
        return max((c.end for c in self.clips if c.track_id == track_id), default=0.0)

    def neighbor_finder(self, track_id: str):
        """neighbors() for many clips of one track at once: an index built once (O(n)) instead of a scan of
        every clip per call (O(n²) over a render). Same answers, ties included (the later clip wins)."""
        index = self._frame_index
        if index is not None and track_id in index.finders:
            return index.finders[track_id]
        mine = [c for c in self.clips if c.track_id == track_id]
        order = {id(c): i for i, c in enumerate(mine)}
        ends: dict = {}
        starts: dict = {}
        for c in mine:
            ends.setdefault(round(c.end * 1000), []).append(c)
            starts.setdefault(round(c.start * 1000), []).append(c)

        def pick(table, at, attr, clip):
            k = round(at * 1000)
            best = None
            for kk in (k - 1, k, k + 1):
                for o in table.get(kk, ()):
                    if o.id != clip.id and abs(getattr(o, attr) - at) < 1e-3 and \
                            (best is None or order[id(o)] > order[id(best)]):
                        best = o
            return best


        def find(clip):
            return pick(ends, clip.start, "end", clip), pick(starts, clip.end, "start", clip)

        if index is not None:
            index.finders[track_id] = find
        return find

    def transition_short(self, c: Clip) -> bool:
        """A transition across a cut uses media past both clips' edit points. Without it the frames at
        the end of the file are repeated during the transition (Premiere: "Insufficient media")."""
        if c.kind == "audio" or not c.trans_in:
            return False
        prev, _ = self.neighbors(c)
        if prev is None:
            return False
        lead = transition_lead(c.trans_in)
        tail = c.trans_in["dur"] - lead
        if c.kind == "video" and c.in_point < lead * c.speed - 1e-3:
            return True
        m = self.media.get(prev.path) if prev.kind == "video" else None
        return bool(m is not None and m.duration > 0
                    and prev.in_point + (prev.duration + tail) * prev.speed > m.duration + 1e-3)

    def neighbors(self, clip: Clip):
        """(clip liền trước, clip liền sau) cùng track, chạm sát nhau."""
        prev = nxt = None
        for c in self.clips:
            if c.track_id != clip.track_id or c.id == clip.id:
                continue
            if abs(c.end - clip.start) < 1e-3:
                prev = c
            if abs(c.start - clip.end) < 1e-3:
                nxt = c
        return prev, nxt

    def patched(self, kind: str) -> Track | None:
        """Track that source video/audio is patched to (None when disconnected)."""
        val = self.patch_video if kind == "video" else self.patch_audio
        if val == "off":
            return None
        tr = self.track(val) if val else None
        if tr is None or tr.kind != kind:
            cands = self.tracks_of(kind)
            tr = (cands[-1] if kind == "video" else cands[0]) if cands else None   # V1 / A1
        return tr

    def targeted_ids(self) -> set[str]:
        ids = {t.id for t in self.tracks if t.targeted}
        return ids or {t.id for t in self.tracks}

    def edit_points(self, track_ids=None) -> list[float]:
        pts = {0.0}
        for c in self.clips:
            if track_ids is not None and c.track_id not in track_ids:
                continue
            pts.add(round(c.start, 4))
            pts.add(round(c.end, 4))
        return sorted(pts)

    # ------------------------------------------------ lưu / mở
    def to_dict(self, *, previous=None) -> dict:
        """Version 3: every sequence in "sequences" (in order), "active" = the open one."""
        seqs = []
        for m in self._metas():
            content = self._pack_active(previous) if m["id"] == self.seq_id else _plain(self.packed[m["id"]])
            seqs.append({**_plain(m), **content})
        return {
            "app": "AstroCut", "version": 3, "active": self.seq_id, "sequences": seqs,
            "media": {k: asdict(v) for k, v in self.media.items()},
            "search_bins": _plain(self.search_bins), "item_labels": dict(self.item_labels),
            "bins": list(self.bins), "subclips": _plain(self.subclips),
            "freeform": _plain(self.freeform), "synthetics": _plain(self.synthetics),
            **({"no_seq": True} if self.no_seq else {}),
            **({"caption_limits": _plain(self.caption_limits)} if self.caption_limits else {}),
            **({"collected": True} if self.collected else {}),
        }

    @classmethod
    def from_dict(cls, d: dict, copy: bool = True) -> "Project":
        """copy=False: `d` is a private dict (e.g. just decoded from JSON) whose lists and dicts the project
        may keep as they are."""
        cp = _plain if copy else (lambda v: v)

        def build(klass, data):
            names = _field_set(klass)
            return klass(**{k: cp(v) for k, v in data.items() if k in names})

        p = cls()
        if d.get("sequences"):
            meta_keys = ("id", "name", "bin", "multicam", "camera_layout")
            for sq in d["sequences"]:
                sid = sq.get("id") or new_id()
                p.seqs.append({"id": sid, "name": sq.get("name", "Sequence"), "bin": sq.get("bin", "")})
                if sq.get("multicam"):
                    p.seqs[-1]["multicam"] = True
                    if "camera_layout" in sq:
                        p.seqs[-1]["camera_layout"] = cp(sq["camera_layout"])
                p.packed[sid] = {k: cp(v) for k, v in sq.items() if k not in meta_keys}
            active = d.get("active") if d.get("active") in p.packed else p.seqs[0]["id"]
            p.seq_id = active
            p._unpack(p.packed.pop(active), own=True)       # packed holds a copy already
        else:       # version 1 / 2 (and nest contents): one sequence at the top level
            p._unpack(d, own=not copy)
            p.seqs = [{"id": p.seq_id, "name": "Sequence 01", "bin": ""}]
        p.media = {k: build(MediaInfo, v) for k, v in d.get("media", {}).items()}
        p.search_bins = cp(d.get("search_bins", {}))
        p.item_labels = cp(d.get("item_labels", {}))
        p.bins = normalize_bins(d.get("bins", []))
        p.subclips = cp(d.get("subclips", []))
        p.freeform = cp(d.get("freeform", {}))
        p.synthetics = cp(d.get("synthetics", []))
        p.no_seq = bool(d.get("no_seq", False))
        p.collected = bool(d.get("collected", False))
        p.caption_limits = cp(d.get("caption_limits", {}))
        if d.get("version", 1) < 2 and not d.get("sequences"):
            p._migrate_v1(d)
        p._migrate_nests()
        return p

    def _migrate_nests(self):
        """Nest clips of version 2 carried their contents inline: give each one its own sequence."""
        def convert(clip_dicts_or_objs):
            for c in clip_dicts_or_objs:
                nested = c.nested if isinstance(c, Clip) else c.get("nested")
                ref = c.seq_ref if isinstance(c, Clip) else c.get("seq_ref")
                if (c.kind if isinstance(c, Clip) else c.get("kind")) != "nest" or not nested or ref:
                    continue
                label = (c.label if isinstance(c, Clip) else c.get("label")) or "Nested Sequence"
                content = {"width": self.width, "height": self.height, "fps": self.fps,
                           **{k: _plain(v) for k, v in nested.items() if k in ("tracks", "clips")}}
                sid = self.add_sequence(label, content)
                if isinstance(c, Clip):
                    c.seq_ref, c.nested = sid, None
                else:
                    c["seq_ref"], c["nested"] = sid, None
                todo.append(sid)
        todo = []
        convert(self.clips)
        for sid in list(self.packed):
            convert(self.packed[sid].get("clips", []))
        while todo:     # nests inside the new sequences
            convert(self.packed[todo.pop()].get("clips", []))

    def _migrate_v1(self, d: dict):
        """Dự án HuyCut 1: video có tiếng đi kèm -> tách thành clip âm thanh liên kết; mờ dần -> chuyển cảnh."""
        raw = {c["id"]: c for c in d.get("clips", [])}
        auds = self.tracks_of("audio")
        if not auds:
            auds = [Track("audio", "A1")]
            self.tracks += auds
        extra = []
        for c in self.clips:
            old = raw.get(c.id, {})
            if old.get("fade_in", 0) > 0 and c.kind != "audio":
                c.trans_in = {"type": "cross", "dur": old["fade_in"]}
            if old.get("fade_out", 0) > 0 and c.kind != "audio":
                c.trans_out = {"type": "cross", "dur": old["fade_out"]}
            if c.kind == "audio":
                c.audio_fade_in = old.get("audio_fade_in", 0.0)
                c.audio_fade_out = old.get("audio_fade_out", 0.0)
            m = self.media.get(c.path)
            if c.kind == "video" and m and m.has_audio and not old.get("muted"):
                tr = next((t for t in auds if self.is_free(t.id, c.start, c.duration)), None)
                if tr is None:
                    tr = Track("audio", f"A{len(self.tracks_of('audio')) + 1}")
                    self.tracks.append(tr)
                    auds.append(tr)
                c.link_id = new_id()
                a = Clip("audio", tr.id, c.start, c.duration, path=c.path, in_point=c.in_point, speed=c.speed,
                         link_id=c.link_id, volume=old.get("volume", 1.0),
                         audio_fade_in=old.get("audio_fade_in", 0.0), audio_fade_out=old.get("audio_fade_out", 0.0))
                extra.append(a)
                self.clips.append(a)
            if c.kind == "video":
                c.volume = 1.0
        if not self.tracks_of("caption"):
            self.tracks.insert(0, Track("caption", "Captions"))

    def save(self, path: str, *, expected=...):
        from .recovery import atomic
        data = self.to_dict()
        if self.collected:
            from .packaging import portable_paths
            portable_paths(data, path, loading=False)
        return atomic(path, data, indent=1, expected=expected)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("collected"):
            from .packaging import portable_paths
            portable_paths(data, path, loading=True)
        return cls.from_dict(data)


MARKER_COLORS = {"Green": "#5ec75e", "Red": "#e05252", "Purple": "#b061d8", "Orange": "#ef9a3c",
                 "Yellow": "#e8d44d", "White": "#e8e8e8", "Blue": "#4f8ff0", "Cyan": "#4fd2d8"}

_FIELD_LABELS = (
    (("start",), "Move"), (("track_id",), "Move to Track"), (("duration", "in_point"), "Trim"),
    (("speed",), "Speed / Duration"), (("keyframes",), "Keyframe"), (("effects",), "Effect"),
    (("lumetri",), "Lumetri Color"), (("mask",), "Mask"), (("enabled",), "Enable / Disable"),
    (("trans_in", "trans_out"), "Transition"), (("blend",), "Blend Mode"), (("label",), "Rename"),
    (("link_id",), "Link / Unlink"), (("group_id",), "Group / Ungroup"),
    (("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y"), "Motion"), (("opacity",), "Opacity"),
    (("volume", "pan", "muted", "audio_fade_in", "audio_fade_out"), "Audio"),
    (("role", "denoise", "enhance", "duck", "duck_amount", "dehum", "deess", "reverb",
      "reverb_type", "rumble", "dereverb", "dyn_gate", "dyn_comp", "dyn_limit", "eq"), "Essential Sound"),
    (("text", "text_options", "text_horizontal", "font_family", "font_size", "bold", "italic", "color", "gradient", "color2", "outline_color",
      "outline_width", "bg_enabled", "bg_color", "bg_opacity", "shadows"), "Edit Text"),
    (("shape", "shape_w", "shape_h", "fill", "stroke_color", "stroke_width", "radius"), "Edit Shape"),
)
_KIND_NAMES = {"text": "Text", "shape": "Shape", "color": "Color Matte", "adjust": "Adjustment Layer",
               "nest": "Nested Sequence", "bars": "Bars and Tone", "leader": "Counting Leader"}


def _flat(d: dict, sq: dict) -> dict:
    """One sequence of a version-3 state, with the project-level fields, in the old flat layout."""
    return {**{k: v for k, v in d.items() if k != "sequences"}, **sq}


def describe_change(prev: dict | None, cur: dict) -> str:
    """Short name for what changed between two saved project states (History panel)."""
    if prev is None:
        return "Open Project"
    if "sequences" not in cur:
        return _describe_flat(prev, cur)
    if cur.get("no_seq") and not prev.get("no_seq"):
        return "Delete Sequence"
    if prev.get("no_seq") and not cur.get("no_seq"):
        return "New Sequence"
    ps = {q["id"]: q for q in prev.get("sequences", [])}
    cs = {q["id"]: q for q in cur.get("sequences", [])}
    added = [i for i in cs if i not in ps]
    if added:
        nested = any(c.get("seq_ref") in added for q in cs.values() for c in q.get("clips", []))
        return "Nest" if nested else "New Sequence"
    if any(i not in cs for i in ps):
        return "Delete Sequence"
    for i, q in cs.items():
        if q != ps[i]:
            if {k: v for k, v in q.items() if k != "name"} == {k: v for k, v in ps[i].items() if k != "name"}:
                return "Rename Sequence"
            if {k: v for k, v in q.items() if k not in ("name", "width", "height", "fps")} == \
                    {k: v for k, v in ps[i].items() if k not in ("name", "width", "height", "fps")}:
                return "Sequence Settings"
            if q.get("bin") != ps[i].get("bin") and {k: v for k, v in q.items() if k != "bin"} == \
                    {k: v for k, v in ps[i].items() if k != "bin"}:
                return "Project Item"
            return _describe_flat(_flat(prev, ps[i]), _flat(cur, q))
    first = next(iter(cs.values()), {})
    return _describe_flat(_flat(prev, ps.get(first.get("id"), first)), _flat(cur, first))


def _describe_flat(prev: dict, cur: dict) -> str:
    pc = {c["id"]: c for c in prev.get("clips", [])}
    cc = {c["id"]: c for c in cur.get("clips", [])}
    added = [cc[i] for i in cc if i not in pc]
    removed = [pc[i] for i in pc if i not in cc]
    changed = [(pc[i], cc[i]) for i in cc if i in pc and pc[i] != cc[i]]
    cap_tracks = {t["id"] for t in cur.get("tracks", []) if t.get("kind") == "caption"}

    def noun(items):
        if len(items) == 2 and all(c.get("seq_ref") for c in items) and {c["kind"] for c in items} == {"nest", "audio"}:
            return "Nested Sequence"
        kinds = {("caption" if c["track_id"] in cap_tracks else c["kind"]) for c in items}
        k = kinds.pop() if len(kinds) == 1 else "clip"
        name = {"caption": "Caption", **_KIND_NAMES}.get(k, "Clip")
        return name if len(items) == 1 or name.endswith("Layer") else name + "s"

    if added and not removed:
        if changed and any(a.get("duration") != b.get("duration") for a, b in changed):
            return "Add Edit (Razor)"
        return f"Add {noun(added)}"
    if removed and not added:
        moved = any(a.get("start") != b.get("start") for a, b in changed)
        return f"{'Ripple Delete' if moved else 'Delete'} {noun(removed)}"
    if added and removed:
        if any(c["kind"] == "nest" for c in added):
            return "Nest"
        if any(c["kind"] == "nest" for c in removed):
            return "Un-nest"
        return "Edit Clips"
    if changed:
        keys = set()
        for a, b in changed:
            keys |= {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
        for fields_, label in _FIELD_LABELS:
            if keys & set(fields_):
                return label
        return "Edit Clip"
    if any(prev.get(k) != cur.get(k) for k in ("width", "height", "fps")):
        return "Sequence Settings"
    pt = {t["id"]: t for t in prev.get("tracks", [])}
    for t in cur.get("tracks", []):
        o = pt.get(t["id"])
        if o is not None and o.get("automation") != t.get("automation"):
            return "Track Automation"
        if o is not None and o.get("effects") != t.get("effects"):
            return "Track Effect"
    for key, label in (("markers", "Marker"), ("tracks", "Track"), ("transcript", "Transcript"),
                       ("bins", "Bin"), ("media", "Project Item"), ("synthetics", "Project Item"),
                       ("subclips", "Subclip"),
                       ("freeform", "Freeform Layout")):
        if prev.get(key) != cur.get(key):
            return label
    if (prev.get("in_point"), prev.get("out_point")) != (cur.get("in_point"), cur.get("out_point")):
        return "Mark In / Out"
    return "Edit"


class History:
    """Undo steps: the whole project as JSON, stored zlib-compressed (about a tenth of the size: a step of a
    600-clip project is ~0.1 MB instead of ~1 MB). The current step is also kept as text to compare with."""
    def __init__(self, limit: int = 300):
        self.states: list[bytes] = []
        self.labels: list[str] = []
        self.index = -1
        self.limit = limit
        self._last: dict | None = None
        self._cur: str | None = None        # states[index], uncompressed

    @staticmethod
    def _pack(s: str) -> bytes:
        return zlib.compress(s.encode("utf-8"), 1)

    def state(self, i: int) -> str:
        return self._cur if i == self.index and self._cur is not None else \
            zlib.decompress(self.states[i]).decode("utf-8")

    def reset(self, project: Project) -> None:
        d = project.to_dict()
        d.pop("active", None)
        s = json.dumps(d)
        self.states = [self._pack(s)]
        self.labels = ["Open Project"]
        self.index = 0
        self._last = d
        self._cur = s

    def push(self, project: Project) -> bool:
        # Reuse immutable history rows only. Never share mutable values with the live project.
        previous = None
        if self._last and len(project.clips) >= 250:
            previous = {c["id"]:c for q in self._last["sequences"] if q["id"]==project.seq_id for c in q["clips"]}
        d = project.to_dict(previous=previous)
        d.pop("active", None)       # which sequence is open is a view, not an edit
        s = json.dumps(d)
        if self.index >= 0 and self.state(self.index) == s:
            return False
        prev = self._last if self._last is not None else (json.loads(self.state(self.index)) if self.index >= 0
                                                           else None)
        label = describe_change(prev, d)
        self.states = self.states[: self.index + 1]
        self.labels = self.labels[: self.index + 1]
        self.states.append(self._pack(s))
        self.labels.append(label)
        if len(self.states) > self.limit:
            self.states.pop(0)
            self.labels.pop(0)
        self.index = len(self.states) - 1
        self._last = d
        self._cur = s
        return True

    def goto(self, i: int) -> Project | None:
        """Jump to any state (History panel); later states stay available for redo."""
        if not 0 <= i < len(self.states) or i == self.index:
            return None
        s = self.state(i)
        self.index = i
        self._cur = s
        self._last = None  # Only a later edit needs the comparison snapshot.
        return Project.from_dict(json.loads(s), copy=False)

    def undo(self) -> Project | None:
        if self.index <= 0:
            return None
        return self.goto(self.index - 1)

    def redo(self) -> Project | None:
        if self.index >= len(self.states) - 1:
            return None
        return self.goto(self.index + 1)


# ------------------------------------------------------------------ phụ đề .srt
def parse_srt(text: str) -> list[tuple[float, float, str]]:
    def ts(s: str) -> float:
        parts = s.strip().replace(".", ",").split(":")
        if len(parts) == 2:                 # mm:ss,mmm (hours left out)
            parts.insert(0, "0")
        h, m, rest = parts
        sec, ms = rest.split(",") if "," in rest else (rest, "0")
        # the digits after the comma are a fraction: ",5" is half a second, not 5 ms
        return int(h) * 3600 + int(m) * 60 + int(sec) + float("0." + (ms.strip() or "0"))

    out = []
    for b in re.split(r"\r?\n\s*\r?\n", text.strip().lstrip("﻿")):
        lines = [l for l in b.splitlines() if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b2 = lines[idx].split("-->")
        body = re.sub(r"<[^>]+>", "", "\n".join(lines[idx + 1:]))
        try:
            out.append((ts(a), ts(b2.split()[0]), body))
        except Exception:
            continue
    return out


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def make_srt(items: list[tuple[float, float, str]]) -> str:
    def body(txt: str) -> str:      # a blank line would end the cue: keep only the non-empty lines
        return "\n".join(l for l in txt.replace("\r\n", "\n").split("\n") if l.strip())
    return "\n".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{body(txt)}\n" for i, (a, b, txt) in enumerate(items, 1))


def decode_srt(raw: bytes) -> str:
    """Text of a caption file: UTF-8 (with or without BOM), UTF-16 only with its BOM (without one, any
    even-length 8-bit file would decode into garbage), then Vietnamese Windows-1258, then Latin-1."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1258"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")
