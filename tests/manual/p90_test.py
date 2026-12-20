"""Playback Diagnostics, mocked capability matrix and cancellable check."""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

out = Path(sys.argv[2])/"out"/"p90"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"p90.ini")
from editor.mainwindow import MainWindow
from editor.model import MediaInfo
from editor.panels import playback_diagnostics as diag
from editor import ffmpeg_utils as fu
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.show()
w.program._fill_settings()
assert any(a.text() == "Playback Diagnostics…" for a in w.program.settings_menu.actions())
dirty = w.s.dirty
m = MediaInfo("C:/Private/User/Clip.mp4", "video", 1., width=1920, height=1080, vcodec="hevc",
              video_format={"profile":"Main 10", "bits_per_raw_sample":"10"})
key = diag.Format("hevc", "Main 10", 10, 1920, 1080, "v1")
table = {key: ("Passed", "Failed")}
rd = w.renderer
evidence = {}
empty = diag.rows(rd, ("v1", (), ()), [], m, table)
assert empty[0][2] == "Unknown" and "Listed: none" in empty[2][3]
assert empty[1][2] == "CPU"
evidence["no_encoder"] = empty
build = ("v1", ("d3d11va",), ("hevc_qsv",))
rd.streaming = True
rd.streams["fake"] = SimpleNamespace(hw=True)
mixed = diag.rows(rd, build, [], m, table)
assert mixed[0][2] == "Unconfirmed" and "Passed" in mixed[0][3] and "Failed" in mixed[2][3]
assert "hevc_qsv" in mixed[2][3] and "Tested OK: none" in mixed[2][3]
evidence["tested"] = mixed
for field, value in (("depth", 8), ("profile", "Main"), ("width", 1280), ("codec", "h264"), ("version", "v2")):
    changed = diag.Format(**{**vars(key), field: value})
    assert diag.capabilities(changed, table) == ("Unknown", "Unknown")
rd.streams.clear()
rd.streaming = False
fu.last_video_encoder = (m.path, "sensitive")
calls = []


def fake(cancel):
    calls.append(cancel)
    if cancel.wait(.025):
        raise InterruptedError
    return build


def wait(d):
    for _ in range(100):
        if d.future is None:
            return
        QTest.qWait(10)
    raise AssertionError("check stuck")


d = diag.Diagnostics(w, fake)
d.show()
QTest.qWait(60)
assert not calls
d.check.click()
wait(d)
assert "v1" in d.summary() and "Private" not in d.summary() and "sensitive" not in d.summary()
d.grab().save(str(out/"diagnostics.png"))
d.probe = lambda event: event.wait(2)
d.toggle()
d.until = time.monotonic()-1
d.poll()
assert d.future is None and d.cancelled.is_set() and "timed out" in d.summary()
d.toggle()
d.check.click()
assert d.future is None and d.cancelled.is_set()
d.probe = lambda event: (_ for _ in ()).throw(RuntimeError(m.path))
d.toggle()
wait(d)
assert "unavailable" in d.summary() and "Private" not in d.summary()
d.probe = fake
d.toggle()
flag = d.cancelled
d.close()
QTest.qWait(50)
assert flag.is_set() and w.s.dirty == dirty
w.s.dirty = False
w.close()
(out/"capabilities.json").write_text(json.dumps(evidence, indent=2))
print("PASS mocked decode and encode split, format scoping, cancellation, timeout, privacy")
print("FAILS: 0")
