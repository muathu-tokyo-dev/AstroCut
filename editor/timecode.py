"""SMPTE labels live on an integer frame grid. Timeline data stays in seconds."""
from dataclasses import dataclass
import re

DF = "Drop-Frame Timecode"
NDF = "Non Drop-Frame Timecode"
FEET = {"Feet + Frames 16mm": 40, "Feet + Frames 35mm": 16}
FRAMES = "Frames"


def exact_rate(rate):
    for base in (24, 30, 60, 120):
        fps = base * 1000 / 1001
        if abs(rate - fps) < .005:
            return fps
    return max(1., float(rate))


def formats(rate):
    drop = exact_rate(rate) in (30000 / 1001, 60000 / 1001)
    return ([DF] if drop else []) + [NDF, *FEET, FRAMES]


@dataclass(frozen=True)
class FrameClock:
    rate: float
    mode: str = NDF
    start: int = 0

    @property
    def fps(self):
        return exact_rate(self.rate)

    @property
    def base(self):
        return int(self.fps + .5)

    @property
    def drop(self):
        return self.base // 15 if self.mode == DF and DF in formats(self.rate) else 0

    def frame(self, t):
        return round(t * self.fps)

    def label(self, n):
        """Absolute frame number to SMPTE. Skip labels, never pictures."""
        b, d = self.base, self.drop
        if d:
            minute = 60 * b - d
            tens, rem = divmod(n, 10 * minute + d)
            n += d * (9 * tens + max(0, (rem - d) // minute))
        s, f = divmod(n, b)
        sep = ";" if d else ":"
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}{sep}{f:02d}"

    def show(self, t, *, duration=False):
        n = max(0, self.frame(t)) + (0 if duration else self.start)
        if self.mode == FRAMES:
            return str(n)
        if self.mode in FEET:
            ft, f = divmod(n, FEET[self.mode])
            return f"{ft:04d}+{f:02d}"
        return self.label(n)

    def parse_label(self, text):
        text = text.strip()
        if text.isdecimal() and len(text) <= 8:
            parts = re.findall("..", text.zfill(8))
        else:
            parts = re.split("[:;.]", text)
        if not 2 <= len(parts) <= 4 or not all(p.isdecimal() and len(p) <= 3 for p in parts):
            raise ValueError(text)
        h, m, s, f = [0] * (4 - len(parts)) + list(map(int, parts))
        b, d = self.base, self.drop
        if m >= 60 or s >= 60 or f >= b or (m % 10 and not s and f < d):
            raise ValueError(text)
        minutes = h * 60 + m
        return (minutes * 60 + s) * b + f - d * (minutes - minutes // 10)

    def seek(self, text, current=0.):
        text = text.strip()
        if text.startswith(("+", "-")) and text[1:].isdecimal():
            return (self.frame(current) + int(text)) / self.fps
        if self.mode == FRAMES and text.isdecimal():
            n = int(text)
        elif self.mode in FEET and re.fullmatch(r"\d+\+\d+", text):
            ft, f = map(int, text.split("+"))
            if f >= FEET[self.mode]:
                raise ValueError(text)
            n = ft * FEET[self.mode] + f
        else:
            n = self.parse_label(text)
        return (n - self.start) / self.fps


def source_clock(media, mode=None, *, use_xmp=False):
    rate = (media.fps if media else 0) or 30
    tag = getattr(media, "timecode", "")
    if use_xmp and not tag and media:
        label = media.video_format.get("xmp_start_timecode")
        if isinstance(label, str):
            tag = label
    native = DF if ";" in tag and DF in formats(rate) else NDF
    try:
        start = FrameClock(rate, native).parse_label(tag) if tag else 0
    except ValueError:
        start = 0
    return FrameClock(rate, mode or native, start)
