"""Mask tracking (Effect Controls > Mask > Track Forward): follow the image under a mask from frame to frame.

The area inside the mask's bounding box is matched (normalised cross-correlation) in a search window
around its last place in the next frame; the template is refreshed a little every frame so slow changes
of look are followed. The result is the mask centre per source frame (fractions of the frame), which the
caller turns into Mask keyframes (Position, like Premiere's default tracking method).
"""
from __future__ import annotations

import cv2
import numpy as np

TRACK_W = 640


def mask_box(m: dict) -> tuple[float, float, float, float]:
    """(cx, cy, w, h) of a mask in frame fractions (a Pen path: its points' bounds)."""
    if m.get("shape") == "path":
        pts = m.get("pts") or []
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        if not xs:
            return 0.5, 0.5, 0.1, 0.1
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)
    return m.get("x", 0.5), m.get("y", 0.5), m.get("w", 0.5), m.get("h", 0.5)


def _frames(cap, n):
    """Up to n grey frames (scaled to TRACK_W) read forward from the capture's position."""
    for _ in range(n):
        ok, frame = cap.read()
        if not ok:
            return
        h, w = frame.shape[:2]
        sc = TRACK_W / w if w > TRACK_W else 1.0
        yield cv2.cvtColor(cv2.resize(frame, (int(w * sc), int(h * sc))) if sc < 1 else frame, cv2.COLOR_BGR2GRAY)


def similarity(first, current, box):
    """Estimate scale and rotation from inlier features inside the original mask."""
    h,w = first.shape
    x,y,bw,bh = box
    mask = np.zeros_like(first)
    cv2.rectangle(mask,(int((x-bw/2)*w),int((y-bh/2)*h)),(int((x+bw/2)*w),int((y+bh/2)*h)),255,-1)
    pts = cv2.goodFeaturesToTrack(first, 80, .01, 4, mask=mask)
    if pts is None or len(pts)<5:
        return None
    nxt, ok, _ = cv2.calcOpticalFlowPyrLK(first,current,pts,None)
    good = ok.ravel().astype(bool)
    if good.sum()<5:
        return None
    mat, inliers = cv2.estimateAffinePartial2D(pts[good],nxt[good],ransacReprojThreshold=2.)
    if mat is None or inliers.sum()<max(5,good.sum()*.6):
        return None
    a,b = mat[0,0],mat[1,0]
    scale = float(np.hypot(a,b))
    if .25 < scale < 4:
        return scale, float(np.degrees(np.arctan2(b,a)))


def _backward(cap, start, count, cancelled):
    """Decode a bounded chunk at a time instead of retaining the whole clip."""
    while count and not cancelled():
        size = min(count, 48)
        cap.set(cv2.CAP_PROP_POS_FRAMES, start + count - size)
        chunk = list(_frames(cap, size))
        if len(chunk) != size:
            return
        yield from reversed(chunk)
        count -= size


def track(path: str, t_from: float, t_to: float, box: tuple, progress=None, cancelled=lambda: False, lost=None, reason=None) -> list[tuple]:
    """[(source time, cx, cy), ...] from t_from (the given box) to t_to, one per source frame.
    t_to < t_from tracks backward (bounded reverse chunks)."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    back = t_to < t_from
    n = max(1, int(round(abs(t_to - t_from) * fps)) + 1)
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t_to if back else t_from) * 1000)
    frames = _frames(cap, n)
    if back:
        frames = _backward(cap, max(0, round(t_to*fps)), n, cancelled)
    step = -1.0 / fps if back else 1.0 / fps
    cx, cy, bw, bh = box
    previous = tmpl = None
    pose = (1.,0.)
    out = []
    for i, g in enumerate(frames):
        if cancelled():
            out.clear()
            break
        H, W = g.shape
        tw, th = max(8, int(bw * W)), max(8, int(bh * H))
        if tmpl is None:
            first = g
            x0, y0 = int(cx * W - tw / 2), int(cy * H - th / 2)
            x0, y0 = max(0, min(W - tw, x0)), max(0, min(H - th, y0))
            tmpl = g[y0:y0 + th, x0:x0 + tw].astype(np.float32)
        else:
            mx, my = max(16, tw // 2), max(16, th // 2)         # search window around the last place
            sx0 = int(max(0, cx * W - tw / 2 - mx))
            sy0 = int(max(0, cy * H - th / 2 - my))
            sx1 = int(min(W, cx * W + tw / 2 + mx))
            sy1 = int(min(H, cy * H + th / 2 + my))
            win = g[sy0:sy1, sx0:sx1].astype(np.float32)
            score = 0.
            why = "Low confidence"
            if tmpl.std() >= 1 and win.shape[0] >= tmpl.shape[0] and win.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(win, tmpl, cv2.TM_CCOEFF_NORMED)
                _, score, _, loc = cv2.minMaxLoc(res)
                if score >= .5:
                    # Reject a second, spatially distinct peak and inconsistent round trips.
                    dx,dy = max(3,tw//5),max(3,th//5)
                    u,v = loc
                    res[max(0,v-dy):v+dy+1,max(0,u-dx):u+dx+1] = -1
                    tile = win[v:v+tmpl.shape[0],u:u+tmpl.shape[1]]
                    prev = previous[sy0:sy1,sx0:sx1].astype(np.float32)
                    backmap = cv2.matchTemplate(prev,tile,cv2.TM_CCOEFF_NORMED)
                    _,confidence,_,(bx,by) = cv2.minMaxLoc(backmap)
                    if res.max() > score-.035:
                        why = "Ambiguous match"
                    elif confidence < .5 or np.hypot(sx0+bx-x0,sy0+by-y0)>max(3,min(tw,th)*.1):
                        why = "Inconsistent return match"
                    if why != "Low confidence":
                        if reason:
                            reason(why)
                        if lost:
                            lost(t_from+i*step,score)
                        break
                    nx, ny = sx0 + loc[0], sy0 + loc[1]
                    x0,y0 = nx,ny
                    cx, cy = (nx + tmpl.shape[1] / 2) / W, (ny + tmpl.shape[0] / 2) / H
                    cur = g[ny:ny + tmpl.shape[0], nx:nx + tmpl.shape[1]].astype(np.float32)
                    if cur.shape == tmpl.shape:
                        tmpl = tmpl * 0.85 + cur * 0.15
            if not score >= .5:
                if lost:
                    lost(t_from + i * step, score)
                break
        previous = g
        if i:
            pose = similarity(first,g,box) or pose
        out.append((round(t_from + i * step, 4), round(cx, 5), round(cy, 5), *pose))
        if progress is not None:
            progress((i + 1) / n)
    cap.release()
    return out
