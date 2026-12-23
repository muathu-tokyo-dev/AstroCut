"""Essential Sound: per-clip repair / clarity / creative filters (FFmpeg) and the presets for each audio type."""
from __future__ import annotations

import os


def _n(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


# Convolution reverb: type -> (label, early reflections [(ms, gain)], RT60 s, pre-delay ms, damping 0..1).
# The impulse response is synthesised once (``impulse``) and applied with FFmpeg ``afir``.
REVERB_TYPES = {
    "room": ("Room", [(23, 0.50), (37, 0.40), (53, 0.32), (71, 0.25), (97, 0.18)], 0.7, 4, 0.55),
    "hall": ("Hall", [(60, 0.50), (97, 0.42), (140, 0.35), (190, 0.28), (260, 0.20), (340, 0.14)], 1.9, 18, 0.45),
    "plate": ("Plate", [(9, 0.35), (17, 0.30), (29, 0.25)], 1.3, 2, 0.15),
    "cathedral": ("Cathedral", [(90, 0.45), (150, 0.40), (230, 0.33), (320, 0.27), (450, 0.20)], 3.6, 35, 0.5),
    "outdoor": ("Outdoor", [(120, 0.30), (250, 0.15), (410, 0.08)], 0.35, 0, 0.7),
}
# EQ presets (any audio type): key -> (label, FFmpeg filters)
EQ_PRESETS = {
    "": ("None", []),
    "podcast": ("Podcast Voice", ["highpass=f=90", "equalizer=f=220:t=q:w=1.2:g=-2.5",
                                  "equalizer=f=3200:t=q:w=1:g=3.5", "treble=g=2:f=9000"]),
    "warm": ("Warm", ["bass=g=3.5:f=160", "treble=g=-2.5:f=7000"]),
    "bright": ("Bright", ["treble=g=4.5:f=6000", "equalizer=f=250:t=q:w=1:g=-1.5"]),
    "telephone": ("Telephone", ["highpass=f=300", "highpass=f=300", "lowpass=f=3400", "lowpass=f=3400",
                                "equalizer=f=1200:t=q:w=1:g=4"]),
    "radio": ("Radio", ["highpass=f=150", "lowpass=f=7000", "equalizer=f=2500:t=q:w=1:g=4",
                        "acompressor=threshold=0.2:ratio=3:attack=5:release=120:makeup=1.5"]),
    "reduce_boom": ("Reduce Boom", ["equalizer=f=180:t=q:w=1.4:g=-6"]),
}

DEHUM = {"": "Off", "50": "50 Hz", "60": "60 Hz"}
LIMITS = {0.0: "Off", -1.0: "-1 dB", -3.0: "-3 dB", -6.0: "-6 dB"}


def _lin(db: float) -> float:
    return 10 ** (db / 20)

# fields every preset of a type sets (so picking a preset fully replaces the previous one)
_BASE = {
    "dialogue": {"denoise": 0.3, "enhance": False, "dehum": "", "deess": 0.0, "reverb": 0.0, "reverb_type": "room",
                 "rumble": 0.0, "dereverb": 0.0, "dyn_gate": 0.0, "dyn_comp": 0.0, "dyn_limit": 0.0, "eq": ""},
    "music": {"duck": False, "duck_amount": 0.6, "reverb": 0.0, "reverb_type": "room", "eq": ""},
    "sfx": {"reverb": 0.0, "reverb_type": "room", "eq": ""},
    "ambience": {"reverb": 0.0, "reverb_type": "room", "eq": ""},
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
        ("Telephone Call", {"eq": "telephone"}),
        ("Radio Voice", {"eq": "radio", "deess": 0.3}),
        ("Voice in a Cathedral", {"reverb": 0.5, "reverb_type": "cathedral"}),
    ],
    "music": [
        ("Default", {}),
        ("Ducked Background Music", {"duck": True, "duck_amount": 0.6}),
        ("Big Hall", {"reverb": 0.35, "reverb_type": "hall"}),
        ("Warm Music", {"eq": "warm"}),
        ("Old Radio", {"eq": "telephone"}),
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


IR_SR = 48000


def impulse(kind: str, amount: float) -> str:
    """Path of a stereo impulse response (WAV, cached) for reverb type ``kind`` mixed at ``amount`` (0..1):
    the dry signal (delta at 0) plus early reflections and an exponentially decaying, darkening noise tail
    (decorrelated left / right). Wet and dry are balanced so the loudness stays about the same."""
    import tempfile
    import wave
    import numpy as np
    kind = kind if kind in REVERB_TYPES else "room"
    a = round(max(0.0, min(1.0, amount)), 2)
    folder = os.path.join(tempfile.gettempdir(), "astrocut_ir")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"ir_{kind}_{int(a * 100):03d}_v1.wav")
    if os.path.exists(path):
        return path
    _, early, rt60, pre_ms, damp = REVERB_TYPES[kind]
    n = int(IR_SR * min(5.0, rt60 * 1.3 + pre_ms / 1000 + 0.05))
    t = np.arange(n) / IR_SR
    rng = np.random.default_rng(1234 + sum(map(ord, kind)))
    pre = int(pre_ms * IR_SR / 1000)
    chans = []
    for ch in range(2):
        tail = rng.standard_normal(n) * np.exp(-6.91 * t / rt60)
        tail[:pre] = 0.0
        # darker as it decays: a one-pole low-pass whose cutoff falls with time (cheap blockwise version)
        out = np.empty_like(tail)
        y = 0.0
        blk = 256
        for i in range(0, n, blk):
            k = 1.0 - damp * min(1.0, t[i] / max(0.05, rt60)) * 0.9
            seg = tail[i:i + blk]
            res = np.empty_like(seg)
            for j, x in enumerate(seg):
                y += k * (x - y)
                res[j] = y
            out[i:i + blk] = res
        for ms, g in early:
            idx = pre + int(ms * IR_SR / 1000 * (1.0 + 0.03 * ch))      # slightly different per side
            if idx < n:
                out[idx] += g * (1 if ch == 0 else 0.9) * 8 * np.sqrt(np.mean(out[pre:pre + IR_SR // 10] ** 2) + 1e-12)
        out /= np.sqrt(np.sum(out ** 2)) + 1e-12          # unit energy
        wet = 0.75 * a
        ir = out * wet
        ir[0] += np.sqrt(max(0.0, 1.0 - wet * wet))       # dry part: power of dry + wet ~ 1
        chans.append(ir)
    data = np.stack(chans, axis=1)
    pcm = (np.clip(data, -1, 1) * 2147483647).astype("<i4")
    tmp = path + f".{os.getpid()}.tmp"
    with wave.open(tmp, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(4)
        f.setframerate(IR_SR)
        f.writeframes(pcm.tobytes())
    os.replace(tmp, path)
    return path


def reverb_filter(amount: float, kind: str) -> str:
    """A convolution reverb step for a filter chain. It is a marker ("@afir=<impulse path>") that
    ``ffmpeg_utils.build_audio_mix_command`` turns into an extra input + ``afir``."""
    return "@afir=" + impulse(kind, amount)


def clip_filters(c) -> list[str]:
    """Essential Sound filters for one clip, in signal order (before volume / pan / fades)."""
    ch = []
    if c.role == "dialogue":
        rumble = getattr(c, "rumble", 0.0)
        if rumble > 0:      # Reduce Rumble: a higher (60..150 Hz), steeper (two-stage) low cut
            f = _n(60 + 90 * rumble)
            ch += [f"highpass=f={f}", f"highpass=f={f}"]
        elif not getattr(c, "raw_voice", False):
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
    eq = getattr(c, "eq", "")
    if c.role and eq in EQ_PRESETS:
        ch += EQ_PRESETS[eq][1]
    if c.role and c.reverb > 0:
        ch.append(reverb_filter(c.reverb, c.reverb_type))
    return ch


# ------------------------------------------------------------------ Audio Track Mixer: track effects + automation
def _delay_filter(ms: float, x: dict) -> str:
    """Feedback delay as taps of aecho: echo n comes n × Delay after the sound at Mix × Feedback^(n-1)."""
    fb, mix = x["feedback"] / 100, x["mix"] / 100
    if mix <= 0:
        return "anull"
    delays, decays, amp = [], [], mix
    for i in range(1, 9):
        delays.append(_n(ms * i))
        decays.append(_n(amp))
        amp *= fb
        if amp < 0.005:
            break
    return f"aecho=1:1:{'|'.join(delays)}:{'|'.join(decays)}"


def _chorus_filter(depth: float, x: dict) -> str:
    """Two voices around 20 / 32 ms, swept by up to 3 ms × Depth at Rate (second voice a little faster)."""
    dec = x["mix"] / 100 * 0.7
    if dec <= 0 or depth <= 0:
        return "anull"
    dep, rate = max(0.01, depth / 100 * 3), x["rate"]
    return (f"chorus=1:{_n(1 / (1 + dec))}:20|32:{_n(dec)}|{_n(dec * 0.8)}:{_n(rate)}|{_n(rate * 1.37)}:"
            f"{_n(dep)}|{_n(dep * 1.2)}")


# type -> (label, parameter, default, min, max, suffix, FFmpeg filter for (value, other parameters))
TRACK_FX = {
    "lowcut": ("Low Cut", "Frequency", 100.0, 20.0, 2000.0, " Hz", lambda v, x: f"highpass=f={_n(v)}"),
    "highcut": ("High Cut", "Frequency", 8000.0, 500.0, 20000.0, " Hz", lambda v, x: f"lowpass=f={_n(v)}"),
    "bass": ("Bass", "Gain", 6.0, -20.0, 20.0, " dB", lambda v, x: f"bass=g={_n(v)}"),
    "treble": ("Treble", "Gain", 4.0, -20.0, 20.0, " dB", lambda v, x: f"treble=g={_n(v)}"),
    "compressor": ("Compressor", "Threshold", -18.0, -60.0, 0.0, " dB",
                   lambda v, x: f"acompressor=threshold={_n(10 ** (v / 20))}:ratio=4:attack=10:release=150"),
    "limiter": ("Hard Limiter", "Ceiling", -1.0, -24.0, 0.0, " dB",
                lambda v, x: f"alimiter=limit={_n(10 ** (v / 20))}:level=0"),
    "reverb": ("Reverb", "Amount", 30.0, 0.0, 100.0, " %", lambda v, x: reverb_filter(v / 100, "room")),
    "param_eq": ("Parametric EQ", "Gain", 6.0, -20.0, 20.0, " dB",
                 lambda v, x: f"equalizer=f={_n(x['freq'])}:t=q:w={_n(x['q'])}:g={_n(v)}"),
    "noise_gate": ("Noise Gate", "Threshold", -40.0, -80.0, 0.0, " dB",
                   lambda v, x: f"agate=threshold={_n(10 ** (v / 20))}:range={_n(10 ** (x['reduction'] / 20))}:"
                                f"attack={_n(x['attack'])}:release={_n(x['release'])}:ratio=20:knee=1"),
    "delay": ("Delay / Echo", "Delay", 300.0, 1.0, 2000.0, " ms", _delay_filter),
    "chorus": ("Chorus", "Depth", 50.0, 0.0, 100.0, " %", _chorus_filter),
    "distortion": ("Distortion", "Drive", 12.0, 0.0, 40.0, " dB",
                   lambda v, x: f"volume={_n(10 ** (v / 20))},asoftclip=type=tanh,volume={_n(10 ** (x['output'] / 20))}"),
    "stereo_width": ("Stereo Width", "Width", 150.0, 0.0, 300.0, " %", lambda v, x: f"extrastereo=m={_n(v / 100)}:c=0"),
}
# the other parameters of a track effect (not automated): type -> [(key, label, default, min, max, suffix, decimals)]
TRACK_FX_PARAMS = {
    "param_eq": [("freq", "Frequency", 1000.0, 20.0, 20000.0, " Hz", 0), ("q", "Q", 1.0, 0.1, 10.0, "", 2)],
    "noise_gate": [("reduction", "Reduction", -60.0, -90.0, 0.0, " dB", 1),
                   ("attack", "Attack", 5.0, 0.01, 200.0, " ms", 2), ("release", "Release", 100.0, 1.0, 3000.0, " ms", 0)],
    "delay": [("feedback", "Feedback", 40.0, 0.0, 90.0, " %", 0), ("mix", "Mix", 35.0, 0.0, 100.0, " %", 0)],
    "chorus": [("rate", "Rate", 1.5, 0.1, 5.0, " Hz", 2), ("mix", "Mix", 50.0, 0.0, 100.0, " %", 0)],
    "distortion": [("output", "Output", -6.0, -40.0, 12.0, " dB", 1)],
}


def fx_params(e: dict) -> dict:
    """The effect's other parameters, defaults filled in and clamped."""
    have = e.get("x") or {}
    out = {}
    for key, _lab, default, lo, hi, *_ in TRACK_FX_PARAMS.get(e.get("type"), []):
        try:
            out[key] = max(lo, min(hi, float(have.get(key, default))))
        except (TypeError, ValueError):
            out[key] = default
    return out


def fx_summary(e: dict) -> str:
    """"Delay 300 ms, Feedback 40 %, Mix 35 %" for menus and tooltips."""
    d = TRACK_FX[e["type"]]
    parts = [f"{d[1]} {float(e.get('v', d[2])):g}{d[5]}"]
    x = fx_params(e)
    parts += [f"{lab} {x[key]:g}{suf}" for key, lab, _d, _lo, _hi, suf, _dec in TRACK_FX_PARAMS.get(e["type"], [])]
    return ", ".join(parts)
TRACK_FX_SLOTS = 5
AUTO_MODES = {"off": "Off", "read": "Read", "write": "Write", "touch": "Touch", "latch": "Latch"}


def new_track_fx(kind: str, fid: str) -> dict:
    return {"id": fid, "type": kind, "on": True, "v": TRACK_FX[kind][2]}


# Track effects whose value can follow automation: type -> (FFmpeg filter, runtime command, value -> argument)
FX_COMMANDS = {
    "lowcut": ("highpass", "frequency", lambda v: v),
    "highcut": ("lowpass", "frequency", lambda v: v),
    "bass": ("bass", "gain", lambda v: v),
    "treble": ("treble", "gain", lambda v: v),
    "compressor": ("acompressor", "threshold", lambda v: 10 ** (v / 20)),
    "limiter": ("alimiter", "limit", lambda v: max(0.0625, 10 ** (v / 20))),
    "param_eq": ("equalizer", "g", lambda v: v),
    # not "noise_gate": FFmpeg 9.1's agate takes the threshold command but keeps the old threshold
    "distortion": ("volume", "volume", lambda v: 10 ** (v / 20)),      # the drive (input gain)
    "stereo_width": ("extrastereo", "m", lambda v: v / 100),
}
FX_LOG = {"lowcut", "highcut"}      # frequency parameters: drawn on a log scale
AUTO_STEP = 0.05                    # s: ramps between automation points are sent as steps this far apart


def fx_auto_key(e: dict) -> str:
    return f"fx:{e['id']}"


def fx_command_times(keys: list) -> list[tuple[float, float]]:
    """(time, value) steps that follow linear automation keys (one step where the value is flat)."""
    out = [(0.0, keys[0][1])]
    for (t0, v0, *_), (t1, v1, *_) in zip(keys, keys[1:]):
        if abs(v1 - v0) < 1e-9 or t1 - t0 < 1e-6:
            out.append((t1, v1))
            continue
        n = max(1, int((t1 - t0) / AUTO_STEP))
        out += [(t0 + (t1 - t0) * i / n, v0 + (v1 - v0) * i / n) for i in range(n + 1)]
    return out


def track_filters(tr, tag: str = "") -> list[str]:
    """The track's effect rack (pre-fader), in slot order, skipping bypassed slots. A slot with automation
    (and the track not Off) gets a named filter instance driven by ``asendcmd`` in sequence time;
    ``tag`` keeps instance names unique per clip chain."""
    out = []
    for n, e in enumerate(getattr(tr, "effects", None) or []):
        d = TRACK_FX.get(e.get("type"))
        if not d or not e.get("on", True):
            continue
        clamp = lambda v: max(d[3], min(d[4], float(v)))
        f = d[6](clamp(e.get("v", d[2])), fx_params(e))
        keys = track_auto(tr, fx_auto_key(e))
        cmd = FX_COMMANDS.get(e["type"])
        if keys and cmd:
            name = f"{cmd[0]}@tfx{tag}x{n}"
            steps = fx_command_times(keys)
            arg = lambda v: _n(cmd[2](clamp(v)))
            script = ";".join(f"{_n(t)} {name} {cmd[1]} {arg(v)}" for t, v in steps)
            out.append(f"asendcmd=c='{script}'")
            f = f.replace(cmd[0], name, 1)
        out.append(f)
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
