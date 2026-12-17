"""Automation of track effect parameters: asendcmd steps in sequence time (High Cut sweep measured by FFT),
Off ignores it, live-mix stem key, timeline lane (log scale, Ctrl+click adds, paint), removing the effect
drops its automation. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k15_settings.ini")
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
from editor.model import Clip, Project

work = os.path.join(out, f"k15_{os.getpid()}")
os.makedirs(work, exist_ok=True)
noise = os.path.join(work, "noise.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.3*(random(0)*2-1)':d=4:s=48000", noise])

# --- 1. filter text
check(sound.fx_command_times([[0, 1.0], [1.0, 1.0], [1.1, 2.0]])[-1] == (1.1, 2.0), "steps end on the last key")
tr = Project().tracks_of("audio")[0]
tr.effects = [sound.new_track_fx("highcut", "h1")]
tr.automation = {"fx:h1": [[1.5, 20000.0], [2.0, 500.0]]}
f = sound.track_filters(tr, "a0")
check(f[0].startswith("asendcmd=c='") and "lowpass@tfxa0x0 frequency 500" in f[0] and f[1].startswith("lowpass@tfxa0x0="),
      "automated slot: asendcmd + named filter")
tr.auto_mode = "off"
check(sound.track_filters(tr, "a0") == ["lowpass=f=8000"], "mode Off: static value")

# --- 2. the mix follows it
def mix(mode):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    a1.effects = [sound.new_track_fx("highcut", "h1")]
    a1.effects[0]["v"] = 20000.0
    a1.automation = {"fx:h1": [[1.5, 20000.0], [2.0, 500.0]]}
    a1.auto_mode = mode
    p.media[noise] = fu.probe(noise)
    p.clips.append(Clip("audio", a1.id, 0.5, 3.5, path=noise))      # starts at 0.5: sequence time matters
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    if r.returncode:
        print(r.stderr.decode("utf-8", "ignore")[-1200:])
        return None, p
    with wave.open(o) as fh:
        return np.frombuffer(fh.readframes(fh.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768, p
def hi(a, t0, t1):
    x = a[int(t0 * 48000):int(t1 * 48000), 0]
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    fr = np.fft.rfftfreq(len(x), 1 / 48000)
    return 10 * np.log10(sp[(fr > 4000) & (fr < 8000)].sum() + 1e-12)
a, p = mix("read")
check(a is not None, "ffmpeg accepts the automated chain")
drop = hi(a, 0.7, 1.4) - hi(a, 2.3, 3.0)
check(drop > 20, f"High Cut sweeps down at 1.5-2.0 s ({drop:.1f} dB less above 4 kHz after)")
b, _ = mix("off")
check(abs(hi(b, 0.7, 1.4) - hi(b, 2.3, 3.0)) < 3, "Off: no sweep")
k0 = livemix.keys(p)
p.tracks_of("audio")[0].automation["fx:h1"][1][1] = 800.0
check(livemix.keys(p) != k0, "editing effect automation changes the stem")
vol0 = livemix.keys(p)
p.tracks_of("audio")[0].automation["volume"] = [[0, 0.5]]
check(livemix.keys(p) == vol0, "volume automation still does not")
lm = livemix.LiveMix(work)
made = lm.render(Project.from_dict(p.to_dict()), lm.missing(p))
check(all(made.values()), "stem with effect automation renders")

# --- 3. timeline lane
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
s.place_media(noise, 0.0, None, video=False)
s.structure()
a1 = s.project.tracks_of("audio")[0]
a1.effects = [sound.new_track_fx("lowcut", "l1"), sound.new_track_fx("reverb", "r1")]
a1.height = 120
s.structure()
tl = w.timeline
tl.set_auto_view(a1, "fx:l1")
pump()
tr_, ty, h = next(r for r in tl.rows() if r[0].id == a1.id)
for v in (20.0, 100.0, 2000.0):
    y = tl.auto_y("fx:l1", v, ty, h)
    check(abs(tl.auto_v("fx:l1", y, ty, h) - v) / v < 0.02, f"lane value <-> y ({v} Hz)")
ymid = tl.auto_y("fx:l1", 200.0, ty, h)
check(abs((ymid - ty) / h - 0.5) < 0.1, "log scale: 200 Hz near the middle of 20..2000 Hz")
x1 = tl.x_of(1.0)
yl = tl.auto_y("fx:l1", tl.auto_line_value(a1, "fx:l1", 1.0), ty, h)
click(tl, x1, yl, Qt.KeyboardModifier.ControlModifier)
k = s.project.track(a1.id).automation.get("fx:l1", [])
check(len(k) == 1 and abs(k[0][1] - 100.0) < 1, f"Ctrl+click adds an effect automation point ({k})")
check(not tl.grab().isNull(), "lane paints")
from editor.sound import FX_COMMANDS
lanes = [e["id"] for e in a1.effects if e["type"] in FX_COMMANDS]
check(lanes == ["l1"], "reverb has no automation lane (not a runtime parameter)")
w.mixer.remove_fx(a1.id, "l1")
pump()
check("fx:l1" not in s.project.track(a1.id).automation, "removing the effect drops its automation")
check(not tl.grab().isNull(), "lane of a removed effect is skipped")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
