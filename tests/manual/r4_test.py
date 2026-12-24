"""Audit fixes, group 4 (timeline / Effect Controls speed): the render bar is computed by a sweep with the same
result; a playhead move or a selection change repaints only small strips, and a partial repaint draws the same
pixels as a full one; clip snapshots for drags (model.clone) share nothing and _restore puts back only what
moved; Effect Controls keeps one page widget and the right sections when the selection changes.
argv: app_dir scratch_dir"""
import os, sys, random, faulthandler
import numpy as np
faulthandler.dump_traceback_later(300, exit=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "r4_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtGui import QImage, QRegion, QColor
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import timeline as tlm
from editor.model import Clip, Project, clone
from editor.mainwindow import MainWindow
from editor.timeline import VISUAL_KINDS, clip_cost
from editor.widgets import Section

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

def reference_segments(pr):   # brute force per interval, including transition handles
    hidden = {t.id for t in pr.tracks if getattr(t, "hidden", False)}
    vis = [c for c in pr.clips if c.kind in VISUAL_KINDS and c.track_id not in hidden]
    from editor.render import visible_span
    spans = [(c, *visible_span(pr, c)) for c in vis]
    trans = [(a, min(b, a + c.trans_in["dur"])) for c, a, b in spans if c.trans_in]
    cuts = sorted({round(x, 6) for _, a, b in spans for x in (a, b)} |
                  {round(x, 6) for pair in trans for x in pair})
    out_ = []
    for a, b in zip(cuts, cuts[1:]):
        mid = (a + b) / 2
        on = [c for c, start, end in spans if start <= mid < end]
        if not on:
            continue
        total = sum(clip_cost(c) for c in on) + max(0, len(on) - 2)
        level = 2 if total > 2 or any(x <= mid < y for x, y in trans) else 1
        if out_ and out_[-1][2] == level and abs(out_[-1][1] - a) < 1e-6:
            out_[-1] = (out_[-1][0], b, level)
        else:
            out_.append((a, b, level))
    return out_

# ---------------------------------------------------------------- render bar
rnd = random.Random(11)
same = True
for trial in range(25):
    p = Project()
    vids = p.tracks_of("video")
    for k in range(rnd.randint(0, 60)):
        tr = rnd.choice(vids)
        c = Clip(rnd.choice(["video", "image", "color", "video"]), tr.id, round(rnd.uniform(0, 40), 2),
                 rnd.choice([0.5, 1.0, 3.0, 0.0001, 7.25]), path="x.mp4")
        if rnd.random() < 0.3:
            c.effects = [{"type": "blur", "on": True, "params": {}}] * rnd.randint(1, 3)
        if rnd.random() < 0.1:
            c.trans_in = {"kind": "cross", "dur": 0.5}
        p.clips.append(c)
    if trial % 4 == 0 and vids:
        vids[0].hidden = True
    if tlm.render_segments(p) != reference_segments(p):
        same = False
        print("  differs:", tlm.render_segments(p)[:4], reference_segments(p)[:4])
        break
check(same, "render bar: the sweep matches brute force (25 random sequences)")

# Compare the batched drag collision test with individual checks, including
# touching edits, nested intervals and durations near the overlap tolerance.
def check_group_moves():
    rng = random.Random(1729)
    project = Project()
    for size in (1, 2, 3, 30, 60):
        for _ in range(20):
            project.clips = [Clip("video", str(i % 3), rng.randrange(100) / 10,
                                  rng.choice([.0001, .1, .25, 2.])) for i in range(60)]
            group = rng.sample(project.clips, size)
            ids = [c.id for c in group]
            ignore = set(ids)
            assert project.clips_by_ids(ids + ["missing"]) == group
            expected = any(not project.is_free(c.track_id, c.start, c.duration, ignore) for c in group)
            assert project.move_overlaps(group, ignore) == expected


check_group_moves()
check(True, "group move overlap and ordered clip lookup match individual queries")

# ---------------------------------------------------------------- clone / _restore
c = Clip("video", "t", 1.0, 2.0, path="x.mp4")
c.keyframes = {"opacity": [[0.0, 1.0], [1.0, 0.5]]}
c._tr = "extra"
k = clone(c)
k.keyframes["opacity"][0][1] = 0.0
check(c.keyframes["opacity"][0][1] == 1.0 and k._tr == "extra" and k.__dict__.keys() == c.__dict__.keys(),
      "clone copies everything and shares nothing")

# ---------------------------------------------------------------- the window
w = MainWindow()
w.resize(1500, 900)
w.show()
pump()
s, tl = w.s, w.timeline
for k in range(8):
    s.place_media(src, k * 8.0, None, 0.0, 6.0)
s.commit()
s.project.clips[2].effects = [{"type": "blur", "on": True, "params": {}}]
tl.zoom_fit()
pump(20)
# the thumbnail and waveform arrive from worker threads and repaint their clips: wait for them, or the checks
# below race with them (they used to pass only because opening the GPU decoder took ~100 ms)
import time
from editor.panels.project_panel import wave_key
t_end = time.monotonic() + 15
while time.monotonic() < t_end and not (src in w.assets.thumbs and wave_key(src, 0) in w.assets.waves):
    pump(5)
    time.sleep(0.02)
pump(20)

rects = []
orig_paint = tl.paintEvent
def rec_paint(e):
    rects.append(QRegion(e.region()))       # (iterating a QRegion crashes PyQt6: keep the region)
    orig_paint(e)
tl.paintEvent = rec_paint

def full_image():
    img = QImage(tl.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 0, 255))
    tl.render(img, QPoint())
    return img
def part_image(r):
    img = full_image()
    img.fill(QColor(255, 0, 255))
    tl.render(img, r.topLeft(), QRegion(r))      # the region lands at the target offset
    return img
def arr(im):
    im = im.convertToFormat(QImage.Format.Format_ARGB32)
    bits = im.constBits()
    bits.setsize(im.sizeInBytes())
    return np.frombuffer(bits, np.uint8).reshape(im.height(), im.bytesPerLine() // 4, 4).astype(np.int16)
def same_in(a, b, r):
    """Same pixels inside r (antialiased edges cut by the region may differ by a step or two)."""
    r = r.intersected(QRect(0, 0, a.width(), a.height()))
    A = arr(a)[r.top():r.bottom() + 1, r.left():r.right() + 1]
    B = arr(b)[r.top():r.bottom() + 1, r.left():r.right() + 1]
    return int(np.abs(A - B).max()) <= 3

s.set_playhead(10.0)
pump()
rects.clear()
s.set_playhead(23.0)
pump()
x_old, x_new = tl.x_of(10.0), tl.x_of(23.0)
y = tl.height() // 2
covered = lambda x: any(r.contains(QPoint(int(x), y)) for r in rects)
check(rects and covered(x_old) and covered(x_new), "a playhead move repaints the old and the new playhead")
check(not covered((x_old + x_new) / 2) and not covered(x_new + 30) and not covered(tlm.HEADER_W + 2),
      "…and nothing else (narrow strips)")
full = full_image()
for r in [QRect(int(x_new) - 9, 0, 19, tl.height()), QRect(int(tl.x_of(17.0)) - 30, 0, 60, tl.height()),
          QRect(tlm.HEADER_W + 3, 40, 200, 120)]:
    check(same_in(part_image(r), full, r), f"a partial repaint draws the same pixels as a full one ({r.x()},{r.width()})")

v = next(x for x in s.project.clips if x.kind == "video" and x.start > 20)
rects.clear()
s.select([v.id], linked=False)
pump()
rr = tl.clip_rect(v, *next((ty, h) for tr, ty, h in tl.rows() if tr.id == v.track_id))
inside = lambda pt: any(r.contains(pt) for r in rects)
check(rects and inside(rr.center().toPoint()), "selecting a clip repaints it")
check(not inside(QPoint(int(rr.right()) + 60, int(rr.center().y()))) and
      not inside(QPoint(int(rr.left()) - 60, int(rr.center().y()))), "…and only around it")
full2 = full_image()
check(full2 != full, "the selection shows")
r = rr.toAlignedRect().adjusted(-6, -3, 6, 3)
check(same_in(part_image(r), full2, r), "selected clip: partial repaint = full repaint")
tl.paintEvent = orig_paint

# A move snapshot only needs the selected clips and must preserve effect data.
dragged = s.project.clips[2]
original = clone(dragged)
effects_before = dragged.effects
dragged.start += .125
dragged.track_id = "temporary"
tl._restore({"mode": "move", "orig": {dragged.id: original}})
check((dragged.start, dragged.track_id) == (original.start, original.track_id)
      and dragged.effects is effects_before, "cancel move restores only clip geometry")

# drag: only what moved is put back
d = {"orig": {x.id: clone(x) for x in s.project.clips}}
moved = s.project.clips[3]
other = s.project.clips[5]
kf_obj = other.keyframes
moved.start += 1.25
tl._restore(d)
check(abs(moved.start - d["orig"][moved.id].start) < 1e-9, "_restore puts the moved clip back")
check(other.keyframes is kf_obj, "…and leaves the untouched clips alone")

# ---------------------------------------------------------------- Effect Controls
ec = w.effect_controls
aud = next(x for x in s.project.clips if x.kind == "audio")
for target in (v, aud, v):
    s.select([target.id], linked=False)
    pump(5)
pages = [ec.left_layout.itemAt(i).widget() for i in range(ec.left_layout.count())]
check(len(pages) == 1 and pages[0] is not None, f"Effect Controls: one page widget ({len(pages)})")
titles = {sec.key for sec in pages[0].findChildren(Section)}
check(any("Motion" in t for t in titles) and any(t.endswith(".Volume") for t in titles),
      f"video clip: video sections + its linked sound under Audio ({sorted(titles)[:6]})")
s.select([aud.id], linked=False)
pump(5)
page = ec.left_layout.itemAt(0).widget()
titles = {sec.key for sec in page.findChildren(Section)}
check(not any("Motion" in t for t in titles) and titles, f"audio clip: audio sections ({sorted(titles)[:6]})")
pump(5)
check(not [x for x in ec.findChildren(tlm.QWidget) if x.isVisible() and x.window() is not w], "no stray windows")

w.renderer.close_idle(-1)
s.dirty = False
w.close()
pump()
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
