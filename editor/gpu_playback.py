"""One D3D11VA session and a stable Program window across 4K cuts.

The preroll worker may build an unattached stack. From the first attachment
onwards only the UI thread uses the immediate context. Never decode into an
active slot speculatively.
"""
import ctypes as c
import logging
import time

from . import playback
from .gpu_composite import Mixer
from .gpu_d3d11 import P, RGBA, Presenter, ResourcePool, check, method, residency
from .gpu_decode import Decoder, Device
from .gpu_display import hdr_enabled

log = logging.getLogger(__name__)


def power_source():
    """Read AC state only. Leave all Windows power settings unchanged."""
    status = (c.c_ubyte*12)()
    if c.windll.kernel32.GetSystemPowerStatus(status) and status[0] in (0, 1):
        return status[0]
    return None


class Output(Presenter):
    """Own the display independently of the current source and its signal."""
    def __init__(self, device, hwnd, size):
        self.dev = device.gpu
        self.refs = []
        self.width, self.height = size
        self.target_format = 10
        self.next_check = self.presents = self.switches = 0
        self.hwnd = hwnd
        self.floating = False
        self.hdr = 0
        self.display_mode = ""
        try:
            self.ctx = self._make(method(self.dev, 40, None, P))
            self.attach(hwnd)
            self.refresh()
        except BaseException:
            self.close()
            raise

    def refresh(self):
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 1.
        wide = hdr_enabled(self.chain)
        if wide == self.floating:
            return
        # Only a desktop output change may require a different chain format.
        self.detach_window()
        method(self.ctx, 111, None)()
        self.hdr = 16 if wide else 0
        self.attach(self.hwnd)
        self.floating = wide
        self.switches += 1

    def show(self, p, result, view, interval, direct):
        self.hdr = p.hdr
        if direct:
            self.display_mode = ("FP16 " + ("PQ" if p.hdr == 16 else "HLG") + " → SDR tone map"
                                 if p.hdr else "SDR")
        elif p.target_format == 10 or self.display.floating:
            # Display uses the active compute bindings and a stable output UAV.
            self.update, self.set_shader, self.set_params = p.update, p.set_shader, p.set_params
            self.bind, self.bind_out, self.dispatch = p.bind, p.bind_out, p.dispatch
            result = self.display.map(self, view)
            source = {16: "PQ", 18: "HLG", 0: "SDR"}[p.hdr]
            mode = "HDR scRGB" if self.display.wide else "SDR tone map" if p.hdr else "SDR"
            self.display_mode = f"FP16 {source} → {mode}"
            if result is not self.back:
                p.copy(self.back, result)
        else:
            p.copy(self.back, result)
        p.adapter_name = self.adapter_name
        p.display_mode = self.display_mode if p.target_format == 10 else "SDR"
        check(self.present(interval, 0))
        self.presents += 1

    def close(self):
        self.detach_window()
        self.release_since(0)


class NativeStack:
    def __init__(self, size):
        self.size = size
        self.device = Device()
        # One mixer runs at a time. Only its scratch outputs and constants
        # can be shared. Decoder pictures and their conversion targets stay private.
        self.mix_pools = {}
        self.direct_sdr = self.rebinds = self.resizes = 0
        self.slots = []
        self.active = []
        self.output = self.mixer = self.pending = None
        self.scan = self.planned = None
        self.upcoming = []
        self.reserved = []
        self.pressure_limit = 3
        self.opens = self.prefetched = self.evictions = self.direct = 0
        self.frames = self.warm_errors = 0
        self.pressure = False
        self.local_ratio = 0.
        self.power = None
        self.power_changes = self.settle_until = 0
        self.trim_due = 0

    def attach(self, hwnd):
        self.output = Output(self.device, hwnd, self.size)

    def resize(self, size):
        """Rebuild only size-dependent views, leaving demux and decode live."""
        output = self.output
        if self.mixer:
            self.mixer.close()
            self.mixer = None
        for s in self.slots:
            if s.presenter:
                s.presenter.close()
                s.presenter = None
        for pool in self.mix_pools.values():
            pool.close()
        self.mix_pools.clear()
        self.scan = self.planned = self.pending = None
        self.upcoming.clear()
        self.reserved.clear()
        output.detach_window()
        method(output.ctx, 111, None)()
        self.size = size
        output.width, output.height = size
        output.hdr = 16 if output.floating else 0
        output.attach(output.hwnd)
        self.resizes += 1

    def _remove(self, s):
        self.slots.remove(s)
        if s in self.reserved:
            self.reserved.remove(s)
        if self.pending and s is self.pending[0]:
            self.pending = None
        s.close()
        self.evictions += 1

    def _acquire(self, layer, reserved, *, speculative=False, key=None):
        media = layer.media
        if key is None:
            key = playback.source_key(media.path)
        free = [s for s in self.slots if s not in reserved]
        choices = [s for s in free if s.key == key]
        if choices:
            def score(s):
                near = 0 <= layer.index-s.index <= 8
                configured = (s.presenter is not None and s.signal == layer.signal
                              and s.presenter.tile == layer.tile)
                return (not near, abs(layer.index-s.index) if near else 0,
                        not configured, s not in self.active)
            return min(choices, key=score)
        if self.pressure and speculative:
            return
        if speculative:
            # Prefer an inactive decoder with ready conversion resources.
            # Never replace a different upcoming layer at the same edit.
            keep = {x.media.path for x in self.upcoming}
            candidates = [s for s in free if s not in self.active and s.path != media.path
                          and s.path not in keep and s.size == (media.width, media.height)]
            candidates.sort(key=lambda s: not (s.presenter and s.signal == layer.signal
                                               and s.presenter.tile == layer.tile))
            reused = Decoder.switch_idle(candidates, media)
            if reused:
                reused.key = key
                self.rebinds += 1
                return reused
        # Active inputs still share the original two-UHD limit. Accommodate
        # simultaneous same-source jumps on both tracks when budget permits.
        limit = self.pressure_limit*4096*2160
        while (len(self.slots) >= 6 or media.width*media.height
               + sum(x.size[0]*x.size[1] for x in self.slots) > limit):
            if not free:
                if speculative:
                    return
                raise ValueError("No decoder slot available")
            self._remove(free.pop(0))
        s = Decoder(self.device, media)
        s.lib.astro_preview_pool(s.ptr)
        s.key = key
        s.warmed = False
        s.signal = 0
        self.slots.append(s)
        self.opens += 1
        return s

    def _configure(self, s, x):
        p = s.presenter
        if (p and (s.signal != x.signal or p.tile != x.tile or p.source != s.frame.texture)):
            p.close()
            s.presenter = None
        if not s.presenter:
            s.signal = x.signal
            s.presenter = Presenter(s.frame, None, *self.size, fp16=bool(x.signal),
                                    hdr=x.signal if x.signal in (16, 18) else 0, tile=x.tile)
            p = s.presenter
            p.preview_only = True
            if not x.tile:
                if p.target_format not in self.mix_pools:
                    self.mix_pools[p.target_format] = ResourcePool()
                p.mix_pool = self.mix_pools[p.target_format]

    def select(self, layers, sources=None):
        if self.frames % 8 == 0:
            source = power_source()
            if source is not None:
                if self.power is not None and self.power != source:
                    self.power_changes += 1
                    self.settle_until = time.monotonic()+1.5
                self.power = source
        if self.frames % 30 == 0:
            info = residency(self.device.gpu)
            if info.get("local_budget"):
                # Two active UHD pictures can both restart while two other
                # source formats are parked. A fifth slot alone thrashes all
                # three formats at each repeating two-layer edit.
                budget = info["local_budget"]
                self.local_ratio = info["local"]/budget
                self.pressure_limit = 6 if budget >= 6*1024**3 else 5 if budget >= 4*1024**3 else 3
                self.pressure = self.local_ratio >= (.56 if self.pressure else .71)
                if self.pressure:
                    self.trim_due = self.frames
        # The UI has already checked the file signature for this frame.
        # Keep the common continuous case out of the slot search.
        if sources and not self.pressure and len(layers) == len(self.active) == 1:
            x, s = layers[0], self.active[0]
            if (s.key == sources[0] and 0 <= x.index-s.index <= 8
                    and s.signal == x.signal and s.presenter and s.presenter.tile == x.tile):
                s.read(x.media, x.index, fp16=bool(x.signal))
                if s.presenter.source != s.frame.texture:
                    if self.mixer:
                        self.mixer.close()
                        self.mixer = None
                    self._configure(s, x)
                return
        selected = []
        for i, x in enumerate(layers):
            s = self._acquire(x, selected, key=sources[i] if sources else None)
            selected.append(s)
            if s.warmed:
                if 0 <= x.index-s.index <= 8:
                    self.prefetched += 1
                s.warmed = False
            if self.pending and self.pending[0] is s:
                self.pending = None
            s.read(x.media, x.index, fp16=bool(x.signal))
        changed = (self.active != selected or any(not s.presenter or s.signal != x.signal
                   or s.presenter.tile != x.tile or s.presenter.source != s.frame.texture
                   for s, x in zip(selected, layers)))
        if changed and self.mixer:
            self.mixer.close()
            self.mixer = None
        self.active = selected
        for s, x in zip(selected, layers):
            self.slots.remove(s)
            self.slots.append(s)
            self._configure(s, x)
        if self.pressure and self.frames >= self.trim_due:
            # Avoid closing several UHD decoder arrays on one deadline.
            # Critical pressure still reclaims all idle arrays immediately.
            for s in self.slots[:]:
                if s not in selected:
                    self._remove(s)
                    if self.local_ratio < .88:
                        self.trim_due = self.frames+30
                        break

    def render(self, layers, win, interval, *, present=True, sources=None):
        self.select(layers, sources)
        p = self.active[0].presenter
        simple = len(layers) == 1 and layers[0].simple
        target = None
        if present:
            self.output.refresh()
            if (simple and (p.target_format == RGBA or (p.hdr and p.transfer in (16, 18)))
                    and not self.output.display.floating and self.output.display.texture is self.output.back
                    and not win.scopes.isVisible() and not win.lumetri.isVisible()):
                target = self.output.display.target
                if p.hdr:
                    self.direct += 1
                else:
                    self.direct_sdr += 1
        for i, (s, x) in enumerate(zip(self.active, layers)):
            s.presenter.convert(s.frame, x.curve, screen=target if i == 0 else None)
        if simple:
            result, view = p.output, p.output_view
        else:
            if not self.mixer:
                self.mixer = Mixer([s.presenter for s in self.active])
            self.mixer.draw(layers, win.renderer, win.s.project, present=False, playback=True)
            result, view = self.mixer.result, self.mixer.result_view
        if present:
            self.output.show(p, result, view, interval, target is not None)
            self.frames += 1
        return view

    def preroll(self, future, mix_signal=None):
        """Use the detached startup window for a bounded first decode."""
        until = time.monotonic()+.95
        for x in future:
            if self.pressure or len(self.slots) >= self.pressure_limit or time.monotonic() > until:
                break
            s = None
            try:
                s = self._acquire(x, self.slots, speculative=True)
                if s and s.read(x.media, x.index, fp16=bool(x.signal), packet_budget=32):
                    self._configure(s, x)
                    s.presenter.convert(s.frame, x.curve)
                    s.warmed = True
            except Exception:
                if s:
                    self._remove(s)
                self.warm_errors += 1
                log.debug("Initial GPU decode unavailable", exc_info=True)

        if mix_signal is not None and not self.pressure:
            p = next((s.presenter for s in self.slots if s.presenter and not s.presenter.tile
                      and s.signal == mix_signal), None)
            if p:
                try:
                    # Prime the first layer pass on this device before Play.
                    mixer = Mixer([p])
                    try:
                        mixer.scratch(1)
                    finally:
                        mixer.close()
                except Exception:
                    self.warm_errors += 1
                    log.debug("Mixer warmup unavailable", exc_info=True)

    def lookahead(self, win, t):
        from .gpu_preview import _edges, scene
        if time.monotonic() < self.settle_until and not self.pending:
            return
        if self.pressure:
            self.upcoming.clear()
            self.reserved.clear()
            return
        if self.planned is not None and not t < self.planned <= t+1.6:
            self.upcoming.clear()
            self.reserved.clear()
            self.planned = self.pending = None
        if not self.pending and self.upcoming:
            x = self.upcoming.pop(0)
            s = self._acquire(x, self.active+self.reserved, speculative=True)
            if s:
                self.reserved.append(s)
                self.pending = s, x, self.planned
            return
        if self.pending:
            s, x, at = self.pending
            if not t < at <= t+1.6 or s in self.active:
                self.pending = None
                return
            try:
                packets = 1 if time.monotonic() < self.settle_until and at-t > .4 else 2
                if s.read(x.media, x.index, fp16=bool(x.signal), packet_budget=packets):
                    self._configure(s, x)
                    s.presenter.convert(s.frame, x.curve)
                    self.pending = None
                    s.warmed = True
            except Exception:
                self._remove(s)
                raise
            return
        if self.planned is not None:
            return
        if self.scan is not None and self.scan <= t < self.scan+.12:
            return
        self.scan = t
        pr = win.s.project
        for edge in _edges(pr, t, t+1.35):
            if self.planned == edge:
                continue
            layers = scene(win.renderer, pr, edge, self.size)
            if not layers:
                return
            previous = scene(win.renderer, pr, max(0., edge-1/pr.clock.fps), self.size) or ()
            # Include same-file jumps. A source key alone cannot identify
            # an edit which jumps back to a distant in-point.
            for x in layers:
                match = next((old for old in previous if old.media.path == x.media.path
                              and 0 <= x.index-old.index <= 8), None)
                if match is not None:
                    previous.remove(match)
                elif (x.index == 0 and len(layers) == len(previous) == 1 and x.simple
                      and previous[0].media.path == x.media.path and previous[0].signal == x.signal
                      and not x.signal):
                    # A clean SDR rewind needs only a keyframe flush. Avoid a
                    # second 4K decoder and its surface array for that cut.
                    continue
                else:
                    self.upcoming.append(x)
            if self.upcoming:
                self.planned = edge
                return

    def close(self):
        if self.mixer:
            self.mixer.close()
        if self.output:
            self.output.close()
        for s in self.slots:
            s.close()
        self.slots.clear()
        for pool in self.mix_pools.values():
            pool.close()
        self.mix_pools.clear()
        self.device.close()
