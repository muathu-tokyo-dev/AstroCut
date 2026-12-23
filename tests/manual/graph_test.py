"""Value and velocity graphs in Effect Controls. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "graph_settings.ini")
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
s = w.s
c = Clip("color", s.project.tracks_of("video")[-1].id, 0, 5)
keys = c.keyframes["scale"] = [[.6, 1., "bezier"], [2.5, 1.6, "bezier"], [4.4, 1.2, "bezier"]]
s.project.clips.append(c)
s.select([c.id])
s.structure()
s.set_playhead(1.6)
ec = w.effect_controls
ec.setParent(None)
ec.resize(900, 610)
ec.show()
ec.toggle_graph("scale")
ec.split.setSizes([345, 555])
L = ec.lanes
QTest.qWait(60)

def graph():
    return next(g for attr, lane, g in L.lanes() if attr == "scale")

def point(kind):
    return next(pt.toPoint() for attr, k, pt, where in L.key_points(c)
                if k is keys[1] and where == kind)

def drag(start, dx, dy, cancel=False):
    end = start + QPoint(dx, dy)
    QTest.mousePress(L, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(L, end)
    pump()
    if cancel:
        QTest.keyClick(L, Qt.Key.Key_Escape)
    QTest.mouseRelease(L, Qt.MouseButton.LeftButton, pos=end)
    QTest.qWait(30)

check(ec.axes["scale"].isVisible(), "left readout")
check((graph().height(), L.vel_rect(graph()).height()) == (64, 60), "compact Scale graphs")
h = s.history.index
g = graph()
v = L.vel_rect(g)
top = L._vel_scale("scale")
check(not L.signed_velocity and L._vy(v, -.5, top) == L._vy(v, .5, top) < L._vy(v, 0, top),
      "speed rises for both directions")
check(L._drag_speed(0, 8, v.height(), top, L._direction(keys, 1, "o")) < 0, "falling segment keeps sign")
ec.grab().save(os.path.join(out, "controls.png"))
rotation = next(lane for attr, lane, _ in L.lanes() if attr == "rotation")
check(rotation.top() > v.bottom(), f"rotation below speed graph {rotation.top()} > {v.bottom()}")
check(ec.axes["scale"].mapTo(L.parentWidget(), QPoint()).y() >=
      ec.rows["scale"][0].mapTo(L.parentWidget(), QPoint()).y() + ec.rows["scale"][0].height(),
      "graph readout below control row")
from PyQt6.QtGui import QFont, QFontMetrics
from editor import theme
font = QFont(theme.UI_FONT)
font.setPixelSize(10)
metrics = QFontMetrics(font)
for c.duration in (5, 600, 72000):
    ticks = list(ec.ruler.ticks(metrics, c))
    labels = [(x, metrics.horizontalAdvance(text)) for x, _, text in ticks if text]
    check(len(labels) >= 2 and all(x + width + 12 <= y for (x, width), (y, _) in zip(labels, labels[1:])),
          f"separated timecodes at {c.duration}s")
    check(sum(not major for _, major, _ in ticks) > 20, "minor ticks")
c.duration = 5
L.set_signed_velocity(True)
drag(QPoint(int(g.center().x()), round(g.bottom()+6)), 0, 35)
check(graph().height() == g.height()+35 and L.vel_rect(graph()).height() == v.height(), "resize value only")
v = L.vel_rect(graph())
edge = QPoint(int(v.center().x()), round(v.bottom()+5))
drag(edge, 0, 24, True)
check(L.vel_rect(graph()).height() == v.height(), "Esc restores graph height")
drag(edge, 0, 24)
check(L.vel_rect(graph()).height() == v.height()+24 and h == s.history.index, "resize speed without undo")
ec.toggle_graph("scale")
ec.toggle_graph("scale")
QTest.qWait(35)
check(L.vel_rect(graph()).height() == v.height()+24, "height survives collapse")
drag(point("graph"), 64, -12)
check(keys[1][1] > 1.6 and keys[1][0] == 2.5, "value drag leaves time fixed")
value = keys[1][1]
drag(point("vel"), 55, -15)
check(keys[1][:2] == [2.5, value] and Clip.key_speed(keys, 1, "o") > 0, "velocity point changes speed only")
check(h + 2 == s.history.index, "one undo per drag")
hp = next(pt for k, side, pt, _ in L._vel_handles(c, "scale", graph()) if k is keys[1] and side == "o")
QTest.mousePress(L, Qt.MouseButton.LeftButton, pos=hp.toPoint())
QTest.mouseMove(L, hp.toPoint() + QPoint(42, -18))
pump()
check(L._drag["mode"] == "vel" and all(graph().contains(pt) for _, _, pt, _ in L._handles(c, "scale", graph())),
      "value control points remain reachable during a steep speed edit")
QTest.keyClick(L, Qt.Key.Key_Escape)
QTest.mouseRelease(L, Qt.MouseButton.LeftButton, pos=hp.toPoint())
pump()
s.set_playhead(2.5)
seen = []
L._velocity_hook = lambda cur: seen.append(cur)
axis = ec.axes["scale"]
QTest.mouseDClick(axis, Qt.MouseButton.LeftButton, pos=QPoint(axis.width()-30, axis.height()-45))
check(seen and "i" in seen[0] and "o" in seen[0], "numeric velocity editor from readout")
drag(point("lane"), 30, 0)
check(keys[1][0] > 2.5, "marker above graph still retimes")
ec.resize(545, 540)
QTest.qWait(40)
keys[:] = [[1., 1.4, "bezier"], [1.01, 1., "bezier"], [3., 1., "hold"], [4., 1.5, "linear"]]
s.commit()
pump()
check(L._vel_scale("scale") > 55 and graph().width() > 0, "negative speed peak between close keys in narrow panel")
check(not ec.grab().isNull(), "paint Hold discontinuity at narrow width")
# A linked A/V selection adds audio sections and can compress the graph
# over the editable field even when the graph alone fits in the viewport.
from editor import ffmpeg_utils as fu
src = os.path.join(scratch, "sample.mp4")
p = Project()
p.media[src] = fu.probe(src)
video = Clip("video", p.tracks_of("video")[-1].id, 0., 5., path=src, link_id="av")
video.keyframes["pos_x"] = [[0., .5, "linear"], [2., .625, "linear"], [4., .5, "linear"]]
p.clips.extend([video, Clip("audio", p.tracks_of("audio")[0].id, 0., 5., path=src, link_id="av")])
ec.toggle_graph("scale")
s.reset(p, None)
s.select([video.id])
s.structure()
s.set_playhead(2.)
ec.toggle_graph("pos_x")
for height, delta in ((356, 0), (449, 64), (556, -80)):
    ec.resize(798, height)
    axis = ec.axes["pos_x"]
    L.resize_graph("pos_x", 0, (axis.value_h, axis.velocity_h), delta)
    QTest.qWait(0)
    spin = ec.rows["pos_x"][0]
    if delta > 0:
        check(axis.mapTo(ec, QPoint()).y() >= spin.mapTo(ec, QPoint()).y() + spin.height(),
              "Position X clear on first layout pass after graph growth")
    QTest.qWait(40)
    check(axis.mapTo(ec, QPoint()).y() >= spin.mapTo(ec, QPoint()).y() + spin.height(),
          "graph clears Position X at height " + str(height))
    for fraction in (.2, .5, .8):
        pt = spin.mapTo(ec, QPoint(spin.width() // 2, int(spin.height() * fraction)))
        check(ec.childAt(pt) is spin.lineEdit(), "Position X receives the click at " + str(fraction))
ec.close()
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
