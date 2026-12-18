"""Seek proxies (seekproxy.py): which files get one, the proxy itself (960 px, short GOP, same frames), the cache,
faster far seeks, and the Program monitor using it only while scrubbing (the frame it stops on comes from the
original). argv: app_dir scratch_dir"""
import os, sys, time, random, subprocess
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t7_settings.ini")
cache = os.path.join(out, "t7_seek_cache")
os.environ["ASTROCUT_SEEK_CACHE"] = cache
os.environ.pop("ASTROCUT_SEEK_PROXY", None)
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import shutil
import numpy as np
import cv2
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor import seekproxy as sp
from editor import render as R

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None
diff = lambda a, b: float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())
shutil.rmtree(cache, ignore_errors=True)
check(sp.CACHE_DIR == cache, "the cache folder follows ASTROCUT_SEEK_CACHE")

def make(name, gop, extra=()):
    p = os.path.join(out, name)
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=10", "-f", "lavfi",
            "-i", "sine=f=440:d=10", "-c:v", "libx264", "-preset", "ultrafast", "-g", str(gop), "-pix_fmt", "yuv420p",
            *extra, "-c:a", "aac", "-shortest", p])
    return p
long_ = make("t7_long.mp4", 300)          # one keyframe: every far seek decodes from 0
short = make("t7_short.mp4", 15)
hevc = os.path.join(out, "t7_hevc.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1", "-c:v", "libx265",
        "-preset", "ultrafast", "-x265-params", "log-level=error", hevc])

# --- which files need one
ki_l, ki_s = sp.keyframe_interval(long_), sp.keyframe_interval(short)
check(ki_l > 5 and 0 < ki_s <= 0.6, f"keyframe interval: long GOP {ki_l:.2f} s, short {ki_s:.2f} s")
ml, ms_, mh = fu.probe(long_), fu.probe(short), fu.probe(hevc)
check(sp.needed(ml) and not sp.needed(ms_) and sp.needed(mh),
      "a long-GOP file and an HEVC file get a seek proxy, a short-GOP 720p H.264 file does not")
check(not sp.needed(fu.probe(os.path.join(scratch, "sample.wav"))) if os.path.exists(os.path.join(scratch, "sample.wav"))
      else True, "audio files never do")

# --- the proxy
t0 = time.perf_counter()
px = sp.make(long_)
mk = time.perf_counter() - t0
check(px is not None and os.path.isfile(px) and os.path.dirname(px) == cache and not any(
      f.endswith(".part.mp4") for f in os.listdir(cache)), f"made in the cache folder in {mk:.1f} s, no part file left")
mp = fu.probe(px)
check(mp.width == 960 and mp.height == 540 and mp.n_audio == 0, f"960 px wide, no sound ({mp.width}x{mp.height})")
check(sp.keyframe_interval(px) <= 8 / 30 + 0.01, f"a keyframe every 8 frames ({sp.keyframe_interval(px):.3f} s)")
n_o = int(cv2.VideoCapture(long_).get(cv2.CAP_PROP_FRAME_COUNT))
n_p = int(cv2.VideoCapture(px).get(cv2.CAP_PROP_FRAME_COUNT))
check(n_o == n_p == 300, f"same frames ({n_o} / {n_p})")
ro, rp = R.CvReader(long_, 30, 960), R.CvReader(px, 30, 960)
bad = []
for t in (1.0, 5.5, 9.0, 2.0):
    fo, fp = ro.frame_at(t).copy(), rp.frame_at(t).copy()
    fn = ro.frame_at(t + 1 / 30).copy()
    if not (diff(fo, fp) < 4 and diff(fo, fp) < diff(fo, fn)):
        bad.append((t, round(diff(fo, fp), 2), round(diff(fo, fn), 2)))
ro.close()
rp.close()
check(not bad, f"proxy frame = original frame at the same time ({bad})")
check(sp.existing(long_) == px and sp.make(long_) == px, "found again, not made twice")

# far seeks
random.seed(7)
ts = [random.uniform(0, 9.5) for _ in range(16)]
def seek_ms(p):
    r = R.CvReader(p, 30, 960)
    r.frame_at(0.0)
    m = []
    for t in ts:
        a = time.perf_counter()
        r.frame_at(t)
        m.append((time.perf_counter() - a) * 1000)
    r.close()
    m.sort()
    return m[len(m) // 2]
so, spx = seek_ms(long_), seek_ms(px)
check(spx < so / 2, f"far seeks: original {so:.0f} ms, proxy {spx:.0f} ms (median)")

# cache: keyed by file + size + time, pruned oldest first
os.utime(short, (time.time() + 5, time.time() + 5))
p1 = sp.path_for(short)
os.utime(short, (time.time() + 50, time.time() + 50))
check(p1 != sp.path_for(short), "a changed file gets a new proxy")
for i in range(3):
    f = os.path.join(cache, f"dummy{i}.mp4")
    with open(f, "wb") as fh:
        fh.write(b"x" * 1000)
    os.utime(f, (1000 + i, 1000 + i))
before = set(os.listdir(cache))
n = sp.prune(os.path.getsize(px) + 1500)
after = set(os.listdir(cache))
check(n == 2 and "dummy2.mp4" in after and os.path.basename(px) in after and "dummy0.mp4" not in after,
      f"prune deletes the least recently used ({sorted(before - after)})")
os.remove(os.path.join(cache, "dummy2.mp4"))

# --- the Program monitor
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1500, 900)
w.show()
pump()
s = w.s
check(w.renderer.seek_proxies is w.assets.seek_proxies, "the renderer sees the proxies as they are made")
s.import_files([long_, short])
pump()
check(not w.assets._seek_started, "importing alone starts no proxy job")
s.place_media(long_, 0.0, None, audio=False, in_point=0.0, out_point=10.0)
s.structure()
pump()
check(not w.assets._seek_started and w._seek_timer.isActive(),
      "placing it on the timeline: the job waits until the timeline is quiet (the file is not locked at once)")
t_end = time.monotonic() + 30
while time.monotonic() < t_end and long_ not in w.assets.seek_proxies:
    pump(5)
    time.sleep(0.02)
pump(5)
check(w.assets.seek_proxies.get(long_) == px and short not in w.assets._seek_started,
      "then the long-GOP clip gets its (cached) proxy; the file not on the timeline none")

def render_at(t):
    s.set_playhead(t)
    w.render_program()
time.sleep(0.4)
render_at(1.0)
check(not w.renderer.scrubbing, "a single seek draws from the original")
render_at(6.0)
check(w.renderer.scrubbing and any(px in k for k in w.renderer.readers), "seeks in quick succession use the proxy")
render_at(3.0)
check(w.renderer.scrubbing, "…while they keep coming")
render_at(3.0 + 1 / 30)
check(not w.renderer.scrubbing, "a one-frame step is not scrubbing (the reader's cache serves it)")
render_at(8.0)
check(w.renderer.scrubbing, "scrubbing again")
time.sleep(0.35)
pump(20)
check(not w.renderer.scrubbing, "when the scrubbing stops the frame is drawn again…")
ref = R.Renderer()
_, ra = ref.render(s.project, 8.0, w.last_frame.shape[1], w.last_frame.shape[0])
check(diff(w.last_frame, ra) < 0.5, f"…from the original (diff {diff(w.last_frame, ra):.2f})")
ref.clear()

# --- the Source monitor: asks for the proxy of the clip it shows, scrubs with it, stops on the original
src_mon = w.source
src_mon.load(ml)
check(src_mon._proxy_timer.isActive() and src_mon.scrub_reader is None, "Source: the proxy is asked for a bit later")
src_mon._want_proxy()
pump(5)
time.sleep(0.4)
src_mon.seek(1.0)
check(not src_mon.scrubbing, "Source: a single seek shows the original")
src_mon.seek(6.0)
src_mon.seek(2.5)
check(src_mon.scrubbing and src_mon.scrub_reader is not None and src_mon.view.image.width() == 960
      and src_mon.reader.frame_at(2.5).shape[1] == 1280,
      f"Source: seeks in quick succession use the proxy (960 px frame shown: {src_mon.view.image.width()})")
src_mon.seek(2.5 + 1 / 30)
check(not src_mon.scrubbing, "Source: a one-frame step uses the original")
src_mon.seek(7.0)
check(src_mon.scrubbing, "Source: scrubbing again")
time.sleep(0.35)
pump(20)
ro = R.CvReader(long_, 30, 1280)
fo = ro.frame_at(7.0).copy()
ro.close()
img = src_mon.view.image.convertToFormat(src_mon.view.image.Format.Format_RGB888)
ptr = img.constBits()
ptr.setsize(img.sizeInBytes())
shown = np.frombuffer(ptr, np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3]
shown = shown.reshape(img.height(), img.width(), 3)[:, :, ::-1]
d_src = diff(shown, fo) if shown.shape == fo.shape else 99
check(not src_mon.scrubbing and d_src < 1.0, f"Source: when it stops, the original frame (diff {d_src:.2f})")
src_mon.load(ms_)
check(src_mon.scrub_reader is None, "Source: loading another clip drops the old proxy reader")

# switch
os.environ["ASTROCUT_SEEK_PROXY"] = "0"
w.assets.request_seek_proxy(fu.probe(hevc))
pump()
check(hevc not in w.assets._seek_started, "switched off: no proxy is made")
os.environ.pop("ASTROCUT_SEEK_PROXY")
w.program._fill_settings()
acts = [a for a in w.program.settings_menu.actions() if a.text() == "Scrub with Seek Proxies"]
check(len(acts) == 1 and acts[0].isChecked(), "wrench menu: Scrub with Seek Proxies (on)")
s.dirty = False
w.close()
pump()
check(not sp._procs, "closing stops proxy jobs")

print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
