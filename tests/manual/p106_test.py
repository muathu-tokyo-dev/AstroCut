"""P-104–107. Exact drag, no stale decoder, no queued QWidget access."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
from editor import monitor_seek as ms
from editor.render import CvReader

app = QApplication(sys.argv)
source = str(Path(sys.argv[2]) / "sample.mp4")
slot = ms._Slot()
ref = CvReader(source, 30, 320)
frames = {}
for n in range(240):
    if n in (0, 1, 59, 60, 61, 119, 120, 121, 184, 239):
        frames[n] = ref.frame_at(n/30).copy()
ref.close()
try:
    for n in (0, 61, 60, 59, 119, 120, 239, 184, 1, 0, 121, 121):
        target = ms.Target.make("v", source, 30, n/30, 320)
        batch = ms._Batch([target], slot)
        image = ms.decode(batch)["v"]
        assert np.array_equal(image, frames[n]), n
        if n == 0:
            first = slot.reader
        assert slot.reader is first
    with patch.object(first, "_read", side_effect=AssertionError("redundant read")):
        assert ms.decode(batch)["v"] is image
    batch.cancelled.set()
    assert not ms.decode(batch)
    resized = ms.Target.make("v", source, 30, 0, 640)
    assert ms.decode(ms._Batch([resized], slot))["v"].shape == (360,640,3)
    assert not first.cap.isOpened()
    other = slot.reader
    from dataclasses import replace
    slot.open(replace(resized, stamp=(*resized.stamp, 0)))
    assert not other.cap.isOpened()
    with patch.object(CvReader, "frame_at", return_value=None):
        try:
            ms.decode(ms._Batch([target], slot))
        except IOError:
            pass
        else:
            raise AssertionError("accepted missing frame")
    assert slot.reader is None
finally:
    slot.clear()
from PyQt6.QtCore import QObject
owner = QObject()
unused = ms.LatestSeek(owner)
with patch.object(unused.pool, "submit", side_effect=RuntimeError("shutdown")):
    unused.close()
    unused.close()
assert unused.closed
print("PASS boundaries, exact forward/back, repeat hit, cancelled, resize, stamp and teardown")
print("FAILS: 0")
