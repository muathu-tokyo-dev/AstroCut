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



import cv2, numpy as np
from editor import tracking
from editor.model import MASK_DEFAULT
from copy import deepcopy
from unittest.mock import patch
rng=np.random.default_rng(66)
def movie(name,images):
    path=str(out/(name+".avi"))
    enc=cv2.VideoWriter(path,cv2.VideoWriter_fourcc(*"MJPG"),20,(320,180))
    for frame in images:
        enc.write(frame)
    enc.release()
    return path
def blank():
    return np.zeros((180,320,3),np.uint8)
tile=rng.integers(40,210,(40,40,3),dtype=np.uint8)
frames=[]
for i in range(40):
    f=blank()
    if not 20<=i<28:
        tr=cv2.getRotationMatrix2D((20,20),.12*i,1.)
        f[70:110,40+2*i:80+2*i]=cv2.warpAffine(tile+i,tr,(40,40))
    frames.append(f)
path=movie("light",frames)
box=(60/320,.5,48/320,48/180)
loss=[]
rows=tracking.track(path,0,1.95,box,lost=lambda t,score:loss.append(t))
error=max(abs(r[1]*320-(60+i*2)) for i,r in enumerate(rows))
print("max center error px",error,"early stops",int(len(rows)<20),"/1","keys after loss",len(rows[20:]))
assert len(rows)==20 and error<2 and loss==[1.]
frames=[]
for i in range(10):
    f=blank()
    for x in (80+i*8,128-i*8):
        f[80:96,x:x+16]=tile[:16,:16]
    frames.append(f)
why=[]
dupes=tracking.track(movie("cross",frames),0,.45,(88/320,88/180,16/320,16/180),reason=why.append)
assert len(dupes)<=3 and why,(dupes,why)
s.import_files([path])
c=s.place_media(path,0,None,audio=False,vtrack=p.tracks_of("video")[0].id)[0]
c.mask=dict(MASK_DEFAULT,x=box[0],y=.5,w=box[2],h=box[3])
s.select([c.id])
s.commit()
def wait():
    for i in range(400):
        QTest.qWait(10)
        if not w.tracking(c.id):return
    assert False
s.set_playhead(0.)
assert w.track_mask(c.id,single=True)
wait()
assert abs(s.playhead-.05)<.001
assert w.track_mask(c.id,True,single=True)
wait()
assert s.playhead==0
s.set_playhead(.6)
w.protect_mask(c)
c.key_at("mask:x",.6)[1]=84/320
s.set_playhead(.3)
c.keyframes["mask:x"].insert(2,[.3,72/320])
w.protect_mask(c)
assert w.track_mask(c.id,both=True)
wait()
assert c.key_at("mask:x",.6)[1]==84/320 and not c.key_at("mask:x",.65)
assert c.key_at("mask:x",.55) and c.key_at("mask:x",.1)
assert Project.from_dict(p.to_dict()).clip(c.id).mask==c.mask
c.clear_mask()
c.mask=dict(MASK_DEFAULT,shape="path",pts=[[.15,.4,0.,.01,.03,.01],[.25,.4],[.2,.6]])
s.commit()
original=deepcopy(c)
real=tracking.track
calls=[]
def cancel(*args):
    calls.append(1)
    if len(calls)==2:
        w._track_jobs[c.id][1].set()
    return real(*args)
with patch.object(tracking,"track",cancel):
    assert w.track_mask(c.id,both=True)
    wait()
assert len(calls)==2 and original==c
s.set_playhead(c.end-.05)
assert not w.track_mask(c.id,single=True)
s.set_playhead(.3)
w.protect_mask(c)
assert c.key_at("mask:pts",.3)[1]==original.mask["pts"]
s.undo()
assert s.project.clip(c.id)==original
s.redo()
assert s.project.clip(c.id).mask["protected"]==[.3]

# Draw and track an effect mask independently of an existing opacity path.
from PyQt6.QtWidgets import QPushButton
from editor.render import Renderer
p=s.project
c=p.clip(c.id)
s.select([c.id])
s.set_playhead(.3)
s.set_tool("select")
opacity=deepcopy(c.mask)
opacity_keys=deepcopy(c.keyframes)
w.apply_effect_to(c, "vfx:invert")
ec=w.effect_controls
w.docks["effect_controls"].show()
ec.rebuild()
pump()
ec.left.findChild(QPushButton, "FxDrawMask").click()
v=w.program.view
w.render_program()
pump()
pts=v.layer_pts()
assert pts and s.tool=="pen"
def click(x,y):
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v.from_layer(x,y,pts).toPoint())
for x,y in [(48,66),(96,66),(96,114),(48,114),(48,66)]:
    click(x/320,y/180)
e=c.effects[0]
fid=e["id"]
assert len(e["mask"]["pts"])==4 and c.mask==opacity
assert s.mask_focus==(c.id,fid)
s.set_tool("pen")
q=v.from_layer(*e["mask"]["pts"][0],pts).toPoint()
QTest.mouseClick(v,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,pos=q)
assert len(e["mask"]["pts"][0])==4 and c.mask==opacity
before=deepcopy(c)
assert w.track_mask(c.id,both=True,effect_id=fid)
wait()
attr=f"fx:{fid}:mask:pts"
assert c.mask==opacity and all(c.keyframes[k]==val for k,val in opacity_keys.items())
keys=c.keyframes[attr]
assert len(keys)==20 and max(abs(row[1][0][0]*320-(36+40*row[0])) for row in keys)<3
assert len(keys[0][1][0])==4
tracked=deepcopy(c)
s.undo()
assert s.project.clip(c.id)==before
s.redo()
assert s.project.clip(c.id)==tracked
saved=str(out/"tracked.hcproj")
s.project.save(saved)
again=Project.load(saved)
assert again.clip(c.id).keyframes[attr]==keys
for export in (False, True):
    renderer=Renderer(export=export)
    image, pixels=renderer.render(again,.4,320,180)
    assert pixels[:,:,:3].any()
    renderer.clear()
print("Effect path tracked, Opacity preserved, undo/redo, save/reopen and render OK")

s.dirty=False
w.close()
print("FAILS: 0")
