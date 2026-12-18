"""P-36 Source and Program Monitor during playback, like Premiere Pro 2021. argv: app_dir scratch_dir
Wrench menu: Playback Resolution and Paused Resolution apart (a stop draws the paused one), Show Dropped Frame
Indicator (green, yellow once frames were skipped, the count in the tooltip, a click or the next playback resets
it), Show Rulers / Show Guides / Lock Guides / Add Guide… / Clear Guides. Guides: dragged out of a ruler, moved,
dragged off the picture to remove them, undoable, kept with the sequence, never in the rendered picture. Changing
the resolution or proxies keeps the playhead and the timecode."""
import os
import sys
import time
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"p36-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.theme import apply_theme
from editor import ffmpeg_utils as fu

app = QApplication(sys.argv)
apply_theme(app)
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def pump(ms=40):
    QTest.qWait(ms)
    for _ in range(5):
        app.processEvents()


src = str(Path(sys.argv[2]) / "sample.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", src], check=True)
w = MainWindow()
w.resize(1600, 940)
w.show()
pump(150)
s = w.s
pr = s.project
pr.width, pr.height = 1920, 1080
pr.media[src] = fu.probe(src)
v1 = pr.tracks_of("video")[-1]
pr.clips.append(Clip("video", v1.id, 0.0, 8.0, path=src))
s.commit()
s.structure()
pump(200)
pm = w.program

# ---------------------------------------------------------------- wrench menu
pm._fill_settings()
menu = pm.settings_menu
top = [a.text() for a in menu.actions()]
subs = {a.text(): [x.text() for x in a.menu().actions()] for a in menu.actions() if a.menu()}
check(subs.get("Playback Resolution") == ["Full", "1/2", "1/4", "1/8"] and subs.get("Paused Resolution") ==
      ["Full", "1/2", "1/4", "1/8"], f"Playback Resolution and Paused Resolution ({subs})")
check({"Show Dropped Frame Indicator", "Show Rulers", "Show Guides", "Lock Guides", "Add Guide…", "Clear Guides"}
      <= set(top), f"indicator, rulers and guides in the wrench menu ({top})")
check([pm.quality.itemText(i) for i in range(pm.quality.count())] == ["Full", "1/2", "1/4", "1/8"],
      "the monitor's Select Playback Resolution")

# ---------------------------------------------------------------- playback vs paused resolution
s.set_playhead(2.0)
pm.quality.setCurrentIndex(2)          # 1/4 while playing
pm.paused_quality.setCurrentIndex(0)   # Full when stopped
pump(150)
w.render_program()
paused_size = pm.view.render_size
tc0 = pm.tc.text() if hasattr(pm.tc, "text") else None
w.shuttle = 1.0
w.play()
pump(300)
playing_size = pm.view.render_size
w.stop()
pump(200)
w.render_program()
stop_t = s.playhead
check(playing_size[0] < paused_size[0] and pm.view.render_size == paused_size,
      f"1/4 while playing, Full again on the frame it stops on ({playing_size} / {paused_size} -> {pm.view.render_size})")
pm.paused_quality.setCurrentIndex(1)
pump(150)
w.render_program()
check(abs(pm.view.render_size[0] - paused_size[0] / 2) <= 2 and s.playhead == stop_t,
      f"Paused Resolution 1/2 redraws the same frame smaller ({pm.view.render_size})")
pm.paused_quality.setCurrentIndex(0)
t_before = s.playhead
label = pm.tc.text() if hasattr(pm.tc, "text") else ""
pm.quality.setCurrentIndex(1)
pm.proxy.toggle()
pump(150)
pm.proxy.toggle()
pump(150)
check(s.playhead == t_before and (pm.tc.text() if hasattr(pm.tc, "text") else "") == label,
      "changing the resolution or proxies keeps the playhead and the timecode")
w2 = MainWindow()
check(w2.program.quality.currentIndex() == 1 and w2.program.paused_quality.currentIndex() == 0,
      "both resolutions are remembered")
w2.s.dirty = False
w2.close()
w2.deleteLater()

# ---------------------------------------------------------------- dropped frame indicator
ind = pm.dropped
check(not ind.isVisible(), "the indicator is off by default (as in Premiere)")
ind.set_enabled(True)
pump()
check(ind.isVisible(), "Show Dropped Frame Indicator shows it")
ind.reset()
for i in (10, 11, 12, 15, 16):
    ind.frame(i)
check(ind.count == 2 and "Dropped Frames: 2" in ind.toolTip(), f"frames skipped are counted ({ind.count}, {ind.toolTip()!r})")
img = ind.grab().toImage()
c = QColor(img.pixel(8, 8))
check(c.red() > 200 and c.green() > 150 and c.blue() < 100, f"yellow once frames were dropped ({c.name()})")
ind.click()
img = ind.grab().toImage()
c = QColor(img.pixel(8, 8))
check(ind.count == 0 and c.green() > 150 and c.red() < 120, f"a click resets it to green ({c.name()})")
# real playback that cannot keep up: frames are dropped and counted, the next playback starts at 0
real = w.render_program
w.render_program = lambda: (time.sleep(0.12), real())
s.set_playhead(1.0)
w.shuttle = 1.0
w.play()
pump(1200)
w.stop()
w.render_program = real
slow_count = ind.count
check(slow_count > 3, f"a slow playback drops frames ({slow_count})")
w.shuttle = 1.0
w.play()
check(ind.count == 0 and ind.last is None, f"the next playback starts again ({ind.count})")
w.stop()
pump()
src_ind = w.source.dropped
check(not src_ind.isVisible() and hasattr(w.source, "_fill_settings"), "the Source monitor has its own indicator")
w.source._fill_settings()
check("Show Dropped Frame Indicator" in [a.text() for a in w.source.settings_menu.actions()], "…in its wrench menu")

# ---------------------------------------------------------------- guides
g = pm.view.guides
pm.view.update()
pump()
pm.add_guide(("h", 540))
check(pr.settings.get("guides") == [{"o": "h", "pos": 540.0}], "Add Guide… keeps it with the sequence")
s.undo()
pump()
pr = s.project
check(not pr.settings.get("guides") and not g.items(), "Undo removes it")
s.redo()
pump()
pr = s.project
check(pr.settings.get("guides") == [{"o": "h", "pos": 540.0}] and len(g.items()) == 1, "Redo brings it back")
g.set_option("show_rulers", True)
pm.zoom.setCurrentIndex(0)
pump(100)
view = pm.view
r = view.target_rect()
# drag a vertical guide out of the left ruler to x = 960 (the middle of the frame)
start = QPoint(8, int(r.center().y()))
end = QPoint(int(r.x() + r.width() / 2), int(r.center().y()))
QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
QTest.mouseMove(view, end)
QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
pump()
guides = g.items()
check(len(guides) == 2 and guides[1]["o"] == "v" and abs(guides[1]["pos"] - 960) <= 1920 / r.width() + 1,
      f"a guide dragged out of the ruler ({guides})")
shot = view.grab().toImage()
gx = int(g.to_view(guides[1], r))
px = QColor(shot.pixel(gx, int(r.y() + r.height() * 0.3)))
check(px.blue() > 200 and px.green() > 150 and px.red() < 80, f"guides are drawn over the picture ({px.name()})")
_, arr = w.renderer.render(pr, s.playhead, 640, 360)
col = arr[100, 320]
check(not (col[0] > 200 and col[1] > 150 and col[2] < 80 and arr[100, 300][0] < 200),
      "…and never in the rendered picture (export)")
# move it, then drag it off the picture
p0 = QPoint(gx, int(r.y() + r.height() * 0.3))
p1 = QPoint(gx + 40, p0.y())
QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
QTest.mouseMove(view, p1)
QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
pump()
moved = g.items()[1]["pos"]
check(moved > 960 + 20, f"a guide dragged moves ({moved})")
g.set_option("locked", True)
p2 = QPoint(int(g.to_view(g.items()[1], r)), p0.y())
QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)
QTest.mouseMove(view, QPoint(p2.x() + 60, p2.y()))
QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(p2.x() + 60, p2.y()))
pump()
check(g.items()[1]["pos"] == moved, "Lock Guides: they stay put")
g.set_option("locked", False)
gone = QPoint(int(r.right() + 30), p0.y())
QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)
QTest.mouseMove(view, gone)
QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, gone)
pump()
check(len(g.items()) == 1, "dragged off the picture: removed")
g.set_option("show_guides", False)
shot = view.grab().toImage()
y = int(g.to_view(g.items()[0], r))
px = QColor(shot.pixel(int(r.center().x()), y))
check(not (px.blue() > 200 and px.green() > 150 and px.red() < 80), "Show Guides off hides them")
g.set_option("show_guides", True)
g.clear()
check(not g.items(), "Clear Guides")
g.set_option("show_rulers", False)

s.dirty = False
w.close()
pump()
print(f"FAILS: {len(fails)}")
for m in fails:
    print("  - " + m)
sys.exit(1 if fails else 0)
