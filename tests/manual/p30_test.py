"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")
from editor import graphics
from editor.render import Renderer
from editor.panels.graphic_layers import append_layer
from PyQt6.QtWidgets import QPlainTextEdit
import numpy as np
w.set_workspace("Graphics")
QTest.qWait(100)
pump()
assert w.save_as_workspace("Review 1")
assert not w.save_as_workspace("Review 1")
assert not w.save_as_workspace("Review/2")
w.set_workspace("Editing")
w.set_workspace("Review 1")
pump()
assert w.settings.value("workspace")=="Review 1" and w.docks["graphics"].isVisible()
dock=w.docks["graphics"]
dock.setFloating(True)
dock.move(50000,50000)
w._recover_docks()
pump()
assert dock.frameGeometry().intersects(w.screen().availableGeometry())
w.set_workspace("Review 1",reset=True)
QTest.qWait(100)
pump()
p.width,p.height=640,360
v=Clip("text",p.tracks_of("video")[0].id,0.,4., text="This is a long line of words for paragraph text")
p.clips.append(v)
s.structure()
s.select([v.id])
pump()
old=graphics.layer(v,640,360)
v.paragraph_width=.25
assert graphics.layer(v,640,360).height()>old.height()
box=w.graphics_panel.stack
box.add("rect")
box.add("ellipse")
assert len(v.graphic_layers)==3
box.move(-1)
assert v.graphic_layers[1]["style"]["shape"]=="ellipse"
box.list.item(0).setSelected(True)
box.group()
assert v.graphic_layers[1]["group"]==v.graphic_layers[2]["group"]
box.list.groups[v.graphic_layers[1]["group"]].setCheckState(0,Qt.CheckState.Unchecked)
assert all(graphics.inherited(v,i,"hidden") for i in v.graphic_layers[1:])
box.add("path")
w._mask_drawn(v.id,[[.2,.2],[.6,.8],[.3,.6]])
assert not v.mask and v.graphic_layers[-1]["style"]["shape"]=="path"
append_layer(v,"text")
assert Project.from_dict(p.to_dict()).clips[0].graphic_layers==v.graphic_layers
def pixels(export):
    r=Renderer(export=export)
    img,arr=r.render(p,1.,640,360)
    return arr.copy()
assert np.array_equal(pixels(True),pixels(False)) and pixels(True).max()>0
w.graphics_panel.rebuild()
pump()
te=w.graphics_panel.findChild(QPlainTextEdit)
te.setFocus()
te.selectAll()
QTest.keyClicks(te,"vmt")
assert te.toPlainText()=="vmt" and s.tool=="select"
assert w.graphics_panel.width() >= w.width()*.22
w.resize(1560,920)
w.show_panel("graphics")
QTest.qWait(100)
assert w.graphics_panel.width()>=352, (dock.geometry(),dock.isFloating(),w.graphics_panel.geometry())
w.graphics_panel.grab().save(str(out/"layers30.png"))
s.dirty = False
w.close()
print("FAILS: 0")
