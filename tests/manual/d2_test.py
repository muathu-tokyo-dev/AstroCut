"""New track audio effects (roadmap batch D2): Parametric EQ, Noise Gate, Delay / Echo, Chorus, Distortion,
Stereo Width — measured in the real mix (build_audio_mix_command): EQ gain at the center frequency, gate
reduction, echo times and levels, chorus modulation, distortion harmonics and ceiling, stereo side level;
automation of the runtime parameters, the live-mix stem, the Audio Track Mixer settings dialog (one undo),
save / open. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "d2_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import time, wave
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, livemix, sound
from editor.model import Clip, Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

SR = 48000
work = os.path.join(out, f"d2_{os.getpid()}")
os.makedirs(work, exist_ok=True)
def gen(name, expr, d=3.0, layout=None):
    path = os.path.join(work, name)
    src = f"aevalsrc='{expr}':d={d}:s={SR}" + (f":c={layout}" if layout else "")
    r = fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", src, path])
    assert r.returncode == 0, r.stderr
    return path

noise = gen("noise.wav", "0.2*(random(0)*2-1)")
click = gen("click.wav", "if(between(t,0.5,0.5005),0.8,0)", d=2.0)
sine = gen("sine.wav", "0.5*sin(2*PI*440*t)")
gate_sig = gen("gate.wav", "if(between(t,1,2),0.3*sin(2*PI*1000*t),0.003*(random(0)*2-1))")
st = gen("stereo.wav", "0.2*(random(0)*2-1)|0.2*sin(2*PI*300*t)", layout="stereo")     # L and R unrelated

def mix(path, kind=None, v=None, x=None, auto=None, dur=None):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    if kind:
        e = sound.new_track_fx(kind, "f1")
        if v is not None:
            e["v"] = v
        if x:
            e["x"] = dict(x)
        a1.effects = [e]
        if auto:
            a1.automation = {"fx:f1": auto}
            a1.auto_mode = "read"
    p.media[path] = fu.probe(path)
    p.clips.append(Clip("audio", a1.id, 0.0, dur or p.media[path].duration, path=path))
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    if r.returncode:
        print(r.stderr.decode("utf-8", "ignore")[-1500:])
        return None
    with wave.open(o) as fh:
        return np.frombuffer(fh.readframes(fh.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768

def seg(a, t0, t1, ch=0):
    return a[int(t0 * SR):int(t1 * SR), ch]
def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x * x)) + 1e-12)
def band_db(x, f0, f1):
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    fr = np.fft.rfftfreq(len(x), 1 / SR)
    return 10 * np.log10(sp[(fr >= f0) & (fr <= f1)].sum() + 1e-12)

# ---------------- definitions
NEW = ("param_eq", "noise_gate", "delay", "chorus", "distortion", "stereo_width")
check(all(k in sound.TRACK_FX for k in NEW), "six new track effects defined")
check({"param_eq", "distortion", "stereo_width"} <= set(sound.FX_COMMANDS)
      and not {"delay", "chorus", "noise_gate"} & set(sound.FX_COMMANDS),
      "runtime (automatable) parameters: EQ gain, drive, width (FFmpeg's agate ignores threshold commands)")
e = sound.new_track_fx("delay", "d")
check(sound.fx_params(e) == {"feedback": 40.0, "mix": 35.0} and "Feedback 40 %" in sound.fx_summary(e),
      "other parameters: defaults + summary")
e["x"] = {"feedback": 500, "mix": "bad"}
check(sound.fx_params(e) == {"feedback": 90.0, "mix": 35.0}, "other parameters clamped, bad values -> default")
old = sound.new_track_fx("bass", "b")
check(sound.track_filters(type("T", (), {"effects": [old]})()) == ["bass=g=6"], "old effects unchanged")

# ---------------- Parametric EQ
dry = mix(noise)
check(dry is not None, "dry mix")
eq = mix(noise, "param_eq", 12.0, {"freq": 1000, "q": 2})
g_c = band_db(seg(eq, 0.2, 2.8), 960, 1040) - band_db(seg(dry, 0.2, 2.8), 960, 1040)
g_far = band_db(seg(eq, 0.2, 2.8), 100, 300) - band_db(seg(dry, 0.2, 2.8), 100, 300)
check(10.5 < g_c < 12.5, f"Parametric EQ: +12 dB at 1 kHz ({g_c:.1f})")
check(abs(g_far) < 1.0, f"Parametric EQ: 100-300 Hz untouched ({g_far:.2f})")
cut = mix(noise, "param_eq", -12.0, {"freq": 4000, "q": 1})
g4 = band_db(seg(cut, 0.2, 2.8), 3900, 4100) - band_db(seg(dry, 0.2, 2.8), 3900, 4100)
check(-12.5 < g4 < -10.5, f"Parametric EQ: −12 dB cut at 4 kHz ({g4:.1f})")

# ---------------- Noise Gate
gd = mix(gate_sig)
gg = mix(gate_sig, "noise_gate", -30.0, {"reduction": -60, "attack": 2, "release": 50})
red = rms_db(seg(gd, 0.3, 0.9)) - rms_db(seg(gg, 0.3, 0.9))
tone = rms_db(seg(gg, 1.2, 1.8)) - rms_db(seg(gd, 1.2, 1.8))
check(red > 30, f"Noise Gate: quiet noise below the threshold drops ({red:.1f} dB)")
check(abs(tone) < 1.0, f"Noise Gate: the tone above it passes ({tone:+.2f} dB)")
gl = mix(gate_sig, "noise_gate", -30.0, {"reduction": -10, "attack": 2, "release": 50})
red10 = rms_db(seg(gd, 0.3, 0.9)) - rms_db(seg(gl, 0.3, 0.9))
check(5 < red10 < 15, f"Reduction −10 dB limits the drop ({red10:.1f} dB)")
after = rms_db(seg(gg, 2.4, 2.9)) - rms_db(seg(gd, 2.4, 2.9))
check(after < -30, f"gate closes again after the tone ({after:.1f} dB)")

# ---------------- Delay / Echo
cd = mix(click)
ce = mix(click, "delay", 300.0, {"feedback": 40, "mix": 50})
def peak(a, t, w=0.01):
    x = np.abs(seg(a, t - w, t + w))
    return float(x.max()), t - w + int(np.argmax(x)) / SR
p0, t0 = peak(ce, 0.5)
p1, t1 = peak(ce, 0.8)
p2, t2 = peak(ce, 1.1)
check(abs(p0 - peak(cd, 0.5)[0]) < 0.01, "Delay: the dry click unchanged")
check(abs((t1 - t0) - 0.3) < 0.002 and abs((t2 - t0) - 0.6) < 0.002, f"echoes at +300 / +600 ms ({t1 - t0:.4f}, {t2 - t0:.4f})")
check(abs(p1 / p0 - 0.5) < 0.03 and abs(p2 / p1 - 0.4) < 0.03, f"echo levels: Mix 50 %, Feedback 40 % ({p1 / p0:.3f}, {p2 / p1:.3f})")
check(float(np.abs(seg(ce, 0.6, 0.75)).max()) < 0.005, "silence between the echoes")
nofb = mix(click, "delay", 300.0, {"feedback": 0, "mix": 50})
check(peak(nofb, 1.1)[0] < 0.005 and peak(nofb, 0.8)[0] > 0.1, "Feedback 0: one echo")

# ---------------- Chorus
sd = mix(sine)
ch = mix(sine, "chorus", 80.0, {"rate": 2.0, "mix": 60})
def env_var(a):
    x = seg(a, 0.3, 2.7)
    win = int(0.05 * SR)
    r = np.sqrt((x[:len(x) // win * win].reshape(-1, win) ** 2).mean(axis=1))
    return float(r.std() / r.mean())
check(env_var(sd) < 0.01 and env_var(ch) > 0.05, f"Chorus: the swept voices make the level move ({env_var(ch):.3f})")
check(abs(rms_db(seg(ch, 0.3, 2.7)) - rms_db(seg(sd, 0.3, 2.7))) < 4, "Chorus keeps about the same level")
ch0 = mix(sine, "chorus", 80.0, {"rate": 2.0, "mix": 0})
check(np.abs(seg(ch0, 0.3, 2.7) - seg(sd, 0.3, 2.7)).max() < 0.002, "Mix 0 = dry")

# ---------------- Distortion
ds = mix(sine, "distortion", 20.0, {"output": -6})
h3 = band_db(seg(ds, 0.3, 2.7), 1300, 1340) - band_db(seg(ds, 0.3, 2.7), 420, 460)
h3d = band_db(seg(sd, 0.3, 2.7), 1300, 1340) - band_db(seg(sd, 0.3, 2.7), 420, 460)
check(h3 > -20 and h3d < -60, f"Distortion: strong 3rd harmonic ({h3:.1f} dB vs dry {h3d:.1f})")
ceil_ = float(np.abs(seg(ds, 0.3, 2.7)).max())
check(abs(ceil_ - 10 ** (-6 / 20)) < 0.04, f"Distortion: clipped at the Output level ({ceil_:.3f} ≈ 0.501)")
mild = mix(sine, "distortion", 0.0, {"output": 0})
h3m = band_db(seg(mild, 0.3, 2.7), 1300, 1340) - band_db(seg(mild, 0.3, 2.7), 420, 460)
check(h3 - h3m > 10, f"less Drive, fewer harmonics ({h3m:.1f} dB)")

# ---------------- Stereo Width
sdry = mix(st)
def side_mid(a):
    x = a[int(0.2 * SR):int(2.8 * SR)]
    m, s_ = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    return rms_db(s_) - rms_db(m)
mono = mix(st, "stereo_width", 0.0)
check(np.abs(sdry[:, 0] - sdry[:, 1]).max() > 0.1 and np.abs(mono[:, 0] - mono[:, 1]).max() < 0.002, "Width 0 % = mono")
wide = mix(st, "stereo_width", 200.0)
dw = side_mid(wide) - side_mid(sdry)
check(abs(dw - 6.02) < 0.6, f"Width 200 %: side +6 dB against mid ({dw:.2f})")
unity = mix(st, "stereo_width", 100.0)
check(np.abs(unity - sdry).max() < 0.002, "Width 100 % = unchanged")

# ---------------- automation of the runtime parameters
au = mix(sine, "distortion", 0.0, {"output": -6}, auto=[[0.0, 0.0], [1.4, 0.0], [1.6, 30.0], [3.0, 30.0]])
check(au is not None, "ffmpeg accepts automated Drive")
h_a = band_db(seg(au, 0.3, 1.3), 1300, 1340) - band_db(seg(au, 0.3, 1.3), 420, 460)
h_b = band_db(seg(au, 1.8, 2.8), 1300, 1340) - band_db(seg(au, 1.8, 2.8), 420, 460)
check(h_b - h_a > 15, f"Drive automation 0 → 30 dB adds harmonics after 1.5 s ({h_a:.1f} → {h_b:.1f})")
aw = mix(st, "stereo_width", 100.0, auto=[[0.0, 100.0], [1.4, 100.0], [1.5, 0.0], [3.0, 0.0]])
check(aw is not None and np.abs(aw[int(1.8 * SR):int(2.8 * SR), 0] - aw[int(1.8 * SR):int(2.8 * SR), 1]).max() < 0.002
      and np.abs(aw[int(0.2 * SR):int(1.2 * SR), 0] - aw[int(0.2 * SR):int(1.2 * SR), 1]).max() > 0.05,
      "Width automation 100 → 0 % turns it mono after 1.5 s")
ae = mix(noise, "param_eq", 0.0, {"freq": 1000, "q": 2}, auto=[[0.0, 0.0], [1.4, 0.0], [1.5, 12.0], [3.0, 12.0]])
ge = band_db(seg(ae, 1.7, 2.8), 960, 1040) - band_db(seg(ae, 0.2, 1.3), 960, 1040)
check(9 < ge < 14, f"EQ gain automation 0 → 12 dB ({ge:.1f})")
ag = mix(gate_sig, "noise_gate", -30.0, {"reduction": -60, "attack": 2, "release": 50},
         auto=[[0.0, -80.0], [3.0, -80.0]])
check(ag is not None and rms_db(seg(ag, 0.3, 0.9)) - rms_db(seg(gd, 0.3, 0.9)) < -30,
      "Noise Gate with stray automation keys: static threshold used, mix still renders")

# ---------------- live mix stem, save / open
p = Project()
a1 = p.tracks_of("audio")[0]
p.media[noise] = fu.probe(noise)
p.clips.append(Clip("audio", a1.id, 0.0, 2.0, path=noise))
a1.effects = [sound.new_track_fx(k, f"f{i}") for i, k in enumerate(NEW[:5])]
k0 = livemix.keys(p)
a1.effects[2]["x"] = {"feedback": 60, "mix": 20}
check(livemix.keys(p) != k0, "changing a delay setting changes the stem")
lm = livemix.LiveMix(work)
made = lm.render(Project.from_dict(p.to_dict()), lm.missing(p))
check(made and all(made.values()), "stem with five new effects renders")
path = os.path.join(work, "d2.hcproj")
p.save(path)
back = Project.load(path)
check(back.tracks_of("audio")[0].effects == a1.effects, "track effects with their settings saved and opened")

# ---------------- Audio Track Mixer
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
s.place_media(noise, 0.0, None, video=False)
s.structure()
tid = s.project.tracks_of("audio")[0].id
mx = w.mixer
mx.build()
pump()
added = mx.add_fx(tid, "delay")
pump()
check(added is not None and s.project.track(tid).effects[-1]["type"] == "delay", "mixer: add Delay / Echo")
n_undo = len(s.project.track(tid).effects)
dlg = mx.fx_dialog(tid, added["id"])
check(set(dlg.spins) == {"v", "feedback", "mix"}, "settings dialog: Delay, Feedback, Mix")
dlg.spins["v"].setValue(450)
dlg.spins["feedback"].setValue(25)
dlg.spins["mix"].setValue(80)
dlg.apply()
pump()
ed = s.project.track(tid).effects[-1]
check(ed["v"] == 450 and ed["x"] == {"feedback": 25.0, "mix": 80.0}, "OK applies every setting")
s.undo()
pump()
ed = s.project.track(tid).effects[-1]
check(ed["v"] == 300.0 and not ed.get("x"), "one undo restores them all")
g_ = mx.add_fx(tid, "noise_gate")
q_ = mx.add_fx(tid, "param_eq")
d2 = mx.fx_dialog(tid, q_["id"])
check(any("automatable" in d2.layout().itemAt(i).widget().text() for i in range(d2.layout().count())
          if d2.layout().itemAt(i).widget() is not None and hasattr(d2.layout().itemAt(i).widget(), "text")),
      "the automatable parameter is marked")
d2.reject()
from PyQt6.QtWidgets import QToolButton
slots = [b for b in mx.findChildren(QToolButton) if b.objectName() == "FxSlot"]
pump()
mx.build()
pump()
slots = [b for b in mx.findChildren(QToolButton) if b.objectName() == "FxSlot"]
check(any("Feedback 40 %" in b.toolTip() for b in slots) and any("Reduction -60 dB" in b.toolTip() for b in slots)
      and any("Frequency 1000 Hz, Q 1" in b.toolTip() for b in slots),
      "rack tooltips list every setting")
adds = [b for b in mx.findChildren(QToolButton) if b.objectName() == "FxAdd"]
names = [a.text() for a in adds[0].menu().actions()] if adds else []
check(all(sound.TRACK_FX[k][0] in names for k in NEW), "+ Effect menu lists the new effects")
tl = w.timeline
tr = s.project.track(tid)
tl.set_auto_view(tr, f"fx:{q_['id']}")
pump()
check(not tl.grab().isNull(), "Parametric EQ gain lane paints on the timeline")
mx.grab().save(os.path.join(out, "d2_mixer.png"))
s.dirty = False
print("FAILS:", len(fails))
w.close()
sys.exit(1 if fails else 0)
