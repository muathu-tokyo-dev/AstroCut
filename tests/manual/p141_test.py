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
from PyQt6.QtGui import QWheelEvent
for length in (45., 930.4):
    p.clips[0].duration = length
    s.playhead = length * .8
    def wheel(delta):
        app.sendEvent(c, QWheelEvent(QPoint(400, 30).toPointF(), QPoint().toPointF(),
                                    QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                                    Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False))
    c.set_zoom(90.)
    for _ in range(65):
        wheel(-120)
    floor = c.pps
    assert abs(b.thumb_rect().width() - b._span()) < .01 and c.offset == 0
    wheel(-120)
    assert c.pps == floor and panel.zoom.value() == 0
    pt = QPoint(round(b.thumb_rect().right()-2), 7)
    drag(b, pt, pt-QPoint(2, 0))
    assert c.pps > floor and b.thumb_rect().width() < b._span()-1
    wheel(-120)
    wheel(120)
    assert abs(c.pps - floor*1.2) < .001
    check(True, "Ctrl-wheel and handles share the same zoom limit")
s.playhead = 0.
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
    if idx.window:
        for when in (-.01, 0., .5, 1., 2.5, 3.0000000001, 50., 119.99):
            for margin in (0., .33, 1.):
                active = {geometry.clips[-1].id, geometry.clips[0].id, "retired"}
                visible = [x for x in expected if x.start-margin <= when+1e-9 < x.end+margin]
                assert idx.visible(tid, when, margin) == visible
                soon = [x for x in geometry.clips if x.id in active or
                        (x.end + margin > when and x.start <= when+1.5+margin)]
                assert idx.cuts(when, when+1.5, margin, active) == soon
        assert not idx.visible(tid, 200, 0.)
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
# Fit must retain Qt's exact transform, including fractional DPR seams.
from PyQt6.QtGui import QImage
from editor.panels.monitors import FrameView
import numpy as np

fit = FrameView()
fit.resize(861, 451)
fit.image = QImage(960, 540, QImage.Format.Format_RGB32)
colors = np.frombuffer(fit.image.bits().asarray(fit.image.sizeInBytes()), np.uint8).reshape(-1, 4)
colors[:, :3] = np.random.default_rng(23).integers(0, 256, (len(colors), 3), dtype=np.uint8)
colors[:, 3] = 255
for ratio in (1., 1.25, 1.5, 1.75, 2.):
    def present(bounded):
        im = QImage(round(fit.width()*ratio), round(fit.height()*ratio), fit.image.format())
        im.setDevicePixelRatio(ratio)
        im.fill(0)
        painter = QPainter(im)
        try:
            fit.paint_base(painter, bounded=bounded)
            assert not painter.hasClipping()
        finally:
            painter.end()
        return im
    assert present(True) == present(False), ratio
check(True, "bounded Fit matches full Qt raster at five scale factors")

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
    # Simulate a delayed native notification without depending on OS load.
    w.playing = True
    w._next_frame_time = None
    with patch.object(w, "_tick", side_effect=w.stop) as tick:
        w._schedule_frame(.04)
        assert w._frame_alarm.armed and w.play_timer.isActive()
        w.play_timer.timeout.emit()
        w._frame_alarm._ready()
        assert not w._frame_alarm.armed and not w.play_timer.isActive()
        tick.assert_called_once()
    w.playing = True
    w._next_frame_time = None
    with patch.object(w, "_tick", side_effect=w.stop) as tick:
        w._schedule_frame(.04)
        with patch("editor.playback.time.monotonic", return_value=w._frame_alarm._due-.01):
            w._frame_alarm._on_wake()
            tick.assert_not_called()
        w._frame_alarm._due = 0.
        w._frame_alarm._on_wake()
        w._frame_alarm._ready()
        tick.assert_called_once()
        assert w._frame_alarm._dispatcher is None
    # A pending Windows message must return to the event loop immediately.
    alarm = w._frame_alarm
    w.playing = True
    w._next_frame_time = None
    try:
        w._schedule_frame(.015)
        w._schedule_frame(.015)
        with (patch.object(alarm, "_wait", return_value=1) as wait,
              patch.object(alarm, "callback") as called,
              patch("editor.playback.time.monotonic", return_value=alarm._due-.005)):
            alarm._idle()
            wait.assert_called_once()
            called.assert_not_called()
            wait.return_value = 0
            alarm._idle()
            called.assert_called_once()
    finally:
        w.stop()
    from unittest.mock import Mock
    api = Mock()
    alarm = w._frame_alarm
    with patch.object(alarm, "_avrt", api):
        for handle in (123, None):
            api.reset_mock()
            api.AvSetMmThreadCharacteristicsW.return_value = handle
            w.playing = True
            w._next_frame_time = None
            w._schedule_frame(.02)
            w._schedule_frame(.02)
            api.AvSetMmThreadCharacteristicsW.assert_called_once()
            with patch.object(w, "_tick", side_effect=ValueError("interrupted")):
                try:
                    w._play_timeout()
                except ValueError as exc:
                    assert str(exc) == "interrupted"
                else:
                    raise AssertionError("tick was not dispatched")
            w.stop()
            if handle:
                api.AvRevertMmThreadCharacteristics.assert_called_once_with(handle)
            else:
                api.AvRevertMmThreadCharacteristics.assert_not_called()
            assert alarm._task is None and not alarm.armed and not w.play_timer.isActive()
    check(True, "frame alarm cancellation, restart and fallback")

# Slow first composites must not advance audio before the first picture.
order = []
w.playing = True
w.shuttle = 1.
try:
    with (patch.object(w, "_begin"), patch.object(w, "_schedule_frame"),
          patch.object(w, "render_program", side_effect=lambda: order.append("prepare")),
          patch.object(w.live, "start", side_effect=lambda *args: order.append("audio")),
          patch.object(w.program.view, "isVisible", return_value=True),
          patch.object(w.program.view, "repaint", side_effect=lambda: order.append("paint"))):
        w._begin_live()
        assert order == ["prepare", "audio", "paint"]
        assert not w._defer_program_paint
finally:
    w.stop()
check(True, "live start prepares the first composite before the audio clock")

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
        stale_pixels = image_view(view.image)[:, :, :3].copy()
        previous=view.image.cacheKey()
        for rate in (1.,2.,3.,4.):
            w.shuttle=rate
            count=w.program.dropped.count
            w.render_program()
            assert w.program.dropped.count==count+1
            assert w.renderer.stream_events[0]["pending"]
            check(view.image.cacheKey()==previous, "pending frame holds image at "+str(rate))
        # A decoder that already delivered a frame can return stale pixels
        # instead of None when its queue misses the next presentation.
        def stale(reader, time, wait):
            reader.delivered = reader.missing = True
            return stale_pixels

        with patch.object(StreamReader, "frame_at", stale):
            for rate in (2., 3., 4., 8.):
                w.shuttle = rate
                count = w.program.dropped.count
                w.render_program()
                assert w.program.dropped.count == count + 1
                assert w.renderer.stream_events[0]["late"]
                check(view.image.cacheKey() == previous, "late frame holds image at " + str(rate))
        s.set_playhead(2.)
        w.render_program()
        check(not image_view(view.image)[:,:,:3].any(), "intentional gap remains black")
finally:
    w.stop()

# Keep the full-rate stream on an odd sampling phase, but never reuse
# a different stride or silently change the decoder's actual stride.
clip = p.clips[0]
media = p.media[clip.path]
old_fps = media.fps
try:
    media.fps = 60.
    renderer = w.renderer
    renderer.shuttle_stride = 1
    ready = renderer._stream(p, clip)
    ready.delivered = True
    ready.frames.extend((i, bytes([i])) for i in range(6))
    ready.eof = True
    renderer.shuttle_stride = 2
    assert renderer._stream(p, clip) is ready and ready.stride == 1
    assert [ready.frame_at(i / 60, 0) for i in (1, 3, 5)] == [bytes([i]) for i in (1, 3, 5)]
    renderer.shuttle_stride = 3
    assert renderer._stream(p, clip) is not ready
    check(True, "1x to 2x consumes exact queued frames without reopening the decoder")
finally:
    media.fps = old_fps
    w.renderer.stop_streams()

# Reaching zero from a fractional reverse start must not loop forever.
w.shuttle = -3.
w.playing = True
w.play_t0 = .113
with patch.object(w, "_now", return_value=0.):
    w._tick()
assert not w.playing and w.s.playhead == 0.
w.shuttle = 1.
check(True, "reverse stops at zero from a fractional start")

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
# Moving the trim bracket must update both ends without repainting intervening clips.
from PyQt6.QtGui import QRegion
proj = c.pr
track = proj.tracks_of("video")[-1]
items = [Clip("video", track.id, 2.*i, 2., path=p.clips[0].path) for i in range(80)]
saved = proj.clips
proj.clips = items
c._index_rows()
c.zoom_fit()
s.playhead = 0.
c.clear_strip()


def rail_image(previous=None, dirty=None):
    image = previous.copy() if previous is not None else QPixmap(c.size())
    if previous is None:
        image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        if dirty is None:
            c.render(painter)
        else:
            c.render(painter, dirty.boundingRect().topLeft(), dirty)
    finally:
        painter.end()
    return image


def hover_pixels(previous, change, key, head=False):
    with patch.object(c, "update", wraps=c.update) as damage:
        change(key)
    region = QRegion()
    for call in damage.call_args_list:
        assert len(call.args) == 1 and call.args[0].width() <= 32, call
        region |= QRegion(call.args[0])
    assert not region.isEmpty()
    if head:
        region |= QRegion(QRect(HEADER_W, 0, 18, c.height()))
    with patch.object(c, "_paint_clip", wraps=c._paint_clip) as draw:
        partial = rail_image(previous, region)
        assert draw.call_count < 40, draw.call_count
    whole = rail_image()
    assert partial.toImage() == whole.toImage(), key
    return whole


try:
    image = rail_image()
    for key in [(items[4].id, "l"), (items[70].id, "r"), None]:
        image = hover_pixels(image, c._set_hover_edge, key, head=True)
    items[5].trans_in = {"type": "dissolve", "dur": .6}
    c._index_rows()
    image = rail_image()
    for key in [(items[5].id, "in"), None]:
        image = hover_pixels(image, c._set_hover_transition, key)
    with patch.object(c, "update") as damage:
        c._damage_hover(("removed", "l"))
        damage.assert_called_once_with()
finally:
    proj.clips = saved
    c._index_rows()
check(True, "sparse bracket and transition updates match full redraw across distant clips")
w.s.dirty = False
w.close()
print("FAILS:",len(fail))
sys.exit(bool(fail))
