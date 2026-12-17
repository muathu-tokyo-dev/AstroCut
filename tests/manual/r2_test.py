"""Audit fixes, group 2: the full audio mix (export, pre-mixed preview, stems) lays clips on lanes (concat with
exact silences) instead of delaying every clip, so it grows with the sequence length, not clips × length;
clips land on the exact sample; and a mix with hundreds of files no longer overflows the Windows command line
(the sources move into the filter script as amovie, with the same sound).
argv: app_dir scratch_dir"""
import os, sys, time, wave, shutil, subprocess
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "r2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project, Track

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
work = os.path.join(out, f"r2_{os.getpid()}")
os.makedirs(work)
tone = os.path.join(work, "tone.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
        "aevalsrc='0.5*sin(2*PI*1000*t)|0.5*sin(2*PI*1000*t)':d=4:s=48000", tone])
odd_dir = os.path.join(work, "Thư mục it's [x], y;z")
os.makedirs(odd_dir)
odd = os.path.join(odd_dir, "clip it's ök.mp4")
shutil.copy(os.path.join(scratch, "sample.mp4"), odd)
sample = os.path.join(scratch, "sample.mp4")

def read(path):
    with wave.open(path) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
def mix(p, sources="auto", tag="m"):
    o = os.path.join(work, f"{tag}{time.time_ns()}.wav")
    cmd = fu.build_audio_mix_command(p, o, work, sources=sources)
    r = fu.run(cmd)
    assert r.returncode == 0, r.stderr[-800:]
    return read(o), cmd
def script_of(cmd):
    for k in ("-/filter_complex", "-filter_complex_script"):
        if k in cmd:
            return open(cmd[cmd.index(k) + 1], encoding="utf-8").read()
    return ""
def add(p, track, start, dur, path=tone, in_point=0.0, **kw):
    c = Clip("audio", track.id, start, dur, path=path, in_point=in_point)
    for k, v in kw.items():
        setattr(c, k, v)
    p.clips.append(c)
    return c

# ---------------------------------------------------------------- clips on the exact sample
p = Project()
a1, a2 = p.tracks_of("audio")[:2]
p.media[tone] = fu.probe(tone)
starts = [0.5, 1.237, 2.9, 4.001]
for k, s in enumerate(starts):
    add(p, a1, s, 0.3, in_point=0.1 * k)            # in points on whole milliseconds: each burst starts at phase 0
add(p, a1, 1.4, 0.3)                                 # overlaps the 1.237 one on the same track: a second lane
a, cmd = mix(p)
sc = script_of(cmd)
for s in starts:
    i0 = int(round(s * 48000))
    seg = np.abs(a[i0 - 50:i0 + 50, 0])
    on = i0 - 50 + int(np.argmax(seg > 0.02))
    check(abs(on - i0) <= 2, f"clip at {s} s starts on sample {i0} (got {on})")
rms = lambda x0, x1: float(np.sqrt(np.mean(a[int(x0 * 48000):int(x1 * 48000), 0] ** 2)))
check(abs(rms(0.55, 0.75) - 0.354) < 0.01, f"level of a clip alone ({rms(0.55, 0.75):.3f})")
check(rms(0.82, 1.2) < 1e-3 and rms(3.22, 3.98) < 1e-3, "silence between clips")
check(rms(1.42, 1.52) > 0.45, f"overlapping clips on one track add up ({rms(1.42, 1.52):.3f})")
check(len(a) == int(round(4.301 * 48000)), f"length = sequence ({len(a)} samples)")
check("adelay" not in sc and "concat=" in sc, "lanes (concat), no per-clip delay")

# ---------------------------------------------------------------- one lane however many clips
p = Project()
a1 = p.tracks_of("audio")[0]
p.media[tone] = fu.probe(tone)
for k in range(200):
    add(p, a1, k * 0.5, 0.25)
cmd = fu.build_audio_mix_command(p, os.path.join(work, "x.wav"), work)
sc = script_of(cmd)
check(sc.count("concat=") == 1 and sc.count("amix=") <= 1, f"200 clips on a track: one lane "
      f"({sc.count('concat=')} concat, {sc.count('amix=')} amix)")
t0 = time.perf_counter()
a, _ = mix(p)
dt = time.perf_counter() - t0
check(abs(rms(50.05, 50.2) - 0.354) < 0.01 and rms(50.3, 50.45) < 1e-3, f"the 101st clip in place ({dt:.1f} s)")

# ---------------------------------------------------------------- amovie sources = the same sound
p = Project()
p.tracks.append(Track("audio", "A3"))
a1, a2, a3 = p.tracks_of("audio")[:3]
for f in (tone, sample, odd):
    p.media[f] = fu.probe(f)
add(p, a1, 0.2, 2.0, path=sample, in_point=1.0, role="dialogue")
add(p, a1, 2.5, 1.5, path=odd, in_point=3.25, audio_fade_in=0.3)
add(p, a2, 0.0, 4.0, path=tone, role="music", duck=True, duck_amount=0.6)
add(p, a3, 1.0, 1.0, path=sample, in_point=0.5, volume=0.5)         # same file again: opened once + split
c = add(p, a3, 2.2, 1.5, path=tone, in_point=0.7)
c.keyframes["volume"] = [[0.0, 1.0], [1.5, 0.2]]
a3.automation = {"volume": [[0.0, 1.0], [4.0, 0.5]]}
a3.auto_mode = "read"
x, cx = mix(p, "inputs")
y, cy = mix(p, "movie")
check("amovie" in script_of(cy) and "amovie" not in script_of(cx), "the two source modes")
check(len(x) == len(y) and float(np.abs(x - y).max()) < 2e-3,
      f"files in the filter script sound the same (max diff {float(np.abs(x - y).max()) if len(x) == len(y) else 'len'})")
check(float(np.sqrt(np.mean(y ** 2))) > 0.05, "…and are not silent")

# ---------------------------------------------------------------- hundreds of files: no command-line overflow
p = Project()
a1 = p.tracks_of("audio")[0]
links = os.path.join(work, "many_files_with_quite_long_names_like_real_footage_folders")
os.makedirs(links)
for k in range(400):
    f = os.path.join(links, f"camera_A_take_{k:04d}_some_long_descriptive_name.wav")
    os.link(tone, f)
    p.media[f] = p.media.get(tone) or fu.probe(tone)
    add(p, a1, k * 0.1, 0.05, path=f)
cmd = fu.build_audio_mix_command(p, os.path.join(work, "big.wav"), work)
n_in = len(subprocess.list2cmdline(fu.build_audio_mix_command(p, os.path.join(work, "big.wav"), work,
                                                              sources="inputs")))
n = len(subprocess.list2cmdline(cmd))
check(n_in > 32767 and n < fu.CMDLINE_MAX, f"400 files: {n_in} characters as inputs -> {n} (limit 32767)")
r = fu.run(cmd)
check(r.returncode == 0, f"and it mixes ({r.stderr[-200:]!r})")
if r.returncode == 0:
    a = read(os.path.join(work, "big.wav"))
    check(abs(rms(39.91, 39.94) - 0.354) < 0.02 and rms(39.86, 39.89) < 1e-3,
          f"the last file in place ({rms(39.91, 39.94):.3f}, gap before {rms(39.86, 39.89):.4f})")

shutil.rmtree(work, ignore_errors=True)
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
