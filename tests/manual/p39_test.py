"""P-39. Late sync sound, different sample rates and channel choice."""
import os
import sys
import wave
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / "sync39.ini"))
sys.path.insert(0, sys.argv[1])
import numpy as np
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.session import Session
from editor.model import Clip
from editor import clip_tools as ct

app = QApplication(sys.argv)
s = Session()
p = s.project


def sound(name, rate, times):
    path = str(out / (name + ".wav"))
    with wave.open(path, "wb") as wav:
        wav.setparams((2, 2, rate, 0, "NONE", ""))
        silence = bytes(4 * rate)
        for _ in range(181):
            wav.writeframesraw(silence)
        buf = np.zeros((4 * rate, 2), dtype="<i2")
        rng = np.random.default_rng(39)
        clap = np.repeat(rng.integers(-20000, 20000, 400), rate // 2000)
        for t in times:
            pos = round(t * rate)
            buf[pos:pos + len(clap), 1] = clap
        wav.writeframes(buf.tobytes())
    s.ensure_media(path)
    return path


x = sound("ref", 8000, [1.5])
y = sound("field", 16000, [1.])
z = sound("repeat", 8000, [.5, 2.5])
a, b = [Clip("audio", track.id, i * 3., 185., path=path)
        for i, (track, path) in enumerate(zip(p.tracks_of("audio"), (x, y)))]
p.clips.extend([a, b])
s.structure()
try:
    ct.offsets(p, [a, b], "Audio", a)
except ValueError as ex:
    print("First 180 seconds:", ex)
else:
    raise AssertionError("Silence should not match")
assert abs(ct.offsets(p, [a, b], "Audio", a, start=181.)[1] - .5) < 1 / p.rate
from PyQt6.QtCore import QTimer
from editor.theme import apply_theme
apply_theme(app)


def review():
    dlg = ct.AudioReview(None, s, [a, b], a)
    dlg.show()
    dlg.start.setValue(181.)
    dlg.channel.setCurrentIndex(2)
    QTest.qWait(10)
    return dlg


def wait(dlg):
    for _ in range(500):
        if dlg.worker is None:
            return
        QTest.qWait(10)
    raise AssertionError("audio job hung")


dlg = review()
dlg.channel.setCurrentIndex(1)
dlg.begin()
wait(dlg)
assert not dlg.apply.isEnabled() and "No usable" in dlg.status.text(), dlg.status.text()
dlg.channel.setCurrentIndex(2)
pulse = []
QTimer.singleShot(0, lambda: pulse.append(dlg.worker is not None))
dlg.begin()
wait(dlg)
assert pulse == [True] and dlg.apply.isEnabled(), dlg.status.text()
assert abs(dlg.delta[1] - .5) <= 1 / p.rate
assert dlg.preview.topLevelItemCount() == 2
assert dlg.grab().save(str(out / "offsets39.png"))
dlg.length.setValue(3.)
assert dlg.delta is None and not dlg.apply.isEnabled()
dlg.begin()
wait(dlg)
dlg.apply.click()
assert dlg.result() == 1
h = s.history.index
ct.synchronize(s, [a, b], "Audio", a, delta=dlg.delta)
assert abs(b.start - .5) <= 1 / p.rate and s.history.index == h + 1
s.undo()
a, b = s.project.clip(a.id), s.project.clip(b.id)
assert b.start == 3.
s.redo()
a, b = s.project.clip(a.id), s.project.clip(b.id)
assert abs(b.start - .5) <= 1 / p.rate
print("PASS channel, retry, progress, preview offsets, Apply, Undo and Redo")
h = s.history.index
dlg = review()
dlg.begin()
dlg.reject()
wait(dlg)
assert dlg.result() == 0 and not dlg.isVisible() and s.history.index == h
print("PASS cancel")
b.path = z
dlg = review()
dlg.begin()
wait(dlg)
assert dlg.confirm.isVisible() and not dlg.apply.isEnabled(), dlg.status.text()
dlg.accept()
assert dlg.result() == 0
dlg.confirm.click()
assert dlg.apply.isEnabled()
sid = s.project.add_sequence("Other")
assert s.switch_sequence(sid)
dlg.accept()
assert dlg.result() == 0 and dlg.delta is None and s.history.index == h
dlg.reject()
print("PASS ambiguous peaks require confirmation and stale sequence rejected")
assert s.switch_sequence(p.seq_id)
a, b = s.project.clip(a.id), s.project.clip(b.id)
dlg = review()
dlg.begin()
assert s.switch_sequence(sid)
wait(dlg)
assert not dlg.apply.isEnabled() and dlg.delta is None and s.history.index == h
dlg.reject()
print("PASS sequence switch during analysis")
print("FAILS: 0")
