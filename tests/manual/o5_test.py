"""Playback with GPU decoding (editor/playback.py): StreamReader gives the right frames (compared with the
seeking reader), decodes ahead, restarts only when needed, falls back to software; Renderer streams while
playing (warm start, preroll before a cut, same picture as without streams); MainWindow turns it on / off;
the Program wrench toggle. Also two playback bugs: a Project thumbnail arriving stopped playback (and wrote an
empty History step), and any change stopped silent playback.
argv: app_dir scratch_dir"""
import os, sys, time, faulthandler
faulthandler.dump_traceback_later(200, exit=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "o5_settings.ini")
os.environ.pop("ASTROCUT_HW_DECODE", None)
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QElapsedTimer
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import playback, recent
from editor.render import CvReader, Renderer

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None
src = os.path.join(scratch, "sample.mp4")       # 1280x720, 30 fps, 8 s, testsrc2 (moving picture)
diff = lambda a, b: float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())

# ---------------------------------------------------------------- StreamReader
check(playback.hw_enabled(), "GPU decoding on by default")
check(playback.out_size(1280, 720, 960) == (960, 540) and playback.out_size(640, 360, 960) == (640, 360),
      "preview size like CvReader")
cvr = CvReader(src, 30, 960)
ref = {t: cvr.frame_at(t).copy() for t in (2.0, 2.1, 5.0)}
s = playback.StreamReader(src, 30, 1280, 720, 960)
s.start(2.0)
check(s.wait_ready(5.0), f"first frame ({s.first_latency and round(s.first_latency * 1000)} ms, gpu={s.hw})")
f = s.frame_at(2.0, 1.0)
check(f is not None and f.shape == ref[2.0].shape, f"frame size {None if f is None else f.shape}")
d_same, d_next = diff(f, ref[2.0]), diff(f, ref[2.1])
check(d_same < 6 and d_same < d_next / 2, f"the frame at the right time (diff {d_same:.1f} vs next {d_next:.1f})")
time.sleep(0.3)
check(s.ahead() == playback.AHEAD, f"decodes {playback.AHEAD} frames ahead while waiting ({s.ahead()})")
n0 = s.restarts
t, got = 2.0, 0
for i in range(60):                             # playback-like requests
    t += 1 / 30
    got += s.frame_at(t, 0.2) is not None
check(got == 60 and s.restarts == n0, f"plays on without restarting ({got}/60, restarts {s.restarts - n0})")
f = s.frame_at(t, 0.5)
check(diff(f, cvr.frame_at(t)) < 6, "still on time after 2 s")
s.frame_at(t + 0.9, 1.0)
check(s.restarts == n0, "a short jump ahead decodes on (faster than seeking)")
s.frame_at(t + 0.9 + 1.6, 1.0)
check(s.restarts == n0 + 1, "a long jump ahead restarts there")
check(diff(s.frame_at(5.0, 1.0), ref[5.0]) < 6, "on time after a restart")
r0 = s.restarts
s.frame_at(1.0, 1.0)
check(s.restarts == r0 + 1, "going back restarts")
s.frame_at(7.9, 2.0)
last = s.frame_at(9.0, 1.0)
check(last is not None and s.eof, "past the end: the last frame")
s.start(8.5)
check(not s.wait_ready(3.0) and s.eof and s.frame_at(8.5, 0.5) is None,
      "a start after the end: no frame (the renderer then uses the seeking reader)")
check(playback._hw_ok.get(src, True), "…and that is not taken for a GPU failure")
p = s.proc
s.close()
time.sleep(0.5)
check(p is None or p.poll() is not None, "close() ends the FFmpeg process")
# software fallback
os.environ["ASTROCUT_HW_DECODE"] = "0"
check(not playback.hw_enabled() and playback.hw_args() == [], "switch off: software (env / settings)")
s2 = playback.StreamReader(src, 30, 1280, 720, 960)
s2.start(2.0)
check(s2.wait_ready(5.0) and not s2.hw and diff(s2.frame_at(2.0, 1.0), ref[2.0]) < 6, "software stream works too")
s2.close()
cap, hw = playback.hw_capture(src)
check(cap.isOpened() and not hw, "hw_capture follows the switch")
cap.release()
os.environ.pop("ASTROCUT_HW_DECODE")
cap, hw = playback.hw_capture(src)
ok, fr = cap.read()
check(ok and fr.shape == (720, 1280, 3), f"hw_capture opens (gpu={hw})")
cap.release()
check(not hw and playback.capture_codec(cap) in ("", "h264", "avc1"), "H.264 scrubs on the CPU (faster here)")
cvr.close()
# stepping back frame by frame: frames come from the reader's cache and match a fresh decode of each frame
cvr = CvReader(src, 30, 960)
cvr.frame_at(4.0)
t0 = time.perf_counter()
steps = [cvr.frame_at(4.0 - i / 30).copy() for i in range(1, 25)]
back_ms = (time.perf_counter() - t0) / 24 * 1000
cvr.close()
bad = 0
for i in (1, 5, 11, 12, 13, 24):
    fresh = CvReader(src, 30, 960)
    if diff(fresh.frame_at(4.0 - i / 30), steps[i - 1]) > 0.5:
        bad += 1
    fresh.close()
check(bad == 0, f"stepped-back frames are the right ones ({bad} wrong)")
check(back_ms < 25, f"stepping back is quick ({back_ms:.1f} ms a frame)")

# ---------------------------------------------------------------- Renderer streaming
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
ss = w.s
pr = lambda: ss.project
ss.import_files([src])
ss.place_media(src, 0.0, None, audio=False, in_point=0.0, out_point=3.0)
ss.place_media(src, 3.0, None, audio=False, in_point=5.0, out_point=7.0)
ss.structure()
pump()
A, B = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)
R = Renderer()
_, base = R.render(pr(), 1.5, 960, 540)
base = base.copy()
R.streaming = True
R.stream_w = 960
R.warm(pr(), 1.5)
check(A.id in R.streams and R.streams[A.id].proc is not None, "warm: the clip at the playhead starts decoding")
check(R.streams[A.id].wait_ready(5.0), "…its first frame comes")
_, a1 = R.render(pr(), 1.5, 960, 540)
a1 = a1.copy()          # the array shares the QImage's memory
check(R.stream_hits == 1 and diff(a1, base) < 4, f"same picture from the stream (diff {diff(a1, base):.2f})")
R.preroll(pr(), 2.0)
check(B.id in R.streams and R.streams[B.id].proc is not None, "preroll: the next clip starts 1 s before the cut")
check(R.streams[B.id].wait_ready(5.0), "…and is ready at the cut")
h0 = R.stream_misses
_, a2 = R.render(pr(), 3.0, 960, 540)
a2 = a2.copy()          # the array shares the QImage's memory
check(R.stream_misses == h0, "the cut is served by the stream (no seek)")
R.streaming = False
_, b2 = R.render(pr(), 3.0, 960, 540)
b2 = b2.copy()          # the array shares the QImage's memory
check(diff(a2, b2) < 4, "after the cut: same picture as the seeking reader")
procs = [s_.proc for s_ in R.streams.values()]
R.stop_streams()
time.sleep(0.5)
check(not R.streams and all(p is None or p.poll() is not None for p in procs), "stop_streams ends them all")
R.clear()

# ---------------------------------------------------------------- MainWindow
ss.set_playhead(0.5)
w.play()
check(w.playing and w.renderer.streaming and A.id in w.renderer.streams, "play: streaming on, the clip warmed")
clock = QElapsedTimer()
clock.start()
n_hist = len(ss.history.states)
while clock.elapsed() < 1500:
    app.processEvents()
check(w.playing, "keeps playing")
check(w.renderer.stream_hits > 10, f"frames come from the stream ({w.renderer.stream_hits} hits, "
      f"{w.renderer.stream_misses} misses)")
# bug: a thumbnail arriving fired itemChanged -> commit -> stop
w.project_panel._refresh_icon(src) if hasattr(w.project_panel, "_refresh_icon") else None
ss.changed.emit()             # any change while playing silently
pump()
check(w.playing, "a thumbnail / a change does not stop silent playback")
check(len(ss.history.states) == n_hist, "and writes no History step")
w.stop()
check(not w.renderer.streaming and not w.renderer.streams, "stop: streams closed")
# wrench toggle
w.program._fill_settings()
act = next(a for a in w.program.settings_menu.actions() if a.text() == "Hardware Decoding (GPU)")
check(act.isCheckable() and act.isChecked(), "Program wrench: Hardware Decoding (GPU), on")
act.trigger()
check(not playback.hw_enabled() and str(recent.settings().value("hw_decode")).lower() in ("false", "0"),
      "toggle off (kept in settings)")
check(not w.renderer.readers, "the decoders are reopened the new way")
w.program._fill_settings()
next(a for a in w.program.settings_menu.actions() if a.text() == "Hardware Decoding (GPU)").trigger()
check(playback.hw_enabled(), "toggle on again")
recent.settings().remove("hw_decode")

ss.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f_ in fails:
    print("  -", f_)
sys.exit(1 if fails else 0)
