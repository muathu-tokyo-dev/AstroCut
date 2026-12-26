"""D3D11 transition parameters. Upload geometry once per shape, never the footage."""
import ctypes as c
import math

from .gpu_d3d11 import HR, P, U, method


def distance_field(kind, params, w, h):
    """Signed distance at phase zero, and edge travel per unit of eased time."""
    from . import render as r
    extent = max(w, h)
    if kind in r._REVEALS:
        sdf = r._reveal_sdf(kind, params, 0.)
    elif kind in ("clock_wipe", "radial_wipe", "pinwheel"):
        phase = r._angle_phase(w, h, kind, params["center_x"], params["center_y"],
                               params["reverse"], round(params.get("bands", 1)))
        return phase*extent, extent
    elif kind in ("iris_round", "iris_box"):
        x, y = params["center_x"]*w/100, params["center_y"]*h/100
        ax, ay = max(x, w-x), max(y, h-y)
        circle = kind == "iris_round"
        extent = (math.hypot(ax, ay) if circle else max(ax, ay)) + 1.
        sdf = r._iris_sdf("round" if circle else "box", params, 0.)
    elif kind in ("wipe", "band_wipe"):
        direction = params["direction"]
        extent = w if direction in ("left", "right") else h
        sdf = (r._wipe_sdf(direction, 0.) if kind == "wipe"
               else r._band_sdf(params["bands"], direction, 0.))
    elif kind == "split":
        extent = (h if params["orientation"] == "horizontal" else w)*.5
        sdf = r._split_sdf(params["orientation"], 0.)
    else:
        sdf = r._pattern_sdf(kind, params, 0.)
        if kind == "random_blocks":
            extent = w*h
    return sdf(w, h), extent


def field(p, kind, params):
    import numpy as np
    w, h = p.width, p.height

    def allocate():
        desc = (U*11)(w, h, 1, 1, 41, 1, 0, 0, 8, 0, 0)  # R32_FLOAT
        tex = p._make(method(p.dev, 5, HR, P, P, P), desc, None)
        view = p._make(method(p.dev, 7, HR, P, P, P), tex, None)
        return {"texture": tex, "view": view}

    entry = p.pool.get(p, "transition-distance", allocate)
    if entry.get("key") != (kind, params):
        raw, extent = distance_field(kind, params, w, h)
        data = np.ascontiguousarray(raw, np.float32)
        if data.shape != (h, w):
            raise ValueError("Unexpected transition raster")
        p.update(entry["texture"], 0, None, c.c_void_p(data.ctypes.data), w*4, 0)
        entry.update(key=(kind, dict(params)), extent=extent)
    return entry["view"], entry["extent"]


def constants(p, transition):
    from PyQt6.QtGui import QColor
    mods, width = transition
    values = [0.]*16
    view = None
    if mods.matte:
        kind, params, phase, role = mods.matte.gpu
        view, travel = field(p, kind, params)
        border = QColor(params.get("border_color", "#ffffff"))
        values[:8] = [1., phase*travel, max(1., params.get("softness", 0.)*.001*p.width),
                      params.get("border_width", 0.)*p.width/width,
                      *border.getRgbF()[:3], 1. if role == "in" else -1.]
    elif mods.film is not None:
        values[:2] = 2., mods.film
    elif mods.additive is not None:
        values[:2] = 3., mods.additive
    elif mods.non_additive is not None:
        values[:2] = 4., mods.non_additive
    elif mods.wipe:
        values[:3] = 5., *mods.wipe
    if mods.overlay:
        values[8:12] = *mods.overlay_color.getRgbF()[:3], mods.overlay
    if mods.pieces:
        kind, axis, offset, *n = mods.pieces
        values[12:] = 1. if kind == "split" else 2., axis == "horizontal", offset, n[0] if n else 2
    return values, view
