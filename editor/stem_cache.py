"""Bounded disk reuse for pre-fader stereo PCM. Only the worker reads sample data."""
import hashlib
import os
from pathlib import Path
import tempfile
import threading

LIMIT = 256 * 1024**2
MAX_BYTES = 90 * 48000 * 8
_lock = threading.Lock()


def folder():
    ini = os.getenv("ASTROCUT_SETTINGS")
    root = Path(ini).parent if ini else Path(os.getenv("LOCALAPPDATA") or tempfile.gettempdir()) / "AstroCut"
    return root / "Audio Previews"


def _entries():
    try:
        for p in folder().glob("v1-*.pcm"):
            if len(p.stem) != 67 or not all(c in "0123456789abcdef" for c in p.stem[3:]):
                continue
            try:
                stat = p.stat()
                yield stat.st_mtime_ns, stat.st_size, p
            except OSError:
                pass
    except OSError:
        return


def size():
    return sum(n for _, n, _ in _entries())


def prune(limit=LIMIT):
    with _lock:
        used = 0
        for _, n, path in sorted(_entries(), reverse=True):
            if used+n <= limit:
                used += n
            else:
                try:
                    path.unlink()
                except OSError:
                    pass


def entry(key, duration, binary, packed=False):
    if not key or duration > 90 or os.getenv("ASTROCUT_STEM_CACHE") == "0":
        return None
    try:
        stat = os.stat(binary)
        token = repr((key, duration, stat.st_size, stat.st_mtime_ns, packed)).encode()
        return folder() / ("v1-" + hashlib.sha256(token).hexdigest() + ".pcm")
    except OSError:
        return None


def restore(path, output):
    if path is None:
        return False
    try:
        with path.open("rb") as f:
            digest = f.read(32)
            data = f.read(MAX_BYTES+1)
        if (not data or len(data) % 8 or len(data) > MAX_BYTES
                or hashlib.sha256(data).digest() != digest):
            return False
        # Keep active maps independent of eviction and normal temp cleanup.
        Path(output).write_bytes(data)
        try:
            os.utime(path, None)
        except OSError:
            pass
        return True
    except OSError:
        return False


def store(path, output):
    if path is None:
        return
    tmp = None
    try:
        with open(output, "rb") as f:
            data = f.read(MAX_BYTES+1)
        if not data or len(data) % 8 or len(data) > MAX_BYTES:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(hashlib.sha256(data).digest())
            f.write(data)
        os.replace(tmp, path)
        tmp = None
        prune()
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
