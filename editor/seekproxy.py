"""Seek proxies: small, short-GOP copies of hard-to-seek videos, used only while the user scrubs.

A far seek in the original decodes from the previous keyframe: a camera file with a long GOP, 4K or HEVC takes
100-350 ms per jump on the dev laptop. The proxy (H.264, preview width 960 px, keyframe every 8 frames, no B-frames)
seeks in 10-17 ms. The Program monitor uses it while frames are requested in quick succession (dragging the
playhead) and draws the frame from the original once the scrubbing stops, so paused frames keep full quality.

Proxies live in a cache folder in the temp directory, keyed by the file's path, size and time, so they are shared
by projects and survive restarts; `prune` keeps the folder under `CACHE_LIMIT`.
Switch: settings "seek_proxies" (default on) / env ASTROCUT_SEEK_PROXY=0.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import threading

from . import ffmpeg_utils as fu

CACHE_DIR = os.environ.get("ASTROCUT_SEEK_CACHE") or os.path.join(tempfile.gettempdir(), "astrocut_seek")
CACHE_LIMIT = 8 << 30           # bytes kept in the cache folder (oldest used go first)
HARD_CODECS = ("hevc", "av1", "vp9")
MAX_GOP_S = 2.0                 # a keyframe interval above this makes far seeks slow
BIG_PIXELS = 1920 * 1088        # above 1080p every seek decodes big frames
_procs: set = set()             # FFmpeg processes making proxies now (stop_all kills them when the app closes)
_lock = threading.Lock()


def enabled() -> bool:
    env = os.environ.get("ASTROCUT_SEEK_PROXY")
    if env is not None:
        return env not in ("0", "false", "off")
    try:
        from .recent import settings
        return str(settings().value("seek_proxies", "true")).lower() not in ("false", "0")
    except Exception:
        return True


def set_enabled(on: bool):
    from .recent import settings
    settings().setValue("seek_proxies", bool(on))


def path_for(src: str) -> str | None:
    """Where the seek proxy of `src` is (or will be) kept; None when the file cannot be read."""
    try:
        st = os.stat(src)
    except OSError:
        return None
    key = f"cavlc-1|{os.path.abspath(src).lower()}|{st.st_size}|{int(st.st_mtime)}"
    return os.path.join(CACHE_DIR, hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".mp4")


def existing(src: str) -> str | None:
    p = path_for(src)
    if p and os.path.isfile(p) and os.path.getsize(p) > 0:
        try:
            os.utime(p)         # used: kept longest by prune
        except OSError:
            pass
        return p
    return None


def keyframe_interval(path: str, seconds: float = 12.0) -> float:
    """The longest gap between keyframes in the first `seconds` of the video (the whole span when only one
    keyframe is there), in seconds; 0 when unknown."""
    r = fu.run([fu.FFPROBE, "-v", "error", "-select_streams", "v:0", "-read_intervals", f"%+{seconds:g}",
                "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", path])
    keys, last = [], 0.0
    for line in r.stdout.decode("ascii", "ignore").splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        try:
            t = float(parts[0])
        except ValueError:
            continue
        last = max(last, t)
        if "K" in parts[1]:
            keys.append(t)
    if not keys:
        return 0.0
    keys.sort()
    gaps = [b - a for a, b in zip(keys, keys[1:])] + [last - keys[-1]]
    return max(gaps)


def needed(m) -> bool:
    """Is seeking in this media slow enough to make a seek proxy?"""
    if getattr(m, "kind", "") != "video" or not getattr(m, "path", "") or m.path.startswith("syn:"):
        return False
    if (m.vcodec or "").lower() in HARD_CODECS or m.width * m.height > BIG_PIXELS:
        return True
    return keyframe_interval(m.path) > MAX_GOP_S


def command(src: str, out: str) -> list[str]:
    return [fu.FFMPEG, "-y", "-v", "error", "-nostdin", "-threads", "4", "-i", src, "-map", "0:v:0", "-an", "-sn",
            "-vf", "scale='min(960,iw)':-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            # CAVLC and a single reference reduce decode work during repeated random seeks.
            "-coder", "0", "-refs", "1", "-g", "8", "-bf", "0", "-pix_fmt", "yuv420p", out]


def make(src: str) -> str | None:
    """Make the seek proxy of `src` (blocking; run it on a worker thread). Returns its path, or None."""
    out = path_for(src)
    if out is None:
        return None
    if os.path.isfile(out) and os.path.getsize(out) > 0:
        return out
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = out[:-4] + ".part.mp4"
    flags = fu.NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)   # never slows the editing
    proc = None
    try:
        proc = subprocess.Popen(command(src, tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, creationflags=flags)
        with _lock:
            _procs.add(proc)
        rc = proc.wait()
        if rc != 0 or not os.path.isfile(tmp):
            return None
        os.replace(tmp, out)
        return out
    except OSError:
        return None
    finally:
        if proc is not None:
            with _lock:
                _procs.discard(proc)
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def stop_all():
    """Kill the proxy jobs running now (the window is closing; their part files are removed by `make`)."""
    with _lock:
        procs = list(_procs)
    for p in procs:
        try:
            p.kill()
        except OSError:
            pass
    for p in procs:
        try:
            p.wait(2)
        except Exception:
            pass


def prune(limit: int = CACHE_LIMIT) -> int:
    """Delete the least recently used proxies until the folder holds at most `limit` bytes. Returns how many."""
    try:
        files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(".mp4")]
    except OSError:
        return 0
    info = []
    for f in files:
        try:
            st = os.stat(f)
            info.append((st.st_mtime, st.st_size, f))
        except OSError:
            pass
    total = sum(s for _, s, _ in info)
    n = 0
    for _, size, f in sorted(info):
        if total <= limit:
            break
        try:
            os.remove(f)
            total -= size
            n += 1
        except OSError:
            pass
    return n
