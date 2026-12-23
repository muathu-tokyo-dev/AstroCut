"""P-95. Exercise the real dock separator with pointer events at six logical viewport sizes."""
import json
import os
import sys
from pathlib import Path
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QTabBar, QToolButton
out = Path(sys.argv[2])/"out"/"p95"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"p95.ini")
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Clip
from editor import ffmpeg_utils as fu

app = QApplication(sys.argv)
apply_theme(app)
report = []


def settle():
    QTest.qWait(120)
    for _ in range(4):
        app.processEvents()


def drag(w, end):
    tl = w.docks["timeline"]
    start = QPoint(tl.x()+tl.width()//2, tl.y()-3)
    target = w.childAt(start) or w
    assert target is w.chrome.divider
    QTest.mouseMove(target, target.mapFrom(w, start))
    QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(w, start))
    for i in range(1, 7):
        QTest.mouseMove(target, target.mapFrom(w, QPoint(start.x(), round(start.y()+(end-start.y())*i/6))), 6)
    QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(w, QPoint(start.x(), end)))
    settle()


def shot(w, state):
    name = w.settings.value("workspace", "Editing")
    geometry = {k:list(d.geometry().getRect()) for k,d in w.docks.items() if not d.visibleRegion().isEmpty()}
    print(name, state, geometry, flush=True)
    report.append(dict(workspace=name, state=state, size=[w.width(), w.height()], geometry=geometry))
    report[-1].update(scale=sc, physical=[width, height], font=app.font().family(),
                      dpi=w.logicalDpiX(), divider=w.chrome.divider.height(),
                      workspaceHeight=w._ws_bar.height())
    if sc == 1 and width == 1366:
        assert w.grab().save(str(out/f"{name}-{state}.png"))


w = MainWindow()
w.resize(1366, 768)
w.show()
settle()
src = str(Path(sys.argv[2])/"sample.mp4")
w.s.project.media[src] = fu.probe(src)
w.s.project.clips.append(Clip("video", w.s.project.tracks_of("video")[0].id, 0., 5., path=src))
w.s.commit()
w.s.structure()
w.s.set_playhead(2.)
w.render_program()
state = w.s.project.to_dict()
for name in ("Graphics", "Editing"):
    for width, height in ((1366, 768), (1920, 1080)):
        for sc in (1, 1.25, 1.5):
            w.resize(round(width/sc), round(height/sc))
            w.set_workspace(name, reset=True)
            settle()
            tl, left, top = (w.docks[k] for k in ("timeline", "project", "program"))
            old, split = tl.y(), tl.x()
            shot(w, "before")
            assert top.geometry().bottom()+6 == tl.y()
            tools, meters = w.docks["tools"], w.docks["meters"]
            assert tools.x() == left.width()+5
            assert tl.x() == tools.geometry().right()+6
            assert meters.x() == tl.geometry().right()+6
            assert tools.y() == tl.y() == meters.y()
            assert tools.height() == tl.height() == meters.height()
            assert tl.height() >= 120
            drag(w, w.height()-2)
            shot(w, "down")
            assert tl.height() <= 36 and left.height() <= 36
            assert tl.x() == split and top.geometry().bottom()+6 == tl.y()
            assert left.geometry().bottom() == tl.geometry().bottom()
            assert w.chrome.divider.isVisible()
            assert tl._title_widget.isVisible()
            if name == "Editing":
                bar = next(b for b in w.findChildren(QTabBar) if b.parentWidget() is w and b.isVisible()
                           and b.tabText(b.currentIndex()) == left.windowTitle())
                btn = bar.tabButton(bar.currentIndex(), QTabBar.ButtonPosition.RightSide)
                assert btn.isVisible() and bar.rect().contains(btn.geometry().center())
                btn.menu().aboutToShow.emit()
                assert btn.menu().actions()
                if bar.sizeHint().width() > bar.width()+1:
                    overflow = bar.findChild(QToolButton, "DockTabOverflow")
                    assert overflow.isVisible() and bar.rect().contains(overflow.geometry())
                    overflow.menu().aboutToShow.emit()
                    assert len(overflow.menu().actions()) == bar.count()
            drag(w, old-3)
            shot(w, "up")
            assert abs(tl.y()-old) <= 2 and tl.x() == split
            assert w.s.project.to_dict() == state
    w.resize(1366, 768)
    w.set_workspace(name, reset=True)
    settle()
    drag(w, w.height()-2)
    w.save_layout()
    drag(w, 420)
    w.set_workspace(name, reset=True)
    settle()
    print("restored saved", tl.height(), flush=True)
    assert tl.height() <= 36
    w.s.dirty = False
    w.close()
    settle()
    w = MainWindow()
    w.resize(1366, 768)
    w.show()
    settle()
    print("reopened", name, w.docks["timeline"].height(), flush=True)
    assert w.docks["timeline"].height() <= 36
    drag(w, 420)
    assert w.docks["timeline"].height() >= 200
    w.factory_layout()
    settle()
    assert w.docks["timeline"].height() >= 120
    assert w.docks["project"].x() < w.docks["timeline"].x()
    if name == "Graphics":
        w.s.project.media[src] = fu.probe(src)
        w.s.project.clips.append(Clip("video", w.s.project.tracks_of("video")[0].id, 0., 5., path=src))
        w.s.commit()
        w.s.structure()
        w.s.set_playhead(2.)
        w.render_program()
        state = w.s.project.to_dict()
w.close()
(out/"layout.json").write_text(json.dumps(report, indent=2))
print("PASS Graphics and Editing, six sizes, bottom drag, tabs, reopen, reset")
print("FAILS: 0")
