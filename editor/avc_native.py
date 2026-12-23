"""Single-owner CPU AVC decoder. PyAV still owns demux and colour conversion."""
import ctypes as c
import os
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _load(path):
    lib = c.CDLL(str(path))
    ptr, i, ll = c.c_void_p, c.c_int, c.c_int64
    for name, result, args in (
        ("open", ptr, [ptr, i, i, i, i]),
        ("close", None, [ptr]),
        ("reset", None, [ptr]),
        ("trim", None, []),
        ("feed", i, [ptr, ptr, i, ll, ll, ll, c.POINTER(ll), c.POINTER(i)]),
        ("receive", i, [ptr, c.POINTER(ll), c.POINTER(i)]),
        ("copy", i, [ptr, c.POINTER(ptr), c.POINTER(i)]),
    ):
        fn = getattr(lib, "seek_" + name)
        fn.argtypes = args
        fn.restype = result
    return lib


_path = Path(__file__).with_name("astro_avc.dll")


def trim():
    if _load.cache_info().currsize:
        _load(_path).seek_trim()


@lru_cache(maxsize=1)
def supported():
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8 or not _path.is_file():
        return False
    import numpy as np
    try:
        cpu = np._core._multiarray_umath.__cpu_features__
    except AttributeError:
        return False
    return all(cpu.get(k) for k in ("AVX2", "FMA3", "BMI", "BMI2", "MOVBE", "LZCNT",
                                    "F16C", "POPCNT", "SSE42", "CX16", "LAHF"))


def open_decoder(ctx):
    if os.getenv("ASTROCUT_NATIVE_AVC") == "0" or not supported():
        return None
    try:
        # Give the frame queue one spare slot on the eight-worker path
        # so a wait for reference rows need not stall submission.
        threads = ctx.thread_count
        return Decoder(_path, ctx, threads + (threads == 8))
    except (AttributeError, OSError, ValueError):
        return None


class Decoder:
    handle = None

    def __init__(self, path: Path, ctx, threads):
        self.lib = _load(path)
        self.width, self.height = ctx.width, ctx.height
        config = ctx.extradata
        self.handle = self.lib.seek_open(config, len(config), self.width, self.height, threads)
        if not self.handle:
            raise ValueError("Failed to open AVC decoder")
        self.pts = c.c_int64()
        self.color = (c.c_int * 2)()

    def close(self):
        if self.handle:
            self.lib.seek_close(self.handle)
            self.handle = None

    def __del__(self):
        self.close()

    def reset(self):
        self.lib.seek_reset(self.handle)

    def decode(self, packet, target):
        if packet.size and (packet.dts is None or any(packet.iter_sidedata())):
            raise ValueError("Unsupported packet metadata")
        result = self.lib.seek_feed(self.handle, packet.buffer_ptr, packet.size, packet.pts or 0,
                                    packet.dts or 0, target, self.pts, self.color)
        while result:
            if result < 0:
                raise ValueError("Invalid AVC frame")
            if self.pts.value >= target:
                yield self._picture()
            result = self.lib.seek_receive(self.handle, self.pts, self.color)

    def _picture(self):
        import av
        frame = av.VideoFrame(self.width, self.height, "yuv420p")
        planes = frame.planes
        dst = (c.c_void_p * 3)(*(p.buffer_ptr for p in planes))
        stride = (c.c_int * 3)(*(p.line_size for p in planes))
        if self.lib.seek_copy(self.handle, dst, stride) < 0:
            raise ValueError("Invalid AVC buffer")
        frame.pts = self.pts.value
        frame.colorspace, frame.color_range = self.color
        return frame
