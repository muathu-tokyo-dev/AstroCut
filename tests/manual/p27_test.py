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
from editor import clip_tools as ct, ffmpeg_utils as fu
from PyQt6.QtWidgets import QMessageBox
import numpy as np
m = s.ensure_media(src)
made = s.place_media(src, 0.)
v, a = [next(c for c in made if c.kind == k) for k in ("video", "audio")]
w.activateWindow()
w.open_in_source(src)
w.source.setFocus()
pump()
w.source.cue(.5)
w.add_or_edit_marker()
assert len(m.markers) == 1 and not p.markers and w.source.scrub.markers
w.timeline.setFocus()
pump()
s.select([v.id], linked=False)
s.set_playhead(1.)
w.add_or_edit_marker()
assert len(m.markers) == 2
for rev in (False, True):
    c = Clip("video", v.track_id, 3., 1., in_point=.2, speed=2., reverse=rev)
    assert c.marker_time(.1) is None
    assert abs(c.src_time(c.marker_time(.7)) - .7) < .001
assert Project.from_dict(p.to_dict()).media[m.path].markers == m.markers
a.start = 2.
ct.synchronize(s, [v,a], "Clip Marker", v)
assert a.start == v.start
p.track(a.track_id).locked = True
try:
    ct.synchronize(s, [v,a], "Out Points", v)
    raise AssertionError("locked track")
except ValueError:
    pass
p.track(a.track_id).locked = False
m.timecode = "01:00:00:00"
assert ct.offsets(p, [v,a], "Timecode", v) == [0.,0.]
x = np.random.default_rng(3).normal(size=3000)
x /= np.linalg.norm(x)
assert abs(ct.lag(x, x[500:]) - .25) < 1e-5
assert not any(ct.offsets(p, [v,a], "Audio", v))
sid = ct.merge(s, [v], "In Points", v, 0, "Test", "")
assert len(p.packed[sid]["clips"]) == 2
s.select([a.id], linked=False)
m.channels_mode = "Mono"
cmd = fu.build_audio_mix_command(p, str(out / "mapping.wav"), str(out))
result = fu.run(cmd)
assert result.returncode == 0, result.stderr
old = QMessageBox.question
QMessageBox.question = lambda *args: QMessageBox.StandardButton.Yes
ct.modify(w, "Make Offline")
QMessageBox.question = old
assert m.offline and s.is_offline(m.path) and Path(m.path).exists() and not fu.audible_clips(p)
assert s.relink(m.path, m.path) and not s.is_offline(m.path)
assert fu.audible_clips(p)
s.select([v.id,a.id])
def snap():
    d = app.activeModalWidget()
    d.grab().save(str(out / "sync27.png"))
    d.reject()
QTimer.singleShot(100, snap)
ct.sync_dialog(w)
s.dirty = False
w.close()
print("FAILS: 0")
