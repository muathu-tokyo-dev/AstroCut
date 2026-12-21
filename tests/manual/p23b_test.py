"""Dynamic trim and Slip / Slide. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p23b_settings.ini")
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
c = Clip("video", v.id, 4., 2., path=sample, in_point=2., link_id=new_id())
cv = Clip("audio", audio.id, 4., 2., path=sample, in_point=2., link_id=c.link_id)
p.clips = [a, b, c]
s.structure()
tl.set_zoom(100)
pump()
tm.enter(a,b)
h = s.history.index
tm.pre, tm.post = .4, .6
QTest.keyClick(tm, Qt.Key.Key_Space)
check(tm.review == (1.6, 2.6, 2.) and w.playing, "Space previews only the cut region")
from unittest.mock import patch
w.play_t0 = 2.7
with patch.object(w.live, "seek") as seek:
    w._live_on = True
    w._tick()
    check(seek.call_args.args == (1.6,), "loop also seeks the audio mixer")
    w._live_on = False
check(abs(s.playhead-1.6)<.001 and w.playing, "wrap back to pre-roll")
QTest.keyClick(w.program.view, Qt.Key.Key_Space)
pump()
check(tm.active and not w.playing and s.playhead == 2 and tm.isVisible(), "stop restores the two-up cut")
QTest.keyClick(tm, Qt.Key.Key_L)
check(tm.motion.isActive() and tm.rate == 1, "L starts dynamic edit")
tm.motion.setInterval(10000)  # drive timeouts explicitly for deterministic tests
tm.origin = 4
tm.advance()
check(tm.delta >= 4 and a.end == 2., "detached dynamic preview")
QTest.keyClick(tm, Qt.Key.Key_L)
check(tm.rate == 2, "repeated L doubles speed")
QTest.keyClick(tm, Qt.Key.Key_Escape)
check(not tm.motion.isActive() and not tm.pending and s.history.index == h, "Escape discards the entire shuttle")
QTest.keyClick(tm, Qt.Key.Key_J)
tm.origin = -3
tm.advance()
QTest.keyClick(tm, Qt.Key.Key_K)
check(not tm.motion.isActive() and a.end < 2 and abs(a.end-b.start)<1e-6 and s.history.index == h+1,
      "J then K rolls both clips with one undo")
tm.leave()
s.undo()
pump()
p=s.project
a,b,c=[p.clip(x.id) for x in (a,b,c)]
p.clips += [av,bv,cv]
s.structure()
tl.set_zoom(100)
tl.offset=0
pump()
ty=next(y+height//2 for tr,y,height in tl.rows() if tr.id==v.id)
start=QPoint(round(tl.x_of(3)),int(ty))
end=start+QPoint(30,0)
for mode in ("slip","slide"):
    s.set_tool(mode)
    tl.setFocus()
    h=s.history.index
    QTest.mousePress(tl, Qt.MouseButton.LeftButton,pos=start)
    QTest.mouseMove(tl,end)
    pump()
    view=tm.four
    def current_edges():
        return all(i in view.images and view.images[i][0] == view.requested.get(i)
                   and not view.images[i][1].isNull() for i in range(4))
    for _ in range(500):
        if current_edges():
            break
        QTest.qWait(10)
    check(view.isVisible() and current_edges(), mode+" four current frames")
    if not current_edges():
        break
    labels=[view.images[i][2] for i in range(4)]
    check(labels[2:] == (["Clip In","Clip Out"] if mode=="slip" else ["Previous Out","Next In"]), mode+" large pair")
    check(not view.grab().isNull(), "paint "+mode)
    if mode=="slip":
        check(abs(b.in_point-3.7)<.001 and bv.in_point==b.in_point and b.start==2., "linked slip opposite drag")
        QTest.mouseMove(tl,end+QPoint(15,0))
        QTest.keyClick(tl,Qt.Key.Key_Escape)
        check(b.in_point==4 and s.history.index==h, "Escape restores original trim")
    else:
        check(abs(b.start-2.3)<.001 and bv.start==b.start and av.duration==a.duration and cv.in_point==c.in_point,
              "slide keeps all linked boundaries synced")
    QTest.mouseRelease(tl,Qt.MouseButton.LeftButton,pos=end)
    pump()
    for _ in range(500):
        if not any(seek.active for seek in view.seeks):
            break
        QTest.qWait(10)
    check(view.isHidden() and w.program.view.isVisible() and not view.images and not view.requested
          and not any(seek.active for seek in view.seeks), "back to normal monitor without late frames")
    if mode=="slide":
        check(s.history.index==h+1, "single slide history entry")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
