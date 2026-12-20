"""P-117. Measure a software stream and verify its child exits after closing."""
import ctypes
import json
import os
from pathlib import Path
import sys

assert os.getenv("ASTROCUT_CPU_RUNNER") == "1"
from editor import playback, ffmpeg_utils as fu

out = Path(sys.argv[2]) / "out" / "p117"
out.mkdir()
data = os.environ.get("ASTROCUT_P117_DATA")
paths = [out.parents[1] / "sample.mp4"]
if data:
    paths.extend(Path(data)/name for name in ("libx264.mp4", "libx265.mp4"))


def memory(handle):
    if os.name != "nt":
        return None
    fields = (ctypes.c_size_t*10)()
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle), ctypes.byref(fields),
                                                ctypes.sizeof(fields))
    assert ok
    return dict(current=fields[2], peak=fields[1])


runs = []
for path in paths:
    info = fu.probe(str(path))
    s = playback.StreamReader(str(path), info.fps, info.width, info.height, 960)
    try:
        s.start(0.)
        child = s.proc
        assert child is not None and not s.hw
        assert s.wait_ready(15.), s.failure
        points = []
        for n in range(12):
            frame = s.frame_at(n/info.fps, 5.)
            assert frame is not None and not s.missing and s.last_idx == n
            points.append(dict(frame=n, queue=s.ahead(), parent=memory(-1),
                               decoder=memory(int(child._handle)) if os.name == "nt" else None))
        assert all(0 <= r["queue"] <= playback.AHEAD for r in points)
        runs.append(dict(source=path.name, width=info.width, height=info.height, fps=info.fps,
                         first_ms=1000*s.first_latency, samples=points))
    finally:
        s.close()
    child.wait(timeout=8)
    assert s.proc is None and child.poll() is not None
    runs[-1]["closed"] = True
    print(path.name, runs[-1]["first_ms"], points[-1]["decoder"])
(out/"memory.json").write_text(json.dumps(runs, indent=2),encoding="utf8")
print("FAILS: 0")
