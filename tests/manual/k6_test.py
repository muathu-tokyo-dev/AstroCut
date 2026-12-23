"""Voice-over countdown and pre-roll (fake recorder only — never the real microphone): settings, the
countdown overlay, recording starting at the punch-in point after the lead, pre-roll playback before it,
cancelling during the countdown, the take placed at the punch-in. argv: app_dir scratch_dir"""
import math, os, shutil, struct, sys, time, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "k6_settings.ini")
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
    started = []
    def start(self, path):
        self.path = path
        FakeRecorder.started.append(time.time())
    def stop(self):
        with wave.open(self.path, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(48000)
            f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(48000)))
        self.stopped.emit(self.path)

check(voiceover.settings_values() == (3, 0), "defaults: 3 s countdown, no pre-roll")
voiceover.save_settings(2, 1)
check(voiceover.settings_values() == (2, 1), "settings saved")
voiceover.save_settings(9, -3)
check(voiceover.settings_values() == (5, 0), "clamped to 0..5 s")

shutil.rmtree(os.path.join(out, "k6_proj"), ignore_errors=True)
# a folder per run: Windows can keep the last run's files locked for a moment
proj_dir = os.path.join(out, "k6_proj", str(os.getpid()))
os.makedirs(proj_dir)
path = os.path.join(proj_dir, "VO lead.hcproj")
Project().save(path)
w = MainWindow()
w.resize(1600, 1000)
w.show()
w.open_project(path, confirm=False)
w.voice.factory = FakeRecorder
s = w.s
src = os.path.join(scratch, "sample.mp4")
s.import_files([src])
s.place_media(src, 0.0)
s.structure()
a2 = s.project.tracks_of("audio")[1]

# ---- countdown 1 s, pre-roll 1 s, punch-in at 3 s
voiceover.save_settings(1, 1)
s.set_playhead(3.0)
pump()
t0 = time.time()
w.voice.toggle(a2.id)
check(w.voice.arming and not w.voice.recording, "arming: counting down, not recording yet")
check(wait(lambda: w.program.view.overlay_text == "1", 2), f"countdown shown on the Program Monitor")
check(wait(lambda: w.playing or w._mixing, 3), "pre-roll playback starts")
check(wait(lambda: w.voice.recording, 4), "recording starts after the lead")
lead = FakeRecorder.started[-1] - t0
check(0.8 < lead < 2.5, f"lead ≈ 1 s ({lead:.2f} s)")
check(w.program.view.overlay_text == "", "overlay cleared")
check(abs(w.voice.start_t - 3.0) < 1e-6, "punch-in stays at the playhead")
time.sleep(0.3)
pump()
w.voice.toggle(a2.id)
check(wait(lambda: not w.voice.recording and any(c.track_id == a2.id for c in s.project.clips), 4),
      "stop: take placed")
take = next(c for c in s.project.clips if c.track_id == a2.id)
check(abs(take.start - 3.0) < 1e-6, f"take placed at the punch-in ({take.start})")

# ---- cancel during the countdown
voiceover.save_settings(3, 0)
s.set_playhead(1.0)
n_clips = len(s.project.clips)
n_started = len(FakeRecorder.started)
w.voice.toggle(a2.id)
check(w.voice.arming, "armed again")
pump()
w.voice.toggle(a2.id)       # click the mic again while counting
check(not w.voice.arming and not w.voice.recording and w.program.view.overlay_text == "", "cancelled")
time.sleep(0.5)
pump()
check(len(FakeRecorder.started) == n_started and len(s.project.clips) == n_clips, "nothing recorded")
check(not (w.playing or w._mixing), "and nothing plays")

voiceover.save_settings(3, 0)
w.voice.toggle(a2.id)
for digit in ("3", "2", "1"):
    assert wait(lambda: w.program.view.overlay_text == digit, 1.6)
    assert not w.program.view.recording
assert wait(lambda: w.program.view.recording, 1.6)
w.voice.stop()
assert wait(lambda: not w.program.view.recording, 3)
print("PASS 3 2 1 then Recording, clear after stop")

# ---- no countdown, no pre-roll: immediate (old behaviour)
voiceover.save_settings(0, 0)
s.set_playhead(5.0)
w.voice.toggle(a2.id)
check(w.voice.recording and not w.voice.arming, "0 / 0: records at once")
w.voice.toggle(a2.id)
wait(lambda: not w.voice.recording, 3)

# ---- settings dialog from the track header menu
from PyQt6.QtWidgets import QDialog
dlg = voiceover.SettingsDialog(w)
dlg.countdown.setValue(4)
dlg.preroll.setValue(2)
dlg.accept()
check(voiceover.settings_values() == (4, 2), "settings dialog saves")
check(str(recent.settings().fileName()).endswith("k6_settings.ini"), "test settings file in use")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
