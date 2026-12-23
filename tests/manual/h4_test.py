"""High-priority round 4: voice-over flow with a fake recorder (never opens the real microphone)."""
import os, sys, wave, struct, math
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "h4_settings.ini")
sys.path.insert(0, app_dir)
import shutil
from PyQt6.QtCore import QObject, pyqtSignal, QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

class FakeRecorder(QObject):
    stopped = pyqtSignal(str)
    failed = pyqtSignal(str)
    def start(self, path):
        self.path = path
    def stop(self):
        with wave.open(self.path, "wb") as f:      # 1.5 s of tone instead of the mic
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(48000)
            f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(72000)))
        self.stopped.emit(self.path)

proj_dir = os.path.join(out, "h4_proj")
shutil.rmtree(proj_dir, ignore_errors=True)
os.makedirs(proj_dir)
path = os.path.join(proj_dir, "VO test.hcproj")
Project().save(path)
w = MainWindow()
w.resize(1700, 1000)
w.show()
w.open_project(path, confirm=False)
w.voice.factory = FakeRecorder
from editor import voiceover
voiceover.save_settings(0, 0)      # no countdown: this test expects recording at once
s = w.s
src = os.path.join(scratch, "sample.mp4")
s.import_files([src])
s.place_media(src, 0.0)            # V1 + A1 so there is something to play
s.structure()
a2 = s.project.tracks_of("audio")[1]
s.set_playhead(3.0)
pump()
cv = w.timeline
def click_vo(track):
    for tr, ty, h in cv.rows():
        if tr is track:
            for k, rect, on in cv._header_buttons(tr, ty, h):
                if k == "vo":
                    p = rect.center()
                    cv.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, p, cv.mapToGlobal(p),
                                                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                                   Qt.KeyboardModifier.NoModifier))
                    return True
    return False
check(click_vo(a2), "mic button on audio track header")
assert w.program.view.recording
w.program.view.grab().save(os.path.join(out, "recording.png"))
check(w.voice.recording and (w.playing or w._mixing), "recording starts and the timeline plays")
pump()
w.docks["timeline"].grab().save(os.path.join(out, "h4_recording.png"))
click_vo(a2)
import time as _t
t0 = _t.time()
while w._mixing and _t.time() - t0 < 20:
    pump(5); _t.sleep(0.05)
pump()
assert not w.program.view.recording
check(not w.voice.recording and not w.playing and not w._mixing, "second click stops recording and playback")
clips = [c for c in s.project.clips if c.track_id == a2.id]
check(len(clips) == 1 and abs(clips[0].start - 3.0) < 1e-6, "take placed on A2 at the record start")
check(clips and clips[0].role == "dialogue" and abs(clips[0].duration - 1.5) < 0.05, "tagged Dialogue, 1.5 s long")
check(clips and os.path.dirname(clips[0].path) == os.path.join(proj_dir, "Voice-over"), "saved in <project>/Voice-over")
a1 = s.project.tracks_of("audio")[0]
a1.locked = True
click_vo(a1)
check(not w.voice.recording, "locked track refuses recording")
s.dirty = False
print("FAILS:", len(fails))
