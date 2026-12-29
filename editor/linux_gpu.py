"""Linux hardware video paths. Keep driver initialization in FFmpeg processes."""
import os
import subprocess
import threading
from pathlib import Path

from . import ffmpeg_utils as fu

UPLOAD = "format=nv12,hwupload"
_devices = {}
_preview = {}
_lock = threading.Lock()
_started = False


def render_nodes():
    return sorted(str(p) for p in Path("/dev/dri").glob("renderD[0-9]*")
                  if p.is_char_device() and os.access(p, os.R_OK | os.W_OK))


def encoder_works(enc, source):
    for node in render_nodes():
        cmd = [fu.FFMPEG, "-v", "error", "-vaapi_device", node, *source, "-vf", UPLOAD,
               "-c:v", enc, "-f", "null", "-"]
        try:
            if fu.run(cmd, timeout=5).returncode == 0:
                _devices[enc] = node
                return True
        except subprocess.TimeoutExpired:
            continue
    return False


def encoder_device(enc):
    if enc not in _devices:
        fu.available_encoders()
    if enc not in _devices:
        raise ValueError(f"No working VA-API device for {enc}")
    return _devices[enc]


def preview_args(device, w, h):
    api, node = device
    args = ["-hwaccel", api, "-hwaccel_device", node, "-hwaccel_output_format", api]
    mode = "interp_algo=bilinear:passthrough=0" if api == "cuda" else "mode=fast"
    return args, (f"scale_{api}=w={w}:h={h}:format=nv12:{mode},hwdownload,format=nv12")


def _probe():
    devices = [("vaapi", node) for node in render_nodes()]
    if Path("/dev/nvidia0").is_char_device():
        devices.append(("cuda", "0"))
    if not devices:
        return
    # Require actual decoded, scaled and downloaded frames for each codec.
    for codec, encoder, mux in (("h264", "libx264", "h264"), ("hevc", "libx265", "hevc"),
                                ("vp9", "libvpx-vp9", "ivf"), ("av1", "libaom-av1", "ivf")):
        try:
            sample = fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x192",
                             "-frames:v", "2", "-c:v", encoder, "-threads", "2",
                             "-f", mux, "-"], timeout=5)
        except subprocess.TimeoutExpired:
            continue
        if sample.returncode or not sample.stdout:
            continue
        for device in devices:
            args, vf = preview_args(device, 160, 96)
            try:
                result = fu.run([fu.FFMPEG, "-v", "error", *args, "-filter_threads", "2",
                                 "-f", mux, "-i", "-", "-vf", vf, "-pix_fmt", "bgr24",
                                 "-f", "rawvideo", "-"], input=sample.stdout, timeout=5)
            except subprocess.TimeoutExpired:
                continue
            if not result.returncode and len(result.stdout) == 2 * 160 * 96 * 3:
                _preview[codec] = device
                break


def warmup():
    global _started
    if os.getenv("ASTROCUT_CPU_RUNNER"):
        return
    with _lock:
        if not _started:
            _started = True
            threading.Thread(target=_probe, daemon=True).start()


def avc_ready():
    return "h264" in _preview


def route(media):
    info = getattr(media, "video_format", {}) or {}
    if (str(info.get("bits_per_raw_sample", "8")) not in ("0", "8")
            or info.get("color_transfer") in ("smpte2084", "arib-std-b67")
            or info.get("color_range") == "pc"
            or "10" in info.get("profile", "") or "12" in info.get("profile", "")):
        return None
    return _preview.get(getattr(media, "vcodec", ""))
