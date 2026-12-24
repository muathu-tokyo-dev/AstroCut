"""Screen-space transitions on premultiplied BGRA, shared by playback and export."""
import math

import cv2
import numpy as np

KINDS = {"crash_zoom", "light_leaks", "blur_dissolve", "swish_pan"}


def phase(data, position):
    keys = data.get("progress_keys")
    if not keys:
        return position
    # Key times are fractions of the edit so a duration change retains the curve.
    last_t = last_v = 0.
    for t, value in keys:
        if position <= t:
            return last_v + (value-last_v) * (position-last_t) / max(1e-9, t-last_t)
        last_t, last_v = t, value
    return last_v + (1-last_v) * (position-last_t) / max(1e-9, 1-last_t)


def _crash(frame, envelope, p):
    h, w = frame.shape[:2]
    pivot = ((w-1)*p["center_x"]*.01, (h-1)*p["center_y"]*.01)
    angle = p["spin"] * envelope * (1 if p["reverse"] else -1)
    scale = 1 + p["amount"] * envelope * .01
    spread = p["prism"] * envelope * .00075
    def warp(src, factor):
        matrix = cv2.getRotationMatrix2D(pivot, angle, scale * factor)
        return cv2.warpAffine(src, matrix, (w, h), borderMode=cv2.BORDER_REFLECT_101)

    if not spread:
        return warp(frame, 1.)
    # Supply planar buffers up front so OpenCV can deinterleave in a single pass.
    planes = tuple(np.empty((h, w), np.uint8) for _ in range(4))
    cv2.split(frame, planes)
    result = np.empty_like(frame)
    b, g, r, alpha = (warp(src, z) for src, z in zip(planes, (1.-spread, 1., 1.+spread, 1.)))
    cv2.min(b, alpha, dst=b)
    cv2.min(r, alpha, dst=r)
    return cv2.merge((b, g, r, alpha), dst=result)


def _pan(frame, progress, p, incoming):
    h, w = frame.shape[:2]
    horizontal = p["direction"] in ("left", "right")
    sign = 1 if p["direction"] in ("left", "top") else -1
    if p["reverse"]:
        sign *= -1
    # One continuous full sweep: the outgoing and incoming sides slow to rest.
    ease = progress**3 * (10 + progress * (6*progress - 15))
    shift = sign * p["travel"]*.01 * (w if horizontal else h) * (ease - int(incoming))
    dx, dy = (shift, 0) if horizontal else (0, shift)
    return cv2.warpAffine(frame, np.float32([[1,0,dx],[0,1,dy]]), (w,h),
                             borderMode=cv2.BORDER_REFLECT_101)


def _swish(shifted, progress, p):
    h, w = shifted.shape[:2]
    horizontal = p["direction"] in ("left", "right")
    peak = math.sin(math.pi*progress)**4
    along = 2*round(peak*p["blur"]*.002*(w if horizontal else h)) + 1
    across = 2*round(peak*p["soft"]*.0002*(h if horizontal else w)) + 1
    if along == across == 1:
        return shifted
    size = (along,across) if horizontal else (across,along)
    # Downsample only along the streak, never across its sharp edge.
    factor = min(12, max(1, along // 11))
    if factor == 1:
        return cv2.blur(cv2.blur(shifted, size), size)
    target = (max(1, w//factor), h) if horizontal else (w, max(1, h//factor))
    small = cv2.resize(shifted, target, interpolation=cv2.INTER_AREA)
    radius = max(1, round((along-1)/(2*factor)))
    size = (2*radius+1, across) if horizontal else (across, 2*radius+1)
    soft = cv2.blur(cv2.blur(small, size), size)
    return cv2.resize(soft, (w, h), interpolation=cv2.INTER_LINEAR)


def _blur(frame, progress, p):
    h, w = frame.shape[:2]
    radius = h * .001 * p["blur"] * math.sin(math.pi * progress)**2
    rx, ry = (radius * p[axis] / 100 for axis in ("horizontal", "vertical"))
    if max(rx, ry) < .01:
        return frame
    # Downsample only along axes that are already defocused.
    size = (max(1, w // min(4, 1 + int(rx/6))), max(1, h // min(4, 1 + int(ry/6))))
    img = cv2.resize(frame, size, interpolation=cv2.INTER_AREA) if size != (w,h) else frame
    k = (2*round(rx*size[0]/w)+1, 2*round(ry*size[1]/h)+1)
    edge = cv2.BORDER_REPLICATE if p["edge"] == "repeat" else cv2.BORDER_REFLECT_101
    result = cv2.blur(img, k, borderType=edge)
    if p["kernel"] == "soft":
        result = cv2.blur(result, k, borderType=edge)
    if size != (w,h):
        result = cv2.resize(result, (w,h))
    if max(rx, ry) < 1:
        r = max(rx, ry)
        return cv2.addWeighted(frame, 1-r, result, r, 0.)
    return result

def _leaks(frame, t, p):
    import colorsys
    if not p["opacity"]:
        return frame
    h, w = frame.shape[:2]
    y, x = np.mgrid[-.5:.5:72j, -.5:.5:128j].astype(np.float32)
    angle = math.radians(p["angle"])
    u = x*math.cos(angle) + y*math.sin(angle) - p["position"]*.01
    v = y*math.cos(angle) - x*math.sin(angle)
    field = np.zeros((*u.shape, 4), np.float32)
    rng = np.random.default_rng(int(p["seed"]))
    for i, width in enumerate((.32, .16, .055)):
        phase, drift = rng.uniform(0, 2*math.pi, 2)
        center = (t-.5)*(1.4-i*.3) + .21*math.cos(phase+t*3) + .03*np.sin(6*v+drift+t*5)
        dy = v - .35*math.sin(drift+4*t)
        lobe = np.exp(-((u-center)/(width*p["scale"]*.01))**2 - 2*dy*dy)
        rgb = colorsys.hsv_to_rgb((p["hue"]/360 + .06*i)%1, .94-.21*i, 1.)
        field[:,:,:3] += lobe[:,:,None]*np.array(rgb[::-1], np.float32)
    power = p["opacity"]*.01 * math.sin(math.pi*t)**2
    power *= 1 + .005*p["flicker"]*math.sin(37*t+phase)
    light = cv2.resize(cv2.convertScaleAbs(1-np.exp(-power*field), alpha=255), (w,h))
    # Premultiplied screen: add only a fraction of the remaining headroom.
    ceiling = cv2.cvtColor(cv2.extractChannel(frame, 3), cv2.COLOR_GRAY2BGRA)
    return cv2.add(frame, cv2.multiply(cv2.subtract(ceiling, frame), light, scale=1/255))

def process(a, b, kind, progress, p):
    """Absent A/B represents the transparent side of an unpaired edge."""
    if progress <= 0:
        return a if a is not None else np.zeros_like(b)
    if progress >= 1:
        return b if b is not None else np.zeros_like(a)
    u = min(1., max(0., .5 + (progress-.5)*100 / p["blend"]))
    mix = u*u*(3-2*u)
    if kind == "swish_pan":
        if a is not None and mix < 1:
            a = _pan(a, progress, p, False)
        if b is not None and mix > 0:
            b = _pan(b, progress, p, True)
    if a is None:
        frame = cv2.convertScaleAbs(b, alpha=mix)
    elif b is None:
        frame = cv2.convertScaleAbs(a, alpha=1-mix)
    elif mix == 0 or mix == 1:
        frame = b if mix else a
    else:
        frame = cv2.addWeighted(a, 1-mix, b, mix, 0.)
    if kind == "swish_pan":
        return _swish(frame, progress, p)
    if kind == "blur_dissolve":
        return _blur(frame, progress, p)
    if kind == "light_leaks":
        return _leaks(frame, progress, p)
    return _crash(frame, math.sin(math.pi*progress)**2, p)
