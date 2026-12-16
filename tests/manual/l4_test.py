"""Low #4: Audio Track Mixer — track effect rack and automation (Read / Write / Touch / Latch / Off).
argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "l4")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "l4_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, sound
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, Track

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# ---------------- helpers in sound.py
tr = Track("audio", "A1", effects=[{"id": "a", "type": "highcut", "on": True, "v": 500},
                                   {"id": "b", "type": "bass", "on": False, "v": 3},
                                   {"id": "c", "type": "limiter", "on": True, "v": -99}])
check(sound.track_filters(tr) == ["lowpass=f=500", "alimiter=limit=0.0631:level=0"],
      "rack: slot order, bypass skipped, value clamped")
keys = [[0.0, 1.0], [2.0, 0.0]]
check(sound.auto_value(keys, -1) == 1.0 and abs(sound.auto_value(keys, 0.5) - 0.75) < 1e-9 and sound.auto_value(keys, 5) == 0,
      "automation interpolates and holds at the ends")
k = [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0], [3.0, 1.0]]
sound.write_auto(k, 0.5, 2.0, 0.3)
check(k == [[0.0, 1.0], [2.0, 0.3], [3.0, 1.0]], f"writing replaces what was there since the last point ({k})")
dense = [[i / 10, 1 - i / 100] for i in range(31)]
thin = sound.thin_auto(dense)
check(len(thin) == 2 and thin[0] == dense[0] and thin[-1] == dense[-1], f"a straight ramp thins to 2 points ({len(thin)})")
check(sound.track_auto(Track("audio", "A", automation={"volume": keys}, auto_mode="off"), "volume") is None
      and sound.track_auto(Track("audio", "A", automation={"volume": keys}), "volume") == keys, "Off ignores automation")

# ---------------- the mix
FF = fu.FFMPEG
tone = os.path.join(work, "tone.wav")
r = fu.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*1000*t)':d=3:s=48000", tone])
assert r.returncode == 0
def project(**track):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    for k_, v_ in track.items():
        setattr(a1, k_, v_)
    p.media[tone] = fu.probe(tone)
    p.clips.append(Clip("audio", a1.id, 0.0, 3.0, path=tone))
    return p
def mix(p):
    o = os.path.join(work, f"m{len(os.listdir(work))}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    if r.returncode != 0:
        print(r.stderr.decode("utf-8", "ignore")[-800:])
        return None
    with wave.open(o) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
def rms(a, t0, t1, ch=None):
    seg = a[int(t0 * 48000):int(t1 * 48000)]
    seg = seg if ch is None else seg[:, ch]
    return float(np.sqrt(np.mean(seg ** 2)))
db = lambda x, y: 20 * np.log10(x / y)

plain = mix(project())
hc = mix(project(effects=[sound.new_track_fx("highcut", "x") | {"v": 500}]))
check(db(rms(hc, 0.5, 2.5), rms(plain, 0.5, 2.5)) < -6, f"High Cut 500 Hz turns the 1 kHz tone down "
      f"({db(rms(hc, 0.5, 2.5), rms(plain, 0.5, 2.5)):.1f} dB)")
by = mix(project(effects=[sound.new_track_fx("highcut", "x") | {"v": 500, "on": False}]))
check(abs(db(rms(by, 0.5, 2.5), rms(plain, 0.5, 2.5))) < 0.2, "a bypassed slot changes nothing")
comp = mix(project(effects=[sound.new_track_fx("compressor", "x") | {"v": -30}]))
check(db(rms(comp, 0.5, 2.5), rms(plain, 0.5, 2.5)) < -3, "Compressor squeezes a loud tone")
fxpan = mix(project(effects=[sound.new_track_fx("bass", "x") | {"v": 0}], pan=-1.0, volume=0.5))
check(rms(fxpan, 0.5, 2.5, 1) < 1e-3 and abs(db(rms(fxpan, 0.5, 2.5, 0), rms(plain, 0.5, 2.5, 0)) + 6.02) < 0.5,
      "track volume and pan still apply when the track has effects")
auto = {"volume": [[0.0, 1.0], [1.0, 1.0], [1.01, 0.25], [3.0, 0.25]]}
av = mix(project(automation=auto))
d = db(rms(av, 1.5, 2.5), rms(av, 0.2, 0.8))
check(abs(d + 12.04) < 0.5, f"volume automation follows the keys ({d:.2f} dB, want -12)")
off = mix(project(automation=auto, auto_mode="off"))
check(abs(db(rms(off, 1.5, 2.5), rms(off, 0.2, 0.8))) < 0.2, "mode Off plays the static fader")
ap = mix(project(automation={"pan": [[0.0, -1.0], [1.0, -1.0], [1.2, 1.0], [3.0, 1.0]]}))
check(rms(ap, 0.2, 0.8, 1) < 1e-3 and rms(ap, 0.2, 0.8, 0) > 0.15 and rms(ap, 1.5, 2.5, 0) < 1e-3
      and rms(ap, 1.5, 2.5, 1) > 0.15, "pan automation moves the sound from left to right")

# ---------------- the mixer panel
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
mx = w.mixer
check(mx.ctl is w, "the mixer knows the player")
made = s.place_media(tone, 0.0, None)
s.structure()
pump()
a1 = s.project.tracks_of("audio")[0]
refs = mx._w[a1.id]
check(len(mx._w) == len(s.project.tracks_of("audio")) and refs["mode"].currentData() == "read", "one strip per track, Read")
e = mx.add_fx(a1.id, "highcut")
pump()
a1 = s.project.tracks_of("audio")[0]
slots = [b.text() for b in mx._w[a1.id]["strip"].findChildren(QToolButton) if b.objectName() == "FxSlot"]
check(a1.effects and a1.effects[0]["type"] == "highcut" and slots == ["High Cut"], f"Add effect ({slots})")
check(s.history.labels[-1] == "Track Effect", f"history label ({s.history.labels[-1]})")
mx.set_fx_value(a1.id, e["id"], 99999)
check(s.project.tracks_of("audio")[0].effects[0]["v"] == 20000.0, "value clamped to the range")
for kname in ("bass", "treble", "compressor", "limiter"):
    mx.add_fx(a1.id, kname)
check(mx.add_fx(a1.id, "reverb") is None and len(s.project.tracks_of("audio")[0].effects) == 5, "five slots at most")
pump()
check("add" not in mx._w[s.project.tracks_of("audio")[0].id], "no + Effect button when the rack is full")
fid = s.project.tracks_of("audio")[0].effects[1]["id"]
mx.move_fx(a1.id, fid, -1)
mx.toggle_fx(a1.id, fid)
t_ = s.project.tracks_of("audio")[0]
check(t_.effects[0]["id"] == fid and not t_.effects[0]["on"], "move up and bypass")
mx.remove_fx(a1.id, fid)
check(len(s.project.tracks_of("audio")[0].effects) == 4, "remove")
s.undo()
check(len(s.project.tracks_of("audio")[0].effects) == 5, "undo")
for e_ in list(s.project.tracks_of("audio")[0].effects):
    mx.remove_fx(a1.id, e_["id"])
pump()

# Write: the fader moves while playing become keyframes
def play_pass(t0, t1, step, on_t=None):
    w.playing, w.shuttle = True, 1.0
    t = t0
    while t <= t1 + 1e-9:
        if on_t:
            on_t(round(t, 3))
        s.set_playhead(round(t, 3))
        t += step
    w.stop()
    pump()
mx._w[a1.id]["mode"].setCurrentIndex(mx._w[a1.id]["mode"].findData("write"))
check(s.project.tracks_of("audio")[0].auto_mode == "write", "mode Write")
fader = lambda: mx._w[s.project.tracks_of("audio")[0].id]["fader"]
def ramp(t):
    fader().setValue(int(round(100 - 50 * min(1.0, t / 2))))      # 100 % -> 50 % over 2 s
play_pass(0.0, 2.5, 0.1, ramp)
a1 = s.project.tracks_of("audio")[0]
vk = a1.automation.get("volume", [])
check(len(vk) >= 2 and abs(sound.auto_value(vk, 1.0) - 0.75) < 0.03 and abs(sound.auto_value(vk, 2.4) - 0.5) < 0.02,
      f"Write recorded the fader ({len(vk)} points after thinning)")
check(len(vk) <= 6, "recorded points are thinned")
check(a1.volume == 1.0, "recording does not change the static fader")
check(a1.auto_mode == "touch", "Write switches to Touch after the pass")
check(s.history.labels[-1] == "Track Automation", f"one undo step: {s.history.labels[-1]}")
check(mx._w[a1.id]["auto"].text().startswith("◆ Vol"), "the strip shows it has automation")
# Read: the fader follows
mx._w[a1.id]["mode"].setCurrentIndex(mx._w[a1.id]["mode"].findData("read"))
n_hist = len(s.history.labels)
w.playing = True
s.set_playhead(1.0)
check(abs(fader().value() - 75) <= 2, f"Read: the fader follows the automation ({fader().value()})")
w.stop()
pump()
check(len(s.history.labels) == n_hist, "a Read pass records nothing")
# Touch: only while the fader is held
a1 = s.project.tracks_of("audio")[0]
mx._w[a1.id]["mode"].setCurrentIndex(mx._w[a1.id]["mode"].findData("touch"))
before = [list(x) for x in a1.automation["volume"]]
def touch(t):
    if abs(t - 0.5) < 1e-6:
        fader().sliderPressed.emit()
    if 0.5 <= t <= 1.0:
        fader().setValue(20)
    if abs(t - 1.0) < 1e-6:
        fader().sliderReleased.emit()
play_pass(0.0, 2.0, 0.1, touch)
vk = s.project.tracks_of("audio")[0].automation["volume"]
check(abs(sound.auto_value(vk, 0.7) - 0.2) < 0.01, "Touch wrote while held")
check(abs(sound.auto_value(vk, 0.3) - sound.auto_value(before, 0.3)) < 0.03
      and abs(sound.auto_value(vk, 2.0) - sound.auto_value(before, 2.0)) < 0.03, "and kept the rest")
# Latch: keeps writing after release until playback stops
mx._w[a1.id]["mode"].setCurrentIndex(mx._w[a1.id]["mode"].findData("latch"))
def latch(t):
    if abs(t - 0.5) < 1e-6:
        fader().sliderPressed.emit()
        fader().setValue(150)
        fader().sliderReleased.emit()
play_pass(0.0, 2.0, 0.1, latch)
vk = s.project.tracks_of("audio")[0].automation["volume"]
check(abs(sound.auto_value(vk, 1.9) - 1.5) < 0.01 and abs(sound.auto_value(vk, 0.3) - sound.auto_value(before, 0.3)) < 0.03,
      "Latch holds the last value until the end of the pass")
# Pan automation with Write
mx._w[a1.id]["mode"].setCurrentIndex(mx._w[a1.id]["mode"].findData("write"))
dial = lambda: mx._w[s.project.tracks_of("audio")[0].id]["dial"]
play_pass(0.0, 1.0, 0.1, lambda t: dial().setValue(-100 if t < 0.5 else 100))
pk = s.project.tracks_of("audio")[0].automation.get("pan", [])
check(pk and sound.auto_value(pk, 0.2) == -1.0 and sound.auto_value(pk, 0.9) == 1.0, "pan automation recorded")
mix_now = mix(s.project)
check(mix_now is not None and rms(mix_now, 0.1, 0.35, 1) < 0.01 and rms(mix_now, 0.7, 0.95, 0) < 0.01,
      "the recorded automation is in the mix")
# not playing: the fader sets the static level as before
w.playing = False
fader().setValue(80)
check(abs(s.project.tracks_of("audio")[0].volume - 0.8) < 1e-6, "stopped: the fader sets the track level")
# save / load, clear
p_save = os.path.join(work, "l4.acut")
s.project.save(p_save)
lt = Project.load(p_save).tracks_of("audio")[0]
cur = s.project.tracks_of("audio")[0]
check(lt.automation == cur.automation and lt.auto_mode == cur.auto_mode, "automation saved / loaded")
mx.clear_auto(cur.id, "pan")
check("pan" not in s.project.tracks_of("audio")[0].automation, "Clear Pan Automation")
s.undo()
check("pan" in s.project.tracks_of("audio")[0].automation, "undo clear")
mx.add_fx(a1.id, "reverb")
pump(40)
dk = w.docks["mixer"]
dk.setFloating(True)
dk.resize(560, 520)
dk.show()
pump(40)
dk.grab().save(os.path.join(out, "l4_mixer.png"))

print("FAILS:", len(fails))
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
