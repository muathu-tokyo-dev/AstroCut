"""FFmpeg: tìm chương trình, đọc thông tin file, dạng sóng, proxy, trộn âm thanh, mã hóa."""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import shutil
import sys
import threading
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import sound
from .model import MIX_MIN_DB, Clip, MediaInfo, Project, Track, db_gain, media_kind_from_ext, media_missing

APP_DIR = Path(__file__).resolve().parent.parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _big_pipe(size: int) -> tuple[int, int]:
    """(read fd, write fd) of a pipe holding `size` bytes. Windows pipes made by subprocess hold only a few KB:
    FFmpeg then stops decoding / Python stops drawing whenever the other side is busy (measured: a 1080p
    export read 300 frames in 2.85 s with the default pipe, 1.6 s with an 8 MB one)."""
    if os.name == "nt":
        import _winapi
        import msvcrt
        r, w = _winapi.CreatePipe(None, max(65536, min(int(size), 256 * 1024 * 1024)))
        return msvcrt.open_osfhandle(r, os.O_RDONLY), msvcrt.open_osfhandle(w, 0)
    return os.pipe()


def popen_out(cmd: list[str], size: int, **kw) -> subprocess.Popen:
    """Popen whose stdout is a big pipe (proc.stdout: a buffered reader, read(n) returns n bytes or EOF)."""
    r, w = _big_pipe(size)
    try:
        proc = subprocess.Popen(cmd, stdout=w, creationflags=NO_WINDOW, **kw)
    except Exception:
        os.close(r)
        raise
    finally:
        os.close(w)
    proc.stdout = os.fdopen(r, "rb", buffering=1 << 16)     # small: a whole-frame read goes straight in
    return proc


def popen_in(cmd: list[str], size: int, **kw) -> subprocess.Popen:
    """Popen whose stdin is a big pipe (export: the encoder takes frames while the next one is drawn)."""
    r, w = _big_pipe(size)
    try:
        proc = subprocess.Popen(cmd, stdin=r, creationflags=NO_WINDOW, **kw)
    except Exception:
        os.close(w)
        raise
    finally:
        os.close(r)
    proc.stdin = os.fdopen(w, "wb")       # buffered: write() always writes everything
    return proc


def _find(name: str) -> str | None:
    exe = name + (".exe" if os.name == "nt" else "")
    for cand in (APP_DIR / "ffmpeg" / "bin" / exe, APP_DIR / "ffmpeg" / exe, APP_DIR / exe):
        if cand.exists():
            return str(cand)
    found = shutil.which(name)
    if found:
        return found
    # winget cài vào đây; PATH của terminal/VS Code đang mở có thể chưa cập nhật
    local = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local:
        hits = sorted(Path(local, "Microsoft", "WinGet", "Packages").glob(f"Gyan.FFmpeg*/*/bin/{exe}"))
        if hits:
            return str(hits[-1])
    return None


FFMPEG = _find("ffmpeg")
FFPROBE = _find("ffprobe")


def ffmpeg_ok() -> bool:
    return bool(FFMPEG and FFPROBE)


def run(args: list[str], **kw) -> subprocess.CompletedProcess:
    """Run a command and capture its output. A command that cannot start (missing program, or a command line
    longer than Windows allows: WinError 206) comes back as returncode -1 with the reason in stderr instead
    of raising, so callers on worker threads always finish."""
    try:
        return subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, **kw)
    except OSError as ex:
        why = ("the FFmpeg command is too long for Windows (too many files in one mix)"
               if getattr(ex, "winerror", None) == 206 else str(ex))
        return subprocess.CompletedProcess(args, -1, b"", why.encode("utf-8"))


_major: int | None = None


def ffmpeg_major() -> int:
    global _major
    if _major is None:
        try:
            out = run([FFMPEG, "-version"]).stdout.decode("utf-8", "ignore")
            m = re.search(r"ffmpeg version n?(\d+)", out)
            _major = int(m.group(1)) if m else 6
        except Exception:
            _major = 6
    return _major


def _n(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def _rate(s) -> float:
    try:
        f = float(Fraction(s))
        return f if f > 0 else 0.0
    except Exception:
        return 0.0


# ------------------------------------------------------------------ đọc file
def probe(path: str) -> MediaInfo:
    kind = media_kind_from_ext(path)
    if kind is None:
        raise ValueError("Unsupported format")
    r = run([FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path])
    data = json.loads(r.stdout.decode("utf-8", "ignore") or "{}")
    streams = data.get("streams", [])
    if not streams:
        raise ValueError("Could not read file")
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    auds = [s for s in streams if s.get("codec_type") == "audio"]
    a = auds[0] if auds else None
    dur = 0.0
    for src in (data.get("format", {}), v or {}, a or {}):
        try:
            dur = float(src.get("duration", 0) or 0)
        except ValueError:
            dur = 0.0
        if dur > 0:
            break
    if kind == "video" and v is None:
        kind = "audio"
    if kind == "audio" and a is None:
        raise ValueError("File has no audio")
    info = MediaInfo(path=path, kind=kind, duration=0.0 if kind == "image" else dur,
                     has_audio=(a is not None and kind != "image"))
    info.audio_streams = len(auds) if info.has_audio else 0
    if a is not None and info.has_audio:
        info.sample_rate = int(float(a.get("sample_rate", 0) or 0))
        info.channels = int(a.get("channels", 0) or 0)
        info.acodec = str(a.get("codec_name", "") or "")
    if v is not None:
        info.timecode = next((str(value) for stream in (v, data.get("format", {}), *streams)
                              for key, value in stream.get("tags", {}).items()
                              if key.lower() == "timecode" and value), "")
        info.vcodec = str(v.get("codec_name", "") or "")
        info.video_format = {key: v[key] for key in ("sample_aspect_ratio","field_order","color_range",
                             "color_space","color_primaries","color_transfer","profile","bits_per_raw_sample") if v.get(key)}
    if v is not None:
        info.width, info.height = int(v.get("width", 0)), int(v.get("height", 0))
        average, nominal = _rate(v.get("avg_frame_rate")), _rate(v.get("r_frame_rate"))
        info.fps = average or nominal or 30.0
        if not info.timecode and (average or nominal) and Path(path).suffix.lower() == ".mp4":
            from .mp4_xmp import mp4_start_timecode
            label = mp4_start_timecode(path, info.fps)
            if label:
                info.video_format["xmp_start_timecode"] = label
        if average and nominal and abs(average-nominal) > .001:
            # A mismatch is a warning for frame-indexed playback, not proof of CFR otherwise.
            info.video_format["rate_mismatch"] = True
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        rot = rot or int(v.get("tags", {}).get("rotate", 0) or 0)
        if abs(rot) % 180 == 90:
            info.width, info.height = info.height, info.width
            if "sample_aspect_ratio" in info.video_format:
                info.video_format["sample_aspect_ratio"] = ":".join(
                    reversed(info.video_format["sample_aspect_ratio"].split(":")))
    return info


def peak_db(path: str, ss: float = 0.0, dur: float | None = None, stream: int = 0) -> float | None:
    """Peak level (dBFS) of an audio span (Audio Gain > Peak Amplitude); None if it cannot be read."""
    args = [FFMPEG, "-v", "info", "-ss", _n(max(0.0, ss))] + (["-t", _n(dur)] if dur else []) + \
        ["-i", path, "-map", f"0:a:{int(stream)}?", "-vn", "-af", "volumedetect", "-f", "null", "-"]
    r = run(args)
    m = re.search(rb"max_volume:\s*(-?[\d.]+|-inf) dB", r.stderr or b"")
    if not m:
        return None
    v = m.group(1)
    return -144.0 if v == b"-inf" else float(v)


def scene_cuts(path: str, ss: float, dur: float, threshold: float = 0.3) -> list[float]:
    """Scene Edit Detection: source times (s) where the picture changes (FFmpeg scene score > threshold)."""
    r = run([FFMPEG, "-v", "info", "-ss", _n(max(0.0, ss)), "-t", _n(dur), "-i", path, "-an", "-sn",
             "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    out = []
    for m in re.finditer(rb"pts_time:\s*([\d.]+)", r.stderr or b""):
        t = ss + float(m.group(1))
        if not out or t - out[-1] > 0.2:
            out.append(round(t, 4))
    return out


def src_input(path: str, ss: float | None = None, t: float | None = None) -> list[str]:
    """FFmpeg input arguments for a media file, or for a generated sound ("syn:…", synthetic.py)."""
    if path.startswith("syn:"):
        # trimmed inside the source: input -ss on a lavfi source drops its first 1024 samples (21 ms early)
        from .synthetic import lavfi
        trim = []
        if ss:
            trim.append(f"start={_n(ss)}")
        if t is not None:
            trim.append(f"duration={_n(t)}")
        tail = f",atrim={':'.join(trim)},asetpts=PTS-STARTPTS" if trim else ""
        return ["-f", "lavfi", "-i", lavfi(path) + tail]
    pre = (["-ss", _n(ss)] if ss is not None else []) + (["-t", _n(t)] if t is not None else [])
    return pre + ["-i", path]


AFMT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
SR = 48000
_script_no = itertools.count(1)
CMDLINE_MAX = 30000      # Windows allows 32 767 characters; past this the sources move into the filter script


def fesc(value: str) -> str:
    """A filter option value (paths: spaces, ':', quotes, brackets, Vietnamese…) for a filtergraph script:
    escaped for the option parser, then quoted for the graph parser."""
    v1 = value.replace("\\", "/").replace("'", "\\'").replace(":", "\\:")
    return "'" + v1.replace("'", "'\\''") + "'"


def src_filter(path: str, ss: float | None = None, t: float | None = None, stream: int = 0) -> str:
    """The same sound as ``src_input`` (timestamps from 0), as a source filter chain inside the graph: no
    command-line argument per file, so any number of files fits."""
    if path.startswith("syn:"):
        return src_input(path, ss, t)[-1]
    opts = [f"filename={fesc(path)}", f"streams={fesc(f'a:{int(stream)}')}"]
    if ss:
        opts.insert(1, f"seek_point={_n(ss)}")
    trim = ([f"start={_n(ss)}"] if ss else []) + ([f"duration={_n(t)}"] if t is not None else [])
    return ("amovie=" + ":".join(opts) + f",{AFMT}" + (f",atrim={':'.join(trim)}" if trim else "")
            + ",asetpts=PTS-STARTPTS")


def _src_key(path: str) -> str:
    return path if path.startswith("syn:") else os.path.normcase(os.path.abspath(path))


def waveform(path: str, per_second: int = 200, stream: int = 0, duration: float = 600.0) -> np.ndarray:
    """Peak level (0..1, linear) of one audio stream, per_second values per second (a generated sound
    never ends: `duration` seconds of it)."""
    sr = 16000
    gen = path.startswith("syn:")
    per = sr // per_second
    cmd = [FFMPEG, "-v", "error", *src_input(path, t=duration if gen else None), "-map", f"0:a:{int(stream)}",
           "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    # read and reduce in blocks: a whole hour at 16 kHz would be ~115 MB of output plus a bigger int32 copy
    block = per * 2 * 4096
    parts, rest = [], b""
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except OSError:
        return np.zeros(0, np.float32)
    with proc:
        while True:
            buf = proc.stdout.read(block)
            if not buf:
                break
            data = rest + buf
            use = len(data) // (per * 2) * (per * 2)
            rest = data[use:]
            if use:
                a = np.frombuffer(data[:use], dtype=np.int16).reshape(-1, per)
                parts.append(np.abs(a.astype(np.int32)).max(axis=1))
    if not parts:
        return np.zeros(0, np.float32)
    peaks = np.concatenate(parts) / 32768.0
    return np.clip(peaks, 0, 1).astype(np.float32)


def thumbnail(path: str, out_jpg: str, at: float = 1.0, width: int = 192) -> bool:
    for extra in (["-ss", f"{at:.2f}"], []):
        r = run([FFMPEG, "-v", "error", "-y", *extra, "-i", path, "-frames:v", "1",
                 "-vf", f"scale={width}:-2", out_jpg])
        if r.returncode == 0 and os.path.exists(out_jpg):
            return True
    return False


def scrub_sprite(path: str, out_jpg: str, duration: float, n: int = 20, width: int = 160) -> bool:
    """n evenly spaced frames side by side in one image (Project panel hover scrub)."""
    fps = n / max(0.1, duration)
    r = run([FFMPEG, "-v", "error", "-y", "-i", path, "-vf", f"fps={fps:.6f},scale={width}:-2,tile={n}x1",
             "-frames:v", "1", out_jpg])
    return r.returncode == 0 and os.path.exists(out_jpg)


def proxy_command(path: str, out: str) -> list[str]:
    return [FFMPEG, "-y", "-v", "error", "-i", path, "-vf", "scale=-2:540", "-c:v", "libx264", "-preset",
            "veryfast", "-crf", "26", "-g", "15", "-c:a", "aac", "-b:a", "128k", out]


# ------------------------------------------------------------------ trộn âm thanh
def atempo_chain(speed: float) -> list[str]:
    out, s = [], speed
    while s > 2.0:
        out.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        out.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-4:
        out.append(f"atempo={_n(s)}")
    return out


FADE_FRAMES = "asetnsamples=n=96:p=0"     # 2 ms frames: the exponential fade's gain is evaluated per frame
XFADE_EPS = 1e-3       # clips this close on a track meet at a cut (crossfade)
EXP_FLOOR_DB = -60.0   # Exponential Fade: gain linear in dB from here to 0 dB (and exactly 0 at the silent end)


def _track_key(c):
    return id(c._tr) if getattr(c, "_tr", None) is not None else c.track_id


def _handles(project, c) -> tuple[float, float]:
    """Seconds of source sound (sequence time) before the clip's in point and after its out point."""
    if getattr(c, "reverse", False) or c.kind != "audio" and c.kind != "video":
        return 0.0, 0.0
    sp = max(1e-6, c.speed)
    m = project.media.get(c.path) if project is not None else None
    md = float(getattr(m, "duration", 0.0) or 0.0)
    before = max(0.0, c.in_point / sp)
    after = max(0.0, (md - (c.in_point + c.source_duration)) / sp) if md > 0 else 0.0
    return before, after


def audio_fade_plan(project, clips) -> dict:
    """id(clip) -> {"pre", "post", "fin", "fout"}: seconds the clip's sound is extended before its start /
    after its end, and its fades as (start in sequence time, duration, curve). A typed fade-out whose clip
    meets the next clip on the track at a typed fade-in is centred on the cut (half before, half after,
    using the media past the edit points; with less media the fade moves inside the clip). Other fades
    (and every untyped one: old projects) stay inside the clip, untyped ones linear as before."""
    plan = {}
    by_track: dict = {}
    for c in clips:
        by_track.setdefault(_track_key(c), []).append(c)
        fin = (c.start, c.audio_fade_in, c.audio_fade_in_type or "old") if c.audio_fade_in > 0 else None
        fout = ((c.end - c.audio_fade_out, c.audio_fade_out, c.audio_fade_out_type or "old")
                if c.audio_fade_out > 0 else None)
        plan[id(c)] = {"pre": 0.0, "post": 0.0, "fin": fin, "fout": fout}
    for cs in by_track.values():
        cs = sorted(cs, key=lambda x: x.start)
        for a in cs:
            if not (a.audio_fade_out > 0 and a.audio_fade_out_type):
                continue
            b = next((x for x in cs if x is not a and abs(x.start - a.end) < XFADE_EPS
                      and x.audio_fade_in > 0 and x.audio_fade_in_type), None)
            if b is None:
                continue
            cut = a.end
            fo, fi = min(a.audio_fade_out, a.duration), min(b.audio_fade_in, b.duration)
            have_post, have_pre = _handles(project, a)[1], _handles(project, b)[0]
            if abs(fo - fi) < 1e-6 and have_pre + have_post >= fo - 1e-9:
                # one window for both: centred, or slid toward the side that has the media
                ws = min(max(cut - fo * b.audio_before, cut - have_pre), cut + have_post - fo)
                post, pre = max(0.0, ws + fo - cut), max(0.0, cut - ws)
                fout_st, fin_st = ws, ws
            else:                                 # each fade as far over the cut as its media allows
                post, pre = min(fo * (1-b.audio_before), have_post), min(fi * b.audio_before, have_pre)
                fout_st, fin_st = cut + post - fo, cut - pre
            pa, pb = plan[id(a)], plan[id(b)]
            pa["post"], pb["pre"] = post, pre
            pa["fout"] = (fout_st, fo, a.audio_fade_out_type)
            pb["fin"] = (fin_st, fi, b.audio_fade_in_type)
    return plan


def _fade_filters(direction: str, st: float, d: float, curve: str) -> list[str]:
    """Filters of one fade (st: seconds from the start of the clip's chain)."""
    if curve in ("old", "gain"):
        return [f"afade=t={direction}:st={_n(max(0.0, st))}:d={_n(d)}"]
    if curve == "power":
        return [f"afade=t={direction}:st={_n(max(0.0, st))}:d={_n(d)}:curve=qsin"]
    # exp: gain = (10^(dB/20) - floor) / (1 - floor), dB linear from EXP_FLOOR_DB to 0 over the fade
    fl = 10 ** (EXP_FLOOR_DB / 20)
    p = f"clip((t-{_n(st)})/{_n(d)},0,1)" if direction == "in" else f"clip(1-(t-{_n(st)})/{_n(d)},0,1)"
    g = f"(pow(10,{_n(-EXP_FLOOR_DB / 20)}*({p}-1))-{_n(fl)})/{_n(1 - fl)}"
    return [FADE_FRAMES, f"volume='{g}':eval=frame"]


SMALL_FRAMES = "asetnsamples=n=480:p=0"     # 10 ms frames before per-frame volume expressions


def _dense_keys(keys: list, step: float = 0.05, per_seg: int = 24) -> list:
    """Eased segments (Bezier / Ease In / Ease Out / graph handles) as short linear pieces that follow the
    real curve, so the export sounds like the preview. Linear and Hold segments stay as they are."""
    from .model import key_infl, key_interp, keys_value, seg_curved
    keys = sorted(keys, key=lambda k: k[0])
    out = []
    for k0, k1 in zip(keys, keys[1:]):
        out.append(k0)
        t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
        m0, m1 = key_interp(k0), key_interp(k1)
        # a segment is a straight line only when neither end eases (out of k0, into k1) and no handles
        straight = (m0 not in ("bezier", "ease_out") and m1 not in ("bezier", "ease_in")
                    and not key_infl(k0) and not key_infl(k1) and not seg_curved(k0, k1))
        if t1 - t0 < 1e-6 or m0 == "hold" or straight or abs(v1 - v0) < 1e-9:
            continue
        n = max(2, min(per_seg, int((t1 - t0) / step)))
        out += [[t0 + (t1 - t0) * i / n, keys_value(keys, t0 + (t1 - t0) * i / n), "linear"] for i in range(1, n)]
    if keys:
        out.append(keys[-1])
    # the original keys themselves: linear from here on (their ease is now in the pieces)
    return [[k[0], k[1], "hold"] if len(k) > 2 and k[2] == "hold" else [k[0], k[1]] for k in out]


def _keyframe_expr(keys: list, mul: float) -> str:
    """Biểu thức tuyến tính từng đoạn theo t (giây kể từ đầu clip)."""
    keys = sorted(keys, key=lambda k: k[0])
    segments = []
    for k0, k1 in zip(keys, keys[1:]):
        t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
        if t1 - t0 < 1e-6:
            continue
        if len(k0) > 2 and k0[2] == "hold":
            seg = _n(v0 * mul)
        else:
            seg = f"{_n(v0 * mul)}+({_n((v1 - v0) * mul)})*(t-{_n(t0)})/{_n(t1 - t0)}"
        segments.append((t1, seg))
    segments.append((None, _n(keys[-1][1] * mul)))

    # Keep FFmpeg's expression nesting logarithmic for long automation takes.
    def choose(lo, hi):
        if hi == lo:
            return segments[lo][1]
        mid = (lo + hi) // 2
        return f"if(lt(t,{_n(segments[mid][0])}),{choose(lo, mid)},{choose(mid+1, hi)})"

    expr = choose(0, len(segments)-1)
    return f"if(lt(t,{_n(keys[0][0])}),{_n(keys[0][1] * mul)},{expr})"


def _nest_audio(project: Project, n: Clip, depth: int = 0) -> list[Clip]:
    """The sound inside a nest clip, as copies placed in the outer sequence's time. Each copy carries its
    inner track's volume / pan in `_tr` (the inner tracks are not part of the outer sequence)."""
    sub = project.nest_project(n)
    if sub is None or depth > 8:
        return []
    ns = max(1e-6, n.speed)
    a, b = n.in_point, n.in_point + n.duration * ns         # visible window, in nested time
    out = []
    for c in audible_clips(sub, depth + 1):
        if c.end <= a + 1e-6 or c.start >= b - 1e-6:
            continue
        tr = getattr(c, "_tr", None) or sub.track(c.track_id)
        c = copy.deepcopy(c)
        c._tr = Track("audio", "", volume=tr.volume, pan=tr.pan, effects=copy.deepcopy(tr.effects))
        if c.start < a:                                     # cut the head off
            cut = a - c.start
            c.in_point += cut * c.speed
            c.duration -= cut
            c.start = a
            c.audio_fade_in = max(0.0, c.audio_fade_in - cut)
            c.keyframes = {k: [[kk[0] - cut] + list(kk[1:]) for kk in v] for k, v in c.keyframes.items()}
        if c.end > b:
            c.audio_fade_out = max(0.0, c.audio_fade_out - (c.end - b))
            c.duration = b - c.start
        # nested time -> outer time (the nest's speed applies to everything inside)
        c.start = n.start + (c.start - a) / ns
        c.duration /= ns
        c.speed *= ns
        c.audio_fade_in /= ns
        c.audio_fade_out /= ns
        c.keyframes = {k: [[kk[0] / ns] + list(kk[1:]) for kk in v] for k, v in c.keyframes.items()}
        c.volume *= n.volume
        out.append(c)
    return out


def audible_clips(project: Project, depth: int = 0) -> list[Clip]:
    tracks = {t.id: t for t in project.tracks if t.kind == "audio"}
    solo = any(t.solo for t in tracks.values())
    out = []
    for c in project.clips:
        if c.kind == "nest":
            if c.enabled and not c.muted and not c.split_audio:
                out += _nest_audio(project, c, depth)
            continue
        tr = tracks.get(c.track_id)
        if tr is None or c.kind != "audio" or c.muted or not c.enabled or tr.muted or (solo and not tr.solo):
            continue
        if c.volume <= 0 and not c.animated("volume"):
            continue
        if c.seq_ref:
            sub = project.nest_project(c)
            if depth < 8 and sub and audible_clips(sub, depth + 1):
                out.append(c)
            continue
        if getattr(project.media.get(c.path), "offline", False) or media_missing(c.path):        # Media Offline: silent (FFmpeg cannot open a missing file)
            continue
        out.append(c)
    return sorted(out, key=lambda c: c.start)


class _Graph:
    def __init__(self, movie: bool = False):
        self.inputs: list[list[str]] = []
        self.keys: dict[str, int] = {}
        self.filters: list[str] = []
        self.movie = movie          # sources as amovie filters in the script instead of -i arguments
        self._n = 0

    def label(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n}"

    def source(self, key, path: str, ss: float | None = None, t: float | None = None, stream: int = 0) -> str:
        """An input pad label for a media file (or "syn:" sound); each call's label is used once."""
        if not self.movie:
            return f"[{self.add(key, src_input(path, ss, t))}:a:{int(stream)}]"
        lab = self.label("m")
        self.filters.append(f"{src_filter(path, ss, t, stream)}[{lab}]")
        return f"[{lab}]"

    def silence(self, n_samples: int | None = None, seconds: float | None = None) -> str:
        lab = self.label("z")
        trim = f"atrim=end_sample={n_samples}" if n_samples is not None else f"atrim=duration={_n(seconds)}"
        self.filters.append(f"anullsrc=r={SR}:cl=stereo,{trim},{AFMT}[{lab}]")
        return f"[{lab}]"

    def add(self, key, args) -> int:
        if key not in self.keys:
            self.inputs.append(args)
            self.keys[key] = len(self.inputs) - 1
        return self.keys[key]

    def input_args(self):
        out = []
        for a in self.inputs:
            out += a
        return out


def _chain(g: _Graph, ch: list[str], lab: str) -> str:
    """Join a filter chain; a "@afir=<impulse>" step becomes an extra input (one per use: an input stream
    can feed only one filter) and an ``afir`` convolution, splitting the chain with a label."""
    out = ""
    n = 0
    for f in ch:
        if f.startswith("@afir="):
            path = f[6:]
            ir = g.source(("ir", lab, n), path)
            tag = f"{lab}ir{n}"
            out += ("" if out else "anull") + f"[{tag}];[{tag}]{ir}afir=irnorm=-1:irgain=1:dry=1:wet=1"
            n += 1
        else:
            out += ("," if out else "") + f
    return out


def _mix(g: _Graph, labels: list[str], out: str):
    if len(labels) == 1:
        g.filters.append(f"{labels[0]}anull[{out}]")
    else:
        g.filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:dropout_transition=0:"
                         f"normalize=0[{out}]")


def monitor_gains(solo) -> tuple[float, float]:
    """Audio meter S buttons (monitoring only): one channel soloed = only it is heard."""
    l, r = (bool(solo[0]), bool(solo[1])) if solo else (False, False)
    if l == r:
        return 1.0, 1.0
    return (1.0, 0.0) if l else (0.0, 1.0)


def _lanes(g: _Graph, items: list, base: str) -> list[str]:
    """Clips (start sample, end sample, label) laid end to end on as few lanes as possible, with exact
    silences between them (concat). Each lane is processed once over its length: per-clip delays made the
    whole mix grow with clips × sequence length."""
    lanes: list = []                                   # [end sample, [segment labels]]
    for s0, s1, lab in sorted(items, key=lambda x: x[0]):
        ln = next((x for x in lanes if x[0] <= s0), None)
        if ln is None:
            ln = [0, []]
            lanes.append(ln)
        if s0 > ln[0]:
            ln[1].append(g.silence(s0 - ln[0]))
        ln[1].append(lab)
        ln[0] = s1
    out = []
    for j, (_, segs) in enumerate(lanes):
        name = f"{base}L{j}"
        if len(segs) == 1:
            g.filters.append(f"{segs[0]}anull[{name}]")
        else:
            g.filters.append(f"{''.join(segs)}concat=n={len(segs)}:v=0:a=1[{name}]")
        out.append(f"[{name}]")
    return out


def build_audio_mix_command(project: Project, out_wav: str, work_dir: str, start: float = 0.0,
                            end: float | None = None, loudnorm: float | None = None,
                            monitor_solo=None, sources: str = "auto", channels=2, *, audition=False) -> list[str]:
    """The FFmpeg command that renders the sequence's sound to a WAV. sources: "inputs" (one -i per file),
    "movie" (files opened inside the filter script) or "auto" (inputs unless the command line gets too
    long for Windows)."""
    if "surround" in project.settings:
        from .surround import mix
        return mix(project, out_wav, work_dir, start, end, loudnorm, monitor_solo, sources, channels)
    if channels == 6:
        raise ValueError("Enable Sequence > 5.1 Routing first.")
    if sources != "auto":
        return _audio_mix(project, out_wav, work_dir, start, end, loudnorm, monitor_solo, sources == "movie")
    cmd = _audio_mix(project, out_wav, work_dir, start, end, loudnorm, monitor_solo, False, audition)
    if len(subprocess.list2cmdline(cmd)) > CMDLINE_MAX:
        cmd = _audio_mix(project, out_wav, work_dir, start, end, loudnorm, monitor_solo, True, audition)
    return cmd


def _audio_mix(project, out_wav, work_dir, start, end, loudnorm, monitor_solo, movie, audition=False) -> list[str]:
    total = max(project.duration(), 0.1)
    end = total if end is None else end
    g = _Graph(movie)
    groups: dict[str, list[str]] = {"dialogue": [], "duck": [], "other": []}
    duck_amount = 0.0
    buses: dict = {}       # tracks with an effect rack / automation: their clips are summed first
    PAN = lambda p_: f"pan=stereo|c0={_n(min(1, 1 - p_))}*c0|c1={_n(min(1, 1 + p_))}*c1"

    def group_of(c):
        if c.role == "dialogue":
            return "dialogue"
        return "duck" if c.role == "music" and c.duck else "other"

    clips = audible_clips(project)
    pans = {}
    if hasattr(project, "_pair"):
        from .surround import selection
        pans = selection(project, clips)
        clips = [c for c in clips if id(c) in pans]
    # Render each child once through its own master bus before applying the parent's trim and rack.
    nested = {}
    resolved = []
    for c in clips:
        if c.kind == "audio" and c.seq_ref:
            key = (c.seq_ref, c.id if c.follow_track else "")
            if key not in nested:
                sub = project.nest_project(c)
                if sub is None or not audible_clips(sub):
                    nested[key] = None
                else:
                    wav = os.path.join(work_dir, f"nested_{os.getpid()}_{next(_script_no)}.wav")
                    cmd = build_audio_mix_command(sub, wav, work_dir)
                    cmd[cmd.index("pcm_s16le")] = "pcm_f32le"
                    result = run(cmd)
                    if result.returncode:
                        raise RuntimeError(result.stderr.decode("utf8", "replace")[-800:])
                    nested[key] = wav
            if not nested[key]:
                continue
            route = pans.get(id(c))
            c = copy.copy(c)
            pans[id(c)] = route
            c.path = nested[key]
        resolved.append(c)
    clips = resolved
    plan = audio_fade_plan(project, clips)
    if audition and not any(c.duck or c.seq_ref or c.audio_fx or sound.clip_filters(c)
                            or sound.track_filters(getattr(c, "_tr", None) or project.track(c.track_id))
                            for c in clips):
        # Keep transition handles. Only trim the input directly for plain clips
        # with no local automation or stateful processing. Bus times stay absolute.
        window = []
        for c in clips:
            pl = plan[id(c)]
            if c.end + pl["post"] <= start or c.start - pl["pre"] >= end:
                continue
            if (not c.reverse and c.speed == 1 and not c.keyframes and not pl["pre"]
                    and not pl["post"] and not pl["fin"] and not pl["fout"]
                    and not getattr(project.media.get(c.path), "native_fps", 0)):
                c = copy.copy(c)
                plan[id(c)] = pl
                left, right = max(start, c.start), min(end, c.end)
                c.in_point += left-c.start
                c.start, c.duration = left, right-left
            window.append(c)
        clips = window
        # Do not synthesize minutes of silence before a late audition.
        # Absolute bus automation still needs its original time base.
        if start > 0 and not project.mix_keys and not any(
                sound.track_auto(tr, key) for tr in project.tracks_of("audio") for key in ("volume", "pan")
        ) and all(c.start >= start and not any(plan[id(c)].values()) for c in clips):
            for i, original in enumerate(clips):
                clipped = copy.copy(original)
                clipped.start -= start
                plan[id(clipped)] = plan[id(original)]
                clips[i] = clipped
            start, end = 0., end-start
    # a file used by several clips is opened once and split: ffmpeg can stall when the same file is opened
    # twice with different input seeks and both streams meet in one amix
    spans: dict = {}
    def src_range(c):
        pl = plan[id(c)]
        m = project.media.get(c.path)
        ratio = m.fps / m.native_fps if m and m.native_fps else 1.
        return ((c.in_point - pl["pre"] * c.speed) * ratio,
                (c.source_duration + (pl["pre"] + pl["post"]) * c.speed) * ratio)
    for c in clips:
        k = (_src_key(c.path), int(c.stream))
        s_in, s_len = src_range(c)
        lo, hi, n = spans.get(k, (s_in, s_in + s_len, 0))
        spans[k] = (min(lo, s_in), max(hi, s_in + s_len), n + 1)
    shared: dict = {}      # key -> [base, labels, next]

    for i, c in enumerate(clips):
        tr = getattr(c, "_tr", None) or project.track(c.track_id)
        k = (_src_key(c.path), int(c.stream))
        pl = plan[id(c)]
        s_in, s_len = src_range(c)
        t0 = c.start - pl["pre"]                 # sequence time of the chain's first sample
        lo, hi, uses = spans[k]
        if uses > 1:
            if k not in shared:
                sl = g.source(("src",) + k, c.path, lo, hi - lo, k[1])
                labs = [f"s{len(shared)}_{j}" for j in range(uses)]
                g.filters.append(f"{sl}asplit={uses}" + "".join(f"[{x}]" for x in labs))
                shared[k] = [lo, labs, 0]
            base, labs, nxt = shared[k]
            shared[k][2] += 1
            src = f"[{labs[nxt]}]"
            ch = [f"atrim=start={_n(s_in - base)}:duration={_n(s_len)}"]
        else:
            src = g.source((c.id, s_in, s_len), c.path, s_in, s_len, int(c.stream))
            ch = []
        ch += ["asetpts=PTS-STARTPTS"] + (["areverse"] if getattr(c, "reverse", False) else [])
        if pans.get(id(c)):
            ch.append(pans[id(c)])
        if abs(c.speed - 1) < 1e-6 or getattr(c, "keep_pitch", True):
            ch += [*atempo_chain(c.speed), "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"]
        else:       # Maintain Audio Pitch off: played faster / slower like tape (pitch follows the speed)
            ch += ["aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
                   f"asetrate={_n(48000 * c.speed)}", "aresample=48000"]
        media = project.media.get(c.path)
        if media:
            if media.native_fps:
                ch.extend(atempo_chain(media.fps / media.native_fps))
            pan = {"Mono": "0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1", "Left Only": "c0|c1=c0",
                   "Right Only": "c1|c1=c1", "Swap Left/Right": "c1|c1=c0"}.get(media.channels_mode)
            if pan and not pans.get(id(c)):
                ch.append("pan=stereo|c0=" + pan)
        if c.audio_fx:
            ch.extend(sound.track_filters(Track("audio", "", effects=c.audio_fx)))
        ch += sound.clip_filters(c)          # Essential Sound: repair, clarity, reverb
        bus = bool(tr.sends or tr.output_bus or tr.send_db > -96 or sound.track_filters(tr) or sound.track_auto(tr, "volume") or sound.track_auto(tr, "pan"))
        gain = (1.0 if bus else tr.volume) * 10 ** (getattr(c, "gain", 0.0) / 20)     # + Clip > Audio Gain
        if c.animated("volume"):
            # short frames: the expression is evaluated once per frame (default frames step audibly late)
            ch.append(SMALL_FRAMES)
            vk = [[k_[0] + pl["pre"]] + list(k_[1:]) for k_ in _dense_keys(c.keyframes["volume"])]
            ch.append(f"volume='{_keyframe_expr(vk, gain)}':eval=frame")
        elif abs(c.volume * gain - 1) > 1e-3:
            ch.append(f"volume={_n(c.volume * gain)}")
        # clip panner, then track panner (in series, like the live mix and Premiere)
        if c.animated("pan"):
            pk = [[k[0] + pl["pre"], *k[1:]] for k in _dense_keys(c.keyframes["pan"])]
            pan_expr = _keyframe_expr(pk, 1.)
            ch.append(f"aeval='val(0)*clip(1-({pan_expr}),0,1)|val(1)*clip(1+({pan_expr}),0,1)':c=stereo")
        elif abs(c.pan) > 1e-3:
            ch.append(PAN(max(-1.0, min(1.0, c.pan))))
        if not bus and abs(tr.pan) > 1e-3:
            ch.append(PAN(max(-1.0, min(1.0, tr.pan))))
        if pl["fin"] is not None:
            ch += _fade_filters("in", pl["fin"][0] - t0, pl["fin"][1], pl["fin"][2])
        if pl["fout"] is not None:
            ch += _fade_filters("out", pl["fout"][0] - t0, pl["fout"][1], pl["fout"][2])
        # exactly the clip's samples in sequence time (cut, or padded when the source runs short), so the
        # lanes below line every clip up to the sample; a crossfade adds the sound past the edit points
        s0 = int(round(t0 * SR))
        s1 = max(s0 + 1, int(round((c.end + pl["post"]) * SR)))
        ch += [f"atrim=end_sample={s1 - s0}", f"apad=whole_len={s1 - s0}", AFMT]
        lab = f"a{i}"
        g.filters.append(f"{src}{_chain(g, ch, lab)}[{lab}]")
        grp = group_of(c)
        if c.role == "music" and c.duck:
            duck_amount = max(duck_amount, c.duck_amount)
        if bus:
            key = id(tr) if getattr(c, "_tr", None) is not None else tr.id
            buses.setdefault(key, (tr, {}))[1].setdefault(grp, []).append((s0, s1, f"[{lab}]"))
        else:
            groups[grp].append((s0, s1, f"[{lab}]"))
    for grp in groups:
        groups[grp] = _lanes(g, groups[grp], grp[:2])
    for bi, (tr, by_group) in enumerate(buses.values()):
        for grp in by_group:
            by_group[grp] = _lanes(g, by_group[grp], f"b{bi}{grp[:2]}")

    from . import routing
    matrices = routing.returns(project.submixes, project.submix_db)
    # track buses: the rack, the fader (automation) and the panner run once on the sum of the track's clips
    # (per role group, so ducking still knows dialogue from music); t is sequence time here
    for bi, (tr, by_group) in enumerate(buses.values()):
        auto_v, auto_p = sound.track_auto(tr, "volume"), sound.track_auto(tr, "pan")
        for grp, labs in by_group.items():
            blab = f"b{bi}{grp[:2]}"
            _mix(g, labs, blab + "in")
            ch = list(sound.track_filters(tr, blab))
            pre, post = routing.routes(tr, matrices)
            if pre.any():
                rack = _chain(g, ch or ["anull"], blab)
                g.filters.append(f"[{blab}in]{rack},asplit=2[{blab}pre][{blab}fader]")
                g.filters.append(f"[{blab}pre]{routing.filter_for(pre)}[{blab}aux]")
                groups[grp].append(f"[{blab}aux]")
                ch = []
            source = blab + ("fader" if pre.any() else "in")
            if auto_v:
                ch += [SMALL_FRAMES, f"volume='{_keyframe_expr(auto_v, 1.0)}':eval=frame"]
            elif abs(tr.volume - 1) > 1e-3:
                ch.append(f"volume={_n(tr.volume)}")
            if not auto_p and abs(tr.pan) > 1e-3:
                ch.append(PAN(max(-1.0, min(1.0, tr.pan))))
            if auto_p:  # pan automation: one gain curve per channel
                P = _keyframe_expr(auto_p, 1.0)
                g.filters.append(f"[{source}]{_chain(g, ch + [SMALL_FRAMES], blab)},channelsplit=channel_layout=stereo"
                                 f"[{blab}l][{blab}r]")
                g.filters.append(f"[{blab}l]volume='min(1,1-({P}))':eval=frame[{blab}l2]")
                g.filters.append(f"[{blab}r]volume='min(1,1+({P}))':eval=frame[{blab}r2]")
                g.filters.append(f"[{blab}l2][{blab}r2]join=inputs=2:channel_layout=stereo[{blab}]")
            else:
                g.filters.append(f"[{source}]{_chain(g, ch or ['anull'], blab)}[{blab}]")
            g.filters.append(f"[{blab}]{routing.filter_for(post)}[{blab}out]")
            groups[grp].append(f"[{blab}out]")

    finals = []
    if groups["duck"] and groups["dialogue"]:
        _mix(g, groups["dialogue"], "dlg")
        _mix(g, groups["duck"], "mus")
        g.filters.append("[dlg]asplit=2[dlg1][dlgsc]")
        ratio = 2 + 18 * duck_amount
        g.filters.append(f"[mus][dlgsc]sidechaincompress=threshold=0.015:ratio={_n(ratio)}:attack=40:release=700[musd]")
        finals += ["[dlg1]", "[musd]"]
    else:
        finals += groups["dialogue"] + groups["duck"]
    finals += groups["other"]

    # a silent bed sets the length: apad after amix can stall ffmpeg when one source feeds several
    # branches (split / delay), so the mix is never padded afterwards
    # The four-decimal filter formatter can shift either range edge by two samples.
    first, last = round(start * SR), round(end * SR)
    tail = f"atrim=start_sample={first}:end_sample={last},asetpts=PTS-STARTPTS"
    mk = getattr(project, "mix_keys", None)
    if mk:      # Mix row volume keyframes (dB, sequence time: before the trim), linear in dB like LiveMix
        e = _keyframe_expr(mk, 1.0)
        tail = (f"{SMALL_FRAMES},volume='if(lte({e},{_n(MIX_MIN_DB + 1e-6)}),0,pow(10,({e})/20))'"
                f":eval=frame,{tail}")
    mv = getattr(project, "master_volume", 0.0)
    if abs(mv) > 1e-3:                       # the sequence's Mix track
        tail += f",volume={_n(db_gain(mv))}"
    gl, gr = monitor_gains(monitor_solo)     # preview only: the audio meter's S buttons
    if (gl, gr) != (1.0, 1.0):
        tail += f",pan=stereo|c0={_n(gl)}*c0|c1={_n(gr)}*c1"
    if loudnorm is not None:
        tail += f",loudnorm=I={_n(loudnorm)}:TP=-1.5:LRA=11,aresample=48000"
    if g.movie:
        g.filters.append(f"{g.silence(n_samples=last)}anull[bed]")
    else:
        idx = g.add("__silence", ["-f", "lavfi", "-t", f"{last / SR:.9f}", "-i", "anullsrc=r=48000:cl=stereo"])
        g.filters.append(f"[{idx}:a]{AFMT}[bed]")
    _mix(g, finals + ["[bed]"], "mixed")
    g.filters.append(f"[mixed]{tail}[aout]")

    if hasattr(project, "_pair"):
        return g.filters
    # a name of its own per command (id() of a freed graph comes back: one command overwrote another's script)
    script = os.path.join(work_dir, f"audio_graph_{os.getpid()}_{next(_script_no)}.txt")
    with open(script, "w", encoding="utf-8") as f:
        f.write(";\n".join(g.filters))
    fc = ["-/filter_complex", script] if ffmpeg_major() >= 7 else ["-filter_complex_script", script]
    return [FFMPEG, "-y", "-hide_banner", "-v", "error"] + g.input_args() + fc + \
           ["-map", "[aout]", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", out_wav]


def measure_loudness(wav: str) -> float | None:
    r = run([FFMPEG, "-hide_banner", "-nostats", "-i", wav, "-af", "ebur128=framelog=quiet", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    m = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", txt)
    return float(m[-1]) if m else None


# ------------------------------------------------------------------ mã hóa
FORMATS = {
    "mp4_h264": ("MP4 – H.264 (YouTube, Facebook)", ".mp4"),
    "mp4_hevc": ("MP4 – H.265/HEVC (smaller)", ".mp4"),
    "mov_prores": ("MOV – Apple ProRes 422 HQ", ".mov"),
    "gif": ("Animated GIF", ".gif"),
    "mp3": ("Audio only – MP3", ".mp3"),
    "wav": ("Audio only – WAV", ".wav"),
}


last_video_encoder = ("Unknown", "")
_ENCODERS: list[str] | None = None
HW_ENCODERS = ("h264_nvenc", "hevc_nvenc", "h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf")


LINUX = sys.platform.startswith("linux")
if LINUX:
    HW_ENCODERS = ("h264_nvenc", "hevc_nvenc", "h264_vaapi", "hevc_vaapi", "h264_qsv", "hevc_qsv")
_encoder_lock = threading.Lock()


def available_encoders() -> list[str]:
    with _encoder_lock:
        return _probe_encoders()


def _probe_encoders() -> list[str]:
    """Hardware encoders that really work on this computer. FFmpeg lists NVENC / QSV / AMF whenever it was
    built with them, even without that GPU (they then fail on the first frame), so each one encodes a
    small test frame (in parallel, once per run)."""
    global _ENCODERS
    if _ENCODERS is not None:
        return list(_ENCODERS)
    try:
        txt = run([FFMPEG, "-hide_banner", "-encoders"], timeout=5).stdout.decode("utf-8", "ignore")
    except Exception:
        txt = ""
    listed = [e for e in HW_ENCODERS if re.search(rf"\b{e}\b", txt)]

    def works(enc):
        source = ["-f", "lavfi", "-i", "color=c=gray:s=256x256:r=30:d=0.2", "-frames:v", "3"]
        if enc.endswith("_vaapi"):
            from . import linux_gpu
            return linux_gpu.encoder_works(enc, source)
        r = run([FFMPEG, "-v", "error", *source, "-pix_fmt", "yuv420p", "-c:v", enc,
                 "-f", "null", "-"], timeout=5 if LINUX else 20)
        return r.returncode == 0
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, len(listed))) as ex:
        ok = list(ex.map(lambda e: (e, _safe(works, e)), listed))
    _ENCODERS = [e for e, good in ok if good]
    return list(_ENCODERS)


def _safe(fn, *a) -> bool:
    try:
        return bool(fn(*a))
    except Exception:
        return False


def rate_arg(r: float) -> str:
    """An exact frame rate for FFmpeg: 29.97 -> 30000/1001 (NTSC rates), else the number."""
    for whole in (24, 30, 60, 120):
        if abs(r - whole * 1000 / 1001) < 0.005:
            return f"{whole * 1000}/1001"
    return _n(r)


def hw_quality_args(enc: str, crf: int) -> list[str]:
    """Constant-quality settings for a hardware encoder that match libx264's CRF roughly (measured with
    QSV: global_quality crf + 1 gives the size and SSIM of x264 medium at that CRF)."""
    if enc.endswith("_vaapi"):
        return ["-qp", str(crf)]
    if enc.endswith("_qsv"):
        return ["-global_quality", str(crf + 1), "-look_ahead", "0"]
    if enc.endswith("_nvenc"):
        return ["-rc", "vbr", "-cq", str(crf + 2), "-b:v", "0", "-preset", "p5"]
    if enc.endswith("_amf"):
        return ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf + 2), "-quality", "quality"]
    return ["-b:v", f"{max(4, 44 - crf)}M"]


# rough bits per pixel per frame at each quality (H.264 CRF; HEVC needs ~60 %), for Estimated File Size
_BPP = {16: 0.20, 19: 0.12, 23: 0.065, 28: 0.03}


def estimate_size(fmt: str, W: int, H: int, fps: float, dur: float, crf: int = 19, abitrate: int = 320) -> int:
    """Estimated output size in bytes (a guess for constant-quality video: it depends on the picture)."""
    audio = abitrate * 1000 / 8 * dur
    if fmt == "wav":
        return int(48000 * 2 * 2 * dur)
    if fmt == "mp3":
        return int(320000 / 8 * dur)
    if fmt == "gif":
        gw = min(W, 640)
        return int(gw * gw * H / max(1, W) * 15 * dur * 0.15 / 8)
    if fmt == "mov_prores":
        return int(W * H * fps * dur * 3.5 / 8 + (48000 * 2 * 2 * dur if abitrate else 0))
    bpp = _BPP.get(crf) or 0.12
    if fmt == "mp4_hevc":
        bpp *= 0.6
    return int(W * H * fps * dur * bpp / 8 + audio)


def input_pix_fmt(fmt: str) -> str:
    """What the export writes to the encoder: H.264 / HEVC get YUV 4:2:0 made by OpenCV (0.8 ms a 1080p frame on
    all cores, the same BT.601 numbers as FFmpeg's single-threaded conversion it replaces); ProRes (4:2:2
    10 bit) and GIF (palette) get the BGRA picture."""
    return "yuv420p" if fmt in ("mp4_h264", "mp4_hevc") else "bgra"


def frame_bytes(arr, pix_fmt: str):
    """A rendered BGRA frame (numpy view of the canvas) as the bytes the encoder reads."""
    if pix_fmt == "yuv420p":
        import cv2
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2YUV_I420).data
    return arr.data if arr.flags.c_contiguous else arr.tobytes()


def bitrate_args(enc: str, mode: str, target: float, peak: float) -> list[str]:
    """Bitrate Settings of the Export Settings dialog: "cbr", "vbr1" or "vbr2" (the passes are separate
    commands), target / maximum in Mbps, for libx264 / libx265 and the hardware encoders."""
    t = max(0.05, float(target))
    m = t if mode == "cbr" else max(t, float(peak))
    rate = ["-b:v", f"{_n(t)}M", "-maxrate", f"{_n(m)}M", "-bufsize", f"{_n(m * 2)}M"]
    if mode == "cbr":
        rate[-1] = f"{_n(t)}M"
        if enc == "libx264":
            return rate + ["-minrate", f"{_n(t)}M", "-x264-params", "nal-hrd=cbr"]
        if enc.endswith("_nvenc"):
            return ["-rc", "cbr"] + rate
        if enc.endswith("_amf"):
            return ["-rc", "cbr"] + rate
        return rate + (["-minrate", f"{_n(t)}M"] if enc.endswith("_qsv") else [])
    if enc.endswith("_nvenc"):
        return ["-rc", "vbr"] + rate
    if enc.endswith("_amf"):
        return ["-rc", "vbr_peak"] + rate
    return rate


def encode_command(fmt: str, W: int, H: int, fps: float, out: str, wav: str, crf: int = 19,
                   preset: str = "medium", hw: str = "", abitrate: int = 320, arate: int = 48000,
                   opts: dict | None = None) -> list[str]:
    """opts (Export Settings): rate (mode, target, max), pass (1 or 2, log file), profile, level, keyint,
    channels, bits (PCM 16 / 24), prores (0 Proxy .. 4 4444), metadata, vf (video filters), video (False:
    audio only in the video container)."""
    o = opts or {}
    ac = ["-ac", str(int(o["channels"]))] if o.get("channels") else []
    meta = [x for k, v in (o.get("metadata") or {}).items() if v for x in ("-metadata", f"{k}={v}")]
    pcm = "pcm_s24le" if int(o.get("bits", 16)) == 24 else "pcm_s16le"
    if fmt in ("mp3", "wav") or (o.get("video") is False and fmt in ("mp4_h264", "mp4_hevc", "mov_prores")):
        if fmt == "mp3":
            codec = ["-c:a", "libmp3lame", "-b:a", f"{int(abitrate) if opts else 320}k"]
        elif fmt in ("wav", "mov_prores"):
            codec = ["-c:a", pcm]
        else:
            codec = ["-c:a", "aac", "-b:a", f"{int(abitrate)}k"]
        return [FFMPEG, "-y", "-hide_banner", "-v", "error", "-i", wav, "-vn", *codec, "-ar", str(int(arate)),
                *ac, *meta, out]
    base = [FFMPEG, "-y", "-hide_banner", "-v", "error", "-f", "rawvideo", "-pix_fmt", o.get("input_pixels") or input_pix_fmt(fmt),
            "-s", f"{W}x{H}", "-r", rate_arg(float(fps)), "-i", "-"]
    vf = list(o.get("vf") or [])
    if fmt == "gif":
        gw = min(W, 640)
        chain = ",".join(vf + [f"fps=15,scale={gw}:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse"])
        return base + ["-vf", chain, "-an", *meta, out]
    pixels = ["-pix_fmt", "yuv420p"]
    if hw and hw.endswith("_vaapi"):
        from . import linux_gpu
        if not LINUX or fmt not in ("mp4_h264", "mp4_hevc") or o.get("pass"):
            raise ValueError("VA-API requires single-pass H.264 or HEVC on Linux")
        base[1:1] = ["-vaapi_device", linux_gpu.encoder_device(hw)]
        vf.append(linux_gpu.UPLOAD)
        pixels = []
    filt = ["-vf", ",".join(vf)] if vf else []
    two = o.get("pass")
    if two and two[0] == 1:
        wav = ""                          # the analysis pass reads only the picture
    # wav "" = video only (Export Audio off): no audio stream at all
    base += ["-i", wav, "-map", "0:v", "-map", "1:a"] if wav else ["-map", "0:v"]
    if fmt == "mov_prores":
        prof = int(o.get("prores", 3))
        a = ["-c:a", pcm, "-ar", str(int(arate)), *ac, "-shortest"] if wav else ["-an"]
        pix = "yuva444p10le" if prof == 4 else "yuv422p10le"
        return base + filt + ["-c:v", "prores_ks", "-profile:v", str(prof), "-pix_fmt", pix, *a, *meta, out]
    hevc = fmt == "mp4_hevc"
    rate = o.get("rate")
    enc = hw or ("libx265" if hevc else "libx264")
    if rate:
        v = ["-c:v", enc] + ([] if hw else ["-preset", preset]) + bitrate_args(enc, *rate)
    elif hw:
        v = ["-c:v", hw, *hw_quality_args(hw, crf)]
    elif hevc:
        v = ["-c:v", "libx265", "-preset", preset, "-crf", str(crf + 4)]
    else:
        v = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    # At thumbnail sizes the frame queue can be larger than the work per
    # picture. Replayed 320x180 YUV produced different x264 packets on auto
    # threads after retry. Keep HD, hardware and other codecs independent.
    if enc == "libx264" and W*H <= 320*240:
        v += ["-threads:v", "1"]
    if o.get("profile"):
        v += ["-profile:v", str(o["profile"]).lower()]
    if o.get("level") and not hw:
        v += ["-level:v", str(o["level"])]
    if o.get("keyint"):
        v += ["-g", str(int(o["keyint"]))]
    if two:
        n, log = two
        if enc == "libx265":
            v += ["-x265-params", f"pass={n}:stats={log.replace(chr(92), '/').replace(':', chr(92) + ':')}"]
        else:
            v += ["-pass", str(n), "-passlogfile", log]
        if n == 1:
            return base + filt + v + ["-pix_fmt", "yuv420p", "-an", "-f", "null", "-"]
    if hevc:
        v += ["-tag:v", "hvc1"]
    a = ["-c:a", "aac", "-b:a", f"{int(abitrate)}k", "-ar", str(int(arate)), *ac] if wav else ["-an"]
    # A range-trimmed mix can end inside the final scheduled frame. Let both
    # finite inputs reach EOF, otherwise -shortest may drop that picture.
    bounded = fmt == "mp4_h264" and o.get("bounded_mix")
    return (base + filt + v + pixels + [*a, *meta, "-movflags", "+faststart"]
            + (["-shortest"] if wav and not bounded else []) + [out])
