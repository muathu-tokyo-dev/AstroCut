"""Optional Windows Program playback. Unsupported scenes use the regular renderer."""
from dataclasses import dataclass
import logging
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import effects, playback, video_format
from .color import is_identity
from .model import MASK_DEFAULT
from .preview import playback_frame

IDENTITY = bytes(range(256))
log = logging.getLogger(__name__)


def requested():
    from PyQt6.QtWidgets import QApplication
    return (os.name == "nt" and QApplication.platformName() == "windows"
            and not os.getenv("ASTROCUT_CPU_RUNNER") and playback.hw_enabled())


@dataclass(frozen=True)
class Layer:
    media: object
    index: int
    curve: bytes
    opacity: float
    mask: dict | None
    sigma: float
    axes: str
    repeat: bool
    blur_mask: dict | None

    @property
    def simple(self):
        return self.opacity == 1 and not self.mask and self.sigma < .3


def _layer(renderer, project, t, clip, mods, size):
    m = project.media.get(clip.path)
    if (not playback.streamable(clip) or not m or m.offline or m.vcodec not in ("h264", "hevc")
            or not os.path.isfile(clip.path) or m.native_fps or video_format.fields(m)
            or (not clip.fit and (m.width, m.height) != (project.width, project.height))
            or video_format.source_par(m) != 1 or m.width * project.height != m.height * project.width
            or not (0 < m.fps <= 120) or not (0 < m.width <= 4096 and 0 < m.height <= 4096)
            or m.video_format.get("color_transfer") in ("smpte2084", "arib-std-b67")
            or clip.track_matte or clip.blend != "normal" or not is_identity(clip.lumetri)
            or clip.speed != 1 or clip.remap != 1 or mods.moved or mods.overlay or mods.opacity != 1
            or clip.trans_in or clip.trans_out or clip.spatial
            or any(k != "opacity" and not k.startswith(("fx:", "mask:")) for k in clip.keyframes)
            or (clip.scale, clip.rotation, clip.pos_x, clip.pos_y, clip.anchor_x, clip.anchor_y)
            != (1., 0., .5, .5, .5, .5)):
        return None
    tk = min(max(t, clip.start), clip.end - 1e-4)
    stack = effects.active(clip)
    sigma, axes, repeat, blur_mask = 0., "both", False, None
    if stack and stack[-1]["type"] == "gaussian_blur":
        blur = stack.pop()
        params = effects.resolved_params(clip, blur, tk)
        sigma = params["blurriness"] * size[1] / (2*project.height)
        axes, repeat = params["dimensions"], params["repeat_edges"]
        blur_mask = clip.fx_mask_at(blur, tk)
        # Above six, effects._blur changes resolution before filtering.
        if not 0 <= sigma <= 6 or axes not in ("both", "h", "v"):
            return None
    if any(e.get("mask") or e["type"] not in effects._BYTE_TONES for e in stack):
        return None
    mask = {**MASK_DEFAULT, **clip.mask_at(tk)} if clip.mask else None
    if any(mk and mk["shape"] not in ("ellipse", "rect") for mk in (mask, blur_mask)):
        return None
    steps = tuple((e["type"], tuple(effects.resolved_params(clip, e, tk).items()), None) for e in stack)
    lut = effects._tone_lut(steps).tobytes() if steps else IDENTITY
    index = math.floor(renderer.source_time(project, clip, t) * m.fps + 1e-6)
    opacity = max(0., min(1., clip.value("opacity", tk)))
    return Layer(m, index, lut, opacity, mask, sigma, axes, repeat, blur_mask)


def scene(renderer, project, t, size):
    """Bottom-to-top layers. Never render a partial stack on failure."""
    if renderer.export or renderer.use_proxy or project.settings.get("sdr709"):
        return None
    layers, matte = renderer._layers(project, t)
    if not 1 <= len(layers) <= 4 or matte:
        return None
    result = []
    for clip, mods in layers:
        item = _layer(renderer, project, t, clip, mods, size)
        if item is None:
            return None
        result.append(item)
    if sum(x.media.width*x.media.height for x in result) > 2*4096*2160:
        return None
    return result


def plan(renderer, project, t):
    """Single uncomposited frame used by the decoder benchmark."""
    items = scene(renderer, project, t, (project.width, project.height))
    if items and len(items) == 1 and items[0].simple:
        x = items[0]
        return x.media, x.index, x.curve


class Stream:
    """One private decoder. Ownership transfers only after worker completion."""
    def __init__(self):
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

    def prepare(self, media, index, hwnd, size):
        from .gpu_d3d11 import Presenter
        first = self.container is None
        if first:
            self.open(media, index)
        elif (self.path != media.path or self.size != (media.width, media.height)
              or self.output != (hwnd, size) or abs(float(self.rate) - media.fps) > .001):
            raise ValueError("Source or target changed")
        elif index < self.index or index > self.index + 8:
            self._seek(index)
        deadline = time.perf_counter() + (.25 if self.index < 0 else .05)
        while self.index < index:
            frame = next(self.decoder)
            if frame.pts is None or (frame.width, frame.height) != self.size:
                raise ValueError("Missing timestamp or resolution change")
            pos = float(frame.pts * frame.time_base * self.rate)
            n = round(pos)
            if (abs(pos - n) > .05 or n > index or n < 0 or
                    (self.index >= 0 and n != self.index + 1) or time.perf_counter() > deadline):
                raise ValueError("Discontinuous or late GPU frame")
            self.frame, self.index = frame, n
        if first:
            self.output = hwnd, size
            self.presenter = Presenter(self.frame, hwnd, *size)

    def detach(self):
        # DXGI resources belong to the UI. Codec destruction after a cut can
        # take another frame, so hand the detached decoder to the same worker.
        if self.presenter:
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
    for flag in ("WA_NativeWindow", "WA_OpaquePaintEvent", "WA_PaintOnScreen",
                 "WA_NoSystemBackground", "WA_TransparentForMouseEvents"):
        widget.setAttribute(getattr(Qt.WidgetAttribute, flag))
    return widget


class Preload:
    """One cancellable batch. Only the worker touches its private devices until take()."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu-preroll")

    def __init__(self, project, size, layers, offset, at):
        self.at = at
        self.offset = offset
        self.paths = tuple(playback.source_key(x.media.path) for x in layers)
        self.target = id(project), project.seq_id, size
        self.indices = tuple(x.index for x in layers)
        mix = len(layers) > 1 or not layers[0].simple
        self.jobs = []
        for x in layers[offset:]:
            spec = DecodeSource(x.media.path, x.media.width, x.media.height, x.media.fps)
            self.jobs.append(self.pool.submit(self._prepare, size, spec, x.index, x.curve, mix))

    @staticmethod
    def _prepare(size, media, index, curve, mix):
        stream = Stream()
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
                or win.scopes.isVisible() or win.lumetri.isVisible()
                or playback_frame(win.s.project, t) in win.previews.valid)


def _prefix(paths, incoming):
    for i, (old, new) in enumerate(zip(paths, incoming)):
        if old != new:
            return i
    return min(len(paths), len(incoming))


class ProgramGPU:
    def __init__(self):
        self.widget = self.mixer = self.key = None
        self.streams = []
        self.parked = []
        self.park_until = 0.
        self.frames = 0
        self.reused = self.primed = False
        self.prefetched = 0
        self.ahead = self.scan_at = None
        self.retired = []
        self.reason = ""

    @property
    def stream(self):
        return self.streams[0] if self.streams else None

    def cancel_preload(self):
        if self.ahead is not None:
            self.ahead.discard()
            self.ahead = None
        self.scan_at = None

    def prime(self, win, size):
        """Snapshot a stopped timeline. Never pass mutable project state to the worker."""
        pr, t = win.s.project, win.s.playhead
        layers = scene(win.renderer, pr, t, size) if _eligible(win, t) else None
        if not layers:
            return False
        self.ahead = Preload(pr, size, layers, 0, t)
        return True

    def current(self, win, size):
        pr, t = win.s.project, win.s.playhead
        layers = scene(win.renderer, pr, t, size) if _eligible(win, t) else None
        if not layers:
            return False
        paths = tuple(playback.source_key(x.media.path) for x in layers)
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
        paths = tuple(playback.source_key(x.media.path) for x in layers)
        if not self.ahead.matches(pr, size, paths, layers):
            return False
        batch, self.ahead = self.ahead, None
        self.streams = batch.take()
        if not self.streams:
            return False
        self.widget = _child(win.program.view)
        hwnd = int(self.widget.winId())
        self.key = (id(pr), hwnd, size, paths)
        self.stream.attach(hwnd)
        if len(self.streams) < len(layers):
            self.streams.extend(Stream() for _ in range(len(layers)-len(self.streams)))
        elif len(layers) > 1 or not layers[0].simple:
            from .gpu_composite import Mixer
            self.mixer = Mixer([s.presenter for s in self.streams])
        self.primed = True
        return True

    def _look_ahead(self, win, size, t):
        if self.ahead is not None:
            if self.ahead.at - .65 <= t < self.ahead.at:
                return
            self.cancel_preload()
        if self.scan_at is not None and self.scan_at <= t < self.scan_at + .10:
            return
        self.scan_at = t
        pr = win.s.project
        # Existing + speculative decoders share a four-slot and pixel budget.
        slots = self.streams + self.parked
        if len(slots) >= 4:
            return
        until = t + .55
        idx = pr._frame_index
        clips = idx.cuts(t, until, 0., ()) if idx is not None and idx.window else pr.clips
        edges = sorted({edge for c in clips if c.kind == "video" and c.enabled
                        for edge in (c.start, c.end) if t + 1e-9 < edge <= until})
        for edge in edges[:4]:
            if playback_frame(pr, edge) in win.previews.valid:
                continue
            layers = scene(win.renderer, pr, edge, size)
            if not layers:
                return
            paths = tuple(playback.source_key(x.media.path) for x in layers)
            keep = _prefix(self.key[3], paths)
            if keep == len(paths):
                continue
            extra = layers[keep:]
            if (len(slots) + len(extra) <= 4 and
                    sum(s.size[0]*s.size[1] for s in slots)
                    + sum(x.media.width*x.media.height for x in extra) <= 2*4096*2160):
                self.ahead = Preload(pr, size, layers, keep, edge)
            return

    def can_resume(self, win, size):
        if self.widget is None or not self.streams or self.reason:
            return False
        return self.key[:3] == (id(win.s.project), int(self.widget.winId()), size)

    def stop(self, retiring=False):
        self.cancel_preload()
        if self.widget is not None:
            self.widget.hide()
            self.widget.deleteLater()
            self.widget = None
        self.mixer = None
        streams = self.streams + self.parked
        self.streams, self.parked = [], []
        for stream in streams:
            try:
                if retiring:
                    stream.detach()
                    self.retired.append(stream)
                else:
                    stream.close()
            except Exception:
                log.exception("Closing D3D11 preview")

    def display(self, win, size):
        try:
            if self._draw(win, size):
                return True
            self.reason = "Unsupported preview"
        except Exception as exc:
            self.reason = str(exc) or type(exc).__name__
            log.info("D3D11 preview fallback: %s", self.reason)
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
                    self.park_until = now + 2.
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
            if prepared:
                removed.detach()
                self.retired.append(removed)
            else:
                removed.close()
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
                stream.prepare(layer.media, layer.index, hwnd if not i else None, size)
                stream.presenter.convert(stream.frame, layer.curve)
        finally:
            if tail:
                tail.discard()

    def _draw(self, win, size):
        monitor, pr, t = win.program, win.s.project, win.s.playhead
        view = monitor.view
        if not _eligible(win, t):
            return False
        layers = scene(win.renderer, pr, t, size)
        if not layers:
            return False
        if self.widget is None:
            self.widget = _child(view)
        view.aspect = pr.width / pr.height
        self.widget.setGeometry(view.fit_rect().toRect())
        hwnd = int(self.widget.winId())
        key = (id(pr), hwnd, size, tuple(playback.source_key(x.media.path) for x in layers))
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
        elif self.ahead and self.key and self.key[3][:len(layers)] != key[3]:
            self.cancel_preload()
        if replace_base:
            # A flip-model chain owns its HWND. Retire both before changing base.
            self.stop(retiring=True)
            self.streams = prepared + [Stream() for _ in range(len(layers)-len(prepared))]
            self.widget = _child(view)
            self.widget.setGeometry(view.fit_rect().toRect())
            hwnd = int(self.widget.winId())
            self.key = id(pr), hwnd, size, key[3]
            self.stream.attach(hwnd)
        elif not self._select_streams(key, prepared):
            return False
        first = self.streams[0]
        if len(layers) == 1 and layers[0].simple:
            x = layers[0]
            first.show(x.media, x.index, x.curve, hwnd, size)
        else:
            from .gpu_composite import Mixer
            self._convert(pr, t, layers, hwnd, size)
            if self.mixer is None:
                self.mixer = Mixer([s.presenter for s in self.streams])
            self.mixer.draw(layers)
        if not self.widget.isVisible():
            self.widget.show()
        view.image = view.box = view.pivot = win.last_frame = None
        view.render_size = size
        view.native = pr.width, pr.height
        win.renderer.stats = {"layers": len(layers), "decoded": len(layers), "gpu": True}
        self.frames += 1
        try:
            if not os.getenv("ASTROCUT_CPU_RUNNER"):
                self._look_ahead(win, size, t)
        except Exception:
            # Speculation must never invalidate a successfully presented frame.
            log.debug("GPU cut planning failed", exc_info=True)
        self.reason = ""
        return True
