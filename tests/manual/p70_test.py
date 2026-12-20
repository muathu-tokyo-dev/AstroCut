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



from editor import recovery,recent
from unittest.mock import patch
from PyQt6.QtWidgets import QFileDialog,QMessageBox
folder=out/"Tiếng Việt"
folder.mkdir()
file=folder/"Gốc.hcproj"
target=folder/"Bản sao.hcproj"
reserved=Path(str(file)+".tmp")
reserved.write_bytes(b"owned")
p.save(str(file))
s.reset(Project.load(str(file)),str(file))
original=file.read_bytes()
p=s.project
p.width=320
s.dirty=True
old=recent.load()
with patch.object(QMessageBox,"critical"):
    for name in ("os.replace","os.fsync","json.dump"):
        with patch("editor.recovery."+name,side_effect=OSError(name)):
            assert not w.save_project()
        assert s.dirty and s.path==str(file) and original==file.read_bytes() and recent.load()==old
        assert list(folder.glob("*.tmp"))==[reserved]
other=Project.load(str(file))
other.width=640
other.save(str(file))
with patch.object(w,"_save_conflict",return_value="cancel"):
    assert not w.save_project() and s.dirty
assert Project.load(str(file)).width==640
with patch.object(w,"_save_conflict",return_value="copy"), patch.object(QFileDialog,"getSaveFileName",return_value=(str(target),"")):
    assert w.save_project()
assert Project.load(str(target)).width==320 and not s.dirty and s.path==str(target)
other.save(str(target))
with patch.object(w,"_save_conflict",return_value="overwrite"):
    assert w.save_project()
assert s.saved_revision==recovery.revision(target)
assert reserved.read_bytes()==b"owned"
with patch.object(QFileDialog,"getSaveFileName",return_value=("","")):
    assert not w.save_project(True) and s.path==str(target)
try:
    p.save(str(target),expected="stale")
except FileExistsError:pass
else:raise AssertionError("Conflict not detected")

s.dirty=False
w.close()
print("FAILS: 0")
