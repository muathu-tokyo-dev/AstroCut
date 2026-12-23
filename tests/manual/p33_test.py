"""P-33 Export Settings like Premiere Pro 2021 + safe output + captions inside In/Out.
Dialog: Source/Output tabs, Source Scaling, crop, ruler range, formats and presets (built-in, Custom, save /
import / delete), bitrate settings, Summary, Estimated File Size, Match Sequence Settings, Effects tab.
Encoder lines: VBR/CBR/2-pass, ProRes profiles, PCM 24 bit, audio-only MP4. Jobs: 2-pass, crop + Scale To Fit,
overlays, LUT, limiter, alpha only, frame blending, optical flow, start timecode, metadata, mono, Export Video
off, burn-in vs sidecar, cues clipped to [In, Out). Safety: existing files never replaced without consent, kept
on cancel / encoder error / failed .srt move, a file appearing meanwhile, Retry, source media protected, Export
button (Encoding window), Import into project. argv: app_dir scratch_dir"""
import hashlib, json, os, shutil, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "p33_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import export_settings as es
from editor import ffmpeg_utils as fu
from editor.export_qc import loudness_rows
from editor.model import Clip, Project, Track, parse_srt
from editor.panels import export as ex
from editor.panels import export_dialog as xd

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()

QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

work = os.path.join(out, f"p33_{os.getpid()}")
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work)
tone = os.path.join(work, "tone.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=14", "-ar", "48000", tone])
store = QSettings(ini, QSettings.Format.IniFormat)

def project(dur=2.0, caption=(0.5, 1.5), text="HELLO CAPTION"):
    p = Project()
    p.width, p.height = 320, 180
    p.seq_meta(p.seq_id)["name"] = "Interview"
    v1 = p.tracks_of("video")[-1]
    a1 = p.tracks_of("audio")[0]
    cap = Track("caption", "Captions")
    p.tracks.insert(0, cap)
    p.media[tone] = fu.probe(tone)
    p.clips += [Clip("color", v1.id, 0.0, dur, fill="#3060c0"), Clip("audio", a1.id, 0.0, dur, path=tone)]
    if caption:
        p.clips.append(Clip("text", cap.id, caption[0], caption[1], text=text))
    return p

def settings(fmt, name, **kw):
    st = {"out": os.path.join(work, name), "format": fmt, "size": (320, 180), "crf": 23, "preset": "veryfast",
          "hw": "", "range": (0.0, 2.0), "loudnorm": False, "fps": 25.0, "abitrate": 128, "arate": 48000,
          "captions": "none", "qc": False}
    st.update(kw)
    return st

def run_job(st, pr=None, on_progress=None):
    job = ex.ExportJob((pr or project()).to_dict(), st)
    res = []
    job.done.connect(lambda ok, msg: res.append((ok, msg)))
    if on_progress:
        job.progress.connect(lambda f, m: on_progress(job, f, m))
    job.run()
    return res[-1] if res else (None, "")

def probe(path):
    r = fu.run([fu.FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path])
    return json.loads(r.stdout.decode("utf-8", "ignore") or "{}")

def frame(path, t=1.0, size=None):
    r = fu.run([fu.FFMPEG, "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-f", "rawvideo",
                "-pix_fmt", "bgr24", "-"])
    info = probe(path)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    w, h = size or (v["width"], v["height"])
    return np.frombuffer(r.stdout, np.uint8)[:w * h * 3].reshape(h, w, 3)

def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()

def leftovers():
    return [f for f in os.listdir(work) if ".astrocut-" in f]

# ================================================================== dialog: Premiere 2021 layout
pr = project()
d = ex.ExportDialog(pr, work, "Interview", None, settings=store, playhead=1.0)
d.show()
pump()
check(d.windowTitle() == "Export Settings", "window title Export Settings")
check([d.view_tabs.tabText(i) for i in range(d.view_tabs.count())] == ["Source", "Output"]
      and d.view_tabs.currentIndex() == 1, "Source / Output tabs, Output first")
check([d.tabs.tabText(i) for i in range(d.tabs.count())] ==
      ["Effects", "Video", "Audio", "Multiplexer", "Captions", "Publish"] and d.tabs.currentIndex() == 1,
      "Effects | Video | Audio | Multiplexer | Captions | Publish, Video open")
check([d.fmt.itemText(i) for i in range(d.fmt.count())] ==
      ["Animated GIF", "H.264", "HEVC (H.265)", "MP3", "QuickTime", "Waveform Audio"]
      and d.fmt.currentText() == "H.264", "format list in Premiere's order, H.264 by default")
check(d.preset.currentText() == "Match Source - High bitrate", f"default preset ({d.preset.currentText()})")
check([d.scaling.itemText(i) for i in range(d.scaling.count())] ==
      ["Scale To Fit", "Scale To Fill", "Stretch To Fill", "Scale To Fit Black Borders",
       "Change Output Size To Match Source"], "Source Scaling options")
check([d.interp.itemText(i) for i in range(d.interp.count())] == ["Frame Sampling", "Frame Blending", "Optical Flow"],
      "Time Interpolation options")
texts = {b.text() for b in d.findChildren(xd.QPushButton)}
check({"Metadata…", "Queue", "Export", "Cancel", "Match Source"} <= texts, f"buttons ({sorted(texts)})")
checks = {c.text() for c in d.findChildren(xd.QCheckBox)}
check({"Match Sequence Settings", "Export Video", "Export Audio", "Use Maximum Render Quality", "Use Previews",
       "Import into project", "Set Start Timecode", "Render Alpha Channel Only", "Render at Maximum Depth",
       "Lumetri Look/LUT", "Image Overlay", "Name Overlay", "Timecode Overlay", "Video Limiter",
       "Loudness Normalization"} <= checks, "Premiere's check boxes and export effects")
check(d.out_link.text().count("Interview.mp4") == 1 and "href" in d.out_link.text(), "Output Name is a blue link")
txt = d.summary_text()
check("VBR, 1 pass, Target 10.00 Mbps, Max 12.00 Mbps" in txt and "AAC, 320 kbps, 48 kHz, Stereo" in txt
      and "320x180 (1.0), 30 fps, Progressive" in txt and "Source: Sequence, Interview" in txt, f"Summary ({txt!r})")
est = d.estimated
check(abs(est - (10e6 + 320e3) / 8 * 2.0) < 2000 and d.est_label.text().startswith("Estimated File Size: "),
      f"estimate from the bitrate ({est})")
d.target_val.setValue(5)
check(d.preset.currentText() == "Custom" and d.estimated < est, "editing a value -> Custom, smaller estimate")
d.rate_mode.setCurrentIndex(d.rate_mode.findData("cbr"))
check(not d.bitrate_section.form.isRowVisible(2) and "CBR, Target 5.00 Mbps" in d.summary_text(),
      "CBR hides Maximum Bitrate")
d.rate_mode.setCurrentIndex(d.rate_mode.findData("vbr2"))
st = d.collect()
check(st["rate"][0] == ("vbr1" if st["hw"] else "vbr2"), "VBR 2 pass only with software encoding")
d.hw.setCurrentIndex(d.hw.findData(""))
d.rate_mode.setCurrentIndex(d.rate_mode.findData("vbr2"))
check(d.rate_mode.model().item(d.rate_mode.findData("vbr2")).isEnabled() and d.collect()["rate"][0] == "vbr2" and "Software Encoding" in d.summary_text(), "software: 2 pass")
d.fmt.setCurrentIndex(d.fmt.findData("mov_prores"))
check(d.output().endswith(".mov") and d.preset.currentText() == "Apple ProRes 422 HQ"
      and d.basic_video.form.isRowVisible(d.codec) and d.bitrate_section.isHidden(),
      "QuickTime: .mov, ProRes presets, Video Codec row, no bitrate")
d.preset.setCurrentIndex(d.preset.findText("Apple ProRes 4444"))
d._preset_chosen(d.preset.currentIndex())
check(d.collect()["prores"] == 4 and "Apple ProRes 4444" in d.summary_text(), "ProRes 4444 preset")
d.fmt.setCurrentIndex(d.fmt.findData("wav"))
check(d.no_video.isVisible() and d.basic_audio.form.isRowVisible(d.bits) and d.output().endswith(".wav")
      and "Video:" not in d.summary_text() and "No video" in d.summary_text(), "WAV: no video, Sample Size")
d.preset.setCurrentIndex(d.preset.findText("Waveform Audio 48kHz 24-bit"))
d._preset_chosen(d.preset.currentIndex())
check(d.collect()["bits"] == 24 and "Uncompressed, 24 bit" in d.summary_text(), "24-bit WAV preset")
d.fmt.setCurrentIndex(d.fmt.findData("mp4_h264"))
d.match_seq.setChecked(True)
check(not d.fmt.isEnabled() and d.preset.currentText() == "Match Source - High bitrate"
      and d.collect()["size"] == (320, 180), "Match Sequence Settings locks H.264 at the sequence settings")
d.match_seq.setChecked(False)
check(d.fmt.isEnabled(), "unchecked: editable again")
check((d.width_.value(), d.height_.value(), d.fps.currentData()) == (320, 180, pr.rate),
      "matched controls show the sequence settings")
d.fps_match.click()
d.size_match.click()
check(d.collect()["size"] == (320, 180) and d.collect()["fps"] == pr.rate, "first unlock keeps matched values")
d.fps.setCurrentIndex(d.fps.findData(60.))
d.width_.setValue(1280)
d.match_source_btn.click()
d.scaling.setCurrentIndex(d.scaling.findData("match"))
d._set_crop((10, 8, 10, 8))
check((d.width_.value(), d.height_.value(), d.fps.currentData()) == (300, 164, pr.rate)
      and "300x164" in d.summary_text(), "matched controls follow crop and Summary")
d.size_match.click()
d.fps_match.click()
check(d.collect()["size"] == (1280, 720) and d.collect()["fps"] == 60., "restore custom size and rate")
d._set_crop((0, 0, 0, 0))
d.scaling.setCurrentIndex(0)
d._match_source()
# Video tab: width keeps the aspect with the chain on, Match Source restores
d.size_match.setChecked(False)
d.width_.setValue(640)
check(int(d.height_.value()) == 360 and d.collect()["size"] == (640, 360), "chain keeps 16:9")
d._match_source()
check(d.collect()["size"] == (320, 180) and d.size_match.isChecked(), "Match Source")
# user presets: save, list after reopening, import a file, delete
d.target_val.setValue(7)
d.fx["name"].check.setChecked(True)
saved = d.save_preset("My Review")
check(d.preset.currentText() == "My Review" and saved["values"]["rate"][1] == 7 and saved["values"]["effects"]["name"]["on"],
      "Save Preset (with effects)")
d2 = ex.ExportDialog(pr, work, "Interview", None, settings=store)
i = d2.preset.findText("My Review")
check(i >= 0, "saved preset listed in a new dialog")
d2.preset.setCurrentIndex(i)
d2._preset_chosen(i)
check(d2.target_val.value() == 7 and d2.fx["name"].on(), "applying a user preset")
pfile = os.path.join(work, "Client.json")
json.dump({"name": "Client 4K", "format": "mp4_hevc", "values": {"size": [640, 360], "rate": ["cbr", 3, 3]}},
          open(pfile, "w"))
d2.import_preset(pfile)
check(d2.fmt.currentData() == "mp4_hevc" and d2.preset.currentText() == "Client 4K"
      and d2.collect()["size"] == (640, 360) and d2.collect()["rate"][0] == "cbr", "Import Preset")
check(d2.delete_preset(confirm=False) and d2.preset.findText("Client 4K") < 0, "Delete Preset")
d2.reject()
# ruler range, Set In / Out, crop, preview pictures
d._seek(0.5)
d._set_in()
d._seek(1.5)
d._set_out()
check(d.range.currentData() == "custom" and d.collect()["range"] == (0.5, 1.5), "In/Out on the ruler -> Custom")
d._set_crop((40, 0, 40, 0))
d.view_tabs.setCurrentIndex(1)
d._render_preview()
img = d.preview.img
check(img is not None and img.width() == 320 and img.height() == 180, "Output preview at the output size")
edge = QColor(img.pixel(5, 90))
mid = QColor(img.pixel(160, 90))
check(edge.blue() < 30 and mid.blue() > 150, f"Scale To Fit: cropped picture with black bars ({edge.name()} {mid.name()})")
d.crop_tool.setChecked(True)
d.view_tabs.setCurrentIndex(0)
d._render_preview()
check(d.preview.crop == (40, 0, 40, 0) and d.preview.img.width() == 320, "Source tab shows the crop box")
d.scaling.setCurrentIndex(d.scaling.findData("match"))
check(d.collect()["size"] == (240, 180), "Change Output Size To Match Source: cropped size")
d.reject()

# ================================================================== encoder command lines
j = " ".join(fu.encode_command("mp4_h264", 64, 64, 25, "o.mp4", "a.wav", opts={"rate": ("vbr1", 10, 12)}))
check("-b:v 10M -maxrate 12M -bufsize 24M" in j and "-crf" not in j, "VBR 1 pass")
j = " ".join(fu.encode_command("mp4_h264", 64, 64, 25, "o.mp4", "a.wav", opts={"rate": ("cbr", 8, 8)}))
check("nal-hrd=cbr" in j and "-minrate 8M" in j, "CBR")
c1 = fu.encode_command("mp4_h264", 64, 64, 25, "o.mp4", "a.wav", opts={"rate": ("vbr2", 4, 6), "pass": (1, "lg")})
check("-pass 1" in " ".join(c1) and c1[-3:] == ["-f", "null", "-"] and "a.wav" not in c1, "pass 1: picture only, no file")
j = " ".join(fu.encode_command("mp4_h264", 64, 64, 25, "o.mp4", "a.wav",
                               opts={"profile": "High", "level": "4.2", "keyint": 50, "channels": 1,
                                     "metadata": {"title": "T"}}))
check("-profile:v high -level:v 4.2 -g 50" in j and "-ac 1" in j and "title=T" in j, "profile, level, keyframes, mono, metadata")
j = " ".join(fu.encode_command("mov_prores", 64, 64, 25, "o.mov", "a.wav", opts={"prores": 4, "bits": 24}))
check("-profile:v 4 -pix_fmt yuva444p10le" in j and "pcm_s24le" in j, "ProRes 4444 + 24-bit")
c = fu.encode_command("mp4_h264", 64, 64, 25, "o.mp4", "a.wav", abitrate=192, opts={"video": False})
check("-vn" in c and "aac" in c and "rawvideo" not in c, "Export Video off: audio-only MP4")
check(fu.encode_command("mp3", 0, 0, 25, "o.mp3", "a.wav")[-5:-3] == ["-b:a", "320k"] or "320k" in
      fu.encode_command("mp3", 0, 0, 25, "o.mp3", "a.wav"), "older MP3 command unchanged (320k)")
check(ex.loud_target({"loudnorm": True}) == -14.0 and ex.loud_target({"loudnorm": -23.0}) == -23.0
      and ex.loud_target({"loudnorm": False}) is None, "loudness target")
cmd = fu.build_audio_mix_command(project(), os.path.join(work, "m.wav"), work, loudnorm=-23.0)
graph = open(cmd[cmd.index(next(x for x in cmd if "filter_complex" in x)) + 1], encoding="utf-8").read()
check("loudnorm=I=-23" in graph, "mix normalizes to the chosen target")
check(loudness_rows("Summary:\n I: -23.2 LUFS\n Peak: -3.0 dBFS", -23.0)[0][1] == "−23 ± 1 LUFS", "QC target text")

# ================================================================== P-33B: caption cues inside [In, Out)
pr = project(dur=14, caption=(9.0, 4.0), text="Range")          # Clip(start, duration)
pr.clips.append(Clip("text", pr.tracks[0].id, 8.0, 2.0, text="Before"))
pr.clips.append(Clip("text", pr.tracks[0].id, 12.0, 0.5, text="After out"))
cues = es.caption_cues(pr, 10.0, 12.0)
check(cues == [(0.0, 2.0, "Range")], f"9–13 s cue exported 10–12 s -> 0–2 s, edge-touching cues dropped ({cues})")
ok, path = run_job(settings("mp4_h264", "range.mp4", range=(10.0, 12.0), captions="sidecar", audio=False), pr)
srt = open(es.sidecar_path(path), encoding="utf-8").read() if ok else ""
check(ok and "00:00:00,000 --> 00:00:02,000" in srt and "Before" not in srt and "After" not in srt,
      f"sidecar clipped to the range ({srt!r})")

# ================================================================== jobs
ok, p_plain = run_job(settings("mp4_h264", "plain.mp4", captions="sidecar"))
check(ok and os.path.exists(es.sidecar_path(p_plain)), "sidecar written next to the video")
ok, p_burn = run_job(settings("mp4_h264", "burn.mp4", captions="burn"))
diff = np.abs(frame(p_plain).astype(int) - frame(p_burn).astype(int)).max()
check(ok and diff > 60 and not os.path.exists(es.sidecar_path(p_burn)), f"burn-in draws the caption, sidecar does not ({diff})")
ok, p2 = run_job(settings("mp4_h264", "twopass.mp4", rate=("vbr2", 1, 2)))
info = probe(p2) if ok else {}
v = next((s for s in info.get("streams", []) if s["codec_type"] == "video"), {})
check(ok and int(v.get("nb_frames", 0)) == 50, f"VBR 2 pass export ({v.get('nb_frames')})")
ok, p3 = run_job(settings("mp4_h264", "square.mp4", size=(320, 320), crop=(80, 0, 80, 0), scaling="fit"))
f3 = frame(p3) if ok else None
check(ok and f3.shape[:2] == (320, 320) and f3[160, 5].max() < 30 and f3[160, 315].max() < 30
      and f3[5, 160][0] > 150 and f3[160, 160][0] > 150,
      "crop + Scale To Fit into a square: black bars, picture in the middle")
ok, p4 = run_job(settings("mp4_h264", "fill.mp4", size=(320, 320), scaling="fill"))
check(ok and frame(p4)[5, 160][0] > 150, "Scale To Fill: no bars")
fx = {"name": {"on": True, "format": "sequence", "position": "Top Left", "size": 12, "opacity": 100},
      "timecode": {"on": True, "source": "sequence", "position": "Bottom Center", "size": 12, "opacity": 100}}
ok, p5 = run_job(settings("mp4_h264", "overlay.mp4", effects=fx))
f5, f0 = frame(p5), frame(p_plain)
check(ok and np.abs(f5[10:40, 10:120].astype(int) - f0[10:40, 10:120].astype(int)).max() > 80
      and np.abs(f5[140:175, 100:220].astype(int) - f0[140:175, 100:220].astype(int)).max() > 80,
      "Name and Timecode Overlay drawn")
png = os.path.join(work, "logo.png")
logo = QImage(40, 40, QImage.Format.Format_RGB32)
logo.fill(QColor("#ff0000"))
logo.save(png)
ok, p6 = run_job(settings("mp4_h264", "logo.mp4", effects={"image": {"on": True, "path": png, "position": "Top Left",
                                                                      "size": 400, "opacity": 100}}))
px = frame(p6)[20, 25] if ok else (0, 0, 0)
check(ok and px[2] > 200 and px[0] < 80, f"Image Overlay ({px})")
cube = os.path.join(work, "invert.cube")
with open(cube, "w") as f:
    f.write("LUT_3D_SIZE 2\n" + "".join(f"{1 - r} {1 - g} {1 - b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
ok, p7 = run_job(settings("mp4_h264", "lut.mp4", effects={"lut": {"on": True, "path": cube, "intensity": 100}}))
px7, px0 = frame(p7)[90, 160].astype(int), f0[90, 160].astype(int)
check(ok and abs((px7[0] + px0[0]) - 255) < 30, f"Lumetri Look/LUT applied ({px0} -> {px7})")
ok, p8 = run_job(settings("mp4_h264", "limit.mp4", effects={"limiter": {"on": True, "min": 0, "max": 20, "method": "Luma"}}))
luma = lambda a: (a[..., :3].astype(float) @ [0.114, 0.587, 0.299]).max()
y8, y0 = (luma(frame(p8)), luma(frame(p_plain))) if ok else (999, 0)
check(ok and y8 <= 255 * 0.2 + 6 and y8 < y0, f"Video Limiter: luma at most 20% ({y0:.0f} -> {y8:.0f})")
ok, p9 = run_job(settings("mp4_h264", "alpha.mp4", alpha_only=True))
check(ok and frame(p9)[90, 160].min() > 230, "Render Alpha Channel Only: opaque = white")
ok, p10 = run_job(settings("mp4_h264", "blend30.mp4", fps=30.0, interp="blending"))
v = next((s for s in probe(p10)["streams"] if s["codec_type"] == "video"), {}) if ok else {}
check(ok and v.get("r_frame_rate") == "30/1" and int(v.get("nb_frames", 0)) == 60, "Frame Blending 25 -> 30 fps")
ok, p11 = run_job(settings("mp4_h264", "flow30.mp4", fps=30.0, interp="optical"))
v = next((s for s in probe(p11)["streams"] if s["codec_type"] == "video"), {}) if ok else {}
check(ok and v.get("r_frame_rate") == "30/1", f"Optical Flow 25 -> 30 fps ({v.get('r_frame_rate')})")
ok, p12 = run_job(settings("mp4_h264", "meta.mp4", start_tc="01:00:00:00", metadata={"title": "Cut A"},
                           comments="Review", channels=1, arate=44100))
info = probe(p12) if ok else {}
tags = info.get("format", {}).get("tags", {})
au = next((s for s in info.get("streams", []) if s["codec_type"] == "audio"), {})
tcs = [s.get("tags", {}).get("timecode") for s in info.get("streams", [])] + [tags.get("timecode")]
check(ok and tags.get("title") == "Cut A" and tags.get("comment") == "Review" and "01:00:00:00" in tcs
      and au.get("channels") == 1 and au.get("sample_rate") == "44100", f"timecode, metadata, mono ({tags}, {tcs})")
ok, p13 = run_job(settings("mp4_h264", "audio_only.mp4", video=False))
kinds = sorted(s["codec_type"] for s in probe(p13).get("streams", [])) if ok else []
check(ok and kinds == ["audio"], f"Export Video off: audio only ({kinds})")
ok, p14 = run_job(settings("wav", "pcm24.wav", bits=24))
check(ok and probe(p14)["streams"][0]["codec_name"] == "pcm_s24le", "24-bit WAV")
ok, p15 = run_job(settings("mov_prores", "p4444.mov", prores=4))
v = probe(p15)["streams"][0] if ok else {}
check(ok and "4444" in (v.get("profile") or ""), f"ProRes 4444 ({v.get('profile')})")
check(not leftovers(), f"no temporary files left ({leftovers()})")

# ================================================================== P-33A: the destination is safe
keep = os.path.join(work, "keep.mp4")
open(keep, "wb").write(b"old video")
h0 = sha(keep)
ok, got = run_job(settings("mp4_h264", "keep.mp4"))
check(ok and os.path.basename(got) == "keep_2.mp4" and sha(keep) == h0, "an existing file is kept: next free name")
def cancel_mid(job, f, m):
    if m.startswith("Frame") and f > 0.3:
        job.cancel()
ok, msg = run_job(settings("mp4_h264", "keep.mp4", replace=True), on_progress=cancel_mid)
check(ok is False and msg == "Cancelled" and sha(keep) == h0 and not leftovers(), "Cancel with Replace: old file intact")
ok, msg = run_job(settings("mp4_h264", "keep.mp4", replace=True, hw="h264_doesnotexist"))
check(ok is False and sha(keep) == h0 and not leftovers(), f"encoder error: old file intact ({msg[:60]!r})")
pair = os.path.join(work, "pair.mp4")
open(pair, "wb").write(b"old pair")
os.makedirs(os.path.join(work, "pair.srt"))
hp = sha(pair)
ok, msg = run_job(settings("mp4_h264", "pair.mp4", replace=True, captions="sidecar"))
check(ok is False and sha(pair) == hp and not leftovers(), f"failed .srt move puts the old video back ({msg[:60]!r})")
late = os.path.join(work, "late.mp4")
def appear(job, f, m):
    if m.startswith("Frame") and not os.path.exists(late):
        open(late, "wb").write(b"someone else")
ok, got = run_job(settings("mp4_h264", "late.mp4"), on_progress=appear)
check(ok and os.path.basename(got) == "late_2.mp4" and open(late, "rb").read() == b"someone else",
      "a file appearing during the export is not replaced")
ok, got = run_job(settings("mp4_h264", "keep.mp4", replace=True))
check(ok and got == keep and sha(keep) != h0 and probe(keep).get("streams"), "Replace (confirmed) writes the new file")
check(es.conflicts(os.path.join(work, "plain.mp4"), True) == [os.path.join(work, "plain.mp4"),
      es.sidecar_path(os.path.join(work, "plain.mp4"))], "conflicts list the video and the .srt")
only_srt = os.path.join(work, "solo.mp4")
open(es.sidecar_path(only_srt), "w").write("x")
check(es.conflicts(only_srt, True) == [es.sidecar_path(only_srt)] and
      es.next_free(only_srt, True).endswith("solo_2.mp4"), "an existing .srt alone is a conflict too")
check(es.next_free(os.path.join(work, "Seq.mp4"), False, {os.path.join(work, "Seq.mp4")}).endswith("Seq_2.mp4"),
      "two sequences with the same name get different files")
# the dialog: source media refused, conflict choices
pr = project()
d = ex.ExportDialog(pr, work, "x", None, settings=store)
d.set_output(tone.replace(".wav", ".mp4"))
d.fmt.setCurrentIndex(d.fmt.findData("wav"))
d.set_output(tone)
got = []
d.queued.connect(got.append)
d._go()
check(not got, "the project's own source media is never an output")
d.fmt.setCurrentIndex(d.fmt.findData("mp4_h264"))
d.set_output(keep)
d._ask_conflict = lambda paths, sug: "cancel"
d._go()
check(not got, "conflict: Cancel stops")
d._ask_conflict = lambda paths, sug: "rename"
d._go()
check(got and got[-1]["out"] == es.next_free(keep, False) and not got[-1].get("replace"), "conflict: use the free name")
d = ex.ExportDialog(pr, work, "x", None, settings=store)
d.set_output(keep)
got = []
d.queued.connect(got.append)
d._ask_conflict = lambda paths, sug: "replace"
d._go()
check(got and got[-1]["out"] == keep and got[-1]["replace"] is True, "conflict: Replace after confirmation")
# Retry never replaces
queue = ex.ExportQueue()
queue.add(project(), settings("mp4_h264", "retry.mp4", replace=True, hw="h264_doesnotexist"))
for _ in range(200):
    pump()
    if not queue.busy():
        break
    queue.active.wait(50)
pump()
failed = queue.jobs[-1]
open(os.path.join(work, "retry.mp4"), "wb").write(b"made elsewhere")
queue.retry(failed)
for _ in range(400):
    pump()
    if not queue.busy():
        break
    queue.active.wait(50)
pump()
check(queue.jobs[-1].st["out"].endswith("retry_2.mp4") and "replace" not in queue.jobs[-1].st
      and open(os.path.join(work, "retry.mp4"), "rb").read() == b"made elsewhere", "Retry: new name, never Replace")

# ================================================================== Export button + Import into project
from editor.mainwindow import MainWindow
w = MainWindow()
w.s.project = project()
st = settings("mp4_h264", "now.mp4", qc=False)
st["import"] = True
before = len(w.s.project.media)
w._export_now(st)
pump(20)
now = os.path.join(work, "now.mp4")
check(os.path.exists(now) and any(os.path.basename(j.st["out"]) == "now.mp4" for j in w.queue.jobs),
      "Export: encoded now, listed in Export Queue")
check(any(os.path.normcase(os.path.abspath(k)) == os.path.normcase(now) for k in w.s.project.media),
      "Import into project adds the file")
w.close()

print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
