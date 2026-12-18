"""Audio transitions (roadmap batch E): Constant Power / Constant Gain / Exponential Fade measured in the real
mix — fades at a clip end (curve values at 25 / 50 / 75 %), true crossfades on a cut (both clips heard
across the cut using their media past the edit points, gains complementary: power A²+B² = 1, gain A+B = 1),
window sliding when one side has little media, old projects (untyped fades) unchanged, applying from the
Effects panel / Default Audio Transition sets both clips, Effect Controls curve menu, live-mix stem, the
transition adapter (list / update / remove, ids, alignment), save / open. argv: app_dir scratch_dir"""
import os, sys, math
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "e1_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import time, wave
import numpy as np
from PyQt6.QtWidgets import QApplication, QComboBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, fx_registry as reg, livemix, transitions as trs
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
work = os.path.join(out, f"e1_{os.getpid()}")
os.makedirs(work, exist_ok=True)
def gen(name, expr, d):
    path = os.path.join(work, name)
    r = fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':d={d}:s={SR}", path])
    assert r.returncode == 0, r.stderr
    return path
dc = gen("dc.wav", "0.5", 8)            # a constant level: the gain curve can be read sample by sample
silent = gen("silent.wav", "0", 8)

def project(a_path, b_path, a_in=2.0, b_in=2.0, fo=0.0, fi=0.0, to="", ti=""):
    """Clip A (seq 0..3) then clip B (seq 3..6) on A1, from 8 s files starting at a_in / b_in."""
    p = Project()
    a1 = p.tracks_of("audio")[0]
    for path in {a_path, b_path}:
        p.media[path] = fu.probe(path)
    a = Clip("audio", a1.id, 0.0, 3.0, path=a_path, in_point=a_in, audio_fade_out=fo, audio_fade_out_type=to)
    b = Clip("audio", a1.id, 3.0, 3.0, path=b_path, in_point=b_in, audio_fade_in=fi, audio_fade_in_type=ti)
    p.clips += [a, b]
    return p

def mix(p):
    o = os.path.join(work, f"m{time.time_ns()}.wav")
    r = fu.run(fu.build_audio_mix_command(p, o, work))
    if r.returncode:
        print(r.stderr.decode("utf-8", "ignore")[-1500:])
        return None
    with wave.open(o) as fh:
        return np.frombuffer(fh.readframes(fh.getnframes()), np.int16).astype(np.float32).reshape(-1, 2)[:, 0] / 32768 / REF

def at(a, t):
    i = int(round(t * SR))
    return float(np.mean(a[i - 24:i + 24]))           # 1 ms average (the exp fade steps every 10 ms)

REF = 1.0
REF = float(np.mean(mix(project(dc, silent))[SR // 2:SR]))     # a mono file comes out at −3 dB per channel
print("dry level", REF)
POWER = lambda p: math.sin(math.pi / 2 * p)
GAIN = lambda p: p
EXP = lambda p: (10 ** (3 * (p - 1)) - 0.001) / 0.999

# ---------------- registry
names = {e.id: e.name for e in reg.BUILTINS if e.kind == "audio_transition"}
check(names == {"afade": "Constant Power", "atrans:gain": "Constant Gain", "atrans:exp": "Exponential Fade"},
      "Audio Transitions: Constant Power, Constant Gain, Exponential Fade")

# ---------------- fades at a clip end (no neighbour): the curve inside the clip
for curve, fn in (("power", POWER), ("gain", GAIN), ("exp", EXP)):
    p = project(dc, silent, fo=0.0, fi=0.0)
    p.clips[0].audio_fade_in, p.clips[0].audio_fade_in_type = 1.0, curve
    a = mix(p)
    vals = [at(a, q) for q in (0.25, 0.5, 0.75)]
    want = [fn(q) for q in (0.25, 0.5, 0.75)]
    check(all(abs(v - w) < 0.012 for v, w in zip(vals, want)),
          f"{curve} fade-in at 25/50/75 %: {[round(v, 3) for v in vals]} (want {[round(w, 3) for w in want]})")
check(abs(at(a, 1.5) - 1.0) < 0.01 and abs(at(a, 0.01)) < 0.02, "fade starts silent and ends at full level")

# ---------------- crossfade on a cut: both sides, centred, using the media past the edit points
def gains(curve, **kw):
    ga = mix(project(dc, silent, fo=1.0, fi=1.0, to=curve, ti=curve, **kw))
    gb = mix(project(silent, dc, fo=1.0, fi=1.0, to=curve, ti=curve, **kw))
    return ga, gb
for curve, fn in (("power", POWER), ("gain", GAIN), ("exp", EXP)):
    ga, gb = gains(curve)
    ts = (2.625, 2.75, 3.0, 3.25, 3.375)
    va, vb = [at(ga, t) for t in ts], [at(gb, t) for t in ts]
    wa = [fn(1 - (t - 2.5)) for t in ts]
    wb = [fn(t - 2.5) for t in ts]
    check(all(abs(x - y) < 0.012 for x, y in zip(va + vb, wa + wb)),
          f"{curve} crossfade 2.5–3.5 s: out {[round(x, 3) for x in va]}, in {[round(x, 3) for x in vb]}")
    check(at(ga, 3.3) > 0.05 or curve == "exp", f"{curve}: clip A is heard after the cut (its handle)")
    check(abs(at(ga, 2.4) - 1.0) < 0.01 and abs(at(gb, 3.6) - 1.0) < 0.01 and abs(at(ga, 3.6)) < 0.01
          and abs(at(gb, 2.4)) < 0.01, f"{curve}: full level outside the window, silent past it")
    if curve == "power":
        e = [at(ga, t) ** 2 + at(gb, t) ** 2 for t in np.linspace(2.55, 3.45, 10)]
        check(max(abs(x - 1) for x in e) < 0.03, f"Constant Power: A² + B² = 1 across the crossfade ({min(e):.3f}..{max(e):.3f})")
        mid = at(ga, 3.0)
        check(abs(mid - 0.7071) < 0.01, f"Constant Power: 0.707 (−3 dB) at the cut ({mid:.4f})")
    if curve == "gain":
        s_ = [at(ga, t) + at(gb, t) for t in np.linspace(2.55, 3.45, 10)]
        check(max(abs(x - 1) for x in s_) < 0.02, "Constant Gain: A + B = 1 across the crossfade")

# little media before B (0.2 s) but plenty after A: the window slides right, still complementary
ga, gb = gains("power", b_in=0.2)
check(abs(at(gb, 2.75)) < 0.01 and abs(at(gb, 2.9) - POWER(0.1)) < 0.015 and abs(at(gb, 3.3) - POWER(0.5)) < 0.015
      and abs(at(ga, 3.3) - POWER(0.5)) < 0.015,
      f"short media before B: window 2.8–3.8 s ({at(ga, 3.3):.3f}, {at(gb, 3.3):.3f} at 3.3 s)")
# no media on either side: each fade stays inside its own clip
ga, gb = gains("power", a_in=5.0, b_in=0.0)
check(abs(at(ga, 2.5) - POWER(0.5)) < 0.015 and abs(at(ga, 3.1)) < 0.01 and abs(at(gb, 3.5) - POWER(0.5)) < 0.015,
      "no media past the edit points: fades inside the clips")

# ---------------- old projects: untyped fades unchanged (same filter text, no extension, linear)
p = project(dc, silent, fo=1.0, fi=1.0)
cmd = " ".join(fu.build_audio_mix_command(p, os.path.join(work, "old.wav"), work))
plan = fu.audio_fade_plan(p, p.clips)
pa, pb = plan[id(p.clips[0])], plan[id(p.clips[1])]
check(fu._fade_filters("out", pa["fout"][0], pa["fout"][1], pa["fout"][2]) == ["afade=t=out:st=2:d=1"]
      and fu._fade_filters("in", pb["fin"][0] - 3.0, pb["fin"][1], pb["fin"][2]) == ["afade=t=in:st=0:d=1"],
      "untyped fades: the old afade filters (same text as before)")
check(all(v["pre"] == 0 and v["post"] == 0 for v in plan.values()), "untyped fades: no crossfade, no extension")
ga = mix(p)
check(abs(at(ga, 2.5) - 0.5) < 0.012 and abs(at(ga, 3.1)) < 0.01, "untyped fade-out: linear inside clip A")
d0 = Project.from_dict({"tracks": [{"id": "a1", "kind": "audio", "name": "A1"}],
                        "clips": [{"id": "x", "kind": "audio", "track_id": "a1", "start": 0, "duration": 2,
                                   "audio_fade_in": 0.5}]})
check(d0.clip("x").audio_fade_in_type == "" and "audio_fade_in_type" in d0.to_dict()["sequences"][0]["clips"][0],
      "old project opens with untyped fades")

# ---------------- adapter
p = project(dc, dc, fo=1.0, fi=1.0, to="power", ti="power")
lst = trs.list_transitions(p)
check(len(lst) == 1 and lst[0].id == f"a:{p.clips[1].id}:in" and lst[0].left == p.clips[0].id
      and lst[0].right == p.clips[1].id and (lst[0].start, lst[0].end) == (2.5, 3.5) and lst[0].align == "center"
      and lst[0].name == "Constant Power" and lst[0].version == 1, "adapter: one crossfade object for both clips")
check(trs.update(p, lst[0].id, type="exp", duration=0.6) and p.clips[0].audio_fade_out == 0.6
      and p.clips[1].audio_fade_in == 0.6 and p.clips[0].audio_fade_out_type == "exp", "adapter: update writes both clips")
check(not trs.update(p, lst[0].id, type="nope") and not trs.update(p, "a:zz:in", duration=1), "adapter: bad values refused")
vt = p.tracks_of("video")[0]
va_, vb_ = Clip("color", vt.id, 0.0, 3.0), Clip("color", vt.id, 3.0, 3.0, trans_in={"type": "push", "dur": 1.0, "before": 0.0})
p.clips += [va_, vb_]
vtr = trs.get(p, f"v:{vb_.id}:in")
check(vtr is not None and vtr.kind == "video" and (vtr.start, vtr.end) == (3.0, 4.0) and vtr.align == "start"
      and vtr.left == va_.id, "adapter: video transition (start at cut)")
check(trs.update(p, vtr.id, align="center") and vb_.trans_in["before"] == 0.5 and trs.get(p, vtr.id).start == 2.5,
      "adapter: alignment written back to before")
check(trs.remove(p, lst[0].id) and p.clips[0].audio_fade_out == 0 and p.clips[1].audio_fade_in_type == "",
      "adapter: remove clears both sides")
check(len([t for t in trs.list_transitions(p) if t.kind == "audio"]) == 0, "adapter: nothing left on audio")

# ---------------- in the app
from editor.mainwindow import MainWindow
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
pr().media[dc] = fu.probe(dc)
a1 = pr().tracks_of("audio")[0]
A = Clip("audio", a1.id, 0.0, 3.0, path=dc, in_point=2.0)
B = Clip("audio", a1.id, 3.0, 3.0, path=dc, in_point=2.0)
pr().clips += [A, B]
s.structure()
s.select([B.id])
s.set_playhead(3.1)
w.apply_effect("atrans:exp")
pump()
a_, b_ = pr().clip(A.id), pr().clip(B.id)
check(b_.audio_fade_in == 1.0 and b_.audio_fade_in_type == "exp" and a_.audio_fade_out == 1.0
      and a_.audio_fade_out_type == "exp", "Effects panel item on the incoming clip: crossfade on both clips")
s.undo()
pump()
check(pr().clip(A.id).audio_fade_out == 0 and pr().clip(B.id).audio_fade_in == 0, "one undo")
w.apply_effect_to(pr().clip(A.id), "afade", at_start=False)
check(pr().clip(B.id).audio_fade_in_type == "power" and pr().clip(A.id).audio_fade_out_type == "power",
      "Constant Power dropped on the outgoing clip's end: both clips")
s.undo()
s.select([A.id])
s.set_playhead(2.9)
w.default_transition(audio=True)
check(pr().clip(A.id).audio_fade_out_type == "power" and pr().clip(B.id).audio_fade_in == 1.0,
      "Default Audio Transition = Constant Power crossfade")
ec = w.effect_controls
s.select([B.id])
ec.rebuild()
pump()
cb = ec.findChild(QComboBox, "FadeCurve_in")
check(cb is not None and cb.currentData() == "power", "Effect Controls: fade curve menu shows Constant Power")
cb.setCurrentIndex(cb.findData("gain"))
pump()
check(pr().clip(B.id).audio_fade_in_type == "gain", "changing the curve in Effect Controls")
k0 = livemix.keys(pr())
pr().clip(B.id).audio_fade_in_type = "exp"
check(livemix.keys(pr()) != k0, "curve change rebuilds the live-mix stem")
path = os.path.join(work, "e1.hcproj")
pr().save(path)
back = Project.load(path)
check(back.clip(B.id).audio_fade_in_type == "exp" and back.clip(A.id).audio_fade_out_type == "power",
      "saved and opened")
lm = livemix.LiveMix(work)
made = lm.render(Project.from_dict(pr().to_dict()), lm.missing(pr()))
check(made and all(made.values()), "live-mix stem with a crossfade renders")
s.dirty = False
print("FAILS:", len(fails))
w.close()
sys.exit(1 if fails else 0)
