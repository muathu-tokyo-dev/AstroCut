"""Trim to the playhead: Q / W ripple trim (remove before / after the playhead and close the gap) and
Ctrl+Alt+Q / W (remove, leave the gap), linked audio follows, locked tracks are skipped, undo, clip menu.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "n7_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, QPointF
from PyQt6.QtGui import QAction, QContextMenuEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
shown = []
QMenu.exec = lambda self, *a: shown.append(self)
src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
acts = {a.text(): a for a in w.findChildren(QAction)}
for name, key in (("Ripple Trim Previous Edit to Playhead", "Q"), ("Ripple Trim Next Edit to Playhead", "W"),
                  ("Trim Previous Edit to Playhead", "Ctrl+Alt+Q"), ("Trim Next Edit to Playhead", "Ctrl+Alt+W")):
    check(name in acts and acts[name].shortcut().toString() == key, f"{name} ({key})")

def setup():
    s.dirty = False
    s.reset(type(pr())(), None)
    A = s.place_media(src, 0.0, None, 0.0, 4.0)      # video + linked audio, 0-4
    B = s.place_media(src, 4.0, None, 4.0, 8.0)      # 4-8
    s.structure()
    return [c.id for c in A], [c.id for c in B]
span = lambda ids: sorted({(round(pr().clip(i).start, 3), round(pr().clip(i).end, 3)) for i in ids})
inpt = lambda ids: sorted({round(pr().clip(i).in_point, 3) for i in ids})

# --- Q: ripple trim previous
A, B = setup()
s.set_playhead(1.5)
acts["Ripple Trim Previous Edit to Playhead"].trigger()
check(span(A) == [(0.0, 2.5)] and inpt(A) == [1.5], f"Q: start removed, clip moves to 0 ({span(A)})")
check(span(B) == [(2.5, 6.5)], f"Q: later clips close the gap ({span(B)})")
check(abs(s.playhead) < 1e-6, "Q: playhead to the new edit")
s.undo()
check(span(A) == [(0.0, 4.0)] and span(B) == [(4.0, 8.0)], "undo")
# --- W: ripple trim next
s.set_playhead(1.5)
acts["Ripple Trim Next Edit to Playhead"].trigger()
check(span(A) == [(0.0, 1.5)] and span(B) == [(1.5, 5.5)], f"W: end removed, gap closed ({span(A)} {span(B)})")
s.undo()
# --- Ctrl+Alt+Q: trim previous, gap stays
s.set_playhead(1.5)
acts["Trim Previous Edit to Playhead"].trigger()
check(span(A) == [(1.5, 4.0)] and inpt(A) == [1.5] and span(B) == [(4.0, 8.0)],
      f"Ctrl+Alt+Q: start removed, gap left ({span(A)} {span(B)})")
check(abs(s.playhead - 1.5) < 1e-6, "playhead stays")
s.undo()
# --- Ctrl+Alt+W: trim next, gap stays
acts["Trim Next Edit to Playhead"].trigger()
check(span(A) == [(0.0, 1.5)] and span(B) == [(4.0, 8.0)], f"Ctrl+Alt+W: end removed, gap left ({span(A)})")
s.undo()
# --- locked track skipped
atr = pr().clip(A[1]).track_id if pr().clip(A[1]).kind == "audio" else pr().clip(A[0]).track_id
pr().track(atr).locked = True
s.set_playhead(2.0)
acts["Trim Next Edit to Playhead"].trigger()
aud = next(i for i in A if pr().clip(i).track_id == atr)
vid = next(i for i in A if i != aud)
check(span([vid]) == [(0.0, 2.0)] and span([aud]) == [(0.0, 4.0)], "a locked track is not trimmed")
s.undo()
pr().track(atr).locked = False
# --- playhead outside any clip: nothing happens
s.set_playhead(20.0)
n = len(s.history.labels)
acts["Ripple Trim Next Edit to Playhead"].trigger()
check(len(s.history.labels) == n, "no clip under the playhead: no change")
# --- clip context menu
s.set_playhead(1.0)
cv = w.timeline
tr, ty, h = next(r for r in cv.rows() if r[0].id == pr().clip(vid).track_id)
x = cv.x_of(0.5)
shown.clear()
cv.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(int(x), int(ty + h / 2)),
                                      cv.mapToGlobal(QPoint(int(x), int(ty + h / 2)))))
menu = shown[-1] if shown else None
sub = next((a.menu() for a in menu.actions() if a.menu() is not None and a.text() == "Trim to Playhead"), None) if menu else None
check(sub is not None and len([a for a in sub.actions() if a.text()]) == 4, "clip menu > Trim to Playhead (4 entries)")
if sub is not None:
    next(a for a in sub.actions() if a.text().startswith("Trim Next")).trigger()
    check(span([vid]) == [(0.0, 1.0)], "menu entry trims")

# The short foreground clip must not collapse the whole music bed or
# overlap previous edits. Both pieces of a split A/V pair stay linked.
from editor.model import Clip
for direction, cut, right_in in (("Previous", 2., 3.), ("Next", 3., 4.)):
    A, B = setup()
    bed = s.add_track("audio")
    overlay = s.add_track("video")
    held = s.add_track("audio")
    held.locked = True
    for kind, tr in (("video",overlay),("audio",bed)):
        pr().clips.append(Clip(kind, tr.id, 0., 8., path=src, link_id="long"))
    pr().clips.append(Clip("audio", held.id, 0., 8., path=src))
    s.razor(2., [pr().clip(i) for i in A])
    s.structure()
    s.set_playhead(3.)
    acts[f"Ripple Trim {direction} Edit to Playhead"].trigger()
    for tid in [pr().clip(i).track_id for i in B]:
        lane = pr().clips_on(tid)
        check([(x.start, x.end) for x in lane] == [(0.,2.), (2.,3.), (3.,7.)], direction+" no overlap")
    v, a = [pr().clips_on(tr.id) for tr in (overlay, bed)]
    check(len(v)==len(a)==2 and v[1].link_id and a[1].link_id==v[1].link_id!=v[0].link_id,
          direction+" linked split across long media")
    check(all([(x.start, x.end, x.in_point) for x in lane] == [(0.,cut,0.), (cut,7.,right_in)]
              for lane in (v,a)), direction+" retain outer material")
    check(pr().clips_on(held.id)[0].duration == 8., direction+" locked bed")
    s.undo()
    check(len(pr().clips_on(bed.id))==1 and span(B)==[(4.,8.)], direction+" undo")
    s.redo()
    check(len(pr().clips_on(bed.id))==2 and span(B)==[(3.,7.)], direction+" redo")

for edge in ("prev", "next"):
    A, B = setup()
    bed = s.add_track("audio")
    pr().clips.append(Clip("audio", bed.id, 0., 8., path=src))
    s.structure()
    for at in (4., 4.+1e-9):
        s.set_playhead(at)
        s.ripple_trim(edge)
        check(span(A)==[(0.,4.)] and span(B)==[(4.,8.)] and len(pr().clips)==5,
              edge+" on an existing cut with a bed does nothing")
    for cid in B:
        s._trim_start(pr().clip(cid), 6.)
    s.structure()
    s.set_playhead(5.)
    s.ripple_trim(edge)
    check(span(A)==[(0.,4.)] and span(B)==[(5.,7.)] and pr().duration()==7.,
          edge+" in a gap stops at the nearest boundary")
    s.undo()
    check(span(B)==[(6.,8.)], edge+" restore gap")

for edge, pos in (("prev", 4.-1/60), ("next", 1/60)):
    A, B = setup()
    pr().fps = 60
    s.set_playhead(pos)
    s.ripple_trim(edge)
    check(all(abs(pr().clip(i).duration-1/60)<1e-6 for i in A) and
          abs(pr().clip(A[0]).end-pr().clip(B[0]).start)<1e-6, edge+" single frame at 60 fps")
# Editing a shared cut moves its transition, including custom alignment and settings.
from editor.transitions import list_transitions
for direction, t, cut in (("Previous", 5.5, 4.), ("Next", 2.5, 2.5),
                          ("Previous", 7.9, 4.), ("Next", .1, .1)):
    A, B = setup()
    pr().fps = 30
    left, right = [next(i for i in ids if pr().clip(i).kind == "video") for ids in (A, B)]
    spec = dict(type="cross", dur=1., before=.25, params={"reverse": True})
    pr().clip(right).trans_in = dict(spec)
    s.structure()
    s.set_playhead(t)
    acts[f"Ripple Trim {direction} Edit to Playhead"].trigger()
    expected = dict(spec, dur={7.9: 4/30, .1: 12/30}.get(t, 1.))
    def preserved(project):
        items = list_transitions(project)
        return (len(items) == 1 and project.clip(right).trans_in == expected
                and abs(project.clip(left).end-cut) < 1e-6 and abs(project.clip(right).start-cut) < 1e-6
                and abs(items[0].start-(cut-expected["dur"]*.25)) < 1e-6)
    check(preserved(pr()), f"{direction} {t} preserves transition on the same cut")
    s.undo()
    check(pr().clip(right).trans_in == spec and pr().clip(left).end == 4., direction+" transition undo")
    s.redo()
    check(preserved(pr()), direction+" transition redo")
    filename = os.path.join(out, "ripple-transition.hcproj")
    pr().save(filename)
    check(preserved(type(pr()).load(filename)), direction+" transition reopen")

A, B = setup()
first = next(i for i in A if pr().clip(i).kind == "video")
pr().clip(first).trans_out = dict(type="cross", dur=.5)
s.structure()
s.set_playhead(2.)
s.ripple_trim("next")
check(pr().clip(first).trans_out == dict(type="cross", dur=.5), "W keeps outgoing-only transition")
s.clear_range(pr().clip(first).track_id, 1., 2.)
check(pr().clip(first).trans_out is None, "overwrite still clears a removed edge")
s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
