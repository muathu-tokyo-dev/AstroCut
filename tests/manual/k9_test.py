"""Live audio mix: per-track pre-fader stems + live fader / pan / automation / mute / solo match the
FFmpeg full mix; playback keeps going (and the meter follows) when a fader moves; a clip edit renders
only the changed stem. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k9_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import sound
from editor.mainwindow import MainWindow
from editor.timeline import HEADER_W

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def click(widget, x, y, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x, y, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x, y, mods)
    pump()
def drag(widget, x0, y0, x1, y1, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0, mods)
    for i in range(1, 7):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y1, mods)
    pump()
import time, wave
import numpy as np
from editor import ffmpeg_utils as fu, livemix
from editor.livemix import LiveMix, SR
from editor.model import Clip, Project

work = os.path.join(out, f"k9_{os.getpid()}")
os.makedirs(work, exist_ok=True)
FF = fu.FFMPEG
def tone(name, f, amp):
    p = os.path.join(work, name)
    r = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{amp}*sin(2*PI*{f}*t)':d=3:s=48000", p])
    assert r.returncode == 0
    return p
t1, t2 = tone("a.wav", 440, 0.3), tone("b.wav", 1000, 0.25)

def project():
    p = Project()
    a1, a2 = p.tracks_of("audio")[:2]
    for path, tr in ((t1, a1), (t2, a2)):
        p.media[path] = fu.probe(path)
        p.clips.append(Clip("audio", tr.id, 0.0, 3.0, path=path))
    return p
def full_mix(p):
    o = os.path.join(work, f"full{len(os.listdir(work))}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    assert r.returncode == 0, r.stderr[-500:]
    with wave.open(o) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
def live_mix(lm, p):
    n = int(3.0 * SR)
    return lm.mix(p, 0, n)
def rel_err(a, b):
    n = min(len(a), len(b))
    return float(np.sqrt(np.mean((a[:n] - b[:n]) ** 2)) / max(1e-9, np.sqrt(np.mean(b[:n] ** 2))))

# --- 1. stems + live settings == full mix
p = project()
a1, a2 = p.tracks_of("audio")[:2]
check(livemix.supported(p) and livemix.has_audio(p), "plain project plays live")
k = livemix.keys(p)
check(set(k) == {a1.id, a2.id}, "one stem per audio track with clips")
lm = LiveMix(work)
made = lm.render(Project.from_dict(p.to_dict()), lm.missing(p))
check(all(made.values()) and lm.install(p, made) and lm.valid(p), "stems rendered and installed")
e = rel_err(live_mix(lm, p), full_mix(p))
check(e < 0.01, f"neutral: live = full mix ({e:.4f})")
a1.volume, a2.pan = 0.4, 0.6
a2.automation = {"volume": [[0.0, 1.0], [2.0, 0.2]]}
k2 = livemix.keys(p)
check(k2 == k and lm.valid(p), "fader / pan / automation do not change any stem")
e = rel_err(live_mix(lm, p), full_mix(p))
check(e < 0.03, f"volume + pan + automation: live = full mix ({e:.4f})")
a2.auto_mode = "off"
e = rel_err(live_mix(lm, p), full_mix(p))
check(e < 0.03, f"automation Off ignored like the full mix ({e:.4f})")
a1.muted = True
e = rel_err(live_mix(lm, p), full_mix(p))
check(e < 0.03 and lm.valid(p), f"mute ({e:.4f})")
a1.muted, a1.solo = False, True
e = rel_err(live_mix(lm, p), full_mix(p))
check(e < 0.03 and lm.valid(p), f"solo ({e:.4f})")
l_lo = lm.levels(p, 1.0)
a1.volume = 1.0
l_hi = lm.levels(p, 1.0)
check(l_hi[0] - l_lo[0] > 6, f"meter follows the fader ({l_lo[0]:.1f} → {l_hi[0]:.1f} dB)")
# a clip edit changes only its own stem
p.clip_at = None
c2 = next(c for c in p.clips if c.track_id == a2.id)
c2.volume = 0.5
k3 = livemix.keys(p)
check(k3[a1.id] == k[a1.id] and k3[a2.id] != k[a2.id], "clip edit invalidates only its track's stem")
check(set(lm.missing(p)) == {a2.id}, "only that stem is rendered again")
p.clips[0].role, p.clips[0].duck = "music", True
p.clips[1].role = "dialogue"
check(not livemix.supported(p), "ducking across tracks falls back to the full mix")

# --- 2. in the app
w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
s.place_media(t1, 0.0, None, video=False)
s.structure()
pump()
w.shuttle = 1.0
w.play()
t0 = time.time()
while not w.playing and time.time() - t0 < 30:
    pump(5)
    time.sleep(0.02)
check(w.playing and w._live_on and w.live.running, "Play renders the stems and plays live")
pump(10)
tr = s.project.tracks_of("audio")[0]
ref = w.live.levels(s.project, 1.0)
w.mixer._moved(tr.id, "volume", 0.1)
pump(10)
check(w.playing and w._live_on, "moving a fader keeps playing")
lo = w.live.levels(s.project, 1.0)
check(ref[0] - lo[0] > 15, f"... and is heard at once ({ref[0]:.1f} → {lo[0]:.1f} dB)")
tr.muted = True
s.commit()
pump(5)
check(w.playing, "mute while playing keeps playing")
check(w.live.levels(s.project, 1.0)[0] < -90, "muted track silent")
tr.muted = False
c = next(c for c in s.project.clips if c.kind == "audio")
c.volume = 0.5
s.commit()
pump(5)
check(not w.playing, "a clip edit (stem changed) stops playback")
w.play()
t0 = time.time()
while not w.playing and time.time() - t0 < 30:
    pump(5)
    time.sleep(0.02)
check(w.playing and w._live_on, "plays again after re-rendering the changed stem")
w.stop()
check(not w.live.running, "stop stops the live output")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
