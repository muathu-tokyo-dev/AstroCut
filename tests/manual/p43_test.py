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

p.width, p.height = 640, 360
c = Clip("shape", p.tracks_of("video")[0].id, 0., 4., shape_w=.8, shape_h=.25)
append_layer(c,"text")
text = c.graphic_layers[-1]
text["style"].update(text="AstroCut", font_size=100)
append_layer(c,"ellipse")
logo = c.graphic_layers[-1]
logo.update(x=-.3, style={"shape":"ellipse", "shape_w":.08, "shape_h":.14, "fill":"#ffc911"})
p.clips.append(c)
s.structure()
s.select([c.id])
s.set_playhead(1.)
pump()
w.graphics_panel.grab().save(str(out / "layers43.png"))
stack = w.graphics_panel.stack
assert not w.graphics_panel.layers.isVisible(), "two competing layer lists"
from PyQt6.QtCore import QPointF, QPoint
view = w.program.view
w.render_program()
pump()
pts = view.layer_pts()
assert pts
item, part, transform, alpha = list(graphics.parts(c, 640, 360, 1.))[1]
inside = np.argwhere(graphics.qimage_to_np(part)[:,:,3] > 200)
y, x = inside[len(inside)//2]
q = transform.map(QPointF(float(x),float(y)))
point = view.from_layer(q.x()/640, q.y()/360, pts).toPoint()
def drag():
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseMove(view, point+QPoint(32,5))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=point+QPoint(32,5))
    pump()

h=s.history.index
drag()
assert text["x"] > 0 and logo["x"] == -.3 and c.pos_x == .5
assert stack.list.currentRow() == 1 and s.active_graphic == (c.id,text["id"])
assert s.history.index == h+1
s.undo()
pump()
c=s.project.clip(c.id)
assert not c.graphic_layers[1].get("x")
stack=w.graphics_panel.stack
stack.list.setCurrentRow(1)
stack.lock()
w.render_program()
pump()
drag()
assert not c.graphic_layers[1].get("x")
stack.lock()
print("PASS Program drag, lock, selection, Undo")
text = c.graphic_layers[1]
attr = "layer:"+text["id"]+":opacity"
c.toggle_animation(attr,0.)
c.set_value(attr,2.,0.)
assert c.value(attr,1.) == .5
stack.list.setCurrentRow(1)
stack.duplicate()
dup=c.graphic_layers[-1]
assert dup["id"]!=text["id"]
copy_attr = "layer:"+dup["id"]+":opacity"
assert c.keyframes[copy_attr] == c.keyframes[attr] and c.keyframes[copy_attr] is not c.keyframes[attr]
stack.move(-1)
assert c.graphic_layers[2] is dup
stack.remove()
assert copy_attr not in c.keyframes and attr in c.keyframes
stack.list.setCurrentRow(0)
stack.list.item(1).setSelected(True)
stack.group()
inner=c.graphic_layers[-1]["group"]
stack.list.item(2).setSelected(True)
stack.group()
assert all(i["group"]!=inner for i in c.graphic_layers)
stack.group()
assert c.graphic_layers[1]["group"]==inner and not c.graphic_layers[0].get("group")
print("PASS independent keys, reorder, deletion and nested group")
logo = c.graphic_layers[-1]
logo.update(pin="Left",aspect=640/360)
def margin(width,height):
    _, img, matrix, _ = list(graphics.parts(c,width,height,1.))[-1]
    return matrix.map(QPointF(0.,0.)).x()/height
assert abs(margin(640,360)-margin(360,640)) < .01
assert graphics.layer(c,640,360,0.) != graphics.layer(c,640,360,2.)
project = s.project
path = str(out / "layers.hcproj")
project.save(path)
loaded = Project.load(path)
def pixels(pr, export, t):
    image, arr = Renderer(export=export).render(pr,t,640,360,transparent=True)
    return arr.copy()
for t in (0.,1.,2.):
    assert np.array_equal(pixels(project,False,t),pixels(loaded,True,t))
assert not np.array_equal(pixels(project,False,0.),pixels(project,False,2.))
print("PASS aspect pin, opacity, alpha, save/load and render")
s.dirty = False
w.close()
print("FAILS: 0")
