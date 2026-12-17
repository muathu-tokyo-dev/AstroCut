"""Export follows eased volume keyframes (Bezier / Ease In / Ease Out / graph handles), not straight lines:
the mixed level matches Clip.value at many points. argv: app_dir scratch_dir"""
import os, sys, time, wave
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "n1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
work = os.path.join(out, f"n1_{os.getpid()}")
os.makedirs(work)
tone = os.path.join(work, "tone.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.5*sin(2*PI*500*t)|0.5*sin(2*PI*500*t)':d=4:s=48000", tone])

def env(keys, start=0.0):
    p = Project()
    a1 = p.tracks_of("audio")[0]
    p.media[tone] = fu.probe(tone)
    c = Clip("audio", a1.id, start, 4.0, path=tone)
    c.keyframes["volume"] = keys
    p.clips.append(c)
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    assert r.returncode == 0, r.stderr[-500:]
    with wave.open(o) as f:
        a = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2)[:, 0] / 32768
    return a, c
def worst(keys, start=0.0):
    a, c = env(keys, start)
    err = 0.0
    for t in np.arange(0.2, 3.8, 0.1):
        if any(abs(t - k[0]) < 0.06 for k in keys):
            continue                    # a 10 ms window across a Hold step measures both sides
        i = int((start + t) * 48000)
        got = np.sqrt(2 * np.mean(a[i - 240:i + 240] ** 2)) / 0.5        # window of 10 ms
        want = c.value("volume", c.start + t)
        err = max(err, abs(got - want))
    return err

for name, k0 in (("Bezier", [0.0, 1.0]), ("Ease In", [0.0, 1.0, "ease_in"]), ("Ease Out", [0.0, 1.0, "ease_out"]),
                 ("Linear", [0.0, 1.0, "linear"])):
    e = worst([k0, [3.0, 0.1]])      # the 2nd key is Bezier: the segment eases into it (like Premiere)
    check(e < 0.03, f"{name}: export level follows the curve (worst error {e:.3f})")
e = worst([[0.0, 1.0, "hold"], [2.0, 0.2]])
check(e < 0.03, f"Hold stays a step ({e:.3f})")
e = worst([[0.5, 0.2], [1.5, 1.0], [3.0, 0.3]], start=1.0)
check(e < 0.03, f"several eased keys, clip not at 0 ({e:.3f})")

check(fu._dense_keys([[0.0, 1.0, "linear"], [3.0, 0.1, "linear"]]) == [[0.0, 1.0], [3.0, 0.1]], "linear keys unchanged")
e = worst([[0.0, 1.0, "linear"], [3.0, 0.1, "linear"]])
check(e < 0.03, f"Linear on both ends: a straight line ({e:.3f})")
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
