"""Export modes (roadmap batch G, P-18): video + audio, video only (Export Audio off: no audio stream, no mix),
audio only (MP3 / WAV: no video stream), the sidecar .srt with a video-only export, cancelling a job (no partial
file left, "Cancelled"), the dialog's Export Audio option (summary, settings, disabled where it does not apply)
and the encoder command lines. argv: app_dir scratch_dir"""
import os, sys, json
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "g2_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project, Track, parse_srt
from editor.panels import export as ex

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)

work = os.path.join(out, f"g2_{os.getpid()}")
os.makedirs(work, exist_ok=True)
tone = os.path.join(work, "tone.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ar", "48000", tone])

def project():
    p = Project()
    p.width, p.height = 320, 180
    v1 = p.tracks_of("video")[-1]
    a1 = p.tracks_of("audio")[0]
    cap = Track("caption", "Captions")
    p.tracks.insert(0, cap)
    p.media[tone] = fu.probe(tone)
    p.clips += [Clip("color", v1.id, 0.0, 2.0, fill="#3060c0"),
                Clip("audio", a1.id, 0.0, 2.0, path=tone),
                Clip("text", cap.id, 0.5, 1.0, text="Hello")]
    return p

def streams(path):
    r = fu.run([fu.FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path])
    d = json.loads(r.stdout.decode("utf-8", "ignore") or "{}")
    kinds = sorted(s.get("codec_type") for s in d.get("streams", []))
    return kinds, float(d.get("format", {}).get("duration", 0) or 0)

def settings(fmt, name, **kw):
    st = {"out": os.path.join(work, name), "format": fmt, "size": (320, 180), "crf": 23, "preset": "veryfast",
          "hw": "", "range": (0.0, 2.0), "loudnorm": False, "srt": False, "fps": 25.0, "abitrate": 128,
          "arate": 48000}
    st.update(kw)
    return st

def export(st, cancel_after=None):
    job = ex.ExportJob(project().to_dict(), st)
    res, prog = [], []
    job.done.connect(lambda ok, msg: res.append((ok, msg)))
    def on_prog(f, msg):
        prog.append(msg)
        if cancel_after is not None and msg.startswith("Frame") and f >= cancel_after:
            job.cancel()
    job.progress.connect(on_prog)
    job.run()                       # in this thread: the signals arrive at once
    return res[-1] if res else (None, ""), prog

# --- encoder command lines
cmd = fu.encode_command("mp4_h264", 320, 180, 25.0, "o.mp4", "mix.wav")
check("-map" in cmd and "1:a" in cmd and "aac" in cmd and "-shortest" in cmd, "with audio: mix mapped, AAC")
cmd = fu.encode_command("mp4_h264", 320, 180, 25.0, "o.mp4", "")
check(cmd.count("-i") == 1 and "1:a" not in cmd and "-an" in cmd and "aac" not in cmd and "-shortest" not in cmd
      and cmd[-1] == "o.mp4", f"video only: one input, -an ({' '.join(cmd[-8:])})")
cmd = fu.encode_command("mov_prores", 320, 180, 25.0, "o.mov", "")
check("-an" in cmd and "pcm_s16le" not in cmd and "prores_ks" in cmd, "ProRes video only")
check(fu.estimate_size("mp4_h264", 320, 180, 25, 10, 19, 0) < fu.estimate_size("mp4_h264", 320, 180, 25, 10, 19, 320)
      and fu.estimate_size("mov_prores", 320, 180, 25, 10, 19, 0)
      < fu.estimate_size("mov_prores", 320, 180, 25, 10, 19, 320), "size estimate without audio is smaller")

# --- video + audio (the default)
(ok, msg), prog = export(settings("mp4_h264", "av.mp4"))
kinds, dur = streams(os.path.join(work, "av.mp4"))
check(ok and kinds == ["audio", "video"] and abs(dur - 2.0) < 0.15, f"MP4 video + audio ({kinds}, {dur:.2f} s)")
check(any(m.startswith("Mixing audio") for m in prog), "the audio is mixed")

# A bounded mix can end partway through the last scheduled frame. Decode the
# file rather than relying on the input count or the container's duration.
for name, end, expected in (("partial", 1.944783, 117), ("whole", 1.95, 117),
                            ("next", 1.95025, 118)):
    path = os.path.join(work, name + ".mp4")
    (ok, msg), _ = export(settings("mp4_h264", name + ".mp4", fps=60., range=(0., end)))
    check(ok, f"{name} export: {msg}")
    if ok:
        result = fu.run([fu.FFPROBE, "-v", "error", "-show_frames", "-show_entries",
                         "frame=media_type,pts:stream=codec_type,time_base,duration_ts",
                         "-of", "json", path], check=True)
        data = json.loads(result.stdout)
        streams_by_type = {x["codec_type"]: x for x in data["streams"]}
        pts = [x["pts"] for x in data["frames"] if x["media_type"] == "video"]
        num, den = map(int, streams_by_type["video"]["time_base"].split("/"))
        check(len(pts) == expected and all(t * num * 60 == i * den for i, t in enumerate(pts)),
              f"{name}: {len(pts)} frames with continuous PTS, expected {expected}")
        audio = streams_by_type["audio"]
        check(audio["time_base"] == "1/48000" and abs(audio["duration_ts"] - round(end * 48000)) <= 1,
              f"{name}: bounded AAC duration {audio['duration_ts']} samples")

# --- video only
(ok, msg), prog = export(settings("mp4_h264", "v.mp4", audio=False, srt=True))
kinds, dur = streams(os.path.join(work, "v.mp4"))
check(ok and kinds == ["video"] and abs(dur - 2.0) < 0.15, f"MP4 video only: no audio stream ({kinds}, {dur:.2f} s)")
check(not any(m.startswith("Mixing audio") for m in prog), "video only: no audio mix")
srt = os.path.join(work, "v.srt")
check(os.path.exists(srt) and parse_srt(open(srt, encoding="utf-8").read()) == [(0.5, 1.5, "Hello")],
      "video only: the sidecar .srt is still written")
(ok, msg), _ = export(settings("mov_prores", "v.mov", audio=False))
kinds, _ = streams(os.path.join(work, "v.mov"))
check(ok and kinds == ["video"], f"ProRes video only ({kinds})")
(ok, msg), _ = export(settings("gif", "v.gif", audio=True))
kinds, _ = streams(os.path.join(work, "v.gif"))
check(ok and kinds == ["video"], f"GIF: never audio ({kinds})")

# --- audio only
for fmt, name in (("mp3", "a.mp3"), ("wav", "a.wav")):
    (ok, msg), prog = export(settings(fmt, name, audio=False))      # audio formats ignore the option
    kinds, dur = streams(os.path.join(work, name))
    check(ok and kinds == ["audio"] and abs(dur - 2.0) < 0.15, f"{fmt.upper()} audio only ({kinds}, {dur:.2f} s)")

# --- cancel
dst = os.path.join(work, "cancel.mp4")
(ok, msg), prog = export(settings("mp4_h264", "cancel.mp4", range=(0.0, 2.0)), cancel_after=0.2)
check(ok is False and msg == "Cancelled", f"cancel: done(False, 'Cancelled') ({ok}, {msg!r})")
check(not os.path.exists(dst), "cancel: no partial file left")
frames = [int(m.split()[1].split("/")[0]) for m in prog if m.startswith("Frame")]
check(frames and max(frames) < 25, f"cancel: stops soon after the request ({max(frames or [0])}/50)")
(ok, msg), _ = export(settings("mp4_h264", "after.mp4"))
check(ok and os.path.exists(os.path.join(work, "after.mp4")), "an export after a cancel works")

# --- the dialog
pr = project()
d = ex.ExportDialog(pr, work, "g2", None)
check(d.audio.isChecked() and d.audio.isEnabled(), "Export Audio: on by default for MP4")
txt = d.summary_text()
check("AAC, 320 kbps" in txt, "summary with audio")
est = d.estimated
d.audio.setChecked(False)
txt = d.summary_text()
check("No audio" in txt and not d.abitrate.isEnabled() and not d.arate.isEnabled() and not d.loud.isEnabled()
      and d.estimated < est, f"Export Audio off: summary 'No audio', audio options disabled, smaller estimate")
got = []
d.queued.connect(got.append)
d.set_output(os.path.join(work, "dlg.mp4"))
d.hw.setCurrentIndex(0)
d._go()
check(got and got[-1]["audio"] is False, "settings: audio False")
d2 = ex.ExportDialog(pr, work, "g2b", None)
d2.fmt.setCurrentIndex(d2.fmt.findData("wav"))
check(not d2.audio.isEnabled() and "Uncompressed, 16 bit" in d2.summary_text(), "WAV: option disabled, audio kept")
d2.audio.setChecked(False)
check("Uncompressed, 16 bit" in d2.summary_text(), "WAV ignores the unchecked box")
d2.fmt.setCurrentIndex(d2.fmt.findData("gif"))
check(not d2.audio.isEnabled() and "No audio" in d2.summary_text(), "GIF: no audio")
got2 = []
d2.queued.connect(got2.append)
d2.fmt.setCurrentIndex(d2.fmt.findData("mp3"))
d2.set_output(os.path.join(work, "dlg.mp3"))
d2._go()
check(got2 and got2[-1]["audio"] is True, "MP3 settings: audio True even with the box unchecked")

print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
