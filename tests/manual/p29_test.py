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
import cv2
import numpy as np
from editor import effects, tracking, fx_presets
from editor.render import Renderer
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QToolButton
p.width,p.height=320,180
tid=p.tracks_of("video")[-1].id
v=Clip("color",tid,0.,2.,fill="#ff0000")
b=Clip("color",tid,2.,2.,fill="#0000ff")
p.clips.extend([v,b])
s.structure()
def frame(export):
    r=Renderer(export=export)
    img,arr=r.render(p,2.,320,180)
    return arr.copy()
for typ in ("clock_wipe","radial_wipe","dip_color","zoom"):
    b.trans_in=dict(type=typ,dur=1.,before=.5,params={"color":"#00ff00","center_x":25.})
    a=frame(False)
    assert np.array_equal(a,frame(True)),typ
    if typ=="dip_color":
        assert a[80,80,1]>245
    if "wipe" in typ:
        assert a[...,0].max()>245 and a[...,2].max()>245
a=np.full((3,3,4),255,np.uint8)
params=effects.new_effect("levels","a")["params"]
params["red_out_white"]=0
assert tuple(effects.levels(a,params,1.)[0,0]) == (255,255,0,255)
g=np.random.default_rng(42).integers(0,255,(160,160),dtype=np.uint8)
g2=cv2.warpAffine(g,cv2.getRotationMatrix2D((80,80),-5,1.06),(160,160))
scale,angle=tracking.similarity(g,g2,(.5,.5,.6,.6))
assert abs(scale-1.06)<.03 and abs(angle-5)<1
s.select([v.id])
s.set_playhead(.5)
pts=[QPointF(x,y) for x,y in ((0,0),(200,0),(200,100),(0,100))]
for typ,num in (("crop",8),("corner_pin",4)):
    v.effects=[effects.new_effect(typ,"effect")]
    w.effect_controls.rebuild()
    pump()
    button=next(x for x in w.effect_controls.findChildren(QToolButton) if x.text()=="Edit on Program" and x.isVisibleTo(w.effect_controls))
    s.geometry_focus=None
    button.setChecked(False)
    button.click()
    assert len(w.program.view.fx_handles(v,pts))==num
    w.program.view._drag=dict(mode="fx",focus=s.geometry_focus,pts=pts,keys=("left","top") if num==8 else ("ul_x","ul_y"))
    w.program.view.mouseMoveEvent(type("Event",(),{"position":lambda self:QPointF(20,20)})())
    w.program.view.mouseReleaseEvent(None)
    assert v.effects[0]["params"]["left" if num==8 else "ul_x"]==10
w.effect_controls.fx_set_mask("effect","path")
w._mask_drawn(v.id,[[0,0],[1,0],[0,1]])
assert not v.mask and v.effects[0]["mask"]["shape"]=="path"
assert fx_presets.save("Studio/Color/Custom",v,["effect"])
w.effects.build()
assert w.effects.folder_item("Presets/Studio/Color")
s.dirty = False
w.close()
print("FAILS: 0")
