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



from editor.panels.graphic_layers import LayerStack,append_layer
from editor.graphics import ancestors,inherited,layer,parts
c=Clip("text",p.tracks_of("video")[0].id,0.,2.,text="Base")
p.clips.append(c)
for kind in ("ellipse","rect","text","rect","ellipse"):
    append_layer(c,kind)
s.structure()
stack=LayerStack(s,c)
tree=stack.list
tree.setCurrentRow(0)
tree.item(1).setSelected(True)
stack.group()
a=tree.currentItem().gid
tree.item(2).setSelected(True)
stack.group()
b=tree.currentItem().gid
tree.item(3).setSelected(True)
stack.group()
outer=tree.currentItem().gid
assert ancestors(c.graphic_layers[-1])==[outer,b,a]
assert tree.groups[a].parent() is tree.groups[b]
stack.rename("Three")
assert tree.groups[outer].text(0)=="Three"
before=layer(c,640,360,0.)
h=s.history.index
tree.groups[outer].setExpanded(False)
assert before==layer(c,640,360,0.) and h==s.history.index
tree.groups[outer].setExpanded(True)
assert not stack.drop(tree.groups[outer],tree.groups[a])
for item in c.graphic_layers:
    item["x"]=.3 if item.get("group") else -.3
c.graphic_layers[-1]["hidden"]=True
visible=layer(c,640,360,0.)
tree.groups[outer].setCheckState(0,Qt.CheckState.Unchecked)
assert len(list(parts(c,640,360,0.)))==2
assert visible!=layer(c,640,360,0.)
tree.groups[outer].setCheckState(0,Qt.CheckState.Checked)
assert c.graphic_layers[-1]["hidden"]
tree.setCurrentItem(tree.groups[outer])
stack.lock()
assert inherited(c,c.graphic_layers[-2],"locked")
assert not stack.drop(tree.groups[a],None)
stack.lock()
assert stack.drop(tree.groups[a],None)
assert tree.groups[a].parent() is None
assert stack.drop(tree.groups[a],tree.groups[outer])
assert tree.groups[a].parent() is tree.groups[outer]
key="layer:"+c.graphic_layers[-1]["id"]+":opacity"
c.keyframes[key]=[[0,.2],[1,.8]]
tree.setCurrentItem(tree.groups[outer])
stack.duplicate()
assert len({x["id"] for x in c.graphic_layers})==len(c.graphic_layers)
assert len(c.keyframes)==2 and len(tree.groups)==6
assert next(v for k,v in c.keyframes.items() if k!=key) is not c.keyframes[key]
path=str(out/"groups.hcproj")
p.save(path)
assert Project.load(path).clip(c.id).graphic_groups==c.graphic_groups
stack.deleteLater()

s.dirty=False
w.close()
print("FAILS: 0")
