"""Audit fixes, group 3: importing many files probes them in parallel and rebuilds the Project panel once; an
undo rebuilds it once; History steps are stored compressed; the faster copies (model.asdict, from_dict
without a second copy) give the same data and never share lists with the project; the open sequence's
duration / size need no packing; neighbors for a whole render come from one index (Project.neighbor_finder)
with the same answers as Project.neighbors.
argv: app_dir scratch_dir"""
import os, sys, time, json, random, shutil, dataclasses, faulthandler
faulthandler.dump_traceback_later(300, exit=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "r3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import model
from editor.model import Clip, History, Project, Track
from editor.mainwindow import MainWindow

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None
src = os.path.join(scratch, "sample.mp4")
work = os.path.join(out, f"r3_{os.getpid()}")
os.makedirs(work)

# ---------------------------------------------------------------- copies
c = Clip("video", "t1", 1.0, 2.0, path="x.mp4")
c.keyframes = {"opacity": [[0.0, 1.0, "bezier", [0.1, 0.2]], [1.0, 0.5]]}
c.effects = [{"type": "blur", "params": {"radius": 3.0}, "keys": {"radius": [[0, 1], [1, 2]]}}]
c.takes = [{"path": "a.wav", "t": 0.5}]
d1, d2 = model.asdict(c), dataclasses.asdict(c)
check(d1 == d2 and json.dumps(d1) == json.dumps(d2), "model.asdict = dataclasses.asdict")
d1["keyframes"]["opacity"][0][1] = 9.0
d1["effects"][0]["params"]["radius"] = 9.0
check(c.keyframes["opacity"][0][1] == 1.0 and c.effects[0]["params"]["radius"] == 3.0,
      "…and shares no list / dict with the clip")
tr = Track("audio", "A1")
check(model.asdict(tr) == dataclasses.asdict(tr), "same for Track")
n = 3000
t0 = time.perf_counter()
for _ in range(n):
    model.asdict(c)
fast = time.perf_counter() - t0
t0 = time.perf_counter()
for _ in range(n):
    dataclasses.asdict(c)
slow = time.perf_counter() - t0
check(fast < slow / 1.5, f"faster ({slow / fast:.1f}x)")

p = Project()
v1 = p.tracks_of("video")[0]
for k in range(20):
    p.clips.append(Clip("video", v1.id, k * 2.0, 2.0, path="x.mp4"))
p.clips[3].keyframes = {"opacity": [[0.0, 1.0], [1.0, 0.0]]}
p.bins = ["B1"]
sid = p.add_sequence("Second")
d = p.to_dict()
q = Project.from_dict(d)
check(json.dumps(q.to_dict(), sort_keys=True) == json.dumps(d, sort_keys=True), "from_dict(to_dict) round trip")
d["sequences"][0]["clips"][3]["keyframes"]["opacity"][0][1] = 7.0
d["bins"].append("B2")
check(q.clips[3].keyframes["opacity"][0][1] == 1.0 and q.bins == ["B1"], "from_dict keeps no list of its input")
q2 = Project.from_dict(json.loads(json.dumps(p.to_dict())), copy=False)
check(json.dumps(q2.to_dict(), sort_keys=True) == json.dumps(p.to_dict(), sort_keys=True), "from_dict(copy=False) same")
check(p.seq_duration(p.seq_id) == max(c.end for c in p.clips) and p.seq_duration(sid) == 0.0, "seq_duration")
check(p.seq_head(p.seq_id) == {"width": p.width, "height": p.height, "fps": p.fps}
      and set(p.seq_head(sid)) == {"width", "height", "fps"}, "seq_head")

# ---------------------------------------------------------------- History compressed
h = History()
h.reset(p)
states = []
for k in range(6):
    p.clips[k].volume = 0.1 * k
    p.clips[k].start += 0.01
    check(h.push(p), f"step {k} recorded") if k == 0 else h.push(p)
    states.append(json.dumps(p.to_dict(), sort_keys=True))
check(not h.push(p), "an unchanged project is not a step")
raw = len(json.dumps(p.to_dict()))
check(isinstance(h.states[-1], bytes) and len(h.states[-1]) < raw / 3,
      f"steps stored compressed ({len(h.states[-1])} of {raw} bytes)")
ok = True
for k in range(4, -1, -1):
    r = h.undo()
    ok &= json.dumps(r.to_dict(), sort_keys=True).replace(f'"active": "{r.seq_id}"', "") == \
        states[k].replace(f'"active": "{p.seq_id}"', "")
check(ok, "undo gives every earlier state back exactly")
r = h.redo()
check(json.dumps(r.to_dict(), sort_keys=True) == states[1], "redo too")
r.clips[0].keyframes["x"] = [[0, 1]]
r2 = h.goto(h.index - 1)
r3 = h.goto(h.index + 1)
check("x" not in r3.clips[0].keyframes, "a restored project shares nothing with the stored step")

# ---------------------------------------------------------------- neighbor_finder = neighbors
rnd = random.Random(5)
p = Project()
v1, v2 = p.tracks_of("video")[:2]
t = 0.0
for k in range(120):
    tr = v1 if k % 3 else v2
    dur = rnd.choice([1.0, 0.5, 2.25, 0.001])
    gap = rnd.choice([0.0, 0.0, 0.0004, 0.0012, 0.5, -0.2])
    t = max(0.0, t + gap)
    p.clips.append(Clip("video", tr.id, round(t, 4), dur, path="x.mp4"))
    t += dur
p.clips.append(Clip("video", v1.id, p.clips[5].start, p.clips[5].duration, path="y.mp4"))  # a tie
same = True
for tr in (v1, v2):
    find = p.neighbor_finder(tr.id)
    for c in p.clips:
        if c.track_id == tr.id and find(c) != p.neighbors(c):
            same = False
check(same, "neighbor_finder gives the same (prev, next) as neighbors for every clip")

# ---------------------------------------------------------------- import / undo rebuild the panel once
files = []
for k in range(12):
    f = os.path.join(work, f"imp_{k:02d}.mp4")
    os.link(src, f)
    files.append(f)
bad = os.path.join(work, "broken.mp4")
open(bad, "wb").write(b"not a video" * 100)
w = MainWindow()
w.resize(1400, 900)
w.show()
pump()
s = w.s
pp = w.project_panel
count = {"n": 0}
orig = pp._rebuild_now
def counted():
    count["n"] += 1
    orig()
pp._rebuild_now = counted
msgs = []
s.message.connect(lambda m, *a: msgs.append(m))
t0 = time.perf_counter()
n = s.import_files(files[:6] + [bad] + files[6:] + [files[0]])
dt = time.perf_counter() - t0
names = [os.path.basename(k) for k in s.project.media]
check(n == 13 and names == [os.path.basename(f) for f in files],
      f"import: every good file once, in order (a file already in counts, as before) ({n}, {len(names)} items, {dt:.1f} s)")
check(any("broken.mp4" in m for m in msgs), "the broken file is reported, the others still come in")
check(count["n"] == 1, f"the Project panel rebuilt once for the whole import ({count['n']})")
listed = {pp.tree.topLevelItem(i).text(0) for i in range(pp.tree.topLevelItemCount())}
check(all(os.path.basename(f) in listed for f in files), "…and lists them right away")
count["n"] = 0
s.import_files([files[0]])
check(count["n"] == 0, "importing a file already there rebuilds nothing")

s.place_media(files[0], 0.0)
s.commit()
s.place_media(files[1], 10.0)
s.commit()
pump()
count["n"] = 0
s.undo()
check(count["n"] == 1, f"an undo rebuilds the Project panel once ({count['n']})")
check(len(s.project.clips) == 2, "the undo itself")
pump()
count["n"] = 0
s.redo()
check(count["n"] == 1 and len(s.project.clips) == 4, "redo: once too")
w.renderer.close_idle(-1)
s.dirty = False
w.close()
pump()

shutil.rmtree(work, ignore_errors=True)
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
