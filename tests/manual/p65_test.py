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



import numpy as np
import subprocess,wave
from types import SimpleNamespace
from editor import shuttle as sh,ffmpeg_utils as fu
from PyQt6.QtCore import QEvent
from unittest.mock import patch
sr=sh.SR
t=np.arange(3*sr)/sr
x=np.column_stack([np.sin(2*np.pi*f*t) for f in (440,880)])*5000
for at in (.25,1.25,2.25):
    x[round(sr*at)]=30000
path=str(out/"L R.wav")
with wave.open(path,"wb") as wf:
    wf.setparams((2,2,sr,0,"NONE",""))
    wf.writeframes(x.astype("<i2").tobytes())
m=p.media[path]=fu.probe(path)
p.clips.append(Clip("audio",p.tracks_of("audio")[0].id,0.,3.,path=path))
s.structure()
source=SimpleNamespace(media=m,audio_stream=0)
def decode(source,rate,pitch=False):
    cmd=sh.command(w,source,0.,3.,rate,pitch)
    data=subprocess.check_output(cmd,creationflags=subprocess.CREATE_NO_WINDOW)
    return np.frombuffer(data,"<i2").reshape(-1,2)
for player in (source,None):
    for rate in (.5,1.,2.,3.,4.,8.,-1.,-2.,-3.,-4.,-8.):
        y=decode(player,rate)
        assert abs(len(y)-len(t)/abs(rate))<100
        hz=np.abs(np.fft.rfft(y,axis=0)).argmax(axis=0)*sr/len(y)
        assert np.max(abs(hz-np.array([440,880])*abs(rate)))<2
        if abs(rate)==1:
            pulses=np.flatnonzero(y[:,0]>18000)
            error=np.max(abs(pulses/sr-((np.arange(3)+(.25 if rate>0 else .75)))))
            print("pulse error (frames)",error*30)
            assert error<=1/30
    for rate in (2., 3., 4., 8.):
        keep=decode(player,rate,True)
        assert abs(len(keep)-len(t)/rate) < sr*.04
        for ch,hz in enumerate((440,880)):
            assert abs(np.abs(np.fft.rfft(keep[:,ch])).argmax()*sr/len(keep)-hz)<3

# The stereo master of a routed timeline must still be audible in J/L.
p.settings["surround"] = {}
try:
    for rate in (2., 3., 4., 8.):
        audio = decode(None, rate, True)
        assert np.abs(audio).max() > 500
        assert abs(len(audio)-len(t)/rate) < sr*.04
finally:
    del p.settings["surround"]
print("PASS shuttle downmix at all accelerated rates")

# Audition far from zero must not start with the preceding silent minutes.
from copy import deepcopy
late=deepcopy(p.clips[0])
late.id="late"
late.start=840.
p.clips.append(late)
try:
    args=sh.command(w,None,840.5,842.,3.,True)
    samples=np.frombuffer(subprocess.check_output(args,creationflags=subprocess.CREATE_NO_WINDOW),"<i2").reshape(-1,2)
    assert abs(len(samples)-sr/2)<sr*.04
    assert abs(np.abs(np.fft.rfft(samples[:,0])).argmax()*sr/len(samples)-440)<3
    assert late.start==840. and late.in_point==0. and late.duration==3.
finally:
    p.clips.pop()

class Sink:
    def __init__(self,parent):
        self.data=bytearray()
    def setVolume(self,value):self.volume=value
    def start(self):return self
    def bytesFree(self):return 4800
    def bufferSize(self):return 4800
    def reset(self):self.data.clear()
    def deleteLater(self):pass
    def write(self,b):
        self.data.extend(b)
        return len(b)
a=w.audition
from PyQt6.QtMultimedia import QAudioFormat
class FloatSink(Sink):
    def format(self):
        form = QAudioFormat()
        form.setSampleRate(44100)
        form.setChannelCount(1)
        form.setSampleFormat(QAudioFormat.SampleFormat.Float)
        return form
with patch.object(sh, "output", FloatSink):
    s.set_playhead(0.)
    w.slow_play(2.)
    for _ in range(150):
        QTest.qWait(10)
        if a.sink and a.sink.data: break
    assert a.sink and a.hz == 44100 and a.channels == 1
    actual = np.frombuffer(bytes(a.sink.data), "<f4")
    assert .01 < np.abs(actual).max() < 1
    w.stop()
print("PASS mono float shuttle on a 44.1 kHz device")
assert a.enabled and a.pitch and not a.scrub
a.enabled=a.scrub=True
with patch.object(sh,"output",Sink):
    # Inject a known decoder delay, then consume 25 ms at a time at the fake device.
    a.sink=a.dev=Sink(a)
    a.rate=1.
    a.once=False
    a.duration=a.next=3.
    a.blocks=[(0.,decode(None,1.).tobytes())]
    a.cursor=0
    for i in range(4,120):
        a.clock=lambda: i/40
        a.pump()
    samples=np.frombuffer(bytes(a.dev.data),"<i2").reshape(-1,2)
    drift=np.flatnonzero(samples[:,0]>18000)/sr+.1-(np.arange(3)+.25)
    print("fake sink drift (frames)",drift*30)
    assert np.max(abs(drift))*30<=1
    a.stop()
    s.set_playhead(1.5)
    w.slow_play(.5)
    w.shuttle_key(-1)
    w.slow_play(2.)
    assert a.rate==2
    for rate in (3,4,8,8):
        w.shuttle_key(1)
        assert w.shuttle==a.rate==rate
    w.stop()
    assert not a.sink and not a.blocks
    # A second L during initial stem preparation must switch speed immediately.
    w._mixing, w._mix_cancelled, w.shuttle = True, False, 1.
    w.shuttle_key(1)
    assert w.playing and w.shuttle==a.rate==2 and w._mix_cancelled
    w.shuttle_key(-1)
    assert w.shuttle==-1
    w.shuttle_key(1)
    assert w._resume_mix
    with patch.object(w, "play") as resumed:
        w._on_stems_ready({"failed":""})
        resumed.assert_called_once()
    assert not w._resume_mix
    w.stop()
    w.seek(1.)
    for _ in range(150):
        if a.sink and a.sink.data:break
        QTest.qWait(10)
    assert a.sink and a.sink.data
    QApplication.sendEvent(w,QEvent(QEvent.Type.WindowDeactivate))
    assert not a.sink
    w.source.load(m)
    w.source.cue(1.)
    w.source.slow_play(-.5)
    assert a.rate==-.5
    w.source.stop()
    QTest.qWait(50)
    assert not a.blocks and not a.sink

s.dirty=False
w.close()
from editor import native_core as core
import numpy as np

if core._lib is not None:
    rng = np.random.default_rng(65)
    for n in (800, 4096, 8193):
        x = rng.standard_normal((n, 2), dtype=np.float32)
        p = rng.uniform(-1, 1, n).astype(np.float32)
        post = rng.random((2, 2))
        for g in (.73, rng.random(n, dtype=np.float32)):
            ref, actual = x.copy(), x.copy()
            left = x[:, 0] * g * np.minimum(1, 1-p)
            right = x[:, 1] * g * np.minimum(1, 1+p)
            for i in range(2):
                ref[:, i] += left * post[0, i] + right * post[1, i]
            assert core.mix(actual, x, g, p, post)
            assert np.array_equal(actual, ref)
            assert core.pcm(actual) == (np.clip(ref, -1, 1)*32767).astype(np.int16).tobytes()
    print("PASS C++ stereo automation and PCM")
print("FAILS: 0")
