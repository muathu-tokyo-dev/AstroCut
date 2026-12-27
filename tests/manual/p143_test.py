"""Real mouse events through tab split, two-way focus and linked clip transfer."""
import json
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

# The default 800x800 offscreen display shrinks to 533x533 at 150%.
# The second pane's close button must be on screen for Qt hover dispatch.
screen = out / "display.json"
screen.write_text(json.dumps({"windowFrameMargins": False, "screens": [
    {"name": "Editor", "x": 0, "y": 0, "width": 2880, "height": 1620,
     "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1.0}]}))
if screen.resolve().drive.lower() == Path.cwd().drive.lower():
    # Qt splits platform arguments on colons. Use a drive-relative root.
    os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + screen.resolve().as_posix()[2:]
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

# Exercise real widgets, including the second click delivered as a Qt double click.
from editor.timeline import track_h, HEADER_W
from editor.model import Clip, Project
from unittest.mock import patch
from PyQt6.QtWidgets import QFileDialog
s.reset(Project(), None)
s.new_sequence("Timeline sample", fps=60)
c = w.timeline
panel = w.timeline_panel
p = s.project
v1 = p.tracks_of("video")[-1]
p.clips.append(Clip("color", v1.id, 0., 90.))
s.add_track("video")
s.structure()
QTest.qWait(150)
_, y, height = next(row for row in c.rows() if row[0] is v1)
assert height == 26
lock = next(r.center().toPoint() for k,r,_ in c._header_buttons(v1, y, height) if k == "lock")
QTest.mouseClick(c, left, pos=lock)
assert v1.locked
QTest.mouseDClick(c, left, pos=lock)
assert not v1.locked
rail = panel.track_zooms["video"]
drag(rail, QPoint(7,6), QPoint(7,20))
assert track_h(v1) > 26 and track_h(p.tracks_of("audio")[0]) == 26
QTest.mouseDClick(rail, left, pos=QPoint(7,6))
assert track_h(v1) == 26
audio_rail = panel.track_zooms["audio"]
drag(audio_rail, QPoint(7,6), QPoint(7,20))
assert track_h(v1) == 26 and track_h(p.tracks_of("audio")[0]) > 26
QTest.mouseDClick(audio_rail, left, pos=QPoint(7,6))
s.set_playhead(36.)
c.set_zoom(32.)
rail = panel.hbar
knob = QPoint(round(rail.thumb_rect().right()-4), 7)
drag(rail, knob, knob+QPoint(35, 0))
assert abs(c.x_of(36.)-HEADER_W-.4*(c.width()-HEADER_W)) < 1.1
with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")) as choose:
    tree = w.project_panel.tree
    pos = tree.viewport().rect().bottomRight()-QPoint(10,10)
    assert tree.itemAt(pos) is None
    QTest.mouseDClick(tree.viewport(), left, pos=pos)
    QTest.qWait(40)
    assert choose.call_count == 1
text = w.new_item("text")
QTest.qWait(200)
assert text.track_id == p.tracks_of("video")[-2].id
field = w.effect_controls.text_field
assert field.isVisible() and field.hasFocus()
ec = w.effect_controls
assert field.mapTo(ec.body, QPoint()).y() > ec.rows["anchor_y"][0].mapTo(ec.body, QPoint()).y()
field.setPlainText("Game highlights")
QTest.qWait(150)
assert p.synthetic(text.syn_ref)["style"]["text"] == text.text == "Game highlights"
w.render_program()
s.select([])
w.render_program()
QTest.mouseDClick(w.program.view, left, pos=w.program.view.target_rect().center().toPoint())
QTest.qWait(90)
assert s.primary() is text and w.effect_controls.text_field.hasFocus()
w.grab().save(str(out/"text.png"))
assert w.new_item("text", (.5,.2)).track_id == p.tracks_of("video")[-3].id
w._clip_dbl(text.id)
QTest.qWait(150)
assert w.effect_controls.text_field.toPlainText() == text.text
assert w.effect_controls.text_field.hasFocus()
w.grab().save(str(out/"workspace.png"))
from editor import graphics
from editor.panels.text_inspector import Glyph
from PyQt6.QtWidgets import QCheckBox
ins = w.effect_controls.text_inspector
assert ins.c is text
def control(name):
    return next(x for x in ins.findChildren(Glyph) if x.toolTip() == name)
control("Underline").click()
control("All Caps").click()
assert text.text_options["underline"] and text.text_options["caps"] == "all"
next(b for b in ins.findChildren(QCheckBox) if b.accessibleName() == "Enable Stroke").click()
assert text.outline_width == 4
ins.option("uniform", False)
ins.change_prop("text_horizontal", .7)
ins.option("tracking", 35)
before = graphics.layer(text, 960, 540)
assert before and text.text_horizontal == .7
ins.add_layer("Shadow")
ins = w.effect_controls.text_inspector
assert text.shadows and graphics.layer(text, 960, 540).cacheKey() != before.cacheKey()
s.set_playhead(text.start)
ins.animate_text(True)
s.set_playhead(text.start+.25)
ins.field.setPlainText("Second title")
assert graphics.source_text(text, text.start) == "Game highlights"
assert graphics.source_text(text, text.start+.5) == "Second title"
s.set_playhead(text.start)
assert ins.field.toPlainText() == "Game highlights"
snapshot = str(out/"title.hcproj")
p.save(snapshot)
restored = Project.load(snapshot).clip(text.id)
assert restored.text_options == text.text_options and restored.text_horizontal == .7
assert graphics.source_text(restored, restored.start+.5) == "Second title"
print("PASS Text Inspector styling, animation, composite cache and reopen")
copy = s.place_synthetic(text.syn_ref, 55., text.track_id)[0]
assert copy.kind == "text" and copy.text == text.text
s.structure()
for i in range(6):
    s.new_sequence("Long sequence title for test " + str(i))
s.close_tab(p.sequence_ids()[1])
QTest.qWait(150)
ids = panes.open_ids()
assert tabs.count() == len(ids) and not tabs.usesScrollButtons()
assert tabs.tabRect(tabs.count()-1).right() < tabs.width()
path = str(out/"tabs.hcproj")
p.save(path)
s.path = path
s.dirty = False
w.new_project()
assert w.open_project(path, confirm=False)
QTest.qWait(120)
assert panes.open_ids() == ids and s.project.synthetic(text.syn_ref)["style"]["text"] == text.text
print("PASS fast lock, rail, empty Project, text controls, Project graphic and restored tabs")
s.dirty = False
w.close()
QTest.qWait(60)
print("FAILS: 0")
