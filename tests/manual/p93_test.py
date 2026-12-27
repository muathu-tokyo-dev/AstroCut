"""P-93. Hardware failure is injected at the encoder pipe. Real output always uses libx264."""
import hashlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p93"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"p93.ini")
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project, Track
from editor.output_verify import FullCheck
from editor.panels.export import ExportJob, ExportQueue, FramePlan

app = QApplication(sys.argv)
src = str(Path(sys.argv[2])/"sample.mp4")
p = Project(width=320, height=180)
p.media[src] = fu.probe(src)
vi, en = Track("caption", "VI"), Track("caption", "EN")
p.tracks[:0] = [vi, en]
p.clips = [Clip("video", p.tracks_of("video")[0].id, 0, 1., path=src),
           Clip("audio", p.tracks_of("audio")[0].id, 0, 1., path=src),
           Clip("text", vi.id, 0, 1., text="Xin chào"), Clip("text", en.id, 0, 1., text="Hello")]
base = dict(format="mp4_h264", size=[320, 180], fps=30, range=[0., 1.], hw="h264_qsv", encoder_mode="auto",
            audio=True, qc=False, captions="sidecar", caption_files=[[vi.id, "vi"], [en.id, "en"]],
            replace=True, preset="veryfast", profile="high", metadata={"title":"Example"})
real_open = fu.popen_in
real_picture = FramePlan.picture
real_bytes = fu.frame_bytes
for width, height, hw in ((1920, 1080, ""), (320, 180, "h264_qsv")):
    cmd = fu.encode_command("mp4_h264", width, height, 30, "out.mp4", "", hw=hw)
    assert "-threads:v" not in cmd
matrix = {}


class Failed:
    def __init__(self, path):
        self.stdin = self
        self.path = Path(path)
        self.count = 0
        self.path.write_bytes(b"partial")

    def write(self, data):
        if case == "cancel":
            job.cancel()
        if self.count == (0 if case == "before" else 3):
            raise BrokenPipeError()
        self.count += 1
        return len(data)

    def wait(self):
        return 1

    def poll(self):
        return 1

    def close(self):
        pass


def intercept(cmd, *args, **kwargs):
    temps.append(cmd[-1])
    captures.append([])
    encoder_inputs.append([])
    if "h264_qsv" in cmd:
        return Failed(cmd[-1])
    assert "libx264" in cmd and cmd[cmd.index("-threads:v")+1] == "1"
    assert cmd[cmd.index("-profile:v")+1] == "high"
    return real_open(cmd, *args, **kwargs)


def picture(plan, *args):
    raster = real_picture(plan, *args)
    captures[-1].append(hashlib.sha256(raster.tobytes()).hexdigest())
    return raster


def encoder_input(arr, pix):
    data = real_bytes(arr, pix)
    encoder_inputs[-1].append(hashlib.sha256(data).hexdigest())
    return data


def decode(path, flags):
    return fu.run([fu.FFMPEG, "-v", "error", "-xerror", "-i", str(path), *flags, "-"], check=True).stdout


for case in ("before", "partial", "explicit", "cancel", "legacy", "incompatible", "h264_10bit", "control"):
    dest = out/(case+".mp4")
    files = [dest, dest.with_suffix(".vi.srt"), dest.with_suffix(".en.srt")]
    for path in files:
        path.write_bytes(b"old")
    st = dict(base, out=str(dest), size=[320, 180], metadata={"title":"Example"})
    if case == "explicit":
        st["encoder_mode"] = "explicit"
    if case == "legacy":
        del st["encoder_mode"]
    if case == "incompatible":
        # Exercise the no-retry gate after an actual encoder pipe failure.
        st["pix_fmt"] = "yuv422p"
    if case == "h264_10bit":
        st["bit_depth"] = 10
    if case == "control":
        st["hw"] = ""
    job = ExportJob(p.to_dict(), st)
    st["size"][0] = 2
    st["metadata"]["title"] = "changed"
    assert job.st["size"][0] == 320 and job.st["metadata"]["title"] == "Example"
    results, temps, captures, encoder_inputs = [], [], [], []
    job.done.connect(lambda ok, msg: results.append((ok, msg)))
    with (patch.object(fu, "popen_in", intercept), patch.object(FramePlan, "picture", picture),
          patch.object(fu, "frame_bytes", encoder_input)):
        job.run()
    ok, msg = results[0]
    assert len(results) == 1 and all(not Path(t).exists() for t in temps)
    assert ok == (case in ("before", "partial", "control")), (case, msg)
    matrix[case] = dict(ok=ok, attempts=job.attempts, timings=job.timings)
    if case == "h264_10bit":
        # Main10 is an explicit HEVC hardware request. It must never
        # reach the H.264 pipe or silently publish an 8-bit replacement.
        assert not ok and "Main10 requires single-pass hardware HEVC" in msg, msg
        assert not temps and not job.attempts and not job._can_retry(job.st)
        assert all(f.read_bytes() == b"old" for f in files)
        continue
    if not ok:
        assert len(temps) == 1 and all(f.read_bytes() == b"old" for f in files)
        assert ("Cancelled" in msg if case == "cancel" else "Retry" in msg), msg
        continue
    if case != "control":
        assert len(set(temps)) == 2 and captures[0] == captures[1][:len(captures[0])]
    assert "Xin chào" in files[1].read_text(encoding="utf8") and "Hello" in files[2].read_text(encoding="utf8")
    video = decode(dest, ["-an", "-pix_fmt", "bgr24", "-f", "rawvideo"])
    pcm = decode(dest, ["-vn", "-ar", "48000", "-ac", "2", "-f", "s16le"])
    assert len(video) == 30*320*180*3 and len(pcm) >= 48000*4
    assert len(encoder_inputs[-1]) == 30
    matrix[case]["frame_digests"] = encoder_inputs[-1]
    if case == "before":
        first = video, pcm, captures[-1], encoder_inputs[-1]
    else:
        assert first[2] == captures[-1], (case, "raster", [i for i, item in enumerate(captures[-1])
                                                          if item != first[2][i]])
        assert first[3] == encoder_inputs[-1], (case, "encoder input")
        assert first[1] == pcm, (case, "PCM")
        assert first[0] == video, (case, "decoded video", hashlib.sha256(first[0]).hexdigest(),
                                   hashlib.sha256(video).hexdigest())
    qc = FullCheck(job.st, job.pd, case)
    qc.run()
    assert qc.report["status"] == "Pass", qc.report
    if case == "partial":
        log = out/"queue.json"
        q = ExportQueue(log)
        q.add(p, job.st, finished_out=msg, completed=job)
        q.persist()
        restored = ExportQueue(log).jobs[0]
        assert restored.attempts == job.attempts and "libx264" in restored.encoder_summary()
        assert restored.st.get("encoder_mode") == "auto" and "replace" not in restored.st
(out/"encode-matrix.json").write_text(json.dumps(matrix, indent=2))
print("PASS immutable inputs, retry from zero, cancel, old outputs, rasters, PCM, two SRT, QC, queue")
print("FAILS: 0")
