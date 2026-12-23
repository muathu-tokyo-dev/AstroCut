"""UI round 2: Explorer drop on Project panel, timeline min height, monitor zoom, click-to-seek, render bar.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "ui2_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor import timeline as tl
from editor import ffmpeg_utils as fu

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", src], check=True)
drop_dir = os.path.join(out, "drop_folder")
os.makedirs(drop_dir, exist_ok=True)
wav = os.path.join(drop_dir, "tone.wav")
if not os.path.exists(wav):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", wav], check=True)
open(os.path.join(drop_dir, "notes.txt"), "w").close()

w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s, pr = w.s, w.s.project

# --- 1. drop files from Explorer on the Project panel (grid and list views, real event routing)
pp = w.project_panel
def explorer_drop(view, paths):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p) for p in paths])
    vp = view.viewport()
    pos = QPointF(vp.width() / 2, vp.height() / 2)
    enter = QDragEnterEvent(pos.toPoint(), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, enter)
    ok = enter.isAccepted()
    move = QDragMoveEvent(pos.toPoint(), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, move)
    drop = QDropEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, drop)
    pump()
    return ok
pp.stack.setCurrentIndex(0)
pump()
check(explorer_drop(pp.grid, [src]), "icon view accepts an Explorer drag")
check(os.path.normpath(src) in {os.path.normpath(p) for p in pr.media}, "file dropped on icon view is imported")
pp.stack.setCurrentIndex(1)
pump()
check(explorer_drop(pp.tree, [drop_dir]), "list view accepts an Explorer drag")
check(wav in [os.path.normpath(p) for p in pr.media] or any(p.endswith("tone.wav") for p in pr.media),
      "folder drop imports the media inside it")
check(not any(p.endswith("notes.txt") for p in pr.media), "non-media files in the folder are skipped")
pp.stack.setCurrentIndex(0)

# --- 2. timeline panel can shrink, so the monitors can be dragged down
mh = w.docks["timeline"].minimumSizeHint().height()
check(mh < 200, f"timeline dock minimum height is small ({mh}px)")

# --- 3. monitor zoom levels
s.place_media(src, 0.0)
s.structure()
w.request_render()
pump(40)
pv = w.program.view
names = [w.program.zoom.itemText(i) for i in range(w.program.zoom.count())]
check(names[:1] == ["Fit"] and "100%" in names and "25%" in names, f"program zoom list: {names}")
for combo in (w.source.zoom, w.program.zoom, w.program.quality):
    check(all(combo.itemData(i, Qt.ItemDataRole.TextAlignmentRole) == Qt.AlignmentFlag.AlignCenter
              for i in range(combo.count()) if combo.itemText(i)), "monitor choices centered")
for mon in (w.source, w.program):
    combo = mon.zoom
    check(combo.itemText(0) == "Fit" and not combo.model().index(1, 0).flags() & Qt.ItemFlag.ItemIsSelectable,
          "Fit is separated from percentages")
    for factor in (8., 16.):
        combo.setCurrentIndex(combo.findData(factor))
        check(mon.view.zoom == factor, f"{mon.windowTitle()} supports {factor*100:.0f}%")
    combo.showPopup()
    pump()
    popup = combo.view().window()
    edge = combo.mapToGlobal(combo.rect().bottomLeft()).y()
    if combo.screen().availableGeometry().bottom()-edge >= 80:
        check(popup.y() > edge, "zoom opens below the control even at 1600%")
    combo.hidePopup()
    combo.setCurrentIndex(0)
fit = pv.target_rect()
w.program.zoom.setCurrentIndex(names.index("100%"))
pump(40)
r = pv.target_rect()
check(abs(r.width() - pr.width) < 1, f"100% = sequence width ({r.width():.0f} vs {pr.width})")
check(pv.image is not None and pv.image.width() >= min(pr.width, 1280) - 2, "100% renders at full detail")
w.program.zoom.setCurrentIndex(names.index("25%"))
pump(20)
check(abs(pv.target_rect().width() - pr.width * 0.25) < 1, "25% zoom")
# middle-drag pan at 400%
w.program.zoom.setCurrentIndex(names.index("400%"))
pump(20)
r0 = pv.target_rect()
c0 = QPointF(pv.width() / 2, pv.height() / 2)
for typ, pos, btn in ((QEvent.Type.MouseButtonPress, c0, Qt.MouseButton.MiddleButton),
                      (QEvent.Type.MouseMove, c0 + QPointF(120, 40), Qt.MouseButton.NoButton),
                      (QEvent.Type.MouseButtonRelease, c0 + QPointF(120, 40), Qt.MouseButton.MiddleButton)):
    ev = QMouseEvent(typ, pos, pos, btn, btn if typ != QEvent.Type.MouseMove else Qt.MouseButton.MiddleButton,
                     Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(pv, ev)
pump()
r1 = pv.target_rect()
check(abs((r1.x() - r0.x()) - 120) < 1 and abs((r1.y() - r0.y()) - 40) < 1, "middle-drag pans the zoomed view")
pv.grab().save(os.path.join(out, "ui2_zoom400.png"))
w.program.zoom.setCurrentIndex(0)
pump(20)
check(abs(pv.target_rect().width() - fit.width()) < 1, "back to Fit")
w.open_in_source(src)
pump(20)
w.source.zoom.setCurrentIndex(names.index("50%"))
pump(10)
check(abs(w.source.view.target_rect().width() - 640) < 1, "source monitor 50% of 1280 = 640")
w.source.zoom.setCurrentIndex(0)

# Monitor controls and focus routing
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QListWidget
from editor.recent import settings

source = w.source
w.show_panel("source")
pump()
before = s.playhead
left = Qt.MouseButton.LeftButton
QTest.mouseClick(source.tc, left)
QTest.keyClicks(source.tc.field, "0120")
QTest.keyClick(source.tc.field, Qt.Key.Key_Return)
check(source.tc.text() == "00:00:01:20", "compact source timecode")
QTest.keyClick(source, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
check(source.tc.text() == "00:00:01:25" and s.playhead == before, "step five frames only in Source")
QTest.keyClick(source, Qt.Key.Key_J)
QTest.keyClick(source, Qt.Key.Key_J)
check(source.playing and source.rate == -2 and not w.playing, "Source reverse shuttle")
QTest.keyClick(source, Qt.Key.Key_K)
check(not source.playing, "K stops source")
source.set_marks(1, 4)
ruler = source.scrub
ruler.window_range(0, 5)
check(source.dur.text() == "00:00:03:00" and ruler.bar.end == 5, "marked duration and ruler zoom")
QTest.mousePress(ruler, left, pos=QPoint(round(ruler._x(1)), 16))
pt = QPoint(round(ruler._x(2)), 16)
QTest.mouseMove(ruler, pt)
QTest.mouseRelease(ruler, left, pos=pt)
check(abs(source.in_pt-2) < .04 and source.out_pt == 4, "drag In bracket")
ruler.bar.fitRequested.emit()
check(ruler.bar.end == ruler.duration, "reset ruler")
QTest.keyClick(source, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
check(source.in_pt == source.out_pt == -1, "clear source range")
source.btn_safe.click()
check(source.btn_safe.isChecked() and not w.program.btn_safe.isChecked(), "independent safe margins")
source.btn_safe.click()
def hide_first():
    dlg = app.activeModalWidget()
    dlg.findChild(QListWidget).item(0).setCheckState(Qt.CheckState.Unchecked)
    dlg.accept()
QTimer.singleShot(0, hide_first)
source.transport.plus.click()
check(source.transport.buttons["in"].isHidden() and "in" not in settings().value("monitors/source").split(",")
      and "in" in w.program.transport.order, "independent button editor")
settings().remove("monitors/source")
w.program.set_marks(1, 3)
pump()
check(w.program.dur.text() == "00:00:02:00" and source.in_pt == -1, "program range")
w.program.set_marks(-1., -1.)
pump()

# --- 4. click on empty timeline space moves the playhead
cv = w.timeline
cv.set_zoom(60)
pump()
s.add_track("video")
cv.update_height()
pump()
V = {t.name: t for t in pr.tracks}
y = cv.ruler_y() + 10                   # the playhead moves on the time ruler (empty tracks: rectangle select)
x = cv.x_of(5.0)
s.snapping = False
for typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
    ev = QMouseEvent(typ, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(cv, ev)
pump()
check(abs(s.playhead - 5.0) < 0.05, f"click on the ruler at 5s moves playhead ({s.playhead:.2f})")
s.select([pr.clips[0].id])
x2 = cv.x_of(6.5)
for typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
    px = x if typ == QEvent.Type.MouseButtonPress else x2
    ev = QMouseEvent(typ, QPointF(px, y), QPointF(px, y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(cv, ev)
pump()
check(abs(s.playhead - 6.5) < 0.05, f"drag on the ruler scrubs ({s.playhead:.2f})")
yv = next(ty + h / 2 for t, ty, h in cv.rows() if t.name == "V3")
for typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
    QApplication.sendEvent(cv, QMouseEvent(typ, QPointF(x, yv), QPointF(x, yv), Qt.MouseButton.LeftButton,
                                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
pump()
check(not s.selected, "click on empty space still deselects")
s.snapping = True

# --- 5. render bar levels
pr.clips.clear()
s.place_media(src, 0.0)                       # 0-8 plain
s.structure()
segs = tl.render_segments(pr)
check(segs == [(0.0, 8.0, 1)], f"unrendered plain clip = yellow: {segs}")
v1 = next(c for c in pr.clips if c.kind == "video")
v1.lumetri = {"exposure": 0.5}
check(tl.render_segments(pr) == [(0.0, 8.0, 1)], "clip with color correction = yellow")
v1.mask = {"shape": "ellipse"}
v1.blend = "screen"
check(tl.render_segments(pr) == [(0.0, 8.0, 2)], "three effects stacked = red")
v1.lumetri, v1.mask, v1.blend = {}, None, "normal"
pr.clips.append(Clip("text", V["V2"].id, 2.0, 2.0))
check(tl.render_segments(pr) == [(0.0, 8.0, 1)], "unrendered two-layer composite stays yellow")
pr.clips.append(Clip("adjust", V["V3"].id, 2.0, 1.0))
segs = tl.render_segments(pr)
check([lv for _, _, lv in segs] == [1, 2, 1], f"adjustment layer + 3 layers = red only there: {segs}")
audio_only = [c for c in pr.clips if c.kind == "audio"]
check(all(not (c.start <= 9 < c.end) for c in audio_only), "sanity")

w.docks["timeline"].show()
pump(30)
w.grab().save(os.path.join(out, "ui2_full.png"))

print(f"FAILS: {len(fails)}")
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
