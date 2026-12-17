"""Per-run temporary folders (preview mixes, stems, thumbnails, export work files) and their cleanup.

Every folder made here is removed when its owner closes, and at interpreter exit as a fallback. Folders left
behind by a run that was killed are swept at the next start once they are older than STALE_DAYS. Only names
made by `make` are touched: the shared caches `astrocut_ir` / `astrocut_ui` never match."""
from __future__ import annotations

import atexit
import os
import re
import shutil
import tempfile
import time

STALE_DAYS = 3
# tempfile.mkdtemp adds 8 characters from [a-z0-9_]
_OURS = re.compile(r"^astrocut_(?:assets_|export_)?[a-z0-9_]{8}$")
_live: set[str] = set()
_swept = False


def make(kind: str = "") -> str:
    """A new folder astrocut_[<kind>_]xxxxxxxx in the system temp folder."""
    d = tempfile.mkdtemp(prefix="astrocut_" + (kind + "_" if kind else ""))
    _live.add(d)
    return d


def remove(d: str | None, wait: float = 0.0, idle=None) -> bool:
    """Delete a folder made by `make`. Files still open are skipped; with `wait` it retries for that many
    seconds, calling `idle()` between tries (e.g. QApplication.processEvents, so a media player that is
    letting go of a file can finish). True if it is gone."""
    if not d:
        return True
    end = time.time() + wait
    while True:
        shutil.rmtree(d, ignore_errors=True)
        gone = not os.path.exists(d)
        if gone or time.time() >= end:
            break
        if idle is not None:
            idle()
        time.sleep(0.05)
    if gone:
        _live.discard(d)
    return gone


def sweep_stale(max_age_days: float = STALE_DAYS, root: str | None = None) -> int:
    """Remove our folders older than max_age_days (left by a crash / kill). Returns how many were removed."""
    root = root or tempfile.gettempdir()
    limit = time.time() - max_age_days * 86400
    n = 0
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    for name in names:
        if not _OURS.match(name):
            continue
        p = os.path.join(root, name)
        try:
            if p in _live or not os.path.isdir(p) or os.path.getmtime(p) > limit:
                continue
        except OSError:
            continue
        shutil.rmtree(p, ignore_errors=True)
        n += not os.path.exists(p)
    return n


def sweep_once():
    """sweep_stale the first time it is called in this process."""
    global _swept
    if not _swept:
        _swept = True
        sweep_stale()


@atexit.register
def _cleanup():
    for d in list(_live):
        remove(d)
