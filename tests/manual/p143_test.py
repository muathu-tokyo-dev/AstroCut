"""Real mouse events through tab split, two-way focus and linked clip transfer."""
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out/p143"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1820, 1030)
w.show()
s, panes = w.s, w.sequence_panes
s.reset(Project(), None)
rough = s.project.seq_id
s.rename_sequence(rough, "Rough")
src = str(out.parent.parent/"sample.mp4")
s.ensure_media(src)
s.place_media(src, 1., None, 1., 3.)
s.structure()
main = s.new_sequence("Main")
s.switch_sequence(rough)
QTest.qWait(300)
tabs = w.timeline_panel.seq_tabs
left = Qt.MouseButton.LeftButton


def drag(widget, a, b):
    QTest.mousePress(widget, left, pos=a)
    QTest.mouseMove(widget, a+QPoint(12, 0))
    QTest.mouseMove(widget, b)
    QTest.mouseRelease(widget, left, pos=b)
    QTest.qWait(120)


def tab(i):
    return tabs.tabRect(i).center()


def to(widget, dest, pt):
    return widget.mapFromGlobal(dest.mapToGlobal(pt))


def where(canvas, kind, seconds):
    track = canvas.pr.tracks_of(kind)[-1 if kind == "video" else 0]
    y = next(y+h//2 for t,y,h in canvas.rows() if t.id == track.id)
    return QPoint(round(canvas.x_of(seconds)), int(y))


print("open", panes.open_ids(), tabs.count(), flush=True)
assert tabs.count() == 2
QTest.mousePress(tabs, left, pos=tab(0))
QTest.mouseMove(tabs, tab(1))
assert panes.hint.isVisible() and panes.hint.text() == "Reorder"
zone = QPoint(panes.width()//5, panes.height()//2)
QTest.mouseMove(tabs, to(tabs, panes, zone))
assert not panes.hint.isVisible()
QTest.mouseRelease(tabs, left, pos=to(tabs, panes, zone))
assert not panes.other
drag(tabs, tab(0), tab(1))
assert tabs.tabData(1) == rough
s.sequencesChanged.emit()
assert tabs.tabData(1) == rough
for edge in ("Left", "Right", "Top", "Bottom"):
    point = panes.rect().center()
    if edge in ("Left", "Right"):
        point.setX(8 if edge == "Left" else panes.width()-8)
    else:
        point.setY(8 if edge == "Top" else panes.height()-8)
    drag(tabs, tab(tabs.currentIndex()), to(tabs, panes, point))
    print(edge, panes.other, panes.sizes(), flush=True)
    assert panes.other == main and panes.shadow.canvas.pr.seq_id == main
    assert panes.indexOf(panes.primary) == int(edge in ("Right", "Bottom"))
    assert (panes.orientation() == Qt.Orientation.Vertical) == (edge in ("Top","Bottom"))
    assert min(panes.sizes()) > 40
    panes.setSizes([450, 550])
    QTest.qWait(80)
    assert panes.sizes()[0] < panes.sizes()[1]
    if edge == "Left":
        target = panes.shadow.seq_tabs
        dest = to(tabs, target, target.tabRect(0).center())
        QTest.mousePress(tabs, left, pos=tab(0))
        QTest.mouseMove(tabs, dest)
        assert panes.hint.isVisible() and panes.hint.text() == "Join"
        assert panes.hint.rect().contains(panes.hint.mapFromGlobal(tabs.mapToGlobal(dest)))
        w.grab(panes.geometry().translated(panes.mapTo(w, QPoint())-panes.pos())).save(str(out/"join.png"))
        QTest.mouseRelease(tabs, left, pos=dest)
        QTest.qWait(120)
        assert not panes.other and not panes.hint.isVisible() and tabs.count() == 2
    elif edge != "Bottom":
        drag(tabs, tab(0), to(tabs, panes, panes.rect().center()))
        assert not panes.other and tabs.count() == 2
c, other = panes.live.canvas, panes.shadow.canvas
assert len(c.pr.clips) == 2
before = c.pr._pack_active()
s.project.packed[main]["tracks"][-2]["locked"] = True
panes.refresh()
QTest.qWait(60)
drag(c, where(c,"video",2.), to(c,other,where(other,"video",3.)))
assert c.pr.seq_id == rough and c.pr._pack_active() == before and not other.pr.clips
print("PASS locked audio blocks whole transfer")
s.project.packed[main]["tracks"][-2]["locked"] = False
panes.refresh()
QTest.qWait(50)
drag(c, where(c,"video",2.), to(c,other,where(other,"video",3.)))
print("transfer", c.pr.seq_id, [(x.kind,x.start,x.in_point,x.duration) for x in c.pr.clips], flush=True)
assert c.pr.seq_id == main and c.pr.packed[rough] == before
v,a = sorted(c.pr.clips,key=lambda x:x.kind,reverse=True)
assert (v.kind,a.kind) == ("video","audio") and v.link_id == a.link_id and v.link_id
assert v.link_id != before["clips"][0]["link_id"]
assert all(abs(x.start-2.) <= .04 and x.duration == 2. and x.in_point == 1.
           and c.pr.track(x.track_id).kind == x.kind for x in (v,a))
s.undo()
QTest.qWait(50)
assert not c.pr.clips and c.pr.packed[rough] == before
s.redo()
QTest.qWait(100)
assert len(c.pr.clips) == 2 and c.pr.packed[rough] == before
panes.grab().save(str(out/"stacked.png"))
print("PASS linked copy, trim and undo/redo")
point = where(other,"video",2.)
QTest.mousePress(other, left, pos=point)
# The original widget retains the grab but is now in the other slot.
QTest.mouseRelease(other, left, pos=to(other,c,point))
QTest.qWait(100)
assert c.pr.seq_id == rough and len(s.selected) == 2
print("PASS direct focus and selection")
panes.split(main, "Right")
QTest.qWait(150)
panes.grab().save(str(out/"parallel.png"))
# Drag straight from the initially inactive Rough pane back to Main.
point = where(other, "video", 2.)
QTest.mousePress(other, left, pos=point)
assert c.pr.seq_id == rough
end = where(other, "video", 1.)
QTest.mouseMove(other, end)
QTest.mouseRelease(other, left, pos=end)
QTest.qWait(100)
assert c.pr.seq_id == main and len(c.pr.clips) == 4 and c.pr.packed[rough] == before
s.undo()
QTest.qWait(80)
assert c.pr.seq_id == main and len(c.pr.clips) == 2
print("PASS drag from inactive pane")
path = str(out/"roundtrip.hcproj")
s.project.save(path)
loaded = Project.load(path)
assert len(loaded.seq_data(main)["clips"]) == len(loaded.seq_data(rough)["clips"]) == 2
button = panes.shadow.seq_tabs.tabButton(0, tabs.ButtonPosition.RightSide)
assert panes.other == rough and button.text() == "×"
def red_area():
    shot = button.grab().toImage()
    return sum(shot.pixelColor(x,y).red() > 165 and shot.pixelColor(x,y).green() < 70
               for x in range(shot.width()) for y in range(shot.height()))
QTest.mouseMove(tabs, tab(0))
assert red_area() == 0
QTest.mouseMove(button, button.rect().center())
QTest.qWait(40)
assert red_area() > 100
panes.grab().save(str(out/"hover.png"))
QTest.mouseMove(tabs, tab(0))
QTest.qWait(40)
assert red_area() == 0
QTest.mouseClick(button, left)
QTest.qWait(50)
assert not panes.other and tabs.count() == 1
s.reset(loaded, path)
QTest.qWait(80)
assert tabs.count() == 2 and not panes.other
print("PASS close, restore, save and reopen")
s.dirty = False
w.close()
QTest.qWait(60)
print("FAILS: 0")
