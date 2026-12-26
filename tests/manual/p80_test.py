"""P-80 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p80"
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


import cv2
from editor.model import MediaInfo
from editor import export_settings as es, ffmpeg_utils as fu
from editor.panels.export import FramePlan, ExportDialog, ExportJob, image_view
from editor.render import Renderer

p = Project(width=320, height=180)
tr = p.tracks_of("video")[-1]
rend = Renderer()
path = str(Path(sys.argv[2])/"sample.mp4")
m = p.media[path] = fu.probe(path)
m.timecode = "00:59:59:15"
c = Clip("video", tr.id, 1, 1, path=path, in_point=.5, angle_name="A")
p.clips.append(c)


def label(t):
    return es.source_labels(p, rend, tr.id, t)


assert not label(.99) and not label(2)
assert label(1) == dict(file="sample.mp4", source="01:00:00:00", camera="A")
c.hold = 1.
assert label(1.8)["source"] == "01:00:00:15"
c.hold = -1
c.reverse = True
assert label(1)["source"] == "01:00:00:29" and label(1.5)["source"] == "01:00:00:14"
c.reverse = False
c.speed = 2.
assert label(1.25)["source"] == "01:00:00:15"
c.speed = 1.
m.fps = 30000/1001
m.duration = 4000
m.timecode = "00:00:00;00"
for frame, text in ((1799, "00:00:59;29"), (1800, "00:01:00;02"), (17982, "00:10:00;00"),
                    (107892, "01:00:00;00")):
    c.hold = frame*1001/30000
    assert label(1)["source"] == text, label(1)
c.hold = -1
m.fps, m.duration, m.timecode = 30., 8., ""
assert label(1)["source"] == "No TC"
m.timecode = "00:59:59:15"
m.proxy = str(root/"different-name.mp4")
after = Clip("video", tr.id, 2, 1, path=path, in_point=2., angle_name="B",
             trans_in={"type": "cross", "dur": .2})
p.clips.append(after)
assert label(2-1/30)["camera"] == "A" and label(2)["camera"] == "B"
assert label(2)["source"] == "01:00:01:15" and label(2)["file"] == "sample.mp4"
m.proxy = ""
print("PASS cut, transition, hold, reverse, speed, original metadata, DF and hour")
d = ExportDialog(p, str(root), "Timecode", playhead=1.5)
d.tabs.setCurrentIndex(0)
for name, section in d.fx.items():
    section.set_open(name in ("name", "timecode"))
    section.check.setChecked(name in ("name", "timecode"))
d.tc_source.setCurrentIndex(d.tc_source.findData("source"))
d.name_format.setCurrentIndex(d.name_format.findData("file"))
d.reference.setCurrentIndex(d.reference.findData(tr.id))
d.view_tabs.setCurrentIndex(1)
d._render_preview()
capture(d)
st = dict(d.collect(), audio=False, range=(1.5, 1.7), hw="", crf=12)
assert tuple(st["size"]) == (320, 180)
plan = FramePlan(p, st, 320, 180)
expected = plan.picture(rend, 1.5).copy()
assert np.array_equal(image_view(d.preview.img), expected)
assert es.overlay_text("timecode", plan.fx["timecode"], plan.ctx, 1.5) == "01:00:00:15"
assert es.overlay_text("name", plan.fx["name"], plan.ctx, 1.5) == "sample.mp4"
d.close()
master = FramePlan(p, dict(st, effects={}), 320, 180)
clean = master.picture(rend, 1.5).copy()
img, original = rend.render(p, 1.5, 320, 180)
assert np.array_equal(clean, original)
# Both preview and export could otherwise agree on the same stale buffer bytes.
assert np.array_equal(expected[0, :4], clean[0, :4])
region = np.abs(clean.astype(float)-expected).max(2) > 60
assert region.sum() > 50
job = ExportJob(p.to_dict(), st)
results = []
job.done.connect(lambda ok, msg: results.append((ok, msg)))
job.run()
assert results[0][0], results
video = cv2.VideoCapture(results[0][1])
ok, frame = video.read()
video.release()
assert ok
mae = np.abs(frame.astype(float) - expected[:, :, :3])[region].mean()
print("PASS identical preview raster, clean master, decoded overlay MAE", mae)
assert mae < 40
tr.hidden = True
assert not label(1)
tr.hidden = False
child = p._pack_active()
sid = p.add_sequence("Nest", child)
p.clips = [Clip("nest", tr.id, 0, 1, in_point=1., seq_ref=sid)]
assert label(0)["source"] == "01:00:00:00"
print("PASS hidden track, gap and nested time mapping")
print("FAILS: 0")
