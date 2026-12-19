"""References to external color tables, shared by rendering and project portability."""
from functools import lru_cache
from hashlib import blake2b
from typing import NamedTuple


class Reference(NamedTuple):
    sequence: str
    clip: str
    slot: str
    params: dict
    active: bool

    @property
    def path(self):
        return self.params["lut"]


def references(clip, sequence=""):
    data = clip if isinstance(clip, dict) else vars(clip)
    enabled = data.get("enabled", True)
    color = data.get("lumetri", {})
    if color.get("lut"):
        yield Reference(sequence, data["id"], "Lumetri", color, enabled)
    for index, fx in enumerate(data.get("effects", []), 1):
        if fx.get("type") == "curve_lut" and fx.get("params", {}).get("lut"):
            yield Reference(sequence, data["id"], f"Effect {index}", fx["params"], enabled and fx.get("on", True))


@lru_cache(maxsize=128)
def fingerprint(path, stamp):
    if stamp is None:
        return None
    digest = blake2b(digest_size=16)
    try:
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(65536), b""):
                digest.update(block)
        return digest.hexdigest()
    except OSError:
        return None


def refresh():
    from .color import _load_cube
    fingerprint.cache_clear()
    _load_cube.cache_clear()
