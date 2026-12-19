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



from editor.panels.folder_links import Scan
from editor import ffmpeg_utils as fu
from unittest.mock import patch
import copy, shutil, cv2, numpy as np

root = out/"found"
paths = []
for i in range(100):
    name = "take.mp4" if i < 2 else f"item{i}.png"
    folder = f"Bin{i}"
    old = str(out/"old"/folder/name)
    new = root/folder/name
    new.parent.mkdir(parents=True,exist_ok=True)
    if i < 2:
        shutil.copyfile(src,new)
        info = fu.probe(str(new))
    else:
        cv2.imwrite(str(new),np.zeros((12,16,3),np.uint8))
        if i == 2:
            still = fu.probe(str(new))
        info = copy.deepcopy(still)
        info.fps = 5
    info.path, info.bin, info.offline = old, folder, True
    p.media[old] = info
    paths.append(old)
a,b = paths[:2]
p.media[a].proxy = str(out/"missing_proxy.mp4")
p.media[a].poster = .25
p.media[a].markers = [{"t":.25,"name":"Point"}]
p.subclips.append(dict(path=b,id="sub",name="Part",**{"in":.1,"out":.5}))
clip = Clip("video",p.tracks_of("video")[0].id,0.,1.,path=a,takes=[b])
clip.keyframes["opacity"]=[[0,.2],[.7,.8]]
p.clips.append(clip)
s.structure()
s.select([clip.id])
nest = s.nest_selected("Nested")
s.check_offline()
from PyQt6.QtWidgets import QFileDialog, QDialog, QTreeWidget, QDialogButtonBox
from editor.panels.folder_links import locate
from editor.panels.media_links import inspect_links
from types import SimpleNamespace
wav = str(out/"music.wav")
fu.run([fu.FFMPEG,"-v","error","-y","-i",src,"-vn",wav],check=True)
audio = fu.probe(wav)
audio.fps = 17
assert inspect_links(SimpleNamespace(media={"missing.wav":audio}),[("missing.wav",wav)],False,mixed=True)
base = s.history.index
def review(dialog):
    for _ in range(300):
        QTest.qWait(30)
        button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply)
        if button.isEnabled():
            break
    tree = dialog.findChild(QTreeWidget)
    assert tree.topLevelItemCount()==4
    assert all(tree.topLevelItem(i).checkState(0)==Qt.CheckState.Unchecked for i in range(4))
    dialog.reject()
    return QDialog.DialogCode.Rejected
def show_dialog(dialog):
    dialog.show()
    return review(dialog)
with patch.object(QFileDialog,"getExistingDirectory",return_value=str(root)), patch.object(QDialog,"exec",show_dialog):
    assert not locate(w,[a,b],False,w)
assert s.history.index == base
cancel = Scan(p,paths,root,False)
cancel.start()
cancel.requestInterruption()
assert cancel.wait(10000) and s.history.index == base
scan = Scan(p,paths,root,False)
original = fu.probe
def probe(path):
    if path.endswith(".png"):
        item = copy.deepcopy(still)
        item.path = path
        return item
    return original(path)
with patch.object(fu,"probe",side_effect=probe):
    scan.start()
    assert scan.wait(30000)
assert not scan.error and len(scan.rows)==102, scan.error
assert all(r[3] and r[2]!="Ready" for r in scan.rows[:4]), scan.rows[:4]
assert Path(scan.rows[0][1]).parent.name=="Bin0" and Path(scan.rows[2][1]).parent.name=="Bin1"
def refused(indices, project=p):
    try:
        scan.apply(s,project,indices)
    except ValueError:
        assert s.history.index==base and a in p.media
        return
    raise AssertionError("Should reject stale or duplicate rows")
refused([0,1])
refused([0,3])
refused([0],Project())
Path(a).parent.mkdir(parents=True,exist_ok=True)
Path(a).touch()
refused([4,0])
Path(a).unlink()
target = Path(scan.rows[-1][1])
st = target.stat()
os.utime(target,ns=(st.st_atime_ns,st.st_mtime_ns+2000000000))
refused([0,101])
os.utime(target,ns=(st.st_atime_ns,st.st_mtime_ns))
scan.apply(s,p,[0,2,*range(4,102)])
assert s.history.index == base+1
x,y = scan.rows[0][1], scan.rows[2][1]
def verify(pr):
    assert pr.media[x].poster == .25 and pr.media[x].markers[0]["name"]=="Point"
    assert pr.subclips[0]["path"] == y and pr.media[x].proxy.endswith("missing_proxy.mp4")
    inner = pr.nest_project(next(c for c in pr.clips if c.id==nest.id)).clips[0]
    assert inner.path==x and inner.takes==[y] and inner.keyframes["opacity"][1][1]==.8
verify(p)
s.undo()
assert a in s.project.media and x not in s.project.media
s.redo()
verify(s.project)
file = str(out/"relocated.astrocut")
s.project.save(file)
verify(Project.load(file))

s.dirty=False
w.close()
print("FAILS: 0")
