"""Export like Premiere: Frame Rate, audio bitrate / sample rate, Summary with Estimated File Size, only working
hardware encoders (constant quality), and the faster export path (big pipes, frames decoded at the size shown,
full-frame video copied by OpenCV, YUV made by OpenCV) giving the same pictures. argv: app_dir scratch_dir"""
import os, sys, time, json, subprocess
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t6_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import cv2
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor import render as R
from editor.model import Project, Clip
from editor.panels import export as ex

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)

src = os.path.join(scratch, "sample.mp4")       # 1280x720, 30 fps, 8 s, with sound
m = fu.probe(src)

def project(rate=30.0, pip=False):
    p = Project()
    p.width, p.height, p.fps = 1280, 720, int(round(rate))
    p.settings = {"rate": rate}
    p.media[src] = m
    v1, v2 = p.tracks_of("video")[-1], p.tracks_of("video")[0]
    a1 = p.tracks_of("audio")[0]
    p.clips += [Clip("video", v1.id, 0.0, 4.0, path=src, link_id="L"), Clip("audio", a1.id, 0.0, 4.0, path=src, link_id="L")]
    if pip:
        p.clips.append(Clip("video", v2.id, 0.0, 4.0, path=src, in_point=2.0, scale=0.3, pos_x=0.8, pos_y=0.25))
    return p

# --- helpers
check(fu.rate_arg(29.97) == "30000/1001" and fu.rate_arg(23.976) == "24000/1001" and fu.rate_arg(25.0) == "25",
      "exact NTSC rates for FFmpeg")
encs = fu.available_encoders()
cpu_only = os.getenv("ASTROCUT_CPU_RUNNER") == "1"
print("Hardware encoders pending" if cpu_only else "working hardware encoders:", encs)
for e in encs:
    r = fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=640x360:d=0.2", "-frames:v", "2",
                "-pix_fmt", "yuv420p", "-c:v", e, *fu.hw_quality_args(e, 19), "-f", "null", "-"])
    check(r.returncode == 0, f"listed encoder {e} works with its quality settings")
cmd = fu.encode_command("mp4_h264", 1280, 720, 29.97, "o.mp4", "a.wav", abitrate=192, arate=44100)
j = " ".join(cmd)
check("-r 30000/1001" in j and "-b:a 192k" in j and "-ar 44100" in j and "-pix_fmt yuv420p -s" in j,
      "encode command: rate, audio bitrate, sample rate, YUV input")
check("-pix_fmt bgra" in " ".join(fu.encode_command("mov_prores", 64, 64, 30, "o.mov", "a.wav")), "ProRes gets BGRA")
check("-global_quality 20" in " ".join(fu.encode_command("mp4_h264", 64, 64, 30, "o.mp4", "a.wav", 19,
                                                         hw="h264_qsv")), "Quick Sync: constant quality")
e1 = fu.estimate_size("mp4_h264", 1920, 1080, 30, 60, 19)
check(fu.estimate_size("mp4_h264", 1920, 1080, 30, 60, 28) < e1 < fu.estimate_size("mov_prores", 1920, 1080, 30, 60)
      and fu.estimate_size("mp4_hevc", 1920, 1080, 30, 60, 19) < e1 and 30e6 < e1 < 120e6,
      f"estimates are ordered and plausible ({e1 / 1e6:.0f} MB a 1080p minute)")
# big pipes: every byte arrives
p_ = fu.popen_out([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=1", "-f", "rawvideo",
                   "-pix_fmt", "bgr24", "-"], 1 << 22)
data = p_.stdout.read()
p_.wait()
check(len(data) == 320 * 240 * 3 * 30, f"popen_out reads every frame ({len(data)})")

# --- the fast paths draw the same picture
pr = project(pip=True)
fast = R.Renderer(export=True)
_, a = fast.render(pr, 1.0, 1280, 720)
a = a.copy()
slow = R.Renderer(export=True)
slow._plain_full = lambda *x: False
slow._shown_width = lambda *x: None
_, b = slow.render(pr, 1.0, 1280, 720)
diff = float(np.abs(a.astype(np.int16) - b.astype(np.int16))[:, :, :3].mean())
check(diff < 2.0, f"OpenCV copy + small PIP decode = the painted frame (mean diff {diff:.2f})")
pip_reader = next(r for k, r in fast.readers.items() if isinstance(r, R.PipeReader) and r.w < 1280)
check(400 <= pip_reader.w <= 440, f"the 30 % picture-in-picture is decoded ~{int(1280 * 0.3)} px wide ({pip_reader.w})")
fast.clear()
slow.clear()
yuv = cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_BGRA2YUV_I420)
r = subprocess.run([fu.FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", "1280x720", "-i", "-",
                    "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"], input=np.ascontiguousarray(a).tobytes(),
                   capture_output=True)
ffy = np.frombuffer(r.stdout, np.uint8)
check(len(ffy) == yuv.size and float(np.abs(ffy.astype(np.int16) - yuv.reshape(-1).astype(np.int16)).mean()) < 1.0,
      "OpenCV's YUV = FFmpeg's")

# --- GPU decoding when exporting: only for HEVC / AV1 / VP9 sources (H.264 is faster on the CPU)
from editor import playback
if not cpu_only:
    os.environ.pop("ASTROCUT_HW_DECODE", None)
m264 = fu.probe(src)
check(R.export_hw(m264) == [] and m264.vcodec == "h264", f"an H.264 source decodes on the CPU ({m264.vcodec})")
hevc = os.path.join(out, "t6_hevc.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-i", src, "-t", "2", "-an", "-c:v", "libx265", "-preset", "ultrafast",
        "-x265-params", "log-level=error", hevc])
mh = fu.probe(hevc)
if cpu_only:
    from unittest.mock import patch
    with patch.object(playback, "hw_args", return_value=["-hwaccel", "mock"]):
        check(mh.vcodec == "hevc" and R.export_hw(mh) == playback.hw_args() and not R.export_hw(m264),
              "HEVC requests acceleration, H.264 uses software (mock policy)")
    check(not encs and not R.export_hw(mh), "software only in runner")
else:
    check(mh.vcodec == "hevc" and R.export_hw(mh) == playback.hw_args() != [],
          f"an HEVC source decodes on the GPU ({mh.vcodec}, {R.export_hw(mh)})")
pg = R.PipeReader(hevc, mh.width, mh.height, 30, None, R.export_hw(mh))
pc = R.PipeReader(hevc, mh.width, mh.height, 30, None)
fg, fc = pg.frame_at(1.0), pc.frame_at(1.0)
dg = float(np.abs(fg.astype(np.int16) - fc.astype(np.int16)).mean()) if fg is not None and fc is not None else 99
label = "Software repeat" if cpu_only else "GPU-decoded export frame"
check(dg < 1.0, f"{label} = CPU-decoded one (mean diff {dg:.2f})")
pg.close()
pc.close()

# --- render speed (loose: this only catches a big slowdown)
pr = project()
rd = R.Renderer(export=True)
t0 = time.perf_counter()
for i in range(90):
    rd.render(pr, i / 30, 1280, 720)
fps_r = 90 / (time.perf_counter() - t0)
rd.clear()
print(f"render 720p export frames: {fps_r:.0f} fps")
check(fps_r > 60, f"export rendering is quick ({fps_r:.0f} fps at 720p)")

# --- the dialog
pr = project(rate=29.97)
d = ex.ExportDialog(pr, out, "t6", None)
check(d.fps_match.isChecked() and d.fps.findData(25.0) >= 0 and d.fps.findData(29.97) >= 0, "Frame Rate choices, matching the sequence")
txt = d.summary_text()
check("29.97 fps" in txt and d.est_label.text().startswith("Estimated File Size: ") and "AAC, 320 kbps, 48 kHz, Stereo" in txt
      and d.fmt.currentText() == "H.264", f"Summary ({txt!r})")
est = d.estimated
d.target_val.setValue(d.target_val.value() / 2)
check(d.estimated < est, "lower bitrate -> smaller estimate")
check((d.hw.currentData() or "") == next((e for e in encs if e.startswith("h264_")), ""),
      "hardware encoding chosen when it works here, software otherwise")
d.fmt.setCurrentIndex(d.fmt.findData("wav"))
check("No video" in d.summary_text() and not d.fps.isEnabled(), "audio only: no video line")
d.fmt.setCurrentIndex(d.fmt.findData("mp4_h264"))
d.fps_match.setChecked(False)
d.fps.setCurrentIndex(d.fps.findData(25.0))
d.abitrate.setCurrentIndex(d.abitrate.findData(192))
d.arate.setCurrentIndex(d.arate.findData(44100))
got = []
d.queued.connect(got.append)
dst = os.path.join(out, "t6_export.mp4")
d.set_output(dst)
d.hw.setCurrentIndex(0)
d._go()
st = got[-1]
check(st["fps"] == 25.0 and st["abitrate"] == 192 and st["arate"] == 44100, "the dialog's settings are queued")
st["range"] = (0.0, 2.0)
st["preset"] = "veryfast"
job = ex.ExportJob(pr.to_dict(), st)
res = []
job.done.connect(lambda ok, msg: res.append((ok, msg)))
loop = QEventLoop()
job.done.connect(lambda *a: loop.quit())
QTimer.singleShot(120000, loop.quit)
t0 = time.perf_counter()
job.start()
loop.exec()
job.wait()
print(f"export 2 s: {time.perf_counter() - t0:.2f}s")
check(res and res[0][0], f"export finished ({res})")
info = json.loads(fu.run([fu.FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", dst]).stdout or b"{}")
vs = next((x for x in info.get("streams", []) if x["codec_type"] == "video"), {})
au = next((x for x in info.get("streams", []) if x["codec_type"] == "audio"), {})
check(vs.get("r_frame_rate") == "25/1" and int(vs.get("nb_frames", 0)) == 50, f"25 fps, 50 frames ({vs.get('r_frame_rate')}, {vs.get('nb_frames')})")
check(au.get("sample_rate") == "44100" and 150000 < int(au.get("bit_rate", 0)) < 230000,
      f"audio 44.1 kHz, ~192 kbps ({au.get('sample_rate')}, {au.get('bit_rate')})")
# the exported picture: the frame at 1 s matches the renderer's
fr = fu.run([fu.FFMPEG, "-v", "error", "-ss", "1.0", "-i", dst, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt",
             "bgr24", "-"]).stdout
ref = R.Renderer(export=True)
_, rf = ref.render(pr, 1.0, 1280, 720)
ref.clear()
got_f = np.frombuffer(fr, np.uint8).reshape(720, 1280, 3) if len(fr) == 1280 * 720 * 3 else None
d2 = float(np.abs(got_f.astype(np.int16) - rf[:, :, :3].astype(np.int16)).mean()) if got_f is not None else 99
check(d2 < 6, f"the exported frame looks like the render (mean diff {d2:.1f})")

print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
