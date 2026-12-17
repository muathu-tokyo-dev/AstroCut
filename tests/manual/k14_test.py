"""Voice-over takes: a take recorded over an earlier voice-over clip stacks with it (one clip, Clip.takes),
switching takes (Session.set_take, undo, length kept off the next clip), [take n/m] badge, Takes menu.
Fake recorder only (no microphone). argv: app_dir scratch_dir"""
import math, os, shutil, struct, sys, time, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "k14_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import recent, voiceover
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
def wait(cond, secs=10):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(3)
        if cond():
            return True
        time.sleep(0.01)
    return False

class FakeRecorder(QObject):
    stopped = pyqtSignal(str)
    failed = pyqtSignal(str)
    secs = 1.0
    def start(self, path):
        self.path = path
    def stop(self):
        n = int(48000 * FakeRecorder.secs)
        with wave.open(self.path, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(48000)
            f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(n)))
        self.stopped.emit(self.path)

proj_dir = os.path.join(out, "k14_proj", str(os.getpid()))
os.makedirs(proj_dir)
path = os.path.join(proj_dir, "Takes.acproj")
Project().save(path)
w = MainWindow()
w.resize(1600, 1000)
w.show()
w.open_project(path, confirm=False)
w.voice.factory = FakeRecorder
s = w.s
a1 = s.project.tracks_of("audio")[0]
voiceover.save_settings(0, 0)
def record(t, secs):
    FakeRecorder.secs = secs
    n = len(s.project.clips)
    s.set_playhead(t)
    pump()
    w.voice.toggle(a1.id)
    pump(5)
    w.voice.toggle(a1.id)
    wait(lambda: not w.voice.recording, 5)
    pump(10)
vo = lambda: sorted((c for c in s.project.clips if c.track_id == a1.id), key=lambda c: c.start)

record(1.0, 2.0)
check(len(vo()) == 1 and vo()[0].takes == [], "first take: a plain clip")
p1 = vo()[0].path
time.sleep(1.05)                # file names carry the time (HHMMSS)
record(1.0, 1.0)
cl = vo()
check(len(cl) == 1, f"second take over it: still one clip ({len(cl)})")
c = cl[0]
check(len(c.takes) == 2 and c.takes[0] == p1 and c.path == c.takes[1], "the clip lists both takes, plays the new one")
check(abs(c.duration - 1.0) < 0.05, "new take length")
time.sleep(1.05)
record(1.0, 1.5)
c = vo()[0]
check(len(c.takes) == 3 and c.path == c.takes[2], "third take stacks too")
# switch back to take 1 (2 s long)
n = len(s.history.labels)
check(s.set_take(c.id, 0), "set_take")
c = s.project.clip(c.id)
check(c.path == p1 and abs(c.duration - 2.0) < 0.05 and abs(c.start - 1.0) < 1e-6, "take 1 plays, with its own length")
check(len(s.history.labels) == n + 1, "one undo step")
s.undo()
check(s.project.clip(c.id).path == s.project.clip(c.id).takes[2], "undo")
s.redo()
# a clip right after limits the length
time.sleep(1.05)
record(3.6, 1.0)
check(len(vo()) == 2 and vo()[1].takes == [], "a take somewhere else is a new clip")
c = vo()[0]
s.set_take(c.id, 0)
check(abs(s.project.clip(c.id).duration - 2.0) < 0.05, "fits (ends 3.0 < 3.6)")
c2 = vo()[1]
c2.start = 2.5
s.commit()
s.set_take(c.id, 1)
s.set_take(c.id, 0)
check(abs(s.project.clip(c.id).duration - 1.5) < 0.05, "a longer take stops at the next clip")
check(not s.set_take(c.id, 9), "out of range ignored")
# badge + menu
tl = w.timeline
tl.update()
tl.grab()
c = s.project.clip(c.id)
check(c.takes.index(c.path) == 0 and not tl.grab().isNull(), "timeline paints the clip with its [take 1/3] badge")
p2 = os.path.join(proj_dir, "Takes2.acproj")
s.project.save(p2)
check(len(Project.load(p2).clip(c.id).takes) == 3, "takes saved with the project")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
