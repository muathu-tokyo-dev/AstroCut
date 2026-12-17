"""MANUAL test with the REAL microphone (not in run_all.sh — ask the user first): MicRecorder writes a WAV of
the right length with signal; the full voice-over flow places a clip; a second take stacks. Prints levels.
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "mic_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication
from PyQt6.QtMultimedia import QMediaDevices
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, voiceover
from editor.voiceover import MicRecorder
from editor.mainwindow import MainWindow
from editor.model import Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
def run_for(secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(2)
        time.sleep(0.01)
def wait(cond, secs=10):
    t0 = time.time()
    while time.time() - t0 < secs:
        pump(2)
        if cond():
            return True
        time.sleep(0.01)
    return False
def levels(path):
    r = fu.run([fu.FFMPEG, "-v", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", "48000", "-"])
    a = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768
    if not len(a):
        return 0.0, -120.0, -120.0
    rms = 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-9)
    peak = 20 * np.log10(np.abs(a).max() + 1e-9)
    return len(a) / 48000, rms, peak

ins = QMediaDevices.audioInputs()
print("inputs:", [d.description() for d in ins], "default:", QMediaDevices.defaultAudioInput().description())
check(MicRecorder.available(), "a microphone is available")
if not ins:
    sys.exit(1)

# --- 1. MicRecorder directly, 3 s
work = os.path.join(out, f"mic_{os.getpid()}")
os.makedirs(work)
p1 = os.path.join(work, "direct.wav")
rec = MicRecorder()
res = {}
rec.stopped.connect(lambda p: res.setdefault("path", p))
rec.failed.connect(lambda m: res.setdefault("err", m))
print(">>> recording 3 s — say something…", flush=True)
rec.start(p1)
run_for(3.0)
rec.stop()
check(wait(lambda: res, 10) and "err" not in res, f"recorder stopped cleanly ({res})")
path = res.get("path") or p1
check(os.path.exists(path) and os.path.getsize(path) > 1000, f"WAV written ({os.path.getsize(path) if os.path.exists(path) else 0} bytes)")
dur, rms, peak = levels(path)
print(f"direct take: {dur:.2f} s, RMS {rms:.1f} dBFS, peak {peak:.1f} dBFS")
check(2.3 < dur < 3.8, f"length about 3 s ({dur:.2f})")
check(peak > -80, f"there is signal (peak {peak:.1f} dBFS; -inf = muted / blocked by Windows privacy)")

# --- 2. full voice-over flow
proj = os.path.join(work, "Mic.acproj")
Project().save(proj)
w = MainWindow()
w.resize(1400, 900)
w.show()
w.open_project(proj, confirm=False)
s = w.s
a1 = s.project.tracks_of("audio")[0]
voiceover.save_settings(0, 0)
def take(secs):
    n = len(s.project.clips)
    s.set_playhead(1.0)
    pump()
    print(f">>> voice-over take {secs} s…", flush=True)
    w.voice.toggle(a1.id)
    check(w.voice.recording, "recording")
    run_for(secs)
    w.voice.toggle(a1.id)
    return wait(lambda: not w.voice.recording and any(c.track_id == a1.id for c in s.project.clips), 10)
check(take(2.0), "take placed on A1")
cl = [c for c in s.project.clips if c.track_id == a1.id]
check(len(cl) == 1 and abs(cl[0].start - 1.0) < 1e-6 and cl[0].role == "dialogue", "clip at the punch-in, Dialogue")
d, r_, pk = levels(cl[0].path)
print(f"voice-over take: {d:.2f} s, RMS {r_:.1f} dBFS, peak {pk:.1f} dBFS, clip {cl[0].duration:.2f} s")
check(1.4 < cl[0].duration < 2.8, f"clip length about 2 s ({cl[0].duration:.2f})")
time.sleep(1.05)
check(take(1.5), "second take")
cl = [c for c in s.project.clips if c.track_id == a1.id]
check(len(cl) == 1 and len(cl[0].takes) == 2, f"takes stack ({len(cl)} clip(s), {len(cl[0].takes) if cl else 0} takes)")
w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
