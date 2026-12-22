"""Long sequence zoom, empty marquee and tab gestures."""
import os
from unittest.mock import patch
import sys
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit

out = Path(sys.argv[2]) / "out/p141"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.timeline import HEADER_W
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1520, 920)
w.show()
s, panel, c = w.s, w.timeline_panel, w.timeline
s.new_sequence("Rough", fps=60)
p = s.project
tr = p.tracks_of("video")[-1]
p.clips.append(Clip("video", tr.id, 0, 930.4, path=str(out.parent.parent/"sample.mp4")))
s.structure()
QTest.qWait(250)
b, tabs = panel.hbar, panel.seq_tabs
left = Qt.MouseButton.LeftButton
fail = []


def check(ok, name):
    print("PASS" if ok else "FAIL", name, flush=True)
    if not ok:
        fail.append(name)


def drag(widget, start, end):
    QTest.mousePress(widget, left, pos=start)
    QTest.mouseMove(widget, end)
    QTest.mouseRelease(widget, left, pos=end)
    QTest.qWait(30)


for size in (1520, 1180):
    w.resize(size, 900)
    QTest.qWait(70)
    c.zoom_fit()
    check(b.mapTo(panel, QPoint()).x() < HEADER_W, "rail reaches under headers")
    check(c.visible_seconds() >= 930.4 and c.pps < 1, "fit long sequence")
    c.set_zoom(2, HEADER_W)
    r = b.thumb_rect()
    check(b.hit(r.right()-8) == "right" and b.hit(r.left()+8) == "left", "full knobs")
    drag(b, QPoint(round(r.right()-5), 7), QPoint(b.width()-2, 7))
    check(c.visible_seconds() >= 930.4 and c.offset == 0, "right handle zooms out")
    c.set_zoom(2, HEADER_W)
    pt = b.thumb_rect().center().toPoint()
    drag(b, pt, pt+QPoint(140, 0))
    check(c.offset > 0 and abs(c.pps-2) < .001, "body right")
    end = c.offset+c.visible_seconds()
    drag(b, QPoint(round(b.thumb_rect().left()+5), 7), QPoint(2, 7))
    check(c.offset == 0 and abs(end-c.visible_seconds()) < .01, "left handle to zero")
    pt = b.thumb_rect().center().toPoint()
    drag(b, pt, pt+QPoint(90, 0))
    drag(b, b.thumb_rect().center().toPoint(), QPoint(2, 7))
    check(c.offset == 0, "body left to zero")
c.zoom_fit()
# A moving playhead must not leave stale timeline pixels or change geometry.
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtCore import QRect
from editor.model import Project, PlaybackIndex

geometry = Project()
tid = geometry.tracks_of("video")[0].id
geometry.clips = [Clip("video", tid, float(i), 1.) for i in range(120)]
old_index = PlaybackIndex.for_frame(geometry, None)
for mutation in ("steady", "trim", "move", "replace", "delete"):
    if mutation == "trim":
        geometry.clips[2].duration = .5
    if mutation == "move":
        geometry.clips[3].start = 2.5
    if mutation == "replace":
        from copy import deepcopy
        geometry.clips[3] = deepcopy(geometry.clips[3])
    if mutation == "delete":
        geometry.clips.pop()
    idx = PlaybackIndex.for_frame(geometry, old_index)
    assert (idx is old_index) == (mutation == "steady")
    old_index = idx
    expected = geometry.clips_on(tid)
    duration = geometry.duration()
    geometry._frame_index = idx
    try:
        assert geometry.clips_on(tid) == expected and geometry.duration() == duration
        for item in expected:
            assert geometry.clip(item.id) is item
            assert geometry.neighbor_finder(tid)(item) == geometry.neighbors(item)
    finally:
        geometry._frame_index = None
check(True, "live geometry after trim, move, restore and deletion")


def strip_pixels(area, cached):
    ratio = c.devicePixelRatioF()
    image = QPixmap(round(c.width()*ratio), round(c.height()*ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        if cached:
            c._paint_strip(painter, area)
        else:
            c._paint_content(painter, area)
        c._paint_head(painter)
    finally:
        painter.end()
    return image.toImage().copy(round(area.x()*ratio), 0, round(area.width()*ratio), image.height())


c.zoom_fit()
assert c.pps < 12
c.update_strip(QRect(HEADER_W, 0, 18, c.height()))
QTest.qWait(30)
check(c._strip_cache is None, "Fit repaints only the damaged area")
for zoom in (26., 14.):
    c.set_zoom(zoom, HEADER_W)
    c.offset = 1.
    c.update()
    for x in (HEADER_W+16, HEADER_W+19, HEADER_W+26, HEADER_W+151):
        s.playhead = c.t_of(x)
        area = QRect(x-9, 0, 20, c.height())
        assert strip_pixels(area, True) == strip_pixels(area, False), (zoom, x)
    c.update()
    assert c._strip_cache is None
s.set_playhead(0)
c.zoom_fit()
check(True, "cached timeline under moving playhead matches original")
# No stale timeout after Stop. Slow/unsupported timers keep the Qt path.
if w._frame_alarm is not None:
    with patch.object(w._frame_alarm, "callback") as callback:
        assert w._frame_alarm.start(.005)
        w.stop()
        QTest.qWait(35)
        assert not callback.called and not w._frame_alarm.armed
        assert w._frame_alarm.start(.003)
        QTest.qWait(80)
        callback.assert_called_once_with()
    with patch.object(w._frame_alarm, "start", return_value=False):
        w._schedule_frame(.015)
        assert w.play_timer.isActive()
        w.play_timer.stop()
    check(True, "frame alarm cancellation, restart and fallback")

c.pending_strips = []
c._ph_t = 0.
c._on_playhead(2. / c.pps)
check(len(c.pending_strips) == 1 and c.pending_strips[0].left() == HEADER_W,
      "near-zero playhead leaves sticky header untouched")
c._on_playhead(100. / c.pps)
check(len(c.pending_strips) == 3 and c.pending_strips[-1].contains(HEADER_W+100, 8),
      "deferred jump damages both old and new positions")
c.pending_strips = None
c.update()
QTest.qWait(80)
panel.grab().save(str(out/"long.png"))
y = int(next(y for t,y,h in c.rows() if t.id == tr.id))
a, z = QPoint(HEADER_W+20, y-15), QPoint(HEADER_W+130, y+29)
QTest.mousePress(c, left, pos=a)
QTest.mouseMove(c, z)
QTest.qWait(50)
check(p.clips[0].id in s.selected, "marquee selects")
inside = c.grab()
inside.save(str(out/"marquee.png"))
QTest.mouseRelease(c, left, pos=z)
QTest.qWait(50)
after = c.grab()
k = inside.devicePixelRatio()
def pixel(im, x, y):
    return im.toImage().pixelColor(round(x*k), round(y*k))
check(all(pixel(inside, x, y+12) == pixel(after, x, y+12)
          for x in range(a.x()+5, z.x()-4, 5)), "no interior brush")
check(any(pixel(inside, a.x()+i, y+8).blue() > 190 for i in (-1,0,1)), "blue outline")
QTest.mouseClick(c, left, pos=a)
check(not s.selected, "blank click clears")
QTest.mouseClick(tabs, left, pos=tabs.tabRect(tabs.currentIndex()).center())
QTest.qWait(50)
check(not tabs.findChildren(QLineEdit), "press never renames")
from editor.playback import StreamReader
from editor.render import image_view
from editor import ffmpeg_utils as fu
s.set_playhead(450.)
for scale in (18., 36., 12.):
    c.set_zoom(scale)
    check(abs(c.x_of(s.playhead)-HEADER_W-(c.width()-HEADER_W)/3)<1.1, "zoom follows playhead")
s.set_playhead(.1)
c.set_zoom(12.)
check(c.offset==0, "zoom clamps at zero")
p.media[p.clips[0].path]=fu.probe(p.clips[0].path)
p.clips[0].duration=1.
w.render_program()
view=w.program.view
assert image_view(view.image)[:,:,:3].any()
w.playing=True
def delayed(reader, time, wait):
    reader.missing=True
    return None
try:
    with patch.object(StreamReader,"frame_at",delayed):
        previous=view.image.cacheKey()
        for rate in (1.,2.,3.,4.):
            w.shuttle=rate
            count=w.program.dropped.count
            w.render_program()
            assert w.program.dropped.count==count+1
            assert w.renderer.stream_events[0]["pending"]
            check(view.image.cacheKey()==previous, "pending frame holds image at "+str(rate))
        s.set_playhead(2.)
        w.render_program()
        check(not image_view(view.image)[:,:,:3].any(), "intentional gap remains black")
finally:
    w.stop()

# Each third reverse window used to evict unplayed frames from the second.
from editor.render import CvReader
from editor.frame_budget import FrameBudget
budget=FrameBudget()
r=CvReader(p.clips[0].path,30.,320,budget)
try:
    for frame in range(195, 2, -1):
        assert r.backward(frame/30.) is not None
        assert r.last_idx==-1, ("unexpected synchronous seek",frame)
        assert budget.total<=budget.limit
finally:
    r.close()
assert budget.total==0
w.s.dirty = False
w.close()
print("FAILS:",len(fail))
sys.exit(bool(fail))
