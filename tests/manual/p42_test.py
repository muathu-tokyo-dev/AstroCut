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
from editor import ffmpeg_utils as fu, sound, livemix, transitions
from editor.model import new_id
import wave
import numpy as np

from PyQt6.QtWidgets import QSlider
src = str(out / "A long clip name for stereo calibration.wav")
with wave.open(src, "wb") as wav:
    wav.setparams((2, 2, 48000, 0, "NONE", ""))
    tone = np.sin(np.arange(96000)*2*np.pi*500/48000)
    wav.writeframes((tone[:, None]*[16384, 8192]).astype("<i2").tobytes())
s.ensure_media(src)
tr = p.tracks_of("audio")[0]

a = Clip("audio", tr.id, 0., 2., path=src)
p.clips.append(a)
s.structure()
def render(project):
    wav = str(out / "route42.wav")
    cmd = fu.build_audio_mix_command(project, wav, str(out))
    cmd[cmd.index("pcm_s16le")] = "pcm_f32le"
    r = fu.run(cmd)
    assert not r.returncode, r.stderr
    return np.frombuffer(fu.run([fu.FFMPEG, "-v", "error", "-i", wav,
                                 "-f", "f32le", "-"]).stdout, "<f4").reshape(-1, 2)

original = render(p)
tr.volume = 0.
tr.sends = {"2": {"db": 0., "pre": True}}
assert np.allclose(render(p), original, atol=1e-5), "pre-fader send must survive a closed fader"
from editor.panels.routing_dialog import RoutingDialog

raw = str(out / "route.raw")
assert livemix.render_stem(p, tr.id, raw, str(out))
w.live.stems[tr.id] = np.fromfile(raw, "<f4").reshape(-1, 2)


def verify(expected, label):
    live = w.live.mix(p, 0, len(original))
    bounced = render(p)
    assert np.allclose(live, expected, atol=2e-5), label
    assert np.allclose(bounced, live, atol=2e-5), (label, np.max(abs(bounced-live)))
    print("PASS", label)


key = livemix.keys(p)
verify(original, "pre-fader")
tr.sends["2"]["pre"] = False
verify(0., "post-fader")
tr.volume = .5
tr.pan = .5
tr.sends = {}
tr.output_bus = "2"
p.submixes = {"2": {"fx":"Swap Channels", "output":"3"}, "3":{"fx":"Invert Polarity"}}
expected = -(original * [.25, .5])[:, ::-1]
verify(expected, "pan, fader, two buses and effects")
tr.muted = True
verify(0., "mute")
tr.muted = False
p.tracks_of("audio")[1].solo = True
verify(0., "solo")
p.tracks_of("audio")[1].solo = False
tr.send_db = -6.
p.submix_db = -6.
verify(expected + original * [.25,.5] * 10**(-12/20), "legacy return")
assert key == livemix.keys(p)
tr.send_db = -96.
tr.automation = {"volume":[[0.,.5],[1.,.5]], "pan":[[0.,.5],[1.,.5]]}
verify(expected, "automation")
tr.automation = {}
s.commit()
before = p.to_dict()
dlg = RoutingDialog(s)
dlg.show()
pump()
dlg.buses["3"][0].setCurrentIndex(2)
dlg.accept()
assert dlg.error.text() and p.to_dict() == before
dlg.buses["3"][0].setCurrentIndex(0)
dlg.grab().save(str(out / "routing42.png"))
h = s.history.index
dlg.accept()
assert dlg.result() == 1 and s.history.index == h+1
assert np.allclose(render(Project.from_dict(p.to_dict())), expected, atol=2e-5)
s.undo()
assert s.project.to_dict() == before
s.redo()
p = s.project
print("PASS cycles rejected, undo, redo and round trip")
w.live.stems.clear()
v = Clip("color", p.tracks_of("video")[0].id, 0., 2.)
p.clips.append(v)
s.select([v.id, a.id])
outer = s.nest_selected()
assert outer
one = render(p)
assert np.allclose(one, expected, atol=2e-5)
s.select([c.id for c in p.clips])
assert s.nest_selected()
assert np.allclose(render(p), one, atol=2e-5)
print("PASS two levels of nesting")
impulse = np.zeros_like(original)
impulse[500,0] = .5
path = str(out / "impulse.wav")
with wave.open(path, "wb") as wav:
    wav.setparams((2, 2, 48000, 0, "NONE", ""))
    wav.writeframes((impulse*32768).astype("<i2").tobytes())
unit = Project.from_dict(before)
unit.clips[0].path = path
result = render(unit)
assert np.argmax(abs(result[:,1])) == 500 and abs(result[500,1]+.125) < .00001
print("PASS zero sample latency")
from editor import multicam as mc, clip_tools as ct
from editor.session import Session
session = Session()
project = session.project
sources = []
for i, freq in enumerate((220, 880, None)):
    movie = str(out / f"angle42_{i}.mp4")
    cmd = [fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=160x90:d=2"]
    if freq:
        cmd += ["-f", "lavfi", "-i", f"sine={freq}:d=2:r=48000", "-c:a", "aac"]
    assert fu.run(cmd + ["-c:v", "libx264", movie]).returncode == 0
    session.ensure_media(movie)
    sources.append(Clip("video", "", 0., 2., path=movie))
sid = ct.merge(session, sources, "In Points", sources[0], 0, "Angles", "", multicam=True)
video = session.place_sequence(sid, 0.)
session.structure()
master = render(project)
session.set_playhead(.7)
assert mc.switch(session, video, 2, True)
session.set_playhead(1.4)
assert mc.switch(session, mc.current(session), 3, True)
assert np.array_equal(master, render(project))
key = livemix.keys(project)
assert mc.follow_video(session, video, True)
assert key != livemix.keys(project)
followed = render(project)
def frequency(t):
    start = int(t*48000)
    return np.argmax(abs(np.fft.rfft(followed[start:start+12000,0]))) * 4
assert frequency(.1) == 220 and frequency(.9) == 880
assert np.max(np.abs(followed[72000:])) < 1e-5
assert np.array_equal(followed, render(Project.from_dict(project.to_dict())))
audio = mc.paired_audio(project, video)
assert livemix.render_stem(project, audio.track_id, raw, str(out))
assert np.allclose(followed, np.fromfile(raw, "<f4").reshape(-1,2))
session.undo()
assert np.array_equal(master, render(session.project))
print("PASS master by default, followed angles, silent angle, save, stem and undo")
s.dirty = False
w.close()
print("FAILS: 0")
