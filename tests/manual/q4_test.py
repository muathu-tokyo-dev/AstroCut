"""Voice-over latency compensation: the mic starts 0.1-0.3 s after the record request, so the take is moved
later by that much. MicRecorder measures it from its own duration readings (no microphone opened here); the
Voice-over Record Settings have "Latency compensation (ms)" (Auto = measured, or a fixed value); takes still
stack. Fake recorder only. argv: app_dir scratch_dir"""
import math, os, struct, sys, time, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "q4_settings.ini")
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
from editor import voiceover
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

# ---------------------------------------------------------------- the measurement (no microphone)
r = voiceover.MicRecorder()
check(r.latency is None, "unknown before recording")
r.note_duration(0, now_ms=150)
check(r.latency is None, "no sound yet: still unknown")
r.note_duration(100, now_ms=350)
check(abs(r.latency - 0.25) < 1e-9, f"first reading: request -> first sound = 250 ms ({r.latency})")
r.note_duration(300, now_ms=520)
check(abs(r.latency - 0.22) < 1e-9, "a later reading that is closer wins (smallest estimate)")
r.note_duration(400, now_ms=900)
check(abs(r.latency - 0.22) < 1e-9, "a late (laggy) reading does not raise it")
r.note_duration(3000, now_ms=3000)
check(abs(r.latency - 0.22) < 1e-9, "after 2 s readings are ignored")
r2 = voiceover.MicRecorder()
r2.note_duration(500, now_ms=400)
check(r2.latency == 0.0, "never negative")

# ---------------------------------------------------------------- settings
check(voiceover.latency_setting() == voiceover.LATENCY_AUTO, "default: Auto")
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
dlg = voiceover.SettingsDialog(w)
check(dlg.latency.value() == -1 and dlg.latency.text() == "Auto", f"dialog shows Auto ({dlg.latency.text()})")
lab = dlg.layout().labelForField(dlg.latency)
check(lab is not None and lab.text() == "Latency compensation (ms)", "row named Latency compensation (ms)")
dlg.latency.setValue(120)
dlg.accept()
check(voiceover.latency_setting() == 120, "dialog saves a fixed value")
dlg = voiceover.SettingsDialog(w)
check(dlg.latency.value() == 120, "and shows it next time")
dlg.reject()
voiceover.save_latency(5000)
check(voiceover.latency_setting() == voiceover.LATENCY_MAX, "clamped to 1000 ms")
voiceover.save_latency(-1)

# ---------------------------------------------------------------- placing takes
class FakeRecorder(QObject):
    stopped = pyqtSignal(str)
    failed = pyqtSignal(str)
    secs = 1.0
    lat = 0.2
    def start(self, path):
        self.path = path
        self.latency = FakeRecorder.lat
    def stop(self):
        n = int(48000 * FakeRecorder.secs)
        with wave.open(self.path, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(48000)
            f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(n)))
        self.stopped.emit(self.path)

class OldFake(FakeRecorder):       # a recorder that measures nothing (the older fakes)
    def start(self, path):
        self.path = path

proj_dir = os.path.join(out, "q4_proj", str(os.getpid()))
os.makedirs(proj_dir)
path = os.path.join(proj_dir, "Latency.hcproj")
Project().save(path)
w.open_project(path, confirm=False)
w.voice.factory = FakeRecorder
s = w.s
a1 = s.project.tracks_of("audio")[0]
voiceover.save_settings(0, 0)
msgs = []
w.statusBar().messageChanged.connect(lambda t: msgs.append(t))
def record(t, secs, tid=None):
    FakeRecorder.secs = secs
    s.set_playhead(t)
    pump()
    w.voice.toggle(tid or a1.id)
    pump(5)
    w.voice.toggle(tid or a1.id)
    wait(lambda: not w.voice.recording, 5)
    pump(10)
vo = lambda tid=None: sorted((c for c in s.project.clips if c.track_id == (tid or a1.id)), key=lambda c: c.start)

record(1.0, 1.0)
c = vo()[0]
from editor.sound import clip_filters
assert not c.denoise and not c.enhance and not clip_filters(c)
saved = Project.from_dict(w.s.project.to_dict()).clip(c.id)
assert saved.raw_voice and not clip_filters(saved)
saved.rumble = 1.
assert clip_filters(saved) == ["highpass=f=150"]*2
check(abs(c.start - 1.2) < 1e-6, f"Auto: the take is moved 200 ms later ({c.start})")
check(abs(w.voice.last_latency - 0.2) < 1e-9 and any("200 ms compensated" in m for m in msgs),
      "status bar says what was compensated")
time.sleep(1.05)                # file names carry the time (HHMMSS)
FakeRecorder.lat = 0.25
record(1.0, 1.5)
cl = vo()
check(len(cl) == 1 and len(cl[0].takes) == 2, f"a second take from the same punch-in still stacks ({len(cl)})")
check(abs(cl[0].start - 1.25) < 1e-6, "and uses its own latency")
s.undo()
check(len(vo()) == 1 and vo()[0].takes == [] and abs(vo()[0].start - 1.2) < 1e-6, "undo")

a2 = s.project.tracks_of("audio")[1]
voiceover.save_latency(120)
time.sleep(1.05)
record(3.0, 1.0, a2.id)
check(abs(vo(a2.id)[0].start - 3.12) < 1e-6, f"fixed 120 ms setting wins over the measurement ({vo(a2.id)[0].start})")
voiceover.save_latency(0)
time.sleep(1.05)
record(5.0, 1.0, a2.id)
check(abs(vo(a2.id)[-1].start - 5.0) < 1e-6, "0 ms: no compensation")
voiceover.save_latency(-1)
w.voice.factory = OldFake
time.sleep(1.05)
record(7.0, 1.0, a2.id)
check(abs(vo(a2.id)[-1].start - 7.0) < 1e-6 and w.voice.last_latency == 0.0, "Auto with nothing measured: no shift")

# Capture the device byte stream including quiet speech, leading silence,
# fragmented reads, and a last packet without a readyRead notification.
from PyQt6.QtMultimedia import QAudioFormat, QAudio
import subprocess
from pathlib import Path
from editor import ffmpeg_utils as fu

class Input(QObject):
    readyRead = pyqtSignal()
    data = b""
    def start(self): return self
    def stop(self): self.closed = True
    def setBufferSize(self, size): self.capacity = size
    def error(self): return QAudio.Error.NoError
    def state(self): return QAudio.State.ActiveState
    def readAll(self):
        data, self.data = self.data, b""
        return data

for enum, fmt, code, low in (("Int16","s16le","h",1), ("Int32","s32le","i",1),
                             ("Float","f32le","f",1.e-7)):
    rate = 48000
    data = struct.pack("<8"+code, 0,0,low,-low,low,0,-low,low)*12000
    form = QAudioFormat()
    form.setSampleRate(rate)
    form.setChannelCount(2)
    form.setSampleFormat(getattr(QAudioFormat.SampleFormat, enum))
    device = Input()
    capture = voiceover.MicRecorder()
    path = Path(out)/("quiet-"+enum+".wav")
    done, errors = [], []
    capture.stopped.connect(done.append)
    capture.failed.connect(errors.append)
    capture._capture(str(path), device, form)
    for chunk in (data[:1],data[1:313],data[313:-32]):
        device.data = chunk
        device.readyRead.emit()
    device.data = data[-32:]
    capture.stop()
    capture.stop()
    assert done == [str(path)] and device.closed and not errors
    decoded = subprocess.check_output([fu.FFMPEG, "-v", "error", "-i", str(path), "-f", fmt, "-"],
                                      creationflags=fu.NO_WINDOW)
    assert decoded == data, enum
    capture._capture(str(path), Input(), form)
    assert len(errors) == 1 and path.read_bytes().endswith(data)
    print("PASS exact one-second stereo capture", enum)
# A failed direct input must switch to the capture-session writer exactly
# once. No microphone or system audio endpoint is opened in this test.
from unittest.mock import patch
class MissingInput(Input):
    def start(self): return None

class WaveStub(QObject):
    failed = pyqtSignal(str)
    stopped = pyqtSignal(str)
    latency = .125
    def start(self, path):
        self.path = path
    def stop(self):
        with wave.open(self.path, "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(bytes(96000))
        self.stopped.emit(self.path)

with patch.object(voiceover, "_WaveRecorder", WaveStub):
    fallback = voiceover.MicRecorder()
    fallback._retry = True
    done = []
    fallback.stopped.connect(done.append)
    fallback._capture(str(Path(out)/"retry.wav"), MissingInput(), form)
    fallback.stop()
    assert len(done) == 1 and fallback.latency == .125
    with wave.open(done[0]) as wav:
        assert wav.getnframes() == 48000
print("PASS direct input failure switches to Wave capture")
w.s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
