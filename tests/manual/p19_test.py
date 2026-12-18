"""Post-export checks in Export Queue. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "p19_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor.model import Clip, Project, Track
from editor.panels import export as ex

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)

work = os.path.join(out, f"p19_{os.getpid()}")
os.makedirs(work, exist_ok=True)
tone = os.path.join(work, "tone.wav")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ar", "48000", tone])

def project():
    p = Project()
    p.width, p.height = 320, 180
    v1 = p.tracks_of("video")[-1]
    a1 = p.tracks_of("audio")[0]
    cap = Track("caption", "Captions")
    p.tracks.insert(0, cap)
    p.media[tone] = fu.probe(tone)
    p.clips += [Clip("color", v1.id, 0.0, 2.0, fill="#3060c0"),
                Clip("audio", a1.id, 0.0, 2.0, path=tone),
                Clip("text", cap.id, 0.5, 1.0, text="Hello")]
    return p

def settings(fmt, name, **kw):
    st = {"out": os.path.join(work, name), "format": fmt, "size": (320, 180), "crf": 23, "preset": "veryfast",
          "hw": "", "range": (0.0, 2.0), "loudnorm": False, "srt": False, "fps": 25.0, "abitrate": 128,
          "arate": 48000}
    st.update(kw)
    return st

from PyQt6.QtTest import QTest
from editor.export_qc import inspect_streams, loudness_rows
import time
from pathlib import Path

def wait():
    limit = time.monotonic() + 60
    while queue.busy() and time.monotonic() < limit:
        QTest.qWait(20)
    assert not queue.busy()

queue = ex.ExportQueue()
queue.resize(470, 600)
queue.show()
dlg = ex.ExportDialog(project(), work, "Check", None)
queued = []
dlg.queued.connect(queued.append)
check(dlg.qc.isChecked(), "QC on by default")
dlg.qc.click()
dlg._go()
check(not queued[-1]["qc"], "opt out transferred to queue")
outputs = [
    settings("mp4_h264", "Bản dựng.mp4", loudnorm=True),
    settings("mp4_h264", "silent.mp4", audio=False, fps=29.97),
    settings("wav", "sound.wav", arate=44100),
    settings("gif", "preview.gif"),
    settings("mp3", "music.mp3", qc=False),
]
for st in outputs:
    queue.add(project(), st)
wait()
controls = queue.findChildren(ex.QCControls)
check(len(controls) == len(outputs), "one set of controls per output")
last = controls[-1]
check(last.report.isHidden() and last.run_button.text() == "Run QC", "manual only")
last.run_button.click()
wait()
for st, qc in zip(outputs, controls):
    print(st["format"], getattr(qc, "rows", None))
    check(qc.result == "Pass", "valid " + st["format"])
    check(any(row[0] == "Integrated loudness" for row in qc.rows) == (st != outputs[1] and st != outputs[3]),
          "audio analysis only when expected")
first = controls[0]
first.report.click()
QTest.qWait(50)
check(first.dialog.isVisible() and not first.dialog.isModal(), "non-modal report")
from unittest.mock import patch
with patch.object(ex.QApplication, "clipboard") as clipboard:
    next(b for b in first.dialog.findChildren(ex.QPushButton) if b.text() == "Copy Report").click()
    report = clipboard.return_value.setText.call_args.args[0]
check(all(t in report for t in ("LUFS", "dBTP", "Expected", "Measured", "Bản dựng")), "copy report")
original = Path(first.path).read_bytes()
first.run_button.click()
last.run_button.click()
last.run_button.click()
first.run_button.click()
wait()
check(first.dialog is None and first.rows == last.rows == [], "cancel running and pending analysis")
first.run_button.click()
wait()
check(first.result == "Pass" and Path(first.path).read_bytes() == original, "recheck read-only")
Path(last.path).unlink()
last.run_button.click()
wait()
check(last.result == "Fail" and last.report.isVisible(), "missing output is a QC failure")
bad, _ = inspect_streams(outputs[0], {"format":{"duration":"1"}, "streams":[
    {"codec_type":"video", "codec_name":"hevc", "duration":"1"}]})
check({"Audio streams", "Video codec", "Duration", "Video duration"} <= {r[0] for r in bad if r[-1]=="Fail"},
      "absent audio, wrong codec and truncated file")
check(all(r[-1]=="Warn" for r in loudness_rows("I: -70.0 LUFS Peak: -inf dBFS", False)), "silence")
check(all(r[-1]=="Warn" for r in loudness_rows("I: -18.0 LUFS Peak: 0.3 dBFS", True)), "target and peak")
silent = project()
silent.clips = [c for c in silent.clips if c.path != tone]
queue.add(silent, settings("wav", "silence.wav"))
queue.add(project(), settings("mp4_h264", "cancelled.mp4"))
queue.findChildren(ex.QCControls)[-1].parentWidget().findChild(ex.QToolButton).click()
wait()
quiet, stopped = queue.findChildren(ex.QCControls)[-2:]
check(quiet.result == "Warn" and quiet.report.isVisible(), "real silent audio warning")
check(stopped.isHidden() and not Path(stopped.path).exists(), "cancelled export skips QC")
first.run_button.click()
last.run_button.click()
queue.cancel_all()
wait()
check(first.worker is None and last.worker is None, "shutdown cancels all checks")
queue.close()
print("FAILS:", len(fails))
sys.exit(bool(fails))
