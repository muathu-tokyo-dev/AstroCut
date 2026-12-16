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
LIMITS = {0.0: "Off", -1.0: "-1 dB", -3.0: "-3 dB", -6.0: "-6 dB"}


def _lin(db: float) -> float:
    return 10 ** (db / 20)

# fields every preset of a type sets (so picking a preset fully replaces the previous one)
_BASE = {
    "dialogue": {"denoise": 0.3, "enhance": False, "dehum": "", "deess": 0.0, "reverb": 0.0, "reverb_type": "room",
                 "rumble": 0.0, "dereverb": 0.0, "dyn_gate": 0.0, "dyn_comp": 0.0, "dyn_limit": 0.0},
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
        ("Broadcast Voice", {"enhance": True, "rumble": 0.4, "deess": 0.3, "dyn_comp": 0.5, "dyn_limit": -1.0}),
        ("Reduce Room Echo", {"dereverb": 0.6, "denoise": 0.3}),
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
        rumble = getattr(c, "rumble", 0.0)
        if rumble > 0:      # Reduce Rumble: a higher (60..150 Hz), steeper (two-stage) low cut
            f = _n(60 + 90 * rumble)
            ch += [f"highpass=f={f}", f"highpass=f={f}"]
        else:
            ch.append("highpass=f=80")
        if c.dehum in ("50", "60"):        # the mains frequency and its first harmonics
            f0 = int(c.dehum)
            ch += [f"bandreject=f={f0 * k}:width_type=q:w=12" for k in (1, 2, 3, 4)]
        if c.denoise > 0:
            ch.append(f"afftdn=nr={_n(6 + 30 * c.denoise)}:nf=-30")
        if c.enhance:
            ch += ["equalizer=f=3000:t=q:w=1:g=3", "acompressor=threshold=0.1:ratio=3:attack=10:release=200:makeup=2"]
        dr = getattr(c, "dereverb", 0.0)
        if dr > 0:      # Reduce Reverb: pull down the quiet tails between words (downward expander)
            ch.append(f"agate=threshold={_n(_lin(-26 + 10 * dr))}:ratio={_n(1.5 + 2.5 * dr)}:"
                      f"range={_n(_lin(-6 - 18 * dr))}:attack=3:release={_n(120 - 60 * dr)}:knee=4")
        if c.deess > 0:
            ch.append(f"deesser=i={_n(min(1.0, c.deess))}:m={_n(0.3 + 0.6 * c.deess)}:f=0.5:s=o")
        gate = getattr(c, "dyn_gate", 0.0)
        if gate > 0:    # Auto Gate: silence what is below the threshold (breaths, room noise)
            ch.append(f"agate=threshold={_n(_lin(-60 + 40 * gate))}:ratio=20:range={_n(_lin(-40))}:"
                      f"attack=2:release=50")
        comp = getattr(c, "dyn_comp", 0.0)
        if comp > 0:
            ch.append(f"acompressor=threshold={_n(_lin(-8 - 22 * comp))}:ratio={_n(2 + 6 * comp)}:"
                      f"attack=8:release=180:makeup={_n(1 + 2 * comp)}")
        lim = getattr(c, "dyn_limit", 0.0)
        if lim < 0:
            ch.append(f"alimiter=limit={_n(_lin(lim))}:level=0:attack=2:release=50")
    if c.role and c.reverb > 0:
        ch.append(reverb_filter(c.reverb, c.reverb_type))
    return ch


# ------------------------------------------------------------------ Audio Track Mixer: track effects + automation
# type -> (label, parameter, default, min, max, suffix, FFmpeg filter for a value)
TRACK_FX = {
    "lowcut": ("Low Cut", "Frequency", 100.0, 20.0, 2000.0, " Hz", lambda v: f"highpass=f={_n(v)}"),
    "highcut": ("High Cut", "Frequency", 8000.0, 500.0, 20000.0, " Hz", lambda v: f"lowpass=f={_n(v)}"),
    "bass": ("Bass", "Gain", 6.0, -20.0, 20.0, " dB", lambda v: f"bass=g={_n(v)}"),
    "treble": ("Treble", "Gain", 4.0, -20.0, 20.0, " dB", lambda v: f"treble=g={_n(v)}"),
    "compressor": ("Compressor", "Threshold", -18.0, -60.0, 0.0, " dB",
                   lambda v: f"acompressor=threshold={_n(10 ** (v / 20))}:ratio=4:attack=10:release=150"),
    "limiter": ("Hard Limiter", "Ceiling", -1.0, -24.0, 0.0, " dB",
                lambda v: f"alimiter=limit={_n(10 ** (v / 20))}:level=0"),
    "reverb": ("Reverb", "Amount", 30.0, 0.0, 100.0, " %", lambda v: reverb_filter(v / 100, "room")),
}
TRACK_FX_SLOTS = 5
AUTO_MODES = {"off": "Off", "read": "Read", "write": "Write", "touch": "Touch", "latch": "Latch"}


def new_track_fx(kind: str, fid: str) -> dict:
    return {"id": fid, "type": kind, "on": True, "v": TRACK_FX[kind][2]}


def track_filters(tr) -> list[str]:
    """The track's effect rack (pre-fader), in slot order, skipping bypassed slots."""
    out = []
    for e in getattr(tr, "effects", None) or []:
        d = TRACK_FX.get(e.get("type"))
        if d and e.get("on", True):
            out.append(d[6](max(d[3], min(d[4], float(e.get("v", d[2]))))))
    return out


def track_auto(tr, param: str) -> list | None:
    """Automation keys [[t, v], ...] (sequence time) the mix follows, or None (mode Off / nothing recorded)."""
    if getattr(tr, "auto_mode", "off") == "off":
        return None
    keys = (getattr(tr, "automation", None) or {}).get(param)
    return keys or None


def auto_value(keys: list, t: float) -> float:
    """Linear interpolation of automation keys at time t (held flat before the first / after the last)."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0, *_), (t1, v1, *_) in zip(keys, keys[1:]):
        if t <= t1:
            return v0 if t1 - t0 < 1e-9 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return keys[-1][1]


def write_auto(keys: list, t_from: float | None, t: float, v: float) -> None:
    """Record one automation point at t, replacing what was there since the previous point of this pass."""
    if t_from is not None:
        keys[:] = [k for k in keys if not (t_from < k[0] <= t + 1e-9)]
    else:
        keys[:] = [k for k in keys if abs(k[0] - t) > 1e-9]
    keys.append([round(t, 4), round(v, 4)])
    keys.sort(key=lambda k: k[0])


def thin_auto(keys: list, tol: float = 0.01) -> list:
    """Drop points that lie on the line between their neighbours (recorded automation is dense)."""
    if len(keys) < 3:
        return keys
    out = [keys[0]]
    for i in range(1, len(keys) - 1):
        a, b, c = out[-1], keys[i], keys[i + 1]
        if c[0] - a[0] < 1e-9:
            continue
        guess = a[1] + (c[1] - a[1]) * (b[0] - a[0]) / (c[0] - a[0])
        if abs(guess - b[1]) > tol:
            out.append(b)
    out.append(keys[-1])
    return out
