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
def level():
    path = str(out / "p28.wav")
    r = fu.run(fu.build_audio_mix_command(p, path, str(out)))
    assert r.returncode == 0, r.stderr
    with wave.open(path) as f:
        return np.std(np.frombuffer(f.readframes(f.getnframes()), "<i2"))
made = s.place_media(src,0.)
before = level()
s.select([c.id for c in made])
n = s.nest_selected()
a = next(c for c in p.clips if c.kind=="audio")
assert a.seq_ref and n.link_id == a.link_id and len(fu.audible_clips(p)) == 1
assert .99 < level()/before < 1.01
k = livemix.keys(p)
p.packed[n.seq_ref]["master_volume"] = -6.
assert .49 < level()/before < .51 and k != livemix.keys(p)
tr = p.track(a.track_id)
tr.muted = True
assert not fu.audible_clips(p)
tr.muted = False
tr.send_db = 0
assert .99 < level()/before < 1.02
tr.send_db = -96
a.audio_fx = [sound.new_track_fx("lowcut",new_id())]
assert level()>0
w.show_panel("clip_mixer")
pump()
w.clip_mixer.grab().save(str(out/"mixer28.png"))
for _ in range(70):
    peaks = w.assets.nest_wave(p,a)
    if peaks is not None:
        break
    QTest.qWait(50)
assert peaks is not None and max(peaks)>0
p.clips = []
first, second = [Clip("audio", tr.id, i, 1., path=a0.path, in_point=.5)
                 for i,a0 in enumerate(made[:2])]
p.clips.extend([first,second])
first.audio_fade_out_type = second.audio_fade_in_type = "power"
first.audio_fade_out = second.audio_fade_in = .2
s.structure()
ed = w.timeline.transitions
ed.select((second.id,"in"))
ed.change(second, round(.4*p.fps), 1.)
assert second.audio_before == 1 and first.audio_fade_out == second.audio_fade_in
assert transitions.get(p,"a:"+second.id+":in").align=="end"
plan = fu.audio_fade_plan(p,p.clips)
assert plan[id(first)]["post"] < 1e-6 and plan[id(second)]["pre"] > .3
assert level()>0
ed.remove()
assert not first.audio_fade_out and not second.audio_fade_in
s.dirty = False
w.close()
print("FAILS: 0")
