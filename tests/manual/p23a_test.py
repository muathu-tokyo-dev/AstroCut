"""Trim Mode in Effect Controls. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p23a_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, new_id

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
from editor.model import Clip
from PyQt6.QtTest import QTest
from editor.panels.trim_monitor import edit_plan
from editor.timeline import fmt_tc
from editor.render import Renderer

w.set_workspace("Editing", reset=True)
s, tl, tm = w.s, w.timeline, w.trim
p = s.project
p.fps = 30
sample = os.path.join(scratch, "sample.mp4")
s.import_files([sample])
v = p.tracks_of("video")[-1]
audio = p.tracks_of("audio")[0]
extra = p.tracks_of("video")[0]
a, b = [Clip("video", v.id, start, 2., path=sample, in_point=ip, link_id=new_id())
        for start, ip in [(0., 1.), (2., 4.)]]
av, bv = [Clip("audio", audio.id, c.start, 2., path=sample, in_point=c.in_point, link_id=c.link_id)
          for c in (a, b)]
tail = Clip("color", extra.id, 4., 1.)
p.clips = [a, b, av, bv, tail]
s.structure()
s.set_playhead(1.8)
tl.setFocus()
pump()
h = s.history.index

def shift_t(widget):
    QTest.keyClick(widget, Qt.Key.Key_T, Qt.KeyboardModifier.ShiftModifier)
    pump()

def near(x, y):
    return abs(x-y) < 1e-6

def click(x, mods=Qt.KeyboardModifier.NoModifier):
    QTest.mouseClick(tm, Qt.MouseButton.LeftButton, mods, QPoint(x, 32))
    pump()

shift_t(tl)
check(tm.active and tm.isVisible() and w.program.view.isHidden(), "Shift+T enters two-up")
assert tm.active
check(s.history.index == h and s.playhead == 2., "nearest cut has no undo cost")
check([tc for _, tc in tm.frames] == [fmt_tc(89/30), fmt_tc(4.)], "last A / first B source timecodes")
reference = Renderer()
for (img, tc), time in zip(tm.frames, (59/30, 2.)):
    expected, _ = reference.render(p, time, img.width(), img.height())
    check(img == expected, "source frame matches normal preview at " + tc)
reference.clear()
tm.buttons[5].click()
pump()
check(tm.counts == [5, 5] and near(a.end, 2+5/30) and near(b.start, a.end) and near(b.end, 4)
      and near(av.end, a.end) and near(bv.in_point, b.in_point), "roll five frames, linked audio")
check(s.history.index == h+1, "one undo")
tm.buttons[-5].click()
click(20)
tm.buttons[-1].click()
check(near(a.end, 2-1/30) and near(b.start, a.end) and near(tail.start, 4-1/30)
      and near(b.in_point, 4.) and near(bv.start, b.start), "ripple outgoing and sync lock")
tm.buttons[1].click()
extra.sync_lock = False
click(tm.width()-20)
tm.buttons[1].click()
check(near(b.in_point, 4+1/30) and near(b.start, 2) and near(tail.start, 4), "ripple incoming ignores sync-unlocked track")
tm.buttons[-1].click()
click(20, Qt.KeyboardModifier.ControlModifier)
tm.buttons[-5].click()
check(near(a.end, 2-5/30) and near(b.start, 2), "regular trim leaves gap")
tm.buttons[5].click()
audio.locked = True
tm.buttons[-1].click()
check(near(a.end, 2) and near(av.end, 2), "locked linked edge blocks partial change")
audio.locked = False
h = s.history.index
mid = QPoint(tm.width()//2, 45)
QTest.mousePress(tm, Qt.MouseButton.LeftButton, pos=mid)
QTest.mouseMove(tm, mid + QPoint(32, 0))
pump()
check(tm.delta == 8 and near(a.end, 2), "drag is a detached preview")
QTest.keyClick(tm, Qt.Key.Key_Escape)
QTest.mouseRelease(tm, Qt.MouseButton.LeftButton, pos=mid)
check(tm.active and not tm.pending and s.history.index == h and near(a.end, 2), "Escape cancels drag")
shift_t(tm)
check(not tm.active and w.program.view.isVisible(), "Shift+T exits")
tl.set_zoom(100)
pump()
ty = next(y + height//2 for track, y, height in tl.rows() if track.id == v.id)
pt = QPoint(round(tl.x_of(2)), int(ty))
QTest.mouseDClick(tl, Qt.MouseButton.LeftButton, pos=pt)
pump()
check(tm.active, "double-click cut")
assert tm.active
QTest.mousePress(tl, Qt.MouseButton.LeftButton, pos=pt)
QTest.mouseMove(tl, pt + QPoint(10, 0))
QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, pos=pt + QPoint(10, 0))
pump()
check(near(a.end, 2.1) and s.history.index == h+1, "drag cut on timeline commits once")
path = os.path.join(out, "trim.hcproj")
p.save(path)
check(near(Project.load(path).clip(b.id).start, 2.1), "save / reopen")
s.undo()
pump()
check(not tm.active and near(s.project.clip(a.id).end, 2), "undo restores edit and exits")
s.redo()
pump()
a, b = s.project.clip(a.id), s.project.clip(b.id)
check(near(a.end, 2.1), "redo")
tm.enter(a, b)
tm.nudge(300)
check(b.duration >= 1/30 - 1e-6 and near(b.end, 4), "clamp at minimum duration")
tm.nudge(-300)
check(a.duration >= 1/30 - 1e-6 and b.in_point >= 0, "clamp at left limit")
tm.nudge(30)
tm.buttons[0].click()
check(not tm.active and b.trans_in["type"] == "cross", "default transition on cut")
p = s.project
video = p.track(a.track_id)
video.targeted = False
tm.toggle()
check(not tm.active, "ignore untargeted tracks")
video.targeted = True
tm.enter(a, b)
check(not tm.buttons[0].isEnabled(), "existing transition protected")
tm.leave()
b.trans_in = None
s.offline.add(b.path)
tm.enter(a, b)
check(not tm.buttons[1].isEnabled() and not tm.buttons[-1].isEnabled(), "offline edges unavailable")
tm.leave()
s.offline.clear()
b.reverse = True
tm.enter(a, b)
check(not tm.buttons[-1].isEnabled(), "reverse trim explicitly unavailable")
tm.leave()
b.reverse = False
audio_b = p.clip(bv.id)
audio_b.start += .25
audio_b.duration -= .25
audio_b.in_point += .25
count, draft = edit_plan(s, a, b, "roll", 1)
check(count == 1 and audio_b.id not in draft, "preserve an offset audio edit")
b.speed = 1.5
count, draft = edit_plan(s, a, b, "roll", 1)
check(count == 1 and near(draft[b.id].in_point, b.in_point + .05), "fixed playback rate")
b.speed = 1.
tm.enter(a, b)
QTest.mouseClick(tl, Qt.MouseButton.LeftButton, pos=QPoint(round(tl.x_of(4.5)), int(ty)))
check(not tm.active, "timeline background exits trim")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
