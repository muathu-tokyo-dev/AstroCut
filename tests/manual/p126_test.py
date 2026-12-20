"""Exact cold and warm seeks, transitions between cache hits and an advancing decoder."""
import json
import os
import sys
import time
import hashlib
from pathlib import Path
from unittest.mock import patch
import numpy as np

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
from editor import avc_seek as avc, ffmpeg_utils as fu
from editor.render import CvReader
from editor.frame_budget import FrameBudget

out = Path(sys.argv[2])/"out"/"p126"
out.mkdir()
source = os.environ.get("ASTROCUT_P123_SOURCE")
path = source or str(out.parents[1]/"sample.mp4")
m = fu.probe(path)
print(m.fps,m.video_format, flush=True)
assert avc.eligible(m,path)
assert not avc.eligible(m,path+".proxy.mp4")
with patch.dict(os.environ, ASTROCUT_AVC_SEEK="0"):
    assert not avc.eligible(m,path)
packet = b"\x00\x00\x00\x03\x01\x88\x00"
assert avc.disposable(packet)
assert avc.has_idr(packet[:4]+b"\x65"+packet[5:])
assert not avc.has_idr(packet) and not avc.has_idr(packet[:-1])
for x in (packet[:-1], packet+packet, b"", packet[:4]+b"\x21"+packet[5:], packet[:4]+b"\x65"+packet[5:]):
    assert not avc.disposable(x)
pool = FrameBudget(6 << 20)
rows = []
ref = CvReader(path,m.fps,960)
r = CvReader(path,m.fps,960,pool,avc=True)
print("avc", r.avc, r.fallback, flush=True)
assert r.avc
try:
    indices = [0,1,61,62,64,63,62,61,61,119,239,238,237,10,0]
    if source:
        indices += [240,241,239,243,238,480,479,486,488,490,1300,1301,1320,1319,
                    1319,1799,1798,0,1679,1680,1681,1250,1251,1252]
    for n in indices:
        t = n/m.fps
        expected = ref.frame_at(t)
        stamp = time.perf_counter_ns()
        image = r.frame_at(t)
        ms = (time.perf_counter_ns()-stamp)/1e6
        print(n, r.avc, r.fallback, round(ms,2),flush=True)
        assert r.avc and r.last_idx == n and r.cap.index == r.next_idx
        assert np.array_equal(image,expected), (n,image.shape,expected.shape)
        assert r.frame_at(t) is image
        assert pool.total <= pool.limit
        rows.append(dict(n=n,ms=ms,seeks=r.cap.seeks,skipped=r.cap.skipped,bytes=pool.total,
                         hash=hashlib.sha256(image).hexdigest()))
    assert r.cap.skipped
    old = r.cap
    with patch.object(old,"seek",side_effect=ValueError("invalid pts")):
        got = r.frame_at(4.)
        assert not old.isOpened() and not r.avc and r.fallback == "ValueError"
        assert np.array_equal(got, ref.frame_at(4.))
    with patch.object(avc,"AvcSeek",side_effect=ImportError("disabled")) as miss:
        other = CvReader(path,m.fps,960,avc=True)
        try:
            assert not other.avc and other.fallback == "ImportError"
            for n in [0,3,12]:
                assert np.array_equal(other.frame_at(n/m.fps), ref.frame_at(n/m.fps))
            assert miss.call_count == 1
        finally:
            other.close()
finally:
    r.close()
    ref.close()
assert not pool.total
(out/"exact.json").write_text(json.dumps(rows,indent=2))
print("PASS exact frames, NAL boundaries, fallback, replacement and cache budget")
print("FAILS: 0")
