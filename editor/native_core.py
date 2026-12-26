"""Optional x64 CPU kernels. The DLL borrows buffers, the extension uses the CPython ABI."""
import ctypes as c
import os
import threading
from pathlib import Path

import numpy as np

_PTR, _INT = c.c_void_p, c.c_int
_PATH = Path(__file__).with_name("astro_core.dll")
_SIGNATURES = {
    "ac_transition": (_INT, [_PTR]*5 + [_INT]),
    "ac_shape": (_INT, [_PTR]*3 + [_INT]*2 + [c.c_float]*3 + [_INT]),
    "ac_adjust": (_INT, [_PTR, _PTR, _INT, c.c_float, c.c_float, _INT]),
    "ac_mask": (_INT, [_PTR]*3 + [_INT]*6),
    "ac_film": (_INT, [_PTR]*3 + [_INT]),
    "ac_matte": (_INT, [_PTR, _PTR, _INT, _INT]),
    "ac_mix": (_INT, [_PTR, _PTR, _INT, _PTR, c.c_float, _PTR, _PTR]),
    "ac_pcm": (_INT, [_PTR, _PTR, _INT]),
}


def _open(path=_PATH):
    if os.name != "nt" or c.sizeof(_PTR) != 8 or os.getenv("ASTROCUT_CORE") == "0":
        return None
    try:
        dll = c.CDLL(str(path))
        dll.ac_version.argtypes = []
        dll.ac_version.restype = _INT
        if dll.ac_version() != 1:
            return None
        for name, (result, args) in _SIGNATURES.items():
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result
        return dll
    except (AttributeError, OSError):
        return None


_lib = _open()
try:
    if _lib is None:
        reverse = None
    else:
        from . import _ac_reverse as reverse
except ImportError:
    reverse = None


def _packed(a, dtype, shape):
    return (isinstance(a, np.ndarray) and a.dtype == dtype and a.shape == shape
            and a.flags.c_contiguous and a.flags.aligned)


def _open_color():
    if _lib is None:
        return None
    try:
        dll = c.CDLL(str(_PATH.with_name("astro_color.dll")))
        for fn in (dll.ac_cube_v1, dll.ac_vignette_v1):
            fn.argtypes = [_PTR, _PTR, _PTR, _INT]
            fn.restype = _INT
        return dll
    except (OSError, AttributeError):
        return None


_color = _open_color()


def color_pass(src, table, *, cube):
    if (_color is None or not isinstance(src, np.ndarray) or src.ndim != 3 or src.shape[2] != 3
            or not 0 < src.size <= 1 << 27 or not _packed(src, np.uint8, src.shape)):
        return None
    if cube:
        if not _packed(table, np.uint8, (64, 64, 64, 3)):
            return None
        fn, count = _color.ac_cube_v1, src.size // 3
    else:
        if not _packed(table, np.float32, src.shape):
            return None
        fn, count = _color.ac_vignette_v1, src.size
    out = np.empty_like(src)
    if fn(src.ctypes.data, table.ctypes.data, out.ctypes.data, count):
        return out


def mix(out, seg, gain, pan, post):
    n = len(seg)
    if (_lib is None or not 256 <= n <= 1 << 26 or not _packed(seg, np.float32, (n, 2))
            or not _packed(out, np.float32, (len(out), 2)) or len(out) < n
            or not out.flags.writeable or not _packed(pan, np.float32, (n,))
            or not _packed(post, np.float64, (2, 2))):
        return False
    curve = isinstance(gain, np.ndarray)
    if curve and not _packed(gain, np.float32, (n,)):
        return False
    return _lib.ac_mix(out.ctypes.data, seg.ctypes.data, n, gain.ctypes.data if curve else None,
                       0 if curve else gain, pan.ctypes.data, post.ctypes.data)


def pcm(blk):
    if (_lib is not None and 1024 <= blk.size < 2**31
            and _packed(blk, np.float32, (len(blk), 2))):
        dst = np.empty(blk.shape, np.int16)
        if _lib.ac_pcm(blk.ctypes.data, dst.ctypes.data, blk.size):
            return dst.tobytes()
    return (np.clip(blk, -1, 1) * 32767).astype(np.int16).tobytes()


def _pair(dst, src):
    return (isinstance(dst, np.ndarray) and dst.ndim == 3 and dst.shape[2] == 4
            and dst.flags.writeable and 0 < dst.size <= 1 << 28
            and _packed(dst, np.uint8, dst.shape) and _packed(src, np.uint8, dst.shape)
            and not np.may_share_memory(dst, src))


class _Device:
    handle = None

    def __init__(self, count):
        self.count = count
        self.dll = dll = c.CDLL(str(_PATH.with_name("astro_matte.dll")))
        dll.ac_gpu_open.argtypes, dll.ac_gpu_open.restype = [_INT], _PTR
        dll.ac_gpu_close.argtypes, dll.ac_gpu_close.restype = [_PTR], None
        dll.ac_gpu_run.argtypes = [_PTR, _PTR, _PTR, _INT, _INT]
        dll.ac_gpu_run.restype = _INT
        self.handle = dll.ac_gpu_open(count)

    def __del__(self):
        if self.handle:
            self.dll.ac_gpu_close(self.handle)


_gpu = threading.local()
_gpu_enabled = os.getenv("ASTROCUT_CORE_GPU") == "1" and not os.getenv("ASTROCUT_CPU_RUNNER")


def matte(dst, key, luma, reverse):
    if _lib is None or not _pair(dst, key):
        return False
    count = dst.size // 4
    args = dst.ctypes.data, key.ctypes.data, count, int(bool(luma)) + 2*bool(reverse)
    if (_gpu_enabled and 512*512 <= count <= 4096*2160 and not getattr(_gpu, "failed", False)):
        try:
            device = getattr(_gpu, "device", None)
            if device is None or device.count != count:
                _gpu.device = device = _Device(count)
            if device.handle and device.dll.ac_gpu_run(device.handle, *args):
                return 2
        except (AttributeError, OSError):
            pass
        _gpu.failed = True
        _gpu.device = None
    return _lib.ac_matte(*args)


def blend_mask(dst, src, alpha, x, y, w, h):
    if (_lib is None or w*h < 4096 or not _pair(dst, src)
            or not _packed(alpha, np.uint8, dst.shape[:2]) or np.may_share_memory(alpha, dst)):
        return False
    return _lib.ac_mask(dst.ctypes.data, src.ctypes.data, alpha.ctypes.data,
                        dst.shape[1], dst.shape[0], x, y, w, h)


def film(dst, src, table):
    if (_lib is None or dst.size < 16384 or not _pair(dst, src)
            or not _packed(table, np.uint8, (65536,))):
        return False
    return _lib.ac_film(dst.ctypes.data, src.ctypes.data, table.ctypes.data, dst.size)


def adjustment(dst, src, opacity, opaque):
    if (_lib is None or dst.size <= 960*540*4 or not _pair(dst, src)
            or not 0 < opacity < .999 or float(opacity * 256).is_integer()):
        return False
    return _lib.ac_adjust(dst.ctypes.data, src.ctypes.data, dst.size // 4,
                          1 - opacity, opacity, int(opaque))


try:
    if _lib is None:
        playback = None
    else:
        from . import _ac_play as playback
except ImportError:
    playback = None


def shape(x, y, feather, mask):
    w, h = x.size, y.size
    if (_lib is None or w*h < 8192 or max(w, h) > 32768
            or not _packed(x, np.float32, (1, w)) or not _packed(y, np.float32, (h, 1))):
        return None
    dst = np.empty((h, w), np.uint8)
    flags = int(mask["shape"] == "ellipse") + 2*bool(mask["invert"])
    if _lib.ac_shape(dst.ctypes.data, x.ctypes.data, y.ctypes.data, w, h,
                     1 + feather, 2 * feather, float(mask["opacity"]), flags):
        return dst
    return None


def transition(dst, src, alpha, edge, color):
    if (_lib is None or dst.size < 16384 or not _pair(dst, src)
            or not _packed(alpha, np.float32, dst.shape[:2])
            or (edge is not None and not _packed(edge, np.float32, dst.shape[:2]))
            or not _packed(color, np.float32, (4,))):
        return False
    return _lib.ac_transition(dst.ctypes.data, src.ctypes.data, alpha.ctypes.data,
                              edge.ctypes.data if edge is not None else None,
                              color.ctypes.data, alpha.size)
