"""P-82 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p82"
root.mkdir(exist_ok=True)
os.environ.update(ASTROCUT_SETTINGS=str(root / "test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
import numpy as np
from PyQt6.QtWidgets import QApplication
from editor.model import Clip, Project, Track

app = QApplication.instance() or QApplication([])
from editor.theme import apply_theme
apply_theme(app)


def capture(widget):
    widget.show()
    for width, height in ((1366, 768), (1920, 1080)):
        widget.resize(width, height)
        app.processEvents()
        image = widget.grab()
        assert image.width() == width and image.height() == height, image.size()
        assert image.save(str(root / f"ui-{width}.png"))
        print("UI", width, height, widget.logicalDpiX(), widget.devicePixelRatioF())


import json
import math
import re
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QLabel
from editor import ffmpeg_utils as fu, surround
from editor.loudness import Measurement, excursions, analyze
from editor.panels.loudness import LoudnessDialog
from editor.session import Session


def generate(n):
    raw = root/f"{n}.raw"
    samples = np.zeros((6*48000, n), np.float32)
    for i in range(n):
        samples[:, i] = .07*np.sin(2*np.pi*(220+i*100)*np.arange(len(samples))/48000)
        samples[48000+i*26000+9600, i] = .94
    samples.tofile(raw)
    path = str(root/f"{n}.wav")
    fu.run([fu.FFMPEG, "-v", "error", "-y", "-ar", "48000", "-ac", str(n), "-f", "f32le",
            "-i", str(raw), "-c:a", "pcm_s24le", path], check=True)
    p = Project()
    track = p.tracks_of("audio")[0]
    p.media[path] = fu.probe(path)
    p.clips.append(Clip("audio", track.id, 0, 6, path=path))
    if n == 6:
        p.settings["surround"] = {track.id: surround.NATIVE}
    p.in_point, p.out_point = 1., 5.
    return p


def independent(path, stereo=False):
    af = ("aformat=channel_layouts=stereo," if stereo else "") + "loudnorm=print_format=json"
    r = fu.run([fu.FFMPEG, "-hide_banner", "-nostats", "-ss", "1", "-t", "4", "-i", path,
                "-af", af, "-f", "null", "-"], check=True)
    metrics = json.loads(re.search(r"\{[^{}]*input_i[^{}]*\}", r.stderr.decode())[0])
    return float(metrics["input_i"]), float(metrics["input_tp"])


report = {}
for n in (1, 6, 2):
    p = generate(n)
    snapshot = p.to_dict()
    job = Measurement(p, (1., 5.))
    job.run()
    assert job.result, job.error
    r = job.result
    assert len(r["samples"]) == 40 and len(excursions(r["samples"], (0, 0, -6))) == n
    assert r["samples"][0][0] == 1 and math.isfinite(r["samples"][-1][2])
    path = p.clips[0].path
    level, peak = independent(path, n == 1)
    delta = (r["integrated"]-level, r["peak"]-peak)
    print(n, "PCM", r["integrated"], r["peak"], "independent", level, peak, "delta", delta)
    report[str(n)] = dict(PCM=[r["integrated"], r["peak"]], independent=[level, peak])
    assert abs(delta[0]) <= .2 and abs(delta[1]) <= .3
    assert snapshot == p.to_dict()

aac = str(root/"lossy.m4a")
fu.run([fu.FFMPEG, "-v", "error", "-i", path, "-c:a", "aac", "-b:a", "192k", aac], check=True)
ai, ap = independent(aac)
report["AAC_delta"] = [ai-level, ap-peak]
print("AAC delta vs stereo PCM", report["AAC_delta"])
(root/"loudness.json").write_text(json.dumps(report, indent=2))
for span in ((0, .2), (0, 5)):
    q = Project.from_dict(p.to_dict())
    if span[1] == 5:
        q.tracks_of("audio")[0].muted = True
    job = Measurement(q, span)
    job.run()
    assert job.result and job.result["integrated"] <= -70, (job.result, job.error)
    if span[1] == 5:
        assert job.result["peak"] == -math.inf

s = Session()
s.reset(p, None)
label = QLabel()
dialog = LoudnessDialog(s, label)
dialog.scope.setCurrentIndex(1)


def finish():
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    dialog.job.finished.connect(loop.quit)
    timer.start(30000)
    loop.exec()
    assert timer.isActive() and not dialog.job.isRunning()


dialog.measure()
finish()
assert dialog.events.topLevelItemCount() >= 2, (dialog.state.text(), dialog.job.error)
capture(dialog)
dialog.goto(dialog.events.topLevelItem(0), 0)
assert abs(s.playhead-1.2) < .001 and not s.dirty, s.playhead
dialog.measure()
dialog.cancel()
finish()
assert dialog.job.cancelled and dialog.job.result is None
dialog.measure()
s.new_sequence("Different")
finish()
assert "Stale" in dialog.state.text() and label.text() == "Stale"
dialog.close()
p = generate(2)
track = p.tracks_of("audio")[0]
track.output_bus = "2"
p.submixes = {"2": {"db": -6.}}
p.mix_keys = [[0., -3.], [4., -1.]]
job = Measurement(p, (1., 5.))
job.run()
assert job.result and level-9.2 < job.result["integrated"] < level-7., (job.error, job.result)
print("PASS silence, short, submix, keys, cancel, jump and stale sequence")
print("FAILS: 0")
