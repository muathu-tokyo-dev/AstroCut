"""Synthetic Project items (File > New / Project panel > New Item), like Premiere Pro's "synthetics":
Adjustment Layer, Color Matte, Black Video, Transparent Video, Bars and Tone, Universal Counting Leader.

An item lives in ``Project.synthetics`` ({"id", "type", "name", "width", "height", "fps", "duration", "bin",
"color", "leader"}) and shows in the Project panel under the key ``syn:<id>``. Dragging it into a sequence
makes clips that carry everything they need to render (``Clip.fill`` / ``Clip.synth``) plus ``Clip.syn_ref``
= the item id, so editing the item (Color Matte color, Counting Leader setup, name) updates every instance.
Generated sound (the bars' tone, the leader's cue blips) is an audio clip whose path describes the sound
(``syn:tone:<Hz>:<dB>`` / ``syn:beeps:...``); FFmpeg makes it with a lavfi source, so it never goes offline.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen

from .model import new_id

# type -> (display name, clip kind)
TYPES = {
    "text": ("Graphic", "text"),
    "adjust": ("Adjustment Layer", "adjust"),
    "bars": ("Bars and Tone", "bars"),
    "black": ("Black Video", "color"),
    "color": ("Color Matte", "color"),
    "leader": ("Universal Counting Leader", "leader"),
    "transparent": ("Transparent Video", "color"),
}
ORDER = ("adjust", "bars", "black", "color", "transparent", "leader")     # New Item menu order
TIPS = {
    "text": "Reusable text graphic",
    "adjust": "Effects and color on it change every track below it",
    "bars": "Color bars with a 1 kHz reference tone, to calibrate picture and sound",
    "black": "A black clip (fills gaps, fades from / to black)",
    "color": "A full-frame clip of one color (backgrounds); double-click it to change the color",
    "transparent": "An empty clip for effects that draw on their own (Timecode, Lens Flare…)",
    "leader": "A countdown (8 … 2) with a sync blip, for checking picture / sound sync",
}
TRANSPARENT = "#00000000"
LEADER_LEN = 11.0                 # seconds (like Premiere's Universal Counting Leader)
LEADER_COUNT_START = 3.0          # the count 8 … 3 runs 3 s – 9 s; "2" (with the 2-pop) is one frame at 9 s,
LEADER_TWO = 9.0                  # exactly two seconds before the program starts at 11 s
TONE_HZ, TONE_DB = 1000, -20      # reference tone of the bars (1 kHz, −20 dBFS)
LEADER_DEFAULT = {"wipe": "#7a7a7a", "background": "#303030", "line": "#d0d0d0", "target": "#d0d0d0",
                  "numeral": "#ffffff", "cue_out": False, "cue_2": True, "cue_all": False}
LEADER_FIELDS = (("wipe", "Wipe Color"), ("background", "Background Color"), ("line", "Line Color"),
                 ("target", "Target Color"), ("numeral", "Numeral Color"))
LEADER_CUES = (("cue_out", "Cue Blip on Out"), ("cue_2", "Cue Blip on 2"),
               ("cue_all", "Cue Blip at all Second Starts"))


def text_style(clip):
    from copy import deepcopy
    fields = ("text paragraph_width text_options text_horizontal font_family font_size bold italic color gradient color2 "
              "outline_color outline_width bg_enabled bg_color bg_opacity shadows pos_x pos_y")
    return {k: deepcopy(getattr(clip, k)) for k in fields.split()}


def type_name(t: str) -> str:
    return TYPES.get(t, ("Item", ""))[0]


def default_duration(t: str) -> float:
    return LEADER_LEN if t == "leader" else 5.0


def make_item(t: str, name: str = "", width: int = 1920, height: int = 1080, fps: float = 30,
              duration: float | None = None, color: str | None = None, leader: dict | None = None) -> dict:
    it = {"id": new_id(), "type": t, "name": name or type_name(t), "width": int(width), "height": int(height),
          "fps": float(fps), "duration": float(duration if duration else default_duration(t)), "bin": ""}
    if t == "color":
        it["color"] = color or "#1f3a5f"
    elif t == "black":
        it["color"] = "#000000"
    elif t == "transparent":
        it["color"] = TRANSPARENT
    if t == "leader":
        it["leader"] = {**LEADER_DEFAULT, **(leader or {})}
    return it


def has_audio(item: dict) -> bool:
    if item["type"] == "bars":
        return True
    if item["type"] == "leader":
        lo = item.get("leader") or {}
        return bool(lo.get("cue_out") or lo.get("cue_2") or lo.get("cue_all"))
    return False


def audio_path(item: dict, always: bool = False) -> str:
    """The self-describing path of an item's generated sound ("" = none; `always`: a leader's path even with
    every cue off, i.e. silence, for audio clips that already exist)."""
    if item["type"] == "bars":
        return f"syn:tone:{TONE_HZ}:{TONE_DB}"
    if item["type"] == "leader" and (always or has_audio(item)):
        lo = item["leader"]
        return (f"syn:beeps:{item['fps']:g}:{int(bool(lo['cue_out']))}{int(bool(lo['cue_2']))}"
                f"{int(bool(lo['cue_all']))}:{item['duration']:g}")
    return ""


def is_generated(path: str) -> bool:
    return path.startswith("syn:")


def lavfi(path: str) -> str:
    """FFmpeg lavfi source for a generated sound path (stereo, 48 kHz; it never ends)."""
    parts = path.split(":")
    if parts[1] == "tone":
        hz, db = float(parts[2]), float(parts[3])
        # the sine source plays at 1/8 of full scale: scale it to `db` dBFS peak
        # (both channels at that level: a mono source would be mixed down 3 dB into stereo)
        return f"sine=frequency={hz:g}:sample_rate=48000,volume={8 * 10 ** (db / 20):.6f},pan=stereo|c0=c0|c1=c0"
    if parts[1] == "beeps":
        fps, flags, dur = float(parts[2]), parts[3], float(parts[4])
        frame = 1.0 / max(1.0, fps)
        starts = []
        if flags[2] == "1":
            starts += [LEADER_COUNT_START + k for k in range(int(LEADER_TWO - LEADER_COUNT_START) + 1)]
        elif flags[1] == "1":
            starts.append(LEADER_TWO)
        if flags[0] == "1":
            starts.append(max(0.0, dur - frame))
        gate = "+".join(f"between(t,{s:.6f},{s + frame:.6f})" for s in sorted(set(starts))) or "0"
        amp = 10 ** (TONE_DB / 20)
        return f"aevalsrc=exprs='{amp:.6f}*sin(2*PI*{TONE_HZ}*t)*gt({gate},0)':sample_rate=48000,pan=stereo|c0=c0|c1=c0"
    raise ValueError(f"unknown generated sound {path}")


# ------------------------------------------------------------------ pictures
_BARS: dict = {}


def bars_image(w: int, h: int) -> QImage:
    """HD color bars (75 % bars, a reverse strip, then -I / white / +Q and a PLUGE), like broadcast bars."""
    key = (w, h)
    img = _BARS.get(key)
    if img is not None:
        return img
    img = QImage(max(2, w), max(2, h), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    top = (("#bfbfbf"), ("#bfbf00"), ("#00bfbf"), ("#00bf00"), ("#bf00bf"), ("#bf0000"), ("#0000bf"))
    mid = ("#0000bf", "#131313", "#bf00bf", "#131313", "#00bfbf", "#131313", "#bfbfbf")
    bw = w / 7
    h1, h2 = h * 0.67, h * 0.75
    for i, c in enumerate(top):
        p.fillRect(QRectF(i * bw, 0, bw + 1, h1), QColor(c))
    for i, c in enumerate(mid):
        p.fillRect(QRectF(i * bw, h1, bw + 1, h2 - h1), QColor(c))
    bottom = (("#00214c", 5 / 4), ("#ffffff", 5 / 4), ("#32006a", 5 / 4), ("#131313", 5 / 4 + 1 / 4),
              ("#090909", 1 / 3), ("#131313", 1 / 3), ("#1d1d1d", 1 / 3), ("#131313", 1))
    x = 0.0
    for c, k in bottom:
        p.fillRect(QRectF(x, h2, k * bw + 1, h - h2), QColor(c))
        x += k * bw
    p.end()
    if len(_BARS) > 6:
        _BARS.clear()
    _BARS[key] = img
    return img


def leader_image(w: int, h: int, t: float, fps: float, opts: dict) -> QImage:
    """One frame of the counting leader at time t (seconds from its start)."""
    o = {**LEADER_DEFAULT, **(opts or {})}
    img = QImage(max(2, w), max(2, h), QImage.Format.Format_ARGB32_Premultiplied)
    frame = 1.0 / max(1.0, fps)
    if t >= LEADER_TWO + frame or t < 0:           # after the 2-pop: black until the program starts
        img.fill(QColor(0, 0, 0))
        return img
    img.fill(QColor(o["background"]))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cx, cy = w / 2, h / 2
    rad = min(w, h) * 0.42
    counting = t >= LEADER_COUNT_START
    if counting and t < LEADER_TWO:                 # the wipe sweeps clockwise once per second
        frac = t - math.floor(t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(o["wipe"]))
        big = math.hypot(w, h)
        p.drawPie(QRectF(cx - big, cy - big, 2 * big, 2 * big), 90 * 16, int(-frac * 360 * 16))
    lw = max(1.0, h / 270)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(o["line"]), lw))
    p.drawLine(QPointF(0, cy), QPointF(w, cy))
    p.drawLine(QPointF(cx, 0), QPointF(cx, h))
    p.setPen(QPen(QColor(o["target"]), lw * 1.5))
    p.drawEllipse(QPointF(cx, cy), rad, rad)
    p.drawEllipse(QPointF(cx, cy), rad * 0.82, rad * 0.82)
    if counting:
        n = 2 if t >= LEADER_TWO else 8 - int(math.floor(t - LEADER_COUNT_START))
        f = QFont("Arial")
        f.setBold(True)
        f.setPixelSize(max(8, int(rad * 1.25)))
        p.setFont(f)
        p.setPen(QColor(o["numeral"]))
        p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, str(n))
    else:                                            # before the count: the line-up target only
        f = QFont("Arial")
        f.setPixelSize(max(8, int(h * 0.045)))
        p.setFont(f)
        p.setPen(QColor(o["numeral"]))
        p.drawText(QRectF(0, cy + rad * 0.3, w, rad * 0.4), Qt.AlignmentFlag.AlignCenter, "PICTURE START")
    p.end()
    return img
