"""Optional Windows Program playback. Unsupported scenes use the regular renderer."""
from dataclasses import dataclass, replace
import logging
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from . import color, effects, playback, video_format
from .model import BLEND_MODES, MASK_DEFAULT
from .preview import playback_frame

IDENTITY = bytes(range(256))
log = logging.getLogger(__name__)


def preview_mode():
    from .recent import settings
    env = os.getenv("ASTROCUT_GPU_PREVIEW")
    if env in ("0", "1"):
        return "on" if env == "1" else "off"
    mode = settings().value("gpu_preview_mode", "auto")
    return mode if mode in ("auto", "on", "off") else "auto"


def preview_policy(mode, available, codecs):
    """None means no automatic codec filter. Explicit On still validates each real frame."""
    if not available or mode == "off":
        return False, None
    if mode == "on":
        return True, None
    return bool(codecs), codecs


def probe_preview():
    try:
        from .gpu_d3d11 import decoder_formats
        return decoder_formats()
    except Exception:
        log.debug("Automatic D3D11 detection failed", exc_info=True)
        return "", frozenset()


def requested():
    from PyQt6.QtWidgets import QApplication
    return (os.name == "nt" and QApplication.platformName() == "windows"
            and not os.getenv("ASTROCUT_CPU_RUNNER") and playback.hw_enabled())


@dataclass(frozen=True)
class Layer:
    media: object
    index: int
    curve: bytes | tuple
    opacity: float
    mask: dict | None
    sigma: float
    axes: str
    repeat: bool
    blur_mask: dict | None
    motion: tuple | None = None
    overlays: tuple = ()
    blend: str = "normal"
    matte: tuple = ()
    key_only: bool = False
    optical: tuple | None = None
    transition: tuple = ()
    fit_xy: tuple = (1., 1.)
    flip: int = 0
    interpolation: str = "sampling"
    fraction: float = 0.
    signal: int = 0
    tile: tuple = ()

    @property
    def simple(self):
        return (not self.overlays and self.opacity == 1 and not self.mask and self.sigma < .3
                and not self.motion and self.blend == "normal" and not self.matte
                and not self.key_only and not self.transition and not self.optical)


MOTION = ("scale", "rotation", "pos_x", "pos_y", "anchor_x", "anchor_y")
DEFAULT_MOTION = (1., 0., .5, .5, .5, .5)
TONE = ("temperature", "tint", "exposure", "contrast", "highlights", "shadows", "whites", "blacks")


@lru_cache(maxsize=128)
def _grade(tone, sat, grade, effects_lut, strength=0., vignette=0., hsl=(), selective=()):
    """Each entry packs RGB and the independent HSV saturation response."""
    import numpy as np
    first = color._tone_lut(*tone).reshape(256, 3)
    adjust_sat = sat != (100., 0.)
    extended = bool(strength or vignette or hsl or selective)
    if not adjust_sat and not extended:
        if grade:
            table = np.frombuffer(grade, np.uint8).reshape(256, 3)
            first = table[first, np.arange(3)]
        first = np.frombuffer(effects_lut, np.uint8)[first]
    out = np.zeros((513, 4), np.uint8)
    out[:256, :3] = first[:, ::-1]
    if adjust_sat or extended:
        if adjust_sat:
            out[:256, 3] = color._sat_lut(*sat)
        second = np.frombuffer(IDENTITY if extended else effects_lut, np.uint8)
        out[256:512, :3] = (second[np.frombuffer(grade, np.uint8).reshape(256, 3)[:, ::-1]]
                            if grade else second[:, None])
        out[512, 0] = int(adjust_sat) | (2 if extended else 0) | (4 if hsl else 0)
    if extended:
        params = np.array([strength, vignette / 100.], dtype="<f4")
        # Words 513..514: look and vignette. 515..770: FX. 771: original. 772..781: HSL.
        # Pass both LUT weights rounded independently, as in cv2.addWeighted.
        extra = b""
        if selective:
            out[512, 0] |= 8
            # One length followed by up to 64 (x,y) knots for each curve.
            knots = np.zeros((5, 129), dtype="<f4")
            for row, key, points in zip(knots, color.SELECTIVE, selective):
                if points:
                    row[0] = len(points)
                    row[1:1+2*len(points)] = np.ravel(points)
                    if key.startswith("curve_hue_"):
                        row[2*len(points)] = row[2]
            extra = knots.tobytes()
        return (out.tobytes() + params.tobytes()
                + np.frombuffer(effects_lut, np.uint8).astype("<u4").tobytes()
                + np.asarray((1.-strength, *(hsl or (0.,)*10)), dtype="<f4").tobytes() + extra)
    return out.tobytes()


def _reject(reason, message):
    if reason is not None:
        reason.append(message)


@lru_cache(maxsize=128)
def _inspect_source(signature):
    """Read the actual preview stream once per file revision, including old projects."""
    import av
    try:
        with av.open(signature[0]) as container:
            st = container.streams.video[0]
            cc = st.codec_context
            if not st.average_rate or st.sample_aspect_ratio not in (None, 1):
                return None
            trc = cc.color_trc if cc.color_trc in (16, 18) else 10 if cc.pix_fmt == "yuv420p10le" else 0
            return cc.name, cc.width, cc.height, float(st.average_rate), trc
    except (OSError, ValueError, IndexError, av.FFmpegError):
        return None


def signal_of(renderer, clip, m):
    if not m:
        return 0
    path = renderer._preview_path(clip, m, False)
    if path != clip.path or not m.vcodec or (m.vcodec == "hevc" and not m.video_format.get("profile")):
        info = _inspect_source(playback.source_key(path))
        return info[-1] if info else 0
    fmt = m.video_format
    if fmt.get("color_transfer") == "smpte2084":
        return 16
    if fmt.get("color_transfer") == "arib-std-b67":
        return 18
    return 10 if fmt.get("profile") == "Main 10" or fmt.get("bits_per_raw_sample") == "10" else 0


def _layer(renderer, project, t, clip, mods, size, reason=None, signal=0):
    original = m = project.media.get(clip.path)
    if not m or m.offline or not os.path.isfile(clip.path):
        return _reject(reason, "Offline or missing video")
    path = renderer._preview_path(clip, m, False)
    if path != clip.path or not m.vcodec:
        info = _inspect_source(playback.source_key(path))
        if not info:
            return _reject(reason, "Unreadable or unsupported preview stream")
        codec, width, height, fps, _ = info
        m = replace(m, path=path, width=width, height=height, fps=fps, vcodec=codec)
    if m.vcodec not in ("h264", "hevc"):
        return _reject(reason, "Preview requires H.264 or HEVC video")
    formats = getattr(renderer, "gpu_formats", None)
    source = signal_of(renderer, clip, original) if signal else 0
    if source and m.vcodec != "hevc":
        return _reject(reason, "Main10 preview requires HEVC")
    if formats is not None and ("hevc10" if source else m.vcodec) not in formats:
        return _reject(reason, "Automatic GPU mode does not support this codec")
    if (m.native_fps or video_format.fields(m)
            or video_format.source_par(m) != 1
            or not (0 < m.fps <= 120) or not (0 < m.width <= 4096 and 0 < m.height <= 4096)
            or (m.video_format.get("color_transfer") in ("smpte2084", "arib-std-b67")
                and path == clip.path and not signal and not getattr(renderer, "fp16", False))):
        return _reject(reason, "Unsupported source timing, geometry or color format")
    tk = min(max(t, clip.start), clip.end - 1e-4)
    if clip.reverse or clip.interp not in (("sampling", "blend", "flow") if renderer.export else ("sampling",)):
        return _reject(reason, "Reverse or interpolated playback")
    rate = 0. if clip.hold >= 0 else clip.speed * max(0., clip.value("remap", tk))
    if not 0 <= rate <= playback.MAX_RATE or rate*m.fps > 8*project.fps:
        return _reject(reason, "Source rate exceeds forward decode budget")
    ratio = (m.width / m.height) / (project.width / project.height)
    if clip.fit:
        fit = min(1., ratio), min(1., 1./ratio)
    else:
        width = (original.width or m.width) / project.width
        fit = width, width / ratio
    if clip.blend not in BLEND_MODES:
        return _reject(reason, "Unsupported blend mode")
    if (mods.offscreen and clip.blend != "normal") or (mods.optical and (
            clip.track_matte or mods.matte or mods.film is not None or mods.additive is not None
            or mods.non_additive is not None)):
        return _reject(reason, "Optical or blended offscreen transition")
    if mods.overlay and (clip.mask or clip.blend != "normal" or clip.track_matte):
        return _reject(reason, "Dip on masked or blended layer")
    if any(k not in MOTION and k not in ("opacity", "remap") and not k.startswith(("fx:", "mask:")) for k in clip.keyframes):
        return _reject(reason, "Unsupported animated property")
    motion = _motion(clip, tk, mods)
    if not all(math.isfinite(v) for v in motion) or motion[0] <= 0.:
        return _reject(reason, "Invalid motion transform")
    fx = _effects(clip, tk, size, project, reason, export=renderer.export)
    if fx is None:
        return None
    lut, mask, sigma, axes, repeat, blur_mask, flip = fx
    lut = _lumetri(clip.lumetri, lut, reason, precise=bool(signal) or getattr(renderer, "fp16", False))
    if lut is None:
        return None
    position = renderer.source_time(project, clip, t) * m.fps
    index = math.floor(position + 1e-6)
    interpolation = clip.interp if clip.hold < 0 else "sampling"
    fraction = position-index if interpolation != "sampling" and .05 <= position-index <= .95 else 0.
    opacity = max(0., min(1., clip.value("opacity", tk))) * mods.opacity
    return Layer(m, index, lut, opacity, mask, sigma, axes, repeat, blur_mask,
                 None if motion == DEFAULT_MOTION and not mods.pieces and fit == (1., 1.) else motion,
                 fit_xy=fit, flip=flip, interpolation=interpolation, fraction=fraction, signal=signal,
                 blend=clip.blend, transition=_transition(mods, project), optical=mods.optical)


def _motion(clip, tk, mods):
    scale, angle, x, y, ax, ay = (clip.value(k, tk) for k in MOTION)
    return scale*mods.scale, angle, x+mods.dx, y+mods.dy, ax, ay


def _transition(mods, project):
    if mods.wipe or mods.pieces or mods.overlay or (mods.offscreen and not mods.optical):
        return mods, project.width
    return ()


def _effects(clip, tk, size, project, reason, *, export=False):
    stack = effects.active(clip)
    sigma, axes, repeat, blur_mask = 0., "both", False, None
    if stack and stack[-1]["type"] == "gaussian_blur":
        blur = stack.pop()
        params = effects.resolved_params(clip, blur, tk)
        sigma = params["blurriness"] * size[1] / (2*project.height)
        axes, repeat = params["dimensions"], params["repeat_edges"]
        blur_mask = clip.fx_mask_at(blur, tk)
        if not 0 <= sigma <= 6 or axes not in ("both", "h", "v"):
            return _reject(reason, "Blur outside single-scale range")
    flip = 0
    if export:
        for item in stack:
            if item["type"] in ("horizontal_flip", "vertical_flip"):
                if item.get("mask"):
                    return _reject(reason, "Masked flip")
                flip ^= 1 if item["type"] == "horizontal_flip" else 2
        stack = [e for e in stack if e["type"] not in ("horizontal_flip", "vertical_flip")]
    for effect in stack:
        if effect.get("mask") or (effect["type"] not in effects._BYTE_TONES
                                  and not (export and effect["type"] == "posterize")):
            return _reject(reason, "Effect or mask: " + effect["type"])
    mask = {**MASK_DEFAULT, **clip.mask_at(tk)} if clip.mask else None
    for mk in (mask, blur_mask):
        if mk and mk["shape"] not in ("ellipse", "rect"):
            if mk["shape"] != "path" or len(mk.get("pts") or []) < 3:
                return _reject(reason, "Invalid freeform mask")
    steps = tuple((e["type"], tuple(effects.resolved_params(clip, e, tk).items()), None) for e in stack)
    lut = effects._tone_lut(steps).tobytes() if steps else IDENTITY
    return lut, mask, sigma, axes, repeat, blur_mask, flip


@lru_cache(maxsize=32)
def _cached_lumetri(serialized, lut, precise):
    import json
    return _lumetri(json.loads(serialized), lut, None, precise=precise, cached=True)


def _lumetri(d, lut, reason, *, precise=False, cached=False):
    if not color.is_identity(d):
        if not cached and (precise or any(d.get(k) for k in color.GRADE_KEYS)):
            import json
            # Cache only generated tables. External cube contents still refresh on disk.
            result = _cached_lumetri(json.dumps(d, sort_keys=True), lut, precise)
            if result is not None:
                return result
            # Re-evaluate failures for file recovery and the original diagnostic.
            _cached_lumetri.cache_clear()
        params = color.lumetri_params(d)
        selective = ()
        if color.selective_active(d):
            selective = tuple(tuple(map(tuple, d.get(key) or ())) for key in color.SELECTIVE)
            for points in selective:
                if len(points) > 64 or any(a[0] >= b[0] for a, b in zip(points, points[1:])):
                    return _reject(reason, "Lumetri selective curve knot limit or order")
        path = params["lut"]
        strength = max(0., min(1., float(params["lut_intensity"])/100)) if path else 0.
        if strength and not os.path.isfile(path):
            return _reject(reason, "Missing Lumetri LUT")
        tone = tuple(float(params[k]) for k in TONE)
        effects_lut = lut
        grade = color.grade_lut(d, n=4096 if precise else 256)
        lut = _grade(tone,
                     (float(params["saturation"]), float(params["vibrance"])),
                     grade.tobytes() if grade is not None and not precise else None, lut,
                     1. if strength >= .999 else strength, float(params["vignette"]),
                     tuple(float(params[k]) for k in color.HSL_KEY_PARAMS + color.HSL_CORRECTIONS)
                     if color.hsl_active(params) else (), selective)
        if precise:
            from .gpu_color import TABLE, tables
            import numpy as np
            header = bytearray(lut.ljust(TABLE*4, b"\0"))
            header[512*4] |= 32
            if effects_lut != IDENTITY:
                header[512*4] |= 64
                header[515*4:771*4] = np.frombuffer(effects_lut, np.uint8).astype("<u4").tobytes()
            lut = bytes(header) + tables(tone, grade.tobytes() if grade is not None else None)
        if strength:
            lut = lut, path
    return lut


@dataclass(frozen=True)
class Overlay:
    clip: object
    time: float
    opacity: float
    motion: tuple
    sigma: float = 0.
    mask: None = None
    blur_mask: None = None
    repeat: bool = False
    blend: str = "normal"
    matte: tuple = ()
    transition: tuple = ()


@dataclass(frozen=True)
class Adjustment:
    opacity: float
    curve: bytes | tuple
    tones: bytes
    sigma: float
    axes: str
    repeat: bool
    blur_mask: dict | None
    motion = mask = None
    blend = "normal"
    matte = transition = ()


def _adjustment(clip, mods, t, size, project, reason, precise=False):
    tk = min(max(t, clip.start), clip.end - 1e-4)
    opacity = max(0., min(1., clip.value("opacity", tk))) * mods.opacity
    fx = _effects(clip, tk, size, project, reason)
    if fx is None:
        return None
    tones, _, sigma, axes, repeat, blur_mask, _ = fx
    curve = _lumetri(clip.lumetri, IDENTITY, reason, precise=precise)
    if curve is None:
        return None
    return Adjustment(opacity, curve, tones, sigma, axes, repeat, blur_mask)


def _overlay(project, clip, mods, t):
    if (mods.optical or mods.overlay or (mods.offscreen and clip.blend != "normal")
            or clip.blend not in BLEND_MODES
            or clip.mask or effects.active(clip) or not color.is_identity(clip.lumetri)):
        return None
    if clip.kind == "image":
        m = project.media.get(clip.path)
        if not m or m.offline or not clip.path.lower().endswith(".png") or not os.path.isfile(clip.path):
            return None
    tk = min(max(t, clip.start), clip.end - 1e-4)
    motion = _motion(clip, tk, mods)
    if motion[0] <= 0 or not all(math.isfinite(v) for v in motion):
        return None
    return Overlay(clip, tk, max(0., min(1., clip.value("opacity", tk))) * mods.opacity, motion,
                   blend=clip.blend, transition=_transition(mods, project))


def _inset_tile(layer, size):
    """Pack just the four original FP16 texels sampled by each inset pixel."""
    if (layer.signal < 16 or not layer.motion or layer.motion[1] or layer.sigma >= .3
            or layer.mask or layer.blur_mask or layer.matte or layer.transition
            or layer.optical or layer.blend != "normal" or layer.flip):
        return ()
    w, h = size
    scale, _, x, y, ax, ay = layer.motion
    fx, fy = layer.fit_xy
    sx, sy = scale*fx, scale*fy
    if w*h < 1920*1080 or min(sx, sy) < .001 or max(sx, sy) > .40:
        return ()
    # Leave guards for fractional translations and antialiasing at both edges.
    left, top = math.floor(x*w-ax*w*sx)-2, math.floor(y*h-ay*h*sy)-2
    return (2*(math.ceil(w*sx)+5), 2*(math.ceil(h*sy)+5), left, top,
            w, h, (1./scale)/fx, (1./scale)/fy, x*w, y*h, ax*w, ay*h)


def scene(renderer, project, t, size, reason=None, *, export_pass=False):
    """Bottom-to-top layers. Never render a partial stack on failure."""
    if (renderer.export and not export_pass) or project.settings.get("sdr709"):
        return _reject(reason, "Export or managed video format")
    layers, matte = renderer._layers(project, t)
    if not layers:
        return _reject(reason, "Gap")
    signal = 0
    if not renderer.export:
        # Every device in a scene must use one working space, including matte sources.
        for group in (layers, *matte.values()):
            for video, _ in group:
                if video.kind == "video":
                    incoming = signal_of(renderer, video, project.media.get(video.path))
                    if incoming and signal < 16:
                        signal = incoming
    if len(layers) == 1 and layers[0][0].kind == "video" and not layers[0][0].track_matte:
        clip, mods = layers[0]
        item = _layer(renderer, project, t, clip, mods, size, reason, signal)
        return [item] if item else None
    from . import track_matte
    result, keys, sources = [], [], {}
    overlays = 0

    def picture(clip, mods):
        nonlocal overlays
        if clip.kind == "video":
            return _layer(renderer, project, t, clip, mods, size, reason, signal)
        if clip.kind in ("text", "shape", "image"):
            overlays += 1
            item = _overlay(project, clip, mods, t)
            if item:
                return item
        return _reject(reason, "Unsupported graphics or layer type")

    for clip, mods in layers:
        if clip.kind == "adjust":
            overlays += 1
            item = _adjustment(clip, mods, t, size, project, reason, bool(signal) or getattr(renderer, "fp16", False))
        else:
            item = picture(clip, mods)
        if item is None:
            return None
        if clip.track_matte:
            key = clip.track_matte
            tid = key.get("track")
            if not track_matte.valid(project, clip, tid) or clip.kind == "adjust":
                return _reject(reason, "Invalid track matte")
            if tid not in sources:
                group = []
                for source, changes in matte[tid]:
                    if changes.offscreen or changes.overlay:
                        return _reject(reason, "Transition on matte source")
                    plane = picture(source, changes)
                    if plane is None:
                        return None
                    if isinstance(plane, Layer):
                        # Store video keys after all visible streams. The index
                        # here is relative to the start of that trailing group.
                        group.append(len(keys))
                        keys.append(replace(plane, key_only=True))
                    else:
                        group.append(plane)
                sources[tid] = tuple(group)
            mode = 1 + bool(key.get("luma")) + 2*bool(key.get("reverse"))
            item = replace(item, matte=(mode, tid, sources[tid]))
        if isinstance(item, Layer):
            if result and signal and not clip.keyframes and not clip.trans_in and not mods.offscreen:
                tile = _inset_tile(item, size)
                if tile:
                    item = replace(item, tile=tile)
            result.append(item)
        elif result:
            base = result[-1]
            result[-1] = replace(base, overlays=base.overlays + (item,))
        else:
            return _reject(reason, "Missing video base")
        if overlays > 8 or len(result) + len(keys) > 6:
            return _reject(reason, "Video or graphics layer budget exceeded")
    result.extend(keys)
    # Two additional low-resolution streams only at a bounded output size.
    # Lookahead is disabled at four streams, so these slots are never speculative.
    if len(result) > 4 and (size[0]*size[1] > 1280*720 or
                            any(x.media.width*x.media.height > 1280*720 for x in result)):
        return _reject(reason, "High-resolution decoder budget exceeded")
    if sum(x.media.width*x.media.height for x in result) > 2*4096*2160:
        return _reject(reason, "Source pixel budget exceeded")
    return result


def scrub_curve(renderer, project, t, targets):
    """Only pre-grade the single fitted blit where the CPU would grade once."""
    if len(targets) != 1 or not requested() or project.settings.get("sdr709"):
        return None
    layers, mattes = renderer._layers(project, t)
    if len(layers) != 1 or mattes:
        return None
    clip, mods = layers[0]
    if (clip.id != targets[0].key or not clip.lumetri or clip.interp != "sampling"
            or not renderer._plain_full(project, clip, mods, t)):
        return None
    curve = _lumetri(clip.lumetri, IDENTITY, None)
    return None if curve == IDENTITY else curve


def plan(renderer, project, t):
    """Single uncomposited frame used by the decoder benchmark."""
    items = scene(renderer, project, t, (project.width, project.height))
    if items and len(items) == 1 and items[0].simple:
        x = items[0]
        return x.media, x.index, x.curve


class Stream:
    """One private decoder. Ownership transfers only after worker completion."""
    def __init__(self):
        self.signal = 0
        self.tile = ()
        self.container = self.decoder = self.frame = self.presenter = None
        self.index = -1

    def open(self, media, index):
        if os.getenv("ASTROCUT_CPU_RUNNER"):
            raise RuntimeError("GPU preview disabled in CPU tests")
        import av
        from av.codec.hwaccel import HWAccel
        self.path = media.path
        self.container = av.open(self.path, hwaccel=HWAccel("d3d11va", is_hw_owned=True))
        st = self.container.streams.video[0]
        if (st.start_time not in (None, 0) or not st.average_rate or not st.time_base
                or abs(float(st.average_rate) - media.fps) > .001
                or (st.base_rate and st.average_rate != st.base_rate)
                or st.codec_context.name not in ("h264", "hevc")):
            raise ValueError("Unsupported video timing or format")
        self.rate = st.average_rate
        self.size = media.width, media.height
        self._seek(index, initial=True)

    def _seek(self, index, initial=False):
        st = self.container.streams.video[0]
        self.frame = self.decoder = None
        self.index = -1
        if index or not initial:
            self.container.seek(int(index / (self.rate * st.time_base)), stream=st)
        self.decoder = self.container.decode(st)

    def attach(self, hwnd):
        # Only the UI thread may create the DXGI swap chain.
        self.presenter.attach(hwnd)
        self.output = hwnd, self.output[1]

    def show(self, media, index, curve, hwnd, size):
        self.prepare(media, index, hwnd, size)
        self.presenter.draw(self.frame, curve)

    def prepare(self, media, index, hwnd, size, *, export_pass=False):
        from .gpu_d3d11 import Presenter
        first = self.container is None
        if first:
            self.open(media, index)
        elif (self.path != media.path or self.size != (media.width, media.height)
              or self.output != (hwnd, size) or abs(float(self.rate) - media.fps) > .001):
            raise ValueError("Source or target changed")
        elif index < self.index or index > self.index + 8:
            self._seek(index)
        # Bound additional decoding after a seek. A complete, correct frame
        # remains usable even when a busy driver took longer to return it.
        # A 4K decoder may have to emit a GOP before the first visible
        # sample. Give the preroll worker its full planning horizon.
        initial = (1.5 if hwnd is None else .65) if self.size[0]*self.size[1] > 1920*1080 else .25
        deadline = time.perf_counter() + (5. if export_pass else initial if self.index < 0 else .05)
        while self.index < index:
            frame = next(self.decoder)
            if frame.pts is None or (frame.width, frame.height) != self.size:
                raise ValueError("Missing timestamp or resolution change")
            pos = float(frame.pts * frame.time_base * self.rate)
            n = round(pos)
            if (abs(pos - n) > .05 or n > index or n < 0 or
                    (self.index >= 0 and n != self.index + 1)
                    or (n < index and time.perf_counter() > deadline)):
                raise ValueError("Discontinuous or late GPU frame")
            self.frame, self.index = frame, n
        if first:
            self.output = hwnd, size
            self.presenter = Presenter(self.frame, hwnd, *size, tile=self.tile, fp16=bool(self.signal),
                                       hdr=self.signal if self.signal in (16, 18) else 0)

    def retarget(self, signal, size):
        from .gpu_d3d11 import Presenter
        self.detach()
        self.signal = signal
        self.tile = ()
        self.presenter = Presenter(self.frame, None, *size, fp16=bool(signal),
                                   hdr=signal if signal in (16, 18) else 0)

    def detach(self):
        # DXGI resources belong to the UI. Codec destruction after a cut can
        # take another frame, so hand the detached decoder to the same worker.
        if self.presenter:
            if getattr(self.presenter, "window_refs", None):
                self.presenter.detach_window()
            else:
                self.presenter.close()
                self.presenter = None

    def close(self):
        try:
            if self.presenter:
                self.presenter.close()
        finally:
            self.presenter = self.frame = self.decoder = None
            if self.container:
                self.container.close()
                self.container = None


def _child(parent):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QWidget

    class Surface(QWidget):
        def paintEngine(self):
            return None

        def paintEvent(self, event):
            pass  # DXGI owns this child; Qt still paints the surrounding monitor.

    widget = Surface(parent)
    # A flip chain needs only this HWND. Promoting all dock ancestors to
    # native windows on first Play can stall the entire Qt layout.
    for flag in ("WA_DontCreateNativeAncestors", "WA_NativeWindow",
                 "WA_OpaquePaintEvent", "WA_PaintOnScreen",
                 "WA_NoSystemBackground", "WA_TransparentForMouseEvents"):
        widget.setAttribute(getattr(Qt.WidgetAttribute, flag))
    return widget


def _keys(layers):
    # A transfer change also invalidates preloaded and parked presentation resources.
    keys = tuple(playback.source_key(x.media.path) for x in layers)
    signal = getattr(layers[0], "signal", 0)
    return tuple((key, signal, x.tile) for key, x in zip(keys, layers)) if signal else keys


def preview_size(w, h, cap, scale=1.):
    """Fit inside the chosen landscape or portrait bounds without upscaling."""
    if cap in ("qhd", "dci"):
        long, short = (2560, 1440) if cap == "qhd" else (2048, 1080)
        factor = min(1., long/max(w, h), short/min(w, h))
    elif cap == "fit":
        factor = min(1., 960/max(w, h))
    else:
        factor = min(1., 4096/max(w, h), (4096*2160/(w*h))**.5)
    return tuple(max(2, int(n*factor*scale+1e-8)//2*2) for n in (w, h))


def shared_preview(project):
    # Use the native export decoder ABI only on high-resolution sequences.
    return (os.name == "nt" and not os.getenv("ASTROCUT_CPU_RUNNER")
            and project.width*project.height > 1920*1080
            and os.getenv("ASTROCUT_SHARED_PREVIEW", "1") != "0")


class Preload:
    """One cancellable batch. Only the worker touches its private devices until take()."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu-preroll")

    @staticmethod
    def warm_runtime():
        """Overlap first-use DLL loading and shader compilation with editor setup."""
        try:
            from av.codec.hwaccel import HWAccel
            from .gpu_d3d11 import shader_code
            shader_code()
            from .gpu_composite import mix_code
            mix_code()
            from .gpu_display import display_code
            from .gpu_color import color_code
            color_code()
            display_code()
        except Exception:
            # Optional. Normal startup still checks the actual driver and frame.
            log.debug("GPU runtime warmup unavailable", exc_info=True)

    def __init__(self, project, size, layers, offset, at, *, base_only=False, shared=False, future=(), mix_signal=None):
        self.base_only = base_only
        self.at = at
        self.offset = offset
        self.paths = _keys(layers)
        self.target = id(project), project.seq_id, size
        self.indices = tuple(x.index for x in layers)
        mix = len(layers) > 1 or not layers[0].simple
        self.jobs = []
        self.shared = shared
        if shared:
            specs = tuple(replace(x, media=DecodeSource(x.media.path, x.media.width, x.media.height,
                                  x.media.fps), overlays=()) for x in (*layers, *future))
            self.jobs.append(self.pool.submit(self._native, size, specs[:len(layers)], specs[len(layers):], mix_signal))
            return
        if any(getattr(x, "optical", None) for x in layers):
            from .gpu_optical import optical_code
            self.pool.submit(optical_code)
        for x in layers[offset:1 if base_only else None]:
            spec = DecodeSource(x.media.path, x.media.width, x.media.height, x.media.fps)
            self.jobs.append(self.pool.submit(self._prepare, size, spec, x.index, x.curve, mix, x.signal, x.tile))

    @staticmethod
    def _native(size, layers, future, mix_signal):
        stack = None
        try:
            from .gpu_playback import NativeStack
            stack = NativeStack(size)
            stack.select(layers)
            for s, x in zip(stack.active, layers):
                s.presenter.convert(s.frame, x.curve)
            stack.preroll(future, mix_signal)
            return stack
        except Exception:
            if stack:
                stack.close()
            log.debug("Shared D3D11 preroll unavailable", exc_info=True)
            return None

    @staticmethod
    def _prepare(size, media, index, curve, mix, signal, tile=()):
        stream = Stream()
        stream.tile = tile
        stream.signal = signal
        try:
            if mix:
                from .gpu_composite import mix_code
                mix_code()
            stream.prepare(media, index, None, size)
            stream.presenter.convert(stream.frame, curve)
            return stream
        except Exception:
            log.debug("D3D11 preroll unavailable", exc_info=True)
            stream.close()
            return None

    @staticmethod
    def _dispose(job):
        try:
            stream = job.result()
            if stream is not None:
                stream.close()
        except Exception:
            log.exception("Closing unused GPU decoder")

    def discard(self):
        for job in self.jobs:
            if not job.cancel():
                job.add_done_callback(self._dispose)
        self.jobs.clear()

    def ready(self):
        return all(job.done() for job in self.jobs)

    def take(self):
        # Single producer. Transfer only a completed prefix, never wait for a device.
        complete = []
        while self.jobs and self.jobs[0].done():
            stream = self.jobs.pop(0).result()
            if stream is None:
                break
            complete.append(stream)
        self.discard()
        return complete

    def matches(self, project, size, paths, layers):
        return (self.target == (id(project), project.seq_id, size) and self.paths == paths
                and all(0 <= layer.index - expected <= 8 for layer, expected in
                        zip(layers[self.offset:], self.indices[self.offset:])))


@dataclass(frozen=True)
class DecodeSource:
    path: str
    width: int
    height: int
    fps: float


def _eligible(win, t):
    monitor = win.program
    view = monitor.view
    fs = getattr(win, "fullscreen", None)
    return not (win.shuttle != 1 or win.trim.review or win.trim.active or not view.isVisible()
                or view.zoom or view.safe or view.compare or view.overlay_text or view.pick_cb
                or view._pen or view._shape_drag or getattr(view, "recording", False)
                or view.guides.show_rulers or (view.guides.show_guides and view.guides.items())
                or monitor.cameras.isVisible() or (fs is not None and fs.isVisible())
                or playback_frame(win.s.project, t) in win.previews.valid)


def _prefix(paths, incoming):
    for i, (old, new) in enumerate(zip(paths, incoming)):
        if old != new:
            return i
    return min(len(paths), len(incoming))


def _edges(pr, t, until):
    # Include media handles and the point where an effect ends, not just cuts.
    from .render import visible_span
    idx = pr._frame_index
    margin = max((c.trans_in["dur"] for c in pr.clips if c.trans_in), default=0.)
    clips = idx.cuts(t, until, margin, ()) if idx is not None and idx.window else pr.clips
    edges = set()
    for c in clips:
        if c.kind != "video" or not c.enabled:
            continue
        if t < c.end <= until:
            edges.add(c.end)
        if c.trans_in and c.start - margin <= until and c.start + margin >= t:
            start, _ = visible_span(pr, c)
            edges.update((start, start + c.trans_in["dur"]))
        elif t < c.start <= until:
            edges.add(c.start)
    return sorted(s for s in edges if t + 1e-9 < s <= until)[:6]


class Recovery:
    """Speculate while normal playback continues. Only hand off a complete frame."""
    def __init__(self):
        self.pending = None
        self.scan = None
        self.failures = 0
        self.retry_after = 0.
        from collections import Counter
        self.reasons = Counter()
        self.last_reason = ""
        self.last_time = None
        self.returns = 0

    def cancel(self):
        if self.pending:
            self.pending.stop()
            self.pending = None
        self.scan = None

    def fallback(self, reason, t, fault=False):
        self.cancel()
        self.reasons[reason] += 1
        self.last_reason, self.last_time = reason, t
        if fault:
            self.failures += 1
            self.retry_after = time.monotonic() + 1.

    def poll(self, win, size):
        pr, t = win.s.project, win.s.playhead
        if (self.failures >= 2 or time.monotonic() < self.retry_after or
                win.shuttle != 1 or not win.gpu_preview_enabled or not requested()):
            self.cancel()
            return
        try:
            return self._poll(win, pr, t, size)
        except Exception:
            log.exception("D3D11 re-entry failed")
            self.fallback("GPU preparation failed", t, True)

    def _poll(self, win, pr, t, size):
        if self.pending:
            gpu = self.pending
            job = gpu.ahead
            if job.target != (id(pr), pr.seq_id, size) or not -.65 <= t - job.at <= .3:
                self.cancel()
            elif t + 1e-9 < job.at or not job.ready():
                return
            elif not gpu.current(win, size):
                self.cancel()
            elif any(f.result() is None for f in job.jobs):
                self.fallback("GPU decoder preparation failed", t, True)
                return
            elif gpu.finish_prime(win, size) and gpu.display(win, size):
                self.pending = None
                self.returns += 1
                self.scan = None
                return gpu
            else:
                self.fallback(gpu.reason or "Scene changed", t, gpu.fault)
                return
        if self.scan is not None and self.scan <= t < self.scan + .12:
            return
        self.scan = t
        # While on CPU, warm the next supported boundary. If the obstruction
        # disappeared interactively, aim a few frames ahead of the audio clock.
        for at in sorted(set(_edges(pr, t, t+.55) + [t+.32])):
            if at < t+.04 or not _eligible(win, at):
                continue
            layers = scene(win.renderer, pr, at, size)
            if layers:
                self.pending = ProgramGPU()
                self.pending.ahead = Preload(pr, size, layers, 0, at)
                return


def composite_interval(fps, refresh, videos, previous_ms):
    """Keep consecutive composites from replacing each other before scanout.

    Windows can report 59 for 59.94 Hz. Do not wait on a slow display,
    after an overrun, or when presenting a single decoded picture.
    """
    return int(videos >= 2 and 50 <= fps <= 60.1 and abs(refresh-fps) <= 1.01
               and previous_ms < 1000/fps)


class ProgramGPU:
    def __init__(self, *, surface_factory=None):
        self.native = None
        self.surface_factory = surface_factory
        self.widget = self.mixer = self.key = None
        self.streams = []
        self.parked = []
        self.park_until = 0.
        self.frames = 0
        self.reused = self.primed = False
        self.prefetched = 0
        self.ahead = self.scan_at = None
        self.retired = []
        self.cover = None
        self.scopes = self.thumbnail = None
        self.reason = ""
        self.fault = False
        self.last_ms = 0.
        self.adapter = ""
        self.display_mode = "SDR"

    @property
    def stream(self):
        return self.streams[0] if self.streams else None

    def cancel_preload(self):
        if self.ahead is not None:
            self.ahead.discard()
            self.ahead = None
        self.scan_at = None

    def prime(self, win, size, opening=False):
        """Snapshot a stopped timeline. Never pass mutable project state to the worker."""
        pr, t = win.s.project, win.s.playhead
        # The editor can still be hidden during reset. finish_prime rechecks
        # the visible monitor, source identities and actual frame before attach.
        layers = scene(win.renderer, pr, t, size) if opening or _eligible(win, t) else None
        if not layers:
            return False
        shared = shared_preview(pr)
        future = []
        mix_signal = title = None
        if shared and t < .04 and any(c.kind == "audio" and c.enabled for c in pr.clips):
            # Only snapshot early edits at project start. Never warm a long
            # list on a seek or send the project itself to the worker.
            try:
                def profile(x):
                    return (x.media.vcodec, x.media.width, x.media.height, x.signal, bool(x.tile))
                seen = {profile(x) for x in layers}
                for edge in _edges(pr, t, t+15.1)[:5]:
                    if edge > t+6.1 and mix_signal is None:
                        break
                    upcoming = scene(win.renderer, pr, edge, size) or ()
                    mixing = len(upcoming) > 1 or (upcoming and not upcoming[0].simple)
                    if mixing and mix_signal is None:
                        mix_signal = upcoming[0].signal
                        title = next((item for x in upcoming for item in x.overlays
                                      if isinstance(item, Overlay) and item.clip.kind == "text"), None)
                        # Both layers may restart at the same edit. Preload
                        # private copies even if the source is already active.
                        future.extend(x for x in upcoming if x.index <= 15)
                        seen.update(profile(x) for x in upcoming)
                    else:
                        for x in upcoming:
                            if profile(x) not in seen and x.index <= 15:
                                seen.add(profile(x))
                                future.append(x)
            except Exception:
                log.debug("Initial GPU lookahead unavailable", exc_info=True)
        self.ahead = Preload(pr, size, layers, 0, t, shared=shared, future=future[:4],
                             mix_signal=mix_signal)
        if title:
            # The Qt glyph cache belongs on the UI thread, in parallel with
            # device creation. A changed title naturally has a different key.
            try:
                from . import graphics
                graphics.layer(title.clip, *size, title.time)
            except Exception:
                log.debug("Title warmup unavailable", exc_info=True)
        return True

    def current(self, win, size):
        pr, t = win.s.project, win.s.playhead
        layers = scene(win.renderer, pr, t, size) if _eligible(win, t) else None
        if not layers:
            return False
        paths = _keys(layers)
        if self.ahead is not None:
            return self.ahead.matches(pr, size, paths, layers)
        return (self.can_resume(win, size) and self.key[3][:len(paths)] == paths
                and all(0 <= x.index - s.index <= 8
                        for x, s in zip(layers, self.streams + self.parked)))

    def finish_prime(self, win, size):
        """Bind the hidden swap chain on the UI thread without touching paused pixels."""
        pr, t = win.s.project, win.s.playhead
        layers = scene(win.renderer, pr, t, size) if _eligible(win, t) else None
        if not layers:
            return False
        paths = _keys(layers)
        if not self.ahead.matches(pr, size, paths, layers):
            return False
        batch, self.ahead = self.ahead, None
        prepared = batch.take()
        if not prepared:
            return False
        if batch.shared:
            self.native, = prepared
            self.streams = self.native.active
        else:
            self.streams = prepared
        self.widget = (self.surface_factory or _child)(win.program.view)
        hwnd = int(self.widget.winId())
        self.key = (id(pr), hwnd, size, paths)
        if self.native:
            self.native.attach(hwnd)
            self.primed = True
            return True
        self.stream.attach(hwnd)
        if len(self.streams) < len(layers):
            self.streams.extend(Stream() for _ in range(len(layers)-len(self.streams)))
        elif len(layers) > 1 or not layers[0].simple:
            from .gpu_composite import Mixer
            self.mixer = Mixer([s.presenter for s in self.streams])
        self.primed = True
        return True

    def paused(self, win, size):
        """Reuse the primed devices without putting a swap chain above editing handles."""
        if not self.stream or not getattr(self.stream, "signal", 0):
            return
        pr, t = win.s.project, win.s.playhead
        view = win.program.view
        if not _eligible(win, t) or view.image is None or win._dragging():
            return
        layers = scene(win.renderer, pr, t, size)
        if (not layers or len(layers) != len(self.streams) or self.key[3] != _keys(layers)
                or any(s.presenter is None for s in self.streams)):
            return
        from .gpu_display import still_image
        from .gpu_composite import Mixer
        from .render import image_view, scope_pixels
        if self.native:
            result = self.native.render(layers, win, 0, present=False)
            self.streams, self.mixer = self.native.active, self.native.mixer
            p = self.stream.presenter
        else:
            self._convert(pr, t, layers, int(self.widget.winId()), size)
            p = self.stream.presenter
            if len(layers) == 1 and layers[0].simple:
                result = p.output_view
            else:
                if self.mixer is None:
                    self.mixer = Mixer([s.presenter for s in self.streams])
                self.mixer.draw(layers, win.renderer, pr, present=False)
                result = self.mixer.result_view
        image = still_image(p, result)
        if not image.isNull():
            from PyQt6.QtCore import Qt
            if image.size() != view.image.size():
                image = image.scaled(view.image.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            view.image = image
            win.last_frame = scope_pixels(image, image_view(image))
            win.scopes.set_frame(win.last_frame)
            win.gpu_preview_status = "FP16 · paused SDR reference"
            view.update()

    def _look_ahead(self, win, size, t):
        horizon = 1.45 if any(s.size[0]*s.size[1] > 1920*1080 for s in self.streams) else .55
        if self.ahead is not None:
            if self.ahead.at - horizon - .1 <= t < self.ahead.at:
                return
            self.cancel_preload()
        if self.scan_at is not None and self.scan_at <= t < self.scan_at + .10:
            return
        self.scan_at = t
        pr = win.s.project
        # Existing + speculative decoders share a four-slot and pixel budget.
        slots = self.streams + self.parked
        if len(self.streams) >= 4:
            return
        until = t + horizon
        for edge in _edges(pr, t, until):
            if playback_frame(pr, edge) in win.previews.valid:
                continue
            layers = scene(win.renderer, pr, edge, size)
            if not layers:
                return
            paths = _keys(layers)
            keep = _prefix(self.key[3], paths)
            if keep == len(paths) or (len(paths) == 1 and paths[0] in self.key[3][1:len(self.streams)]):
                continue
            # A base cut can occur in the middle of a transition on a
            # higher track. Those secondary devices already have both sources.
            base_only = (keep == 0 and len(paths) > 1 and len(paths) == len(self.streams)
                         and paths[1:] == self.key[3][1:len(paths)])
            if (keep == 1 and len(paths) == 2 and len(self.streams) == 3
                    and paths[1] == self.key[3][2]):
                continue
            extra = layers[:1] if base_only else layers[keep:]
            # An inactive suffix can fill the pool just before a base cut.
            # Keep the active layers and any parked prefix needed at this edge.
            needed = max(len(self.streams), keep)
            budget = 2*4096*2160 - sum(x.media.width*x.media.height for x in extra)
            if needed + len(extra) > 4 or sum(s.size[0]*s.size[1] for s in slots[:needed]) > budget:
                return
            if (len(slots) + len(extra) > 4 or sum(s.size[0]*s.size[1] for s in slots) > budget):
                if self.mixer:
                    self.mixer.close()
                    self.mixer = None
                self.key = (*self.key[:3], self.key[3][:needed])
                del self.parked[needed-len(self.streams):]
                # No HWND on a secondary. Queue disposal before opening the
                # replacement so driver teardown never blocks the next frame.
                for unused in slots[needed:]:
                    Preload.pool.submit(unused.close)
            self.ahead = Preload(pr, size, layers, keep, edge, base_only=base_only)
            return

    def can_resume(self, win, size):
        if self.widget is None or not self.streams or self.reason:
            return False
        return self.key[:3] == (id(win.s.project), int(self.widget.winId()), size)

    def _close_scopes(self):
        if self.scopes:
            self.scopes.close()
            self.scopes = None
        self.thumbnail = None

    def _update_scopes(self, win, simple):
        mode = win.scopes.mode.currentIndex() if win.scopes.isVisible() else -1
        thumb = win.lumetri.isVisible()
        if self.scopes and (mode, thumb) != (self.scopes.mode, self.scopes.thumb):
            self._close_scopes()
        if mode < 0 and not thumb:
            return
        from .gpu_scopes import ScopeReader
        p = self.stream.presenter
        if self.scopes is None:
            self.scopes = ScopeReader(p, mode, thumb)
        sample = self.scopes.tick(p.output_view if simple else self.mixer.result_view)
        if sample is not None:
            counts, self.thumbnail = sample
            if counts:
                win.scopes.set_gpu_counts(counts, self.scopes.height)

    def release_cover(self):
        if self.cover:
            widget, stream = self.cover
            self.cover = None
            widget.hide()
            widget.deleteLater()
            stream.detach()
            Preload.pool.submit(stream.close)

    def stop(self, retiring=False):
        self.release_cover()
        self._close_scopes()
        self.cancel_preload()
        if self.native:
            self.native.close()
            self.native = self.mixer = None
            self.streams, self.parked = [], []
        if retiring and self.stream and self.widget is not None:
            # Leave the last frame behind the new surface through its first
            # Present. Otherwise DWM can briefly expose the paused Qt image.
            self.cover = self.widget, self.streams.pop(0)
            self.widget = None
        elif self.widget is not None:
            self.widget.hide()
            self.widget.deleteLater()
            self.widget = None
        self.mixer = None
        streams = self.streams + self.parked
        self.streams, self.parked = [], []
        for stream in streams:
            try:
                if retiring:
                    # Secondary presenters never own a window.
                    self.retired.append(stream)
                else:
                    stream.close()
            except Exception:
                log.exception("Closing D3D11 preview")

    def display(self, win, size):
        start = time.perf_counter()
        self.fault = False
        self.reason = ""
        try:
            if self._draw(win, size):
                self.last_ms = (time.perf_counter()-start)*1000
                return True
            self.reason = self.reason or "Source or output changed"
        except Exception as exc:
            self.fault = True
            self.reason = str(exc) if isinstance(exc, ValueError) else "GPU or decoder failure (" + type(exc).__name__ + ")"
            log.info("D3D11 preview fallback: %s", exc)
        finally:
            # Do not compete with creation of the incoming shared views.
            for stream in self.retired:
                Preload.pool.submit(stream.close)
            self.retired.clear()
        return False

    def _select_streams(self, key, prepared=None):
        # A single bounded stack (active prefix plus parked suffix). Do not
        # publish inactive textures or extend the timeout on every paint.
        count = len(key[3])
        if not self.streams:
            self.key = key
            self.streams = [Stream() for _ in range(count)]
            return True
        if self.key[:3] != key[:3] or self.key[3][0] != key[3][0]:
            return False
        now = time.monotonic()
        if self.key[3][:count] == key[3] and (not self.parked or now < self.park_until):
            if count != len(self.streams):
                slots = self.streams + self.parked
                if not self.parked:
                    large = any(math.prod(getattr(s, "size", (0, 0))) > 1920*1080
                                for s in slots[count:])
                    self.park_until = now + (.45 if large else 2.)
                self.streams, self.parked = slots[:count], slots[count:]
            return True
        # A different source, added layer or expired suffix invalidates the
        # shared views. The base decoder, shader and swap chain stay alive.
        if self.mixer is not None:
            self.mixer.close()
            self.mixer = None
        keep = _prefix(self.key[3], key[3])
        if self.parked and now >= self.park_until:
            keep = min(keep, len(self.streams))
        self.streams.extend(self.parked)
        self.parked.clear()
        while len(self.streams) > keep:
            removed = self.streams.pop()
            # Only secondary devices can be removed here. Their shared
            # views are gone, so release expired decoders off the UI thread.
            Preload.pool.submit(removed.close)
        if prepared:
            self.streams.extend(prepared)
        self.streams.extend(Stream() for _ in range(count - len(self.streams)))
        self.key = key
        return True

    def _convert(self, pr, t, layers, hwnd, size):
        # When Play beats the idle timer, open the last layers while the UI
        # thread initializes the first decoder and its swap chain.
        tail = None
        if (not self.frames and not self.primed and not self.reused and len(layers) > 1
                and not os.getenv("ASTROCUT_CPU_RUNNER")):
            tail = Preload(pr, size, layers, (len(layers)+1)//2, t)
        try:
            for i, layer in enumerate(layers):
                if tail and i == tail.offset:
                    ready = tail.take()
                    self.streams[i:i+len(ready)] = ready
                stream = self.streams[i]
                stream.signal = layer.signal
                stream.tile = layer.tile
                stream.prepare(layer.media, layer.index, hwnd if not i else None, size)
                stream.presenter.convert(stream.frame, layer.curve)
        finally:
            if tail:
                tail.discard()

    def _draw(self, win, size):
        monitor, pr, t = win.program, win.s.project, win.s.playhead
        view = monitor.view
        if not _eligible(win, t):
            self.reason = ("Rendered preview" if playback_frame(pr, t) in win.previews.valid
                           else "Monitor overlay, zoom, trim or playback mode")
            return False
        reasons = []
        layers = scene(win.renderer, pr, t, size, reasons)
        if not layers:
            self.reason = reasons[0] if reasons else "Unsupported preview"
            return False
        if self.widget is None:
            self.widget = (self.surface_factory or _child)(view)
        view.aspect = pr.width / pr.height
        self.widget.setGeometry(view.fit_rect().toRect())
        hwnd = int(self.widget.winId())
        key = (id(pr), hwnd, size, _keys(layers))
        if self.native or (not self.streams and shared_preview(pr)):
            if self.native and self.key[:2] != key[:2]:
                return False
            if self.native and self.native.size != size:
                self._close_scopes()
                self.native.resize(size)
            if not self.native:
                from .gpu_playback import NativeStack
                self.native = NativeStack(size)
                self.native.attach(hwnd)
            if self.key != key:
                self._close_scopes()
            self.key = key
            screen = view.screen()
            interval = composite_interval(pr.clock.fps, screen.refreshRate() if screen else 0,
                                          sum(not x.key_only for x in layers), self.last_ms)
            old_presenter = self.stream.presenter if self.streams else None
            sources = tuple(k[0] for k in key[3]) if layers[0].signal else key[3]
            self.native.render(layers, win, interval, sources=sources)
            if self.native.active[0].presenter is not old_presenter:
                self._close_scopes()
            self.streams = self.native.active
            self.parked = [s for s in self.native.slots if s not in self.streams]
            self.mixer = self.native.mixer
            self.prefetched = self.native.prefetched
            return self._shown(win, size, layers, len(layers) == 1 and layers[0].simple)
        prepared = None
        replace_base = False
        if (self.ahead and self.key and self.key[:3] == key[:3]
                and self.ahead.matches(pr, size, key[3], layers)
                and self.ahead.offset == _prefix(self.key[3], key[3])
                and (not self.parked or time.monotonic() < self.park_until)):
            batch, self.ahead = self.ahead, None
            self.scan_at = None
            prepared = batch.take()
            if prepared:
                replace_base = batch.offset == 0
                self.prefetched += len(prepared)
                if (getattr(batch, "base_only", False) and len(layers) == len(self.streams)
                        and key[3][1:] == self.key[3][1:len(layers)]):
                    if self.mixer:
                        self.mixer.close()
                        self.mixer = None
                    prepared.extend(self.streams[1:])
                    del self.streams[1:]
        elif self.ahead and self.key and self.key[3][:len(layers)] != key[3]:
            self.cancel_preload()
        if (not prepared and len(layers) == 1 and len(self.streams) > 1 and self.key[:3] == key[:3]
                and getattr(self.stream, "signal", 0) != layers[0].signal):
            # The incoming clip of a mixed-transfer dissolve is already decoded.
            # Replace its color targets, keeping codec state and timestamp.
            for i, candidate in enumerate(self.streams[1:], 1):
                previous = self.key[3][i]
                current = key[3][0]
                if ((previous[0] if candidate.signal else previous) ==
                        (current[0] if layers[0].signal else current)
                        and 0 <= layers[0].index - candidate.index <= 8):
                    if self.mixer:
                        self.mixer.close()
                        self.mixer = None
                    candidate.retarget(layers[0].signal, size)
                    prepared = [self.streams.pop(i)]
                    replace_base = True
                    self.prefetched += 1
                    break
        if self.stream and getattr(self.stream, "signal", 0) != layers[0].signal and not replace_base:
            # Enter or leave a wide scene on a fresh HWND even if the base file is unchanged.
            self.stop(retiring=True)
            self.widget = (self.surface_factory or _child)(view)
            self.widget.setGeometry(view.fit_rect().toRect())
            hwnd = int(self.widget.winId())
            key = id(pr), hwnd, size, key[3]
        # At the end of an A/B dissolve, B is already open as a secondary.
        # Retire A's HWND, but retain B's current decoder and PTS.
        if (not prepared and len(layers) == 1 and len(self.streams) > 1 and self.key[:3] == key[:3]
                and (self.key[3][0] != key[3][0] or not 0 <= layers[0].index-self.stream.index <= 8)):
            for i in range(1, len(self.streams)):
                if self.key[3][i] == key[3][0] and 0 <= layers[0].index-self.streams[i].index <= 8:
                    if self.mixer:
                        self.mixer.close()
                        self.mixer = None
                    prepared = [self.streams.pop(i)]
                    replace_base = True
                    break
        if (not prepared and len(layers) == 2 and len(self.streams) == 3
                and self.key[:3] == key[:3] and self.key[3][0] == key[3][0]
                and self.key[3][1] != key[3][1] and self.key[3][2] == key[3][1]
                and 0 <= layers[1].index-self.streams[2].index <= 8):
            # Drop the outgoing overlay and keep its already decoded partner.
            if self.mixer:
                self.mixer.close()
                self.mixer = None
            prepared = [self.streams.pop()]
        if replace_base:
            # A flip-model chain owns its HWND. Overlap the two surfaces.
            self.stop(retiring=True)
            self.streams = prepared + [Stream() for _ in range(len(layers)-len(prepared))]
            self.widget = (self.surface_factory or _child)(view)
            self.widget.setGeometry(view.fit_rect().toRect())
            hwnd = int(self.widget.winId())
            self.key = id(pr), hwnd, size, key[3]
            self.stream.attach(hwnd)
        elif not self._select_streams(key, prepared):
            return False
        first = self.streams[0]
        simple = len(layers) == 1 and layers[0].simple
        if simple:
            x = layers[0]
            first.signal = x.signal
            first.show(x.media, x.index, x.curve, hwnd, size)
        else:
            from .gpu_composite import Mixer
            self._convert(pr, t, layers, hwnd, size)
            if self.mixer is None:
                self.mixer = Mixer([s.presenter for s in self.streams])
            screen = view.screen()
            interval = composite_interval(pr.clock.fps, screen.refreshRate() if screen else 0,
                                          sum(not x.key_only for x in layers), self.last_ms)
            self.mixer.draw(layers, win.renderer, pr, interval=interval, playback=True)
        return self._shown(win, size, layers, simple)

    def _shown(self, win, size, layers, simple):
        view, pr, t, first = win.program.view, win.s.project, win.s.playhead, self.stream
        self._update_scopes(win, simple)
        if not self.widget.isVisible():
            self.widget.show()
            if self.cover:
                self.widget.raise_()
        elif self.cover:
            self.release_cover()
        view.image = view.box = view.pivot = None
        win.last_frame = self.thumbnail
        view.render_size = size
        view.native = pr.width, pr.height
        self.adapter = getattr(getattr(first, "presenter", None), "adapter_name", "")
        self.display_mode = getattr(getattr(first, "presenter", None), "display_mode", "SDR")
        overlays = sum(len(x.overlays) for x in layers)
        pool = getattr(getattr(first, "presenter", None), "pool", None)
        win.renderer.stats = {"layers": len(layers)+overlays, "decoded": len(layers), "gpu": True,
                              "adapter": self.adapter, "overlays": overlays,
                              "pool": pool.stats() if pool else None}
        self.frames += 1
        try:
            if self.native:
                self.native.lookahead(win, t)
            elif not self.cover and not os.getenv("ASTROCUT_CPU_RUNNER"):
                self._look_ahead(win, size, t)
        except Exception:
            # Speculation must never invalidate a successfully presented frame.
            if self.native:
                self.native.warm_errors += 1
            log.debug("GPU cut planning failed", exc_info=True)
        self.reason = ""
        return True
