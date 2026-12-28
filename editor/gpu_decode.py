"""Job-local D3D11 decode. PyAV demuxes packets, libavcodec owns each decoder surface."""
import ctypes as c
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import time

from .gpu_d3d11 import P, Presenter

I, L, S = c.c_int, c.c_int64, c.c_char_p
NOPTS = -(1 << 63)


def check(rc):
    if rc < 0:
        raise RuntimeError(f"Native export error {rc} (0x{rc & 0xffffffff:08x})")


@lru_cache(maxsize=1)
def libraries():
    import av
    directory = Path(av.__file__).resolve().parent.parent / "av.libs"

    def module(name):
        path, = directory.glob(name + "-*.dll")
        return c.CDLL(str(path))

    lib = c.CDLL(str(Path(__file__).with_name("astro_export.dll")))
    lib.astro_device.argtypes = [P, P, P, P]
    lib.astro_decoder.argtypes = [P, P, S, S, I, I, I, I, I]
    lib.astro_preview_pool.argtypes = [P]
    lib.astro_preview_pool.restype = None
    lib.astro_feed.argtypes = [P, P, I, L, L]
    lib.astro_decode.argtypes = [P, P]
    lib.astro_flush.argtypes = [P]
    lib.astro_flush.restype = None
    lib.astro_open_v2.argtypes = [P, P, P, P, S, c.c_size_t, S, I, I, I, I, P, I, I, I]
    lib.astro_send.argtypes = [P, P, L]
    lib.astro_copy8.argtypes = [P, P, I, L]
    lib.astro_copy10.argtypes = [P, P, I, L]
    lib.astro_receive_v2.argtypes = [P, P, P, P, P]
    lib.astro_close.argtypes = [P]
    lib.astro_close.restype = None
    return lib, module("avutil-60"), module("avcodec-62")


class Device:
    def __init__(self):
        self.lib, util, codec = libraries()
        self.ptr, self.gpu = P(), P()
        try:
            check(self.lib.astro_device(c.byref(self.ptr), util._handle, codec._handle, c.byref(self.gpu)))
        except BaseException:
            self.close()
            raise

    def close(self):
        self.lib.astro_close(self.ptr)
        self.ptr = P()


@dataclass(frozen=True)
class Frame:
    texture: int
    slice: int
    pts: int
    width: int
    height: int
    colorspace: int
    color_range: int
    color_trc: int
    primaries: int
    depth: int


class Decoder:
    """A Frame is valid only until the next receive or flush on this decoder."""
    def __init__(self, device, media):
        import av
        self.lib, self.ptr = device.lib, P()
        self.index = -1
        self.frame = self.presenter = self.packets = None
        self.path = media.path
        self.container = av.open(self.path)
        try:
            self.stream = st = self.container.streams.video[0]
            cc = st.codec_context
            self.rate = st.average_rate
            self.size = media.width, media.height
            if (st.start_time not in (None, 0) or not self.rate or not st.time_base
                    or abs(float(self.rate) - media.fps) > .001
                    or (st.base_rate and self.rate != st.base_rate)
                    or cc.name not in ("h264", "hevc") or st.sample_aspect_ratio not in (None, 1)
                    or (cc.width, cc.height) != self.size or int(st.metadata.get("rotate", 0))):
                raise ValueError("Unsupported timing, geometry or codec")
            extra = cc.extradata or b""
            check(self.lib.astro_decoder(c.byref(self.ptr), device.ptr, cc.name.encode(), extra,
                                         len(extra), st.time_base.numerator, st.time_base.denominator,
                                         *self.size))
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _config(st):
        cc = st.codec_context
        extra = cc.extradata
        if (cc.name not in ("h264", "hevc") or not extra or extra[0] != 1
                or cc.codec_tag not in ("avc1", "hvc1", "hev1")
                or st.start_time not in (None, 0) or not st.time_base or not st.average_rate
                or (st.base_rate and st.average_rate != st.base_rate)
                or st.sample_aspect_ratio not in (None, 1) or int(st.metadata.get("rotate", 0))):
            return None
        return (cc.name, cc.codec_tag, extra, cc.width, cc.height, st.time_base, st.average_rate,
                cc.pix_fmt, cc.color_trc, cc.color_primaries, cc.colorspace, cc.color_range)

    @classmethod
    def switch_idle(cls, candidates, media):
        """Reuse a flushed preview decoder for a matching MP4 configuration.

        Never retarget an active layer or an export decoder. Timestamp and
        decoded-signal checks remain in read(), including the first packet.
        """
        import av
        if not candidates:
            return None
        incoming = av.open(media.path)
        try:
            st = incoming.streams.video[0]
            config = cls._config(st)
            if (not config or abs(float(st.average_rate)-media.fps) > .001
                    or config[3:5] != (media.width, media.height)):
                return None
            for s in candidates:
                if cls._config(s.stream) != config:
                    continue
                s.lib.astro_flush(s.ptr)
                s.frame = s.packets = s._seeking = None
                s.index = -1
                if s.presenter:
                    s.presenter.converted_frame = None
                s.path, s.stream = media.path, st
                s.container, incoming = incoming, s.container
                s.warmed = False
                return s
        finally:
            incoming.close()

    def read(self, media, index, *, fp16=False, packet_budget=None):
        """Return False only for incremental preroll. No graphics or window ownership."""
        if self.size != (media.width, media.height) or abs(float(self.rate)-media.fps) > .001:
            raise ValueError("Source changed within export")
        if (self.packets is None or index < self.index
                or index > self.index+8 and getattr(self, "_seeking", None) != index):
            self._seeking = index
            if index or self.packets is not None:
                self.container.seek(int(index/(self.rate*self.stream.time_base)), stream=self.stream)
                self.lib.astro_flush(self.ptr)
            self.packets = self.container.demux(self.stream)
            self.index = -1
        until = time.monotonic()+5
        out = (L*10)()
        while self.index < index:
            if time.monotonic() > until:
                raise ValueError("Decoder timeout")
            rc = self.lib.astro_decode(self.ptr, out)
            check(rc)
            if not rc:
                if packet_budget is not None:
                    if not packet_budget:
                        return False
                    packet_budget -= 1
                packet = next(self.packets)
                check(self.lib.astro_feed(self.ptr, packet.buffer_ptr, packet.size,
                                          packet.pts if packet.pts is not None else NOPTS,
                                          packet.dts if packet.dts is not None else NOPTS))
                continue
            f = Frame(*out)
            pos = float(f.pts*self.stream.time_base*self.rate)
            n = round(pos)
            if (not f.texture or f.pts == NOPTS or n < 0 or n > index or abs(pos-n) > .05
                    or (self.index >= 0 and self.index+1 != n) or (f.width, f.height) != self.size):
                raise ValueError("Discontinuous or mismatched GPU picture")
            if f.color_trc in (16, 18):
                if not fp16 or (f.depth, f.primaries, f.colorspace, f.color_range) != (10, 9, 9, 1):
                    raise ValueError("HDR requires limited-range BT.2020 P010 video")
            elif (f.depth not in ((8, 10) if fp16 else (8,)) or f.color_range not in (0, 1)
                  or f.colorspace not in (1, 2, 5, 6)
                  or fp16 and (f.primaries not in (1, 2, 5, 6) or f.color_trc not in (1, 2, 6, 14, 15))):
                raise ValueError("Unsupported SDR source format")
            signature = f.depth, f.primaries, f.colorspace, f.color_range, f.color_trc
            if getattr(self, "_signature", signature) != signature:
                raise ValueError("Source changed color format during decode")
            self._signature = signature
            self.index, self.frame = n, f
        self._seeking = None
        return True

    def prepare(self, media, index, size, hdr, *, fp16=False, direct=False):
        self.read(media, index, fp16=fp16)
        if direct:
            if hdr and self.frame.color_trc == hdr:
                return True
            # Ordinary export encodes limited 601. Explicit 709 must still go
            # through RGB. Unspecified NV12 uses the same 601 default as preview.
            if (not fp16 and self.frame.depth == 8 and self.frame.colorspace in (2, 5, 6)
                    and self.frame.color_trc in (1, 2, 6) and self.frame.primaries in (1, 2, 5, 6)):
                return True
        if self.presenter is None:
            self.presenter = Presenter(self.frame, None, *size, fp16=fp16, hdr=hdr)
        return False

    def close(self):
        if self.presenter:
            self.presenter.close()
        self.frame = self.packets = self.presenter = None
        self.lib.astro_close(self.ptr)
        self.ptr = P()
        self.container.close()
