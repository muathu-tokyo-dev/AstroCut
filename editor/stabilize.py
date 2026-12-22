"""Warp Stabilizer: analyse camera motion over a clip's source range, then cancel the shake when rendering.

analyze() follows feature points from frame to frame (Lucas-Kanade optical flow) and fits a similarity
transform (move + rotate) between neighbouring frames; the running sum is the camera path. When
rendering, the path is smoothed (moving average, window from Smoothness) and each frame is moved by
(smoothed - actual), then scaled up just enough to hide the empty edges ("Stabilize, Crop, Auto-scale").
"""
from __future__ import annotations

import math

import cv2
import numpy as np

ANALYSIS_W = 480


def source_range(clip):
    """The media interval analyzed, independent of timeline placement."""
    fields = ("kind", "path", "in_point", "duration", "speed")
    return tuple(clip.get(k) if isinstance(clip, dict) else getattr(clip, k) for k in fields)


def check_pasted_motion(effect, original, destination):
    if (effect.get("type") == "warp_stabilizer" and effect.get("analysis")
            and original != source_range(destination)):
        del effect["analysis"]
        return True
    return False


def analyze(path: str, t_in: float, t_out: float, progress=None) -> dict | None:
    """Camera path between source times t_in and t_out. Offsets are fractions of the frame size."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t_in) * 1000)
    n_max = max(2, int(round((t_out - t_in) * fps)) + 1)
    prev = None
    x = y = a = 0.0
    traj = []
    W = H = 0
    while len(traj) < n_max:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        sc = ANALYSIS_W / w if w > ANALYSIS_W else 1.0
        g = cv2.cvtColor(cv2.resize(frame, (int(w * sc), int(h * sc))) if sc < 1 else frame, cv2.COLOR_BGR2GRAY)
        H, W = g.shape
        if prev is not None:
            dx = dy = da = 0.0
            p0 = cv2.goodFeaturesToTrack(prev, maxCorners=300, qualityLevel=0.01, minDistance=8, blockSize=7)
            if p0 is not None and len(p0) >= 6:
                p1, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, p0, None, winSize=(21, 21), maxLevel=3)
                good = st.reshape(-1) == 1
                if good.sum() >= 6:
                    m, _ = cv2.estimateAffinePartial2D(p0[good], p1[good], method=cv2.RANSAC,
                                                       ransacReprojThreshold=2.0)
                    if m is not None:
                        dx, dy = float(m[0, 2]), float(m[1, 2])
                        da = math.atan2(float(m[1, 0]), float(m[0, 0]))
            x, y, a = x + dx / W, y + dy / H, a + da
        traj.append([round(x, 6), round(y, 6), round(a, 6)])
        prev = g
        if progress is not None:
            progress(len(traj) / n_max)
    cap.release()
    if len(traj) < 2:
        return None
    return {"t0": round(t_in, 4), "fps": float(fps), "aspect": W / max(1, H), "traj": traj}


_SMOOTH_CACHE: dict = {}


def corrections(data: dict, smoothness: float) -> tuple[np.ndarray, float]:
    """Per-frame (dx, dy, da) corrections and the auto-scale that hides the borders."""
    key = (id(data), len(data["traj"]), round(smoothness, 2))
    hit = _SMOOTH_CACHE.get(key)
    if hit is not None and hit[0] is data:
        return hit[1], hit[2]
    traj = np.array(data["traj"], np.float64)
    r = max(1, int(round(smoothness / 100 * data["fps"] * 1.5)))     # 50 % ≈ ¾ s each side at 30 fps
    pad = np.pad(traj, ((r, r), (0, 0)), mode="edge")
    ker = np.ones(2 * r + 1) / (2 * r + 1)
    smooth = np.stack([np.convolve(pad[:, i], ker, mode="valid") for i in range(3)], axis=1)
    corr = smooth - traj
    asp = data.get("aspect", 16 / 9)
    need = 1 + 2 * np.max(np.abs(corr[:, 0])) + 2 * np.max(np.abs(corr[:, 1])) \
        + np.max(np.abs(corr[:, 2])) * (asp + 1 / asp) / 2
    scale = float(min(1.5, max(1.0, need)))
    if len(_SMOOTH_CACHE) > 16:
        _SMOOTH_CACHE.clear()
    _SMOOTH_CACHE[key] = (data, corr, scale)
    return corr, scale


def frame_matrix(data: dict, smoothness: float, src_t: float, w: int, h: int, crop: bool) -> np.ndarray | None:
    corr, scale = corrections(data, smoothness)
    i = int(round((src_t - data["t0"]) * data["fps"]))
    if not 0 <= i < len(corr):
        i = max(0, min(len(corr) - 1, i))
    dx, dy, da = corr[i]
    s = scale if crop else 1.0
    m = cv2.getRotationMatrix2D((w / 2, h / 2), math.degrees(-da), s)
    m[0, 2] += dx * w * s
    m[1, 2] += dy * h * s
    return m.astype(np.float32)
