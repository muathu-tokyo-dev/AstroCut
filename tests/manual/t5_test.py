"""Clip menu like Premiere: order and entries, Cut, Remove Attributes, Label, Speed / Duration (Reverse Speed,
Maintain Audio Pitch, Ripple Edit, Time Interpolation), frame holds, Scale / Set to Frame Size, Audio Gain (four
modes, Peak Amplitude), Scene Edit Detection, Make Subsequence. argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import ffmpeg_utils as fu
from editor import theme
from editor.render import Renderer, blend_frames
from editor.model import Clip

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
cv = w.timeline
pr = lambda: s.project
w._mismatch_hook = lambda m: True
w.insert_paths([src], "overwrite")
pump()
vid = next(c for c in pr().clips if c.kind == "video")
aud = next(c for c in pr().clips if c.kind == "audio")
check(abs(vid.duration - 8) < 0.1, f"8 s clip ({vid.duration})")

# --- the menu
menus = []
orig_exec = QMenu.exec
QMenu.exec = lambda self, *a, **k: menus.append(self)
s.select([vid.id])
r = cv.clip_rect(vid, *next((ty, h) for t_, ty, h in cv.rows() if t_.id == vid.track_id))
QApplication.sendEvent(cv, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, r.center().toPoint(),
                                             cv.mapToGlobal(r.center().toPoint())))
QMenu.exec = orig_exec
names = [a.text() for a in menus[-1].actions() if a.text()]
want = ["Cut (Ctrl+X)", "Copy (Ctrl+C)", "Paste Attributes (Ctrl+Alt+V)", "Remove Attributes…", "Clear (Delete)",
        "Ripple Delete (Shift+Delete)", "Edit Original", "Enable", "Unlink", "Nest…", "Make Subsequence (Shift+U)",
        "Label", "Speed / Duration… (Ctrl+R)", "Scene Edit Detection…", "Audio Gain… (G)", "Frame Hold Options…",
        "Add Frame Hold", "Insert Frame Hold Segment", "Time Interpolation", "Scale to Frame Size",
        "Set to Frame Size", "Rename…", "Make Subclip… (Ctrl+U)", "Reveal in Project", "Properties…"]
missing = [x for x in want if x not in names]
check(not missing, f"menu entries (missing {missing})")
check([n for n in names if n in want] == want, "Premiere's order")
lab = next(a.menu() for a in menus[-1].actions() if a.text() == "Label")
check([a.text() for a in lab.actions() if a.text()][:3] == ["Violet", "Iris", "Caribbean"], "Label colors")

# --- Label
s.set_label("Mango", [vid.id])
check(pr().clip(vid.id).color_label == "Mango", "Label sets the clip's color")
s.select([])
pump()
cv.grab().save(os.path.join(out, "t5_label.png"))
img = cv.grab().toImage()
col = img.pixelColor(int(r.center().x()), int(r.top() + r.height() * 0.6))
want_col = theme.QColor(theme.LABELS["Mango"]).darker(125)
check(abs(col.hslHue() - want_col.hslHue()) < 12 and col.saturation() > 100,
      f"the timeline paints it Mango ({col.name()})")
s.undo()

# --- Speed / Duration dialog
def speed_hook(d):
    d.speed.setValue(50)
    d.reverse.setChecked(True)
    d.pitch.setChecked(False)
    d.interp.setCurrentIndex(d.interp.findData("blend"))
    d.accept()
w._seq_dialog_hook = speed_hook
s.select([vid.id, aud.id])
w.speed_dialog()
v, a = pr().clip(vid.id), pr().clip(aud.id)
check(abs(v.duration - 16) < 0.1 and abs(v.speed - 0.5) < 1e-6 and v.reverse and not v.keep_pitch
      and v.interp == "blend", f"speed 50 %, reverse, pitch off, blending ({v.duration}, {v.speed})")
check(a.reverse and abs(a.duration - 16) < 0.1, "the linked audio too")
check(v.src_time(v.start) > 7.5 and v.src_time(v.end - 0.01) < 0.1, "reverse: the end of the span plays first")
# reversed picture = the normal picture of the mirrored time (testsrc2 has a moving clock)
s.undo()
pump()
plain = pr().clip(vid.id)
rn = Renderer()
_, f_fwd = rn.render(pr(), plain.start + 6.0, 320, 180)
s.redo()
pump()
rv = Renderer()
rev_t = pr().clip(vid.id).start + 4.0     # 50 % reversed: sequence 4 s -> source 8 - 2 = 6 s
_, f_rev = rv.render(pr(), rev_t, 320, 180)
diff = float(np.abs(f_fwd.astype(np.int16) - f_rev.astype(np.int16)).mean())
check(diff < 12, f"reverse shows the mirrored source frame (mean diff {diff:.1f})")
_, f_a = rv.render(pr(), rev_t + 0.5, 320, 180)
_, f_b = rv.render(pr(), rev_t + 1.0, 320, 180)
check(f_a is not None and f_b is not None, "reversed frames keep coming (chunked reader)")
# audio: reverse + no pitch keep -> the mix renders
o = os.path.join(out, "t5_mix.wav")
res = fu.run(fu.build_audio_mix_command(pr(), o, out, 0.0, 4.0))
cmd = " ".join(fu.build_audio_mix_command(pr(), o, out, 0.0, 4.0))
check(res.returncode == 0 and os.path.getsize(o) > 1000, f"audio mix with areverse / asetrate ({res.stderr[-200:]})")
s.undo()
pump()
check(not pr().clip(vid.id).reverse and abs(pr().clip(vid.id).duration - 8) < 0.1, "undo")
check(abs(blend_frames(np.zeros((4, 4, 3), np.uint8), np.full((4, 4, 3), 200, np.uint8), 0.5, False).mean() - 100) < 1,
      "Frame Blending mixes two frames")
fa = np.zeros((90, 160, 3), np.uint8)
fa[30:60, 20:50] = 255
fb = np.zeros((90, 160, 3), np.uint8)
fb[30:60, 60:90] = 255
mid = blend_frames(fa, fb, 0.5, True)
cx = float((mid.sum(axis=(0, 2)) * np.arange(160)).sum() / max(1, mid.sum()))
check(45 < cx < 65, f"Optical Flow moves the square half way (centre x {cx:.0f}, blend would give two squares)")
# a blended slow-motion frame renders
s.speed_duration([vid.id, aud.id], 0.5, 16, interp="flow")
_, f_flow = Renderer().render(pr(), pr().clip(vid.id).start + 1.03, 320, 180)
check(f_flow is not None and f_flow.mean() > 5, "Optical Flow frame renders")
s.undo()
w._seq_dialog_hook = None

# --- Frame Hold
s.set_playhead(3.0)
s.select([vid.id])
made = s.add_frame_hold()
check(len(made) == 1 and abs(made[0].hold - 3.0) < 0.05 and abs(made[0].start - 3.0) < 1e-6,
      "Add Frame Hold: from the playhead on, the frame at 3 s")
_, h1 = Renderer().render(pr(), 4.0, 320, 180)
_, h2 = Renderer().render(pr(), 7.0, 320, 180)
check(float(np.abs(h1.astype(np.int16) - h2.astype(np.int16)).mean()) < 1.0, "the held frame does not change")
s.undo()
n = len(pr().clips)
s.select([vid.id])
s.set_playhead(2.0)
made = s.insert_frame_hold(dur=2.0)
v = pr().clip(vid.id)
right = next(c for c in pr().clips if c.kind == "video" and c.id not in (vid.id, made[0].id))
check(made and abs(made[0].start - 2.0) < 1e-6 and abs(made[0].duration - 2.0) < 1e-6 and abs(right.start - 4.0) < 1e-6,
      "Insert Frame Hold Segment: 2 s hold, the rest moves later")
aud_right = [c for c in pr().clips if c.kind == "audio" and c.start >= 3.99]
check(aud_right, "the linked audio track ripples too")
s.undo()
check(len(pr().clips) == n, "undo")
def hold_hook(d):
    d.enable.setChecked(True)
    d.mode.setCurrentText("In Point")
    d.accept()
w._seq_dialog_hook = hold_hook
s.select([vid.id])
w.frame_hold_dialog()
check(abs(pr().clip(vid.id).hold - 0.0) < 1e-6, "Frame Hold Options: hold on the In Point")
s.undo()
w._seq_dialog_hook = None

# --- Scale / Set to Frame Size (1280x720 in the 1280x720 sequence: make the sequence bigger first)
s.sequence_settings(pr().seq_id, None, 1920, 1080, 30)
s.select([vid.id])
s.set_to_frame_size()
v = pr().clip(vid.id)
check(not v.fit and abs(v.scale - 1.5) < 1e-6, f"Set to Frame Size: Scale 150 % ({v.scale})")
s.set_clip_flag("fit", False, [vid.id])
s.remove_attributes({"motion"}, [vid.id])
_, nat = Renderer().render(pr(), 1.0, 384, 216)
cols = np.where(nat.reshape(216, 384, -1)[108, :, :3].max(axis=1) > 20)[0]
width = (cols.max() - cols.min() + 1) if len(cols) else 0
check(abs(width - 256) <= 6, f"Scale to Frame Size off: source pixels (1280 of 1920 -> {width} of 384 px)")
s.set_clip_flag("fit", True, [vid.id])
v = pr().clip(vid.id)
check(v.fit, "Scale to Frame Size back on")
for _ in range(4):
    s.undo()
pump()
check(pr().width == 1280 and pr().clip(vid.id).fit, f"undo back ({pr().width})")

# --- Remove Attributes
v = pr().clip(vid.id)
v.scale, v.opacity, v.rotation = 0.5, 0.4, 10.0
v.keyframes["scale"] = [[0.0, 0.5, "linear"], [1.0, 0.8, "linear"]]
s.commit()
w._seq_dialog_hook = lambda d: (d.checks["opacity"].setChecked(False), d.accept())
s.select([vid.id])
w.remove_attributes_dialog()
v = pr().clip(vid.id)
check(v.scale == 1.0 and v.rotation == 0.0 and "scale" not in v.keyframes and abs(v.opacity - 0.4) < 1e-6,
      "Remove Attributes: Motion reset, Opacity kept (unchecked)")
w._seq_dialog_hook = None

# --- Audio Gain
peak = fu.peak_db(src, 0.0, 8.0)
check(peak is not None and -40 < peak < 0.5, f"peak measured ({peak})")
s.select([aud.id])
s.audio_gain("set", -6.0)
check(pr().clip(aud.id).gain == -6.0, "Set Gain to -6 dB")
s.audio_gain("adjust", 2.5)
check(pr().clip(aud.id).gain == -3.5, "Adjust Gain by +2.5 dB")
s.audio_gain("max_peak", -1.0, peaks={aud.id: peak})
check(abs(pr().clip(aud.id).gain - (-1.0 - peak)) < 0.01, "Normalize Max Peak to -1 dB")
s.audio_gain("all_peaks", -3.0, peaks={aud.id: peak})
check(abs(pr().clip(aud.id).gain - (-3.0 - peak)) < 0.01, "Normalize All Peaks to -3 dB")
dlg_seen = []
def gain_hook(d):
    dlg_seen.append(d.peak.text())
    d.spins["adjust"].setValue(-2.0)
    d.accept()
w._seq_dialog_hook = gain_hook
w.audio_gain_dialog()
check(dlg_seen and dlg_seen[0].startswith("Peak Amplitude: ") and dlg_seen[0].endswith(" dB"),
      f"dialog shows Peak Amplitude ({dlg_seen})")
check(abs(pr().clip(aud.id).gain - (-5.0 - peak)) < 0.01, "the dialog's Adjust Gain by applies")
w._seq_dialog_hook = None
# the gain is heard: the mix is quieter
s.select([aud.id])
s.audio_gain("set", 0.0)
o0 = os.path.join(out, "t5_g0.wav")
fu.run(fu.build_audio_mix_command(pr(), o0, out, 0.0, 2.0))
s.audio_gain("set", -12.0)
o1 = os.path.join(out, "t5_g1.wav")
fu.run(fu.build_audio_mix_command(pr(), o1, out, 0.0, 2.0))
def rms(p):
    with wave.open(p) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float64)
    return float(np.sqrt((x ** 2).mean())) if len(x) else 0.0
r0, r1 = rms(o0), rms(o1)
check(r0 > 0 and 0.18 < r1 / r0 < 0.33, f"-12 dB gain is heard ({r1 / max(1e-9, r0):.3f})")

# --- Cut, Make Subsequence
s.select([vid.id, aud.id])
sid = s.make_subsequence()
check(sid in pr().sequence_ids() and len(pr().seq_data(sid)["clips"]) == 2 and pr().clip(vid.id),
      "Make Subsequence: a new sequence with copies, the timeline unchanged")
s.select([vid.id])
s.cut_selection()
check(pr().clip(vid.id) is None and s.clipboard, "Cut copies and clears")
s.undo()

# --- Scene Edit Detection (a file with two scenes)
two = os.path.join(out, "t5_scenes.mp4")
fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=2:r=30", "-f", "lavfi",
        "-i", "color=c=blue:s=320x180:d=2:r=30", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", two])
cuts = fu.scene_cuts(two, 0.0, 4.0)
check(len(cuts) == 1 and abs(cuts[0] - 2.0) < 0.1, f"scene change found ({cuts})")
s.new_sequence("Scenes", 320, 180, 30)
w.insert_paths([two], "overwrite")
c2 = next(c for c in pr().clips if c.kind == "video")
s.select([c2.id])
n = s.scene_edit_detection(markers=True)
vids = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)
check(n == 1 and len(vids) == 2 and abs(vids[1].start - 2.0) < 0.1 and not pr().markers
      and pr().media[vids[0].path].markers,
      f"an edit and a marker at the cut ({[round(c.start, 2) for c in vids]})")

s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
