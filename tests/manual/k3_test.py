"""Essential Sound: Reduce Rumble, Reduce Reverb, Dynamics (Auto Gate, Compressor, Limiter), new presets,
panel; Source Monitor audio stream picker. argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "k3")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "k3_settings.ini")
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

# ---------------- filter strings / presets
c = Clip("audio", "t", 0, 1, role="dialogue")
check(sound.clip_filters(c)[0] == "highpass=f=80", "default low cut unchanged")
c.rumble = 1.0
f = sound.clip_filters(c)
check(f[:2] == ["highpass=f=150", "highpass=f=150"], "Reduce Rumble: steeper, higher low cut")
c.rumble, c.dyn_limit = 0.0, -3.0
check(any(x.startswith("alimiter=limit=0.7079") for x in sound.clip_filters(c)), "Limiter -3 dB")
check(sound.apply_preset(c, "Broadcast Voice") and c.dyn_comp == 0.5 and c.dyn_limit == -1.0 and c.rumble == 0.4,
      "Broadcast Voice preset")
check(sound.current_preset(c) == "Broadcast Voice", "recognised")
sound.apply_preset(c, "Podcast Voice")
check(c.dyn_comp == 0.0 and c.dyn_limit == 0.0 and c.rumble == 0.0, "another preset resets the new fields")
m = Clip("audio", "t", 0, 1, role="music", rumble=1.0, dyn_comp=1.0)
check(not any(x.startswith(("highpass", "acompressor")) for x in sound.clip_filters(m)),
      "rumble / dynamics are Dialogue only")

# ---------------- measured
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
def rms_db(a):
    return 20 * np.log10(np.sqrt(np.mean(a * a)) + 1e-9)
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

low = gen("low.wav", "0.3*sin(2*PI*100*t)+0.3*sin(2*PI*1000*t)", 2)
a0, sr = mix_one(low, role="dialogue")
a1, _ = mix_one(low, role="dialogue", rumble=1.0)
d100 = band(a0, sr, 100) - band(a1, sr, 100)
d1k = abs(band(a0, sr, 1000) - band(a1, sr, 1000))
check(d100 > 8, f"Reduce Rumble cuts 100 Hz ({d100:.1f} dB)")
check(d1k < 1.0, f"and leaves 1 kHz ({d1k:.2f} dB)")

# speech-like bursts with a quiet tail (room echo / noise between words)
tail = gen("tail.wav", "if(lt(mod(t,0.5),0.25),0.5*sin(2*PI*600*t),0.02*sin(2*PI*600*t))", 2)
t0, sr = mix_one(tail, role="dialogue", denoise=0.0)
tg, _ = mix_one(tail, role="dialogue", denoise=0.0, dyn_gate=0.8)
tr, _ = mix_one(tail, role="dialogue", denoise=0.0, dereverb=1.0)
def quiet_part(a):     # the "between words" halves, away from the edges
    n = len(a)
    idx = [i for i in range(n) if 0.40 < ((i / sr) % 0.5) < 0.48 and i / sr > 0.5]
    return a[idx]
def loud_part(a):
    idx = [i for i in range(len(a)) if 0.08 < ((i / sr) % 0.5) < 0.2 and i / sr > 0.5]
    return a[idx]
gq = rms_db(quiet_part(t0)) - rms_db(quiet_part(tg))
gl = abs(rms_db(loud_part(t0)) - rms_db(loud_part(tg)))
check(gq > 15 and gl < 1.5, f"Auto Gate silences the gaps ({gq:.1f} dB) and keeps the words ({gl:.2f} dB)")
rq = rms_db(quiet_part(t0)) - rms_db(quiet_part(tr))
rl = abs(rms_db(loud_part(t0)) - rms_db(loud_part(tr)))
check(rq > 6 and rl < 1.5, f"Reduce Reverb lowers the tails ({rq:.1f} dB, words {rl:.2f} dB)")

dyn = gen("dyn.wav", "if(lt(t,1),0.05,0.6)*sin(2*PI*440*t)", 2)
d0, sr = mix_one(dyn, role="dialogue", denoise=0.0)
dc, _ = mix_one(dyn, role="dialogue", denoise=0.0, dyn_comp=1.0)
span0 = rms_db(d0[int(1.3 * sr):int(1.9 * sr)]) - rms_db(d0[int(0.3 * sr):int(0.9 * sr)])
spanc = rms_db(dc[int(1.3 * sr):int(1.9 * sr)]) - rms_db(dc[int(0.3 * sr):int(0.9 * sr)])
check(spanc < span0 - 5, f"Compressor narrows the loud/soft gap ({span0:.1f} -> {spanc:.1f} dB)")
dl, _ = mix_one(dyn, role="dialogue", denoise=0.0, dyn_limit=-6.0)
pk = 20 * np.log10(np.abs(dl[int(1.2 * sr):]).max() + 1e-9)
check(pk < -5.0, f"Limiter -6 dB keeps peaks under the ceiling ({pk:.1f} dBFS)")

# ---------------- panel
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
a1t = s.project.tracks_of("audio")[0]
info = fu.probe(dyn)
s.project.media[dyn] = info
clip = Clip("audio", a1t.id, 0.0, info.duration, path=dyn, role="dialogue")
s.project.clips.append(clip)
s.structure()
s.select([clip.id])
es = w.essential_sound if hasattr(w, "essential_sound") else None
if es is None:
    from editor.panels.audio_panels import EssentialSound
    es = next(x for x in w.findChildren(EssentialSound))
dock = next(d for d in w.docks.values() if d.widget() is es or es.isAncestorOf(d.widget()) or d.isAncestorOf(es))
dock.setFloating(True)
dock.show()
pump()
es.load()
pump()
check(es.rumble.isVisibleTo(es) and es.dyn_gate.isVisibleTo(es) and es.dyn_limit.isVisibleTo(es),
      "Dialogue shows Reduce Rumble / Dynamics")
n = len(s.history.labels)
es.rumble.setValue(40)
es.dyn_limit.setCurrentIndex(es.dyn_limit.findData(-3.0))
s.commit()
pump(40)
c = s.project.clip(clip.id)
check(abs(c.rumble - 0.4) < 1e-6 and c.dyn_limit == -3.0, "sliders / limiter set the clip")
check(s.history.labels[-1] == "Essential Sound", f"labelled ({s.history.labels[-1]})")
check(es.preset.currentText() == "(Custom)", "custom preset shown")
es._set_preset("Broadcast Voice")
pump()
check(es.dyn_comp.value() == 50 and es.dyn_limit.currentData() == -1.0 and es.rumble.value() == 40,
      "preset updates the controls")
dock.grab().save(os.path.join(out, "k3_sound.png"))
s.undo()
pump()
check(s.project.clip(clip.id).dyn_comp == 0.0, "undo")
# paste attributes carries the new fields
c = s.project.clip(clip.id)
c.dereverb = 0.7
other = Clip("audio", a1t.id, 3.0, 1.0, path=dyn)
s.project.clips.append(other)
s.structure()
s.select([clip.id])
s.copy_selection()
s.select([other.id])
s.paste_attributes()
check(s.project.clip(other.id).dereverb == 0.7, "Paste Attributes copies Reduce Reverb")
p2 = Project.from_dict(s.project.to_dict())
check(p2.clip(clip.id).dereverb == 0.7 and p2.clip(clip.id).dyn_limit == -3.0, "save / load")

# Paste Attributes must not read default audio fields from a linked
# video clip or silently reset the picture when audio was clicked.
from editor.model import new_id
tr = s.project.tracks_of("video")[-1]
c.link_id, other.link_id = new_id(), new_id()
sample = os.path.join(scratch, "sample.mp4")
va = Clip("video", tr.id, 0., 1., path=sample, link_id=c.link_id, opacity=.72)
vb = Clip("video", tr.id, 3., 1., path=sample, link_id=other.link_id, opacity=.89)
s.project.clips.extend([va, vb])
c.volume, c.pan, other.volume, other.pan = .33, .2, .82, -.5
other.toggle_animation("volume", 3.)
other.set_value("volume", 3.4, .42)
s.structure()
for primary in (va, c):
    s.select([primary.id], linked=True)
    s.copy_selection()
    s.select([vb.id], linked=True)
    s.paste_attributes()
    def pair():
        audio = s.project.clip(other.id)
        return (s.project.clip(vb.id).opacity, audio.volume, audio.pan, "volume" in audio.keyframes)
    check(pair()==(.72,.33,.2,False), "linked paste by kind")
    s.undo()
    check(pair()==(.89,.82,-.5,True), "restore linked automation")
    s.redo()
    check(pair()==(.72,.33,.2,False), "redo linked paste")
    s.undo()

# ---------------- Source Monitor stream picker
multi = os.path.join(out, "multi_audio.mp4")
if not os.path.exists(multi):
    fu.run([fu.FFMPEG, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=6,volume=-30dB",
            "-f", "lavfi", "-i", "aevalsrc='if(gt(t,3),sin(2*PI*500*t),0)':d=6",
            "-map", "0", "-map", "1", "-map", "2", "-map", "3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", multi], check=True)
src = w.source
src.load(fu.probe(multi))
pump(40)
check(src.stream.isVisibleTo(src) and src.stream.count() == 3, "stream picker for a 3-stream file")
src.stream.setCurrentIndex(2)
pump(40)
check(src.audio_stream == 2, "picked stream 3")
tracks = src.player.audioTracks()
check(len(tracks) < 3 or src.player.activeAudioTrack() == 2,
      f"player plays that stream ({len(tracks)} tracks, active {src.player.activeAudioTrack()})")
src.load(fu.probe(dyn))
pump()
check(not src.stream.isVisibleTo(src) and src.audio_stream == 0, "hidden for single-stream media")

w.s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
