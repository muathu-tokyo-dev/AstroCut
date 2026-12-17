"""Low #3: Essential Sound presets, DeHum, DeEss, Reverb. argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "l3")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "l3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, sound
from editor.mainwindow import MainWindow
from editor.model import Clip, Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# ---------------- presets / filter strings
c = Clip("audio", "t", 0, 1, role="dialogue")
check(sound.current_preset(c) == "", "a fresh clip with no repair is not the Default preset (denoise 0)")
check(sound.apply_preset(c, "Podcast Voice") and c.enhance and c.deess == 0.5 and c.denoise == 0.45,
      "apply Podcast Voice")
check(sound.current_preset(c) == "Podcast Voice", "current preset recognised")
sound.apply_preset(c, "Remove 60 Hz Hum")
check(c.dehum == "60" and not c.enhance and c.deess == 0.0, "a preset replaces the previous one")
f = sound.clip_filters(c)
check([x for x in f if x.startswith("bandreject")] == [f"bandreject=f={k}:width_type=q:w=12" for k in (60, 120, 180, 240)],
      "DeHum notches the mains frequency and 3 harmonics")
check(not sound.apply_preset(c, "Big Hall"), "presets belong to their audio type")
m = Clip("audio", "t", 0, 1, role="music")
sound.apply_preset(m, "Big Hall")
check(any(x.startswith("@afir=") for x in sound.clip_filters(m)) and not any(x.startswith("highpass")
      for x in sound.clip_filters(m)), "music: reverb but no dialogue repair")
check(sound.clip_filters(Clip("audio", "t", 0, 1, reverb=0.5)) == [], "no audio type: no Essential Sound filters")
m.dehum = "50"
check(not any(x.startswith("bandreject") for x in sound.clip_filters(m)), "DeHum is a Dialogue repair only")

# ---------------- signals
FF = fu.FFMPEG
def gen(name, expr, d):
    p = os.path.join(work, name)
    r = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':d={d}:s=48000", p])
    assert r.returncode == 0, r.stderr
    return p
def rd(p):
    with wave.open(p) as f:
        a = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768
        return a.reshape(-1, f.getnchannels())[:, 0], f.getframerate()
def band(a, sr, f0, w=4):
    sp = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    fr = np.fft.rfftfreq(len(a), 1 / sr)
    return 20 * np.log10(sp[(fr > f0 - w) & (fr < f0 + w)].max() + 1e-9)

hum = gen("hum.wav", "0.25*sin(2*PI*50*t)+0.25*sin(2*PI*150*t)+0.25*sin(2*PI*1000*t)", 2)
ess = gen("ess.wav", "0.5*sin(2*PI*7000*t)*(0.5+0.5*sin(2*PI*3*t))+0.3*sin(2*PI*300*t)", 2)
burst = gen("burst.wav", "if(lt(t,0.2),0.5*sin(2*PI*1000*t),0)", 1.5)

def mix_one(path, **attrs):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    info = fu.probe(path)
    p.media[path] = info
    p.clips.append(Clip("audio", a1.id, 0.0, info.duration, path=path, **attrs))
    o = os.path.join(work, f"mix_{len(os.listdir(work))}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    if r.returncode != 0:
        print(r.stderr.decode("utf-8", "ignore")[-600:])
        return None, 0
    return rd(o)

a0, sr = mix_one(hum, role="dialogue")
a1, _ = mix_one(hum, role="dialogue", dehum="50")
d50 = band(a0, sr, 50) - band(a1, sr, 50)
d150 = band(a0, sr, 150) - band(a1, sr, 150)
d1k = abs(band(a0, sr, 1000) - band(a1, sr, 1000))
check(d50 > 15 and d150 > 15, f"DeHum 50 Hz removes the hum and its harmonic ({d50:.1f} / {d150:.1f} dB)")
check(d1k < 1.0, f"DeHum leaves the voice range alone (1 kHz changes {d1k:.2f} dB)")
a2, _ = mix_one(hum, role="dialogue", dehum="60")
check(band(a0, sr, 50) - band(a2, sr, 50) < 6, "DeHum 60 Hz does not notch 50 Hz")

e0, sr = mix_one(ess, role="dialogue")
e1, _ = mix_one(ess, role="dialogue", deess=1.0)
d7k = band(e0, sr, 7000, 30) - band(e1, sr, 7000, 30)
d300 = abs(band(e0, sr, 300, 30) - band(e1, sr, 300, 30))
check(d7k > 2.5 and d300 < d7k / 2, f"DeEss turns down sibilance ({d7k:.1f} dB at 7 kHz, {d300:.1f} dB at 300 Hz)")

b0, sr = mix_one(burst, role="sfx")
b1, _ = mix_one(burst, role="sfx", reverb=0.6, reverb_type="room")
b2, _ = mix_one(burst, role="sfx", reverb=0.6, reverb_type="hall")
tail = lambda a: float(np.sqrt(np.mean(a[int(0.25 * sr):int(0.6 * sr)] ** 2)))
head = lambda a: float(np.sqrt(np.mean(a[int(0.02 * sr):int(0.18 * sr)] ** 2)))
check(tail(b0) < 1e-3 and tail(b1) > 0.005 and tail(b2) > tail(b1),
      f"Reverb adds a tail (none {tail(b0):.4f}, room {tail(b1):.4f}, hall {tail(b2):.4f})")
check(abs(20 * np.log10(head(b1) / head(b0))) < 4, f"Reverb keeps about the same level "
      f"({20 * np.log10(head(b1) / head(b0)):+.1f} dB)")

# ---------------- panel
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
made = s.place_media(hum, 0.0, None)
s.structure()
ac = next(c for c in made if c.kind == "audio")
s.select([ac.id])
es = w.essential_sound
pump()
check(not es.preset_box.isVisibleTo(es) and not es.cre_box.isVisibleTo(es), "no audio type: no preset / creative")
es.role_buttons["dialogue"].click()
pump()
ac = s.project.clip(ac.id)
check(ac.role == "dialogue" and es.preset_box.isVisibleTo(es) and es.dlg_box.isVisibleTo(es) and es.cre_box.isVisibleTo(es),
      "Dialogue shows Preset, Repair and Creative")
items = [es.preset.itemText(i) for i in range(es.preset.count())]
check(items == [n for n, _ in sound.PRESETS["dialogue"]] and es.preset.currentText() == "Default",
      f"preset list, Default selected ({es.preset.currentText()})")
i = es.preset.findData("Podcast Voice")
es.preset.setCurrentIndex(i)
es.preset.activated.emit(i)
pump()
ac = s.project.clip(ac.id)
check(ac.deess == 0.5 and ac.enhance and es.deess.value() == 50 and es.enhance.isChecked(), "choosing a preset sets the controls")
check(s.history.labels[-1] == "Essential Sound", f"history label ({s.history.labels[-1]})")
es.dehum.setCurrentIndex(es.dehum.findData("50"))
pump()
ac = s.project.clip(ac.id)
check(ac.dehum == "50" and es.preset.currentText() == "(Custom)", "editing a control makes it (Custom)")
es.reverb.setValue(40)
es.reverb_type.setCurrentIndex(es.reverb_type.findData("hall"))
s.commit()
ac = s.project.clip(ac.id)
check(ac.reverb == 0.4 and ac.reverb_type == "hall", "Reverb amount and type")
es.dehum.setCurrentIndex(0)
es.reverb.setValue(0)
es.reverb_type.setCurrentIndex(0)
check(es.preset.currentText() == "Podcast Voice", "back to the preset's values: the preset shows again")
es.dehum.setCurrentIndex(es.dehum.findData("50"))
es.reverb.setValue(40)
es.reverb_type.setCurrentIndex(es.reverb_type.findData("hall"))
s.commit()
p_save = os.path.join(work, "l3.acut")
s.project.save(p_save)
lc = Project.load(p_save).clip(ac.id)
check((lc.dehum, lc.deess, lc.reverb, lc.reverb_type) == ("50", 0.5, 0.4, "hall"), "saved / loaded")
cmd_script = fu.build_audio_mix_command(s.project, os.path.join(work, "p.wav"), work)
graph = open(next(x for x in cmd_script if x.endswith(".txt")), encoding="utf-8").read()
check("bandreject=f=50" in graph and "deesser=" in graph and "afir=" in graph, "the mix uses the filters")
r = fu.run(cmd_script)
check(r.returncode == 0, "and ffmpeg accepts them")
es.role_buttons["music"].click()
pump()
check(not es.dlg_box.isVisibleTo(es) and es.mus_box.isVisibleTo(es) and es.cre_box.isVisibleTo(es)
      and [es.preset.itemText(i) for i in range(es.preset.count())][:len(sound.PRESETS["music"])] == [n for n, _ in sound.PRESETS["music"]],
      "Music shows its own presets, Ducking and Creative")
s.undo()
pump()
check(s.project.clip(ac.id).role == "dialogue" and es.dlg_box.isVisibleTo(es), "undo the type change")
# paste attributes carries the new settings
b = s.place_media(hum, 5.0, None)
s.structure()
bc = next(c for c in b if c.kind == "audio")
s.select([ac.id], linked=False)
s.copy_selection()
s.select([bc.id], linked=False)
s.paste_attributes()
bc = s.project.clip(bc.id)
check((bc.dehum, bc.reverb, bc.reverb_type) == ("50", 0.4, "hall"), "Paste Attributes copies them")
dk = w.docks["essential_sound"]
dk.setFloating(True)
dk.resize(380, 780)
dk.show()
pump(40)
check(es.dlg_box.isVisible() and es.dehum.currentData() == "50" and es.reverb.value() == 40,
      "the panel refreshes after Paste Attributes")
es.grab().save(os.path.join(out, "l3_panel.png"))

print("FAILS:", len(fails))
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
