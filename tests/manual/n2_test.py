"""Track buses: a track with an effect rack / automation sums its clips first, then runs the rack, fader
and panner once (a limiter holds the SUM of overlapping clips); clip pan then track pan in series on
every path, same as the live mix; ducking still works with a rack on the music track. argv: app_dir scratch_dir"""
import os, sys, time, wave
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "n2_settings.ini")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from editor import ffmpeg_utils as fu, sound
from editor.livemix import LiveMix, SR
from editor.model import Clip, Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
work = os.path.join(out, f"n2_{os.getpid()}")
os.makedirs(work)
def gen(name, expr, d=4):
    p = os.path.join(work, name)
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}|{expr}':d={d}:s=48000", p])
    return p
tone = gen("tone.wav", "0.6*sin(2*PI*300*t)")
music = gen("music.wav", "0.3*sin(2*PI*200*t)", 6)
voice = gen("voice.wav", "0.3*sin(2*PI*1000*t)", 2)
def mix(p):
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    assert r.returncode == 0, r.stderr.decode("utf-8", "ignore")[-800:]
    with wave.open(o) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
pk = lambda a, t0, t1, ch=0: float(np.abs(a[int(t0 * SR):int(t1 * SR), ch]).max())
rms = lambda a, t0, t1, ch=0: float(np.sqrt(np.mean(a[int(t0 * SR):int(t1 * SR), ch] ** 2)))

# --- 1. limiter on the sum
p = Project()
a1 = p.tracks_of("audio")[0]
p.media[tone] = fu.probe(tone)
p.clips += [Clip("audio", a1.id, 0.0, 3.0, path=tone), Clip("audio", a1.id, 1.0, 3.0, path=tone)]
plain = mix(p)
check(pk(plain, 1.3, 2.7) > 0.95, f"without a rack the overlap adds up ({pk(plain, 1.3, 2.7):.2f})")
a1.effects = [sound.new_track_fx("limiter", "L1")]
a1.effects[0]["v"] = -6.0
lim = mix(p)
check(pk(lim, 1.3, 2.7) < 0.56, f"limiter holds the sum of both clips ({pk(lim, 1.3, 2.7):.2f}, ceiling 0.50)")
check(pk(lim, 0.3, 0.9) < 0.56 and pk(lim, 0.3, 0.9) > 0.4, "one clip alone: limited too")

# --- 2. pan in series, bus or not, = live mix
def pan_proj(fx):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    p.media[tone] = fu.probe(tone)
    p.clips.append(Clip("audio", a1.id, 0.0, 3.0, path=tone, pan=0.5, volume=0.5))
    a1.pan = 0.5
    if fx:
        a1.effects = [sound.new_track_fx("bass", "B1")]
        a1.effects[0]["v"] = 0.0
    return p
for fx in (False, True):
    p = pan_proj(fx)
    a = mix(p)
    l, r = rms(a, 0.5, 2.5, 0), rms(a, 0.5, 2.5, 1)
    check(abs(l / r - 0.25) < 0.02, f"{'bus' if fx else 'no rack'}: clip pan 0.5 then track pan 0.5 -> L/R 0.25 ({l / r:.3f})")
    lm = LiveMix(work)
    made = lm.render(Project.from_dict(p.to_dict()), lm.missing(p))
    lm.install(p, made)
    live = lm.mix(p, 0, 3 * SR)
    e = float(np.sqrt(np.mean((live[:len(a)] - a[:len(live)]) ** 2)) / np.sqrt(np.mean(a ** 2)))
    check(e < 0.01, f"{'bus' if fx else 'no rack'}: live mix = export ({e:.4f})")

# --- 3. ducking with a rack on the music track
p = Project()
a1, a2 = p.tracks_of("audio")[:2]
for f in (music, voice):
    p.media[f] = fu.probe(f)
p.clips += [Clip("audio", a1.id, 2.0, 2.0, path=voice, role="dialogue"),
            Clip("audio", a2.id, 0.0, 6.0, path=music, role="music", duck=True, duck_amount=0.8)]
a2.effects = [sound.new_track_fx("bass", "B2")]
a = mix(p)
def band(a, t0, t1, f0):
    x = a[int(t0 * SR):int(t1 * SR), 0]
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    fr = np.fft.rfftfreq(len(x), 1 / SR)
    return 20 * np.log10(sp[(fr > f0 - 20) & (fr < f0 + 20)].max() + 1e-9)
drop = band(a, 0.5, 1.5, 200) - band(a, 2.8, 3.8, 200)
check(drop > 4, f"music (with a rack) still ducks under dialogue ({drop:.1f} dB)")

print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
