"""Export Settings model in the manner of the Premiere Pro 2021 dialog: formats, presets, the picture placed
into the output frame (crop + Source Scaling), export effects (overlays, LUT), caption cues clipped to the
range and safe output files. No widgets: the dialog (panels/export_dialog.py) and the job use it."""
from __future__ import annotations

import json
import math
import os
import uuid
from pathlib import Path

import cv2
import numpy as np

FORMAT_ORDER = ["gif", "mp4_h264", "mp4_hevc", "mp3", "mov_prores", "wav"]
FORMAT_NAMES = {"gif": "Animated GIF", "mp4_h264": "H.264", "mp4_hevc": "HEVC (H.265)", "mp3": "MP3",
                "mov_prores": "QuickTime", "wav": "Waveform Audio"}
VIDEO_FORMATS = ("gif", "mp4_h264", "mp4_hevc", "mov_prores")
BITRATE_FORMATS = ("mp4_h264", "mp4_hevc")
AUDIO_ONLY = ("mp3", "wav")
PRORES = ["Apple ProRes 422 Proxy", "Apple ProRes 422 LT", "Apple ProRes 422", "Apple ProRes 422 HQ",
          "Apple ProRes 4444"]
SCALING = [("fit", "Scale To Fit"), ("fill", "Scale To Fill"), ("stretch", "Stretch To Fill"),
           ("borders", "Scale To Fit Black Borders"), ("match", "Change Output Size To Match Source")]
INTERP = [("sampling", "Frame Sampling"), ("blending", "Frame Blending"), ("optical", "Optical Flow")]
POSITIONS = ["Top Left", "Top Center", "Top Right", "Center Left", "Center", "Center Right",
             "Bottom Left", "Bottom Center", "Bottom Right"]
LOUDNESS = [("ITU BS.1770-3", None), ("EBU R128", -23.0), ("ATSC A/85", -24.0), ("OP-59", -24.0),
            ("ARIB TR-B32", -24.0)]
BITRATE_MODES = [("cbr", "CBR"), ("vbr1", "VBR, 1 pass"), ("vbr2", "VBR, 2 pass")]
H264_PROFILES = ["Baseline", "Main", "High"]
H264_LEVELS = ["3.1", "4.0", "4.1", "4.2", "5.0", "5.1", "5.2"]
CAPTIONS = [("none", "None"), ("sidecar", "Create Sidecar File"), ("burn", "Burn Captions Into Video")]


# ------------------------------------------------------------------ presets
def builtin_presets(fmt: str) -> list[tuple[str, dict]]:
    """Presets shipped with each format. size None = the sequence's; rate (mode, target Mbps, max Mbps);
    "adaptive" = the target follows the frame size and rate."""
    if fmt in BITRATE_FORMATS:
        hevc = fmt == "mp4_hevc"
        k = 0.6 if hevc else 1.0
        rows = [("Match Source - High bitrate", None, ("vbr1", 10 * k, 12 * k)),
                ("Match Source - Medium bitrate", None, ("vbr1", 5 * k, 6 * k)),
                ("Match Source - Adaptive High Bitrate", None, ("vbr1", "adaptive", "adaptive")),
                ("High Quality 1080p HD", (1920, 1080), ("vbr1", 20 * k, 24 * k)),
                ("High Quality 2160p 4K", (3840, 2160), ("vbr1", 40 * k, 48 * k)),
                ("High Quality 720p HD", (1280, 720), ("vbr1", 10 * k, 12 * k)),
                ("YouTube 1080p Full HD", (1920, 1080), ("vbr1", 16 * k, 16 * k)),
                ("YouTube 2160p 4K Ultra HD", (3840, 2160), ("vbr1", 40 * k, 40 * k)),
                ("YouTube 720p HD", (1280, 720), ("vbr1", 8 * k, 8 * k)),
                ("Vertical 1080×1920", (1080, 1920), ("vbr1", 16 * k, 16 * k)),
                ("Square 1080×1080", (1080, 1080), ("vbr1", 12 * k, 12 * k)),
                ("High Quality 2K QHD 1440p", (2560, 1440), ("vbr1", 28 * k, 34 * k)),
                ("High Quality DCI 2K 2048×1080", (2048, 1080), ("vbr1", 22 * k, 28 * k))]
        return [(n, {"size": s, "fps": None, "rate": r, "profile": "Main" if hevc else "High", "abitrate": 320})
                for n, s, r in rows]
    if fmt == "mov_prores":
        return [(PRORES[i], {"size": None, "fps": None, "prores": i}) for i in (3, 2, 1, 0, 4)]
    if fmt == "gif":
        return [("Animated GIF Match Source", {"size": None, "fps": None})]
    if fmt == "mp3":
        return [(f"MP3 {k}kbps" + (" High Quality" if k == 320 else ""), {"abitrate": k}) for k in (320, 256, 192, 128)]
    if fmt == "wav":
        return [("Waveform Audio 48kHz 16-bit", {"arate": 48000, "bits": 16}),
                ("Waveform Audio 48kHz 24-bit", {"arate": 48000, "bits": 24}),
                ("Waveform Audio 44.1kHz 16-bit", {"arate": 44100, "bits": 16})]
    return []


def adaptive_rate(W: int, H: int, fps: float) -> tuple[float, float]:
    """Target / maximum Mbps for "Adaptive High Bitrate": 10 Mbps at 1080p30, scaled by pixels per second."""
    t = 10.0 * (W * H * max(1.0, fps)) / (1920 * 1080 * 30)
    t = round(min(120.0, max(2.0, t)), 1)
    return t, round(t * 1.2, 1)


def load_user_presets(settings) -> list[dict]:
    if settings is None:
        return []
    try:
        data = json.loads(settings.value("export/presets", "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("name") and p.get("format") in FORMAT_NAMES]


def save_user_presets(settings, presets: list[dict]):
    if settings is not None:
        settings.setValue("export/presets", json.dumps(presets))


def read_preset_file(path: str) -> dict:
    """An exported or hand-written preset (.json): {"name", "format", "values"}. Raises ValueError."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("format") not in FORMAT_NAMES or not isinstance(data.get("values"), dict):
        raise ValueError("Not an export preset")
    data["name"] = str(data.get("name") or Path(path).stem)
    return data


# ------------------------------------------------------------------ size estimate
def estimate_bytes(st: dict, seconds: float) -> int:
    """Estimated File Size for bitrate presets (exact up to the container overhead)."""
    rate = st.get("rate")
    if not rate or st.get("format") not in BITRATE_FORMATS or st.get("video") is False:
        return 0
    v = float(rate[1]) * 1e6 if st.get("video", True) else 0.0
    a = st.get("abitrate", 320) * 1000 if st.get("audio", True) else 0
    return int((v + a) / 8 * seconds)


def size_text(n: int) -> str:
    if n >= 1 << 30:
        return f"{n / (1 << 30):.2f} GB"
    if n >= 1 << 20:
        return f"{n / (1 << 20):.0f} MB"
    return f"{max(1, n // 1024)} KB"


# ------------------------------------------------------------------ crop + Source Scaling
def placement(seq_w: int, seq_h: int, crop, W: int, H: int, mode: str):
    """Where the cropped source lands in a W×H output: (sx, sy, x, y, w, h). sx/sy: output pixels per
    sequence pixel; (x, y, w, h): the picture's rectangle in the output (can overflow with Scale To Fill)."""
    l, t, r, b = crop or (0, 0, 0, 0)
    cw, ch = max(2, seq_w - l - r), max(2, seq_h - t - b)
    if mode == "stretch":
        sx, sy = W / cw, H / ch
    else:
        s = (max(W / cw, H / ch) if mode == "fill" else min(W / cw, H / ch))
        if mode == "borders":
            s = min(1.0, s)
        sx = sy = s
    w, h = cw * sx, ch * sy
    return sx, sy, (W - w) / 2, (H - h) / 2, w, h


def direct(seq_w: int, seq_h: int, crop, W: int, H: int, mode: str) -> bool:
    """The renderer can draw straight into the output (no crop, same shape): the fast, exact path."""
    if any(crop or ()):
        return False
    if mode == "stretch":
        return True
    _, _, x, y, w, h = placement(seq_w, seq_h, crop, W, H, mode)
    return abs(x) < 0.5 and abs(y) < 0.5 and abs(w - W) < 1 and abs(h - H) < 1


def render_size(seq_w: int, seq_h: int, crop, W: int, H: int, mode: str, mrq: bool) -> tuple[int, int, float]:
    """Size to render the whole sequence frame at, and its scale. Use Maximum Render Quality: a smaller output
    is rendered at full size and scaled down with area averaging (sharper, no aliasing)."""
    sx, sy, *_ = placement(seq_w, seq_h, crop, W, H, mode)
    s = max(sx, sy)
    if mrq and s < 1:
        s = 1.0
    return max(2, int(round(seq_w * s))), max(2, int(round(seq_h * s))), s


def compose(frame: np.ndarray, seq_w: int, seq_h: int, crop, W: int, H: int, mode: str) -> np.ndarray:
    """frame: the whole sequence rendered (BGRA, any scale). Returns the W×H output picture (black bars)."""
    fh, fw = frame.shape[:2]
    k = fw / max(1, seq_w)
    l, t, r, b = crop or (0, 0, 0, 0)
    x0, y0 = int(round(l * k)), int(round(t * k))
    x1, y1 = max(x0 + 1, fw - int(round(r * k))), max(y0 + 1, fh - int(round(b * k)))
    region = frame[y0:y1, x0:x1]
    sx, sy, x, y, w, h = placement(seq_w, seq_h, crop, W, H, mode)
    tw, th = max(1, int(round(w))), max(1, int(round(h)))
    if region.shape[1] != tw or region.shape[0] != th:
        shrink = tw < region.shape[1] or th < region.shape[0]
        region = cv2.resize(region, (tw, th), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_CUBIC)
    out = np.zeros((H, W, frame.shape[2]), np.uint8)
    if frame.shape[2] == 4:
        out[:, :, 3] = 255
    ox, oy = int(round(x)), int(round(y))
    ax0, ay0 = max(0, ox), max(0, oy)
    ax1, ay1 = min(W, ox + tw), min(H, oy + th)
    if ax1 > ax0 and ay1 > ay0:
        out[ay0:ay1, ax0:ax1] = region[ay0 - oy:ay1 - oy, ax0 - ox:ax1 - ox]
    return out


# ------------------------------------------------------------------ export effects
def anchor(pos: str, box_w: float, box_h: float, W: int, H: int, dx: float, dy: float) -> tuple[float, float]:
    """Top-left corner of a box at one of the nine positions (5 % margin), moved by the Offset."""
    m = 0.05
    col = 0 if "Left" in pos else 2 if "Right" in pos else 1
    row = 0 if pos.startswith("Top") else 2 if pos.startswith("Bottom") else 1
    x = (W * m, (W - box_w) / 2, W * (1 - m) - box_w)[col]
    y = (H * m, (H - box_h) / 2, H * (1 - m) - box_h)[row]
    return x + dx, y + dy


def reference_track(fx):
    name, tc = fx.get("name") or {}, fx.get("timecode") or {}
    if name.get("on") and name.get("format") in ("file", "camera"):
        return name.get("track") or ""
    if tc.get("on") and tc.get("source") == "source":
        return tc.get("track") or ""
    return None


def source_labels(pr, renderer, track, t, visited=(), camera=""):
    """At a transition use the editorial cut, ignoring handles. Never expose source directories."""
    from . import multicam
    from .timecode import source_clock
    from dataclasses import replace

    if not pr or pr.seq_id in visited:
        return {}
    tracks = [tr for tr in pr.tracks_of("video") if not tr.hidden and (track is None or tr.id == track)]
    c = next((c for tr in tracks for c in pr.clips if c.track_id == tr.id and c.enabled
              and c.start <= t < c.end and c.kind in ("video", "image", "nest")), None)
    if c is None:
        return {}
    if c.kind == "nest":
        if c.camera:
            number = multicam.angle_number(pr, c)
            if not number:
                return {}
            tid = multicam.cameras(pr, c)[number - 1]
            camera = multicam.camera_name(pr, c, tid, number)
        return source_labels(renderer._nest(pr, c), renderer, None, c.src_time(t),
                             (*visited, pr.seq_id), camera)
    def basename(s):
        return s.replace("\\", "/").split("/")[-1]
    labels = {"file": basename(c.path), "camera": basename(c.angle_name or camera or "No Camera")}
    m = pr.media.get(c.path)
    labels["source"] = "No TC"
    if m and m.timecode and c.kind == "video":
        clock = source_clock(replace(m, fps=m.native_fps) if m.native_fps else m)
        try:
            clock.parse_label(m.timecode)
        except ValueError:
            return labels
        index = int(renderer.source_time(pr, c, t) * clock.fps + 1e-4)
        labels["source"] = clock.label(clock.start + index)
    return labels


def overlay_text(kind: str, ov: dict, ctx: dict, t: float) -> str:
    field = ov.get("format") if kind == "name" else ov.get("source")
    if field in ("file", "camera", "source"):
        base = ctx.get("labels", {}).get(field, "Gap")
    elif kind == "name":
        base = ctx.get("out_name", "") if ov.get("format") == "output" else ctx.get("seq_name", "")
    else:
        clock = ctx.get("clock")
        if clock is None:
            base = ""
        elif ov.get("source") == "generate":
            base = clock.label(clock.frame(max(0.0, t - ctx.get("start", 0.0))))
        else:
            base = clock.label(clock.start + clock.frame(t))
    return f"{ov.get('prefix', '')}{base}{ov.get('suffix', '')}"


def draw_effects(img, fx: dict, ctx: dict, t: float):
    """Image / Name / Timecode Overlay on a QImage (the output picture), like the dialog's Effects tab."""
    from PyQt6.QtCore import QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QPainter
    W, H = img.width(), img.height()
    jobs = [(k, fx[k]) for k in ("image", "name", "timecode") if (fx.get(k) or {}).get("on")]
    if not jobs:
        return
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    try:
        for kind, ov in jobs:
            p.setOpacity(max(0.0, min(1.0, ov.get("opacity", 100) / 100)))
            dx, dy = ov.get("offset", (0, 0))
            if kind == "image":
                pic = ctx.get("images", {}).get(ov.get("path", ""))
                if pic is None:
                    pic = QImage(ov.get("path", ""))
                    ctx.setdefault("images", {})[ov.get("path", "")] = pic
                if pic.isNull():
                    continue
                s = max(0.01, ov.get("size", 100) / 100) * H / 1080
                w, h = pic.width() * s, pic.height() * s
                x, y = anchor(ov.get("position", "Bottom Right"), w, h, W, H, dx * W / 1920, dy * H / 1080)
                p.drawImage(QRectF(x, y, w, h), pic)
                continue
            text = overlay_text(kind, ov, ctx, t)
            if not text:
                continue
            f = QFont("Arial")
            f.setPixelSize(max(6, int(H * ov.get("size", 5) / 100)))
            p.setFont(f)
            m = p.fontMetrics()
            pad = f.pixelSize() * 0.3
            w, h = m.horizontalAdvance(text) + pad * 2, m.height() + pad
            x, y = anchor(ov.get("position", "Bottom Center" if kind == "timecode" else "Top Left"), w, h, W, H,
                          dx * W / 1920, dy * H / 1080)
            p.fillRect(QRectF(x, y, w, h), QColor(0, 0, 0, 160))
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignCenter), text)
    finally:
        p.end()


def apply_lut(arr: np.ndarray, path: str, strength: float = 1.0) -> bool:
    """Lumetri Look/LUT export effect on a BGRA frame in place."""
    if not path or not os.path.isfile(path):
        return False
    arr[:, :, :3] = _cube(np.ascontiguousarray(arr[:, :, :3]), path, strength)
    return True


def _cube(bgr: np.ndarray, path: str, strength: float) -> np.ndarray:
    from .color import load_cube
    lut = load_cube(path)
    if lut is None:
        return bgr
    idx = (bgr.astype(np.uint16) * 63 + 127) // 255
    out = lut[idx[..., 0], idx[..., 1], idx[..., 2]]
    if strength < 0.999:
        out = (bgr.astype(np.float32) * (1 - strength) + out.astype(np.float32) * strength + 0.5).astype(np.uint8)
    return out


def limiter_filter(lim: dict) -> str:
    """Video Limiter as an FFmpeg filter on the encoded YUV: Signal Min/Max in % of the legal range."""
    lo = 16 + 219 * float(lim.get("min", 0)) / 100
    hi = 16 + 219 * float(lim.get("max", 100)) / 100
    lo, hi = int(round(min(lo, hi))), int(round(max(lo, hi)))
    how = lim.get("method", "Luma")
    y = f"clip(val\\,{lo}\\,{hi})" if how in ("Luma", "Luma and Chroma", "Smart Limit") else "val"
    c = "clip(val\\,16\\,240)" if how in ("Chroma", "Luma and Chroma", "Smart Limit") else "val"
    return f"lutyuv=y={y}:u={c}:v={c}"


# ------------------------------------------------------------------ captions
def caption_tracks(pr):
    return [(t.id, f"C{i} · {t.name}" + (" (hidden)" if t.hidden else ""))
            for i, t in enumerate(pr.tracks_of("caption"), 1)]


def caption_cues(pr, a: float, b: float, track_id=None) -> list[tuple[float, float, str]]:
    """Caption track cues for an export of [a, b): clipped to the range, then moved to start at 0. A cue that
    only touches an edge is dropped (Premiere exports what is seen inside In/Out)."""
    caps = sorted((c for c in pr.clips if c.enabled and pr.track(c.track_id) and pr.track(c.track_id).kind == "caption"
                   and (not pr.track(c.track_id).hidden if track_id is None else c.track_id == track_id)), key=lambda c: c.start)
    out = []
    eps = 1e-6
    for c in caps:
        s, e = max(c.start, a), min(c.end, b)
        if e - s > eps and (c.text or "").strip():
            out.append((s - a, e - a, c.text))
    return out


def caption_suffixes(st):
    """None/False for no SRT, True for legacy output or an ordered list of reviewed suffixes."""
    if "caption_files" not in st:
        return st.get("captions") == "sidecar" or ("captions" not in st and st.get("srt", False))
    import re
    suffixes = [suffix for _, suffix in st["caption_files"]]
    if any(not re.fullmatch(r"[\w-]{0,48}", s) for s in suffixes):
        raise ValueError("Use letters, digits, - or _ for caption suffixes (48 characters maximum).")
    if len({s.casefold() for s in suffixes}) != len(suffixes):
        raise ValueError("Each caption file needs a different suffix.")
    return suffixes


def sidecars(out, suffixes):
    if not suffixes:
        return []
    stem = os.path.splitext(out)[0]
    return [stem + ("." + s if s else "") + ".srt" for s in ([""] if suffixes is True else suffixes)]


def caption_plan(pr, st):
    """Resolve IDs and validate every destination before encoding. Explicit selection includes hidden tracks."""
    mode = st.get("captions")
    burn = st.get("caption_track") if mode == "burn" else None
    files = st.get("caption_files")
    suffixes = caption_suffixes(st)
    ids = {t.id for t in pr.tracks_of("caption")}
    if files is not None:
        if mode == "burn" and burn not in ids or any(k not in ids for k, _ in files):
            raise ValueError("Selected caption track is missing. Choose a track again.")
        if mode == "sidecar" and not files:
            raise ValueError("Choose a caption track for the sidecar.")
    destinations = sidecars(st["out"], suffixes)
    paths = [os.path.abspath(p).casefold() for p in [st["out"], *destinations]]
    if len(set(paths)) != len(paths) or set(paths) & source_paths(pr):
        raise ValueError("Output names must be distinct and cannot replace source media.")
    result = []
    for dest, (key, _) in zip(destinations, files if files is not None else [(None, "")]):
        cues = caption_cues(pr, *st["range"], key)
        if cues:
            result.append((dest, cues))
        elif files is not None:
            raise ValueError("A selected caption track has no text within the export range.")
    return result


def hide_captions(pr):
    for tr in pr.tracks:
        if tr.kind == "caption":
            tr.hidden = True


# ------------------------------------------------------------------ safe output
def source_paths(pr) -> set[str]:
    """Every media file the project reads (all sequences), case-folded absolute paths."""
    found = set()
    for path in list(pr.media.keys()) + [m.proxy for m in pr.media.values() if m.proxy]:
        if path and not str(path).startswith("syn:"):
            found.add(os.path.abspath(path).casefold())
    for c in pr.clips:
        if c.path and not c.path.startswith("syn:"):
            found.add(os.path.abspath(c.path).casefold())
    return found


def sidecar_path(out: str) -> str:
    return os.path.splitext(out)[0] + ".srt"


def conflicts(out: str, srt, reserved=()) -> list[str]:
    """Existing files (or queued outputs) an export to `out` would replace."""
    paths = [out] + sidecars(out, srt)
    res = {os.path.abspath(r).casefold() for r in reserved}
    return [p for p in paths if os.path.exists(p) or os.path.abspath(p).casefold() in res]


def next_free(out: str, srt, reserved=()) -> str:
    """The first name_2, name_3 … whose video and sidecar are both free."""
    path = Path(out)
    i = 1
    cand = path
    while conflicts(str(cand), srt, reserved):
        i += 1
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
    return str(cand)


def temp_output(out: str) -> str:
    """A hidden file next to the destination (same drive: the final rename is atomic)."""
    d, name = os.path.split(os.path.abspath(out))
    stem, ext = os.path.splitext(name)
    return os.path.join(d, f".{stem}.astrocut-{uuid.uuid4().hex[:8]}.part{ext}")


def finalize(pairs: list[tuple[str, str]], replace: bool, srt=False) -> list[str]:
    """Move finished temp files to their destinations as one unit. pairs: (temp, destination), the video
    first. Without `replace`, a destination that appeared meanwhile gets the next free name (the pair keeps
    matching names). With it, the old files are kept aside until every move succeeded, then deleted; any
    failure puts everything back. Returns the final paths."""
    if not pairs:
        return []
    dests = [d for _, d in pairs]
    if not replace and any(os.path.exists(d) for d in dests):
        video = next_free(dests[0], srt if len(pairs) > 1 else False)
        dests = [video] + (sidecars(video, srt) if len(pairs) > 1 else [])
    backups, moved = [], []
    try:
        for (tmp, _), dest in zip(pairs, dests):
            if os.path.isdir(dest):
                raise OSError(f"A folder has the output's name: {dest}")
            if not replace:
                # Exclusive publication even if another writer races the conflict check.
                if os.name == "nt":
                    os.rename(tmp, dest)
                else:
                    os.link(tmp, dest)
                    os.unlink(tmp)
                moved.append((tmp, dest))
                continue
            if os.path.exists(dest):
                bak = temp_output(dest + ".bak")
                os.replace(dest, bak)
                backups.append((bak, dest))
            os.replace(tmp, dest)
            moved.append((tmp, dest))
    except OSError:
        for tmp, dest in reversed(moved):
            try:
                os.replace(dest, tmp)
            except OSError:
                pass
        for bak, dest in reversed(backups):
            try:
                os.replace(bak, dest)
            except OSError:
                pass
        raise
    for bak, _ in backups:
        try:
            os.remove(bak)
        except OSError:
            pass
    return dests


def discard(*paths: str):
    for p in paths:
        if p:
            try:
                os.remove(p)
            except OSError:
                pass


def frame_blend(a: np.ndarray, b: np.ndarray, w: float) -> np.ndarray:
    """Frame Blending between two rendered frames (w: weight of b)."""
    if w <= 1e-3:
        return a
    if w >= 1 - 1e-3:
        return b
    return cv2.addWeighted(a, 1 - w, b, w, 0)


def frame_count(a: float, b: float, out_fps: float) -> int:
    return max(1, int(math.ceil((b - a) * out_fps - 1e-6)))


def seq_frame_times(a: float, b: float, out_fps: float, seq_fps: float, interp: str):
    """For each output frame: (t0, t1, w) — the sequence times to render and the blend weight of t1.
    Frame Sampling: the nearest earlier sequence frame. Frame Blending / Optical Flow (FFmpeg minterpolate
    does the flow, here blending is the fallback): the two neighbours."""
    n = frame_count(a, b, out_fps)
    for i in range(n):
        t = a + i / out_fps
        if interp == "sampling" or abs(out_fps - seq_fps) < 1e-6:
            yield t, t, 0.0
            continue
        k = (t - a) * seq_fps
        f0 = math.floor(k + 1e-9)
        w = k - f0
        yield a + f0 / seq_fps, a + (f0 + 1) / seq_fps, w
