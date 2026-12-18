"""Integration / performance (roadmap batch G): pixels of the classic transitions (Dip to Black / White, Push,
Wipe, Zoom at their defaults) at 0 / 25 / 50 / 75 / 100 %, Ripple / Rolling / Slip / Slide drags on the timeline
(start, in point, duration, neighbours, limits, one undo each), SRT import / export round trip (short times,
fractions, tags, multi-line text, blank lines inside a caption, UTF-8 / UTF-16 / Windows-1258), and the time of a
History commit / undo and of an Effect Controls rebuild on a large project.
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "g1_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import effects, ffmpeg_utils as fu
from editor.model import MIN_CLIP, Clip, Project, decode_srt, make_srt, parse_srt, srt_time
from editor.render import Renderer

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def frame_copy(renderer, *args):
    img, arr = renderer.render(*args)
    o = arr.copy()
    del img
    return o
def close(a, b, tol=1e-6):
    return abs(a - b) <= tol

# ============================================================ P-14: classic transitions, pixels
W, H = 160, 90
RED, BLUE = (0, 0, 255), (255, 0, 0)        # BGR

def tproject(kind):
    """A red 0–2 s, B blue 2–4 s on V1, transition 1 s centred on the cut (1.5–2.5 s)."""
    p = Project()
    p.width, p.height = W, H
    v1 = p.tracks_of("video")[-1]
    a = Clip("color", v1.id, 0.0, 2.0, fill="#ff0000", id="A")
    b = Clip("color", v1.id, 2.0, 2.0, fill="#0000ff", id="B")
    b.trans_in = {"type": kind, "dur": 1.0, "before": 0.5}
    p.clips += [a, b]
    return p

R = Renderer(export=True)
def at(p, t):
    return frame_copy(R, p, t, W, H)[..., :3].astype(int)
def col(f, x, y):
    return tuple(int(v) for v in f[y, x])
def near(c, want, tol=6):
    return all(abs(a - b) <= tol for a, b in zip(c, want))
def mix(c0, c1, k):
    return tuple(round(a * (1 - k) + b * k) for a, b in zip(c0, c1))
def smooth(p):
    return p * p * (3 - 2 * p)
PCTS = (0.0, 0.25, 0.5, 0.75, 1.0)
def t_of(pct):                       # 0 % / 100 % a hair inside the window
    return 1.5 + min(max(pct, 0.0005), 0.9995)

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
for kind, mid in (("dip_black", BLACK), ("dip_white", WHITE)):
    p = tproject(kind)
    want = {0.0: RED, 0.25: mix(RED, mid, 0.5), 0.5: mid, 0.75: mix(mid, BLUE, 0.5), 1.0: BLUE}
    got = {pct: col(at(p, t_of(pct)), 80, 45) for pct in PCTS}
    check(all(near(got[k], want[k]) for k in PCTS), f"{kind}: A → {mid} → B at 0/25/50/75/100 % ({got})")
    f = at(p, t_of(0.25))
    check(int(f.max()) - int(f.min()) <= 255 and np.ptp(f.reshape(-1, 3), axis=0).max() <= 2,
          f"{kind}: the whole frame is one color (no edges)")

# Push (default: right): B comes in from the right, A leaves to the left, the border at (1 - s)·W
p = tproject("push")
ok, notes = True, []
for pct in PCTS:
    f = at(p, t_of(pct))
    s = smooth(min(max(pct, 0.0005), 0.9995))
    xb = (1 - s) * W
    for x in (int(xb) - 4, int(xb) + 4):
        if 0 <= x < W:
            want = RED if x < xb else BLUE
            if not near(col(f, x, 45), want, 10):
                ok = False
                notes.append(f"{pct}:{x}={col(f, x, 45)}")
check(ok, f"push: border at (1 − smooth(p))·W, red left / blue right {notes}")
f = at(p, t_of(0.5))
check(near(col(f, 20, 10), RED, 10) and near(col(f, 140, 80), BLUE, 10), "push 50 %: half red / half blue")

# Wipe (default: from the left, hard edge): B shows on x < smooth(p)·W, A stays elsewhere
p = tproject("wipe")
ok, notes = True, []
for pct in PCTS:
    f = at(p, t_of(pct))
    xb = smooth(min(max(pct, 0.0005), 0.9995)) * W
    for x in (int(xb) - 3, int(xb) + 3):
        if 0 <= x < W:
            want = BLUE if x < xb else RED
            if not near(col(f, x, 45), want, 10):
                ok = False
                notes.append(f"{pct}:{x}={col(f, x, 45)}")
check(ok, f"wipe: edge at smooth(p)·W, blue left / red right {notes}")
f = at(p, t_of(0.5))
check(near(col(f, 10, 10), BLUE) and near(col(f, 150, 80), RED) and near(col(f, 10, 80), BLUE),
      "wipe 50 %: vertical edge, top and bottom alike")

# Zoom: B grows from 60 % while fading in over A (A scales up, full opacity): centre = mix(A, B, p),
# corner = A until B covers it
p = tproject("zoom")
cen = {pct: col(at(p, t_of(pct)), 80, 45) for pct in PCTS}
check(all(near(cen[k], mix(RED, BLUE, min(max(k, 0.0005), 0.9995)), 8) for k in PCTS),
      f"zoom: centre fades A → B linearly ({cen})")
f50 = at(p, t_of(0.5))
check(near(col(f50, 2, 2), RED, 8), f"zoom 50 %: B (scale 0.8) does not reach the corner ({col(f50, 2, 2)})")
f100 = at(p, t_of(1.0))
check(near(col(f100, 2, 2), BLUE, 8), "zoom 100 %: B fills the frame")

# outside the window: the clips themselves
for kind in ("dip_black", "dip_white", "push", "wipe", "zoom"):
    p = tproject(kind)
    check(near(col(at(p, 1.2), 80, 45), RED, 2) and near(col(at(p, 2.8), 80, 45), BLUE, 2),
          f"{kind}: no change outside the transition")
R.clear()

# ============================================================ P-15: trim tools on the timeline
from editor.mainwindow import MainWindow
from editor.timeline import HEADER_W

NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def drag(widget, x0, y0, x1, y1, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0, mods)
    for i in range(1, 7):
        mouse(widget, QEvent.Type.MouseMove, x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x1, y1, mods)
    pump()

work = os.path.join(out, f"g1_{os.getpid()}")
os.makedirs(work, exist_ok=True)
vid = os.path.join(work, "src.mp4")
r = fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=25:duration=20",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", vid])
check(r.returncode == 0 and os.path.exists(vid), "20 s source video made")

w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
s.snapping = False
tl = w.timeline
v1, v2 = pr().tracks_of("video")[-1], pr().tracks_of("video")[-2]
pr().media[vid] = fu.probe(vid)
pr().clips += [Clip("video", v1.id, 0.0, 4.0, path=vid, in_point=2.0, id="A"),
               Clip("video", v1.id, 4.0, 4.0, path=vid, in_point=3.0, id="B"),
               Clip("video", v1.id, 8.0, 4.0, path=vid, in_point=1.0, id="C"),
               Clip("color", v2.id, 9.0, 1.0, fill="#00ff00", id="T")]
s.structure()
s.commit()
s.set_playhead(30.0)
tl.pps = 50.0
tl.offset = 0.0
tl.update()
pump()
row = next((ty, h) for tr, ty, h in tl.rows() if tr.id == v1.id)
Y = row[0] + row[1] / 2
PPS = tl.pps

def st(i):
    c = pr().clip(i)
    return round(c.start, 4), round(c.duration, 4), round(c.in_point, 4)
def snap_all():
    return {i: st(i) for i in "ABCT"}
base = snap_all()

def run(tool, x0, dt, label):
    s.set_tool(tool)
    pump(2)
    n = s.history.index
    drag(tl, x0, Y, x0 + dt * PPS, Y)
    got = snap_all()
    steps = s.history.index - n
    s.undo()
    pump(4)
    back = snap_all() == base
    return got, steps, back

def expect(label, got, steps, back, want):
    diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    check(not diff, f"{label}: {diff or 'start / duration / in point as expected'}")
    check(steps == 1 and back, f"{label}: one undo step ({steps}), undo restores everything ({back})")

# Ripple, right edge of A +1 s: A longer, everything after it (B, C and T on V2) moves +1 s
got, n, back = run("ripple", tl.x_of(4.0) - 2, 1.0, "ripple")
expect("Ripple A out +1 s", got, n, back,
       {"A": (0.0, 5.0, 2.0), "B": (5.0, 4.0, 3.0), "C": (9.0, 4.0, 1.0), "T": (10.0, 1.0, 0.0)})
# Ripple, right edge of A −1 s: the gap closes
got, n, back = run("ripple", tl.x_of(4.0) - 2, -1.0, "ripple")
expect("Ripple A out −1 s", got, n, back,
       {"A": (0.0, 3.0, 2.0), "B": (3.0, 4.0, 3.0), "C": (7.0, 4.0, 1.0), "T": (8.0, 1.0, 0.0)})
# Ripple, left edge of B −5 s: stops at the media start (in 3 → 0), B stays at 4 s, C and T move +3 s
got, n, back = run("ripple", tl.x_of(4.0) + 2, -5.0, "ripple")
expect("Ripple B in −5 s (limit: media start)", got, n, back,
       {"A": (0.0, 4.0, 2.0), "B": (4.0, 7.0, 0.0), "C": (11.0, 4.0, 1.0), "T": (12.0, 1.0, 0.0)})
# Ripple, left edge of B +1 s: B keeps its place, shorter, in +1; C and T −1 s
got, n, back = run("ripple", tl.x_of(4.0) + 2, 1.0, "ripple")
expect("Ripple B in +1 s", got, n, back,
       {"A": (0.0, 4.0, 2.0), "B": (4.0, 3.0, 4.0), "C": (7.0, 4.0, 1.0), "T": (8.0, 1.0, 0.0)})

# Rolling the A|B edit +1 s: A longer, B starts later with in +1; nothing else moves
got, n, back = run("rolling", tl.x_of(4.0) + 2, 1.0, "rolling")
expect("Rolling A|B +1 s", got, n, back,
       {"A": (0.0, 5.0, 2.0), "B": (5.0, 3.0, 4.0), "C": (8.0, 4.0, 1.0), "T": (9.0, 1.0, 0.0)})
# Rolling −5 s: stops where B's media starts (in 3 → 0, edit at 1 s)
got, n, back = run("rolling", tl.x_of(4.0) + 2, -5.0, "rolling")
expect("Rolling A|B −5 s (limit: B media start)", got, n, back,
       {"A": (0.0, 1.0, 2.0), "B": (1.0, 7.0, 0.0), "C": (8.0, 4.0, 1.0), "T": (9.0, 1.0, 0.0)})
# Rolling B|C +5 s: stops before C would get shorter than one frame
got, n, back = run("rolling", tl.x_of(8.0) - 2, 5.0, "rolling")
check(close(got["C"][1], MIN_CLIP, 1e-3) and close(got["B"][1], 8.0 - MIN_CLIP, 1e-3)
      and close(got["C"][0] + got["C"][1], 12.0, 1e-3) and n == 1 and back,
      f"Rolling B|C +5 s: C keeps the minimum length, end unchanged ({got['B']}, {got['C']})")

# Slip B +1 s: only the in point moves (−1 s), against the drag like Premiere
got, n, back = run("slip", tl.x_of(6.0), 1.0, "slip")
expect("Slip B +1 s", got, n, back, {**base, "B": (4.0, 4.0, 2.0)})
# Slip B −20 s: in stops at media end − length (20 − 4 = 16)
got, n, back = run("slip", tl.x_of(6.0), -20.0, "slip")
expect("Slip B −20 s (limit: media end)", got, n, back, {**base, "B": (4.0, 4.0, 16.0)})
# Slip B +5 s: in stops at 0
got, n, back = run("slip", tl.x_of(6.0), 5.0, "slip")
expect("Slip B +5 s (limit: media start)", got, n, back, {**base, "B": (4.0, 4.0, 0.0)})

# Slide B +1 s: B moves, keeps its in point; A gets longer, C starts later with in +1, same end
got, n, back = run("slide", tl.x_of(6.0), 1.0, "slide")
expect("Slide B +1 s", got, n, back,
       {"A": (0.0, 5.0, 2.0), "B": (5.0, 4.0, 3.0), "C": (9.0, 3.0, 2.0), "T": (9.0, 1.0, 0.0)})
# Slide B −10 s: stops where C's media starts (in 1 → 0): B at 3 s
got, n, back = run("slide", tl.x_of(6.0), -10.0, "slide")
expect("Slide B −10 s (limit: C media start)", got, n, back,
       {"A": (0.0, 3.0, 2.0), "B": (3.0, 4.0, 3.0), "C": (7.0, 5.0, 0.0), "T": (9.0, 1.0, 0.0)})
# Slide in steps (drag out and back): the result depends only on the final position
s.set_tool("slide")
n0 = s.history.index
x0 = tl.x_of(6.0)
mouse(tl, QEvent.Type.MouseButtonPress, x0, Y)
for dx in (20, 60, 100, -40, 25):
    mouse(tl, QEvent.Type.MouseMove, x0 + dx, Y)
mouse(tl, QEvent.Type.MouseButtonRelease, x0 + 25, Y)
pump()
got = snap_all()
check(got["A"] == (0.0, 4.5, 2.0) and got["B"] == (4.5, 4.0, 3.0) and got["C"] == (8.5, 3.5, 1.5)
      and s.history.index == n0 + 1, f"Slide back and forth: only the last position counts ({got})")
s.undo()
pump(4)
# Slide on a frame grid: a drag of 0.53 s lands on a whole frame
s.set_tool("slide")
drag(tl, x0, Y, x0 + 0.53 * PPS, Y)
b = pr().clip("B").start
check(close(b * pr().fps, round(b * pr().fps), 1e-6), f"Slide snaps to frames ({b} s at {pr().fps} fps)")
s.undo()
pump(4)
check(snap_all() == base, "all trims undone")
s.set_tool("select")

# ============================================================ P-21: SRT round trip
check(srt_time(3723.5) == "01:02:03,500" and srt_time(-1) == "00:00:00,000", "srt_time")
text = ("1\r\n00:00:01,500 --> 00:00:03,000\r\nXin chào <i>thế giới</i>\r\n\r\n"
        "2\r\n00:00:04.25 --> 00:00:05,5\r\nLine two\r\nsecond line\r\n\r\n"
        "3\r\n01:02,000 --> 01:04,000 X1:10 X2:20\r\nshort form\r\n\r\n"
        "garbage block\r\n\r\n"
        "4\r\n00:01:10,000 --> 00:01:12,000\r\n\r\n")
subs = parse_srt(text)
check(subs[:3] == [(1.5, 3.0, "Xin chào thế giới"), (4.25, 5.5, "Line two\nsecond line"), (62.0, 64.0, "short form")],
      f"parse: tags removed, '.25' / ',5' are fractions, mm:ss form, extra cue settings ({subs[:3]})")
check(len(subs) == 4 and subs[3][2] == "", "a block without a timing line is skipped; an empty cue is kept empty")
items = [(1.0, 2.0, "a\n\nb"), (2.0, 3.25, "one\r\ntwo"), (3600.0, 3601.5, "Tiếng Việt")]
back = parse_srt(make_srt(items))
check(back == [(1.0, 2.0, "a\nb"), (2.0, 3.25, "one\ntwo"), (3600.0, 3601.5, "Tiếng Việt")],
      f"make_srt → parse_srt: a blank line inside a caption no longer splits it ({back})")

vn = "Ti\u00ea\u0301ng Vi\u00ea\u0323t c\u00f3 d\u00e2\u0301u"       # Windows-1258 keeps tones as combining marks
body = f"1\r\n00:00:01,000 --> 00:00:02,000\r\n{vn}\r\n"
raw1258 = body.encode("cp1258")
if len(raw1258) % 2:
    raw1258 += b" "            # even length: the old code decoded this as UTF-16 garbage
check(decode_srt(raw1258).strip() == body.strip(), "Windows-1258 file (even length) decodes as cp1258, not UTF-16")
check(decode_srt(body.encode("utf-16")) == body and decode_srt(b"\xef\xbb\xbf" + body.encode("utf-8")) == body
      and decode_srt(body.encode("utf-8")) == body, "UTF-16 with BOM, UTF-8 with / without BOM")
check(decode_srt(b"\x81\x8d\x8f") == b"\x81\x8d\x8f".decode("latin-1"), "undecodable bytes fall back to Latin-1")

srt_in = os.path.join(work, "in.srt")
with open(srt_in, "wb") as f:
    f.write("\ufeff".encode("utf-8") + make_srt([(0.5, 1.5, "Một"), (2.0, 3.0, "Hai\nba"), (4.0, 4.01, "too short"),
                                                 (5.0, 6.0, "  ")]).encode("utf-8"))
caps0 = len(w.captions.captions())
w.import_srt(srt_in)
pump()
caps = w.captions.captions()
check([(round(c.start, 3), round(c.end, 3), c.text) for c in caps] == [(0.5, 1.5, "Một"), (2.0, 3.0, "Hai\nba")]
      and caps0 == 0, f"import: captions on the caption track, too short / empty skipped ({len(caps)})")
srt_out = os.path.join(work, "out.srt")
w.export_srt(srt_out)
with open(srt_out, "rb") as f:
    again = parse_srt(decode_srt(f.read()))
check(again == [(0.5, 1.5, "Một"), (2.0, 3.0, "Hai\nba")], f"export → import gives the same captions ({again})")
with open(srt_in, "wb") as f:
    f.write(body.encode("utf-16"))
w.import_srt(srt_in)
pump()
check(any(c.text == vn for c in w.captions.captions()), "import of a UTF-16 file (new caption track)")

# ============================================================ P-22: large project timings
N = 1500
big = pr()
big.clips = [c for c in big.clips if c.id in "ABCT"]
vtr = big.tracks_of("video")
for i in range(N):
    c = Clip("color", vtr[i % len(vtr)].id, 20.0 + (i // len(vtr)) * 2.0, 2.0, fill="#336699")
    c.effects = [effects.new_effect("gaussian_blur", f"e{i}a"), effects.new_effect("levels", f"e{i}b")]
    c.toggle_animation("opacity", c.start)
    c.set_value("opacity", c.start + 1.0, 0.5)
    big.clips.append(c)
s.structure()
pump()
def timed(fn, reps=5):
    best = 1e9
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        pump(2)
        best = min(best, time.perf_counter() - t0)
    return best * 1000
def edit_commit():
    big.clips[-1].pos_x += 0.001
    s.commit()
t_commit = timed(edit_commit)
t_undo = timed(lambda: (s.undo(), s.redo()))
target = big.clips[-1]
heavy = [effects.new_effect(k, f"h{j}") for j, k in enumerate(
    ("gaussian_blur", "levels", "unsharp_mask", "color_key", "luma_key", "corner_pin", "radial_blur",
     "directional_blur", "horizontal_flip", "vertical_flip"))]
target.effects = heavy
s.structure()
s.select([target.id])
pump()
ec = w.effect_controls
t_ec = timed(ec.rebuild, 3)
size = len(s.history.state(s.history.index))
print(f"INFO {N + 4} clips: commit {t_commit:.1f} ms, undo+redo {t_undo:.1f} ms, "
      f"Effect Controls rebuild (10 effects) {t_ec:.1f} ms, project JSON {size / 1e6:.2f} MB")
check(t_commit < 400, f"commit on a {N}-clip project under 400 ms ({t_commit:.0f} ms)")
check(t_undo < 1500, f"undo + redo on a {N}-clip project under 1.5 s ({t_undo:.0f} ms)")
check(t_ec < 500, f"Effect Controls rebuild with 10 effects under 500 ms ({t_ec:.0f} ms)")

w.s.dirty = False
w.close()
pump()
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
