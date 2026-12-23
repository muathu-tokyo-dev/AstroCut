"""UI round 3: multi-track audio files, resizable track height, waveform display, path de-dup.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "ui3_settings.ini")
sys.path.insert(0, app_dir)
import numpy as np
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project
from editor import timeline as tl
from editor import ffmpeg_utils as fu

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# 6 s video with THREE audio streams: 330 Hz loud, 880 Hz quiet (-30 dB), silence then a beep
multi = os.path.join(out, "multi_audio.mp4")
if not os.path.exists(multi):
    fu.run([fu.FFMPEG, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=6,volume=-30dB",
            "-f", "lavfi", "-i", "aevalsrc='if(gt(t,3),sin(2*PI*500*t),0)':d=6",
            "-map", "0", "-map", "1", "-map", "2", "-map", "3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", multi], check=True)

# --- probe / waveform per stream
m = fu.probe(multi)
check(m.audio_streams == 3 and m.n_audio == 3, f"probe finds 3 audio streams ({m.audio_streams})")
w0 = fu.waveform(multi, tl.WAVE_RATE, 0)
w1 = fu.waveform(multi, tl.WAVE_RATE, 1)
w2 = fu.waveform(multi, tl.WAVE_RATE, 2)
check(abs(len(w0) - 6 * tl.WAVE_RATE) < tl.WAVE_RATE // 2, f"{tl.WAVE_RATE} peaks per second ({len(w0)})")
check(w0.mean() > 5 * w1.mean() > 0, f"stream 1 is the quiet one ({w0.mean():.3f} vs {w1.mean():.4f})")
half = len(w2) // 2
check(w2[:half - 20].max() < 0.01 and w2[half + 20:].mean() > 0.1, "stream 2 is silent, then beeps")
d = tl.wave_display(np.array([1.0, 0.03, 0.0]))
check(d[0] == 1.0 and 0.3 < d[1] < 0.8 and d[2] == 0.0, f"log scale keeps -30 dB visible ({d[1]:.2f})")
check(list(tl.peak_columns(np.array([0, .5, .1, .9, .2, 0, 0, .3]), [0, 2, 4, 8])) == [.5, .9, .3],
      "peak per pixel column")

w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s, pr = w.s, w.s.project
V = {t.name: t for t in pr.tracks}

# --- placing a multi-track file creates one linked audio clip per stream
made = s.place_media(multi, 0.0)
s.structure()
pump()
auds = sorted((pr.track(c.track_id).name, c.stream) for c in made if c.kind == "audio")
check(auds == [("A1", 0), ("A2", 1), ("A3", 2)], f"audio streams go to A1/A2/A3: {auds}")
check(len({c.link_id for c in made}) == 1 and made[0].link_id, "video + 3 audio clips are linked")
check(s.project.media[multi].n_audio == 3, "media remembers stream count")
# A fresh Link must not turn a slipped recording or another file into a synced cut.
cv = w.timeline
s.set_tool("razor")
s.set_linked_selection(True)
cv.zoom_fit()
pump()
def preview_ids(clip):
    _, y, h = next(row for row in cv.rows() if row[0].id == clip.track_id)
    pos = QPointF(cv.x_of(2.5), y + h/2)
    cv._update_cursor(pos)
    return cv._razor_guide[1] if cv._razor_guide else set()

video, a1, a2, a3 = made
all_tracks = {c.track_id for c in made}
check(all(preview_ids(c) == all_tracks for c in made), "all linked streams share the blade")
s.select([c.id for c in made])
s.unlink_selected()
check(all(preview_ids(c) == {c.track_id} for c in made), "unlinked but aligned streams stay independent")
a1.start += .5
s.link_selected()
check(preview_ids(a1) == {a1.track_id} and preview_ids(video) == all_tracks - {a1.track_id},
      "relink excludes the shifted stream")
a1.in_point += .5
check(preview_ids(video) == all_tracks, "trimmed but synced stream rejoins the cut")
a1.in_point -= .5
a1.start -= .5
s.unlink_selected()
s.link_selected()
check(preview_ids(a1) == all_tracks, "aligned relink restores the shared guide")
old_path = a3.path
a3.path = os.path.join(scratch, "sample.mp4")
check(preview_ids(a3) == {a3.track_id} and preview_ids(video) == all_tracks - {a3.track_id},
      "manual link cannot include another source in the cut")
a3.path = old_path
s.set_tool("select")
s.select([])
# a 4-stream case would add a track; here place again at 10 s with Drag Audio Only on A2 -> A2, A3, A4
before = len(pr.tracks_of("audio"))
made2 = s.place_media(multi, 10.0, None, video=False, atrack=V["A2"].id)
names = sorted(pr.track(c.track_id).name for c in made2)
check(names == ["A2", "A3", "A4"] and len(pr.tracks_of("audio")) == before + 1,
      f"patched A2 -> A2/A3/A4, new track added: {names}")

# --- export mix uses each stream
cmd = fu.build_audio_mix_command(pr, os.path.join(out, "ui3_mix.wav"), out)
graph = open(cmd[cmd.index(next(a for a in cmd if a.endswith(".txt")))], encoding="utf-8").read()
check(":a:1]" in graph and ":a:2]" in graph, "audio mix reads streams 1 and 2")
r = fu.run(cmd)
check(r.returncode == 0 and os.path.getsize(os.path.join(out, "ui3_mix.wav")) > 10000, "audio mix renders")

# --- waveforms load per stream and paint
s.import_files([multi])
w.project_panel.assets.request(pr.media[multi])
for _ in range(200):
    pump(5)
    if all(tl.wave_key(multi, k) in w.project_panel.assets.waves for k in range(3)):
        break
check(all(tl.wave_key(multi, k) in w.project_panel.assets.waves for k in range(3)), "a waveform per stream")

# --- path spelled two ways = one media item
alt = multi.replace("/", "\\") if "/" in multi else multi.replace("\\", "/")
n0 = len(pr.media)
s.import_files([alt])
s.place_media(alt, 20.0)
check(len(pr.media) == n0, "same file with / or \\ is not imported twice")

# --- resizable tracks
cv = w.timeline
cv.set_zoom(60)
pump()
a1 = V["A1"]
_, ty, h = next(x for x in cv.rows() if x[0] is a1)
check(h == tl.TRACK_H["audio"], "default audio track height")
y_edge = ty + h - 1
x = 150
def mouse(typ, x, y, btn=Qt.MouseButton.LeftButton):
    ev = QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, btn, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(cv, ev)
mouse(QEvent.Type.MouseMove, x, y_edge, Qt.MouseButton.NoButton)
check(cv.cursor().shape() == Qt.CursorShape.SizeVerCursor, "resize cursor on the track border")
mouse(QEvent.Type.MouseButtonPress, x, y_edge)
mouse(QEvent.Type.MouseMove, x, y_edge + 60)
mouse(QEvent.Type.MouseButtonRelease, x, y_edge + 60)
pump()
check(tl.track_h(a1) == h + 60, f"drag border down: {h} -> {tl.track_h(a1)}")
s.undo()
pump()
a1 = s.project.track(a1.id)
check(tl.track_h(a1) == h, "undo restores the height")
mouse(QEvent.Type.MouseButtonPress, x, y_edge)
mouse(QEvent.Type.MouseMove, x, y_edge - 500)
mouse(QEvent.Type.MouseButtonRelease, x, y_edge - 500)
check(tl.track_h(a1) == tl.TRACK_H_MIN, "height has a minimum")
a1.height = 0
cv.update_height()
_, ty, h = next(x for x in cv.rows() if x[0] is a1)
ev = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(140, ty + h / 2), QPointF(140, ty + h / 2),
                 Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
QApplication.sendEvent(cv, ev)
check(tl.track_h(a1) == 2 * tl.TRACK_H["audio"], "double-click header expands the track")
p2 = Project.from_dict(s.project.to_dict())
check(tl.track_h(p2.track(a1.id)) == 2 * tl.TRACK_H["audio"], "height is saved with the project")
check(any(c.stream == 2 for c in p2.clips), "clip stream is saved with the project")
V["A2"].height = 110
cv.update_height()
pump(30)
w.grab().save(os.path.join(out, "ui3_full.png"))

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
