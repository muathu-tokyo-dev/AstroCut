"""P-89: 48 kHz sample accounting, synthetic transport drift and discontinuities."""
import json
import math
import os
import sys
import wave
from pathlib import Path

import numpy as np
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p89"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"sync.ini")
from editor.audio_sync import AudioSync
from editor.mainwindow import MainWindow
from editor.livemix import SR
from editor.model import Project
from editor import ffmpeg_utils as fu

app = QApplication(sys.argv)
w = MainWindow()
live = w.live
report = []


class Sink:
    def __init__(self):
        self.data = bytearray()
        self.capacity = SR
        self.free = SR
        self.accept = SR

    def start(self):
        return self

    def setVolume(self, value):
        self.volume = value

    def bytesFree(self):
        return self.free*4

    def bufferSize(self):
        return self.capacity*4

    def write(self, data):
        chunk = data[:self.accept*4]
        self.data.extend(chunk)
        return len(chunk)

    def reset(self):
        self.data.clear()


sink = live._sink = Sink()
for fps in (25, 30, 30000/1001):
    sync = AudioSync()
    recoveries = []
    for delay in (.1, .3, -.1, -.3):
        sync.reset()
        lag = delay
        actions = []
        errors = []
        for i in range(180):
            now = 1+i/60
            heard = now-lag+.005*math.sin(i)
            if i == 110:
                heard -= .3  # isolated glitch
            correction = sync.observe(now, now, heard if i not in (75, 76) else None, fps, "fake")
            if correction is not None:
                actions.append(i)
                lag = now-correction
            if i >= 3 and i != 110:
                errors.append(abs(now-heard))
        assert actions == [2] and max(errors)*fps <= 1
        recoveries.append(dict(delay_ms=delay*1000, correction_ms=actions[0]*1000/60,
                               stable_ms=(actions[0]+1)*1000/60, peak_frames=max(errors)*fps))
    assert sync.observe(9., 10., 1., fps, "fake") is None
    sync.observe(9.01, 10., 1., fps, "fake")
    assert sync.observe(9.02, 10., 1., fps, "fake") == 1.35
    assert all(sync.observe(9.03+i*.01, 10., 1., fps, "fake") is None for i in range(40))
    # 10 minutes simulated, restart the timeline every 120 seconds.
    sync.reset()
    for n in range(600*60):
        if n % 7200 == 0:
            sync.reset()
        t = (n%7200)/60
        assert sync.observe(n/60, t, t+.005*math.sin(n), fps, "loop") is None
    assert len(sync.records) == 256

    p = Project(fps=round(fps), settings={"rate": fps})
    at = p.tracks_of("audio")[0]
    at.output_bus = "2"
    p.submixes = {"2": {"fx": "Swap Channels", "output": "3"}, "3": {"fx": "Invert Polarity"}}
    flash = np.rint((np.arange(120)+.5)*fps).astype(int)
    pulses = np.rint(flash*SR/fps).astype(int)
    stem = np.zeros((120*SR, 2), np.float32)
    stem[pulses, 0] = .75
    live.stems = {at.id: stem}
    live.start(p, 0.)
    for i in range(119):
        live._pump()
    assert live.position() == 120
    path = out/f"pulse-{fps:.3f}.wav"
    with wave.open(str(path), "wb") as f:
        f.setparams((2, 2, SR, 0, "NONE", "NONE"))
        f.writeframes(sink.data)
    pcm = fu.run([fu.FFMPEG, "-v", "error", "-i", str(path), "-f", "s16le", "-"], check=True)
    samples = np.frombuffer(pcm.stdout, "<i2").reshape(-1, 2)
    found = np.flatnonzero(samples[:, 1] < -15000)
    assert len(found) == 120 and not np.any(samples[:, 0])
    worst = float(np.max(abs(found/SR - flash/fps)))
    assert worst <= .01
    live.stop()
    assert not sink.data and not live.position() and not live.has_output()
    report.append(dict(fps=fps, pulses=len(found), max_pcm_ms=worst*1000, recovery=recoveries,
                       records=list(sync.records)[-3:], loop_s=600))

sink.accept = 480
live.start(p, 0.)
assert live._cursor == 480
sink.free = SR-240
assert abs(live.position()-.005) < 1e-8
sink.accept = 0
live._pump()
assert live._cursor == 480
live.stop()
sink.free = sink.accept = SR
w._live_on = True
w.shuttle = 1.
live.start(p, 1.)
sink.free = 0
for i in range(3):
    w._align_audio(1.1)
sink.free = SR
assert abs(live.position()-1.1) <= 1/SR
w.shuttle = -1.
w._align_audio(.5)
assert w.audio_sync.records[-1]["mode"] == "shuttle"
live.stop()
live._sink = False
live.start(p, 2.)
w.shuttle = 1.
w._align_audio(2.)
assert w.audio_sync.records[-1]["mode"] == "no output"
live.stop()
live._sink = sink
live.start(p, 3.)
assert live.position() == 4.
live.stop()
assert not sink.data

# Shared GPU monitor uses the same sample contract and falls back on device loss.
from unittest.mock import Mock
shared = Sink()
shared.close = Mock()
live._use_shared(shared)
live.project, live.running = p, True
live._start_sink()
live._pump()
assert live.position() == 1. and live._shared
live.stop()
assert live._idle_output is shared and live._expiry.isActive() and not shared.data
live._use_shared(shared)
live.running = True
live._start_sink()
shared.bytesFree = Mock(side_effect=OSError("unplugged"))
live._pump()
assert not live._shared and live._sink is sink and live.has_output()
shared.close.assert_called_once()
live.stop()
again = Sink()
again.close = Mock()
live._use_shared(again)
live.stop()
live._expiry.timeout.emit()
assert live._idle_output is None
again.close.assert_called_once()
print("PASS shared output pause, device failure, Qt fallback and expiry")
# No hardware access. Check both expiry races and transfer of the idle
# render client without passing the enumerator or service across threads.
from unittest.mock import patch
from editor import wasapi_output as wa
from concurrent.futures import Future

for state in ("expired", "ready", "adopted"):
    prime = wa.OutputPrime.__new__(wa.OutputPrime)
    prime.future = Future()
    prime.identifier, prime.seconds = b"fake", .12
    output = Mock()
    client = object()
    output.objects = ["enumerator", "endpoint", client]
    with patch.object(wa, "SharedOutput", return_value=output), patch.object(wa, "release") as release:
        if state == "expired":
            prime.close()
        prime._prepare()
        assert output.objects == ["enumerator", "endpoint"]
        output.close.assert_called_once()
        if state == "adopted":
            assert prime.take() is client
        prime.close()
        if state == "adopted":
            release.assert_not_called()
        else:
            release.assert_called_once_with(client)

w.s.dirty = False
w.close()
(out/"sync.json").write_text(json.dumps(report, indent=2))
print("PASS 360 decoded pulses, 3 clocks, jitter, 100/300 ms recovery, loss, short writes, stop")
print("FAILS: 0")
