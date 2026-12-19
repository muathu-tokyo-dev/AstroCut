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



from editor import recovery, recent, ffmpeg_utils as fu
from unittest.mock import patch
from PyQt6.QtWidgets import QSpinBox, QTreeWidget, QFileDialog
import shutil, time
def settings(d):
    a,b = d.findChildren(QSpinBox)
    a.setValue(7)
    b.setValue(2)
    return True
w._run_dialog = settings
recovery.preferences(w)
assert w.autosave.interval()==420000
s.dirty = True
w._autosave()
unnamed = recovery.root()/s.recovery_id
assert len(list(unnamed.glob("*.hcproj")))==1
first, second = [out/n/"Project.hcproj" for n in ("drive1","drive2")]
(first.parent/"Media").mkdir(parents=True,exist_ok=True)
second.parent.mkdir(exist_ok=True)
media = str(first.parent/"Media"/"video.mp4")
shutil.copyfile(src,media)
p.media[media]=fu.probe(media)
p.collected = True
p.save(str(first))
assert "Media/video.mp4" in first.read_text(encoding="utf8")
s.reset(Project.load(str(first)),str(first))
s.dirty=True
folder = recovery.root()/recovery.key(str(first),"")
folder.mkdir(exist_ok=True)
foreign=folder/"user.hcproj"
foreign.write_text("user",encoding="utf8")
def files():
    return sorted(folder.glob("0*.hcproj"))
for i in range(3):
    s.project.width=300+i*2
    with patch.object(recovery.time,"time_ns",return_value=1700000000000000000+i):
        w._autosave()
    assert not w._writer.error, w._writer.error
assert len(files())==2 and foreign.read_text()=="user"
previous,newest=files()
assert media in Project.load(str(previous)).media
with patch.object(recovery.os,"replace",side_effect=OSError("Full disk")):
    w._autosave()
assert "Full disk" in w.statusBar().currentMessage() and files()==[previous,newest]
newest.write_text("{",encoding="utf8")
assert Project.load(str(first)).width==p.width
with patch.object(QFileDialog,"getSaveFileName",return_value=(str(second),"")):
    assert w.save_project(True)
s.dirty=True
w._autosave()
assert recovery.key(str(first),"")!=recovery.key(str(second),"") and previous.exists()
assert len(list((recovery.root()/recovery.key(str(second),"")).glob("*.hcproj")))==1
s.dirty=False
def choose(d):
    tree=d.findChild(QTreeWidget)
    rows={tree.topLevelItem(i).text(3):tree.topLevelItem(i) for i in range(tree.topLevelItemCount())}
    assert rows[str(newest)].isDisabled()
    tree.setCurrentItem(rows[str(previous)])
    return True
w._run_dialog=choose
recovery.recover(w)
assert not s.path and s.dirty and s.project.width==302
assert media in s.project.media and Project.load(str(first)).width==p.width
original = recovery.atomic
def slow(*args):
    time.sleep(.1)
    original(*args)
with patch.object(recovery,"atomic",side_effect=slow):
    w._autosave(background=True)
    job=w._writer
    s.project.width=200
    s.dirty=False
    w.close()
    assert not job.isRunning() and not job.error
    saved=next((recovery.root()/job.owner).glob("*.hcproj"))
    assert Project.load(str(saved)).width==302

s.dirty=False
w.close()
print("FAILS: 0")
