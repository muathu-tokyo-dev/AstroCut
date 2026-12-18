"""Audit fixes, group 5: waveforms are read in blocks (same peaks, no whole-file buffer); the export encoder's
messages go to a file, so an encoder that prints a lot cannot block the frame writes (and its error text is
still reported); unused live-mix stems that Windows refuses to delete (still mapped) are deleted later.
argv: app_dir scratch_dir"""
import os, sys, time, shutil, faulthandler
faulthandler.dump_traceback_later(240, exit=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "r5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor import ffmpeg_utils as fu
from editor.livemix import LiveMix
from editor.model import Clip, Project
from editor.panels import export as export_mod

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
src = os.path.join(scratch, "sample.mp4")
work = os.path.join(out, f"r5_{os.getpid()}")
os.makedirs(work)

def old_waveform(path, per_second=200, stream=0, duration=600.0):
    sr = 16000
    gen = path.startswith("syn:")
    r = fu.run([fu.FFMPEG, "-v", "error", *fu.src_input(path, t=duration if gen else None), "-map",
                f"0:a:{int(stream)}", "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"])
    a = np.frombuffer(r.stdout, dtype=np.int16)
    per = sr // per_second
    n = len(a) // per
    if n == 0:
        return np.zeros(0, np.float32)
    peaks = np.abs(a[: n * per].reshape(n, per).astype(np.int32)).max(axis=1) / 32768.0
    return np.clip(peaks, 0, 1).astype(np.float32)

# ---------------------------------------------------------------- waveform
long_wav = os.path.join(work, "long.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
        "aevalsrc='0.8*sin(2*PI*220*t)*abs(sin(PI*t/7))':d=200:s=44100", long_wav])
for path, ps in ((src, 200), (long_wav, 200), (long_wav, 37)):
    a, b = fu.waveform(path, ps), old_waveform(path, ps)
    check(a.shape == b.shape and np.array_equal(a, b) and len(a) > 0,
          f"waveform in blocks = whole read ({os.path.basename(path)}, {ps}/s, {len(a)} peaks)")
check(len(fu.waveform(os.path.join(work, "missing.wav"))) == 0, "a missing file: empty waveform, no error")

# ---------------------------------------------------------------- export: a chatty encoder cannot block
chatty = os.path.join(work, "chatty_encoder.py")
open(chatty, "w", encoding="utf-8").write(
    "import sys\n"
    "out, fail = sys.argv[1], sys.argv[2] == '1'\n"
    "n = 0\n"
    "while True:\n"
    "    b = sys.stdin.buffer.read(1 << 16)\n"
    "    if not b:\n"
    "        break\n"
    "    n += len(b)\n"
    "    sys.stderr.write('frame data received ' * 400 + '\\n')\n"      # ~8 KB per read: far past a pipe buffer
    "sys.stderr.write('END OF LOG: %d bytes\\n' % n)\n"
    "open(out, 'wb').write(b'x')\n"
    "sys.exit(3 if fail else 0)\n")
p = Project()
v1 = p.tracks_of("video")[0]
p.media[src] = fu.probe(src)
p.clips.append(Clip("video", v1.id, 0.0, 3.0, path=src))
orig_encode = fu.encode_command
results = []
for fail in (False, True):
    dst = os.path.join(work, f"chatty_{int(fail)}.mp4")
    # the 5th argument is where the export writes (a temporary file next to dst since P-33)
    fu.encode_command = lambda *a, **k: [sys.executable, chatty, a[4], "1" if fail else "0"]
    job = export_mod.ExportJob(p.to_dict(), {"out": dst, "format": "mp4_h264", "range": (0.0, 3.0),
                                             "size": (640, 360), "crf": 23, "preset": "fast", "hw": False})
    res = []
    job.done.connect(lambda ok, msg: res.append((ok, msg)))
    t0 = time.perf_counter()
    job.run()
    results.append((res, time.perf_counter() - t0))
fu.encode_command = orig_encode
(r_ok, dt_ok), (r_bad, _) = results
check(r_ok and r_ok[0][0], f"an encoder printing megabytes: the export finishes ({dt_ok:.1f} s, {r_ok})")
check(r_bad and not r_bad[0][0] and "END OF LOG" in r_bad[0][1], "a failing encoder: its last messages are reported")

# ---------------------------------------------------------------- live mix: stems deleted later if mapped
lm = LiveMix(work)
f = os.path.join(work, "stem_test.raw")
np.zeros(48000 * 2, np.float32).tofile(f)
mapped = np.memmap(f, dtype=np.float32, mode="r")
lm._doomed.append(f)
lm._sweep()
if os.path.exists(f):           # Windows: a mapped file cannot be deleted
    check(f in lm._doomed, "a stem still mapped stays on the list")
del mapped
lm._sweep()
check(not os.path.exists(f) and not lm._doomed, "…and is deleted once it is let go")
g = os.path.join(work, "stem_b.raw")
np.zeros(10, np.float32).tofile(g)
lm.files = {"h": g}
lm.release()
check(not os.path.exists(g) and lm.files == {}, "release deletes the stems")

shutil.rmtree(work, ignore_errors=True)
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
