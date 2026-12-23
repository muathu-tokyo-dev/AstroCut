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



from editor import track_matte as tm,preview
from editor.model import Track
from editor.render import Renderer
from editor.panels.delivery import preflight
from PyQt6.QtWidgets import QComboBox
import numpy as np
p.width,p.height=320,180
matte,subject=p.tracks_of("video")
base=Track("video","Base")
p.tracks.append(base)
bottom=Clip("color",base.id,0.,2.,fill="#0000ff")
red=Clip("color",subject.id,0.,2.,fill="#ff0000")
key=Clip("color",matte.id,0.,1.,fill="#ffffff")
p.clips.extend([bottom,red,key])
s.structure()
s.select([red.id])
def hook(d):
    box=d.findChildren(QComboBox)[0]
    box.setCurrentIndex(box.findData(matte.id))
    d.accept()
w._seq_dialog_hook=hook
tm.configure(w)
assert red.track_matte["track"]==matte.id and not tm.valid(p,key,subject.id)
assert Project.from_dict(p.to_dict()).clip(red.id).track_matte==red.track_matte
def show(t=0.):
    images=[]
    for export in (False,True):
        r=Renderer(export=export)
        im,arr=r.render(p,t,320,180)
        images.append(arr.copy())
        r.clear()
    np.testing.assert_array_equal(*images)
    return images[0]
for a in (0.,.5,1.):
    key.opacity=a
    np.testing.assert_allclose(show()[90,160], [255*(1-a),0,255*a,255],atol=1)
assert show(1.5)[0,0,0]==255
red.track_matte.update(luma=True)
key.fill="#808080"
np.testing.assert_allclose(show()[90,160],[127,0,128,255],atol=1)
old=show()
p.tracks[0],p.tracks[1]=p.tracks[1],p.tracks[0]
np.testing.assert_array_equal(old,show())
red.track_matte["reverse"]=True
assert show(1.5)[0,0,2]==255
grad=np.broadcast_to(np.arange(256,dtype=np.uint8)[None,:,None],(2,256,4)).copy()
grad[:,:,3]=255
result=np.full_like(grad,255)
tm.apply(result,grad,red.track_matte)
np.testing.assert_array_equal(result[0,:,0],255-np.arange(256))
w.timeline._delete_track(matte)
assert p.track(matte.id)
p.tracks.remove(matte)
assert any("track matte" in x for x in preflight(p))
p.tracks.insert(0,matte)
key.kind="text"
key.text="MATTE"
key.font_size=180
key.keyframes["pos_x"]=[[0.,.3,"linear"],[1.,.7,"linear"]]
red.track_matte.update(luma=False,reverse=False)
assert not np.array_equal(show(0.),show(.8))
def signature():
    return list(preview.spans(p,{}))
sig=signature()
key.text="OTHER"
assert sig!=signature()
s.select([c.id for c in p.clips])
nest=s.nest_selected("Keyed")
assert nest and not np.array_equal(show(0.),show(.8))

s.dirty=False
w.close()
from unittest.mock import patch
from editor import native_core as core, track_matte

if core._lib is not None:
    rng = np.random.default_rng(63)
    layer, mask = [rng.integers(0, 256, (67, 101, 4), np.uint8) for _ in range(2)]
    for luma in (True, False):
        for reverse in (True, False):
            old, new = layer.copy(), layer.copy()
            with patch.object(core, "_lib", None):
                track_matte.apply(old, mask, dict(luma=luma, reverse=reverse))
            assert core.matte(new, mask, luma, reverse) == 1
            assert np.array_equal(new, old)
    assert not core.matte(layer[:, ::2], mask[:, ::2], True, True)
    print("PASS native Track Matte Key")
print("FAILS: 0")
