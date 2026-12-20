"""P-123. Compare fresh software decoders on the same synthetic A frames."""
import hashlib
import json
import os
import sys
from pathlib import Path
from time import perf_counter_ns as now

import av
import cv2
import numpy as np

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2]) / "out" / "p123"
out.mkdir()
path = os.environ.get("ASTROCUT_P123_SOURCE", str(out.parents[1] / "sample.mp4"))
long = "ASTROCUT_P123_SOURCE" in os.environ
targets = [239, 477, 718, 901, 1193, 1333, 1679, 1799] if long else [0, 1, 119, 239]
report = dict(av=av.__version__, cv=cv2.__version__, libs=av.library_versions,
              source=hashlib.sha256(Path(path).read_bytes()).hexdigest(), rows=[])


def pyav(n, skip, threads):
    with av.open(path, options={"threads":"1", "analyzeduration":"1", "probesize":"8192"}) as container:
        stream = container.streams.video[0]
        context = stream.codec_context
        context.thread_type = "FRAME"
        context.thread_count = threads
        step = 1 / (stream.average_rate * stream.time_base)
        target = int(n * step)
        opened = now()
        container.seek(target, stream=stream, backward=True)
        positioned = now()
        removed = 0
        first = None
        count = 0
        for packet in container.demux(stream):
            if packet.pts is not None and first is None:
                first = int(packet.pts/step)
            if skip and packet.pts is not None and packet.pts < target and not packet.is_keyframe:
                view = memoryview(packet)
                if len(view)>4 and view[4] == 1 and int.from_bytes(view[:4], "big") == len(view)-4:
                    removed += 1
                    continue
            if packet.pts is not None and packet.pts>=target:
                skip = False
            for frame in packet.decode():
                count += 1
                if frame.pts == target:
                    decoded = now()
                    arr = frame.to_ndarray(format="bgr24")
                    return arr, opened, positioned, decoded, first, count
    raise AssertionError(n)


def opencv(n):
    cap = cv2.VideoCapture(path)
    try:
        opened = now()
        assert cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        positioned = now()
        assert cap.grab()
        decoded = now()
        ok, image = cap.retrieve()
        assert ok
        return image, opened, positioned, decoded, None, None
    finally:
        cap.release()


print(av.__version__, av.library_versions, flush=True)
for n in targets:
    ref = None
    for mode, threads in ([("opencv",0),("all",8),("skip",8),("skip",12),("skip",16)] if long else [("opencv",0),("skip",4)]):
        start = now()
        data, opened, positioned, decoded, key, count = (opencv(n) if not threads else pyav(n, mode=="skip", threads))
        end = now()
        if ref is None:
            ref = data
        delta = cv2.absdiff(ref,data)
        row = dict(n=n, mode=mode, threads=threads, key=key, outputs=count, ms=(end-start)/1e6,
                   open=(opened-start)/1e6, seek=(positioned-opened)/1e6, decode=(decoded-positioned)/1e6,
                   convert_close=(end-decoded)/1e6, peak=int(delta.max()), mean=float(delta.mean()),
                   hash=hashlib.sha256(data).hexdigest())
        assert row["peak"] == 0, row
        report["rows"].append(row)
        print(n, mode, threads, key, count, round(row["ms"],2), row["peak"], round(row["mean"],5), flush=True)
        (out/"probe.json").write_text(json.dumps(report,indent=2), encoding="utf8")
print("FAILS: 0")
