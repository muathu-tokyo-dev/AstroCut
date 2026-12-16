"""Essential Sound: per-clip repair / clarity / creative filters (FFmpeg) and the presets for each audio type."""
from __future__ import annotations


def _n(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


# Creative > Reverb: echo taps (ms, base decay) that sound like each space
REVERB_TYPES = {
    "room": ("Room", [(23, 0.50), (37, 0.40), (53, 0.32), (71, 0.25), (97, 0.18)]),
    "hall": ("Hall", [(60, 0.50), (97, 0.42), (140, 0.35), (190, 0.28), (260, 0.20), (340, 0.14)]),
    "outdoor": ("Outdoor", [(120, 0.30), (250, 0.15)]),
}

DEHUM = {"": "Off", "50": "50 Hz", "60": "60 Hz"}

# fields every preset of a type sets (so picking a preset fully replaces the previous one)
_BASE = {
    "dialogue": {"denoise": 0.3, "enhance": False, "dehum": "", "deess": 0.0, "reverb": 0.0, "reverb_type": "room"},
    "music": {"duck": False, "duck_amount": 0.6, "reverb": 0.0, "reverb_type": "room"},
    "sfx": {"reverb": 0.0, "reverb_type": "room"},
    "ambience": {"reverb": 0.0, "reverb_type": "room"},
}
PRESETS = {
    "dialogue": [
        ("Default", {}),
        ("Balanced Voice", {"enhance": True, "deess": 0.3}),
        ("Podcast Voice", {"denoise": 0.45, "enhance": True, "deess": 0.5}),
        ("Clean Up Noisy Dialogue", {"denoise": 0.7, "enhance": True}),
        ("Remove 50 Hz Hum", {"dehum": "50"}),
        ("Remove 60 Hz Hum", {"dehum": "60"}),
        ("Voice in a Large Room", {"reverb": 0.45, "reverb_type": "hall"}),
    ],
    "music": [
        ("Default", {}),
        ("Ducked Background Music", {"duck": True, "duck_amount": 0.6}),
        ("Big Hall", {"reverb": 0.35, "reverb_type": "hall"}),
    ],
    "sfx": [
        ("Default", {}),
        ("Small Room", {"reverb": 0.3, "reverb_type": "room"}),
        ("Distant (Outdoor)", {"reverb": 0.4, "reverb_type": "outdoor"}),
    ],
    "ambience": [
        ("Default", {}),
        ("Wide Outdoor", {"reverb": 0.3, "reverb_type": "outdoor"}),
    ],
}


def preset_values(role: str, name: str) -> dict | None:
    for n, vals in PRESETS.get(role, []):
        if n == name:
            return {**_BASE[role], **vals}
    return None


def current_preset(c) -> str:
    """Name of the preset the clip's settings match, or "" (custom)."""
    for n, _ in PRESETS.get(c.role, []):
        vals = preset_values(c.role, n)
        if all((abs(getattr(c, k) - v) < 1e-3) if isinstance(v, float) else getattr(c, k) == v
               for k, v in vals.items()):
            return n
    return ""


def apply_preset(c, name: str) -> bool:
    vals = preset_values(c.role, name)
    if vals is None:
        return False
    for k, v in vals.items():
        setattr(c, k, v)
    return True


def reverb_filter(amount: float, kind: str) -> str:
    taps = REVERB_TYPES.get(kind, REVERB_TYPES["room"])[1]
    a = max(0.0, min(1.0, amount))
    decays = [max(0.001, min(1.0, d * a * 1.6)) for _, d in taps]
    out = 1.0 / (1.0 + 0.6 * sum(decays))           # keep the level about the same
    return (f"aecho=in_gain=1:out_gain={_n(out)}:delays={'|'.join(str(ms) for ms, _ in taps)}:"
            f"decays={'|'.join(_n(d) for d in decays)}")


def clip_filters(c) -> list[str]:
    """Essential Sound filters for one clip, in signal order (before volume / pan / fades)."""
    ch = []
    if c.role == "dialogue":
        ch.append("highpass=f=80")
        if c.dehum in ("50", "60"):        # the mains frequency and its first harmonics
            f0 = int(c.dehum)
            ch += [f"bandreject=f={f0 * k}:width_type=q:w=12" for k in (1, 2, 3, 4)]
        if c.denoise > 0:
            ch.append(f"afftdn=nr={_n(6 + 30 * c.denoise)}:nf=-30")
        if c.enhance:
            ch += ["equalizer=f=3000:t=q:w=1:g=3", "acompressor=threshold=0.1:ratio=3:attack=10:release=200:makeup=2"]
        if c.deess > 0:
            ch.append(f"deesser=i={_n(min(1.0, c.deess))}:m={_n(0.3 + 0.6 * c.deess)}:f=0.5:s=o")
    if c.role and c.reverb > 0:
        ch.append(reverb_filter(c.reverb, c.reverb_type))
    return ch
