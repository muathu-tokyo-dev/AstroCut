"""Convolution reverb (impulse responses, afir: no latency, level kept, longer spaces ring longer, track
rack reverb, live-mix stem) and EQ presets (FFT), Essential Sound panel + presets + Paste Attributes.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k12_settings.ini")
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
from editor import ffmpeg_utils as fu, sound
from editor.livemix import LiveMix
from editor.model import Clip, Project

work = os.path.join(out, f"k12_{os.getpid()}")
os.makedirs(work, exist_ok=True)
FF = fu.FFMPEG
def gen(name, expr, d=3):
    p = os.path.join(work, name)
    r = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':d={d}:s=48000", p])
    assert r.returncode == 0
    return p
click = gen("click.wav", "if(between(t,0.5,0.5005),0.8,0)", 5)
noise = gen("noise.wav", "0.2*(random(0)*2-1)")
def mix(path, dur=3.0, tr_fx=None, **kw):
    pr = Project()
    a1 = pr.tracks_of("audio")[0]
    if tr_fx:
        a1.effects = [sound.new_track_fx(tr_fx, "t1")]
    pr.media[path] = fu.probe(path)
    pr.clips.append(Clip("audio", a1.id, 0.0, dur, path=path, **kw))
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(pr, o, work))
    if r.returncode:
        print(r.stderr.decode("utf-8", "ignore")[-800:])
        return None
    with wave.open(o) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
rms = lambda a, t0, t1: float(np.sqrt(np.mean(a[int(t0 * 48000):int(t1 * 48000), 0] ** 2)) + 1e-9)
def band(a, f0, bw=60):
    x = a[24000:120000, 0]
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    fr = np.fft.rfftfreq(len(x), 1 / 48000)
    return 10 * np.log10(sp[(fr > f0 - bw) & (fr < f0 + bw)].sum() + 1e-12)

# --- 1. convolution reverb
check(all(len(v) == 5 for v in sound.REVERB_TYPES.values()) and {"plate", "cathedral"} <= set(sound.REVERB_TYPES),
      "reverb types incl. Plate and Cathedral")
f = sound.reverb_filter(0.5, "hall")
check(f.startswith("@afir=") and os.path.exists(f[6:]), "reverb step = impulse response file")
check(sound.impulse("hall", 0.5) == f[6:], "impulse responses are cached")
dry = mix(click, 5, role="sfx")
tails = {}
for k in ("outdoor", "room", "hall", "cathedral"):
    a = mix(click, 5, role="sfx", reverb=0.6, reverb_type=k)
    tails[k] = rms(a, 0.9, 1.5)
    if k == "room":
        check(int(np.argmax(np.abs(a[:, 0]))) == int(np.argmax(np.abs(dry[:, 0]))), "no added latency")
        pk = 20 * np.log10(np.abs(a[:, 0]).max() / np.abs(dry[:, 0]).max())
        check(-4 < pk < 0.5, f"direct sound about as loud ({pk:+.1f} dB)")
print("tails", {k: round(v, 5) for k, v in tails.items()})
check(tails["outdoor"] < tails["room"] < tails["hall"] < tails["cathedral"], "bigger spaces ring longer")
nz0, nz1 = mix(noise, role="sfx"), mix(noise, role="sfx", reverb=0.8, reverb_type="hall")
lv = 20 * np.log10(rms(nz1, 0.8, 2.5) / rms(nz0, 0.8, 2.5))
check(abs(lv) < 2.5, f"loudness kept on a steady sound ({lv:+.1f} dB)")
tr = mix(click, 5, tr_fx="reverb")
check(tr is not None and rms(tr, 0.7, 1.0) > 10 * rms(dry, 0.7, 1.0), "track rack Reverb (convolution) works")
two = Project()
a1 = two.tracks_of("audio")[0]
two.media[click] = fu.probe(click)
two.clips += [Clip("audio", a1.id, 0.0, 2.0, path=click, role="sfx", reverb=0.5),
              Clip("audio", a1.id, 2.0, 2.0, path=click, role="sfx", reverb=0.5, reverb_type="plate")]
o = os.path.join(work, "two.wav")
check(fu.run(fu.build_audio_mix_command(two, o, work)).returncode == 0, "two reverbs in one mix (one IR input each)")
lm = LiveMix(work)
made = lm.render(Project.from_dict(two.to_dict()), lm.missing(two))
check(all(made.values()) and lm.install(two, made), "live-mix stem renders with reverb")

# --- 2. EQ presets
base = mix(noise, role="sfx")
tel = mix(noise, role="sfx", eq="telephone")
d100, d1k = band(tel, 100) - band(base, 100), band(tel, 1200) - band(base, 1200)
check(d100 < -20 and d1k > 1, f"Telephone: lows cut, mids up ({d100:.1f} / {d1k:+.1f} dB)")
warm = mix(noise, role="sfx", eq="warm")
check(band(warm, 120) - band(base, 120) > 2 and band(warm, 12000, 500) - band(base, 12000, 500) < -1, "Warm: more low, less high")
boom = mix(noise, role="sfx", eq="reduce_boom")
check(band(boom, 180) - band(base, 180) < -3, "Reduce Boom")
check(sound.clip_filters(Clip("audio", "t", 0, 1, eq="warm")) == [], "no audio type: no EQ")

# --- 3. panel / presets / paste
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
made = s.place_media(noise, 0.0, None)
s.structure()
ac = next(c for c in s.project.clips if c.kind == "audio")
s.select([ac.id])
pump()
es = w.essential_sound
w.docks["essential_sound"].show()
es.role_buttons["dialogue"].click()
pump()
check(es.eq.count() == len(sound.EQ_PRESETS) and es.eq.isVisibleTo(es), "EQ list in the panel")
es.eq.setCurrentIndex(es.eq.findData("podcast"))
pump()
check(s.project.clip(ac.id).eq == "podcast" and es.preset.currentText() == "(Custom)", "EQ sets the clip, preset Custom")
i = es.preset.findData("Telephone Call")
es.preset.setCurrentIndex(i)
es.preset.activated.emit(i)
pump()
check(s.project.clip(ac.id).eq == "telephone" and es.eq.currentData() == "telephone", "Telephone Call preset")
i = es.preset.findData("Default")
es.preset.setCurrentIndex(i)
es.preset.activated.emit(i)
pump()
check(s.project.clip(ac.id).eq == "", "Default resets the EQ")
c = s.project.clip(ac.id)
c.eq = "radio"
s.commit()
other = s.place_media(noise, 4.0, None, video=False)[0]
s.structure()
s.select([ac.id])
s.copy_selection()
s.select([other.id])
s.paste_attributes()
check(s.project.clip(other.id).eq == "radio", "Paste Attributes copies the EQ")
check(Project.from_dict(s.project.to_dict()).clip(ac.id).eq == "radio", "save / load")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
