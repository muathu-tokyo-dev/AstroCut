"""P-83 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p83"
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
import time
from unittest.mock import patch
from editor import ffmpeg_utils as fu, export_settings as es
from editor.output_verify import FullCheck
from editor.panels.export import ExportQueue, ExportJob
from editor.panels.verification import VerificationHistory
from PyQt6.QtWidgets import QFileDialog

path = str(Path(sys.argv[2])/"sample.mp4")
p = Project(width=320, height=180)
p.media[path] = fu.probe(path)
p.clips = [Clip("video", p.tracks_of("video")[-1].id, 0., 2., path=path),
           Clip("audio", p.tracks_of("audio")[0].id, 0., 2., path=path)]
tr = Track("caption", "VI")
p.tracks.insert(0, tr)
p.clips.append(Clip("text", tr.id, .4, .8, text="Vietnam"))
video = root/"delivery.mp4"
st = dict(out=str(video), size=(320, 180), format="mp4_h264", fps=30., range=(0., 2.),
          crf=18, preset="veryfast", hw="", captions="sidecar", caption_files=[[tr.id, "vi"]],
          qc=False, comments=str(root), audio=True)


def encode(settings):
    job = ExportJob(p.to_dict(), settings)
    done = []
    job.done.connect(lambda ok, msg: done.append((ok, msg)))
    job.run()
    assert done[0][0], done


def verify(settings, status="Pass", baseline=None, change=None, cancel=False):
    job = FullCheck(settings, p.to_dict(), "test", baseline)
    if change:
        job.progress.connect(lambda text: change() if text.startswith("Decoding") else None)
    if cancel:
        job.cancel()
    job.run()
    result = job.report
    print(Path(settings["out"]).name, result["status"], [r for r in result["rows"] if r[-1] == "Fail"])
    assert result["status"] == status, result
    return result


encode(st)
first = verify(st)
assert len(first["files"]) == 2 and all(len(f["sha256"]) == 64 for f in first["files"])
assert any(r[0]=="Decoded frames" and r[2]=="60" for r in first["rows"])
verify(st, "Incomplete", cancel=True)
store = root/"queue.json"
queue = ExportQueue(store)
queue.add(p, st, finished_out=str(video))
job = queue.jobs[0]
job.qc.verify()
until = time.monotonic()+40
while queue.busy() and time.monotonic()<until:
    app.processEvents()
    time.sleep(.01)
assert not queue.busy() and job.verify_runs[-1]["status"] == "Pass"
dialog = VerificationHistory(job)
capture(dialog)
dest = root/"public.json"
with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
    dialog.export()
assert json.loads(dest.read_text())["job"] == job.job_id
assert str(root).replace("\\", "\\\\") not in dest.read_text() and "sample.mp4" not in dest.read_text()
dialog.close()
srt = root/"delivery.vi.srt"
old = srt.read_bytes()
srt.write_bytes(old.replace(b"Vietnam", b"English"))
verify(st, "Fail", first["files"])
again = ExportQueue(store)
assert not again.busy() and again.jobs[0].verify_runs[0]["status"] == "Pass"
dialog = VerificationHistory(again.jobs[0])
assert "Changed" in dialog.note.text()
srt.write_bytes(old.replace(b"01,200", b"03,200"))
verify(st, "Fail")
srt.unlink()
verify(st, "Fail")
srt.write_bytes(old)
verify(st, "Fail", change=lambda: srt.write_bytes(old+b"\n"))
srt.write_bytes(old)
original = video.read_bytes()
stamp = video.stat()
offset = original.index(b"p83")
video.write_bytes(original[:offset]+b"Q83"+original[offset+3:])
os.utime(video, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
verify(st, "Fail", first["files"])
mid = len(original)//2
video.write_bytes(original[:mid]+bytes(5000)+original[mid+5000:])
verify(st, "Fail")
video.write_bytes(original)
for fmt in ("wav", "gif"):
    options = dict(st, out=str(root/("solo."+fmt)), format=fmt, captions="none", caption_files=[],
                   video=fmt=="gif", audio=fmt=="wav")
    encode(options)
    verify(options)
    if fmt == "gif":
        gif = Path(options["out"])
        data = bytearray(gif.read_bytes())
        first_delay = data.index(b"\x21\xf9\x04")+4
        next_delay = data.index(b"\x21\xf9\x04", first_delay+2)+4
        data[first_delay] += 2
        data[next_delay] -= 2
        gif.write_bytes(data)
        verify(options)
    if fmt == "wav":
        wav = Path(options["out"])
        wav.write_bytes(wav.read_bytes()[:-48000])
        verify(options, "Fail")
print("PASS full decode, version history, redaction, cancellation, SRT, audio and GIF")
print("FAILS: 0")
