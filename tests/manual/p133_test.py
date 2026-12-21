"""P-125/131/133. Synthetic 29.97, rate changes, short GOP and fallback."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from dataclasses import replace

import numpy as np
assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
from editor import avc_seek as avc, ffmpeg_utils as fu
from editor.render import CvReader
from editor.model import MediaInfo

out = Path(sys.argv[2])/"out"/"p133"
out.mkdir()
report = []
for name, options in (("fractional",["-g","90","-bf","3"]),
                      ("short",["-g","8","-bf","0"]),
                      ("709",["-g","90","-bf","3","-colorspace","bt709",
                              "-color_primaries","bt709","-color_trc","bt709"])):
    path = str(out/(name+"-kiểm tra.mp4"))
    fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i","testsrc2=size=1280x720:rate=30000/1001",
            "-frames:v","151","-c:v","libx264","-preset","veryfast",*options,path],check=True)
    media = fu.probe(path)
    assert abs(media.fps-30000/1001)<1e-6
    assert not avc.eligible(replace(media,video_format={"field_order":"progressive","rate_mismatch":True}),path)
    assert not avc.eligible(replace(media,video_format={"field_order":"tt"}),path)
    assert not avc.eligible(replace(media,native_fps=25.),path)
    assert not avc.eligible(replace(media,width=3840,height=2160),path)
    assert not avc.eligible(replace(media,vcodec="hevc"),path)
    candidate = CvReader(path,media.fps,960,avc=avc.eligible(media,path))
    baseline = CvReader(path,media.fps,960)
    try:
        print(name, media.video_format, candidate.avc, candidate.fallback,flush=True)
        assert candidate.avc == (name != "short")
        for n in (88,89,90,91,149,150,0,120,14):
            t = n/media.fps
            a,b = candidate.frame_at(t),baseline.frame_at(t)
            peak = int(np.abs(a.astype(np.int16)-b.astype(np.int16)).max())
            report.append(dict(source=name,n=n,peak=peak,avc=candidate.avc))
            assert peak == 0 and candidate.last_idx==n, report[-1]
        if candidate.avc:
            assert candidate.cap.seeks > 0
            with patch.object(candidate.cap, "_next",side_effect=StopIteration):
                assert np.array_equal(candidate.frame_at(125/media.fps),baseline.frame_at(125/media.fps))
                assert not candidate.avc and candidate.fallback == "StopIteration"
    finally:
        candidate.close()
        baseline.close()
# The track probe may not know the pixel format yet. A 4:4:4 picture
# must use the same safe fallback as a known unsupported stream.
path = str(out/"chroma444.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
        "-frames:v", "18", "-c:v", "libx264", "-pix_fmt", "yuv444p", "-preset", "veryfast",
        "-bf", "3", path], check=True)
candidate = CvReader(path, 30, 960, avc=True)
baseline = CvReader(path, 30, 960)
try:
    for n in (9, 10, 3):
        frame = candidate.frame_at(n/30)
        assert frame is not None and np.array_equal(frame, baseline.frame_at(n/30))
        assert not candidate.avc and candidate.fallback == "ValueError"
finally:
    candidate.close()
    baseline.close()
print("PASS unsupported decoded chroma falls back without stale frames")
assert not avc.eligible(MediaInfo("x.mkv","video",1.,1280,720,vcodec="h264"),"x.mkv")
(out/"formats.json").write_text(json.dumps(report,indent=2))
print("PASS 30000/1001, EOS, GOP, path, fallback and unsupported formats")
print("FAILS: 0")
