"""Medium 1: Source Monitor "Drag Video Only" / "Drag Audio Only". argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m1_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import ffmpeg_utils as fu

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")   # 8 s, video + audio
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", src], check=True)
wav = os.path.join(out, "tone.wav")
if not os.path.exists(wav):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", wav], check=True)

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s, pr = w.s, w.s.project
cv = w.timeline
mon = w.source
V = {t.name: t for t in pr.tracks}

check(not mon.drag_v.isEnabled() and not mon.drag_a.isEnabled(), "drag handles disabled with no source")
w.open_in_source(src, 1.0, 3.0)
pump()
check(mon.drag_v.isEnabled() and mon.drag_a.isEnabled(), "both handles enabled for video+audio")
check(mon.drag_v.isVisible() and mon.drag_a.isVisible(), "handles visible under the Source Monitor")

def row_y(name):
    for tr, y, h in cv.rows():
        if tr.name == name:
            return y + h / 2
def drop(md, track, t, mods=Qt.KeyboardModifier.NoModifier):
    pos = QPointF(cv.x_of(t) + 1, row_y(track))
    acts = Qt.DropAction.CopyAction
    mv = QDragMoveEvent(pos.toPoint(), acts, md, Qt.MouseButton.LeftButton, mods)
    cv.dragMoveEvent(mv)
    hint = cv._drop_hint
    ev = QDropEvent(pos, acts, md, Qt.MouseButton.LeftButton, mods)
    cv.dropEvent(ev)
    pump()
    return hint
def placed():
    return sorted((c.kind, pr.track(c.track_id).name, round(c.start, 2), round(c.duration, 2), round(c.in_point, 2))
                  for c in pr.clips)

cv.set_zoom(60)
pump()
# video only, dropped on an audio track -> goes to V1
hint = drop(mon.drag_mime("v"), "A1", 0.0)
check(hint is not None and hint[0] == V["V1"].id, f"video-only hint moves to V1: {hint}")
check(placed() == [("video", "V1", 0.0, 2.0, 1.0)], f"video only -> V1, no audio: {placed()}")
check(all(not c.link_id for c in pr.clips), "video-only clip is unlinked")
pr.clips.clear()

# audio only, dropped on V2 -> goes to an audio track
hint = drop(mon.drag_mime("a"), "V2", 0.0)
check(hint is not None and pr.track(hint[0]).kind == "audio", f"audio-only hint moves to an audio track")
p = placed()
check(len(p) == 1 and p[0][0] == "audio" and p[0][2:] == (0.0, 2.0, 1.0), f"audio only -> audio track: {p}")
pr.clips.clear()

# audio only on A2 keeps A2
drop(mon.drag_mime("a"), "A2", 0.0)
check(placed() == [("audio", "A2", 0.0, 2.0, 1.0)], f"audio only dropped on A2 stays on A2: {placed()}")
pr.clips.clear()

# full drag still places both, linked
drop(mon.drag_mime(""), "V1", 0.0)
p = placed()
check([x[:2] for x in p] == [("audio", "A1"), ("video", "V1")], f"full drag places V+A: {p}")
check(len({c.link_id for c in pr.clips}) == 1 and pr.clips[0].link_id, "full drag clips are linked")

# insert (Ctrl) audio-only pushes only the audio track at the drop point
pr.clips.clear()
s.place_media(src, 0.0)
drop(mon.drag_mime("a"), "A1", 0.0, Qt.KeyboardModifier.ControlModifier)
vid = [c for c in pr.clips if c.kind == "video"]
check(len(vid) == 1, "insert audio-only adds no video clip")
check(sum(1 for c in pr.clips if c.kind == "audio") == 2, "insert audio-only adds a second audio clip")
pr.clips.clear()

# legacy 3-field MIME (Project panel / older drags) still works
from PyQt6.QtCore import QMimeData
from editor.timeline import MEDIA_MIME
md = QMimeData()
md.setData(MEDIA_MIME, f"{src}|0.0|-1.0".encode("utf-8"))
drop(md, "V1", 0.0)
check(sorted(c.kind for c in pr.clips) == ["audio", "video"], "3-field MIME still places both")
pr.clips.clear()

# audio-only media: video handle disabled
w.open_in_source(wav)
pump()
check(not mon.drag_v.isEnabled() and mon.drag_a.isEnabled(), "audio file: only the audio handle is enabled")
drop(mon.drag_mime("a"), "A1", 0.0)
check([x[:2] for x in placed()] == [("audio", "A1")], f"wav audio drag: {placed()}")

# paint the monitor with the handles once
w.docks["source"].show()
pump(30)
mon.grab().save(os.path.join(out, "m1_source.png"))

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
