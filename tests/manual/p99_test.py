"""P-99. Keyframe lanes and small-display export using mock confirmations."""
import os
import sys
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest

out = Path(sys.argv[2])/"out"/"p99"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"ui.ini")
from editor.mainwindow import MainWindow
from editor.model import Project, Track, Clip
from editor.panels.export import ExportDialog, ExportQueue
from editor.theme import apply_theme
app = QApplication(sys.argv)
apply_theme(app)
q = Project(width=180,height=320)
vi, en = Track("caption","VI"), Track("caption","EN")
q.tracks[:0] = [vi,en]
q.clips = [Clip("text", vi.id,0.,2.,text="Chào Việt Nam"), Clip("text", en.id,0.,2.,text="Hello"),
           Clip("color", q.tracks_of("video")[0].id,0.,2.)]
d = ExportDialog(q,str(out),"Portrait",playhead=.5)
d.tabs.setCurrentIndex(4)
d.captions.setCurrentIndex(d.captions.findData("sidecar"))
d.split_srt.setChecked(True)
for tr, name in ((vi,"vi"),(en,"en")):
    checkbox, field = d.caption_rows[tr.id]
    checkbox.setChecked(True)
    field.setText(name)
d.resize(911,512)
d.show()
QTest.qWait(130)
print("size",d.width(),d.height(),"minimum", d.minimumSizeHint(), "pages",d.pages.size(), flush=True)
d.grab().save(str(out/"small.png"))
data = {"views":[], "graph":[]}
for width,height in ((1366,768),(1920,1080)):
    for scale in (1,1.25,1.5):
        size = round(width/scale), round(height/scale)
        d.resize(*size)
        QTest.qWait(80)
        assert d.size().width()==size[0] and d.height()==size[1],d.size()
        for button in (d.preflight_btn,d.queue_btn,d.export_btn,d.out_link):
            assert not button.visibleRegion().isEmpty() and d.rect().contains(button.mapTo(d,button.rect().center()))
        for n in (0,2,4):
            QTest.mouseClick(d.tabs, Qt.MouseButton.LeftButton, pos=d.tabs.tabRect(n).center())
            assert d.pages.currentIndex()==n and d.pages.height()>=70
        d.view_tabs.setCurrentIndex(0)
        d._render_preview()
        assert not d.preview.img.isNull()
        d.view_tabs.setCurrentIndex(1)
        d._render_preview()
        d.header_scroll.ensureWidgetVisible(d.summary,0,0)
        QTest.qWait(25)
        assert not d.summary.visibleRegion().isEmpty()
        d.header_scroll.verticalScrollBar().setValue(0)
        d.header_scroll.horizontalScrollBar().setValue(0)
        data["views"].append([width,height,scale,*size,d.pages.height(),d.header_scroll.height()])
        d.grab().save(str(out/f"export-{width}-{round(scale*100)}.png"))
queued = []
d.queued.connect(queued.append)
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes), patch.object(
        QMessageBox,"warning",side_effect=AssertionError("Unexpected warning")):
    d.queue_btn.click()
assert len(queued)==1
st = queued[0]
assert dict(st["caption_files"]) == {vi.id:"vi", en.id:"en"},st
queue = ExportQueue(out/"history.json")
queue.add(q, st)
assert queue.jobs[0].st["caption_files"] == st["caption_files"]
queue.persist()
data["captions"] = st["caption_files"]
w = MainWindow()
w.resize(1366,768)
w.show()
QTest.qWait(80)
s = w.s
p = s.project
p.width,p.height = 320,180
tr = p.tracks_of("video")[0]
c = Clip("color",tr.id,0.,5.)
text = Clip("text",tr.id,5.,2.,text="Text")
p.clips = [c,text]
c.keyframes["scale"] = [[i/20, .5, "linear"] for i in range(100)]
for i in range(100):
    c.set_value("scale",i/20,.6+i*.002)
assert len(c.keyframes["scale"])==100
s.structure()
s.select([c.id])
ec = w.effect_controls
ec.setParent(None)
ec.resize(940,590)
ec.show()
ec.activateWindow()
ec.toggle_graph("scale")
QTest.qWait(120)
lanes = ec.lanes
def graph():
    return next(g for key,r,g in lanes.lanes() if key=="scale")
for x in (345,455,380):
    ec.split.setSizes([x,940-x])
    QTest.qWait(40)
    g = graph()
    assert g.width()>100 and g.height()>20
    data["graph"].append([x,g.width(),g.height(),ec.ruler._dx()])
assert len(set(row[2] for row in data["graph"])) == 1
with patch.object(ec,"rebuild",wraps=ec.rebuild) as rebuilds:
    spin = ec.rows["scale"][0]
    scroll = ec.scroll.verticalScrollBar()
    old = scroll.value()
    for i in range(100):
        s.set_playhead(i/20)
        assert abs(c.value("scale", i/20)-(.6+i*.002))<1e-6
    assert not rebuilds.called and spin is ec.rows["scale"][0] and old==scroll.value()
for i in (12,43,72):
    def frame(t):
        s.set_playhead(t)
        w.render_program()
        return w.last_frame.copy()
    assert abs(c.value("scale",(i+.5)/20)-(.601+i*.002))<1e-6
    for t in (i/20,(i+.5)/20):
        raster = frame(t)
        _, ref = w.renderer.render(p,t,*w.program.view.render_size)
        assert np.array_equal(raster,ref)
s.set_playhead(1.)
spin.setFocus()
spin._start_editing()
spin.selectAll()
QTest.keyClicks(spin,"73")
QTest.keyClick(spin,Qt.Key.Key_Return)
QTest.qWait(60)
assert abs(c.value("scale",1.)-.73)<.001, c.value("scale",1.)
keys = c.keyframes["scale"] = [[.6,.7,"bezier"],[2.5,.9,"bezier"],[4.4,.75,"bezier"]]
s.commit()
s.set_playhead(2.5)
lanes.sel = {id(keys[1])}
QTest.qWait(50)
pos = next(pt.toPoint() for k,side,pt,_ in lanes._handles(c,"scale",graph()) if k is keys[1] and side=="o")
idx = s.history.index
QTest.mousePress(lanes,Qt.MouseButton.LeftButton,pos=pos)
assert lanes._drag and lanes._drag["mode"]=="handle"
QTest.mouseMove(lanes,pos+QPoint(8,9))
QTest.mouseRelease(lanes,Qt.MouseButton.LeftButton,pos=pos+QPoint(8,9))
assert s.history.index==idx+1 and keys[1][0]==2.5
ec.grab().save(str(out/"controls.png"))
s.undo()
s.redo()
assert s.project.clip(c.id).keyframes["scale"]==keys
s.select([text.id])
s.set_playhead(5.5)
w.graphics_panel.rebuild()
from PyQt6.QtWidgets import QPlainTextEdit
edit = w.graphics_panel.findChild(QPlainTextEdit)
edit.setPlainText("Chỉnh chữ tiếng Việt")
assert s.project.clip(text.id).text == edit.toPlainText()
s.dirty = False
ec.close()
w.close()
(out/"controls-export.json").write_text(json.dumps(data,indent=2))
print("PASS 100 keys, raster, Bezier, numeric entry, Vietnamese, 6 layouts and queue")
print("FAILS: 0")
