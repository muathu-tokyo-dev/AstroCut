"""Audit fixes, group 1: preview audio can never get stuck "Preparing" (a mix / stem job that fails or cannot
even start still reports back, so playback works again), and temporary folders are removed (window close,
export end, interpreter exit, stale ones from a killed run at the next start).
argv: app_dir scratch_dir"""
import os, sys, time, faulthandler
faulthandler.dump_traceback_later(200, exit=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "r1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, tempfiles
from editor import mainwindow as mw_mod
from editor.mainwindow import MainWindow
from editor.panels import export as export_mod

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
def wait(cond, secs=15.0):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return cond()
QMenu.exec = lambda self, *a: None
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Discard)
src = os.path.join(scratch, "sample.mp4")

# ---------------------------------------------------------------- fu.run never raises
too_long = [fu.FFMPEG, "-v", "error"] + ["-i", "C:\\" + "x" * 120 + ".wav"] * 300   # > 32 767 characters
r = fu.run(too_long)
check(r.returncode != 0 and b"too long" in r.stderr, f"command line too long: an error, not an exception "
      f"({r.returncode}, {r.stderr[:60]!r})")
r = fu.run([os.path.join(scratch, "no_such_program.exe")])
check(r.returncode != 0 and r.stderr, "missing program: an error, not an exception")

# ---------------------------------------------------------------- preview mix cannot get stuck
w = MainWindow()
w.resize(1400, 900)
w.show()
pump()
s = w.s
s.place_media(src, 0.0, None, 0.0, 4.0)
s.commit()
pump()
tmp_main, tmp_assets = w.tmp, w.assets.tmp
check(os.path.isdir(tmp_main) and os.path.isdir(tmp_assets), "temp folders exist while open")

orig_build = fu.build_audio_mix_command
fu.build_audio_mix_command = lambda *a, **k: too_long          # what >330 files used to produce
w._start_mix()
check(wait(lambda: not w._mixing), "mix whose command is too long: _mixing ends")
check(w.playing, "…and plays silently instead of waiting forever")
w.stop()
pump()

def boom(*a, **k):
    raise ValueError("graph error")
fu.build_audio_mix_command = boom
w._start_mix()
check(wait(lambda: not w._mixing), "mix command that cannot be built: _mixing ends")
w.stop()
fu.build_audio_mix_command = orig_build
pump()
w._start_mix()                                                   # and the normal path still works
check(wait(lambda: not w._mixing, 30) and w.playing, "a normal mix afterwards plays")
w.stop()
pump()

orig_render = w.live.render
w.live.render = boom
w._start_stems()
check(wait(lambda: not w._mixing), "stem render that raises: _mixing ends")
w.stop()
w.live.render = orig_render
pump()

# ---------------------------------------------------------------- temp folders
open(os.path.join(tmp_main, "x.wav"), "wb").write(b"0" * 100)
open(os.path.join(tmp_assets, "x.jpg"), "wb").write(b"0" * 100)
s.dirty = False
w.close()
pump()
check(not os.path.exists(tmp_main), f"window close removes its temp folder ({os.listdir(tmp_main) if os.path.exists(tmp_main) else []})")
check(not os.path.exists(tmp_assets), "window close removes the thumbnail folder")

made = []
orig_make = tempfiles.make
def rec_make(kind=""):
    d = orig_make(kind)
    made.append(d)
    return d
export_mod.tempfiles.make = rec_make
from editor.model import Project
pr = Project.from_dict(s.project.to_dict())
dst = os.path.join(out, "r1_export.wav")
if os.path.exists(dst):
    os.remove(dst)
job = export_mod.ExportJob(pr.to_dict(), {"out": dst, "format": "wav", "range": (0.0, 1.0)})
res = []
job.done.connect(lambda ok, msg: res.append((ok, msg)))
job.run()
check(res and res[0][0] and os.path.exists(dst), f"export works ({res})")
check(made and not os.path.exists(made[-1]), "export removes its work folder")
job = export_mod.ExportJob(pr.to_dict(), {"out": os.path.join(out, "no_dir", "x", "r1.wav"), "format": "wav",
                                         "range": (0.0, 1.0)})
res.clear()
job.done.connect(lambda ok, msg: res.append((ok, msg)))
job.run()
check(res and not res[0][0] and not os.path.exists(made[-1]), f"failed export removes its work folder too ({res}, {len(made)})")
export_mod.tempfiles.make = orig_make

root = os.path.join(out, "r1_sweep")
os.makedirs(root, exist_ok=True)
old = time.time() - 5 * 86400
names = {"astrocut_abcd1234": True, "astrocut_export_zz_9yy8x": True, "astrocut_assets_q1w2e3r4": True,
         "astrocut_ui": False, "astrocut_ir": False, "astrocut_new12345": False, "other_abcd1234": False}
for n in names:
    os.makedirs(os.path.join(root, n), exist_ok=True)
    open(os.path.join(root, n, "f.bin"), "wb").write(b"1")
    if n != "astrocut_new12345":
        os.utime(os.path.join(root, n), (old, old))
k = tempfiles.sweep_stale(root=root)
gone = {n for n in names if not os.path.exists(os.path.join(root, n))}
check(k == 3 and gone == {n for n, v in names.items() if v},
      f"stale sweep removes only old folders of ours, not the shared caches or new ones ({sorted(gone)})")

d = tempfiles.make("export")
tempfiles._cleanup()
check(not os.path.exists(d), "interpreter exit removes the folders still open")

print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
