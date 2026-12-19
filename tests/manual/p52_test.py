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



from editor import ffmpeg_utils as fu, surround, livemix
from editor.panels.export import ExportJob
from editor.export_qc import QualityCheck
from PyQt6.QtWidgets import QComboBox, QCheckBox
import numpy as np

assert "surround" not in p.settings
tr = p.tracks_of("audio")[0]
samples = np.zeros((48000, 6), np.float32)
for i, hz in enumerate((330, 440, 550, 60, 660, 770)):
    samples[8000*i:8000*(i+1),i] = (i+1)*.04*np.sin(2*np.pi*hz*np.arange(8000)/48000)
raw = out/"six.raw"
samples.tofile(raw)
path = str(out/"six.wav")
fu.run([fu.FFMPEG,"-v","error","-y","-f","f32le","-ar","48000","-ac","6","-channel_layout","5.1",
        "-i",str(raw),"-c:a","pcm_s24le",path], check=True)
p.media[path] = fu.probe(path)
p.clips.append(Clip("audio",tr.id,0.,1.,path=path))
s.commit()
def configure(d):
    d.findChild(QCheckBox).setChecked(True)
    d.findChildren(QComboBox)[0].setCurrentText(surround.NATIVE)
    return True
w._run_dialog = configure
surround.routing(w)
assert not livemix.supported(p)
s.undo()
assert "surround" not in s.project.settings
s.redo()
p = Project.from_dict(s.project.to_dict())
assert p.settings["surround"][tr.id] == surround.NATIVE
def render(name, channels):
    st = dict(out=str(out/name),format="wav",audio=True,video=False,channels=channels,
              captions="none",bits=24,arate=48000,range=(0.,1.),replace=True)
    job = ExportJob(p.to_dict(), st)
    done = []
    job.done.connect(lambda ok, msg: done.append((ok,msg)))
    job.run()
    assert done[0][0], done
    if channels == 6:
        qc = QualityCheck(st)
        rows = []
        qc.completed.connect(rows.extend)
        qc.run()
        assert set(surround.LABELS) <= {r[0] for r in rows}, rows
        assert not any(r[-1]=="Fail" for r in rows), rows
    data = fu.run([fu.FFMPEG,"-v","error","-i",st["out"],"-f","f32le","-"],check=True)
    return np.frombuffer(data.stdout,np.float32).reshape(-1,channels)
six = render("master.wav",6)
print("Max error by speaker", np.abs(six-samples).max(axis=0))
np.testing.assert_allclose(six,samples,atol=2e-6)
fold = .5*samples[:,:2]+.353553*(samples[:,2:3]+samples[:,4:])
np.testing.assert_allclose(render("fold.wav",2),fold,atol=4e-5)
p.settings["surround"][tr.id]="LFE"
p.track(tr.id).volume=.5
single = np.zeros_like(samples)
single[:,3]=samples[:,0]*.5
np.testing.assert_allclose(render("solo.wav",6),single,atol=2e-6)

p.track(tr.id).output_bus="2"
p.submixes={"2":{"fx":"Invert Polarity"}}
np.testing.assert_allclose(render("bus.wav",6),-single,atol=2e-6)
s.dirty=False
w.close()
print("FAILS: 0")
