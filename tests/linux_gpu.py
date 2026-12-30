"""Run against the extracted Linux app after e2e.py, with an isolated settings file."""
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

bundle, scratch = map(Path, sys.argv[1:])
sys.path.insert(0, str(bundle))
from PyQt6.QtWidgets import QApplication
from editor import ffmpeg_utils as fu, linux_gpu as gpu, playback
from editor.panels.export import ExportJob
from editor.panels.export_dialog import ExportDialog
from editor.session import Session

app = QApplication([])
assert fu.LINUX and os.environ["ASTROCUT_SETTINGS"]
src = str(scratch / "Thư mục thử tiếng Việt" / "clip gốc.mp4")
session = Session()
session.import_files([src])
session.place_media(src, 0.)
project = session.project
media = project.media[src]
assert media.vcodec == "h264"
gpu._probe()
encoders = fu.available_encoders()
print("Working Linux paths", gpu._preview, encoders, flush=True)


def read(device, enabled=True):
    os.environ["ASTROCUT_HW_DECODE"] = str(int(enabled))
    stream = playback.StreamReader(src, 30, 1280, 720, 640)
    stream.device = device
    start = time.monotonic()
    try:
        frames = []
        for i in range(30):
            frame = stream.frame_at(i / 30, wait=3)
            assert frame is not None and not stream.missing, (i, stream.failure)
            frames.append(frame)
        print(device, "30 frames incl. startup", time.monotonic() - start, stream.fallback)
        if device and enabled and device[1] == "/dev/null":
            assert stream.fallback and not stream.hw and stream.restarts == 2
            stream.start(0)
            assert not stream.hw
        else:
            assert stream.hw == bool(device and enabled)
        return frames
    finally:
        stream.close()


cpu = read(None)
if gpu.route(media):
    import cv2
    actual = read(gpu.route(media))
    assert min(cv2.PSNR(a, b) for a, b in zip(cpu, actual)) > 25
bad = ("vaapi", "/dev/null")
for enabled in (False, True):
    retry = read(bad, enabled)
    assert all((a == b).all() for a, b in zip(cpu, retry))
args, vf = gpu.preview_args(("cuda", "0"), 640, 360)
assert args[-1] == "cuda" and vf.startswith("scale_cuda=") and "hwdownload" in vf
with patch.dict(gpu._preview, h264=bad):
    assert gpu.route(media) == bad
    with patch.dict(media.video_format, color_transfer="smpte2084"):
        assert gpu.route(media) is None

with patch.object(fu, "_ENCODERS", ["hevc_vaapi", "h264_nvenc"]):
    dlg = ExportDialog(project, str(scratch), "GPU")
    for fmt, expected in (("mp4_hevc", "hevc_vaapi"), ("mp4_h264", "h264_nvenc")):
        dlg.fmt.setCurrentIndex(dlg.fmt.findData(fmt))
        assert dlg.collect()["hw"] == expected and dlg.collect()["gpu_mode"] == dlg.gpu_export.currentData()
    dlg.hw.setCurrentText("Software Encoding")
    assert not dlg.collect()["hw"]
    dlg.close()


def export(name, encoder, mode, success):
    path = scratch / (name + ".mp4")
    settings = dict(out=str(path), format="mp4_" + encoder.split("_")[0], range=(0., 1.),
                    size=(640, 360), preset="veryfast", hw=encoder, encoder_mode=mode)
    job = ExportJob(project.to_dict(), settings)
    result = []
    job.done.connect(lambda ok, msg: result.append((ok, msg)))
    job.run()
    print(name, result, job.attempts, flush=True)
    assert result[0][0] == success and path.exists() == success
    if success:
        info = json.loads(fu.run([fu.FFPROBE, "-v", "error", "-count_frames", "-show_streams",
                                  "-of", "json", str(path)], check=True).stdout)
        video, audio = info["streams"][:2]
        assert video["codec_name"] == encoder.split("_")[0] and int(video["nb_read_frames"]) == 30
        assert audio["codec_name"] == "aac"
    return [a["backend"] for a in job.attempts]


for enc in encoders:
    assert export(enc, enc, "explicit", True) == [enc]
with patch.dict(gpu._devices, h264_vaapi="/dev/null", hevc_vaapi="/dev/null"):
    cmd = fu.encode_command("mp4_hevc", 640, 360, 30, "x.mp4", "a.wav", hw="hevc_vaapi",
                            opts={"vf": ["hflip"], "rate": ("vbr1", 3, 6)})
    assert cmd.index("-vaapi_device") < cmd.index("-i")
    assert cmd[cmd.index("-vf") + 1] == "hflip,format=nv12,hwupload"
    assert cmd.count("-pix_fmt") == 1 and "-maxrate" in cmd and "hvc1" in cmd
    assert export("auto", "h264_vaapi", "auto", True) == ["h264_vaapi", "libx264"]
    assert export("explicit", "h264_vaapi", "explicit", False) == ["h264_vaapi"]
print("OK")
